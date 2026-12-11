"""Provider-specific cover image generators (OpenAI, Seedream, DashScope, Gemini, Grok/GLM, fal)."""
from __future__ import annotations

import base64
import logging
import time
from typing import Any
from urllib.parse import quote

import requests

from backend.core import gemini_transport
from backend.core.llm_providers import normalize_base_url
from backend.core.llm_telemetry import sanitize_model

from .transport import (
    ImageError,
    ImageRequest,
    _bearer,
    _decode_b64,
    _image_transport_errors,
    _openai_image,
    _reference_data_uri,
    dashscope_root,
    dashscope_size,
    is_seedream,
    legacy_openai_size,
    openai_root,
    openai_size,
    seedream_root,
    seedream_size,
)

logger = logging.getLogger("backend.core.image_providers")


def _ip():
    from backend.core import image_providers

    return image_providers


def generate_openai(
    *,
    api_key: str,
    base_url: str,
    request: ImageRequest,
    session: requests.Session | None = None,
    force_seedream: bool = False,
) -> bytes:
    ip = _ip()
    seedream = force_seedream or is_seedream(model=request.model, base_url=base_url)
    root = seedream_root(base_url) if seedream else openai_root(base_url)
    http = ip._session_for(root, session)
    headers = _bearer(api_key, base_url)
    model = request.model.strip() or (ip.SEEDREAM_DEFAULT_MODEL if seedream else "gpt-image-2.5-flare")
    size = seedream_size(request.width, request.height) if seedream else openai_size(request.width, request.height, model)

    if request.reference and seedream:
        body: dict[str, Any] = {
            "model": model,
            "prompt": request.prompt,
            "size": size,
            "image": _reference_data_uri(request.reference),
            "response_format": "url",
            "watermark": False,
        }
        resp = ip._post_json(http, f"{root}/images/generations", headers, body, seedream=True)
        return _openai_image(ip._raise_for_status(resp, edit=True), http)

    if request.reference:

        def edit(sz: str):
            return http.post(
                f"{root}/images/edits",
                headers=headers,
                data={"model": model, "prompt": request.prompt, "size": sz, "n": "1"},
                files={"image": ("frame.jpg", request.reference, "image/jpeg")},
                timeout=ip.IMAGE_TIMEOUT,
            )

        resp = edit(size)
        legacy = legacy_openai_size(request.width, request.height)
        if (
            int(getattr(resp, "status_code", 200) or 200) == 400
            and size != legacy
            and "size" in ip._error_message(resp).lower()
        ):
            size = legacy
            resp = edit(size)
        try:
            data = ip._raise_for_status(resp, edit=True)
            return _openai_image(data, http)
        except ImageError as exc:
            if not exc.unsupported_edit:
                raise
            body = {
                "model": model,
                "prompt": request.prompt,
                "size": size,
                "image": _reference_data_uri(request.reference),
                "response_format": "b64_json",
            }
            retry = ip._post_json(http, f"{root}/images/generations", headers, body)
            return _openai_image(ip._raise_for_status(retry, edit=True), http)

    body = {
        "model": model,
        "prompt": request.prompt,
        "size": size,
        "response_format": "url" if seedream else "b64_json",
    }
    if seedream:
        body["watermark"] = False
    else:
        body["n"] = 1
    resp = ip._post_json(http, f"{root}/images/generations", headers, body, seedream=seedream)
    return _openai_image(ip._raise_for_status(resp), http)


def _dashscope_bytes(data: dict[str, Any], session: requests.Session) -> bytes | None:
    ip = _ip()
    output = data.get("output") if isinstance(data.get("output"), dict) else {}
    status = str(output.get("task_status") or "")
    if status in ("FAILED", "CANCELED", "UNKNOWN"):
        message = str(output.get("message") or data.get("message") or "")
        lowered = message.lower()
        unsupported = any(word in lowered for word in ("ref_img", "not support", "unsupported", "invalidparameter"))
        if message:
            logger.warning("DashScope image task %s omitted from UI: %s", status, message[:300])
            from backend.core.failure_codes import sentence

            raise ImageError(sentence("unexpected"), unsupported_edit=unsupported)
        raise ImageError("生图失败", unsupported_edit=unsupported)
    results = output.get("results") if isinstance(output.get("results"), list) else []
    if results and isinstance(results[0], dict):
        item = results[0]
        if item.get("b64_image"):
            return _decode_b64(str(item["b64_image"]))
        url = str(item.get("url") or "")
        if url.startswith(("http://", "https://")):
            return ip._download(session, url)
    for choice in output.get("choices") or []:
        for part in (choice.get("message") or {}).get("content") or []:
            if isinstance(part, dict) and str(part.get("image", "")).startswith(("https://", "http://")):
                return ip._download(session, part["image"])
    if status == "SUCCEEDED":
        raise ImageError("生图没有返回图片")
    return None


