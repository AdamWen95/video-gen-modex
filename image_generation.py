"""Single-attempt Modex image generation and bounded local image downloads.

Only generated local files belong in a Gradio gallery. Source URLs are returned
separately so a failed CDN download never requires another paid generation.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import io
import json
import math
import re
import time
import warnings
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any
from urllib.parse import unquote, urljoin, urlsplit

import requests
from PIL import Image, UnidentifiedImageError


DEFAULT_IMAGE_MODEL = "gpt-image-2.5-sunburst"
IMAGE_SIZES = [
    "1024x1024", "1536x1024", "1024x1536", "2048x2048", "2048x1152",
    "3840x2160", "2160x3840", "1920x1080", "1080x1920",
]
IMAGE_QUALITIES = ["auto", "low", "medium", "high"]
IMAGE_FORMATS = ["png", "jpeg", "webp"]
IMAGE_REQUEST_TIMEOUT = (10, 600)
IMAGE_DOWNLOAD_TIMEOUT = (10, 30)
MAX_IMAGE_BYTES = 32 * 1024**2
MAX_IMAGE_RESPONSE_BYTES = 128 * 1024**2
MAX_IMAGE_PIXELS = 50_000_000
MAX_DOWNLOAD_SECONDS = 180
CHUNK_SIZE = 64 * 1024
_SUFFIXES = {"PNG": ".png", "JPEG": ".jpg", "WEBP": ".webp"}
_USAGE_FIELDS = {
    "input_tokens", "output_tokens", "total_tokens", "cached_tokens",
    "text_tokens", "image_tokens", "input_tokens_details", "output_tokens_details",
}


class ImageGenerationError(Exception):
    """An error safe to display; never contains raw HTTP bodies or credentials."""


class _NoAuth(requests.auth.AuthBase):
    """Skip implicit netrc credentials while retaining environment proxies."""

    def __call__(self, request):
        request.headers.pop("Authorization", None)
        return request


class _BearerAuth(requests.auth.AuthBase):
    """Prevent netrc credentials from replacing the intended Modex key."""

    def __init__(self, api_key: str):
        self._api_key = api_key

    def __call__(self, request):
        request.headers["Authorization"] = f"Bearer {self._api_key}"
        return request


@dataclass
class ImageGenerationResult:
    paths: list[str] = field(default_factory=list)
    urls: list[str] = field(default_factory=list, repr=False)
    errors: list[str] = field(default_factory=list)
    summary: dict[str, Any] = field(default_factory=dict)
    # Keep correspondence when some entries fail to download or have no URL.
    items: list[dict[str, str | None]] = field(default_factory=list, repr=False)


def build_image_payload(
    model: str, prompt: str, n: Any = 1, size: str = "1024x1024",
    quality: str = "auto", output_format: str = "png",
) -> dict[str, Any]:
    """Validate the documented images/generations JSON without making requests."""
    if not isinstance(model, str) or not isinstance(prompt, str):
        raise ValueError("图片模型名称和 prompt 必须是文本。")
    model, prompt = model.strip(), prompt.strip()
    if not model:
        raise ValueError("请填写图片模型名称。")
    if not 1 <= len(prompt) <= 4000:
        raise ValueError("图片 prompt 长度必须为 1–4000 个字符。")
    try:
        number = float(n)
        if isinstance(n, bool) or not math.isfinite(number) or not number.is_integer():
            raise ValueError
        count = int(number)
    except (TypeError, ValueError, OverflowError):
        raise ValueError("图片数量 n 必须是 1–10 的整数。") from None
    if not 1 <= count <= 10:
        raise ValueError("图片数量 n 必须是 1–10 的整数。")
    if size not in IMAGE_SIZES:
        raise ValueError("请选择支持的图片尺寸。")
    if quality not in IMAGE_QUALITIES:
        raise ValueError("请选择支持的图片质量。")
    if output_format not in IMAGE_FORMATS:
        raise ValueError("请选择 PNG、JPEG 或 WebP 图片格式。")
    return {
        "model": model, "prompt": prompt, "n": count, "size": size,
        "quality": quality, "output_format": output_format,
    }


def _validate_url(value: Any, label: str) -> str:
    try:
        if not isinstance(value, str) or any(char.isspace() for char in value):
            raise ValueError
        parsed = urlsplit(value)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError
        _ = parsed.port
    except (TypeError, ValueError):
        raise ImageGenerationError(f"{label}必须是完整的 HTTP(S) URL，且不能包含用户名或密码。") from None
    return value


def _contains_secret(value: str, api_key: str) -> bool:
    """Also reject credentials hidden in a URL through percent encoding."""
    for _ in range(4):
        if api_key and api_key in value:
            return True
        decoded = unquote(value)
        if decoded == value:
            break
        value = decoded
    return False


def _read_bounded(response: requests.Response, limit: int, *, started: float | None = None) -> bytes:
    length = response.headers.get("Content-Length", "")
    if length.isdigit() and int(length) > limit:
        raise ImageGenerationError("响应内容超过大小限制，未保存文件。")
    chunks, received = [], 0
    for chunk in response.iter_content(CHUNK_SIZE):
        if started is not None and time.monotonic() - started > MAX_DOWNLOAD_SECONDS:
            raise ImageGenerationError("图片下载超过 3 分钟，原始 URL 仍可使用。")
        if not chunk:
            continue
        received += len(chunk)
        if received > limit:
            raise ImageGenerationError("响应内容超过大小限制，未保存文件。")
        chunks.append(chunk)
    if not received:
        raise ImageGenerationError("服务返回了空响应。")
    # Content-Length counts encoded bytes, so only compare uncompressed bodies.
    if length.isdigit() and response.headers.get("Content-Encoding", "identity").lower() in {"", "identity"}:
        if received != int(length):
            raise ImageGenerationError("响应传输不完整，未保存文件。")
    return b"".join(chunks)


def _error_detail(data: Any, api_key: str) -> str:
    """Keep actionable upstream reasons, never raw bodies or image payloads."""
    if not isinstance(data, dict):
        return ""
    error = data.get("error")
    candidates = ([error.get("message"), error.get("detail")] if isinstance(error, dict) else [error])
    candidates.extend([data.get("message"), data.get("detail")])
    message = next((item for item in candidates if isinstance(item, str) and item.strip()), "")
    if not message:
        return ""
    # Decode before redacting so an echoed URL-encoded token is hidden too.
    # Check slightly beyond the display boundary so a split token cannot leak.
    message = message[:max(4000, len(api_key) * 16)]
    for _ in range(4):
        decoded = unquote(message)
        if decoded == message:
            break
        message = decoded
    if api_key:
        message = message.replace(api_key, "[已隐藏密钥]")
    message = re.sub(r"(?i)(?:https?://|data:)\S+", "[地址或图片数据已隐藏]", message)
    message = re.sub(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]+", "Bearer [已隐藏密钥]", message)
    message = re.sub(r"[A-Za-z0-9+/=_-]{64,}", "[长数据已隐藏]", message)
    message = " ".join(message.split())
    return message[:1000] + ("…" if len(message) > 1000 else "")


def _request_images(base_url: str, api_key: str, payload: dict[str, Any]) -> dict[str, Any]:
    base_url = _validate_url((base_url or "").strip().rstrip("/"), "MODEX_BASE_URL ")
    parsed = urlsplit(base_url)
    if parsed.query or parsed.fragment:
        raise ValueError("MODEX_BASE_URL 请填写服务根地址，不要包含查询参数或 # 片段。")
    if not api_key or not api_key.strip():
        raise ValueError("请先在 .env 中填写 MODEX_API_KEY，然后重启应用。")
    if "\r" in api_key or "\n" in api_key:
        raise ValueError("MODEX_API_KEY 格式不正确。")
    if _contains_secret(base_url, api_key):
        raise ValueError("MODEX_BASE_URL 不能包含 API 密钥。")
    try:
        # requests' default adapter has no retries; disable redirects explicitly
        # so a charged POST is never replayed at another endpoint.
        with requests.post(
            f"{base_url}/v1/images/generations",
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            auth=_BearerAuth(api_key),
            json=payload, timeout=IMAGE_REQUEST_TIMEOUT, allow_redirects=False, stream=True,
        ) as response:
            if 300 <= response.status_code < 400:
                raise ImageGenerationError("图片接口返回重定向，已停止；请检查 MODEX_BASE_URL，未自动重试。")
            if not 200 <= response.status_code < 300:
                detail = ""
                try:
                    raw_error = _read_bounded(response, min(MAX_IMAGE_RESPONSE_BYTES, 64 * 1024))
                    detail = _error_detail(json.loads(raw_error), api_key)
                except (ImageGenerationError, ValueError, UnicodeError):
                    pass
                reason = f"：{detail}" if detail else ""
                raise ImageGenerationError(f"图片接口返回 HTTP {response.status_code}{reason}；未自动重试，请检查服务端记录。")
            raw = _read_bounded(response, MAX_IMAGE_RESPONSE_BYTES)
    except requests.RequestException:
        raise ImageGenerationError(
            "图片生成连接失败或等待超时；请求可能已被服务端受理，未自动重试，请先检查服务端记录。"
        ) from None
    try:
        data = json.loads(raw)
    except (ValueError, UnicodeError):
        raise ImageGenerationError("图片接口返回了非 JSON 内容；未自动重试，请检查服务端记录。") from None
    if not isinstance(data, dict):
        raise ImageGenerationError("图片接口响应格式不正确；未自动重试。")
    if data.get("error") or data.get("success") is False or data.get("status") in ("failed", "error"):
        detail = _error_detail(data, api_key)
        reason = f"：{detail}" if detail else ""
        raise ImageGenerationError(f"图片服务报告生成失败{reason}；未自动重试，请检查服务端记录。")
    if not isinstance(data.get("data"), list) or not data["data"]:
        detail = _error_detail(data, api_key)
        reason = f"：{detail}" if detail else ""
        raise ImageGenerationError(f"图片接口没有返回图片{reason}；未自动重试，请检查服务端记录。")
    if len(data["data"]) > 10:
        raise ImageGenerationError("图片接口返回了超过 10 张图片，已停止处理；未自动重试。")
    return data


def _download_image(url: str, api_key: str) -> bytes:
    started = time.monotonic()
    try:
        # A new, unauthenticated session never inherits the Modex Bearer header.
        # Explicit auth bypasses netrc without disabling corporate proxies.
        with requests.Session() as session:
            session.auth = _NoAuth()
            for _ in range(6):
                _validate_url(url, "图片地址")
                if _contains_secret(url, api_key):
                    raise ImageGenerationError("图片地址包含 API 密钥，已拒绝下载。")
                with session.get(
                    url, headers={"Accept-Encoding": "identity"}, stream=True,
                    timeout=IMAGE_DOWNLOAD_TIMEOUT, allow_redirects=False,
                ) as response:
                    if response.status_code in {301, 302, 303, 307, 308}:
                        location = response.headers.get("Location")
                        if not location:
                            raise ImageGenerationError("图片源站返回了无效重定向。")
                        url = urljoin(url, location)
                        continue
                    if response.status_code != 200:
                        raise ImageGenerationError(f"图片下载返回 HTTP {response.status_code}，原始 URL 仍可使用。")
                    content_type = response.headers.get("Content-Type", "").split(";", 1)[0].lower()
                    if content_type.startswith("text/") or "json" in content_type or "xml" in content_type:
                        raise ImageGenerationError("图片源站返回了错误页面，未保存为图片。")
                    return _read_bounded(response, MAX_IMAGE_BYTES, started=started)
            raise ImageGenerationError("图片下载重定向次数过多，原始 URL 仍可使用。")
    except requests.RequestException:
        raise ImageGenerationError("图片下载失败或超时，原始 URL 仍可使用；未重新生成图片。") from None


def _decode_image(value: Any) -> bytes:
    if not isinstance(value, str) or not value:
        raise ImageGenerationError("图片 base64 数据为空或格式不正确。")
    if value.startswith("data:"):
        header, separator, value = value.partition(",")
        if not separator or header.lower() not in {
            "data:image/png;base64", "data:image/jpeg;base64", "data:image/webp;base64",
        }:
            raise ImageGenerationError("图片 base64 数据格式不正确。")
    if len(value) > ((MAX_IMAGE_BYTES + 2) // 3) * 4:
        raise ImageGenerationError("图片超过 32 MiB，未保存文件。")
    try:
        decoded = base64.b64decode(value, validate=True)
    except (ValueError, binascii.Error):
        raise ImageGenerationError("图片 base64 数据格式不正确。") from None
    if len(decoded) > MAX_IMAGE_BYTES:
        raise ImageGenerationError("图片超过 32 MiB，未保存文件。")
    return decoded


def _save_image(content: bytes, directory: Path) -> str:
    """Verify actual PNG/JPEG/WebP bytes before publishing an atomic file."""
    if not content or len(content) > MAX_IMAGE_BYTES:
        raise ImageGenerationError("图片内容为空或超过 32 MiB，未保存文件。")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(content)) as picture:
                suffix = _SUFFIXES.get(picture.format)
                if not suffix or picture.width * picture.height > MAX_IMAGE_PIXELS:
                    raise ImageGenerationError("图片格式不受支持或像素数量过大，未保存文件。")
                picture.verify()
            # verify() checks containers; load() also catches broken pixel data.
            with Image.open(io.BytesIO(content)) as picture:
                picture.load()
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError,
            Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise ImageGenerationError("服务返回的文件不是有效的 PNG、JPEG 或 WebP 图片，未保存文件。") from None
    temporary = None
    try:
        directory = Path(directory).resolve()
        directory.mkdir(parents=True, exist_ok=True)
        destination = directory / f"image-{hashlib.sha256(content).hexdigest()}{suffix}"
        with NamedTemporaryFile(prefix=".image-", suffix=".part", dir=directory, delete=False) as staging:
            temporary = Path(staging.name)
            staging.write(content)
        temporary.replace(destination)
        return str(destination)
    except OSError:
        raise ImageGenerationError("本地图片保存失败，请检查磁盘空间及目录权限。") from None
    finally:
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass


def _safe_usage(value: Any, depth: int = 0) -> dict[str, Any]:
    if not isinstance(value, dict) or depth > 2:
        return {}
    safe = {}
    for key in _USAGE_FIELDS:
        entry = value.get(key)
        if isinstance(entry, (int, float)) and not isinstance(entry, bool) and 0 <= entry <= 2**63 - 1:
            safe[key] = entry
        elif isinstance(entry, dict):
            nested = _safe_usage(entry, depth + 1)
            if nested:
                safe[key] = nested
    return safe


def generate_images(
    base_url: str, api_key: str, payload: dict[str, Any], directory: Path,
) -> ImageGenerationResult:
    """Submit exactly once, then save URL/base64 results and report partial failure.

    ``items`` retains upstream order and each file's source URL. ``paths`` only
    contains verified local files. ``summary`` intentionally contains neither
    upstream free text, signed URLs nor base64 data, and is safe for a JSON UI.
    """
    payload = build_image_payload(**payload)
    data = _request_images(base_url, api_key, payload)
    result = ImageGenerationResult()
    for index, item in enumerate(data["data"], 1):
        entry = {"path": None, "url": None, "error": None}
        result.items.append(entry)
        try:
            if not isinstance(item, dict):
                raise ImageGenerationError("返回的图片记录格式不正确。")
            source = item.get("url")
            if source:
                _validate_url(source, "图片地址")
                if _contains_secret(source, api_key):
                    raise ImageGenerationError("图片地址包含 API 密钥，已拒绝下载和显示。")
                entry["url"] = source
                result.urls.append(source)
            if item.get("b64_json"):
                content = _decode_image(item["b64_json"])
            elif entry["url"]:
                content = _download_image(entry["url"], api_key)
            else:
                raise ImageGenerationError("没有返回可用的图片 URL 或 base64 数据。")
            entry["path"] = _save_image(content, directory)
            result.paths.append(entry["path"])
        except ImageGenerationError as exc:
            entry["error"] = f"第 {index} 张：{exc}"
            result.errors.append(entry["error"])
    result.summary = {
        "returned_images": len(result.items), "saved_images": len(result.paths),
        "failed_images": len(result.errors), "usage": _safe_usage(data.get("usage")),
    }
    created = data.get("created")
    if isinstance(created, int) and not isinstance(created, bool) and created >= 0:
        result.summary["created"] = created
    return result
