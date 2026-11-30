"""Local Gradio client for Modex image and Seedance video generation."""

from __future__ import annotations

import html
import json
import math
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator
from urllib.parse import quote, urlsplit

import gradio as gr
import requests
from dotenv import load_dotenv

from video_download import DownloadCache, DownloadError
from ui_theme import STUDIO_CSS, STUDIO_HEADER, VIDEO_EMPTY_HTML, studio_theme
from image_hosting import ImageHostingConfig, ImageHostingError, ImgBBImageHost
from h3_ui import H3_CSS, build_h3_tab
from image_generation import (
    DEFAULT_IMAGE_MODEL, IMAGE_SIZES, IMAGE_FORMATS,
    ImageGenerationError, build_image_payload, generate_images,
)


APP_DIR = Path(__file__).resolve().parent
POLL_INTERVAL_SECONDS = 5
POLL_TIMEOUT_SECONDS = 15 * 60
RECOVERY_INTERVAL_SECONDS = 30
RECOVERY_TIMEOUT_SECONDS = 2 * 60 * 60
REQUEST_TIMEOUT = (10, 60)  # Connect timeout, read timeout.
UPLOAD_NOTICE = "自动上传未启用；请配置 ImgBB 图床，或填写公网 image_url"
SUCCESS_STATUSES = {"completed", "complete", "succeeded", "success", "done", "finished"}
FAILURE_STATUSES = {"failed", "failure", "error", "cancelled", "canceled", "rejected", "expired"}
VIDEO_CACHE = DownloadCache(APP_DIR / "output" / "videos")
DOWNLOAD_NOTICE = "取得视频后会自动准备本地下载；首次准备的速度取决于视频源站。"
API_FORMAT_SEEDANCE = "seedance"
API_FORMAT_LEGACY = "legacy"
API_PATHS = {API_FORMAT_SEEDANCE: "/v1/videos", API_FORMAT_LEGACY: "/v1/video/generations"}
RESOLUTIONS = ["480p", "720p", "1080p"]
RATIOS = ["16:9", "9:16", "1:1", "4:3", "3:4", "21:9", "adaptive"]


@dataclass(frozen=True)
class Settings:
    base_url: str
    api_key: str
    default_model: str
    default_image_model: str = DEFAULT_IMAGE_MODEL


def load_settings() -> Settings:
    """Read the .env next to app.py; existing process variables take priority."""
    load_dotenv(APP_DIR / ".env", encoding="utf-8-sig")
    return Settings(
        base_url=os.getenv("MODEX_BASE_URL", "").strip().rstrip("/"),
        api_key=os.getenv("MODEX_API_KEY", "").strip(),
        default_model=os.getenv("DEFAULT_MODEL", "").strip(),
        default_image_model=os.getenv("DEFAULT_IMAGE_MODEL", DEFAULT_IMAGE_MODEL).strip() or DEFAULT_IMAGE_MODEL,
    )


def validate_url(value: str, label: str) -> str:
    try:
        parsed = urlsplit(value)
        valid = (
            parsed.scheme in {"http", "https"}
            and bool(parsed.hostname)
            and parsed.username is None
            and parsed.password is None
            and not any(c.isspace() for c in value)
        )
        _ = parsed.port  # Reject invalid port values as well.
    except ValueError:
        valid = False
    if not valid:
        raise ValueError(f"{label} 必须是完整的 http:// 或 https:// URL。")
    return value


def validate_settings(settings: Settings) -> None:
    if not settings.base_url or not settings.api_key:
        raise ValueError("请先在 .env 中填写 MODEX_BASE_URL 和 MODEX_API_KEY，然后重启应用。")
    validate_url(settings.base_url, "MODEX_BASE_URL")
    parsed = urlsplit(settings.base_url)
    if parsed.query or parsed.fragment:
        raise ValueError("MODEX_BASE_URL 请填写服务根地址，不要包含查询参数或 # 片段。")


def integer_value(value: Any, name: str, positive: bool = False) -> int:
    try:
        if isinstance(value, bool):
            raise ValueError
        number = float(value)
        if not math.isfinite(number) or not number.is_integer():
            raise ValueError
        result = int(number)
    except (ValueError, TypeError, OverflowError):
        raise ValueError(f"{name} 必须是整数。") from None
    if positive and result <= 0:
        raise ValueError(f"{name} 必须大于 0。")
    return result


def prepare_uploaded_image(image_path: str) -> str:
    """Upload using a separate image-host credential, returning a public URL."""
    config = ImageHostingConfig.from_env()
    if config.provider == "none":
        raise ValueError(f"{UPLOAD_NOTICE}。在 .env 中设置 IMAGE_HOST_PROVIDER=imgbb 和 IMGBB_API_KEY 后重启。")
    try:
        return ImgBBImageHost(config).upload_image(image_path)
    except ImageHostingError as exc:
        raise ValueError(f"图片上传失败：{exc}。尚未提交视频生成任务。") from None


