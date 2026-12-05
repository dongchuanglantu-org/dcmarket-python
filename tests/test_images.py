import asyncio
from io import BytesIO
import json
import threading
from email import policy
from email.parser import BytesParser
from pathlib import Path

import httpx
import pytest

from dcmarket import AsyncDCMarket, DCMarket, ProtocolError


@pytest.fixture
def image_client():
    requests = []
    result = {"created": 17, "data": [{"url": "https://example.org/result.png"}]}

    def respond(request):
        requests.append(request)
        return httpx.Response(200, json=result)

    with DCMarket(api_key="unit", transport=httpx.MockTransport(respond)) as client:
        yield client.images, requests, result


def multipart(request):
    header = f"Content-Type: {request.headers['Content-Type']}\r\n\r\n".encode()
    message = BytesParser(policy=policy.default).parsebytes(header + request.content)
    return [
        (
            part.get_param("name", header="content-disposition"),
            part.get_filename(),
            part.get_content_type(),
            part.get_payload(decode=True),
        )
        for part in message.iter_parts()
    ]


def test_generate_preserves_options_and_response(image_client):
    images, requests, result = image_client
    response = images.generate(
        model="model-a", prompt="draw", n=2, watermark=False, size=None
    )
    assert response.raw == result
    assert response.data[0].url == result["data"][0]["url"]
    assert response.data[0].b64_json is None
    request, = requests
    assert request.method == "POST"
    assert request.url.path == "/v1/images/generations"
    assert json.loads(request.content) == {
        "model": "model-a", "prompt": "draw", "n": 2, "watermark": False
    }


@pytest.mark.parametrize(
    ("reference", "mask"),
    [
        ("https://example.org/source.png", None),
        (["data:image/png;base64,aGk=", "dGhlcg=="], "https://example.org/mask.png"),
        (["dGhlcg=="], None),
    ],
)
def test_edit_json_preserves_image_shape_and_mask(image_client, reference, mask):
    images, requests, _ = image_client
    images.edit(model="m", prompt="edit", image=reference, mask=mask, response_format="b64_json")
    request, = requests
    assert request.method == "POST"
    assert request.url.path == "/v1/images/edits"
    body = {"model": "m", "prompt": "edit", "image": reference, "response_format": "b64_json"}
    if mask is not None:
        body["mask"] = mask
    assert json.loads(request.content) == body


@pytest.mark.parametrize("single", [False, True])
def test_edit_upload_parts(image_client, tmp_path, single):
    images, requests, result = image_client
    a = tmp_path / "first.png"
    b = tmp_path / "second.jpg"
    mask = tmp_path / "mask.png"
    for path in (a, b, mask):
        path.write_bytes(path.name.encode())
    response = images.edit(
        model="m", prompt="edit", image=a if single else [a, b], mask=None if single else mask,
        n=1, output_compression=0, watermark=False,
    )
    assert response.raw == result
    request, = requests
    assert request.url.path == "/v1/images/edits"
    fields = multipart(request)
    assert {k: data for k, filename, _, data in fields if filename is None} == {
        "model": b"m", "prompt": b"edit", "n": b"1", "output_compression": b"0",
        "watermark": b"false",
    }
    expected = [("image", "first.png", "image/png", b"first.png")]
    if not single:
        expected += [
            ("image", "second.jpg", "image/jpeg", b"second.jpg"),
            ("mask", "mask.png", "image/png", b"mask.png"),
        ]
    assert [f for f in fields if f[1] is not None] == expected


@pytest.mark.parametrize(
    ("image", "mask", "error"),
    [
        ("  ", None, ValueError), ([], None, ValueError), (["a", ""], None, ValueError),
        ("a", " ", ValueError), (b"raw", None, TypeError), (None, None, TypeError),
        (["https://example.org/a", Path("a.png")], None, TypeError),
        (Path("a.png"), "https://example.org/mask", TypeError),
    ],
)
def test_invalid_image_does_not_submit(image_client, image, mask, error):
    images, requests, _ = image_client
    with pytest.raises(error):
        images.edit(model="m", prompt="edit", image=image, mask=mask)
    assert not requests


@pytest.mark.parametrize(("model", "prompt"), [(" ", "draw"), ("image", "")])
def test_required_fields_do_not_submit(image_client, model, prompt):
    images, requests, _ = image_client
    with pytest.raises(ValueError):
        images.generate(model=model, prompt=prompt)
    assert not requests


