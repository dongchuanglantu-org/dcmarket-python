import asyncio

import httpx
import pytest

from dcmarket import APIError, AsyncDCMarket, DCMarket


MODEL = {"object": "model", "id": "视频 A?%#", "supported_endpoint_types": ["video"]}
CATALOG = {"object": "list", "data": [MODEL], "page": 1}


def serve_catalog(request):
    assert request.method == "GET"
    assert request.headers["Authorization"] == "Bearer test-key"
    assert request.url.host == "market.dcaidc.com"
    if request.url.raw_path == b"/v1/models":
        return httpx.Response(200, json=CATALOG)
    if request.url.raw_path == b"/v1/models/missing":
        return httpx.Response(404, json={"error": {"code": "model_not_found"}})
    assert request.url.raw_path == b"/v1/models/%E8%A7%86%E9%A2%91%20A%3F%25%23"
    return httpx.Response(200, json=MODEL)


def test_list_and_get_models():
    with DCMarket("test-key", transport=httpx.MockTransport(serve_catalog)) as client:
        assert client.models.list() == CATALOG
        assert client.models.get(MODEL["id"]) == MODEL
        with pytest.raises(APIError) as error:
            client.models.get("missing")
        assert error.value.status_code == 404
        assert error.value.code == "model_not_found"


def test_async_list_and_get_models():
    async def query():
        async with AsyncDCMarket("test-key", transport=httpx.MockTransport(serve_catalog)) as client:
            assert await client.models.list() == CATALOG
            assert await client.models.get(MODEL["id"]) == MODEL
            with pytest.raises(APIError) as error:
                await client.models.get("missing")
            assert error.value.status_code == 404
            assert error.value.code == "model_not_found"

    asyncio.run(query())


@pytest.mark.parametrize("model_id", [None, 123, "", "  ", ".", "..", "a/b", "a\\b", "https://example.org"])
def test_invalid_model_id_rejected_before_request(model_id):
    def fail_request(request):
        pytest.fail(f"Unexpected request for invalid model ID: {request.url}")

    with DCMarket("test-key", transport=httpx.MockTransport(fail_request)) as client:
        with pytest.raises(ValueError, match="model_id"):
            client.models.get(model_id)

    async def query():
        async with AsyncDCMarket("test-key", transport=httpx.MockTransport(fail_request)) as client:
            with pytest.raises(ValueError, match="model_id"):
                await client.models.get(model_id)

    asyncio.run(query())
