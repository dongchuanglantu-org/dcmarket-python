# DC Market Python SDK

**English** · [简体中文](README.zh-CN.md)

Generate and edit images, then use them as references for video. The `dcmarket` package provides a synchronous client (`DCMarket`) and an asyncio client (`AsyncDCMarket`) with the same methods and parameters.

## Installation

Requires Python 3.10 or later.

```shell
python -m pip install dcmarket
export DCMARKET_API_KEY="your-platform-api-key"
```

PyPI version 0.1.0 provides image and video operations. To use the model and account queries shown below, install the SDK from the repository root.

```shell
python -m pip install .
```

Both clients read `DCMARKET_API_KEY` and default to `https://market.dcaidc.com/v1`. You can pass `api_key`, `base_url` and a request `timeout` in seconds when creating a client. Use models enabled for your account. On deployments that require real-name verification, the account owner must complete verification before calling the API. An unverified account receives HTTP 403 with code `realname_required`.

## Generate your first image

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

Image calls return the result directly. To receive base64 data, request `response_format="b64_json"` and read `image.data[0].b64_json`. The full response is available as `image.raw`.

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

Save this example as `make_video.py` and run `python make_video.py`. It generates a white mug, edits the body to navy blue, then animates the edited image into a five-second vertical video saved as `mug.mp4`. By default it uses `grok-imagine-video-1.5`. If you set `AUDIO_URL` to a publicly accessible audio file, the example selects `doubao-seedance-2-0-260128-max` for audio guidance. Your account needs access to the selected model.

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

| Video input | Accepted form |
| --- | --- |
| `resolution`, `aspect_ratio`, `size` | Presets such as `Resolution.P720` and `AspectRatio.R9_16`, plain strings such as `"16:9"`, or a pixel size such as `size="1280x720"` |
| `first_frame_image`, `last_frame_image` | One image URL per frame, or a data URI where supported |
| `reference_images`, `reference_videos`, `reference_audios` | Ordered lists of media URLs. Order matters for prompts that refer to numbered inputs |
| `duration`, `generate_audio`, `seed`, `watermark` | Duration in seconds, output audio, random seed, and watermark setting. Support varies by model |
| `extra_body` | Additional model-specific JSON fields |

To edit footage, call `dc.videos.edit(model=..., video=source_url, prompt=...)`. To extend it, use `dc.videos.extend(model=..., video=source_url, prompt=..., duration=5)`. In an extension, `duration` counts the **additional** seconds. Both methods return a task.

## Asyncio

Set `IMAGE_URL` to a reference image the model can fetch. Optionally set `AUDIO_URL` to a reference audio file. This example follows the same model selection as the synchronous example and saves the result as `mug-async.mp4`.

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

## Model discovery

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

## Account balance, keys and usage

In the console, open **API Key 管理 → 访问 & 安全 → OpenAPI 查询** and enable access for the API key used for these queries. If the switch is off, the service returns HTTP 403 with code `platform_openapi_not_enabled`. Results cover the account that owns the key, including usage across its keys. The key listing returns metadata such as prefixes and quotas.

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

Amounts are in yuan. Pass the returned strings directly to `Decimal` for arithmetic. Response timestamps use `YYYY-MM-DD HH:mm:ss` in UTC+8.

Supply Python dates or `YYYY-MM-DD` strings for usage queries. The range includes both endpoints, up to 92 days. By default, `end` is today in UTC+8 and `start` is 30 days before `end`. Group a summary by day or model, and pass `model=` to filter records by exact model ID. Records are ordered newest first. Keys and records use 1-based pagination, with 20 items per page by default and a maximum of 100. With `AsyncDCMarket`, await each model or account call.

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

An `APIError` includes the HTTP `status_code`, service `code`, and `request_id` when available. A `NetworkError` during submission can occur after the platform accepts the job. The SDK does not automatically resubmit a paid request. In the sync client, a response that keeps delivering small chunks can delay the return from `wait()` past its polling deadline.

## Runnable examples

The [synchronous script](examples/product_video.py) and [asyncio script](examples/product_video_async.py) edit the generated image and download to a temporary file before replacing the output. Use `--video-model` to choose another enabled model. Run these commands from the repository root.

```shell
python examples/product_video.py --video-model grok-imagine-video-1.5 --output mug.mp4
python examples/product_video_async.py --audio-url "${AUDIO_URL:?set AUDIO_URL to a public audio URL}" --output mug-async.mp4
python examples/product_video.py --resume "${TASK_ID:?set TASK_ID to the saved task ID}" --output mug.mp4
```

## License

[Apache License 2.0](LICENSE).
