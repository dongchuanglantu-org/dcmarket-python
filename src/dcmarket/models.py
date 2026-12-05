"""同步和异步模型查询。Model discovery for the DC Market API."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any
from urllib.parse import quote

if TYPE_CHECKING:
    from .client import AsyncDCMarket, DCMarket


def _model_path(model_id: str) -> str:
    if (
        not isinstance(model_id, str)
        or not model_id.strip()
        or model_id in (".", "..")
        or "/" in model_id
        or "\\" in model_id
    ):
        raise ValueError("model_id must be a nonempty, single path segment")
    return "models/" + quote(model_id, safe="")


class Models:
    """Synchronous access to the models visible to this API key."""

    def __init__(self, client: DCMarket) -> None:
        self._client = client

    def list(self) -> dict[str, Any]:
        """获取模型列表。The returned object's `data` field contains the models."""
        return self._client._request("GET", "models")

    def get(self, model_id: str) -> dict[str, Any]:
        """按模型 ID 查询。Return the model object with its server-supplied fields."""
        return self._client._request("GET", _model_path(model_id))


class AsyncModels:
    """Asynchronous access to the models visible to this API key."""

    def __init__(self, client: AsyncDCMarket) -> None:
        self._client = client

    async def list(self) -> dict[str, Any]:
        """获取模型列表。The returned object's `data` field contains the models."""
        return await self._client._request("GET", "models")

    async def get(self, model_id: str) -> dict[str, Any]:
        """按模型 ID 查询。Return the model object with its server-supplied fields."""
        return await self._client._request("GET", _model_path(model_id))
