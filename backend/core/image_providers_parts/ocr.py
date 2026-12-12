"""Cover OCR proofreading and multimodal text reading across image providers."""
from __future__ import annotations

from typing import Any
from urllib.parse import urlparse

import requests

from backend.core import gemini_transport
from backend.core.failure_attribution import ModelResponseInvalid, ProviderTransportError

from .transport import (
    ImageError,
    _bearer,
    _image_transport_errors,
    _reference_data_uri,
    dashscope_root,
    is_seedream,
    openai_root,
    seedream_root,
)


def _ip():
    from backend.core import image_providers

    return image_providers


def _ocr_catalog_endpoint(provider: str, base_url: str) -> tuple[str, str]:
    """Catalog slug and base for ``GET /models``."""
    from backend.core.llm_providers import (
        DASHSCOPE_CN_COMPATIBLE_BASE_URL,
        is_dashscope_endpoint,
    )

    kind = (provider or "").strip().lower()
    raw = (base_url or "").strip()
    if kind != "dashscope" and not is_dashscope_endpoint(raw):
        return kind or "compatible", raw
    if not raw:
        return "dashscope", DASHSCOPE_CN_COMPATIBLE_BASE_URL
    parsed = urlparse(raw if "://" in raw else "https://" + raw)
    host = (parsed.hostname or "").lower()
    if host.endswith(".aliyuncs.com"):
        root = raw.rstrip("/")
        if "://" not in root:
            root = "https://" + root
        root = root.removesuffix("/compatible-mode/v1").removesuffix("/api/v1")
        return "dashscope", root + "/compatible-mode/v1"
    return "dashscope", raw.rstrip("/")


def default_ocr_model(
    provider: str,
    model: str = "",
    base_url: str = "",
    *,
    api_key: str = "",
    http=None,
) -> str:
    """OCR model when the caller did not choose one."""
    ip = _ip()
    kind = (provider or "").strip().lower()
    from backend.core.llm_providers import is_dashscope_endpoint

    if kind == "dashscope" or is_dashscope_endpoint(base_url):
        from backend.core.model_recovery import remembered_model, resolve_available_model

        catalog, models_base = _ocr_catalog_endpoint(kind or "dashscope", base_url)
        alt = resolve_available_model(
            base_url=models_base,
            api_key=api_key,
            provider=catalog,
            failed_model="",
            http=http,
        )
        if not alt:
            return ""
        cached = remembered_model(catalog, models_base, api_key, alt, purpose="ocr")
        return cached or alt
    if is_seedream(provider=kind, model=model, base_url=base_url):
        return ip.SEEDREAM_DEFAULT_OCR
    return "gpt-4o-mini"


def _response_is_model_not_found(resp: Any) -> bool:
    status = int(getattr(resp, "status_code", 200) or 200)
    if status < 400:
        return False
    try:
        body = resp.json()
    except Exception:  # noqa: BLE001
        body = getattr(resp, "text", "") or ""
    from backend.core.upstream_errors import UpstreamErrorType, classify_upstream_error

    return classify_upstream_error(status, body).error_type is UpstreamErrorType.MODEL_NOT_FOUND


def _qwen_thinking_off(model: str, root: str) -> bool:
    """Cover OCR on a Bailian Qwen3.5–3.8 hybrid model: no hidden reasoning."""
    from backend.core.llm_providers import disables_qwen_thinking

    return disables_qwen_thinking(model, root)


def _dashscope_ocr_body(model: str, root: str, data_uri: str, instruction: str) -> dict[str, Any]:
    body: dict[str, Any] = {
        "model": model,
        "input": {
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"image": data_uri},
                        {"text": instruction},
                    ],
                }
            ]
        },
    }
    if _qwen_thinking_off(model, root):
        body["parameters"] = {"enable_thinking": False}
    return body


def _compatible_ocr_body(model: str, root: str, data_uri: str, instruction: str) -> dict[str, Any]:
    body: dict[str, Any] = {
        "model": model,
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": instruction},
                    {"type": "image_url", "image_url": {"url": data_uri}},
                ],
            }
        ],
        "stream": False,
    }
    if _qwen_thinking_off(model, root):
        body["enable_thinking"] = False
    return body


def _text_from_dashscope_ocr(data: dict[str, Any]) -> str:
    output = data.get("output") if isinstance(data.get("output"), dict) else {}
    choices = output.get("choices") if isinstance(output.get("choices"), list) else []
    if choices and isinstance(choices[0], dict):
        message = choices[0].get("message") if isinstance(choices[0].get("message"), dict) else {}
        content = message.get("content")
        if isinstance(content, str):
            return content.strip()
        if isinstance(content, list):
            parts = []
            for item in content:
                if isinstance(item, dict) and item.get("text"):
                    parts.append(str(item["text"]))
                elif isinstance(item, str):
                    parts.append(item)
            return "\n".join(parts).strip()
    return str(output.get("text") or "").strip()


