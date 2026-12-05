"""Unified video generation, editing, extension and task lookup."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from math import isfinite
from time import monotonic, sleep
from typing import TYPE_CHECKING, Any
from urllib.parse import quote

import httpx

from .errors import NetworkError, ProtocolError, TaskFailedError, TaskTimeoutError
from .types import AspectRatio, Resolution

if TYPE_CHECKING:
    from .client import AsyncDCMarket, DCMarket

Media = str | Mapping[str, Any]
MediaList = Sequence[Media]


def _task_path(task_id: str) -> str:
    if (
        not isinstance(task_id, str)
        or not task_id.strip()
        or task_id in (".", "..")
        or "/" in task_id
        or "\\" in task_id
    ):
        raise ValueError("task_id must be a nonempty, single path segment")
    return "videos/" + quote(task_id, safe="")


def _media_object(media: Media) -> dict[str, Any]:
    if isinstance(media, str) and media.strip():
        return {"url": media}
    if isinstance(media, Mapping) and isinstance(media.get("url"), str) and media["url"].strip():
        return dict(media)
    raise ValueError("Expected a media URL or an object with a nonempty 'url'")


def _body(extra_body: Mapping[str, Any] | None, **fields: Any) -> dict[str, Any]:
    body = {name: value for name, value in fields.items() if value is not None}
    for name in ("reference_images", "reference_videos", "reference_audios"):
        if name in body:
            items = body[name]
            if isinstance(items, (str, bytes)) or not isinstance(items, Sequence):
                raise ValueError(f"{name} must be a sequence of URLs or media objects")
            body[name] = [_media_object(item) for item in items]
    if "video" in body:
        body["video"] = _media_object(body["video"])
    if extra_body is not None:
        conflicts = body.keys() & extra_body.keys()
        if conflicts:
            raise ValueError("extra_body duplicates fields: " + ", ".join(sorted(conflicts)))
        body.update(extra_body)
    return body


class _Task:
    def __init__(self, raw: dict[str, Any], expected_id: str | None) -> None:
        self.raw = raw
        task_id = raw.get("id")
        if not isinstance(task_id, str) or not task_id.strip():
            raise ProtocolError("Video response is missing its task ID")
        try:
            self._path = _task_path(task_id)
        except ValueError as exc:
            raise ProtocolError("Video response contains an invalid task ID") from exc
        if expected_id is not None and task_id != expected_id:
            raise ProtocolError("Video response ID does not match the requested task")
        self._id = task_id
        self._from_submit = expected_id is None
        if not isinstance(self.status, str) or not self.status.strip():
            raise ProtocolError("Video response is missing its task status")

    @property
    def id(self) -> str:
        return self._id

    @property
    def status(self) -> str:
        return self.raw["status"] if "status" in self.raw else ""

    @property
    def url(self) -> str | None:
        return self.raw.get("url")

    def _finished(self) -> bool:
        if self.status == "failed":
            raise TaskFailedError(self.raw)
        if self.status == "completed":
            # Submission responses can omit the signed URL even after completion.
            return bool(self.url) or not self._from_submit
        if self.status not in ("queued", "in_progress"):
            raise ProtocolError(f"Unexpected video task status: {self.status!r}")
        return False

    def _update(self, new: _Task) -> None:
        self.raw = new.raw
        self._from_submit = False


def _deadline(timeout: float, poll_interval: float) -> float:
    if not isfinite(timeout) or timeout <= 0:
        raise ValueError("timeout must be finite and positive")
    if not isfinite(poll_interval) or poll_interval <= 0:
        raise ValueError("poll_interval must be finite and positive")
    return monotonic() + timeout


def _remaining(deadline: float, task_id: str) -> float:
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise TaskTimeoutError(task_id)
    return remaining


@contextmanager
def _poll_budget(deadline: float, task_id: str) -> Iterator[float]:
    try:
        yield _remaining(deadline, task_id)
    except NetworkError as exc:
        if isinstance(exc.__cause__, httpx.TimeoutException) and monotonic() >= deadline:
            raise TaskTimeoutError(task_id) from exc
        raise
    # A response may arrive after the deadline. Keep its snapshot for a later wait.
    _remaining(deadline, task_id)


class VideoTask(_Task):
    """Video task snapshot with synchronous polling."""

    def __init__(
        self, client: DCMarket, raw: dict[str, Any], expected_id: str | None = None
    ) -> None:
        super().__init__(raw, expected_id)
        self._client = client

    def wait(self, *, timeout: float = 600, poll_interval: float = 5) -> VideoTask:
        """Wait for completion. After a timeout, the same task ID can be queried again."""
        deadline = _deadline(timeout, poll_interval)
        while not self._finished():
            with _poll_budget(deadline, self.id) as remaining:
                raw = self._client._request(
                    "GET", self._path, timeout=self._client._poll_timeout(remaining)
                )
                self._update(VideoTask(self._client, raw, self.id))
            if not self._finished():
                sleep(min(poll_interval, _remaining(deadline, self.id)))
        return self


class Videos:
    """Synchronous access to the unified video endpoints."""

    def __init__(self, client: DCMarket) -> None:
        self._client = client

    def generate(
        self,
        *,
        model: str,
        prompt: str | None = None,
        duration: int | None = None,
        resolution: Resolution | str | None = None,
        aspect_ratio: AspectRatio | str | None = None,
        size: str | None = None,
        first_frame_image: str | None = None,
        last_frame_image: str | None = None,
        reference_images: MediaList | None = None,
        reference_videos: MediaList | None = None,
        reference_audios: MediaList | None = None,
        generate_audio: bool | None = None,
        seed: int | None = None,
        watermark: bool | None = None,
        metadata: Mapping[str, Any] | None = None,
        draft_task: str | Mapping[str, Any] | None = None,
        extra_body: Mapping[str, Any] | None = None,
    ) -> VideoTask:
        """Submit one task. Model-specific parameters go in extra_body."""
        body = _body(
            extra_body, model=model, prompt=prompt, duration=duration, resolution=resolution,
            aspect_ratio=aspect_ratio, size=size, first_frame_image=first_frame_image,
            last_frame_image=last_frame_image, reference_images=reference_images,
            reference_videos=reference_videos, reference_audios=reference_audios,
            generate_audio=generate_audio, seed=seed, watermark=watermark,
            metadata=metadata, draft_task=draft_task,
        )
        raw = self._client._request("POST", "videos", json=body)
        return VideoTask(self._client, raw)

    def edit(
        self, *, model: str, prompt: str, video: Media,
        reference_images: MediaList | None = None, extra_body: Mapping[str, Any] | None = None,
    ) -> VideoTask:
        """Edit a source video supplied as a public URL or an object with a URL field."""
        body = _body(
            extra_body, model=model, prompt=prompt, video=video, reference_images=reference_images
        )
        raw = self._client._request("POST", "videos/edits", json=body)
        return VideoTask(self._client, raw)

    def extend(
        self, *, model: str, prompt: str, video: Media, duration: int | None = None,
        extra_body: Mapping[str, Any] | None = None,
    ) -> VideoTask:
        """Extend a video. Models may require an explicit duration in seconds."""
        body = _body(extra_body, model=model, prompt=prompt, video=video, duration=duration)
        raw = self._client._request("POST", "videos/extensions", json=body)
        return VideoTask(self._client, raw)

    def get(self, task_id: str) -> VideoTask:
        """Fetch a fresh task snapshot by its platform task ID."""
        raw = self._client._request("GET", _task_path(task_id))
        return VideoTask(self._client, raw, task_id)

    def content_url(self, task_id: str) -> str:
        """Get the signed download URL for a completed video."""
        return self._client._redirect_url(_task_path(task_id) + "/content")


class AsyncVideoTask(_Task):
    """Video task snapshot with asynchronous polling."""

    def __init__(
        self, client: AsyncDCMarket, raw: dict[str, Any], expected_id: str | None = None
    ) -> None:
        super().__init__(raw, expected_id)
        self._client = client

    async def wait(self, *, timeout: float = 600, poll_interval: float = 5) -> AsyncVideoTask:
        """Wait for completion. After a timeout, the same task ID can be queried again."""
        deadline = _deadline(timeout, poll_interval)
        while not self._finished():
            with _poll_budget(deadline, self.id) as remaining:
                try:
                    raw = await asyncio.wait_for(
                        self._client._request(
                            "GET", self._path, timeout=self._client._poll_timeout(remaining)
                        ),
                        timeout=remaining,
                    )
                except asyncio.TimeoutError as exc:
                    raise TaskTimeoutError(self.id) from exc
                self._update(AsyncVideoTask(self._client, raw, self.id))
            if not self._finished():
                await asyncio.sleep(min(poll_interval, _remaining(deadline, self.id)))
        return self


class AsyncVideos:
    """Asynchronous access to the unified video endpoints."""

    def __init__(self, client: AsyncDCMarket) -> None:
        self._client = client

    async def generate(
        self,
        *,
        model: str,
        prompt: str | None = None,
        duration: int | None = None,
        resolution: Resolution | str | None = None,
        aspect_ratio: AspectRatio | str | None = None,
        size: str | None = None,
        first_frame_image: str | None = None,
        last_frame_image: str | None = None,
        reference_images: MediaList | None = None,
        reference_videos: MediaList | None = None,
        reference_audios: MediaList | None = None,
        generate_audio: bool | None = None,
        seed: int | None = None,
        watermark: bool | None = None,
        metadata: Mapping[str, Any] | None = None,
        draft_task: str | Mapping[str, Any] | None = None,
        extra_body: Mapping[str, Any] | None = None,
    ) -> AsyncVideoTask:
        """Submit one task. Model-specific parameters go in extra_body."""
        body = _body(
            extra_body, model=model, prompt=prompt, duration=duration, resolution=resolution,
            aspect_ratio=aspect_ratio, size=size, first_frame_image=first_frame_image,
            last_frame_image=last_frame_image, reference_images=reference_images,
            reference_videos=reference_videos, reference_audios=reference_audios,
            generate_audio=generate_audio, seed=seed, watermark=watermark,
            metadata=metadata, draft_task=draft_task,
        )
        raw = await self._client._request("POST", "videos", json=body)
        return AsyncVideoTask(self._client, raw)

    async def edit(
        self, *, model: str, prompt: str, video: Media,
        reference_images: MediaList | None = None, extra_body: Mapping[str, Any] | None = None,
    ) -> AsyncVideoTask:
        """Edit a source video supplied as a public URL or an object with a URL field."""
        body = _body(
            extra_body, model=model, prompt=prompt, video=video, reference_images=reference_images
        )
        raw = await self._client._request("POST", "videos/edits", json=body)
        return AsyncVideoTask(self._client, raw)

    async def extend(
        self, *, model: str, prompt: str, video: Media, duration: int | None = None,
        extra_body: Mapping[str, Any] | None = None,
    ) -> AsyncVideoTask:
        """Extend a video. Models may require an explicit duration in seconds."""
        body = _body(extra_body, model=model, prompt=prompt, video=video, duration=duration)
        raw = await self._client._request("POST", "videos/extensions", json=body)
        return AsyncVideoTask(self._client, raw)

    async def get(self, task_id: str) -> AsyncVideoTask:
        """Fetch a fresh task snapshot by its platform task ID."""
        raw = await self._client._request("GET", _task_path(task_id))
        return AsyncVideoTask(self._client, raw, task_id)

    async def content_url(self, task_id: str) -> str:
        """Get the signed download URL for a completed video."""
        return await self._client._redirect_url(_task_path(task_id) + "/content")
