"""Run the product-video examples against isolated API and media servers."""

import asyncio
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import import_module
import json
from pathlib import Path
import sys
from threading import Thread

import httpx
import pytest

from dcmarket import AsyncDCMarket, DCMarket, TaskFailedError


@pytest.fixture(params=[False, True], ids=["sync", "async"])
def example(request, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "examples"))
    use_async = request.param
    return import_module("product_video_async" if use_async else "product_video"), use_async


def run_workflow(example, handler, *, audio_url=None, output=None):
    script, use_async = example
    options = {"api_key": "sample-test-key", "transport": httpx.MockTransport(handler)}

    async def run_async():
        async with AsyncDCMarket(**options) as dc:
            task = await script.create_video(dc, audio_url)
            if output is not None:
                await script.finish_video(dc, task, output)
            return task

    if use_async:
        return asyncio.run(run_async())
    with DCMarket(**options) as dc:
        task = script.create_video(dc, audio_url)
        if output is not None:
            script.finish_video(dc, task, output)
        return task


class MediaAPI:
    original = "https://media.example.test/original.png"
    edited = "https://media.example.test/edited.png"

    def __init__(self, *, content_url=None, fallback=False, failed=False):
        self.content_url = content_url
        self.fallback = fallback
        self.failed = failed
        self.requests = []

    def __call__(self, request):
        assert request.headers["Authorization"] == "Bearer sample-test-key"
        path = request.url.path
        payload = json.loads(request.content) if request.content else None
        self.requests.append((path, payload))
        if path == "/v1/images/generations":
            return httpx.Response(200, json={"data": [{"url": self.original}]})
        if path == "/v1/images/edits":
            return httpx.Response(200, json={"data": [{"url": self.edited}]})
        if path == "/v1/videos":
            return httpx.Response(200, json={"id": "clip", "status": "queued"})
        if path == "/v1/videos/clip":
            data = {"id": "clip", "status": "failed" if self.failed else "completed"}
            if self.failed:
                data["error"] = {"message": "render failed"}
            elif not self.fallback:
                data["url"] = self.content_url
            return httpx.Response(200, json=data)
        if path == "/v1/videos/clip/content" and self.fallback:
            return httpx.Response(302, headers={"Location": self.content_url})
        pytest.fail(f"Unexpected request {request.method} {path}")


@pytest.mark.parametrize("audio_url", [None, "https://media.example.test/audio.mp3"])
def test_create_uses_edited_image_and_optional_audio(example, audio_url):
    api = MediaAPI()
    task = run_workflow(example, api, audio_url=audio_url)
    assert task.id == "clip"
    assert [path for path, _ in api.requests] == [
        "/v1/images/generations", "/v1/images/edits", "/v1/videos",
    ]
    _, edit = api.requests[1]
    assert edit["image"] in (api.original, [api.original])
    _, video = api.requests[2]
    assert video["reference_images"] == [{"url": api.edited}]
    assert video["duration"] == 5
    assert video["aspect_ratio"] == "9:16"
    if audio_url:
        assert video["model"] == "doubao-seedance-2-0-260128-max"
        assert video["reference_audios"] == [{"url": audio_url}]
        assert video["generate_audio"] is True
    else:
        assert video["model"] == "grok-imagine-video-1.5"
        assert "reference_audios" not in video
        assert "generate_audio" not in video


@pytest.fixture
def media_server(monkeypatch):
    received = []
    content = b"video-bytes\x00\xff"
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")

    class Download(BaseHTTPRequestHandler):
        def do_GET(self):
            received.append((self.path, self.headers.get("Authorization")))
            broken = self.path.startswith("/broken.mp4")
            payload = b"partial" * 10000 if broken else content
            self.send_response(200)
            self.send_header("Content-Length", str(len(payload) + int(broken)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Download) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02})
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/clip.mp4?sig=test", received, content
        finally:
            server.shutdown()
            thread.join()