def build_payload(
    model: str, mode: str, prompt: str, image_url: str, image_upload: str | None,
    width: Any, height: Any, duration: Any, seed: Any,
    api_format: str = API_FORMAT_SEEDANCE, reference_video_urls: str = "",
    resolution: str = "720p", ratio: str = "16:9",
    generate_audio: bool = True, watermark: bool = False,
) -> dict[str, Any]:
    model, prompt = (model or "").strip(), (prompt or "").strip()
    if not model:
        raise ValueError("请填写 model，或在 .env 中设置 DEFAULT_MODEL 后重启应用。")
    if not prompt:
        raise ValueError("请输入 prompt。")
    if mode not in {"text2video", "image2video", "reference2video"}:
        raise ValueError("请选择文生视频、图生视频或参考视频生成。")
    if api_format not in API_PATHS:
        raise ValueError("请选择支持的接口格式。")
    if mode == "reference2video" and api_format == API_FORMAT_LEGACY:
        raise ValueError("参考视频生成需要选择 Seedance 2.0 接口格式。")
    payload = {
        "model": model,
        "prompt": prompt,
        "duration": integer_value(duration, "duration", positive=True),
        "seed": integer_value(seed, "seed"),
    }
    if api_format == API_FORMAT_LEGACY:
        payload.update(
            width=integer_value(width, "width", positive=True),
            height=integer_value(height, "height", positive=True),
            n=1,
        )
    else:
        if resolution not in RESOLUTIONS:
            raise ValueError("请选择支持的 resolution。")
        if ratio not in RATIOS:
            raise ValueError("请选择支持的 ratio。")
        if not isinstance(generate_audio, bool) or not isinstance(watermark, bool):
            raise ValueError("generate_audio 和 watermark 必须是布尔值。")
        payload.update(resolution=resolution, ratio=ratio, generate_audio=generate_audio, watermark=watermark)

    # Validate every video reference before any third-party upload occurs.
    videos = []
    if mode == "reference2video":
        videos = [line.strip() for line in (reference_video_urls or "").splitlines() if line.strip()]
        if not 1 <= len(videos) <= 3:
            raise ValueError("参考视频需要 1–3 个公网视频 URL，每行一个。")
        videos = [validate_url(url, f"参考视频 {index} URL") for index, url in enumerate(videos, 1)]
    content = []
    if mode in {"image2video", "reference2video"}:
        image_url = (image_url or "").strip()
        if image_url:
            image_value = validate_url(image_url, "image_url")
        elif image_upload:
            image_value = prepare_uploaded_image(image_upload)
        elif mode == "image2video":
            raise ValueError("图生视频需要 image_url 或上传图片；当前接口请优先填写公网图片 URL。")
        else:
            image_value = None
        if image_value:
            if api_format == API_FORMAT_LEGACY:
                payload["image"] = image_value
            else:
                content.append({
                    "type": "image_url",
                    "role": "reference_image" if mode == "reference2video" else "first_frame",
                    "image_url": {"url": image_value},
                })
    for video_url in videos:
        content.append({
            "type": "video_url", "role": "reference_video",
            "video_url": {"url": video_url},
        })
    if content:
        payload["content"] = content
    return payload


def build_submit_url(base_url: str, api_format: str = API_FORMAT_SEEDANCE) -> str:
    if api_format not in API_PATHS:
        raise ValueError("请选择支持的接口格式。")
    return f"{base_url.rstrip('/')}{API_PATHS[api_format]}"


def build_query_url(base_url: str, task_id: str, api_format: str = API_FORMAT_SEEDANCE) -> str:
    return f"{build_submit_url(base_url, api_format)}/{quote(task_id, safe='')}"


def response_objects(response: Any) -> Iterator[dict[str, Any]]:
    """Read Modex's envelope, task record and nested upstream response."""
    for _ in range(3):
        if not isinstance(response, dict):
            return
        yield response
        response = response.get("data")


def response_field(response: Any, *names: str) -> Any:
    """Accept root/data/data.data fields, skipping empty placeholders."""
    for source in response_objects(response):
        for name in names:
            value = source.get(name)
            if isinstance(value, (str, int)) and not isinstance(value, bool):
                if str(value).strip():
                    return value
    return None


def extract_task_id(response: Any) -> str | None:
    # Modex's task record also has a numeric database id; use the public task id.
    value = response_field(response, "task_id")
    if value is None:
        value = response_field(response, "id")
    return str(value).strip() if value is not None else None


def extract_status(response: Any) -> str:
    value = response_field(response, "status")
    return str(value).strip().lower() if value is not None else "unknown"


def extract_failure_reason(response: Any) -> str | None:
    """Prefer task failure details to generic envelope messages such as success."""
    sources = list(response_objects(response))
    for source in sources:
        reason = source.get("fail_reason")
        if isinstance(reason, str) and reason.strip():
            return reason.strip()
    for source in sources:
        error = source.get("error")
        if isinstance(error, str) and error.strip():
            return error.strip()
        if isinstance(error, dict):
            for name in ("message", "detail"):
                reason = error.get(name)
                if isinstance(reason, str) and reason.strip():
                    return reason.strip()
    for source in reversed(sources):
        for name in ("message", "detail"):
            reason = source.get(name)
            if isinstance(reason, str) and reason.strip():
                return reason.strip()
    return None


def failure_details(response: Any, api_key: str) -> str:
    reason = extract_failure_reason(redact(response, api_key))
    if not reason:
        return "服务端未提供具体失败原因，请查看下方接口响应。"
    details = f"失败原因：{reason}"
    normalized = reason.lower()
    if "input video" in normalized and "copyright" in normalized:
        stage = "在上游素材库预上传/处理时被" if "preupload video_url" in normalized else "被上游"
        details = (
            f"服务端提示：参考视频{stage}判定为可能涉及版权限制。\n"
            "可换用自己的原创视频验证；若认为是误判，请将原始错误中的 Request ID 和素材 ID 提供给服务方排查。\n"
            "“生成音频”控制输出音频，不会关闭参考视频的输入审核。\n"
            + details
        )
    elif "output audio" in normalized and "copyright" in normalized:
        details = "服务端提示：生成的音频可能涉及版权限制。\n" + details
    return details


def extract_video_url(response: Any) -> str | None:
    """Read explicit video fields, Modex result_url, then generic URL fields."""
    sources = list(response_objects(response))
    candidates = []
    for source in sources:
        candidates.append(source.get("video_url"))
        content = source.get("content")
        if isinstance(content, dict):
            candidates.append(content.get("video_url"))
    candidates.extend(source.get("result_url") for source in sources)
    for source in sources:
        metadata = source.get("metadata")
        if isinstance(metadata, dict):
            candidates.append(metadata.get("url"))
    candidates.extend(source.get("url") for source in sources)
    for value in candidates:
        if not isinstance(value, str) or not value.strip():
            continue
        try:
            return validate_url(value.strip(), "接口返回的视频 URL")
        except ValueError:
            # In failed tasks Modex sometimes puts an error message in result_url.
            continue
    return None


