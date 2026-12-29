"""First-party provider ``/models`` client.

Fetches an account model list (pagination, timeout, layered errors), then
intersects it with preset candidates for backfill. Used by settings validation
and the custom-provider fetch-list API.

This is AutoClip code, not a third-party port. Results and telemetry never
include API keys, full URLs, user paths, or provider response text.
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping, Optional, Sequence
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from backend.core import aimlapi_models
from backend.core.llm_providers import is_local_url
from backend.core.llm_telemetry import hostname_of_base_url
from backend.core.upstream_errors import (
    ClassifiedUpstreamError,
    UpstreamErrorType,
    classify_provider_429,
    classify_upstream_error,
    hint_key_for,
    is_retryable,
)

MODELS_TIMEOUT_SEC = 15.0
MAX_PAGES = 20
MAX_MODELS = 2000
ANTHROPIC_PAGE_SIZE = 100
GEMINI_PAGE_SIZE = 200
ANTHROPIC_VERSION = "2023-06-01"

OPENAI_COMPAT_PROTOCOLS = frozenset({"openai-completions", "openai-responses", "local"})
SUPPORTED_PROTOCOLS = OPENAI_COMPAT_PROTOCOLS | {"anthropic-messages", "google-generative-ai"}

FETCH_LIST_FAILED = "settings.providers.fetch_list_failed"
FETCH_LIST_UPDATED = "settings.providers.fetch_list_updated"
FETCH_LIST_NO_OVERLAP = "settings.providers.fetch_list_no_overlap"
FETCH_LIST_TRUNCATED = "settings.providers.fetch_list_truncated"

_MODEL_ID = re.compile(r"^[\w.\-:/+]{1,256}$")
_PURPOSES = ("analysis", "vision", "asr", "image")
HttpGet = Callable[..., Any]


@dataclass
class AccountModelList:
    ok: bool
    models: list[str] = field(default_factory=list)
    recommended: dict[str, list[str]] = field(default_factory=dict)
    truncated: bool = False
    source: str = "empty"
    error_type: str = ""
    hint_key: str = ""
    message_key: str = ""
    base_url_host: str = ""
    pages: int = 0
    # Connection-test telemetry only: integer upstream status and a coarse network kind.
    http_status: int = 0
    network_kind: str = ""
    # Internal eligibility for recovery, classified from the same rows as settings.
    capabilities: dict[str, str] = field(default_factory=dict)
    # Membership for non-chat probes only. Keep these IDs out of chat recovery.
    account_ids: Optional[set[str]] = None

    def as_api(self) -> dict:
        return {
            "ok": self.ok,
            "success": self.ok,
            "models": list(self.models),
            "recommended": {key: list(value) for key, value in self.recommended.items()},
            "truncated": self.truncated,
            "source": self.source,
            "error_type": self.error_type,
            "hint_key": self.hint_key,
            "message_key": self.message_key,
            "base_url_host": self.base_url_host,
        }


def _host(base: str) -> str:
    return hostname_of_base_url(base) or "unknown"


def _as_classified(error_type: str | UpstreamErrorType) -> ClassifiedUpstreamError:
    typed = error_type if isinstance(error_type, UpstreamErrorType) else (
        UpstreamErrorType(error_type) if error_type in {item.value for item in UpstreamErrorType} else UpstreamErrorType.UNKNOWN
    )
    return ClassifiedUpstreamError(
        error_type=typed,
        retryable=is_retryable(typed),
        hint_key=hint_key_for(typed),
    )


def _failed(classified: ClassifiedUpstreamError, host: str, *, models: Optional[list[str]] = None, pages: int = 0,
            http_status: int = 0, network_kind: str = "") -> AccountModelList:
    return AccountModelList(
        http_status=http_status if 100 <= int(http_status or 0) <= 599 else 0,
        network_kind=network_kind,
        ok=False,
        models=models or [],
        recommended={purpose: [] for purpose in _PURPOSES},
        source="empty",
        error_type=classified.error_type.value,
        hint_key=classified.hint_key,
        message_key=FETCH_LIST_FAILED,
        base_url_host=host,
        pages=pages,
    )


def _message_key(*, ok: bool, truncated: bool, recommended: Mapping[str, Sequence[str]], had_candidates: bool) -> str:
    if not ok:
        return FETCH_LIST_FAILED
    if truncated:
        return FETCH_LIST_TRUNCATED
    if had_candidates and not any(recommended.values()):
        return FETCH_LIST_NO_OVERLAP
    return FETCH_LIST_UPDATED


def normalize_model_id(raw: Any) -> str:
    name = str(raw or "").removeprefix("models/").strip()
    if not name or not _MODEL_ID.fullmatch(name):
        return ""
    return name


_VISION_TAGS = frozenset({"vision", "omni"})


def capability_from_tags(tags: Any) -> str | None:
    """APIMart ``capability_tags`` may only add vision.

    ``Vision`` or ``Omni`` means multimodal. A ``Text`` tag does not veto the
    name heuristic (Gemini 3.5–3.8, Qwen3.x and Claude are tagged Text and still
    accept images). Unknown or empty tags return None.
    Docs: https://docs.apimart.ai/en/api-reference/texts/models/list
    """
    if not isinstance(tags, Sequence) or isinstance(tags, (str, bytes)):
        return None
    lowered = {str(tag).strip().lower() for tag in tags if str(tag).strip()}
    if lowered & _VISION_TAGS:
        return "multimodal"
    return None


def _page_models(payload: Any, protocol: str, provider: str) -> tuple[list[str], dict[str, str]]:
    from backend.core.model_registry import listed_chat_capabilities
    items = _payload_items(payload, protocol)
    ids = extract_model_ids(payload, protocol=protocol)
    classified = listed_chat_capabilities(provider, items)
    if provider == 'apimart':
        # Its expanded list also contains video and audio products.
        ids = [name for name in ids if name in classified]
    return ids, classified


def _stamp_provider_query(url: str, provider: str) -> str:
    """APIMart publishes category and capability tags only when ``expand=category``."""
    if (provider or "").strip().lower() == "apimart":
        return _with_query(url, expand="category")
    return url


def extract_model_ids(payload: Any, *, protocol: str = "openai-completions") -> list[str]:
    items = _payload_items(payload, protocol)
    ids: list[str] = []
    seen: set[str] = set()
    for item in items:
        name = ""
        if isinstance(item, str):
            name = normalize_model_id(item)
        elif isinstance(item, Mapping):
            name = normalize_model_id(item.get("id") or item.get("name"))
        if name and name not in seen:
            seen.add(name)
            ids.append(name)
    return ids


def intersect_candidates(live_ids: Sequence[str], candidates: Sequence[str]) -> list[str]:
    """Keep preset order; only IDs that appear on the account list."""
    live = set(live_ids)
    out: list[str] = []
    seen: set[str] = set()
    for name in candidates:
        if name in live and name not in seen:
            seen.add(name)
            out.append(name)
    return out


_CLAUDE_VERSION_RE = re.compile(
    r"(?:^|[-_/])claude-(?:(?:sonnet|opus|haiku)-)?(\d+)(?:[.-](\d{1,2}))?(?=$|[-_.])",
    re.IGNORECASE,
)
_FAMILY_VERSION_RE = re.compile(
    r"(?:^|[-_/])(gpt-image|dall-e|gpt|gemini|qwen|deepseek|glm|kimi|llama|mistral|o)[-_ ]?[vk]?(\d+)(?:\.(\d{1,2}))?",
    re.IGNORECASE,
)
_SPECIALIZED_LANGUAGE_RE = re.compile(
    r"(?:^|[-_.])(healthcare|codex|search|realtime|live|audio|tts|transcribe|diarize|embedding|"
    r"moderation|robotics|computer-use|customtools|deep-research|antigravity|genie|lyria|aqa|"
    r"decision|whisper|dall-e|sora|veo|imagen|image|preview|exp)(?:$|[-_.])|"
    r"^gemma-|^chat-latest$|-20\d{2}-\d{2}-\d{2}$|-20\d{6}$",
    re.IGNORECASE,
)
_SPECIALIZED_IMAGE_RE = re.compile(
    r"(?:^|[-_.])(preview|exp)(?:$|[-_.])|-20\d{2}-\d{2}-\d{2}$|-20\d{6}$",
    re.IGNORECASE,
)
_PRO_TIER_RE = re.compile(r"(?:^|-)pro(?:$|-)", re.IGNORECASE)
_NATIVELY_MULTIMODAL_FAMILIES = frozenset({"gemini", "claude"})


def _model_family_and_version(model_id: str) -> Optional[tuple[str, tuple[int, int]]]:
    text = model_id or ""
    claude = _CLAUDE_VERSION_RE.search(text)
    if claude:
        return "claude", (int(claude.group(1)), int(claude.group(2) or 0))
    match = _FAMILY_VERSION_RE.search(text)
    if not match:
        return None
    return match.group(1).lower(), (int(match.group(2)), int(match.group(3) or 0))


def _model_version_tuple(model_id: str) -> Optional[tuple[int, int]]:
    parsed = _model_family_and_version(model_id)
    return parsed[1] if parsed else None


def _can_promote_for_vision(
    model_id: str,
    family: str,
    capabilities: Optional[Mapping[str, str]] = None,
) -> bool:
    from backend.core.model_catalog import known_text_only, supports_vision

    if known_text_only(model_id):
        return False
    if capabilities and model_id in capabilities:
        return capabilities[model_id] == "multimodal"
    return supports_vision(model_id) or family in _NATIVELY_MULTIMODAL_FAMILIES


def _strictly_newer_live_models(
    live_ids: Sequence[str],
    curated: Sequence[str],
    *,
    purpose: str,
    capabilities: Optional[Mapping[str, str]] = None,
    limit: int = 6,
) -> list[str]:
    """Promote live general-purpose models strictly newer than curated candidates in the same family."""
    if purpose not in ("analysis", "vision", "image"):
        return []
    max_by_family: dict[str, tuple[int, int]] = {}
    for name in curated:
        parsed = _model_family_and_version(name)
        if not parsed:
            continue
        family, ver = parsed
        prev = max_by_family.get(family)
        if prev is None or ver > prev:
            max_by_family[family] = ver
    if not max_by_family:
        return []
    is_image = purpose == "image"
    excluded = _SPECIALIZED_IMAGE_RE if is_image else _SPECIALIZED_LANGUAGE_RE
    candidates: list[str] = []
    for name in live_ids:
        if excluded.search(name):
            continue
        if is_image and "image" not in name.lower():
            continue
        parsed = _model_family_and_version(name)
        if not parsed:
            continue
        family, ver = parsed
        baseline = max_by_family.get(family)
        if baseline is None or ver <= baseline:
            continue
        if purpose == "vision" and not _can_promote_for_vision(name, family, capabilities):
            continue
        candidates.append(name)
    candidates.sort(
        key=lambda m: (
            _model_version_tuple(m) or (-1, -1),
            0 if _PRO_TIER_RE.search(m) else 1,
            m.lower(),
        ),
        reverse=True,
    )
    return list(dict.fromkeys(candidates))[:limit]


_RERANK_OR_DEPRECATED_RE = re.compile(
    r"(?:^|[-_/.])(rerank|reranker|bge|text-embedding|embed|embedding|whisper|tts|moderation|"
    r"davinci|babbage|curie|ada|gpt-3\.5|deprecated|legacy|audio-only|speech|realtime|transcribe|"
    r"diarize|dall-e|sora|veo|imagen|stable-diffusion|midjourney|flux|wanx)(?:$|[-_/.])",
    re.IGNORECASE,
)

# Tiered quality preferences for Layer 3 fallback (stable, high-value, strong JSON adherence).
_ANALYSIS_QUALITY_TIERS: tuple[tuple[int, re.Pattern[str]], ...] = (
    (100, re.compile(r"(?:^|/)gpt-(?:6(?:\.1)?|5\.6)-(?:luna|terra|sol)$", re.IGNORECASE)),
    (98, re.compile(r"(?:^|/)gemini-3(?:\.[0-9]+)?-(?:flash|pro)(?:-lite)?$", re.IGNORECASE)),
    (96, re.compile(r"(?:^|/)claude-(?:sonnet-4|3\.7-sonnet|3-7-sonnet|3\.5-sonnet|3-5-sonnet)", re.IGNORECASE)),
    (94, re.compile(r"(?:^|/)deepseek-(?:chat|v3)", re.IGNORECASE)),
    (92, re.compile(r"(?:^|/)qwen(?:3|2\.5)?-(?:plus|max|flash|turbo|72b)", re.IGNORECASE)),
    (90, re.compile(r"(?:^|/)gpt-5\.4(?:-mini)?$", re.IGNORECASE)),
    (86, re.compile(r"(?:^|/)gpt-4\.1(?:-mini)?$|^(?:openai/)?gpt-4o(?:-mini)?$", re.IGNORECASE)),
    (84, re.compile(r"(?:^|/)glm-4(?:\.5)?(?:-plus|-air|-flash)?", re.IGNORECASE)),
    (80, re.compile(r"(?:^|/)(?:gpt-|claude-|gemini-|deepseek-|qwen|kimi|moonshot|glm-|llama-3\.[123])", re.IGNORECASE)),
)

_VISION_QUALITY_TIERS: tuple[tuple[int, re.Pattern[str]], ...] = (
    (100, re.compile(r"(?:^|/)gemini-3(?:\.[0-9]+)?-(?:flash|pro)(?:-lite)?$", re.IGNORECASE)),
    (99, re.compile(r"(?:^|/)gpt-(?:6(?:\.1)?|5\.6)-(?:luna|terra|sol)$", re.IGNORECASE)),
    (96, re.compile(r"(?:^|/)qwen(?:3|2\.5)?-vl-(?:plus|max|flash)", re.IGNORECASE)),
    (94, re.compile(r"(?:^|/)claude-(?:sonnet-4|3\.7-sonnet|3-7-sonnet|3\.5-sonnet|3-5-sonnet)", re.IGNORECASE)),
    (90, re.compile(r"(?:^|/)gpt-5\.4(?:-mini)?$", re.IGNORECASE)),
    (88, re.compile(r"(?:^|/)gpt-4\.1(?:-mini)?$|^(?:openai/)?gpt-4o(?:-mini)?$", re.IGNORECASE)),
    (86, re.compile(r"(?:^|/)glm-4v", re.IGNORECASE)),
    (80, re.compile(r"(?:^|/)(?:gemini-|gpt-|claude-|qwen.*vl|glm-4v)", re.IGNORECASE)),
)

_IMAGE_QUALITY_TIERS: tuple[tuple[int, re.Pattern[str]], ...] = (
    (100, re.compile(r"(?:^|/)gpt-image-2(?:\.5-flare)?", re.IGNORECASE)),
    (94, re.compile(r"(?:^|/)imagen-3|imagen-4", re.IGNORECASE)),
    (90, re.compile(r"(?:^|/)flux", re.IGNORECASE)),
    (86, re.compile(r"(?:^|/)wanx|qwen-image", re.IGNORECASE)),
    (80, re.compile(r"(?:^|/)gpt-image-1", re.IGNORECASE)),
    (74, re.compile(r"(?:^|/)dall-e-3", re.IGNORECASE)),
)

_ASR_QUALITY_TIERS: tuple[tuple[int, re.Pattern[str]], ...] = (
    (100, re.compile(r"(?:^|/)gpt-(?:live-)?transcribe", re.IGNORECASE)),
    (95, re.compile(r"(?:^|/)qwen.*asr|paraformer", re.IGNORECASE)),
    (90, re.compile(r"(?:^|/)whisper-1|whisper-large", re.IGNORECASE)),
    (85, re.compile(r"(?:^|/)gpt-4o-mini-transcribe", re.IGNORECASE)),
)


def _quality_score(model_id: str, purpose: str) -> int:
    low = (model_id or "").strip().lower()
    tiers = {
        "analysis": _ANALYSIS_QUALITY_TIERS,
        "vision": _VISION_QUALITY_TIERS,
        "image": _IMAGE_QUALITY_TIERS,
        "asr": _ASR_QUALITY_TIERS,
    }.get(purpose, _ANALYSIS_QUALITY_TIERS)
    score = 50
    for points, pattern in tiers:
        if pattern.search(low):
            score = points
            break
    if _SPECIALIZED_IMAGE_RE.search(low):
        score -= 15
    if any(tok in low for tok in ("-nano", ":0.5b", ":1.5b", "-0.5b", "-1.5b")):
        score -= 20
    if any(tok in low for tok in ("-opus", "-pro-max", "o1-pro")):
        score -= 8
    return score


def rank_live_models_by_quality(
    live_ids: Sequence[str],
    purpose: str,
    capabilities: Optional[Mapping[str, str]] = None,
    *,
    limit: int = 8,
) -> list[str]:
    """Layer 3 fallback: rank eligible live models by stability, JSON adherence, and cost-effectiveness."""
    from backend.core.model_catalog import is_image_model, is_non_chat_model, known_text_only, supports_vision

    eligible: list[str] = []
    seen: set[str] = set()
    for raw in live_ids:
        name = (raw or "").strip()
        if not name or name in seen:
            continue
        seen.add(name)
        if purpose == "analysis":
            if is_non_chat_model(name) or is_image_model(name) or _RERANK_OR_DEPRECATED_RE.search(name):
                continue
            if _SPECIALIZED_LANGUAGE_RE.search(name):
                continue
            eligible.append(name)
        elif purpose == "vision":
            if is_non_chat_model(name) or is_image_model(name) or known_text_only(name) or _RERANK_OR_DEPRECATED_RE.search(name):
                continue
            if _SPECIALIZED_LANGUAGE_RE.search(name):
                continue
            if capabilities and name in capabilities:
                if capabilities[name] != "multimodal":
                    continue
            elif not supports_vision(name):
                continue
            eligible.append(name)
        elif purpose == "image":
            if not is_image_model(name):
                continue
            eligible.append(name)
        elif purpose == "asr":
            low = name.lower()
            if not any(tok in low for tok in ("whisper", "asr", "transcribe", "paraformer")):
                continue
            eligible.append(name)
    eligible.sort(key=lambda m: (-_quality_score(m, purpose), m.lower()))
    return eligible[:limit]


def _curated_candidates_for(
    provider: str,
    *,
    base_url: str = "",
    sponsor_id: str = "",
) -> tuple[dict[str, list[str]], bool]:
    """Return ``(candidates_by_purpose, is_dynamic_sponsor)``."""
    from backend.core.provider_presets import get_provider
    from backend.core.sponsor_promo import dynamic_provider_recommended_models
    from backend.core.sponsor_promo_client import find_dynamic_provider

    preset = get_provider(provider)
    if preset:
        return {purpose: list(preset.candidates.get(purpose, ())) for purpose in _PURPOSES}, False
    dp = find_dynamic_provider(provider=provider, base_url=base_url, sponsor_id=sponsor_id)
    if dp:
        return dynamic_provider_recommended_models(dp), True
    return {purpose: [] for purpose in _PURPOSES}, False


def recommended_by_purpose(
    provider: str,
    live_ids: Sequence[str],
    capabilities: Optional[Mapping[str, str]] = None,
    *,
    base_url: str = "",
    sponsor_id: str = "",
    quality_fallback: bool = False,
) -> dict[str, list[str]]:
    curated_map, is_dynamic = _curated_candidates_for(provider, base_url=base_url, sponsor_id=sponsor_id)
    recommended = {purpose: [] for purpose in _PURPOSES}
    for purpose in _PURPOSES:
        curated_spec = curated_map.get(purpose, ())
        if curated_spec:
            matched = intersect_candidates(live_ids, curated_spec)
            if is_dynamic:
                # Cloud-managed dynamic sponsors control exact priority order via hot-updated v3 JSON.
                recommended[purpose] = matched
            else:
                newer = _strictly_newer_live_models(
                    live_ids,
                    curated_spec,
                    purpose=purpose,
                    capabilities=capabilities,
                )
                recommended[purpose] = list(dict.fromkeys([*newer, *matched]))
        if quality_fallback and not recommended[purpose]:
            recommended[purpose] = rank_live_models_by_quality(
                live_ids,
                purpose,
                capabilities=capabilities,
            )
    return recommended


def backfill_model_ids(live_ids: Sequence[str], recommended: Sequence[str]) -> list[str]:
    """Account list is the source of truth; recommended IDs (intersection) come first."""
    live = list(dict.fromkeys(name for name in live_ids if name))
    allowed = set(live)
    head = [name for name in recommended if name in allowed]
    seen = set(head)
    return head + [name for name in live if name not in seen]


def resolve_protocol(provider: str, protocol: Optional[str] = None) -> str:
    if protocol:
        return protocol
    from backend.core.provider_presets import get_provider
    preset = get_provider(provider)
    return preset.protocol if preset else "openai-completions"


def resolve_auth(provider: str, auth: Optional[str] = None) -> str:
    if auth:
        return auth
    from backend.core.provider_presets import get_provider
    preset = get_provider(provider)
    return preset.auth if preset else "api_key"


def _payload_items(payload: Any, protocol: str) -> list[Any]:
    if protocol == "google-generative-ai" and isinstance(payload, Mapping):
        items = payload.get("models")
        return items if isinstance(items, list) else []
    raw = payload.get("data", payload) if isinstance(payload, Mapping) else payload
    if isinstance(raw, list):
        return raw
    if isinstance(raw, Mapping):
        nested = raw.get("data") or raw.get("models")
        return nested if isinstance(nested, list) else []
    return []


def _next_cursor(payload: Any, protocol: str, *, page_ids: Sequence[str]) -> tuple[Optional[str], Optional[str]]:
    """Return ``(kind, cursor)``. kind is after_id / after / page_token."""
    if not isinstance(payload, Mapping):
        return None, None
    if protocol == "google-generative-ai":
        token = payload.get("nextPageToken") or payload.get("next_page_token")
        return ("page_token", str(token)) if token else (None, None)
    if protocol == "anthropic-messages":
        if payload.get("has_more") is True:
            cursor = payload.get("last_id") or payload.get("after_id") or (page_ids[-1] if page_ids else None)
            return ("after_id", str(cursor)) if cursor else ("after_id", None)
        return None, None
    if payload.get("has_more") is True:
        cursor = payload.get("last_id") or payload.get("after_id") or payload.get("after")
        if cursor:
            kind = "after_id" if (payload.get("last_id") or payload.get("after_id")) else "after"
            return kind, str(cursor)
        if page_ids:
            return "after", page_ids[-1]
        return "after", None
    token = payload.get("nextPageToken") or payload.get("next_page_token")
    if token:
        return "page_token", str(token)
    return None, None


def _with_query(url: str, **params: Any) -> str:
    parsed = urlparse(url)
    query = dict(parse_qsl(parsed.query, keep_blank_values=True))
    for key, value in params.items():
        if value is None:
            query.pop(key, None)
        else:
            query[key] = str(value)
    return urlunparse(parsed._replace(query=urlencode(query)))


def _models_url(base: str, protocol: str) -> str:
    cleaned = (base or "").strip().rstrip("/")
    if protocol == "google-generative-ai":
        if cleaned.endswith("/openai"):
            cleaned = cleaned[: -len("/openai")]
        if cleaned.endswith("/models"):
            return cleaned
        return cleaned + "/models"
    if protocol == "anthropic-messages":
        parsed = urlparse(cleaned)
        if parsed.path in {"", "/"}:
            cleaned = cleaned + "/v1"
    if cleaned.endswith("/models"):
        return cleaned
    return cleaned + "/models"


def _headers(protocol: str, api_key: str, auth: str) -> dict[str, str]:
    headers = {"Accept": "application/json"}
    key = (api_key or "").strip()
    if auth == "none" or not key:
        return headers
    if protocol == "anthropic-messages":
        headers["x-api-key"] = key
        headers["anthropic-version"] = ANTHROPIC_VERSION
        return headers
    if protocol == "google-generative-ai":
        headers["x-goog-api-key"] = key
        return headers
    headers["Authorization"] = "Bearer " + key
    return headers


def _preflight(base: str, protocol: str, auth: str, api_key: str) -> Optional[ClassifiedUpstreamError]:
    from backend.core.provider_endpoint import is_console_host

    if protocol not in SUPPORTED_PROTOCOLS:
        return _as_classified(UpstreamErrorType.BAD_ENDPOINT)
    parsed = urlparse(base)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return _as_classified(UpstreamErrorType.BAD_ENDPOINT)
    if parsed.username or parsed.password:
        return _as_classified(UpstreamErrorType.BAD_ENDPOINT)
    if is_console_host(parsed.hostname):
        return _as_classified(UpstreamErrorType.BAD_ENDPOINT)
    if auth == "api_key" and not (api_key or "").strip() and not is_local_url(base):
        return _as_classified(UpstreamErrorType.INVALID_KEY)
    return None


def _looks_like_html(text: str, content_type: str) -> bool:
    from backend.core.provider_endpoint import looks_like_html
    return "text/html" in content_type or looks_like_html(text)


def _classify_http(status: int, text: str, *, models_path: bool) -> ClassifiedUpstreamError:
    classified = classify_upstream_error(status, text)
    if models_path and status == 404:
        return _as_classified(UpstreamErrorType.BAD_ENDPOINT)
    return classified


def _read_json(response: Any) -> tuple[Any, Optional[ClassifiedUpstreamError]]:
    try:
        payload = response.json()
    except (ValueError, TypeError, json.JSONDecodeError):
        return None, _as_classified(UpstreamErrorType.BAD_ENDPOINT)
    if payload is None or isinstance(payload, (str, int, float, bool)):
        return None, _as_classified(UpstreamErrorType.BAD_ENDPOINT)
    return payload, None


def _is_models_page(payload: Any, protocol: str) -> bool:
    """A live page must carry a list (``data``, ``models``, or a top-level array). ``{}`` is invalid."""
    if isinstance(payload, list):
        return True
    if not isinstance(payload, Mapping):
        return False
    if protocol == "google-generative-ai":
        return isinstance(payload.get("models"), list)
    data = payload.get("data")
    if isinstance(data, list):
        return True
    if isinstance(data, Mapping):
        return isinstance(data.get("data") or data.get("models"), list)
    return isinstance(payload.get("models"), list)


def _should_retry_direct_without_proxy(exc: BaseException, trust_env: bool) -> bool:
    """When a stale/broken system proxy blocks a reachable host (e.g. api.deepseek.com on Windows),
    retry once with trust_env=False before reporting a connection failure."""
    if not trust_env:
        return False
    import httpx
    if isinstance(exc, httpx.ProxyError):
        return True
    if isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout)):
        try:
            import urllib.request
            return bool(urllib.request.getproxies())
        except Exception:  # noqa: BLE001
            return False
    return False


def _default_http_get(url: str, *, headers: Mapping[str, str], timeout: float, trust_env: bool) -> Any:
    import httpx
    try:
        with httpx.Client(timeout=timeout, trust_env=trust_env, follow_redirects=False) as client:
            return client.get(url, headers=dict(headers))
    except httpx.RequestError as first_exc:
        if _should_retry_direct_without_proxy(first_exc, trust_env):
            try:
                with httpx.Client(timeout=timeout, trust_env=False, follow_redirects=False) as client:
                    return client.get(url, headers=dict(headers))
            except httpx.RequestError:
                raise first_exc
        raise


def _response_text(response: Any) -> str:
    text = getattr(response, "text", None)
    if isinstance(text, str):
        return text
    return ""


def _content_type(response: Any) -> str:
    headers = getattr(response, "headers", None) or {}
    try:
        return str(headers.get("content-type") or "").lower()
    except Exception:
        return ""


def fetch_provider_models(
    *,
    base_url: str,
    api_key: str = "",
    provider: str = "compatible",
    protocol: Optional[str] = None,
    auth: Optional[str] = None,
    http: Optional[HttpGet] = None,
    extra_headers: Optional[Mapping[str, str]] = None,
    timeout: float = MODELS_TIMEOUT_SEC,
) -> AccountModelList:
    """GET ``{base}/models`` with protocol headers, pagination, and layered errors."""
    resolved_protocol = resolve_protocol(provider, protocol)
    resolved_auth = resolve_auth(provider, auth)
    host = _host(base_url)
    from backend.core.custom_request_options import CustomRequestOptions, merge_headers
    custom = CustomRequestOptions(http_headers=extra_headers).http_headers
    preflight = _preflight(base_url, resolved_protocol, 'none' if custom and not api_key else resolved_auth, api_key)
    if preflight:
        return _failed(preflight, host)

    getter = http or _default_http_get
    headers = merge_headers(_headers(resolved_protocol, api_key, resolved_auth), custom)
    url = _models_url(base_url, resolved_protocol)
    if resolved_protocol == "anthropic-messages":
        url = _with_query(url, limit=ANTHROPIC_PAGE_SIZE)
    elif resolved_protocol == "google-generative-ai":
        url = _with_query(url, pageSize=GEMINI_PAGE_SIZE)
    url = _stamp_provider_query(url, provider)
    aimlapi = resolved_protocol == "openai-completions" and aimlapi_models.is_aimlapi(url)
    if aimlapi:
        url = _with_query(url, include=aimlapi_models.INCLUDE)

    account_ids = set() if aimlapi else None
    collected: list[str] = []
    capabilities: dict[str, str] = {}
    seen: set[str] = set()
    pages = 0
    truncated = False
    previous_cursor: Optional[tuple[str, str]] = None
    deadline = time.monotonic() + timeout
    remaining = timeout
    trust_env = not is_local_url(base_url)

    while pages < MAX_PAGES:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            if not collected:
                return _failed(classify_upstream_error(None, "", error_name="TimeoutError"), host, pages=pages)
            truncated = True
            break
        pages += 1
        try:
            response = getter(url, headers=headers, timeout=min(timeout, remaining), trust_env=trust_env)
        except Exception as exc:
            name = type(exc).__name__
            if not collected:
                from backend.core.upstream_errors import network_kind_of
                return _failed(classify_upstream_error(None, "", error_name=name), host, pages=pages,
                               network_kind=network_kind_of(exc))
            truncated = True
            break

        status = int(getattr(response, "status_code", 0) or 0)
        if status == 429:
            return _failed(classify_provider_429(_response_text(response)[:4000]), host, pages=pages, http_status=status)
        if 500 <= status <= 599:
            return _failed(_as_classified(UpstreamErrorType.UPSTREAM_UNAVAILABLE), host, pages=pages, http_status=status)
        text = _response_text(response)[:4000]
        content_type = _content_type(response)
        if _looks_like_html(text, content_type):
            classified = classify_upstream_error(status, text)
            if classified.error_type is not UpstreamErrorType.BAD_ENDPOINT:
                classified = _as_classified(UpstreamErrorType.BAD_ENDPOINT)
            return _failed(classified, host, pages=pages, http_status=status)
        if status != 200:
            if status >= 400:
                return _failed(_classify_http(status, text, models_path=True), host, pages=pages, http_status=status)
            return _failed(_as_classified(UpstreamErrorType.BAD_ENDPOINT), host, pages=pages, http_status=status)
        payload, parse_error = _read_json(response)
        if parse_error:
            return _failed(parse_error, host, pages=pages)
        if not _is_models_page(payload, resolved_protocol):
            return _failed(_as_classified(UpstreamErrorType.BAD_ENDPOINT), host, pages=pages)

        page = payload
        if account_ids is not None:
            items = _payload_items(payload, resolved_protocol)
            # Pagination follows the upstream page, even if it contains no chat rows.
            route_ids = extract_model_ids(items, protocol=resolved_protocol)
            for model_id in route_ids:
                if len(account_ids) >= MAX_MODELS and model_id not in account_ids:
                    truncated = True
                    break
                account_ids.add(model_id)
            page = aimlapi_models.select_routes(items, chat_only=True)
        page_ids, page_caps = _page_models(page, resolved_protocol, provider)
        for name in page_ids:
            if name in seen:
                continue
            if len(collected) >= MAX_MODELS:
                truncated = True
                break
            seen.add(name)
            collected.append(name)
            if name in page_caps:
                capabilities[name] = page_caps[name]
        if truncated:
            break

        kind, cursor = _next_cursor(payload, resolved_protocol, page_ids=route_ids if account_ids is not None else page_ids)
        if not kind:
            break
        if cursor is None:
            return _failed(_as_classified(UpstreamErrorType.BAD_ENDPOINT), host, pages=pages)
        marker = (kind, cursor)
        if marker == previous_cursor:
            return _failed(_as_classified(UpstreamErrorType.BAD_ENDPOINT), host, pages=pages)
        previous_cursor = marker
        if kind == "page_token":
            url = _with_query(_models_url(base_url, resolved_protocol), pageSize=GEMINI_PAGE_SIZE, pageToken=cursor)
        elif kind == "after_id":
            url = _with_query(_models_url(base_url, resolved_protocol), limit=ANTHROPIC_PAGE_SIZE, after_id=cursor)
        else:
            url = _with_query(_models_url(base_url, resolved_protocol), limit=ANTHROPIC_PAGE_SIZE, after=cursor)
        url = _stamp_provider_query(url, provider)
        if aimlapi:
            url = _with_query(url, include=aimlapi_models.INCLUDE)

    if pages >= MAX_PAGES and previous_cursor:
        truncated = True

    from backend.core.provider_presets import get_provider
    preset_obj = get_provider(provider)
    custom_override_host = False
    if preset_obj and base_url:
        req_host = _host(base_url)
        official_hosts = {h.lower().rstrip(".") for h in (preset_obj.accepted_hosts or ())}
        if preset_obj.base_url:
            official_hosts.add(_host(preset_obj.base_url))
        official_hosts.discard("")
        official_hosts.discard("unknown")
        if req_host and req_host != "unknown" and official_hosts and req_host not in official_hosts:
            custom_override_host = True

    recommended = recommended_by_purpose(
        provider,
        collected,
        capabilities=capabilities,
        base_url=base_url,
        quality_fallback=custom_override_host,
    )
    curated_map, _ = _curated_candidates_for(provider, base_url=base_url)
    had_candidates = bool(not custom_override_host and any(curated_map.get(purpose) for purpose in _PURPOSES))
    analysis = recommended.get("analysis") or []
    models = backfill_model_ids(collected, analysis)
    return AccountModelList(
        ok=True,
        models=models,
        account_ids=account_ids,
        recommended=recommended,
        truncated=truncated,
        source="live",
        capabilities=capabilities,
        message_key=_message_key(ok=True, truncated=truncated, recommended=recommended, had_candidates=had_candidates),
        base_url_host=host,
        pages=pages,
    )


def list_account_models(
    *,
    base_url: str,
    api_key: str = "",
    provider: str = "compatible",
    protocol: Optional[str] = None,
    auth: Optional[str] = None,
    http: Optional[HttpGet] = None,
    extra_headers: Optional[Mapping[str, str]] = None,
) -> AccountModelList:
    """Public entry: fetch, intersect with preset candidates, backfill order."""
    return fetch_provider_models(
        base_url=base_url,
        api_key=api_key,
        provider=provider,
        protocol=protocol,
        auth=auth,
        http=http,
        **({'extra_headers': extra_headers} if extra_headers else {}),
    )


def get_models(
    base: str,
    api_key: str,
    provider: str = "compatible",
    *,
    http: Optional[HttpGet] = None,
    extra_headers: Optional[Mapping[str, str]] = None,
) -> tuple[list[str], Optional[ClassifiedUpstreamError], AccountModelList]:
    """Drop-in for settings validation: ``(ids, error, full_result)``."""
    result = list_account_models(base_url=base, api_key=api_key, provider=provider, http=http,
                                 **({'extra_headers': extra_headers} if extra_headers else {}))
    if not result.ok:
        classified = _as_classified(result.error_type or UpstreamErrorType.UNKNOWN)
        if result.hint_key:
            classified = ClassifiedUpstreamError(
                error_type=classified.error_type,
                retryable=classified.retryable,
                hint_key=result.hint_key,
            )
        return result.models, classified, result
    return result.models, None, result
