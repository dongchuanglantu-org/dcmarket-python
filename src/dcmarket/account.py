"""Read-only queries for the account that owns the authenticated API key."""

from __future__ import annotations

from datetime import date, datetime
from typing import TYPE_CHECKING, Any, Literal

if TYPE_CHECKING:
    from .client import AsyncDCMarket, DCMarket


def _calendar_date(name: str, value: str | date) -> date:
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, str):
        try:
            parsed = date.fromisoformat(value)
        except ValueError:
            pass
        else:
            if parsed.isoformat() == value:
                return parsed
    raise ValueError(f"{name} must be a date or a YYYY-MM-DD string")


def _date_params(start: str | date | None, end: str | date | None) -> dict[str, str]:
    dates = {
        name: _calendar_date(name, value)
        for name, value in (("start", start), ("end", end))
        if value is not None
    }
    if "start" in dates and "end" in dates:
        days = (dates["end"] - dates["start"]).days + 1
        if not 1 <= days <= 92:
            raise ValueError("Date range must cover 1 to 92 days, including start and end")
    return {name: day.isoformat() for name, day in dates.items()}


def _summary_params(
    start: str | date | None, end: str | date | None, group_by: Literal["day", "model"]
) -> dict[str, str]:
    if group_by not in ("day", "model"):
        raise ValueError("group_by must be 'day' or 'model'")
    return {**_date_params(start, end), "group_by": group_by}


def _records_params(
    start: str | date | None, end: str | date | None, model: str | None, page: int, page_size: int
) -> dict[str, str | int]:
    params: dict[str, str | int] = {**_date_params(start, end), "page": page, "page_size": page_size}
    if model is not None:
        params["model"] = model
    return params


class Account:
    """Account queries for keys with platform OpenAPI access enabled."""

    def __init__(self, client: DCMarket) -> None:
        self._client = client

    def balance(self) -> dict[str, Any]:
        """Return the account's balance and credit amounts as supplied by the API."""
        return self._client._request("GET", "openapi/balance")

    def keys(self, *, page: int = 1, page_size: int = 20) -> dict[str, Any]:
        """List one page of the account's key metadata."""
        return self._client._request("GET", "openapi/keys", params={"page": page, "page_size": page_size})

    def usage_summary(
        self, *, start: str | date | None = None, end: str | date | None = None,
        group_by: Literal["day", "model"] = "day",
    ) -> dict[str, Any]:
        """Aggregate usage by day or model for an inclusive date range (up to 92 days)."""
        return self._client._request("GET", "openapi/usage/summary", params=_summary_params(start, end, group_by))

    def usage_records(
        self, *, start: str | date | None = None, end: str | date | None = None,
        model: str | None = None, page: int = 1, page_size: int = 20,
    ) -> dict[str, Any]:
        """List one page of usage records, optionally filtered by date and model."""
        params = _records_params(start, end, model, page, page_size)
        return self._client._request("GET", "openapi/usage/records", params=params)


class AsyncAccount:
    """Asyncio account queries for keys with platform OpenAPI access enabled."""

    def __init__(self, client: AsyncDCMarket) -> None:
        self._client = client

    async def balance(self) -> dict[str, Any]:
        """Return the account's balance and credit amounts as supplied by the API."""
        return await self._client._request("GET", "openapi/balance")

    async def keys(self, *, page: int = 1, page_size: int = 20) -> dict[str, Any]:
        """List one page of the account's key metadata."""
        return await self._client._request("GET", "openapi/keys", params={"page": page, "page_size": page_size})

    async def usage_summary(
        self, *, start: str | date | None = None, end: str | date | None = None,
        group_by: Literal["day", "model"] = "day",
    ) -> dict[str, Any]:
        """Aggregate usage by day or model for an inclusive date range (up to 92 days)."""
        params = _summary_params(start, end, group_by)
        return await self._client._request("GET", "openapi/usage/summary", params=params)

    async def usage_records(
        self, *, start: str | date | None = None, end: str | date | None = None,
        model: str | None = None, page: int = 1, page_size: int = 20,
    ) -> dict[str, Any]:
        """List one page of usage records, optionally filtered by date and model."""
        params = _records_params(start, end, model, page, page_size)
        return await self._client._request("GET", "openapi/usage/records", params=params)