@pytest.mark.parametrize("fallback", [False, True], ids=["task-url", "content-url"])
def test_finish_video_downloads_from_signed_url(example, media_server, tmp_path, fallback):
    url, received, content = media_server
    api = MediaAPI(content_url=url, fallback=fallback)
    target = tmp_path / "result.mp4"
    run_workflow(example, api, output=target)
    assert target.read_bytes() == content
    assert received == [("/clip.mp4?sig=test", None)]
    expected = ["/v1/videos/clip"]
    if fallback:
        expected.append("/v1/videos/clip/content")
    assert [path for path, _ in api.requests[3:]] == expected


def test_failed_task_skips_download(example, tmp_path):
    api = MediaAPI(failed=True)
    target = tmp_path / "result.mp4"
    with pytest.raises(TaskFailedError, match="render failed"):
        run_workflow(example, api, output=target)
    assert not target.exists()
    assert api.requests[-1][0] == "/v1/videos/clip"


def run_cli(example, api, monkeypatch, *args):
    script, use_async = example
    options = {"api_key": "sample-test-key", "transport": httpx.MockTransport(api)}
    monkeypatch.setattr(sys, "argv", ["example", *args])
    if use_async:
        monkeypatch.setattr(script, "AsyncDCMarket", lambda: AsyncDCMarket(**options))
        asyncio.run(script.main())
    else:
        monkeypatch.setattr(script, "DCMarket", lambda: DCMarket(**options))
        script.main()


def test_resume_cli_retrieves_existing_task(example, media_server, tmp_path, monkeypatch):
    url, received, content = media_server
    api = MediaAPI(content_url=url)
    output = tmp_path / "resumed.mp4"
    run_cli(example, api, monkeypatch, "--resume", "clip", "--output", str(output))
    assert api.requests == [("/v1/videos/clip", None)]
    assert received == [("/clip.mp4?sig=test", None)]
    assert output.read_bytes() == content


@pytest.mark.parametrize("option", ["--resume", "--video-model"])
@pytest.mark.parametrize("value", ["", " \t "])
def test_blank_cli_option_sends_no_requests(example, monkeypatch, capsys, option, value):
    api = MediaAPI(failed=True)
    with pytest.raises(SystemExit) as exc:
        run_cli(example, api, monkeypatch, option, value)
    assert exc.value.code == 2
    assert option in capsys.readouterr().err
    assert api.requests == []


@pytest.mark.parametrize("audio_url", [None, "https://media.example.test/audio.mp3"])
def test_video_model_cli_overrides_only_video_model(example, media_server, tmp_path, monkeypatch, audio_url):
    url, _, content = media_server
    api = MediaAPI(content_url=url)
    output = tmp_path / "custom.mp4"
    audio_args = ["--audio-url", audio_url] if audio_url else []
    run_cli(example, api, monkeypatch, "--video-model", "my-model", "--output", str(output), *audio_args)
    assert [(path, body["model"]) for path, body in api.requests if body] == [
        ("/v1/images/generations", "gpt-image-2"),
        ("/v1/images/edits", "gpt-image-2"),
        ("/v1/videos", "my-model"),
    ]
    assert output.read_bytes() == content


def test_cli_help_names_both_default_models(example, monkeypatch, capsys):
    api = MediaAPI()
    with pytest.raises(SystemExit) as exc:
        run_cli(example, api, monkeypatch, "--help")
    assert exc.value.code == 0
    help_text = capsys.readouterr().out
    assert "grok-imagine-video-1.5" in help_text
    assert "doubao-seedance-2-0-260128-max" in help_text
    assert api.requests == []


def test_incomplete_download_preserves_existing_output(example, media_server, tmp_path):
    url, _, _ = media_server
    api = MediaAPI(content_url=url.replace("/clip.mp4", "/broken.mp4"))
    output = tmp_path / "result.mp4"
    output.write_bytes(b"previous complete video")
    with pytest.raises(httpx.RemoteProtocolError):
        run_workflow(example, api, output=output)
    assert output.read_bytes() == b"previous complete video"
    assert list(tmp_path.iterdir()) == [output]