def test_partial_open_failure_releases_other_uploads(image_client, monkeypatch, tmp_path):
    images, requests, _ = image_client
    existing = tmp_path / "a.png"
    existing.write_bytes(b"source")
    opened = []
    original_open = Path.open

    def track_open(path, *args, **kwargs):
        stream = original_open(path, *args, **kwargs)
        opened.append(stream)
        return stream

    monkeypatch.setattr(Path, "open", track_open)
    with pytest.raises(FileNotFoundError):
        images.edit(model="m", prompt="edit", image=[existing, tmp_path / "missing.png"])
    assert not requests
    assert len(opened) == 1
    assert opened[0].closed


@pytest.mark.parametrize("body", [{}, {"data": []}, {"data": [17]}, {"data": [{}]}])
def test_invalid_image_response(body):
    transport = httpx.MockTransport(lambda req: httpx.Response(200, json=body))
    with DCMarket(api_key="unit", transport=transport) as client, pytest.raises(ProtocolError):
        client.images.generate(model="m", prompt="p")


def test_async_json_calls_overlap_and_preserve_results():
    async def run():
        waiting = asyncio.Event()
        arrived = []

        async def respond(request):
            payload = json.loads(request.content)
            arrived.append((request.url.path, payload))
            if len(arrived) == 2:
                waiting.set()
            await asyncio.wait_for(waiting.wait(), 2)
            content = payload["prompt"]
            return httpx.Response(200, json={
                "data": [{"b64_json": content, "mime_type": "image/png"}], "extra": 42
            })

        async with AsyncDCMarket(api_key="unit", transport=httpx.MockTransport(respond)) as client:
            generated, edited = await asyncio.gather(
                client.images.generate(model="m", prompt="YWJj", response_format="b64_json"),
                client.images.edit(model="m", prompt="ZGVm", image=["https://example.org/a.png"]),
            )
        assert sorted(p for p, _ in arrived) == ["/v1/images/edits", "/v1/images/generations"]
        assert generated.data[0].b64_json == "YWJj"
        assert edited.raw["extra"] == 42
        assert edited.data[0].b64_json == "ZGVm"
        assert edited.data[0].url is None
        assert edited.data[0].mime_type == "image/png"

    asyncio.run(run())


def test_async_multipart_body_and_threads(monkeypatch):
    event_loop_thread = threading.get_ident()
    opened = []

    class WorkerOnlyFile(BytesIO):
        def read(self, size=-1):
            assert threading.get_ident() != event_loop_thread
            assert size > 0
            return super().read(size)

    def open_upload(path, mode):
        assert threading.get_ident() != event_loop_thread
        stream = WorkerOnlyFile(path.name.encode())
        opened.append(stream)
        return stream

    async def respond(request):
        fields = multipart(request)
        assert [(n, f, data) for n, f, _, data in fields if f] == [
            ("image", "a.png", b"a.png"), ("mask", "b.png", b"b.png"),
        ]
        assert int(request.headers["Content-Length"]) == len(request.content)
        return httpx.Response(200, json={"data": [{"url": "https://example.org/result"}]})

    async def run():
        async with AsyncDCMarket(api_key="unit", transport=httpx.MockTransport(respond)) as client:
            result = await client.images.edit(model="model", prompt="p", image=Path("a.png"),
                                              mask=Path("b.png"))
            assert result.data[0].url == "https://example.org/result"

    monkeypatch.setattr(Path, "open", open_upload)
    asyncio.run(run())
    assert len(opened) == 2
    assert all(f.closed for f in opened)


def test_async_cancel_mid_read_releases_file(monkeypatch):
    async def run():
        reading = asyncio.Event()
        release = threading.Event()
        loop = asyncio.get_running_loop()

        class SlowFile(BytesIO):
            def read(self, size=-1):
                loop.call_soon_threadsafe(reading.set)
                assert release.wait(3)
                return super().read(size)

        stream = SlowFile(b"ref")
        monkeypatch.setattr(Path, "open", lambda path, mode: stream)
        transport = httpx.MockTransport(lambda request: pytest.fail("Unexpected complete upload"))
        async with AsyncDCMarket(api_key="unit", transport=transport) as client:
            upload = asyncio.create_task(client.images.edit(model="m", prompt="p", image=Path("a.png")))
            try:
                await asyncio.wait_for(reading.wait(), 2)
                upload.cancel()
                await asyncio.sleep(0)
                assert not stream.closed
            finally:
                release.set()
            with pytest.raises(asyncio.CancelledError):
                await upload
            assert stream.closed

    asyncio.run(run())
