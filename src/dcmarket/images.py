"""Image generation and editing through the unified image API."""

from __future__ import annotations

import asyncio
import mimetypes
from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, TypeVar

import httpx

from .errors import ProtocolError

if TYPE_CHECKING:
    from .client import AsyncDCMarket, DCMarket

ImageInput = str | Path | Sequence[str | Path]
_T = TypeVar("_T")


@dataclass(frozen=True)
class ImageData:
    url: str | None = None
    b64_json: str | None = None
    mime_type: str | None = None


class ImageResult:
    def __init__(self, raw: dict[str, Any]):
        items = raw.get("data")
        if not isinstance(items, list) or not items:
            raise ProtocolError("Image response has no data array or images")
        self.raw = raw
        self.data: list[ImageData] = []
        for item in items:
            if not isinstance(item, dict):
                raise ProtocolError("Invalid image data item")
            url, b64 = item.get("url"), item.get("b64_json")
            if not (isinstance(url, str) and url or isinstance(b64, str) and b64):
                raise ProtocolError("Image data item has no URL or base64 content")
            self.data.append(ImageData(url, b64, item.get("mime_type")))


def _payload(model: str, prompt: str, options: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(model, str) or not model.strip():
        raise ValueError("model must be a nonempty string")
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("prompt must be a nonempty string")
    return {"model": model, "prompt": prompt, **{k: v for k, v in options.items() if v is not None}}


def _edit_inputs(
    payload: dict[str, Any], image: ImageInput, mask: str | Path | None
) -> list[tuple[str, Path]]:
    references: list[str | Path]
    if isinstance(image, (str, Path)):
        references = [image]
    elif isinstance(image, Sequence) and not isinstance(image, (bytes, bytearray)):
        references = list(image)
    else:
        raise TypeError("image must be a string, a Path, or a sequence of images")
    if not references:
        raise ValueError("image must include at least one reference")
    parts = [("image", item) for item in references]
    if mask is not None:
        parts.append(("mask", mask))
    urls = [item for _, item in parts if isinstance(item, str)]
    if len(urls) == len(parts):
        if any(not item.strip() for item in urls):
            raise ValueError("image and mask references must be nonempty")
        payload["image"] = image if isinstance(image, str) else references
        if mask is not None:
            payload["mask"] = mask
        return []
    paths = [(name, item) for name, item in parts if isinstance(item, Path)]
    if len(paths) != len(parts):
        raise TypeError("use only URL/base64 strings or only Path objects for image and mask")
    return paths


def _open_upload(stack: ExitStack, payload: dict[str, Any], parts: list[tuple[str, Path]]) -> httpx.Request:
    files = []
    for name, path in parts:
        stream = stack.enter_context(path.open("rb"))
        mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        files.append((name, (path.name, stream, mime)))
    return httpx.Request("POST", "images/edits", data=payload, files=files)


async def _file_io(operation: Callable[..., _T], *args: Any) -> _T:
    # A cancelled executor future can leave the worker reading a file we are about to close.
    worker = asyncio.create_task(asyncio.to_thread(operation, *args))
    try:
        return await asyncio.shield(worker)
    except asyncio.CancelledError:
        while not worker.done():
            try:
                await asyncio.shield(worker)
            except asyncio.CancelledError:
                continue
        raise


async def _chunks(request: httpx.Request) -> AsyncIterator[bytes]:
    assert isinstance(request.stream, httpx.SyncByteStream)
    chunks = iter(request.stream)
    while (chunk := await _file_io(next, chunks, None)) is not None:
        yield chunk


class Images:
    def __init__(self, client: DCMarket):
        self._client = client

    def generate(self, *, model: str, prompt: str, **options: Any) -> ImageResult:
        """Generate images and return URLs or base64 content."""
        payload = _payload(model, prompt, options)
        return ImageResult(self._client._request("POST", "images/generations", json=payload))

    def edit(
        self, *, model: str, prompt: str, image: ImageInput,
        mask: str | Path | None = None, **options: Any,
    ) -> ImageResult:
        """Edit URL/base64 strings or upload local Path objects, including an optional mask."""
        payload = _payload(model, prompt, options)
        parts = _edit_inputs(payload, image, mask)
        if not parts:
            return ImageResult(self._client._request("POST", "images/edits", json=payload))
        with ExitStack() as stack:
            upload = _open_upload(stack, payload, parts)
            raw = self._client._request("POST", "images/edits", headers=upload.headers, content=upload.stream)
            return ImageResult(raw)


class AsyncImages:
    def __init__(self, client: AsyncDCMarket):
        self._client = client

    async def generate(self, *, model: str, prompt: str, **options: Any) -> ImageResult:
        """Generate images and return URLs or base64 content."""
        payload = _payload(model, prompt, options)
        return ImageResult(await self._client._request("POST", "images/generations", json=payload))

    async def edit(
        self, *, model: str, prompt: str, image: ImageInput,
        mask: str | Path | None = None, **options: Any,
    ) -> ImageResult:
        """Edit URL/base64 strings or stream local files with nonblocking disk reads."""
        payload = _payload(model, prompt, options)
        parts = _edit_inputs(payload, image, mask)
        if not parts:
            return ImageResult(await self._client._request("POST", "images/edits", json=payload))
        with ExitStack() as stack:
            upload = await _file_io(_open_upload, stack, payload, parts)
            raw = await self._client._request(
                "POST", "images/edits", headers=upload.headers, content=_chunks(upload)
            )
            return ImageResult(raw)