def _text_from_chat_ocr(data: dict[str, Any]) -> str:
    choices = data.get("choices") if isinstance(data.get("choices"), list) else []
    if not choices or not isinstance(choices[0], dict):
        raise ImageError("没有读出画面上的字")
    message = choices[0].get("message") if isinstance(choices[0].get("message"), dict) else {}
    return str(message.get("content") or "").strip()


@_image_transport_errors
def read_image_text(
    *,
    provider: str,
    api_key: str,
    base_url: str,
    model: str,
    image: bytes,
    session: requests.Session | None = None,
    http=None,
) -> str:
    """让多模态模型只读图上的字。失败抛 ImageError，调用方视为跳过校对。"""
    ip = _ip()
    kind = (provider or "openai").strip().lower()
    data_uri = _reference_data_uri(image)
    instruction = "只输出画面上的文字，保持原有换行。不要解释，不要补充画面里没有的字。"
    saved = (model or "").strip()
    catalog, models_base = _ocr_catalog_endpoint(kind, base_url)
    from backend.core.model_recovery import (
        remember_model,
        remembered_model,
        resolve_available_model,
    )

    if saved:
        current = remembered_model(catalog, models_base, api_key, saved, purpose="ocr") or saved
    else:
        current = ip.default_ocr_model(kind, model=model, base_url=base_url, api_key=api_key, http=http)
    if not current:
        raise ImageError(ip._OCR_SKIP)
    tried_substitute = False
    replaced = ""
    resp: Any = None
    while True:
        if kind == "dashscope":
            root = dashscope_root(base_url)
            client = ip._session_for(root, session)
            resp = client.post(
                f"{root}/services/aigc/multimodal-generation/generation",
                headers={**_bearer(api_key, base_url), "Content-Type": "application/json"},
                json=_dashscope_ocr_body(current, root, data_uri, instruction),
                timeout=60,
            )
        elif gemini_transport.is_official_gemini(kind, base_url):
            url, headers, body = gemini_transport.request(
                base_url,
                api_key,
                _compatible_ocr_body(current, base_url, data_uri, instruction),
            )
            client = ip._session_for(base_url, session)
            resp = client.post(url, headers=headers, json=body, timeout=60, auth=gemini_transport.native_auth)
        else:
            seedream = is_seedream(provider=kind, model=model, base_url=base_url)
            root = seedream_root(base_url) if seedream or kind == "seedream" else openai_root(base_url)
            client = ip._session_for(root, session)
            resp = ip._post_json(
                client,
                f"{root}/chat/completions",
                _bearer(api_key, base_url),
                _compatible_ocr_body(current, root, data_uri, instruction),
                seedream=seedream or kind == "seedream",
            )
        if not tried_substitute and _response_is_model_not_found(resp):
            tried_substitute = True
            alt = resolve_available_model(
                base_url=models_base,
                api_key=api_key,
                provider=catalog,
                failed_model=current,
                exclude=(saved, current),
                http=http,
            )
            if alt and alt != current:
                replaced = current
                current = alt
                continue
        break
    native = gemini_transport.is_official_gemini(kind, base_url)
    if native and resp.status_code >= 400:
        from backend.core.llm_retry import studio_code_for
        from backend.core.upstream_errors import classify_upstream_error

        try:
            error_body = resp.json()
        except ValueError:
            error_body = resp.text
        info = classify_upstream_error(resp.status_code, error_body)
        transport = ProviderTransportError("HTTPStatus", http_status=resp.status_code)
        transport.upstream_error_type = info.error_type.value
        transport.error_code = studio_code_for(info.error_type, resp.status_code)
        raise ip._cover_failure(info.hint_key, transport) from None
    data = ip._raise_for_status(resp)
    if native:
        try:
            data = gemini_transport.completion(data)
        except (ValueError, KeyError, TypeError):
            raise ip._cover_failure(
                "封面服务返回格式无效，请检查模型设置后重试",
                ModelResponseInvalid("GeminiCompletion"),
            ) from None
    if saved and current != saved:
        remember_model(catalog, models_base, api_key, saved, current, purpose="ocr")
    if replaced and replaced != current:
        remember_model(catalog, models_base, api_key, replaced, current, purpose="ocr")
    if kind == "dashscope":
        return _text_from_dashscope_ocr(data)
    return _text_from_chat_ocr(data)