def redact(value: Any, api_key: str) -> Any:
    """Keep provider responses inspectable without echoing our API credential."""
    if isinstance(value, dict):
        return {k: redact(v, api_key) for k, v in value.items()}
    if isinstance(value, list):
        return [redact(v, api_key) for v in value]
    if isinstance(value, str) and api_key:
        return value.replace(api_key, "[REDACTED]")
    return value


class APIError(Exception):
    def __init__(self, message: str, response: Any = None, *, retryable: bool = False):
        super().__init__(message)
        self.response = response
        self.retryable = retryable


def request_json(
    session: requests.Session, method: str, url: str, settings: Settings,
    payload: dict[str, Any] | None = None,
) -> Any:
    """One request only: a failed submission must not create duplicate jobs."""
    try:
        response = session.request(
            method,
            url,
            headers={
                "Authorization": f"Bearer {settings.api_key}",
                "Content-Type": "application/json",
            },
            json=payload,
            timeout=REQUEST_TIMEOUT,
            allow_redirects=False,
        )
    except requests.Timeout as exc:
        raise APIError("接口请求超时。", retryable=True) from exc
    except requests.RequestException as exc:
        raise APIError(f"网络请求失败：{redact(str(exc), settings.api_key)}", retryable=True) from exc

    try:
        data = response.json()
        is_json = True
    except ValueError:
        data = {"body": response.text}
        is_json = False
    safe_data = redact(data, settings.api_key)
    print(f"\n[{method} {url}] HTTP {response.status_code}", flush=True)
    print(json.dumps(safe_data, ensure_ascii=False, indent=2), flush=True)
    if not 200 <= response.status_code < 300:
        hint = ""
        if response.status_code in {401, 403}:
            hint = " 请检查 API Key、账户权限及模型权限。"
        elif response.status_code == 404:
            hint = " 请检查服务根地址和接口格式；查询旧任务时请选择创建该任务时的接口格式。"
        elif response.status_code == 429:
            hint = " 请求受限，请稍后再试。"
        raise APIError(f"接口返回 HTTP {response.status_code}。{hint}", safe_data,
                       retryable=response.status_code == 429 or response.status_code >= 500)
    if not is_json:
        raise APIError("接口返回的内容不是 JSON，请检查原始响应及 MODEX_BASE_URL。", safe_data)
    return data


def generate_video(
    model: str, mode: str, prompt: str, image_url: str, image_upload: str | None,
    width: Any, height: Any, duration: Any, seed: Any,
    api_format: str = API_FORMAT_SEEDANCE, reference_video_urls: str = "",
    resolution: str = "720p", ratio: str = "16:9",
    generate_audio: bool = True, watermark: bool = False,
) -> Iterator[tuple[str, str | None, Any, str]]:
    """Stream status, video, response history and the direct result URL to UI."""
    settings = load_settings()
    history: list[dict[str, Any]] = []
    task_id: str | None = None
    submitting = False
    try:
        validate_settings(settings)
        if mode in {"image2video", "reference2video"} and not (image_url or "").strip() and image_upload:
            yield "正在校验参数并上传图片到已配置的图床…", None, history.copy(), ""
        payload = build_payload(
            model, mode, prompt, image_url, image_upload, width, height, duration, seed,
            api_format, reference_video_urls, resolution, ratio, generate_audio, watermark,
        )
        if mode in {"image2video", "reference2video"} and not (image_url or "").strip() and image_upload:
            uploaded_url = (payload.get("image") if api_format == API_FORMAT_LEGACY
                            else payload["content"][0]["image_url"]["url"])
            history.append({"stage": "image_upload", "response": {"image_url": uploaded_url}})
        yield "正在提交任务…", None, history.copy(), ""
        with requests.Session() as session:
            submitting = True
            response = request_json(
                session, "POST", build_submit_url(settings.base_url, api_format), settings, payload,
            )
            submitting = False
            history.append({"stage": "submit", "response": redact(response, settings.api_key)})
            task_id = extract_task_id(response)
            started = time.monotonic()
            poll_count = 0
            while True:
                status = extract_status(response)
                task_info = f"task_id: {task_id}" if task_id else "未返回 task_id"
                elapsed = int(time.monotonic() - started)
                prefix = f"{task_info}\n状态: {status} · 已等待 {elapsed} 秒"
                if status in FAILURE_STATUSES:
                    details = failure_details(response, settings.api_key)
                    yield f"生成失败或已终止。\n{prefix}\n{details}", None, history.copy(), ""
                    return
                video_url = extract_video_url(response)
                if video_url:
                    yield f"生成完成。\n{prefix}", video_url, history.copy(), video_url
                    return
                if status in SUCCESS_STATUSES and (poll_count > 0 or not task_id):
                    yield f"任务已完成，但响应中没有视频 URL。\n{prefix}\n可使用“查询已有任务”再次取回结果，或查看接口响应核对结果字段。", None, history.copy(), ""
                    return
                if not task_id:
                    yield "提交响应中未找到 task_id 或视频 URL，无法自动查询。请查看接口响应。", None, history.copy(), ""
                    return
                remaining = POLL_TIMEOUT_SECONDS - (time.monotonic() - started)
                if remaining <= 0:
                    yield f"快速轮询超时；服务端任务可能仍在执行。\n{prefix}\n请保留 task_id，避免重复提交。", None, history.copy(), ""
                    return
                yield f"任务已提交，正在自动查询…\n{prefix}", None, history.copy(), ""
                time.sleep(min(POLL_INTERVAL_SECONDS, remaining))
                # Query once at the boundary as well: the result may have just arrived.
                response = request_json(session, "GET", build_query_url(settings.base_url, task_id, api_format), settings)
                poll_count += 1
                history.append({"stage": f"poll_{poll_count}", "response": redact(response, settings.api_key)})
    except (ValueError, APIError) as exc:
        if isinstance(exc, APIError):
            history.append({"stage": "error", "response": exc.response, "retryable": exc.retryable})
        message = f"错误：{redact(str(exc), settings.api_key)}"
        if isinstance(exc, APIError) and exc.response is not None:
            if extract_failure_reason(exc.response):
                message += f"\n{failure_details(exc.response, settings.api_key)}"
        if task_id:
            message += f"\ntask_id: {task_id}\n已停止本地查询。服务端任务可能仍在执行，请保留任务 ID。"
        elif submitting:
            message += "\n已停止提交且不会自动重试。若服务端已收到请求，任务可能已创建，请先确认再重新提交。"
        yield message, None, history.copy(), ""


