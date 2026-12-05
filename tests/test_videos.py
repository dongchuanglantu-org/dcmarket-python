import asyncio
import json
from collections import Counter

import httpx
import pytest

from dcmarket import (
    APIError, AspectRatio, AsyncDCMarket, DCMarket, NetworkError, ProtocolError,
    Resolution, TaskFailedError, TaskTimeoutError,
)
from dcmarket.videos import AsyncVideoTask, VideoTask


@pytest.mark.parametrize("async_mode", [False, True], ids=["sync", "async"])
def test_public_video_endpoints(async_mode):
    source = "https://media.test/source.mp4"
    frame = "https://media.test/frame.jpg"
    signed = "https://cdn.test/output.mp4?signature=abc"
    requests = []

    def handle(request):
        requests.append(request)
        assert request.headers["Authorization"] == "Bearer test-key"
        if request.url.path.endswith("/content"):
            return httpx.Response(302, headers={"Location": signed})
        status = "completed" if request.method == "GET" else "queued"
        return httpx.Response(200, json={
            "id": "job-a", "status": status, "url": signed if status == "completed" else None,
            "usage": {"total_tokens": 99},
        })

    generate = dict(
        model="a", duration=4, size="1280x720", resolution=Resolution.P720,
        aspect_ratio=AspectRatio.R16_9, first_frame_image=frame, last_frame_image=frame,
        reference_images=[frame, {"url": frame, "role": "guide"}],
        reference_videos=[source], reference_audios=[], metadata={"k": False},
        seed=0, watermark=False, generate_audio=False, draft_task="draft-1",
        extra_body={"content": [{"type": "text", "text": "sky"}]},
    )
    edit = dict(model="b", video=source, prompt="move", reference_images=[frame])
    extend = dict(model="a", video={"url": source}, prompt="continue", duration=4)
    options = dict(api_key="test-key", transport=httpx.MockTransport(handle))

    async def run_async():
        async with AsyncDCMarket(**options) as client:
            job = await client.videos.generate(**generate)
            assert isinstance(job, AsyncVideoTask)
            assert await job.wait() is job
            assert (await client.videos.edit(**edit)).id == job.id
            assert (await client.videos.extend(**extend)).id == job.id
            assert (await client.videos.get(job.id)).url == signed
            assert await client.videos.content_url(job.id) == signed
            return job

    if async_mode:
        job = asyncio.run(run_async())
    else:
        with DCMarket(**options) as client:
            job = client.videos.generate(**generate)
            assert isinstance(job, VideoTask)
            assert job.wait() is job
            assert client.videos.edit(**edit).id == job.id
            assert client.videos.extend(**extend).id == job.id
            assert client.videos.get(job.id).url == signed
            assert client.videos.content_url(job.id) == signed

    assert job.status == "completed" and job.url == signed
    assert job.raw["usage"] == {"total_tokens": 99}
    assert [(r.method, r.url.path) for r in requests] == [
        ("POST", "/v1/videos"), ("GET", "/v1/videos/job-a"),
        ("POST", "/v1/videos/edits"), ("POST", "/v1/videos/extensions"),
        ("GET", "/v1/videos/job-a"), ("GET", "/v1/videos/job-a/content"),
    ]
    assert json.loads(requests[0].content) == {
        "model": "a", "duration": 4, "resolution": "720p", "aspect_ratio": "16:9",
        "size": "1280x720", "first_frame_image": frame, "last_frame_image": frame,
        "reference_images": [{"url": frame}, {"url": frame, "role": "guide"}],
        "reference_videos": [{"url": source}], "reference_audios": [],
        "generate_audio": False, "watermark": False, "seed": 0, "metadata": {"k": False},
        "draft_task": "draft-1", "content": [{"type": "text", "text": "sky"}],
    }
    assert json.loads(requests[2].content) == {
        "model": "b", "prompt": "move", "video": {"url": source},
        "reference_images": [{"url": frame}],
    }
    assert json.loads(requests[3].content) == {
        "model": "a", "prompt": "continue", "video": {"url": source}, "duration": 4,
    }


@pytest.mark.parametrize("fields", [
    {"seed": 0, "extra_body": {"seed": 4}},
    {"reference_images": "https://media.test/a"},
    {"reference_images": [{}]}, {"reference_audios": [None]},
])
def test_invalid_media_and_duplicate_body_fail_before_submission(fields):
    with DCMarket("key", transport=httpx.MockTransport(lambda _: pytest.fail("network call"))) as c:
        with pytest.raises(ValueError):
            c.videos.generate(model="m", **fields)


