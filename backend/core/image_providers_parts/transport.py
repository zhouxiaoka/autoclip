"""Image provider request/error models, size mapping, SSRF-safe download, and HTTP transport."""
from __future__ import annotations

import base64
import ipaddress
import re
from dataclasses import dataclass
from functools import wraps
from typing import Any
from urllib.parse import urljoin, urlparse

import requests

from backend.core.failure_attribution import (
    AttributedError,
    ModelResponseInvalid,
    ProviderTransportError,
    attributed,
    build_attribution,
)
from backend.core.llm_providers import is_local_url, normalize_base_url


def _ip():
    from backend.core import image_providers

    return image_providers


class ImageError(AttributedError, RuntimeError):
    """Safe text only. A provider transport failure carries the snapshot built from the original
    request exception (``.attribution``) before ``from None``; other ImageErrors carry none."""

    def __init__(self, message: str, *, unsupported_edit: bool = False):
        super().__init__(message)
        self.unsupported_edit = unsupported_edit


def _cover_failure(message: str, original: BaseException, **kwargs) -> ImageError:
    from backend.core.llm_emit import attribution_snapshot

    snap = attribution_snapshot(original, failure_stage="cover", phase_identity=_ip()._call_identity_var.get())
    return attributed(
        ImageError(message, **kwargs),
        snap,
        http_status=getattr(original, "http_status", None),
        error_code=getattr(original, "error_code", None),
    )


def _image_transport_errors(function):
    """Keep provider transport failures inside the local-cover recovery boundary."""

    @wraps(function)
    def call(*args, **kwargs):
        ip = _ip()
        token = ip._call_identity_var.set(_call_identity(kwargs))
        try:
            return function(*args, **kwargs)
        except requests.exceptions.RequestException as error:
            invalid = isinstance(error, ip._LOCAL_REQUEST_ERRORS) and not isinstance(
                error, requests.exceptions.JSONDecodeError
            )
            if invalid:
                message = "封面服务接口地址无效，请检查模型设置中的 HTTP(S) 地址"
            elif isinstance(error, requests.exceptions.Timeout):
                message = "封面服务请求超时，请检查服务和网络后重试"
            else:
                message = "封面服务连接失败，请检查接口地址与网络后重试"
            if invalid:
                snap = build_attribution(
                    error, local=True, phase_identity=ip._call_identity_var.get(), failure_stage="cover"
                )
                raise attributed(ImageError(message), snap) from None
            if isinstance(error, requests.exceptions.JSONDecodeError):
                raise ip._cover_failure(
                    "封面服务返回格式无效，请检查模型设置后重试",
                    ModelResponseInvalid(type(error).__name__),
                ) from None
            status = getattr(getattr(error, "response", None), "status_code", None)
            transport = ProviderTransportError(
                type(error).__name__,
                http_status=status,
                timed_out=isinstance(error, requests.exceptions.Timeout),
            )
            raise ip._cover_failure(message, transport) from None
        finally:
            ip._call_identity_var.reset(token)

    return call


def _call_identity(kwargs: dict) -> dict:
    """provider/config_source/model/host of the image config a call sent (no settings read)."""
    from backend.core.llm_telemetry import hostname_of_base_url
    from backend.services.studio.failure_identity import sent_identity

    request = kwargs.get("request")
    model = kwargs.get("model") or getattr(request, "model", "") or ""
    base_url = kwargs.get("base_url") if isinstance(kwargs.get("base_url"), str) else ""
    identity = sent_identity(kwargs.get("provider"), base_url, model)
    try:
        host = hostname_of_base_url(base_url) if base_url else None
    except ValueError:
        host = None
    if host:
        identity["base_url_host"] = host
    if isinstance(model, str) and model.strip():
        identity["model"] = model.strip()
    return identity


@dataclass
class ImageRequest:
    prompt: str
    width: int
    height: int
    reference: bytes | None = None
    model: str = ""
    ocr_model: str = ""