def query_existing_task(task_id: str, api_format: str = API_FORMAT_SEEDANCE) -> Iterator[tuple[str, str | None, Any, str]]:
    """Recover an existing result with one GET; never submit a generation."""
    settings = load_settings()
    history: list[dict[str, Any]] = []
    task_id = (task_id or "").strip()
    try:
        if not task_id:
            raise ValueError("请填写已有的 task_id，可从任务状态或接口响应中复制。")
        validate_settings(settings)
        yield f"正在查询已有任务…\ntask_id: {task_id}", None, history.copy(), ""
        with requests.Session() as session:
            response = request_json(session, "GET", build_query_url(settings.base_url, task_id, api_format), settings)
        history.append({"stage": "query", "response": redact(response, settings.api_key)})
        status = extract_status(response)
        prefix = f"task_id: {task_id}\n状态: {status}"
        if status in FAILURE_STATUSES:
            yield f"生成失败或已终止。\n{prefix}\n{failure_details(response, settings.api_key)}", None, history, ""
            return
        video_url = extract_video_url(response)
        if video_url:
            yield f"已取回视频。\n{prefix}", video_url, history, video_url
        elif status in SUCCESS_STATUSES:
            yield f"任务已完成，但未找到有效的视频 URL。\n{prefix}\n请查看接口响应。", None, history, ""
        else:
            yield f"尚未取得视频结果，可稍后再次查询。\n{prefix}", None, history, ""
    except (ValueError, APIError) as exc:
        message = f"查询失败：{redact(str(exc), settings.api_key)}"
        if isinstance(exc, APIError):
            history.append({"stage": "error", "response": exc.response, "retryable": exc.retryable})
            if exc.response is not None and extract_failure_reason(exc.response):
                message += f"\n{failure_details(exc.response, settings.api_key)}"
        if task_id:
            message += f"\ntask_id: {task_id}"
        yield message, None, history, ""


def video_html(video_url: str | None) -> str:
    """Let the browser play the URL, so CDN errors cannot hide the API result."""
    if not video_url:
        return VIDEO_EMPTY_HTML
    source = html.escape(validate_url(video_url, "视频 URL"), quote=True)
    return (
        f'<video class="video-player" controls controlslist="nodownload" playsinline preload="none" src="{source}">'
        '浏览器无法播放此视频，请复制下方视频 URL 打开。</video>'
    )


def generate_video_for_ui(
    model: str, mode: str, prompt: str, image_url: str, image_upload: str | None,
    width: Any, height: Any, duration: Any, seed: Any,
    api_format: str = API_FORMAT_SEEDANCE, reference_video_urls: str = "",
    resolution: str = "720p", ratio: str = "16:9",
    generate_audio: bool = True, watermark: bool = False,
) -> Iterator[tuple]:
    for status, url, response, link in generate_video(
        model, mode, prompt, image_url, image_upload, width, height, duration, seed,
        api_format, reference_video_urls, resolution, ratio, generate_audio, watermark,
    ):
        yield status, video_html(url), response, link, gr.DownloadButton(value=None, interactive=False), DOWNLOAD_NOTICE, link


def query_existing_task_for_ui(task_id: str, api_format: str = API_FORMAT_SEEDANCE) -> Iterator[tuple]:
    for status, url, response, link in query_existing_task(task_id, api_format):
        yield status, video_html(url), response, link, gr.DownloadButton(value=None, interactive=False), DOWNLOAD_NOTICE, link


def _with_task_recovery(updates: Iterator[tuple], api_format: str, task_id: str = "") -> Iterator[tuple]:
    """Remember the task while streaming; release the queue before slow checks."""
    state: dict[str, Any] = {}
    last_update = None
    for update in updates:
        last_update = update
        history = update[2]
        if not task_id:
            task_id = next((extract_task_id(entry.get("response")) for entry in history
                            if entry.get("stage") == "submit"), None) or ""
        state = {
            "task_id": task_id, "api_format": api_format, "active": False,
            "started": time.monotonic(), "history": history, "video_url": update[3],
        }
        yield (*update, state, task_id or gr.skip(), gr.Timer(active=False),
               gr.Button(interactive=bool(task_id)), gr.Button(interactive=bool(task_id)))
    if not last_update or not task_id or api_format not in API_PATHS:
        return
    history = state["history"]
    last = history[-1] if history else {}
    # A transport/envelope error is not a terminal task failure.
    terminal = (last.get("stage") != "error"
                and extract_status(last.get("response")) in FAILURE_STATUSES)
    retryable = last.get("stage") != "error" or last.get("retryable", False)
    if history and not state["video_url"] and not terminal and retryable:
        state = dict(state, active=True, started=time.monotonic())
        message = (last_update[0] + f"\n已开启后续自动查询，每 {RECOVERY_INTERVAL_SECONDS} 秒检查一次；"
                   "成功后会自动显示视频和 URL。也可点击“立即查询当前任务”。")
        yield (message, *(gr.skip() for _ in range(6)), state, gr.skip(),
               gr.Timer(RECOVERY_INTERVAL_SECONDS, active=True), gr.Button(interactive=True),
               gr.Button(interactive=True))