@pytest.mark.parametrize("task_id", ["", " ", ".", "..", "../x", "v/x", "a\\b"])
def test_invalid_task_paths_do_not_send_credentials(task_id):
    with DCMarket("key", transport=httpx.MockTransport(lambda _: pytest.fail("network call"))) as c:
        with pytest.raises(ValueError):
            c.videos.get(task_id)


def test_get_escapes_reserved_characters():
    def handle(request):
        assert request.url.raw_path == b"/v1/videos/task%3Fa%23b"
        return httpx.Response(200, json={"id": "task?a#b", "status": "completed"})
    with DCMarket("key", transport=httpx.MockTransport(handle)) as c:
        assert c.videos.get("task?a#b").wait().status == "completed"


@pytest.mark.parametrize("raw", [{}, {"id": "a"}, {"status": "queued"}, {"id": "..", "status": "queued"}])
def test_malformed_submission_is_not_retried(raw):
    calls = []
    def handle(request):
        calls.append(request.method)
        return httpx.Response(200, json=raw)
    with DCMarket("key", transport=httpx.MockTransport(handle)) as c:
        with pytest.raises(ProtocolError):
            c.videos.generate(model="m", prompt="sky")
    assert calls == ["POST"]


def test_mismatched_task_response_does_not_replace_existing_job():
    replies = iter([{"id": "a", "status": "queued"}, {"id": "b", "status": "completed"}])
    with DCMarket("key", transport=httpx.MockTransport(lambda _: httpx.Response(200, json=next(replies)))) as c:
        job = c.videos.get("a")
        with pytest.raises(ProtocolError):
            job.wait()
        assert job.id == "a" and job.status == "queued"


def test_completed_submission_without_output_is_refreshed_once():
    calls = []
    def handle(request):
        calls.append(request.method)
        raw = {"id": "a", "status": "completed"}
        if request.method == "GET":
            raw["url"] = "https://media.test/out"
        return httpx.Response(200, json=raw)
    with DCMarket("key", transport=httpx.MockTransport(handle)) as c:
        job = c.videos.generate(model="m", prompt="await output")
        assert job.wait().url == "https://media.test/out"
        assert job.wait() is job
    assert calls == ["POST", "GET"]


def test_terminal_failure_and_unknown_status():
    failed = {"id": "f", "status": "failed", "error": {"code": "reject", "message": "could not render"}}
    responses = iter([failed, {"id": "f", "status": "unknown"}])
    with DCMarket("key", transport=httpx.MockTransport(lambda _: httpx.Response(200, json=next(responses)))) as c:
        with pytest.raises(TaskFailedError) as error:
            c.videos.get("f").wait()
        assert error.value.task == failed
        assert error.value.code == "reject"
        with pytest.raises(ProtocolError):
            c.videos.get("f").wait()


@pytest.mark.parametrize("kwargs", [
    {"timeout": -1}, {"timeout": float("nan")}, {"poll_interval": float("inf")}, {"poll_interval": 0},
])
def test_invalid_wait_arguments(kwargs):
    raw = {"id": "a", "status": "queued"}
    with DCMarket("k", transport=httpx.MockTransport(lambda _: httpx.Response(200, json=raw))) as c:
        with pytest.raises(ValueError):
            c.videos.get("a").wait(**kwargs)


def test_sync_wait_timeout_can_resume_without_resubmission(monkeypatch):
    clock = [1.]
    monkeypatch.setattr("dcmarket.videos.monotonic", lambda: clock[0])
    monkeypatch.setattr("dcmarket.videos.sleep", lambda secs: clock.__setitem__(0, clock[0] + secs))
    calls = []
    def handle(request):
        calls.append(request.method)
        status = ["queued", "in_progress", "completed"][len(calls) - 1]
        if len(calls) == 2:
            assert request.extensions["timeout"]["read"] == 1.0
        return httpx.Response(200, json={"id": "a", "status": status})
    with DCMarket("key", transport=httpx.MockTransport(handle)) as c:
        job = c.videos.generate(model="m", prompt="go")
        with pytest.raises(TaskTimeoutError) as error:
            job.wait(timeout=1)
        assert error.value.task_id == "a"
        assert job.status == "in_progress"
        assert job.wait().status == "completed"
    assert calls == ["POST", "GET", "GET"]