def generate_dashscope(
    *,
    api_key: str,
    base_url: str,
    request: ImageRequest,
    session: requests.Session | None = None,
    cancel: Any = None,
    poll_interval: float = 1.5,
) -> bytes:
    ip = _ip()
    root = dashscope_root(base_url)
    http = ip._session_for(root, session)
    headers = {**_bearer(api_key, base_url), "X-DashScope-Async": "enable"}
    model = request.model.strip() or "wanx2.1-t2i-turbo"
    modern_qwen = model.startswith("qwen-image") or model == "z-image-turbo"
    modern_wan = model.startswith(("wan2.7-image", "wan2.6-image", "wan2.6-t2i"))
    if modern_qwen or modern_wan:
        content = [{"text": request.prompt}]
        if request.reference:
            if model in {"qwen-image", "z-image-turbo"} or model.startswith(("qwen-image-plus", "qwen-image-max")):
                raise ImageError("该模型不支持参考帧", unsupported_edit=True)
            content.insert(0, {"image": _reference_data_uri(request.reference)})
        if modern_qwen:
            headers.pop("X-DashScope-Async", None)
        route = "image-generation" if modern_wan else "multimodal-generation"
        sizes = {
            "928*1664": 928 / 1664,
            "1140*1472": 1140 / 1472,
            "1328*1328": 1.0,
            "1472*1140": 1472 / 1140,
            "1664*928": 1664 / 928,
        }
        size = min(sizes, key=lambda key: abs(sizes[key] - request.width / max(1, request.height)))
        if model.startswith("wan2.6-t2i"):
            size = "960*1696" if request.height > request.width else "1696*960"
        resp = http.post(
            f"{root}/services/aigc/{route}/generation",
            headers={**headers, "Content-Type": "application/json"},
            json={
                "model": model,
                "input": {"messages": [{"role": "user", "content": content}]},
                "parameters": {"size": size, "n": 1},
            },
            timeout=ip.IMAGE_TIMEOUT,
        )
    else:
        return _generate_legacy_dashscope(
            api_key=api_key,
            base_url=base_url,
            request=request,
            session=http,
            cancel=cancel,
            poll_interval=poll_interval,
        )
    return _wait_dashscope(
        ip._raise_for_status(resp, edit=bool(request.reference)),
        http,
        root,
        api_key,
        cancel=cancel,
        poll_interval=poll_interval,
    )


def _generate_legacy_dashscope(*, api_key, base_url, request, session, cancel, poll_interval):
    ip = _ip()
    root, http = dashscope_root(base_url), session
    headers = {**_bearer(api_key, base_url), "X-DashScope-Async": "enable"}
    model = request.model.strip() or "wanx2.1-t2i-turbo"
    image_input: dict[str, Any] = {"prompt": request.prompt}
    if request.reference:
        image_input["ref_img"] = _reference_data_uri(request.reference)
    size = (
        ("960*1696" if request.height > request.width else "1696*960")
        if model.startswith("wan2.5-t2i")
        else dashscope_size(request.width, request.height)
    )
    resp = http.post(
        f"{root}/services/aigc/text2image/image-synthesis",
        headers={**headers, "Content-Type": "application/json"},
        json={
            "model": model,
            "input": image_input,
            "parameters": {"size": size, "n": 1},
        },
        timeout=60,
    )
    data = ip._raise_for_status(resp, edit=bool(request.reference))
    return _wait_dashscope(data, http, root, api_key, cancel=cancel, poll_interval=poll_interval)


def _wait_dashscope(data, http, root, api_key, *, cancel, poll_interval):
    ip = _ip()
    ready = _dashscope_bytes(data, http)
    if ready is not None:
        return ready
    output = data.get("output") if isinstance(data.get("output"), dict) else {}
    task_id = str(output.get("task_id") or "")
    if not task_id:
        raise ImageError("生图没有返回任务")
    for _ in range(40):
        if cancel is not None and cancel.is_set():
            raise ImageError("已取消")
        if poll_interval:
            time.sleep(poll_interval)
        if cancel is not None and cancel.is_set():
            raise ImageError("已取消")
        polled = http.get(f"{root}/tasks/{task_id}", headers=_bearer(api_key, root), timeout=30)
        ready = _dashscope_bytes(ip._raise_for_status(polled), http)
        if ready is not None:
            return ready
    raise ImageError("生图超时")


