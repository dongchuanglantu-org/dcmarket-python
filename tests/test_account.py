import asyncio
from datetime import date, datetime

import httpx
import pytest

from dcmarket import APIError, AsyncDCMarket, DCMarket


@pytest.fixture(params=[DCMarket, AsyncDCMarket], ids=["sync", "async"])
def invoke(request):
    cls = request.param

    def call(handler, method, **kwargs):
        options = {"api_key": "test-account", "transport": httpx.MockTransport(handler)}
        if cls is DCMarket:
            with DCMarket(**options) as dc:
                return getattr(dc.account, method)(**kwargs)

        async def run():
            async with AsyncDCMarket(**options) as dc:
                return await getattr(dc.account, method)(**kwargs)

        return asyncio.run(run())

    return call


@pytest.mark.parametrize(
    ("method", "args", "route", "params", "body"),
    [
        ("balance", {}, "balance", {},
         {"object": "balance", "current": "-0.000000000000000001",
          "available": "12345678901234567890.98765000", "using_credit": True}),
        ("keys", {}, "keys", {"page": "1", "page_size": "20"},
         {"data": [{"key_id": 87, "key_prefix": "sk-test", "quota_remaining": None,
                    "quota_unlimited": True}], "page": 1, "total": 1}),
        ("keys", {"page": 2, "page_size": 100}, "keys", {"page": "2", "page_size": "100"},
         {"data": [], "page": 2, "page_size": 100, "total": 1}),
        ("usage_summary", {}, "usage/summary", {"group_by": "day"},
         {"group_by": "day", "summary": {"cost": "0.0000000000", "requests": 0}, "data": []}),
        ("usage_summary", {"start": date(2024, 1, 1), "end": "2024-04-01", "group_by": "model"},
         "usage/summary", {"start": "2024-01-01", "end": "2024-04-01", "group_by": "model"},
         {"start": "2024-01-01", "end": "2024-04-01", "data": [{"model": "m", "cost": "1.00"}]}),
        ("usage_summary", {"end": date(2024, 2, 29)}, "usage/summary",
         {"end": "2024-02-29", "group_by": "day"}, {"start": "2024-01-31", "end": "2024-02-29"}),
        ("usage_records", {}, "usage/records", {"page": "1", "page_size": "20"},
         {"data": [], "model": None, "total": 0}),
        ("usage_records", {"start": "2024-02-29", "page": 3, "page_size": 1, "model": "视频/高+清"},
         "usage/records", {"page": "3", "page_size": "1", "model": "视频/高+清", "start": "2024-02-29"},
         {"data": [{"log_id": 13, "error_code": None, "input_tokens": None, "cost": "0.04000"}]}),
        ("usage_records", {"start": "2024-02-29", "end": date(2024, 2, 29)}, "usage/records",
         {"start": "2024-02-29", "end": "2024-02-29", "page": "1", "page_size": "20"}, {"total": 0}),
    ],
)
def test_account_wire_contract(invoke, method, args, route, params, body):
    response = {**body, "future_field": {"nested": None}}
    seen = []

    def handle(request):
        seen.append(request)
        assert request.method == "GET"
        assert request.url.path == "/v1/openapi/" + route
        assert dict(request.url.params) == params
        assert request.content == b""
        assert request.headers["Authorization"] == "Bearer test-account"
        return httpx.Response(200, json=response)

    assert invoke(handle, method, **args) == response
    assert len(seen) == 1


@pytest.mark.parametrize(
    ("method", "kwargs"),
    [
        ("usage_summary", {"group_by": "month"}),
        ("usage_summary", {"start": "2024-01-01", "end": "2024-04-02"}),
        ("usage_records", {"start": "2026-08-02", "end": "2026-08-01"}),
        ("usage_summary", {"end": "2023-02-29"}),
        ("usage_records", {"start": "20251231"}),
        ("usage_summary", {"end": "2026-W02-1"}),
        ("usage_records", {"end": "2026-6-01"}),
        ("usage_summary", {"end": ""}),
        ("usage_records", {"end": datetime(2024, 1, 1, 12)}),
        ("usage_records", {"start": 20240101}),
    ],
)
def test_invalid_parameters_rejected_before_http(invoke, method, kwargs):
    with pytest.raises(ValueError):
        invoke(lambda _: pytest.fail("Invalid query reached the API"), method, **kwargs)


@pytest.mark.parametrize(("status", "code"), [(401, "invalid_api_key"), (403, "platform_openapi_not_enabled")])
def test_account_permission_errors(invoke, status, code):
    def handle(request):
        return httpx.Response(status, headers={"X-Request-Id": "req-1"},
                              json={"error": {"message": "Access denied", "code": code}})

    with pytest.raises(APIError) as error:
        invoke(handle, "balance")
    assert error.value.status_code == status
    assert error.value.code == code
    assert error.value.message == "Access denied"
    assert error.value.request_id == "req-1"


def test_async_queries_keep_credentials_and_filters_separate():
    async def run():
        arrivals = []
        all_arrived = asyncio.Event()

        async def handle(request):
            key = request.headers["Authorization"].removeprefix("Bearer ")
            model = request.url.params["model"]
            arrivals.append((key, model))
            if len(arrivals) == 3:
                all_arrived.set()
            await asyncio.wait_for(all_arrived.wait(), timeout=2)
            return httpx.Response(200, json={"data": [{"account": key, "model": model}]})

        transport = httpx.MockTransport(handle)
        async with AsyncDCMarket("one", transport=transport) as first, AsyncDCMarket("two", transport=transport) as second:
            calls = [first.account.usage_records(model="a"), second.account.usage_records(model="b"),
                     first.account.usage_records(model="c")]
            result = await asyncio.gather(*calls)
        assert [row["data"][0] for row in result] == [
            {"account": "one", "model": "a"}, {"account": "two", "model": "b"},
            {"account": "one", "model": "c"},
        ]

    asyncio.run(run())
