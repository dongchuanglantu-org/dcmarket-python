# DC Market Python SDK

[English](README.md) · 简体中文

DC Market 的 Python SDK，可生成和编辑图片，也可提交、查询、编辑或延长视频任务。支持同步调用和 asyncio。

## 安装与鉴权

需要 Python 3.10 或更高版本。安装包后，将平台 API Key 设为环境变量。

```bash
python -m pip install dcmarket
export DCMARKET_API_KEY="你的平台 API Key"
```

`DCMarket()` 和 `AsyncDCMarket()` 默认读取该变量，连接 `https://market.dcaidc.com/v1`。也可以在创建客户端时传入 `api_key`、`base_url` 和以秒为单位的请求超时 `timeout`。示例中的模型需要在你的账号下可用。

PyPI 版本 `0.1.0` 提供图片和视频接口。模型目录与账户查询正在仓库版中开发。要运行这两部分示例，请先在本地仓库根目录执行 `python -m pip install .`。

## 快速开始

```python
from dcmarket import DCMarket

with DCMarket() as dc:
    photo = dc.images.generate(
        model="gpt-image-2", prompt="窗边木桌上的白瓷咖啡杯", response_format="url"
    )
    print(photo.data[0].url)
```

图片接口会等到生成完成再返回。默认从 `.url` 取图；传入 `response_format="b64_json"` 时，从 `.b64_json` 读取 Base64 字符串。完整响应保存在 `photo.raw`。

## 编辑本地图片

用 `pathlib.Path` 指定本地文件。下面的例子需要当前目录里有原图 `mug.png` 和蒙版 `mask.png`。

```python
from pathlib import Path

from dcmarket import DCMarket

with DCMarket() as dc:
    edited = dc.images.edit(
        model="gpt-image-2",
        prompt="把杯身改为深蓝色，保留白色把手。",
        image=Path("mug.png"),
        mask=Path("mask.png"),
    )
    print(edited.data[0].url)
```

蒙版可省略。多张参考图按顺序传入列表，如 `[Path("front.png"), Path("side.png")]`。使用远程素材时，把 URL 或 Base64 字符串传给 `image` 和 `mask`。同一请求中的素材需要全部使用路径，或全部使用字符串。

## 从参考图生成视频

把下面的脚本命名为 `make_video.py`，运行 `python make_video.py`。脚本会生成咖啡杯商品图，修改杯身颜色，再用编辑后的图制作 5 秒竖屏视频，保存为 `mug.mp4`。要加入参考音频，可将模型能访问的音频 URL 设为环境变量 `AUDIO_URL`。

默认采用已实测的组合：`gpt-image-2` 生图、改图，`grok-imagine-video-1.5` 根据编辑结果生成 5 秒视频。提供参考音频时，脚本改用支持音频输入的 Seedance 模型；请确认当前 API Key 有权调用所选模型。

```python
import os
from pathlib import Path

import httpx
from dcmarket import AspectRatio, DCMarket, Resolution, VideoTask


def submit_video(dc: DCMarket, audio_url: str | None = None) -> VideoTask:
    """生成并编辑商品图，再提交视频任务。传入音频 URL 可指定参考节奏。"""
    image = dc.images.generate(
        model="gpt-image-2", prompt="木桌上的白瓷咖啡杯，正面商品摄影。", response_format="url"
    )
    image_url = image.data[0].url
    if not image_url:
        raise ValueError("生成结果缺少图片 URL")
    edited = dc.images.edit(
        model="gpt-image-2", image=image_url,
        prompt="把杯身改成深蓝色，保留白色把手。", response_format="url",
    )
    reference_url = edited.data[0].url
    if not reference_url:
        raise ValueError("编辑结果缺少图片 URL")
    video_model = "doubao-seedance-2-0-260128-max" if audio_url else "grok-imagine-video-1.5"
    return dc.videos.generate(
        model=video_model,
        prompt="保持 @Image1 中的杯身和把手，镜头缓慢绕杯子半圈。",
        reference_images=[reference_url],
        reference_audios=[audio_url] if audio_url else None,
        generate_audio=True if audio_url else None,
        duration=5, resolution=Resolution.P720, aspect_ratio=AspectRatio.R9_16,
    )


if __name__ == "__main__":
    with DCMarket() as dc:
        task = submit_video(dc, os.getenv("AUDIO_URL"))
        print(f"任务 ID {task.id}", flush=True)
        video = task.wait(timeout=600, poll_interval=5)
        url = video.url or dc.videos.content_url(task.id)

    # 单独请求签名下载地址，无需传入平台 API Key。
    with httpx.stream("GET", url, follow_redirects=True, timeout=60) as response:
        response.raise_for_status()
        with Path("mug.mp4").open("wb") as stream:
            for chunk in response.iter_bytes():
                stream.write(chunk)
```