def generate_gemini(*, api_key, base_url, request, session=None):
    ip = _ip()
    root = gemini_transport.native_root(base_url or "https://generativelanguage.googleapis.com/v1beta")
    http = ip._session_for(root, session)
    parts = [{"text": request.prompt}]
    if request.reference:
        parts.insert(
            0,
            {"inlineData": {"mimeType": "image/jpeg", "data": base64.b64encode(request.reference).decode("ascii")}},
        )
    response = http.post(
        f"{root}/models/{quote(request.model, safe='')}:generateContent",
        headers=gemini_transport.native_headers(api_key),
        auth=gemini_transport.native_auth,
        json={
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {
                "responseModalities": ["TEXT", "IMAGE"],
                "imageConfig": {"aspectRatio": "9:16" if request.height > request.width else "16:9"},
            },
        },
        timeout=120,
    )
    data = ip._raise_for_status(response, edit=bool(request.reference))
    for candidate in data.get("candidates") or []:
        for part in (candidate.get("content") or {}).get("parts") or []:
            inline = part.get("inlineData") or part.get("inline_data") or {}
            if inline.get("data") and str(inline.get("mimeType") or inline.get("mime_type") or "").startswith("image/"):
                return _decode_b64(inline["data"])
    raise ImageError("生图没有返回图片")


def generate_vendor_image(*, provider, api_key, base_url, request, session=None):
    ip = _ip()
    root = normalize_base_url(base_url) or (
        "https://api.x.ai/v1" if provider == "grok" else "https://open.bigmodel.cn/api/paas/v4"
    )
    http = ip._session_for(root, session)
    body = {"model": request.model, "prompt": request.prompt}
    route = "generations"
    if provider == "grok":
        body.update(aspect_ratio="9:16" if request.height > request.width else "16:9", response_format="b64_json", n=1)
        if request.reference:
            route = "edits"
            body["image"] = {"url": _reference_data_uri(request.reference)}
    else:
        if request.reference:
            raise ImageError("该模型不支持参考帧", unsupported_edit=True)
        body["size"] = "960x1728" if request.height > request.width else "1728x960"
    response = http.post(
        f"{root}/images/{route}",
        headers={**_bearer(api_key, root), "Content-Type": "application/json"},
        json=body,
        timeout=120,
    )
    return _openai_image(ip._raise_for_status(response, edit=bool(request.reference)), http)


def generate_fal(
    *, api_key: str, base_url: str, request: ImageRequest, session: requests.Session | None = None
) -> bytes:
    """fal.ai models (e.g. `openai/gpt-image-2.5/flare`): `/edit` with the reference frame, else `/text-to-image`."""
    ip = _ip()
    root = (base_url or ip.FAL_ROOT).rstrip("/")
    http = ip._session_for(root, session)
    model = request.model.strip().strip("/") or "openai/gpt-image-2.5/flare"
    if not model.endswith(("/edit", "/text-to-image")):
        model += "/edit" if request.reference else "/text-to-image"
    body: dict[str, Any] = {
        "prompt": request.prompt,
        "image_size": {"width": request.width, "height": request.height},
    }
    if request.reference:
        body["image_urls"] = [_reference_data_uri(request.reference)]
    resp = http.post(
        f"{root}/{model}",
        headers={"Authorization": f"Key {api_key}", "Content-Type": "application/json"},
        json=body,
        timeout=ip.IMAGE_TIMEOUT,
    )
    data = ip._raise_for_status(resp, edit=bool(request.reference))
    images = data.get("images") or []
    url = (images[0] or {}).get("url") if images else None
    if not url:
        raise ImageError("fal 没有返回图片")
    if url.startswith("data:"):
        return _decode_b64(url.split(",", 1)[1])
    return ip._download(http, url)


@_image_transport_errors
def generate_image(
    *,
    provider: str,
    api_key: str,
    base_url: str,
    request: ImageRequest,
    session: requests.Session | None = None,
    cancel: Any = None,
    poll_interval: float = 1.5,
) -> bytes:
    ip = _ip()
    kind = (provider or "openai").strip().lower()
    logger.info(
        "封面生图 provider=%s model=%s reference=%s",
        kind,
        sanitize_model(request.model) or "-",
        bool(request.reference),
    )
    if kind == "gemini":
        return ip.generate_gemini(api_key=api_key, base_url=base_url, request=request, session=session)
    if kind == "fal":
        return ip.generate_fal(api_key=api_key, base_url=base_url, request=request, session=session)
    if kind in {"grok", "glm"}:
        return ip.generate_vendor_image(
            provider=kind, api_key=api_key, base_url=base_url, request=request, session=session
        )
    if kind == "dashscope":
        return ip.generate_dashscope(
            api_key=api_key,
            base_url=base_url,
            request=request,
            session=session,
            cancel=cancel,
            poll_interval=poll_interval,
        )
    return ip.generate_openai(
        api_key=api_key,
        base_url=base_url,
        request=request,
        session=session,
        force_seedream=(kind == "seedream"),
    )