def openai_root(base_url: str) -> str:
    root = normalize_base_url(base_url) or _ip().OPENAI_ROOT
    if root in ("https://api.openai.com", "http://api.openai.com"):
        return root + "/v1"
    return root


def dashscope_root(base_url: str) -> str:
    return normalize_base_url(base_url) or _ip().DASHSCOPE_ROOT


def seedream_root(base_url: str) -> str:
    return normalize_base_url(base_url) or _ip().SEEDREAM_ROOT


def is_seedream(*, provider: str = "", model: str = "", base_url: str = "") -> bool:
    ip = _ip()
    kind = (provider or "").strip().lower()
    if kind == "seedream":
        return True
    blob = f"{model} {base_url}".lower()
    return any(m in blob for m in ip.SEEDREAM_MODEL_MARKERS) or any(h in blob for h in ip.SEEDREAM_HOST_MARKERS)


def openai_size(width: int, height: int, model: str = "") -> str:
    if "gpt-image-2" in model.lower():
        scale = 1920 / max(width, height)
        return f"{round(width * scale / 16) * 16}x{round(height * scale / 16) * 16}"
    return legacy_openai_size(width, height)


def legacy_openai_size(width: int, height: int) -> str:
    if height > width:
        return "1024x1536"
    return "1536x1024"


def seedream_size(width: int, height: int) -> str:
    if height > width:
        return "1440x2560"
    return "2560x1440"


def dashscope_size(width: int, height: int) -> str:
    if height > width:
        return "720*1280"
    return "1280*720"


def _session_for(base_url: str, session: requests.Session | None) -> requests.Session:
    if session is not None:
        return session
    http = requests.Session()
    if is_local_url(base_url):
        http.trust_env = False
        http.autoclip_local = True
    return http


def _error_message(resp: Any) -> str:
    data: Any = {}
    try:
        data = resp.json()
    except Exception:  # noqa: BLE001
        data = {}
    message = ""
    if isinstance(data, dict):
        err = data.get("error")
        if isinstance(err, dict):
            message = str(err.get("message") or "")
        message = message or str(data.get("message") or data.get("message_") or "")
    if not message:
        text = getattr(resp, "text", "") or ""
        message = text.strip().splitlines()[0] if text.strip() else f"HTTP {getattr(resp, 'status_code', '')}"
    return message[:300]


def _raise_for_status(resp: Any, *, edit: bool = False) -> dict[str, Any]:
    ip = _ip()
    status = int(getattr(resp, "status_code", 200) or 200)
    try:
        data = resp.json()
    except Exception:  # noqa: BLE001
        data = {}
    if status >= 400 or not isinstance(data, dict):
        lowered = _error_message(resp).lower()
        unsupported = edit and (
            status in (404, 405)
            or any(
                word in lowered
                for word in ("not support", "unsupported", "unknown url", "not found", "invalid endpoint")
            )
        )
        if status >= 400:
            raise ip._cover_failure(
                f"封面服务请求失败（HTTP {status}），请检查密钥、额度和模型权限",
                ProviderTransportError("HTTPStatus", http_status=status),
                unsupported_edit=unsupported,
            )
        raise ip._cover_failure(
            "封面服务返回格式无效，请检查模型设置后重试",
            ModelResponseInvalid("NotAnObject"),
            unsupported_edit=unsupported,
        )
    return data