def generate_video_with_recovery(
    model: str, mode: str, prompt: str, image_url: str, image_upload: str | None,
    width: Any, height: Any, duration: Any, seed: Any,
    api_format: str = API_FORMAT_SEEDANCE, reference_video_urls: str = "",
    resolution: str = "720p", ratio: str = "16:9",
    generate_audio: bool = True, watermark: bool = False,
) -> Iterator[tuple]:
    yield from _with_task_recovery(generate_video_for_ui(
        model, mode, prompt, image_url, image_upload, width, height, duration, seed,
        api_format, reference_video_urls, resolution, ratio, generate_audio, watermark,
    ), api_format)


def query_task_with_recovery(task_id: str, api_format: str = API_FORMAT_SEEDANCE) -> Iterator[tuple]:
    yield from _with_task_recovery(query_existing_task_for_ui(task_id, api_format),
                                   api_format, (task_id or "").strip())


def _recovery_update(state: dict, message: str) -> tuple:
    """Keep the current player, URL and download intact until a new result exists."""
    return (message, gr.skip(), state["history"], *(gr.skip() for _ in range(4)),
            state, gr.skip(), gr.Timer(RECOVERY_INTERVAL_SECONDS, active=state["active"]),
            gr.Button(interactive=True), gr.Button(interactive=True))


def bounded_history(history: list[dict]) -> list[dict]:
    """Keep upload/submission evidence alongside recent query records."""
    if len(history) <= 240:
        return history
    keep = 2 if history[0].get("stage") == "image_upload" else 1
    return history[:keep] + history[-(240 - keep):]


def recover_task_for_ui(state: dict | None, force: bool = False) -> tuple:
    """One GET per tick, using the saved task's format, never the current form."""
    if not state or not state.get("task_id") or (not force and not state.get("active")):
        return tuple(gr.skip() for _ in range(12))
    state = dict(state)
    if force:
        state.update(active=True, started=time.monotonic())
    task_id = state["task_id"]
    if time.monotonic() - state["started"] >= RECOVERY_TIMEOUT_SECONDS:
        state["active"] = False
        return _recovery_update(state, f"后续自动查询已达到 2 小时上限，已暂停；服务端任务未取消。\n"
                                f"task_id: {task_id}\n点击“立即查询当前任务”可继续取回结果，无需重新生成。")
    settings = load_settings()
    history = list(state.get("history", []))
    try:
        validate_settings(settings)
        with requests.Session() as session:
            response = request_json(session, "GET", build_query_url(
                settings.base_url, task_id, state["api_format"]), settings)
        history.append({"stage": "recovery", "response": redact(response, settings.api_key)})
        # Retain submission evidence and a bounded tail of subsequent checks.
        state["history"] = bounded_history(history)
        status = extract_status(response)
        prefix = f"task_id: {task_id}\n状态: {status}"
        if status in FAILURE_STATUSES:
            state["active"] = False
            return _recovery_update(state, f"生成失败或已终止。\n{prefix}\n"
                                    f"{failure_details(response, settings.api_key)}")
        url = extract_video_url(response)
        if url:
            same_result = url == state.get("video_url")
            state.update(active=False, video_url=url)
            return (f"已取回视频。\n{prefix}", video_html(url), state["history"], url,
                    gr.skip() if same_result else gr.DownloadButton(value=None, interactive=False),
                    gr.skip() if same_result else DOWNLOAD_NOTICE, gr.skip() if same_result else url,
                    state, gr.skip(), gr.Timer(active=False), gr.Button(interactive=True),
                    gr.Button(interactive=True))
        detail = "任务已完成，视频地址尚未就绪" if status in SUCCESS_STATUSES else "任务仍在处理中"
        return _recovery_update(state, f"{detail}，每 {RECOVERY_INTERVAL_SECONDS} 秒自动查询。\n{prefix}")
    except (APIError, ValueError) as exc:
        retryable = isinstance(exc, APIError) and exc.retryable
        history.append({"stage": "recovery_error", "response": getattr(exc, "response", None),
                        "message": redact(str(exc), settings.api_key)})
        state["history"] = bounded_history(history)
        state["active"] = retryable
        action = (f"将在 {RECOVERY_INTERVAL_SECONDS} 秒后继续查询。" if retryable else
                  "自动查询已暂停，请检查配置后点击“立即查询当前任务”。")
        return _recovery_update(state, f"查询暂未成功：{redact(str(exc), settings.api_key)}\n"
                                f"task_id: {task_id}\n{action}")


def resume_task_for_ui(state: dict | None) -> tuple:
    return recover_task_for_ui(state, force=True)


def pause_task_recovery(state: dict | None) -> tuple:
    if not state or not state.get("task_id"):
        return tuple(gr.skip() for _ in range(12))
    state = dict(state, active=False)
    return _recovery_update(state, f"已暂停本页自动查询；服务端任务未取消。\ntask_id: {state['task_id']}\n"
                            "点击“立即查询当前任务”可继续取回结果。")


def prepare_video_download(video_url: str) -> Iterator[tuple[str, Any]]:
    """Observe a background download; cancellation never blocks on the CDN."""
    yield DOWNLOAD_NOTICE, gr.DownloadButton(value=None, interactive=False)
    if not video_url:
        return
    try:
        job = VIDEO_CACHE.get(validate_url(video_url, "视频 URL"))
        started = time.monotonic()
        initial_bytes = job.progress.downloaded
        previous_bytes = initial_bytes
        while not job.future.done():
            state = job.progress
            if state.downloaded < previous_bytes:
                started = time.monotonic()
                initial_bytes = state.downloaded
            previous_bytes = state.downloaded
            downloaded = state.downloaded / 1024**2
            total = f" / {state.total / 1024**2:.1f} MiB" if state.total else " MiB"
            elapsed = max(time.monotonic() - started, 0.1)
            speed = max(0, state.downloaded - initial_bytes) / elapsed / 1024
            message = f"{state.mode} · {downloaded:.1f}{total} · {speed:.0f} KiB/s"
            yield message, gr.skip()
            time.sleep(0.5)
        path = job.future.result()
        size = path.stat().st_size / 1024**2
        yield f"已准备好 · {size:.1f} MiB · 点击“下载视频”从本地缓存保存。", gr.DownloadButton(value=str(path), interactive=True)
    except (DownloadError, ValueError, OSError) as exc:
        yield f"下载准备失败：{exc} 可点击“重试下载”，或复制视频 URL 直接下载。", gr.DownloadButton(value=None, interactive=False)


