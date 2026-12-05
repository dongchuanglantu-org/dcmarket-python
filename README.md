# DC Market Python SDK

**English** · [简体中文](https://github.com/dongchuanglantu-org/dcmarket-python/blob/v0.2.0/README.zh-CN.md)

`dcmarket` is the Python client for the DC Market API. Generate and edit images, create, edit, or extend videos, list available models, and query account balances and usage. The synchronous client (`DCMarket`) and asyncio client (`AsyncDCMarket`) share the same methods and parameters.

## Installation

Requires Python 3.10 or later.

```shell
python -m pip install --upgrade dcmarket
```

## Quickstart

Set your DC Market API key. Both clients read it from the environment.

```shell
export DCMARKET_API_KEY="your-api-key"
```

Call `images.generate()` to generate an image and get its download URL.

```python
from dcmarket import DCMarket

with DCMarket() as dc:
    image = dc.images.generate(
        model="gpt-image-2",
        prompt="A white ceramic mug on a wooden table in soft window light.",
        response_format="url",
    )
    print(image.data[0].url)
```

The call returns when the image is ready. For Base64 output, pass `response_format="b64_json"` and read `image.data[0].b64_json`. Access the full response through `image.raw`.

Both clients use `https://market.dcaidc.com/v1` by default. To configure a client explicitly, pass `api_key`, `base_url`, or a request `timeout` in seconds.

## Edit an image

Pass a `Path` to upload a local file, or a URL string to edit a hosted image. A list supplies multiple reference images. When using a mask, supply it in the same form as the image.

```python
from pathlib import Path
from dcmarket import DCMarket

with DCMarket() as dc:
    edited = dc.images.edit(
        model="gpt-image-2",
        image=Path("mug.png"),
        mask=Path("mask.png"),
        prompt="Make the mug navy blue. Keep the handle white.",
    )
    print(edited.data[0].url)
```

## Generate and download a video

This example uses `gpt-image-2` to generate a product photo and change the mug's color. It passes the edited image to `grok-imagine-video-1.5` and downloads a five-second vertical video as `mug.mp4`.

To use reference audio, set `AUDIO_URL` to an audio file the model can fetch. The example then selects the Seedance model shown below. Your API key needs access to the selected model.

```python
import os
from pathlib import Path

import httpx
from dcmarket import AspectRatio, DCMarket, Resolution, VideoTask


def submit_video(dc: DCMarket, audio_url: str | None = None) -> VideoTask:
    """Generate a product image, edit its color and submit it as the video reference."""
    image = dc.images.generate(
        model="gpt-image-2",
        prompt="A white ceramic mug on a wooden table, photographed from the front.",
        response_format="url",
    )
    image_url = image.data[0].url
    if not image_url:
        raise ValueError("The image response did not contain a reference URL")

    edited = dc.images.edit(
        model="gpt-image-2", image=image_url,
        prompt="Make the body navy blue and keep the handle white.", response_format="url",
    )
    reference_url = edited.data[0].url
    if not reference_url:
        raise ValueError("The edited image response did not contain a reference URL")

    return dc.videos.generate(
        model="doubao-seedance-2-0-260128-max" if audio_url else "grok-imagine-video-1.5",
        prompt="Slowly orbit the mug in the reference image. Keep the navy body and white handle.",
        reference_images=[reference_url],
        reference_audios=[audio_url] if audio_url else None,
        generate_audio=True if audio_url else None,
        duration=5,
        resolution=Resolution.P720,
        aspect_ratio=AspectRatio.R9_16,
    )


if __name__ == "__main__":
    with DCMarket() as dc:
        task = submit_video(dc, os.getenv("AUDIO_URL"))
        print("Task ID:", task.id, flush=True)
        video = task.wait(timeout=600, poll_interval=5)
        url = video.url or dc.videos.content_url(task.id)

    # Use the signed URL directly. The storage host does not need the platform key.
    with httpx.stream("GET", url, follow_redirects=True, timeout=60) as response:
        response.raise_for_status()
        with Path("mug.mp4").open("wb") as output:
            for chunk in response.iter_bytes():
                output.write(chunk)
```

### Video parameters

| Parameter | Description |
| --- | --- |
| `resolution`, `aspect_ratio`, `size` | Presets such as `Resolution.P720` and `AspectRatio.R9_16`, plain strings such as `"16:9"`, or a pixel size such as `size="1280x720"` |
| `first_frame_image`, `last_frame_image` | One image URL per frame, or a data URI where supported |
| `reference_images`, `reference_videos`, `reference_audios` | Ordered lists of media URLs. Order matters for prompts that refer to numbered inputs |
| `duration`, `generate_audio`, `seed`, `watermark` | Duration in seconds, output audio, random seed, and watermark setting. Support varies by model |
| `extra_body` | Additional model-specific JSON fields |

To edit footage, call `dc.videos.edit(model=..., video=source_url, prompt=...)`. To extend it, use `dc.videos.extend(model=..., video=source_url, prompt=..., duration=5)`. In an extension, `duration` counts the **additional** seconds. Both methods return a task.

## Async usage

Use `async with AsyncDCMarket()` and await API calls and `task.wait()`. This example reads the reference image URL from `IMAGE_URL` and an optional audio URL from `AUDIO_URL`.

```python
import asyncio
import os
from pathlib import Path

import httpx
from dcmarket import AspectRatio, AsyncDCMarket, Resolution


async def main(image_url: str, audio_url: str | None = None) -> None:
    """Animate the reference image, wait for completion and download the video."""
    async with AsyncDCMarket() as dc:
        task = await dc.videos.generate(
            model="doubao-seedance-2-0-260128-max" if audio_url else "grok-imagine-video-1.5",
            prompt="Slowly orbit the mug in the reference image. Keep the design intact.",
            reference_images=[image_url], reference_audios=[audio_url] if audio_url else None,
            generate_audio=True if audio_url else None, duration=5,
            resolution=Resolution.P720, aspect_ratio=AspectRatio.R9_16,
        )
        print("Task ID:", task.id, flush=True)
        video = await task.wait(timeout=600)
        url = video.url or await dc.videos.content_url(task.id)

    async with httpx.AsyncClient(follow_redirects=True, timeout=60) as http:
        async with http.stream("GET", url) as response:
            response.raise_for_status()
            with Path("mug-async.mp4").open("wb") as output:
                async for chunk in response.aiter_bytes():
                    await asyncio.to_thread(output.write, chunk)


if __name__ == "__main__":
    asyncio.run(main(os.environ["IMAGE_URL"], os.getenv("AUDIO_URL")))
```

## List and retrieve models

List models visible to your API key or look up an individual model by its platform ID. Both methods return dictionaries with the service's original fields.

```python
from dcmarket import DCMarket

with DCMarket() as dc:
    models = dc.models.list()["data"]
    for model in models:
        print(model["id"])
    if models:
        print(dc.models.get(models[0]["id"]))
```

## Account balance, keys, and usage

In the console, enable account queries for your API key under **API Key 管理 → 访问 & 安全 → OpenAPI 查询**. These queries cover the account that owns the key, including usage across all its keys. If access is disabled, the API returns HTTP 403 with code `platform_openapi_not_enabled`.

```python
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from dcmarket import DCMarket

end = datetime.now(timezone(timedelta(hours=8))).date()
start = end - timedelta(days=6)
with DCMarket() as dc:
    balance = dc.account.balance()
    print("Available balance:", Decimal(balance["available"]))
    keys = dc.account.keys(page=1, page_size=20)
    print("Keys on this page:", [item["key_prefix"] for item in keys["data"]])
    summary = dc.account.usage_summary(start=start, end=end, group_by="model")
    print("Total cost:", Decimal(summary["summary"]["cost"]))
    records = dc.account.usage_records(start=start, end=end, page=1, page_size=20)
    print("Usage records on this page:", len(records["data"]))
```

| Field or parameter | Description |
| --- | --- |
| Amounts | Decimal strings in yuan. Pass them directly to `Decimal` for arithmetic. |
| Dates | `start` and `end` accept `datetime.date` objects or `YYYY-MM-DD` strings. Ranges include both endpoints, up to 92 days. By default, `end` is today in UTC+8 and `start` is 30 days earlier. Response timestamps use `YYYY-MM-DD HH:mm:ss` in UTC+8. |
| Usage | Group by day (`group_by="day"`) or by model (`group_by="model"`). Records are ordered newest first. Pass `model` to filter by exact model ID. |
| Pagination | Keys and usage records use 1-based pagination, with 20 items per page by default and a maximum of 100. The key list includes prefixes, status, and quotas. |

## Resume a task and handle errors

Save `task.id` as soon as submission returns. After a restart or local timeout, resume with the same ID. Cancelling an async waiter leaves the submitted job running on the platform.

```python
import sys
from dcmarket import DCMarket, TaskFailedError, TaskTimeoutError

with DCMarket() as dc:
    task = dc.videos.get(sys.argv[1])  # Pass the saved task ID on the command line.
    try:
        video = task.wait(timeout=600)
        print(video.url or dc.videos.content_url(task.id))
    except TaskTimeoutError:
        print("Still waiting. Check again with task ID", task.id)
    except TaskFailedError as exc:
        print("Generation failed:", exc.task_id, exc.code, exc.message)
```

An `APIError` includes the HTTP `status_code`, service `code`, and `request_id` when available. On deployments that require identity verification, HTTP 403 with code `realname_required` means the account owner must complete verification. A `NetworkError` may occur after the API accepts a video submission. Check the account's usage records before submitting again.

In the synchronous client, `wait()` checks its deadline after the current network read completes. A slow response can extend the wait beyond the polling deadline.

## Examples

The [synchronous script](https://github.com/dongchuanglantu-org/dcmarket-python/blob/v0.2.0/examples/product_video.py) and [asyncio script](https://github.com/dongchuanglantu-org/dcmarket-python/blob/v0.2.0/examples/product_video_async.py) edit the generated image and download to a temporary file before replacing the output. Use `--video-model` to choose another enabled model. Run these commands from the repository root.

```shell
python examples/product_video.py --video-model grok-imagine-video-1.5 --output mug.mp4
python examples/product_video_async.py --audio-url "${AUDIO_URL:?set AUDIO_URL to a public audio URL}" --output mug-async.mp4
python examples/product_video.py --resume "${TASK_ID:?set TASK_ID to the saved task ID}" --output mug.mp4
```

## License

[Apache License 2.0](https://github.com/dongchuanglantu-org/dcmarket-python/blob/v0.2.0/LICENSE).