@pytest.mark.parametrize("async_mode", [False, True], ids=["sync", "async"])
@pytest.mark.parametrize("elapsed,read_error,expected", [
    (2, True, TaskTimeoutError), (0.25, True, NetworkError), (2, False, TaskTimeoutError),
])
def test_poll_request_deadline_and_last_known_state(monkeypatch, async_mode, elapsed, read_error, expected):
    clock = [10.]
    calls = []
    monkeypatch.setattr("dcmarket.videos.monotonic", lambda: clock[0])
    def handle(request):
        calls.append(request.method)
        if len(calls) == 2:
            clock[0] += elapsed
            if read_error:
                raise httpx.ReadTimeout("read deadline")
        status = "queued" if len(calls) == 1 else "completed"
        return httpx.Response(200, json={"id": "a", "status": status})

    async def run_async():
        async with AsyncDCMarket("k", transport=httpx.MockTransport(handle)) as c:
            task = await c.videos.generate(model="m", prompt="sky")
            with pytest.raises(expected):
                await task.wait(timeout=1)
            assert task.status == ("queued" if read_error else "completed")
            assert (await task.wait()).status == "completed"

    if async_mode:
        asyncio.run(run_async())
    else:
        with DCMarket("k", transport=httpx.MockTransport(handle)) as c:
            task = c.videos.generate(model="m", prompt="sky")
            with pytest.raises(expected):
                task.wait(timeout=1)
            assert task.status == ("queued" if read_error else "completed")
            assert task.wait().status == "completed"
    assert calls == (["POST", "GET", "GET"] if read_error else ["POST", "GET"])



def test_failed_get_resumes_by_id():
    calls = []
    def handle(request):
        calls.append(request.method)
        if len(calls) == 2:
            return httpx.Response(503, json={"error": {"message": "retry later"}})
        status = "queued" if len(calls) == 1 else "completed"
        return httpx.Response(200, json={"id": "a", "status": status})
    with DCMarket("key", transport=httpx.MockTransport(handle)) as c:
        job = c.videos.generate(model="m", prompt="go")
        with pytest.raises(APIError) as error:
            job.wait()
        assert error.value.status_code == 503
        assert job.wait().status == "completed"
    assert calls == ["POST", "GET", "GET"]


def test_ambiguous_submission_network_failure_is_not_retried():
    calls = []
    def handle(request):
        calls.append(request.method)
        raise httpx.ReadTimeout("lost response")
    with DCMarket("key", transport=httpx.MockTransport(handle)) as c:
        with pytest.raises(NetworkError):
            c.videos.generate(model="m", prompt="go")
    assert calls == ["POST"]


def test_async_waiters_are_independent_and_do_not_block_each_other():
    async def run():
        both_active = asyncio.Event()
        seen = Counter()
        async def handle(request):
            job_id = request.url.path.rsplit("/", 1)[1]
            seen[job_id] += 1
            if seen[job_id] == 1:
                return httpx.Response(200, json={"id": job_id, "status": "queued"})
            if seen["first"] == seen["second"] == 2:
                both_active.set()
            await asyncio.wait_for(both_active.wait(), timeout=1)
            if seen[job_id] == 2:
                return httpx.Response(200, json={"id": job_id, "status": "in_progress"})
            return httpx.Response(200, json={"id": job_id, "status": "completed", "url": "https://cdn.test/" + job_id})
        async with AsyncDCMarket("k", transport=httpx.MockTransport(handle)) as c:
            first, second = await asyncio.gather(c.videos.get("first"), c.videos.get("second"))
            await asyncio.gather(first.wait(poll_interval=.001), second.wait(poll_interval=.001))
            assert first.url.endswith("/first") and second.url.endswith("/second")
        assert seen == {"first": 3, "second": 3}
    asyncio.run(run())


@pytest.mark.parametrize("cancel", [True, False], ids=["cancel", "timeout"])
def test_async_interrupted_wait_can_resume(cancel):
    async def run():
        calls = []
        reached_get = asyncio.Event()
        request_cancelled = asyncio.Event()
        async def handle(request):
            calls.append(request.method)
            if len(calls) == 2:
                reached_get.set()
                try:
                    await asyncio.Event().wait()
                finally:
                    request_cancelled.set()
            status = "queued" if len(calls) == 1 else "completed"
            return httpx.Response(200, json={"id": "a", "status": status})
        async with AsyncDCMarket("k", transport=httpx.MockTransport(handle)) as c:
            job = await c.videos.generate(model="m", prompt="go")
            pending = asyncio.create_task(job.wait(timeout=1 if cancel else 0.05))
            await asyncio.wait_for(reached_get.wait(), timeout=1)
            if cancel:
                pending.cancel()
            with pytest.raises(asyncio.CancelledError if cancel else TaskTimeoutError):
                await pending
            assert request_cancelled.is_set()
            assert (await job.wait()).id == "a"
        assert calls == ["POST", "GET", "GET"]
    asyncio.run(run())