def generate_images_for_ui(
    model: str, prompt: str, n: Any, size: str, quality: str, output_format: str,
) -> Iterator[tuple]:
    """Generate once, then display locally saved images and recoverable URLs."""
    settings = load_settings()
    empty_selection = gr.Dropdown(choices=[], value=None, interactive=False)
    try:
        validate_settings(settings)
        payload = build_image_payload(model, prompt, n, size, quality, output_format)
        yield ("正在生成图片，请稍候…", [], [], "", {}, [], empty_selection,
               gr.Button(interactive=False))
        result = generate_images(settings.base_url, settings.api_key, payload, APP_DIR / "output" / "images")
        choices = [(f"第 {index + 1} 张", str(index)) for index, item in enumerate(result.items)
                   if item.get("path") or item.get("url")]
        message = f"已保存 {len(result.paths)} 张图片。可下载，或选择一张用于图生视频。"
        if result.errors:
            message += "\n部分结果未能保存：\n" + "\n".join(result.errors)
            message += "\n有原始 URL 时可复制打开；不要为下载失败重复生成。"
        yield (message, result.paths, result.paths, "\n".join(result.urls), result.summary,
               result.items, gr.Dropdown(choices=choices, value=choices[0][1] if choices else None,
                                        interactive=bool(choices)), gr.Button(interactive=bool(choices)))
    except (ValueError, ImageGenerationError) as exc:
        yield (f"图片生成失败：{redact(str(exc), settings.api_key)}", [], [], "", {}, [],
               empty_selection, gr.Button(interactive=False))


def use_generated_image(selection: str | None, items: list[dict] | None) -> tuple:
    """Fill the video form only; never create a video on an image selection."""
    try:
        index = integer_value(selection, "图片序号")
        if not items or not 0 <= index < len(items):
            raise ValueError
        item = items[index]
        url, path = item.get("url") or "", item.get("path")
        if not url and not path:
            raise ValueError
    except (ValueError, TypeError):
        raise gr.Error("请先生成图片，再选择可用的图片。") from None
    return (
        "image2video", url, path, gr.Group(visible=True), gr.Group(visible=False),
        gr.Tabs(selected="video"),
        f"已选择第 {index + 1} 张图片作为首帧。请填写动作提示词，再点击“生成视频”。",
    )


def image_hosting_notice() -> str:
    provider = os.getenv("IMAGE_HOST_PROVIDER", "none").strip().lower()
    enabled = provider == "imgbb" and bool(os.getenv("IMGBB_API_KEY", "").strip())
    status = "已启用 ImgBB 自动上传" if enabled else "未启用自动上传或缺少图床密钥"
    return (
        f"**图床状态：{status}。**\n\n"
        "填写 image_url 时优先使用该地址；否则提交视频时会将本地图片上传到 ImgBB，再传入图片 URL。"
        "启用后，所选素材会发送到第三方图床并获得公开访问链接。\n\n"
        "配置方法：在 `.env` 设置 `IMAGE_HOST_PROVIDER=imgbb` 和 `IMGBB_API_KEY` 后重启。"
        "默认 `none` 为关闭；图床密钥与 Modex 密钥分开配置。"
    )