### 视频参数

具体支持的参数组合、尺寸和时长取决于所选模型。

| `dc.videos.generate()` 参数 | 用法 |
| --- | --- |
| `reference_images`、`reference_videos`、`reference_audios` | 各传一个有序列表，元素可以是 URL 或含 `url` 的素材对象。请提供模型能访问的地址。 |
| `first_frame_image`、`last_frame_image` | 分别指定首帧和尾帧，可以传图片 URL。 |
| `duration`、`seed` | 成片时长（秒）和随机种子。 |
| `resolution`、`size` | 分辨率可选 `Resolution.P480`、`P720`、`P1080` 或字符串，如 `"720p"`。使用像素尺寸的模型可传 `size="1280x720"`。 |
| `aspect_ratio` | 传 `"9:16"` 等字符串，或使用 `AspectRatio` 枚举的 `R16_9`、`R9_16`、`R1_1`、`R4_3`、`R3_4`、`R21_9`、`ADAPTIVE`。 |
| `generate_audio`、`watermark` | 是否生成音轨、是否加水印。 |
| `metadata`、`draft_task`、`extra_body` | 模型支持的元数据、草稿任务或其他请求字段。 |

已有视频可用 `dc.videos.edit(model=..., video=url, prompt=...)` 编辑，或用 `dc.videos.extend(model=..., video=url, prompt=..., duration=5)` 延长 5 秒。两者均返回可查询、可等待的视频任务。

## asyncio

将模型能访问的参考图 URL 设为 `IMAGE_URL`，参考音频可选，通过 `AUDIO_URL` 传入。用 `async with` 管理客户端，调用图片、视频接口和 `task.wait()` 时加上 `await`。

```python
import asyncio
import os
from pathlib import Path

import httpx
from dcmarket import AspectRatio, AsyncDCMarket, Resolution


async def main(image_url: str, audio_url: str | None = None) -> None:
    """用参考图制作竖屏短片，等待完成并下载到本地。"""
    video_model = "doubao-seedance-2-0-260128-max" if audio_url else "grok-imagine-video-1.5"
    async with AsyncDCMarket() as dc:
        task = await dc.videos.generate(
            model=video_model,
            prompt="镜头缓慢绕 @Image1 中的咖啡杯移动，保留杯身图案。",
            reference_images=[image_url], reference_audios=[audio_url] if audio_url else None,
            generate_audio=True if audio_url else None, duration=5,
            resolution=Resolution.P720, aspect_ratio=AspectRatio.R9_16,
        )
        print(task.id, flush=True)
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

## 模型目录（仓库版）

用 `dc.models.list()` 读取模型列表，按其中的 ID 调用 `dc.models.get()` 查看详情。两个方法都返回服务端 JSON 对应的字典。使用异步客户端时加上 `await`。

```python
from dcmarket import DCMarket

with DCMarket() as dc:
    models = dc.models.list()["data"]
    if models:
        model = dc.models.get(models[0]["id"])
        print(model["id"])
