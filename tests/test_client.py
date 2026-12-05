import asyncio
import inspect

import httpx
import pytest

from dcmarket import APIError, AsyncDCMarket, DCMarket, NetworkError, ProtocolError


@pytest.mark.parametrize("cls", [DCMarket, AsyncDCMarket])
def test_config_validation(cls, monkeypatch):
    monkeypatch.delenv("DCMARKET_API_KEY", raising=False)
    with pytest.raises(ValueError, match="API_KEY"):
        cls()
    monkeypatch.setenv("DCMARKET_API_KEY", "from-env")
    for timeout in (0, -3, float("nan"), float("inf")):
        with pytest.raises(ValueError, match="timeout"):
            cls(timeout=timeout)
    for url in ("relative", "ftp://example.com/", "https://a/?key=1", "http://x:y@a/v1"):
        with pytest.raises(ValueError, match="base_url"):
            cls(base_url=url)


def test_separate_clients_and_environment(monkeypatch):
    requests = []

    def handle(request):
        requests.append((str(request.url), request.headers["Authorization"], request.extensions["timeout"]["read"]))
        return httpx.Response(200, json={"id": "one", "status": "completed"})

    monkeypatch.setenv("DCMARKET_API_KEY", "from-env")
    transport = httpx.MockTransport(handle)
    with DCMarket(base_url="https://custom.invalid/proxy/v1/", timeout=12, transport=transport) as a:
        with DCMarket(api_key="explicit", transport=transport) as b:
            assert a.videos.get("one").status == "completed"
            assert b.videos.get("one").id == "one"
    assert requests == [
        ("https://custom.invalid/proxy/v1/videos/one", "Bearer from-env", 12),
        ("https://market.dcaidc.com/v1/videos/one", "Bearer explicit", 300),
    ]
    with pytest.raises(RuntimeError, match="closed"):
        a.videos.get("one")


@pytest.mark.parametrize("cls", [DCMarket, AsyncDCMarket])
def test_failures_do_not_poison_client(cls):
    responses = iter([
        httpx.Response(403, json={"error": {"code": "denied", "message": "Forbidden"}},
                       headers={"x-request-id": "dc-123"}),
        httpx.Response(503, text="<html>gateway</html>"),
        httpx.Response(429, json={"error": "slow down"}),
        httpx.Response(200, text="invalid JSON"),
        httpx.Response(200, json=[]),
        None,
        httpx.Response(200, json={"id": "one", "status": "completed"}),
    ])

    def handle(request):
        response = next(responses)
        if response is None:
            raise httpx.ConnectError("offline", request=request)
        return response

    async def run():
        dc = cls(api_key="local", transport=httpx.MockTransport(handle))

        async def get():
            result = dc.videos.get("one")
            return await result if inspect.isawaitable(result) else result

        try:
            with pytest.raises(APIError) as caught:
                await get()
            assert (caught.value.code, caught.value.request_id, caught.value.status_code) == ("denied", "dc-123", 403)
            with pytest.raises(APIError, match="503"):
                await get()
            with pytest.raises(APIError, match="slow down"):
                await get()
            for _ in range(2):
                with pytest.raises(ProtocolError, match="JSON"):
                    await get()
            with pytest.raises(NetworkError):
                await get()
            assert (await get()).id == "one"
        finally:
            if isinstance(dc, AsyncDCMarket):
                await dc.aclose()
            else:
                dc.close()

    asyncio.run(run())


@pytest.mark.parametrize("status,location", [
    (200, None), (302, None), (302, "file:///path"), (307, "https://x:y@host/file"),
])
def test_invalid_video_content_redirect(status, location):
    def handle(request):
        headers = {"location": location} if location else {}
        return httpx.Response(status, headers=headers)

    with DCMarket(api_key="local", transport=httpx.MockTransport(handle)) as dc:
        with pytest.raises(ProtocolError):
            dc.videos.content_url("one")
