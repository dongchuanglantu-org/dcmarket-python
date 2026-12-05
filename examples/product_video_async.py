"""用 asyncio 生成和编辑商品图，再将编辑后的图片制成五秒短片。"""

import asyncio
import argparse
from pathlib import Path
from tempfile import NamedTemporaryFile

import httpx
from dcmarket import AsyncDCMarket, AspectRatio, Resolution, AsyncVideoTask

DEFAULT_VIDEO_MODEL = "grok-imagine-video-1.5"
DEFAULT_AUDIO_VIDEO_MODEL = "doubao-seedance-2-0-260128-max"


async def create_video(
    dc: AsyncDCMarket, audio_url: str | None, *, video_model: str | None = None
) -> AsyncVideoTask:
    """生成商品图，修改杯身颜色，再以编辑后的图片提交视频任务。

    Parameters
    ----------
    dc : AsyncDCMarket
        已配置 API Key 的异步客户端。
    audio_url : str | None
        模型可访问的参考音频 URL。传入时请求生成音轨，省略时沿用模型默认音频设置。
    video_model : str | None
        指定账号已开通的视频模型。省略时，无参考音频用 Grok，有参考音频用 Seedance。

    Returns
    -------
    AsyncVideoTask
        平台返回的视频任务。保存其 id 可在稍后查询进度或下载成片。

    Raises
    ------
    ValueError
        生图或编辑结果缺少供下一步使用的图片 URL。
    dcmarket.NetworkError
        平台请求因网络故障中断。若提交视频时连接断开，任务可能已创建。
    """
    photo = await dc.images.generate(
        model="gpt-image-2",
        prompt="一只白瓷咖啡杯放在靠窗的木桌上，杯身清晰，商品摄影。",
        response_format="url",
    )
    photo_url = photo.data[0].url
    if not photo_url:
        raise ValueError("图片生成响应缺少 URL")

    edited = await dc.images.edit(
        model="gpt-image-2",
        image=photo_url,
        prompt="把杯身改成深蓝色，保留白色杯把和窗边的光线。",
        response_format="url",
    )
    reference_url = edited.data[0].url
    if not reference_url:
        raise ValueError("图片编辑响应缺少 URL")

    # @Image1 对应 reference_images 的第一张图，即改成深蓝色后的杯子。
    prompt = "保留 @Image1 中的深蓝色杯身和白色把手，镜头缓慢绕杯子半圈。"
    if audio_url:
        prompt += "让镜头移动的速度跟随参考音频的节奏。"
    return await dc.videos.generate(
        model=video_model or (DEFAULT_AUDIO_VIDEO_MODEL if audio_url else DEFAULT_VIDEO_MODEL),
        prompt=prompt,
        reference_images=[reference_url],
        reference_audios=[audio_url] if audio_url else None,
        generate_audio=True if audio_url else None,
        resolution=Resolution.P720,
        aspect_ratio=AspectRatio.R9_16,
        duration=5,
    )


async def finish_video(dc: AsyncDCMarket, task: AsyncVideoTask, output: Path) -> None:
    """等待视频生成完成，将成片下载到本地文件。

    Parameters
    ----------
    dc : AsyncDCMarket
        用于在任务详情缺少下载地址时获取签名 URL 的客户端。
    task : AsyncVideoTask
        本次提交或通过 dc.videos.get 恢复的任务。
    output : Path
        输出文件路径。自动创建父目录，下载完整后才替换同名文件。

    Raises
    ------
    dcmarket.TaskTimeoutError
        本地轮询达到 600 秒时限。可用同一任务 ID 继续查询。
    dcmarket.TaskFailedError
        平台报告生成失败，异常的 message 属性包含平台返回的错误原因。
    httpx.HTTPError
        下载请求失败。可用同一任务 ID 重新下载。
    """
    video = await task.wait(timeout=600)
    # 有些已完成的任务需要通过内容接口单独获取签名下载地址。
    url = video.url or await dc.videos.content_url(video.id)
    output.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=output.parent, delete=False) as temp:
        partial = Path(temp.name)
    try:
        # 签名地址可直接下载，平台 API Key 只用于上面的 SDK 调用。
        async with httpx.AsyncClient(follow_redirects=True, timeout=60) as http:
            async with http.stream("GET", url) as response:
                response.raise_for_status()
                with partial.open("wb") as stream:
                    async for chunk in response.aiter_bytes(chunk_size=65536):
                        await asyncio.to_thread(stream.write, chunk)
        partial.replace(output)
    finally:
        partial.unlink(missing_ok=True)


def nonblank_argument(value: str) -> str:
    """在创建客户端前拒绝空的任务 ID 或模型名称。"""
    if not value.strip():
        raise argparse.ArgumentTypeError("参数不能为空")
    return value


async def main() -> None:
    """从 DCMARKET_API_KEY 读取凭据。传 --resume 时直接查询已有任务。"""
    parser = argparse.ArgumentParser(description="生成商品短片，或按已有任务 ID 继续下载。")
    parser.add_argument("--audio-url", help="可选，模型可以访问的参考音频 URL")
    parser.add_argument(
        "--video-model", type=nonblank_argument,
        help=f"指定账号已开通的视频模型。无参考音频默认 {DEFAULT_VIDEO_MODEL}，有参考音频默认 {DEFAULT_AUDIO_VIDEO_MODEL}",
    )
    parser.add_argument("--resume", metavar="TASK_ID", type=nonblank_argument, help="恢复已有视频任务")
    parser.add_argument("--output", type=Path, default=Path("product.mp4"))
    args = parser.parse_args()

    async with AsyncDCMarket() as dc:
        if args.resume is not None:
            task = await dc.videos.get(args.resume)
        else:
            task = await create_video(dc, args.audio_url, video_model=args.video_model)
        # 先输出任务 ID，终端中断后仍可用 --resume TASK_ID 继续。
        print(f"任务 ID: {task.id}", flush=True)
        await finish_video(dc, task, args.output)
        print(f"已保存到 {args.output.resolve()}")


if __name__ == "__main__":
    asyncio.run(main())
