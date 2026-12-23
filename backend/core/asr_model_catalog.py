"""Verified ASR routing backed by the unified dynamic ASR catalog.

Only timestamp-capable adapters are selectable. Sources and intentionally unsupported
integrations: docs/AI_MODEL_CONFIGURATION.md. The public/account catalog still
determines availability, not this routing table.
"""
from __future__ import annotations

from backend.core import asr_catalog


def _cloud_providers() -> dict[str, dict]:
    return asr_catalog.get_active_catalog().get("cloud_providers", {})


def _bundled_models() -> dict[str, list[str]]:
    bundled = asr_catalog.load_bundled_catalog().get("cloud_providers", {})
    return {pid: list(spec.get("models", [])) for pid, spec in bundled.items()}


# Backwards-compatible module exports populated from the bundled catalog.
MODELS: dict[str, list[str]] = _bundled_models()
DASHSCOPE_SYNC: frozenset[str] = frozenset(
    asr_catalog.load_bundled_catalog()
    .get("cloud_providers", {})
    .get("dashscope", {})
    .get("sync_models", [])
)


def current_models() -> dict[str, list[str]]:
    return {pid: list(spec.get("models", [])) for pid, spec in _cloud_providers().items()}


def adapter(provider, model):
    providers = _cloud_providers()
    spec = providers.get(provider)
    if spec is not None:
        adapters = spec.get("adapters") or {}
        if model in adapters:
            return adapters[model]
        if model in (spec.get("sync_models") or []):
            return spec.get("adapter")
        if provider == "api88":
            return "openai" if model == "whisper-1" else None
        if provider == "dashscope":
            return None
        if provider == "openai":
            if model == "gpt-4o-transcribe-diarize":
                return "diarized"
            if model in {"whisper-1", "gpt-transcribe", "gpt-live-transcribe"}:
                return "openai"
            return None
        if spec.get("adapter") and model in (spec.get("models") or []) and model not in (spec.get("unsupported_models") or []):
            return spec["adapter"]
        return None

    openai_spec = providers.get("openai") or {}
    openai_unsupported = set(openai_spec.get("unsupported_models") or ("gpt-4o-transcribe", "gpt-4o-mini-transcribe"))
    if provider in {"infistar", "compatible"}:
        if model == "gpt-4o-transcribe-diarize":
            return "diarized"
        if model in {"whisper-1", "gpt-transcribe", "gpt-live-transcribe"} or (provider == "compatible" and model not in openai_unsupported):
            return "openai"
    return None


def metadata(provider, model, endpoints=()):
    providers = _cloud_providers()
    known = (
        model in (providers.get(provider, {}).get("models") or [])
        or "audio-transcription" in endpoints
        or "/v1/audio/transcriptions" in endpoints
    )
    route = adapter(provider, model)
    reason = None
    if known and not route:
        reason = (
            "需要公网音频地址，暂未接入"
            if "filetrans" in model or model in {"fun-asr", "paraformer-v2"}
            else "实时转写接口，暂未接入"
            if "streaming" in model
            else "字幕时间戳接口尚未适配"
        )
    return {
        "asr": bool(known or (route and provider != "compatible")),
        "asr_supported": bool(route),
        "asr_note": reason,
    }
