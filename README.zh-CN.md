# DC Market Python SDK

[English](README.md) · 简体中文

通过 `dcmarket`，可以在 Python 中生成和编辑图片、创建和编辑视频、续写已有视频，并查询可用模型、账户余额和用量。同步客户端 `DCMarket` 和异步客户端 `AsyncDCMarket` 使用相同的方法和参数。

## 安装

需要 Python 3.10 或更高版本。

```bash
python -m pip install --upgrade dcmarket
```

## 快速开始

将 DC Market API Key 设置为环境变量。两个客户端都会读取该变量。

```bash
export DCMARKET_API_KEY="你的 API Key"
```

调用 `images.generate()` 生成图片并获取下载地址。

```python
from dcmarket import DCMarket

with DCMarket() as dc:
    photo = dc.images.generate(
        model="gpt-image-2", prompt="窗边木桌上的白瓷咖啡杯", response_format="url"
    )
    print(photo.data[0].url)
```

图片生成完成后，`photo.data[0].url` 是第一张图片的下载地址。需要 Base64 数据时，传入 `response_format="b64_json"` 并读取 `photo.data[0].b64_json`。完整响应可通过 `photo.raw` 访问。

默认 API 地址为 `https://market.dcaidc.com/v1`。创建客户端时可通过 `api_key`、`base_url` 和 `timeout` 分别指定密钥、API 地址和请求超时（秒）。

## 编辑本地图片

使用 `pathlib.Path` 上传本地图片。以下示例读取当前目录中的 `mug.png` 和蒙版 `mask.png`。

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

蒙版可省略。使用多张参考图时，按引用顺序传入列表，例如 `[Path("front.png"), Path("side.png")]`。`image` 和 `mask` 也接受 URL 或 Base64 字符串。同一请求中的图片和蒙版须使用同一种传参方式（本地路径或字符串）。

## 从参考图生成视频

以下示例先用 `gpt-image-2` 生成商品图并修改杯身颜色，再将编辑后的图片传给 `grok-imagine-video-1.5`，生成 5 秒的竖屏视频 `mug.mp4`。

如需参考音频，可将模型能访问的音频 URL 赋给环境变量 `AUDIO_URL`。示例会选用支持音频输入的 Seedance 模型。可用模型取决于当前 API Key 的权限。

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

对已有视频，调用 `dc.videos.edit(model=..., video=url, prompt=...)` 可按提示词编辑，调用 `dc.videos.extend(model=..., video=url, prompt=..., duration=5)` 可续写 5 秒。两者均返回视频任务，可用任务 ID 查询进度。

## 异步调用

使用 `async with AsyncDCMarket()` 管理客户端，在 API 调用和 `task.wait()` 前加 `await`。以下示例从 `IMAGE_URL` 读取参考图地址，从可选的 `AUDIO_URL` 读取参考音频地址。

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

## 查询模型

`dc.models.list()` 返回当前 API Key 可用的模型，`dc.models.get(model_id)` 返回指定模型的详情。两个方法都返回字典。

```python
from dcmarket import DCMarket

with DCMarket() as dc:
    models = dc.models.list()["data"]
    if models:
        model = dc.models.get(models[0]["id"])
        print(model["id"])
```

## 余额、密钥与用量

在控制台的「API Key 管理 → 访问 & 安全 → OpenAPI 查询」为当前 API Key 开启查询权限，即可查询所属账户的余额、密钥列表和用量。用量包含该账户下所有密钥的调用。权限未开启时，接口返回 HTTP 403，错误码为 `platform_openapi_not_enabled`。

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

| 查询项 | 说明 |
| --- | --- |
| 金额 | 单位为元，以十进制字符串返回。计算时直接传给 `Decimal` 以保留精度。 |
| 日期 | `start`、`end` 接受 `YYYY-MM-DD` 字符串或 `datetime.date`。含首尾最多 92 天。默认结束日期为东八区当天，起始日期为结束日期前 30 天。响应时间格式为 `YYYY-MM-DD HH:mm:ss`（UTC+8）。 |
| 汇总与明细 | `group_by="day"` 按天汇总，`group_by="model"` 按模型汇总。明细按时间倒序排列，可用 `model` 按模型名精确筛选。 |
| 分页 | 密钥列表和调用明细均从第 1 页起，默认每页 20 条，最多 100 条。密钥列表包含密钥前缀、状态和配额。 |

## 超时和错误处理

视频提交后，请保存 `task.id`。等待超时或进程重启后，可用原任务 ID 继续查询。将任务 ID 作为以下脚本的第一个命令行参数。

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

| 异常 | 处理方式 |
| --- | --- |
| `TaskTimeoutError` | 本地等待超时，稍后用 `dc.videos.get(exc.task_id).wait()` 继续等待原任务。取消 asyncio 等待也会保留平台任务。 |
| `TaskFailedError` | 平台已报告失败，可读取 `exc.task_id`、`exc.code` 和 `exc.message`。 |
| `APIError` | 用 `exc.status_code` 和 `exc.message` 排查 HTTP 错误，联系支持时可附上 `exc.request_id`（如有）。 |
| `NetworkError` | 请求途中连接中断。提交可能已被受理，重新付费提交前先核对任务记录。 |

`task.status` 是当前任务状态，`task.raw` 是完整响应。`task.wait(timeout=600, poll_interval=5)` 每 5 秒轮询一次，等待上限为 600 秒。同步客户端会在当前网络读取完成后检查超时，实际返回时间可能略晚。

## 完整示例

[同步示例](examples/product_video.py) 和[异步示例](examples/product_video_async.py) 包含从生成商品图到下载视频的完整流程。在项目根目录运行以下命令。使用 `--video-model` 指定视频模型，或使用 `--resume` 继续等待并下载已有任务。

```bash
python examples/product_video.py --output mug.mp4
python examples/product_video_async.py --audio-url "${AUDIO_URL:?请先设置可访问的参考音频 URL}" --output mug-async.mp4
python examples/product_video.py --resume "${TASK_ID:?请先设置已有任务 ID}" --output mug.mp4
```

## 许可证

[Apache License 2.0](LICENSE)