```

## 账户查询（仓库版）

这四个接口使用模型调用时的同一把 API Key。先在控制台「API Key 管理 → 访问 & 安全 → OpenAPI 查询」为该 Key 打开查询权限。开关关闭时会收到 HTTP 403，错误码为 `platform_openapi_not_enabled`。查询范围是该 Key 归属的整个账户，包括该账户的其他 Key 和用量。

```python
from decimal import Decimal

from dcmarket import DCMarket

with DCMarket() as dc:
    balance = dc.account.balance()
    available = Decimal(balance["available"])
    keys = dc.account.keys(page=1, page_size=20)
    summary = dc.account.usage_summary(group_by="model")
    records = dc.account.usage_records(model="gpt-image-2", page=1, page_size=20)
```

金额单位为元，计算时将返回的字符串直接传给 `Decimal` 可保留精度。密钥列表返回前缀、状态、配额等元数据。响应中的时间戳格式为 `YYYY-MM-DD HH:mm:ss`，使用东八区时间。

用量查询按东八区自然日统计。`start` 和 `end` 接受 `YYYY-MM-DD` 字符串或 `datetime.date`，含首尾最多 92 天。默认 `end` 为当天，`start` 为 `end` 往前 30 天。汇总可按天（`group_by="day"`）或按模型（`"model"`）分组。明细按时间从新到旧排列，可用 `model=` 精确筛选模型。Key 列表和用量明细均从第 1 页起，默认每页 20 条，最多 100 条。异步客户端的调用方式相同，在每次查询前加 `await` 即可。

## 超时和错误处理

提交视频后保存 `task.id`。用 `dc.videos.get(task_id)` 查询进度，读取 `.status` 或完整的 `.raw`。用 `task.wait(timeout=600, poll_interval=5)` 每 5 秒查询一次，最多等待约 10 分钟。同步客户端在一次网络读取完成后检查总期限，慢速响应可能让它稍晚返回。

将下面的代码保存为 `resume.py`，运行 `python resume.py <已有任务ID>` 可从上次中断处继续。

```python
import sys
from dcmarket import DCMarket, TaskFailedError, TaskTimeoutError

with DCMarket() as dc:
    task = dc.videos.get(sys.argv[1])
    try:
        video = task.wait(timeout=600)
        print(video.url or dc.videos.content_url(task.id))
    except TaskTimeoutError:
        print("仍在生成，稍后可继续查询任务", task.id)
    except TaskFailedError as exc:
        print("视频生成失败", exc.task_id, exc.code, exc.message)
```

| 异常 | 如何处理 |
| --- | --- |
| `TaskTimeoutError` | 本地等待超时，稍后用 `dc.videos.get(exc.task_id).wait()` 继续等待原任务。取消 asyncio 等待也会保留平台任务。 |
| `TaskFailedError` | 平台已报告失败，可读取 `exc.task_id`、`exc.code` 和 `exc.message`。 |
| `APIError` | 用 `exc.status_code` 和 `exc.message` 排查 HTTP 错误，联系支持时可附上 `exc.request_id`（如有）。 |
| `NetworkError` | 请求途中连接中断。提交可能已被受理，重新付费提交前先核对任务记录。 |

## 可运行示例

[同步脚本](examples/product_video.py) 和 [asyncio 脚本](examples/product_video_async.py) 都会生成商品图、编辑杯身颜色，再把编辑后的图制成视频。两份脚本均可传入可选的 `--audio-url`，也可按已有任务 ID 继续下载。在仓库根目录运行：

```bash
python examples/product_video.py --output mug.mp4
python examples/product_video_async.py --audio-url "${AUDIO_URL:?请先设置可访问的参考音频 URL}" --output mug-async.mp4
python examples/product_video.py --resume "${TASK_ID:?请先设置已有任务 ID}" --output mug.mp4
```

## 许可证

[Apache License 2.0](LICENSE)