def _check_image_url(url: str, allow_local: bool) -> None:
    """Validate image URL against SSRF to localhost/private IP ranges unless local provider."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ImageError("生图返回的图片地址无效")
    if allow_local:
        return
    host = parsed.hostname.lower()
    if host == "localhost" or host.endswith(".localhost"):
        raise ImageError("生图返回的图片地址无效")
    try:
        addr = ipaddress.ip_address(host)
    except ValueError:
        return
    if (
        addr.is_private
        or addr.is_loopback
        or addr.is_link_local
        or addr.is_reserved
        or addr.is_unspecified
        or addr.is_multicast
    ):
        raise ImageError("生图返回的图片地址无效")


def _download(session: requests.Session, url: str) -> bytes:
    ip = _ip()
    allow_local = bool(getattr(session, "autoclip_local", False))
    for _ in range(4):
        _check_image_url(url, allow_local)
        resp = session.get(url, timeout=60, stream=True, allow_redirects=False)
        status = int(getattr(resp, "status_code", 200) or 200)
        location = (getattr(resp, "headers", None) or {}).get("location")
        if status in (301, 302, 303, 307, 308) and location:
            url = urljoin(url, location)
            continue
        break
    else:
        raise ImageError("下载生成图失败")
    if status >= 400:
        raise ImageError("下载生成图失败")
    if hasattr(resp, "iter_content"):
        content = bytearray()
        for chunk in resp.iter_content(1 << 16):
            content += chunk
            if len(content) > ip.MAX_IMAGE_BYTES:
                raise ImageError("生成图过大")
        content = bytes(content)
    else:
        content = getattr(resp, "content", b"") or b""
    if not content or len(content) > ip.MAX_IMAGE_BYTES:
        raise ImageError("下载生成图失败")
    return content


def _decode_b64(value: str) -> bytes:
    try:
        return base64.b64decode(value)
    except Exception as exc:  # noqa: BLE001
        raise ImageError("生图返回的图片无法解析") from exc


def _openai_image(data: dict[str, Any], session: requests.Session) -> bytes:
    items = data.get("data")
    if not isinstance(items, list) or not items or not isinstance(items[0], dict):
        raise ImageError("生图没有返回图片")
    item = items[0]
    if item.get("b64_json"):
        return _decode_b64(str(item["b64_json"]))
    url = str(item.get("url") or "")
    if url.startswith(("http://", "https://")):
        return _ip()._download(session, url)
    raise ImageError("生图没有返回图片")


def _bearer(api_key: str, base_url: str) -> dict[str, str]:
    key = (api_key or "").strip()
    if not key and base_url:
        key = _ip().OPENAI_PLACEHOLDER_KEY
    if not key:
        raise ImageError("还没有配置生图密钥")
    return {"Authorization": f"Bearer {key}"}


def _post_json(
    session: requests.Session,
    url: str,
    headers: dict[str, str],
    body: dict[str, Any],
    *,
    seedream: bool = False,
) -> Any:
    timeout = _ip().IMAGE_TIMEOUT
    resp = session.post(url, headers={**headers, "Content-Type": "application/json"}, json=body, timeout=timeout)
    if int(getattr(resp, "status_code", 200) or 200) == 400:
        message = _error_message(resp).lower()
        retry = dict(body)
        changed = False
        if "response_format" in retry and "response_format" in message:
            retry.pop("response_format", None)
            changed = True
        if "n" in retry and ("n" in message or "parameter" in message) and seedream:
            retry.pop("n", None)
            changed = True
        if "size" in message:
            current = str(retry.get("size") or "")
            if seedream:
                fallback = "2K"
                if current != fallback:
                    retry["size"] = fallback
                    changed = True
            elif current not in (None, "", "1024x1024"):
                width, height = (
                    (int(n) for n in current.split("x")) if re.fullmatch(r"\d+x\d+", current) else (1, 1)
                )
                legacy = legacy_openai_size(width, height) if width != height else "1024x1024"
                retry["size"] = legacy if current != legacy else "1024x1024"
                changed = True
        if "watermark" in message and "watermark" in retry:
            retry.pop("watermark", None)
            changed = True
        if changed:
            resp = session.post(
                url, headers={**headers, "Content-Type": "application/json"}, json=retry, timeout=timeout
            )
    return resp


def _reference_data_uri(reference: bytes) -> str:
    return "data:image/jpeg;base64," + base64.b64encode(reference).decode("ascii")
