"""
生图提供商（Facade；核心实现按职责拆至 image_providers_parts/）。
和对话模型分开：封面只走这里。
"""
from __future__ import annotations

import contextvars
import logging

import requests

from backend.core import gemini_transport
from backend.core.image_providers_parts.generators import (
    _dashscope_bytes,
    _generate_legacy_dashscope,
    _wait_dashscope,
    generate_dashscope,
    generate_fal,
    generate_gemini,
    generate_image,
    generate_openai,
    generate_vendor_image,
)
from backend.core.image_providers_parts.ocr import (
    _compatible_ocr_body,
    _dashscope_ocr_body,
    _ocr_catalog_endpoint,
    _qwen_thinking_off,
    _response_is_model_not_found,
    _text_from_chat_ocr,
    _text_from_dashscope_ocr,
    default_ocr_model,
    read_image_text,
)
from backend.core.image_providers_parts.transport import (
    ImageError,
    ImageRequest,
    _bearer,
    _call_identity,
    _check_image_url,
    _cover_failure,
    _decode_b64,
    _download,
    _error_message,
    _image_transport_errors,
    _openai_image,
    _post_json,
    _raise_for_status,
    _reference_data_uri,
    _session_for,
    dashscope_root,
    dashscope_size,
    is_seedream,
    legacy_openai_size,
    openai_root,
    openai_size,
    seedream_root,
    seedream_size,
)

logger = logging.getLogger(__name__)

OPENAI_ROOT = "https://api.openai.com/v1"
DASHSCOPE_ROOT = "https://dashscope.aliyuncs.com/api/v1"
IMAGE_TIMEOUT = 180
SEEDREAM_ROOT = "https://ark.cn-beijing.volces.com/api/v3"
SEEDREAM_DEFAULT_MODEL = "doubao-seedream-5-0-260128"
SEEDREAM_DEFAULT_OCR = "doubao-1.5-vision-pro-32k"
OPENAI_PLACEHOLDER_KEY = "EMPTY"
SEEDREAM_MODEL_MARKERS = ("seedream", "doubao-seedream")
SEEDREAM_HOST_MARKERS = ("volces.com", "bytepluses.com", "byteplus.com", "volcengine")
MAX_IMAGE_BYTES = 40 * 1024 * 1024
FAL_ROOT = "https://fal.run"
_OCR_SKIP = "未选择可用于封面校对的多模态模型，跳过校对"

_call_identity_var: contextvars.ContextVar[dict | None] = contextvars.ContextVar(
    "image_call_identity", default=None
)

_LOCAL_REQUEST_ERRORS = (
    requests.exceptions.InvalidSchema,
    requests.exceptions.InvalidURL,
    requests.exceptions.MissingSchema,
    requests.exceptions.InvalidHeader,
    requests.exceptions.InvalidJSONError,
    requests.exceptions.URLRequired,
)

__all__ = [
    "DASHSCOPE_ROOT",
    "FAL_ROOT",
    "IMAGE_TIMEOUT",
    "ImageError",
    "ImageRequest",
    "MAX_IMAGE_BYTES",
    "OPENAI_PLACEHOLDER_KEY",
    "OPENAI_ROOT",
    "SEEDREAM_DEFAULT_MODEL",
    "SEEDREAM_DEFAULT_OCR",
    "SEEDREAM_HOST_MARKERS",
    "SEEDREAM_MODEL_MARKERS",
    "SEEDREAM_ROOT",
    "_LOCAL_REQUEST_ERRORS",
    "_OCR_SKIP",
    "_bearer",
    "_call_identity",
    "_call_identity_var",
    "_check_image_url",
    "_compatible_ocr_body",
    "_cover_failure",
    "_dashscope_bytes",
    "_dashscope_ocr_body",
    "_decode_b64",
    "_download",
    "_error_message",
    "_generate_legacy_dashscope",
    "_image_transport_errors",
    "_ocr_catalog_endpoint",
    "_openai_image",
    "_post_json",
    "_qwen_thinking_off",
    "_raise_for_status",
    "_reference_data_uri",
    "_response_is_model_not_found",
    "_session_for",
    "_text_from_chat_ocr",
    "_text_from_dashscope_ocr",
    "_wait_dashscope",
    "dashscope_root",
    "dashscope_size",
    "default_ocr_model",
    "gemini_transport",
    "generate_dashscope",
    "generate_fal",
    "generate_gemini",
    "generate_image",
    "generate_openai",
    "generate_vendor_image",
    "is_seedream",
    "legacy_openai_size",
    "openai_root",
    "openai_size",
    "read_image_text",
    "requests",
    "seedream_root",
    "seedream_size",
]
