"""Opt-in ImgBB uploads for video APIs that require public image URLs."""

from __future__ import annotations

import io
import ipaddress
import math
import os
import re
import warnings
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping
from urllib.parse import unquote, urlsplit

import requests
from PIL import Image, UnidentifiedImageError


IMGBB_UPLOAD_URL = "https://api.imgbb.com/1/upload"
MAX_IMAGE_BYTES = 32 * 1024 * 1024
MAX_IMAGE_PIXELS = 40_000_000
IMAGE_FORMATS = {
    "PNG": ("image.png", "image/png"),
    "JPEG": ("image.jpg", "image/jpeg"),
    "WEBP": ("image.webp", "image/webp"),
    "GIF": ("image.gif", "image/gif"),
}


class ImageHostingError(ValueError):
    """A safe, user-facing upload failure with no upstream response details."""


@dataclass(frozen=True)
class ImageHostingConfig:
    provider: str = "none"
    api_key: str = field(default="", repr=False)
    timeout: float = 60

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> ImageHostingConfig:
        """Use the environment already loaded by the app; never read other projects."""
        values = os.environ if environ is None else environ
        return cls(
            provider=values.get("IMAGE_HOST_PROVIDER", "none").strip().lower() or "none",
            api_key=values.get("IMGBB_API_KEY", "").strip(),
        )


def validate_public_image_url(value: str) -> str:
    """Reject malformed URLs and explicitly local addresses without fetching them."""
    valid = isinstance(value, str) and not any(
        ord(char) <= 32 or ord(char) == 127 or char == "\\" for char in value
    )
    try:
        parsed = urlsplit(value) if valid else None
        host = parsed.hostname if parsed else None
        valid = bool(
            parsed
            and parsed.scheme in {"http", "https"}
            and host
            and parsed.username is None
            and parsed.password is None
            and not parsed.fragment
        )
        if valid:
            _ = parsed.port
            host = host.rstrip(".").lower()
            try:
                address = ipaddress.ip_address(host)
            except ValueError:
                ascii_host = host.encode("idna").decode("ascii")
                labels = ascii_host.split(".")
                valid = (
                    len(labels) >= 2
                    and len(ascii_host) <= 253
                    and not ascii_host.endswith((".localhost", ".local", ".internal", ".lan", ".home"))
                    and not labels[-1].isdigit()
                    and all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label) for label in labels)
                )
            else:
                valid = address.is_global
    except (ValueError, UnicodeError, TypeError):
        valid = False
    if not valid:
        raise ImageHostingError("图片地址必须是无账号信息、可公开访问的 HTTP(S) URL。")
    return value


def _read_image(path: str | Path) -> tuple[bytes, str, str]:
    try:
        with Path(path).open("rb") as stream:
            content = stream.read(MAX_IMAGE_BYTES + 1)
    except (OSError, TypeError, ValueError):
        raise ImageHostingError("无法读取上传图片，请重新选择文件。") from None
    if len(content) > MAX_IMAGE_BYTES:
        raise ImageHostingError("上传图片不能超过 32 MiB。")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(content)) as image:
                image_format = image.format
                if image_format not in IMAGE_FORMATS:
                    raise ImageHostingError("仅支持 PNG、JPEG、WebP 或 GIF 图片。")
                if image.width * image.height > MAX_IMAGE_PIXELS:
                    raise ImageHostingError("上传图片不能超过 4000 万像素。")
                image.verify()
            with Image.open(io.BytesIO(content)) as image:
                image.load()
    except ImageHostingError:
        raise
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError,
            Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise ImageHostingError("上传文件不是有效图片，或图片尺寸过大。") from None
    filename, mime_type = IMAGE_FORMATS[image_format]
    return content, filename, mime_type


def _url_contains_api_key(url: str, api_key: str) -> bool:
    """Reject a credential echoed anywhere in a URL, including escaped forms."""
    candidate = url
    while True:
        if api_key in candidate:
            return True
        decoded = unquote(candidate)
        if decoded == candidate:
            return False
        candidate = decoded


class ImgBBImageHost:
    def __init__(self, config: ImageHostingConfig):
        self.config = config

    def upload_image(self, path: str | Path, session: requests.Session | None = None) -> str:
        """Upload once, with no retries, redirects, or persistent URL cache.

        The default session is separate from the Modex session. A supplied session
        must also be dedicated to image hosting, without generation credentials.
        """
        if self.config.provider == "none":
            raise ImageHostingError("自动上传未启用，请配置 IMAGE_HOST_PROVIDER=imgbb 和 IMGBB_API_KEY。")
        if self.config.provider != "imgbb":
            raise ImageHostingError("不支持的图床配置；IMAGE_HOST_PROVIDER 请填写 none 或 imgbb。")
        if not self.config.api_key.strip():
            raise ImageHostingError("启用 ImgBB 自动上传需要填写独立的 IMGBB_API_KEY。")
        if not isinstance(self.config.timeout, (int, float)) or not math.isfinite(self.config.timeout) or self.config.timeout <= 0:
            raise ImageHostingError("图床请求超时必须是正数。")
        content, filename, mime_type = _read_image(path)
        if session is None:
            with requests.Session() as own_session:
                return self._upload(own_session, content, filename, mime_type)
        return self._upload(session, content, filename, mime_type)

    def _upload(self, session: requests.Session, content: bytes, filename: str, mime_type: str) -> str:
        try:
            response = session.post(
                IMGBB_UPLOAD_URL,
                files={
                    "key": (None, self.config.api_key),
                    "image": (filename, content, mime_type),
                },
                timeout=(10, self.config.timeout),
                allow_redirects=False,
            )
        except requests.RequestException:
            raise ImageHostingError("图床上传请求失败，请检查网络和 ImgBB 配置。") from None
        try:
            if 300 <= response.status_code < 400:
                raise ImageHostingError("图床返回重定向，已停止上传。")
            if not 200 <= response.status_code < 300:
                raise ImageHostingError(f"图床上传失败（HTTP {response.status_code}）。")
            try:
                payload = response.json()
            except ValueError:
                raise ImageHostingError("图床返回的内容不是有效 JSON。") from None
            data = payload.get("data") if isinstance(payload, dict) else None
            if not isinstance(data, dict) or payload.get("success") is False:
                raise ImageHostingError("图床未返回有效图片地址。")
            url = data.get("url")
            if not isinstance(url, str):
                raise ImageHostingError("图床未返回有效图片地址。")
            if _url_contains_api_key(url, self.config.api_key):
                raise ImageHostingError("图床返回的图片地址包含敏感凭据，已停止处理。")
            return validate_public_image_url(url)
        finally:
            response.close()