def build_app() -> gr.Blocks:
    settings = load_settings()
    with gr.Blocks(title="Modex Studio · AI 创作工作台", analytics_enabled=False, fill_width=True) as demo:
        download_url = gr.State("")
        current_task = gr.State({})
        recovery_timer = gr.Timer(RECOVERY_INTERVAL_SECONDS, active=False)
        gr.HTML(STUDIO_HEADER)
        with gr.Tabs(selected="video", elem_id="creation-tabs") as generation_tabs:
            with gr.Tab("Seedance 视频", id="video"):
                with gr.Row(elem_classes=["workspace-row"]):
                    with gr.Column(scale=5, min_width=320, elem_classes=["studio-card", "composer-card"]):
                        gr.HTML('<div class="section-heading"><span class="eyebrow">01 / CREATE</span>'
                                '<h2>描述你的画面</h2><p>把想象写下来，让镜头开始流动。</p></div>')
                        mode = gr.Radio(
                            [("文字生成", "text2video"), ("图片驱动", "image2video"), ("视频参考", "reference2video")],
                            value="text2video", label="创作方式", elem_id="video-mode",
                        )
                        prompt = gr.Textbox(
                            label="画面描述", lines=5, elem_classes=["prompt-field"],
                            placeholder="例如：清晨的海边，一只海鸥掠过浪尖。柔和的金色光线洒在水面，镜头缓慢向前推进…",
                        )
                        gr.Markdown("写下主体、动作与场景，再加一点光线和镜头语言。", elem_classes=["field-hint"])
                        with gr.Group(visible=False, elem_classes=["field-group"]) as reference_fields:
                            reference_video_urls = gr.Textbox(
                                label="参考视频链接", lines=3,
                                info="每行一个公网视频直链，支持 1–3 个。",
                                placeholder="https://example.com/reference.mp4",
                            )
                            gr.Markdown(
                                "在描述中说明想参考的动作、节奏或运镜。可添加图片保持主体或风格；"
                                "图片参考不保证与首帧一致。视频分享页面与本地路径不可用。",
                                elem_classes=["field-hint"],
                            )
                        with gr.Group(visible=False, elem_classes=["field-group"]) as image_fields:
                            image_url = gr.Textbox(label="首帧图片链接（优先使用）", placeholder="https://example.com/image.jpg")
                            image_upload = gr.Image(label="上传本地图片", type="filepath", sources=["upload"], height=200)
                            gr.Markdown("本地图片在提交时上传至已配置的图床；填写链接时优先使用链接。",
                                        elem_classes=["field-hint"])
                            with gr.Accordion("图床配置与素材说明", open=False, elem_classes=["studio-accordion"]):
                                gr.Markdown(image_hosting_notice())
                        gr.HTML('<div class="form-divider"><span>画面设置</span></div>')
                        with gr.Group(elem_classes=["field-group"]) as seedance_fields:
                            with gr.Row(elem_classes=["compact-row"]):
                                resolution = gr.Dropdown(RESOLUTIONS, value="720p", label="清晰度", min_width=100)
                                ratio = gr.Dropdown(RATIOS, value="16:9", label="画面比例", min_width=100)
                            with gr.Row(elem_classes=["compact-row"]):
                                generate_audio = gr.Checkbox(value=True, label="生成音频")
                                watermark = gr.Checkbox(value=False, label="添加水印")
                        with gr.Group(visible=False, elem_classes=["field-group"]) as legacy_fields:
                            with gr.Row(elem_classes=["compact-row"]):
                                width = gr.Number(label="画面宽度", value=1280, precision=0, minimum=1, min_width=100)
                                height = gr.Number(label="画面高度", value=720, precision=0, minimum=1, min_width=100)
                        with gr.Row(elem_classes=["compact-row"]):
                            duration = gr.Number(label="视频时长 / 秒", value=5, precision=0, minimum=1, min_width=100)
                            seed = gr.Number(label="随机种子", value=0, precision=0, min_width=100)
                        with gr.Accordion("模型与接口设置", open=False, elem_classes=["studio-accordion"]):
                            model = gr.Textbox(label="视频模型", value=settings.default_model, placeholder="填写账号可用的 Seedance 模型名称")
                            api_format = gr.Dropdown(
                                [("Seedance 2.0（当前文档）", API_FORMAT_SEEDANCE), ("旧版 Modex（兼容原有任务）", API_FORMAT_LEGACY)],
                                value=API_FORMAT_SEEDANCE, label="接口格式（生成与查询共用）",
                            )
                            gr.Markdown("视频参考需使用支持多模态输入的 Seedance 2.0 模型。清晰度、时长及素材限制以所选模型为准。",
                                        elem_classes=["field-hint"])
                        submit = gr.Button("开始生成视频", variant="primary", elem_classes=["create-button"])
                        with gr.Accordion("找回已有任务", open=False, elem_classes=["studio-accordion"]):
                            gr.Markdown("粘贴任务 ID 即可取回结果。请在“模型与接口设置”中选择创建任务时的接口格式。",
                                        elem_classes=["field-hint"])
                            existing_task_id = gr.Textbox(label="任务 ID", placeholder="粘贴 task_id")
                            query = gr.Button("查询已有任务")
                    with gr.Column(scale=6, min_width=320, elem_classes=["studio-card", "preview-card"]):
                        gr.HTML('<div class="section-heading"><span class="eyebrow">02 / PREVIEW</span>'
                                '<h2>作品预览</h2><p>从灵感到成片，在这里看见结果。</p></div>')
                        video = gr.HTML(value=video_html(None), elem_id="video-stage")
                        status = gr.Textbox(label="任务状态", value="准备就绪 · 写下创意，开始生成", lines=2,
                                            max_lines=5, interactive=False, elem_classes=["status-field"])
                        with gr.Row(elem_classes=["compact-row"]):
                            resume_query = gr.Button("立即查询当前任务", size="sm", interactive=False)
                            pause_query = gr.Button("暂停自动查询", size="sm", interactive=False)
                        with gr.Row(elem_classes=["compact-row"]):
                            download = gr.DownloadButton("下载视频", interactive=False, variant="secondary", scale=3)
                            retry_download = gr.Button("重试下载", size="sm", scale=1)
                        download_status = gr.Textbox(label="下载进度", value=DOWNLOAD_NOTICE, lines=2,
                                                     interactive=False, elem_classes=["status-field"])
                        with gr.Accordion("视频链接与任务详情", open=False, elem_classes=["studio-accordion"]):
                            result_url = gr.Textbox(label="视频原始链接", interactive=False, buttons=["copy"])
                            gr.Markdown("请保持页面打开。快速查询超过 15 分钟或暂时超时后，每 30 秒继续检查，最多 2 小时；"
                                        "成功后自动显示视频与下载入口。暂停查询不会取消服务端任务。",
                                        elem_classes=["field-hint"])
                            raw_response = gr.JSON(label="响应 JSON", value=[])
            build_h3_tab(demo)
            with gr.Tab("图片生成", id="image"):
                generated_items = gr.State([])
                with gr.Row(elem_classes=["workspace-row"]):
                    with gr.Column(scale=5, min_width=320, elem_classes=["studio-card", "composer-card"]):
                        gr.HTML('<div class="section-heading"><span class="eyebrow">01 / CREATE</span>'
                                '<h2>定格一个想象</h2><p>描述光线、构图与风格，创作你的下一张画面。</p></div>')
                        image_prompt = gr.Textbox(label="画面描述", lines=6, elem_classes=["prompt-field"],
                                                  placeholder="例如：一座漂浮在云端的玻璃温室，植物从窗边垂落。午后暖光，柔和的胶片质感，广角构图…")
                        gr.Markdown("具体的主体与风格，能让画面更接近你的想象。", elem_classes=["field-hint"])
                        gr.HTML('<div class="form-divider"><span>画面设置</span></div>')
                        with gr.Row(elem_classes=["compact-row"]):
                            image_size = gr.Dropdown(IMAGE_SIZES, value="1024x1024", label="图片尺寸", min_width=100)
                            image_quality = gr.Dropdown(
                                [("自动", "auto"), ("高品质", "high"), ("标准", "medium"), ("基础", "low")],
                                value="auto", label="图片质量", min_width=100,
                            )
                        with gr.Row(elem_classes=["compact-row"]):
                            image_count = gr.Number(label="生成数量", value=1, minimum=1, maximum=10, precision=0, min_width=100)
                            image_format = gr.Dropdown(IMAGE_FORMATS, value="png", label="文件格式", min_width=100)
                        with gr.Accordion("模型设置", open=False, elem_classes=["studio-accordion"]):
                            image_model = gr.Textbox(label="图片模型", value=settings.default_image_model)
                            gr.Markdown("图片与视频共用 Modex 连接配置。尺寸、质量和数量的支持情况以所选模型为准。",
                                        elem_classes=["field-hint"])
                        image_submit = gr.Button("开始生成图片", variant="primary", elem_classes=["create-button"])
                        gr.HTML('<div class="workflow-note"><span>从静帧，到动态</span>'
                                '<p>生成后，可将喜欢的图片用作视频首帧，继续演绎你的故事。</p></div>')
                    with gr.Column(scale=6, min_width=320, elem_classes=["studio-card", "preview-card"]):
                        gr.HTML('<div class="section-heading"><span class="eyebrow">02 / GALLERY</span>'
                                '<h2>画面预览</h2><p>留住每一次灵感，也让故事继续。</p></div>')
                        image_gallery = gr.Gallery(label="生成的图片", columns=2, object_fit="contain", type="filepath",
                                                   height=360, elem_id="image-gallery")
                        image_status = gr.Textbox(label="图片生成状态", value="准备就绪 · 描述画面，开始创作", lines=2,
                                                  max_lines=5, interactive=False, elem_classes=["status-field"])
                        image_files = gr.File(label="下载图片（本地文件）", file_count="multiple", interactive=False)
                        with gr.Row(elem_classes=["compact-row"]):
                            generated_selection = gr.Dropdown(choices=[], label="选择一张图片", interactive=False, min_width=140, scale=2)
                            use_image = gr.Button("用于视频首帧 →", interactive=False, scale=1)
                        gr.Markdown("选好图片，转到视频页补充动作描述，再开始生成。仅本地图片需启用图床。",
                                    elem_classes=["field-hint"])
                        with gr.Accordion("图片链接与响应详情", open=False, elem_classes=["studio-accordion"]):
                            generated_urls = gr.Textbox(label="图片原始链接", lines=3, interactive=False, buttons=["copy"])
                            image_response = gr.JSON(label="图片响应（Base64 内容省略）", value={})
        gr.HTML('<div class="studio-footer"><span>MODEX STUDIO</span>'
                '<span>文字成画 · 灵感成片</span></div>')
        image_submit.click(
            fn=generate_images_for_ui,
            inputs=[image_model, image_prompt, image_count, image_size, image_quality, image_format],
            outputs=[image_status, image_gallery, image_files, generated_urls, image_response,
                     generated_items, generated_selection, use_image],
            concurrency_limit=1, concurrency_id="modex_images", trigger_mode="once", api_name=False,
        )
        use_image.click(
            fn=use_generated_image, inputs=[generated_selection, generated_items],
            outputs=[mode, image_url, image_upload, image_fields, reference_fields, generation_tabs, status],
            queue=False, api_name=False,
        )
        mode.change(
            lambda value: (
                gr.Group(visible=value in {"image2video", "reference2video"}),
                gr.Group(visible=value == "reference2video"),
                gr.Textbox(label="参考图片链接（可选，优先使用）" if value == "reference2video" else "首帧图片链接（优先使用）"),
            ),
            inputs=mode, outputs=[image_fields, reference_fields, image_url], queue=False,
        )
        api_format.change(
            lambda value: (gr.Group(visible=value == API_FORMAT_SEEDANCE), gr.Group(visible=value == API_FORMAT_LEGACY)),
            inputs=api_format, outputs=[seedance_fields, legacy_fields], queue=False,
        )
        download_event = gr.on(
            triggers=[result_url.change, retry_download.click],
            fn=prepare_video_download,
            inputs=download_url,
            outputs=[download_status, download],
            trigger_mode="always_last",
            concurrency_limit=2,
            show_progress="hidden",
            api_name=False,
        )
        task_outputs = [status, video, raw_response, result_url, download, download_status, download_url,
                        current_task, existing_task_id, recovery_timer, resume_query, pause_query]
        submit_event = submit.click(
            fn=generate_video_with_recovery,
            inputs=[model, mode, prompt, image_url, image_upload, width, height, duration, seed,
                    api_format, reference_video_urls, resolution, ratio, generate_audio, watermark],
            outputs=task_outputs,
            cancels=[download_event],
            concurrency_limit=1,
            concurrency_id="modex_tasks",
            trigger_mode="once",
            api_name=False,
        )
        query.click(
            fn=query_task_with_recovery,
            inputs=[existing_task_id, api_format],
            outputs=task_outputs,
            cancels=[download_event],
            concurrency_limit=1,
            concurrency_id="modex_tasks",
            trigger_mode="once",
            api_name=False,
        )
        recovery_event = recovery_timer.tick(
            fn=recover_task_for_ui, inputs=current_task, outputs=task_outputs,
            concurrency_limit=1, concurrency_id="modex_tasks", trigger_mode="once",
            show_progress="hidden", api_name=False,
        )
        resume_query.click(
            fn=resume_task_for_ui, inputs=current_task, outputs=task_outputs,
            cancels=[submit_event, recovery_event],
            concurrency_limit=1, concurrency_id="modex_tasks", trigger_mode="once",
            show_progress="hidden", api_name=False,
        )
        pause_query.click(
            fn=pause_task_recovery, inputs=current_task, outputs=task_outputs,
            cancels=[submit_event, recovery_event],
            concurrency_limit=1, concurrency_id="modex_tasks", trigger_mode="once",
            show_progress="hidden", api_name=False,
        )
    return demo


if __name__ == "__main__":
    build_app().queue(max_size=8).launch(
        server_name="127.0.0.1", server_port=7860, share=False,
        theme=studio_theme(), css=STUDIO_CSS + H3_CSS, footer_links=[],
        blocked_paths=[str(APP_DIR / ".env"), str(APP_DIR / ".local"), str(APP_DIR / ".git")],
    )
