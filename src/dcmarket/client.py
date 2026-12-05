"""HTTP clients for the unified DC Market media API."""

import math
import os
from types import TracebackType
from typing import Any

import httpx

from .account import Account, AsyncAccount
from .errors import APIError, NetworkError, ProtocolError
from .images import AsyncImages, Images
from .models import AsyncModels, Models
from .videos import AsyncVideos, Videos


DEFAULT_BASE_URL = "https://market.dcaidc.com/v1"


def _client_options(api_key: str | None, base_url: str, timeout: float) -> dict[str, Any]:
    key = api_key if api_key is not None else os.getenv("DCMARKET_API_KEY")
    if not key or not key.strip():
        raise ValueError("Set DCMARKET_API_KEY or pass api_key to the client.")
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("timeout must be a finite positive number of seconds")
    url = httpx.URL(base_url)
    if url.scheme not in {"http", "https"} or not url.host or url.query or url.fragment or url.userinfo:
        raise ValueError("base_url must be an absolute HTTP(S) API URL without credentials, query or fragment")
    return {
        "base_url": url,
        "headers": {"Authorization": f"Bearer {key.strip()}", "Accept": "application/json"},
        "timeout": timeout,
        "follow_redirects": False,
    }


def _check_status(response: httpx.Response) -> None:
    if response.is_success:
        return
    message = response.reason_phrase or "Request failed"
    code = None
    try:
        body = response.json()
    except (ValueError, UnicodeError):
        body = None
    if isinstance(body, dict):
        error = body.get("error", body)
        if isinstance(error, dict):
            message = str(error.get("message") or message)
            if error.get("code") is not None:
                code = str(error["code"])
        elif isinstance(error, str) and error:
            message = error
    raise APIError(response.status_code, message, code=code,
                   request_id=response.headers.get("x-request-id"))


def _json_object(response: httpx.Response) -> dict[str, Any]:
    _check_status(response)
    try:
        data = response.json()
    except (ValueError, UnicodeError) as exc:
        raise ProtocolError("Expected a JSON response") from exc
    if not isinstance(data, dict):
        raise ProtocolError("Expected a JSON object")
    return data


def _content_location(response: httpx.Response) -> str:
    if response.status_code not in (301, 302, 303, 307, 308):
        _check_status(response)
        raise ProtocolError("Expected a redirect to the video content")
    location = response.headers.get("location")
    if not location:
        raise ProtocolError("Missing video content URL in redirect")
    try:
        url = response.url.join(location)
    except httpx.InvalidURL as exc:
        raise ProtocolError("Invalid video content URL") from exc
    if url.scheme not in {"http", "https"} or not url.host or url.userinfo:
        raise ProtocolError("Expected an HTTP(S) video content URL")
    return str(url)


class _ClientTimeout:
    _timeout: float

    def _poll_timeout(self, remaining: float) -> float:
        return min(self._timeout, remaining)


class DCMarket(_ClientTimeout):
    """Synchronous DC Market client. Reuse it across requests or use a with block."""

    def __init__(self, api_key: str | None = None, *, base_url: str = DEFAULT_BASE_URL,
                 timeout: float = 300.0, transport: httpx.BaseTransport | None = None) -> None:
        self._timeout = timeout
        self._http = httpx.Client(transport=transport, **_client_options(api_key, base_url, timeout))
        self.images = Images(self)
        self.videos = Videos(self)
        self.models = Models(self)
        self.account = Account(self)

    def _send(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        try:
            return self._http.request(method, path, **kwargs)
        except httpx.RequestError as exc:
            raise NetworkError(f"{method} {path} failed ({type(exc).__name__})") from exc

    def _request(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        return _json_object(self._send(method, path, **kwargs))

    def _redirect_url(self, path: str) -> str:
        return _content_location(self._send("GET", path))

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> "DCMarket":
        return self

    def __exit__(self, exc_type: type[BaseException] | None, exc: BaseException | None,
                 tb: TracebackType | None) -> None:
        self.close()


class AsyncDCMarket(_ClientTimeout):
    """Asyncio DC Market client. Share it between tasks on the same event loop."""

    def __init__(self, api_key: str | None = None, *, base_url: str = DEFAULT_BASE_URL,
                 timeout: float = 300.0, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._timeout = timeout
        self._http = httpx.AsyncClient(transport=transport, **_client_options(api_key, base_url, timeout))
        self.images = AsyncImages(self)
        self.videos = AsyncVideos(self)
        self.models = AsyncModels(self)
        self.account = AsyncAccount(self)

    async def _send(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        try:
            return await self._http.request(method, path, **kwargs)
        except httpx.RequestError as exc:
            raise NetworkError(f"{method} {path} failed ({type(exc).__name__})") from exc

    async def _request(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        return _json_object(await self._send(method, path, **kwargs))

    async def _redirect_url(self, path: str) -> str:
        return _content_location(await self._send("GET", path))

    async def aclose(self) -> None:
        await self._http.aclose()

    async def __aenter__(self) -> "AsyncDCMarket":
        return self

    async def __aexit__(self, exc_type: type[BaseException] | None, exc: BaseException | None,
                        tb: TracebackType | None) -> None:
        await self.aclose()
