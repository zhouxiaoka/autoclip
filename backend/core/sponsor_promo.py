"""Signed sponsor-promotion documents.

The packaged provider catalog stays local. A promotion document may reorder
ids whose register host this package already trusts, pick the new-user
default, and attach a status or a short notice. It cannot name an API host,
a key, a model, an unknown provider, or a register host this package has
not already trusted. Current bundled promotion is a separate list.
"""
from __future__ import annotations

import base64
import ipaddress
import json
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping, Optional
from urllib.parse import urlparse

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

SCHEMA = "autoclip.sponsor-promo/v1"
SCHEMA_V2 = "autoclip.sponsor-promo/v2"
SCHEMA_V3 = "autoclip.sponsor-promo/v3"
SCHEMAS = frozenset({SCHEMA, SCHEMA_V2, SCHEMA_V3})
STATUSES = frozenset({"healthy", "fault", "out_of_service"})
LOCALES = frozenset({
    "zh", "en", "ja", "ko", "es", "fr", "pt", "ru", "id", "tr", "vi", "de",
    "it", "pl", "th", "nl", "uk", "hi", "ar",
})
PAYLOAD_KEYS = frozenset({
    "schema", "sequence", "issued_at", "expires_at", "min_app", "max_app",
    "rollback_of", "sponsors",
})
PAYLOAD_KEYS_V2 = PAYLOAD_KEYS | frozenset({"providers"})
SPONSOR_KEYS = frozenset({
    "id", "order", "new_user_default", "status", "notices",
    "register_url", "register_urls", "locales", "badge", "first_run",
})
SPONSOR_KEYS_V3 = SPONSOR_KEYS | frozenset({"starts_at", "ends_at"})
# Sponsor entries may never smuggle API endpoints or model overrides.
_FORBIDDEN_SPONSOR_KEYS = frozenset({"base_url", "endpoint", "model", "models"})
DYNAMIC_PROVIDER_KEYS = frozenset({
    "id", "name", "base_url", "register_url", "topup_url", "docs_url",
    "placeholder", "capabilities", "hint", "offer", "candidates",
    "recommended_models", "default_model", "icon_url", "group", "locales",
})
DYNAMIC_CAPABILITIES = frozenset({"language", "vision", "image", "video", "asr"})
DYNAMIC_CANDIDATE_ROLES = frozenset({"analysis", "vision", "asr", "image"})
DYNAMIC_RECOMMENDED_KEYS = DYNAMIC_CANDIDATE_ROLES | frozenset({"default_model"})
DYNAMIC_GROUPS = frozenset({"popular", "recommended"})
MAX_DYNAMIC_PROVIDERS = 16
_DYNAMIC_ID_RE = re.compile(r"^[a-z][a-z0-9_-]{1,31}$")
_LOCALE_CODE_RE = re.compile(r"^[a-z]{2,3}$")
_RESERVED_DYNAMIC_IDS = frozenset({"other", "compatible", "custom", "local", "default", "system"})
def _load_policy():
    from backend.core.provider_presets import get_sponsor_policy
    return get_sponsor_policy()


_POLICY = _load_policy()
BUNDLED_CHOICES = (*_POLICY.bundled_active, "other")
BUNDLED_DEFAULT = _POLICY.bundled_default
# Status notices may name a built-in provider that is no longer promoted.
NOTICE_PROVIDER_IDS = frozenset(_POLICY.notice_provider_ids)
_MAX_NOTICE = 240
_CLOCK_SKEW = timedelta(minutes=5)


def normalize_locale(value: Any) -> Optional[str]:
    if not isinstance(value, str):
        return None
    code = value.strip().lower().split("-", 1)[0].split("_", 1)[0]
    return code if code in LOCALES else None


@dataclass(frozen=True)
class PromoDecision:
    ok: bool
    reason: str
    payload: Optional[dict] = None
    retire_sequence: Optional[int] = None


def canonical_bytes(payload: Mapping[str, Any]) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def bundled_view() -> dict:
    return {
        "source": "bundled",
        "enabled": False,
        "choices": list(BUNDLED_CHOICES),
        "default": BUNDLED_DEFAULT,
        "statuses": {},
        "notices": {},
        "register_urls": {},
        "sequence": None,
    }


def notice_provider_ids() -> set[str]:
    from backend.core.provider_presets import get_provider
    return {item for item in NOTICE_PROVIDER_IDS if get_provider(item)}


# Register hosts this package already trusts, sourced from provider_presets.json.
# Independent of whether the bundled catalog currently promotes the provider. A signature cannot add one.
_TRUSTED_REGISTER_HOSTS = dict(_POLICY.trusted_register_hosts)


def builtin_sponsor_hosts() -> dict[str, str]:
    """Provider id → registration hostname. No API base URL leaves this map."""
    from backend.core.provider_presets import get_provider, iter_providers

    hosts: dict[str, str] = {}
    for item in iter_providers():
        sponsor = item.sponsor or {}
        host = (urlparse(sponsor.get("register_url") or "").hostname or "").lower().rstrip(".")
        if host:
            hosts[item.id] = host
    for sponsor_id, host in _TRUSTED_REGISTER_HOSTS.items():
        if sponsor_id not in hosts and get_provider(sponsor_id):
            hosts[sponsor_id] = host
    return hosts


def verify_signature(payload: Mapping[str, Any], signature: str, public_key: str) -> bool:
    try:
        raw_key = base64.b64decode(public_key, validate=True)
        raw_sig = base64.b64decode(signature, validate=True)
        if len(raw_key) != 32 or len(raw_sig) != 64 or "PRIVATE" in public_key:
            return False
        Ed25519PublicKey.from_public_bytes(raw_key).verify(raw_sig, canonical_bytes(payload))
        return True
    except (InvalidSignature, ValueError):
        return False


def _version(value: str) -> Optional[tuple[int, int, int]]:
    text = (value or "").strip().lstrip("vV").split("-", 1)[0]
    parts = text.split(".")
    if len(parts) != 3:
        return None
    try:
        return tuple(int(part) for part in parts)  # type: ignore[return-value]
    except ValueError:
        return None


def _stamp(value: Any) -> Optional[datetime]:
    if not isinstance(value, str) or len(value) != 20 or not value.endswith("Z"):
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _notice(value: Any) -> Optional[str]:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text or len(text) > _MAX_NOTICE:
        return None
    if any(ord(char) < 32 for char in text) or "<" in text or ">" in text or "://" in text.lower():
        return None
    return text


def _register_url(sponsor_id: str, value: str, hosts: Mapping[str, str]) -> bool:
    try:
        parsed = urlparse(value)
        port = parsed.port
    except ValueError:
        return False
    host = (parsed.hostname or "").lower().rstrip(".")
    digits = host.replace(".", "")
    return (
        parsed.scheme == "https"
        and not parsed.username
        and not parsed.password
        and not parsed.fragment
        and port in (None, 443)
        and bool(host)
        and not digits.isdigit()
        and host == hosts.get(sponsor_id)
    )


def _public_https_url(value: Any, *, allow_query: bool = True, max_len: int = 256) -> Optional[str]:
    if not isinstance(value, str):
        return None
    url = value.strip()
    if not url or len(url) > max_len:
        return None
    try:
        parsed = urlparse(url)
        port = parsed.port
    except ValueError:
        return None
    host = (parsed.hostname or "").lower().rstrip(".")
    if (
        parsed.scheme != "https"
        or parsed.username
        or parsed.password
        or parsed.fragment
        or (not allow_query and parsed.query)
        or port not in (None, 443)
        or not host
        or "." not in host
        or host == "localhost"
        or host.endswith((".localhost", ".local", ".internal", ".home.arpa"))
    ):
        return None
    try:
        ipaddress.ip_address(host)
        return None
    except ValueError:
        pass
    return url


def _clean_text(value: Any, *, max_len: int) -> Optional[str]:
    if not isinstance(value, str):
        return None
    text = " ".join(value.split())
    if not text or len(text) > max_len:
        return None
    if any(ord(char) < 32 for char in text) or "<" in text or ">" in text or "://" in text.lower():
        return None
    return text


def _valid_locale_code(value: Any) -> bool:
    return isinstance(value, str) and bool(_LOCALE_CODE_RE.match(value))


def _parse_locale_list(raw: Any) -> Optional[tuple[list[str], list[str]]]:
    """Validate a non-empty list of unique ISO locale codes; return (all_valid, known_subset)."""
    if not isinstance(raw, list) or not raw:
        return None
    seen_locales: set[str] = set()
    all_valid: list[str] = []
    known: list[str] = []
    for entry in raw:
        if not _valid_locale_code(entry) or entry in seen_locales:
            return None
        seen_locales.add(entry)
        all_valid.append(entry)
        if entry in LOCALES:
            known.append(entry)
    return all_valid, known


def _localized_text(raw: Any, *, max_len: int, require_en: bool = False) -> Optional[dict[str, str]]:
    if isinstance(raw, str):
        cleaned = _clean_text(raw, max_len=max_len)
        return {"en": cleaned} if cleaned is not None else None
    if not isinstance(raw, dict) or not raw:
        return None
    out: dict[str, str] = {}
    for locale, text in raw.items():
        if not _valid_locale_code(locale):
            return None
        cleaned = _clean_text(text, max_len=max_len)
        if cleaned is None:
            return None
        if locale in LOCALES:
            out[locale] = cleaned
    if require_en and "en" not in out:
        return None
    return out


def _builtin_provider_ids() -> set[str]:
    from backend.core.provider_presets import load_provider_catalog

    return set(load_provider_catalog().providers) | set(NOTICE_PROVIDER_IDS) | set(_RESERVED_DYNAMIC_IDS)


def _providers(rows: Any) -> Optional[list[dict[str, Any]]]:
    if not isinstance(rows, list) or len(rows) > MAX_DYNAMIC_PROVIDERS:
        return None
    reserved = _builtin_provider_ids()
    seen: set[str] = set()
    cleaned: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            return None
        if not {"id", "name", "base_url", "register_url", "docs_url", "capabilities"} <= set(row):
            return None
        pid = row.get("id")
        if not isinstance(pid, str) or not _DYNAMIC_ID_RE.match(pid) or pid in reserved or pid in seen:
            return None
        name = _localized_text(row.get("name"), max_len=48, require_en=True)
        base_url = _public_https_url(row.get("base_url"), allow_query=False)
        register_url = _public_https_url(row.get("register_url"), allow_query=True)
        docs_url = _public_https_url(row.get("docs_url"), allow_query=True)
        topup_url: Optional[str] = None
        if "topup_url" in row and row["topup_url"] is not None:
            topup_url = _public_https_url(row["topup_url"], allow_query=True)
            if topup_url is None:
                return None
        if not name or not base_url or not register_url or not docs_url:
            return None
        if base_url.rstrip("/").lower().endswith("/chat/completions"):
            return None
        raw_caps = row.get("capabilities")
        if not isinstance(raw_caps, list) or not raw_caps:
            return None
        caps: list[str] = []
        for cap in raw_caps:
            if not isinstance(cap, str) or cap not in DYNAMIC_CAPABILITIES or cap in caps:
                return None
            caps.append(cap)
        placeholder = _clean_text(row.get("placeholder", "sk-…"), max_len=32)
        if placeholder is None:
            return None
        group = row.get("group", "popular")
        if not isinstance(group, str) or group not in DYNAMIC_GROUPS:
            return None
        hint: dict[str, str] = {}
        if "hint" in row and row["hint"] is not None:
            parsed_hint = _localized_text(row["hint"], max_len=_MAX_NOTICE, require_en=False)
            if parsed_hint is None:
                return None
            hint = parsed_hint
        offer: dict[str, str] = {}
        if "offer" in row and row["offer"] is not None:
            parsed_offer = _localized_text(row["offer"], max_len=64, require_en=False)
            if parsed_offer is None:
                return None
            offer = parsed_offer
        icon_url: Optional[str] = None
        if "icon_url" in row and row["icon_url"] is not None:
            icon_url = _public_https_url(row["icon_url"], allow_query=True)
            if icon_url is None:
                return None
        candidates: dict[str, list[str]] = {}
        if "candidates" in row and row["candidates"] is not None:
            raw_cand = row["candidates"]
            if not isinstance(raw_cand, dict):
                return None
            for role, models in raw_cand.items():
                if role not in DYNAMIC_CANDIDATE_ROLES:
                    continue
                if not isinstance(models, list) or len(models) > 8:
                    return None
                clean_models: list[str] = []
                for model in models:
                    clean_model = _clean_text(model, max_len=128)
                    if clean_model is None:
                        return None
                    clean_models.append(clean_model)
                candidates[role] = clean_models
        default_model: Optional[str] = None
        if "default_model" in row and row["default_model"] is not None:
            default_model = _clean_text(row["default_model"], max_len=128)
            if default_model is None:
                return None
        recommended_models: dict[str, Any] = {}
        if "recommended_models" in row and row["recommended_models"] is not None:
            raw_rec = row["recommended_models"]
            if not isinstance(raw_rec, dict):
                return None
            for key, value in raw_rec.items():
                if key not in DYNAMIC_RECOMMENDED_KEYS:
                    continue
                if key == "default_model":
                    if value is None:
                        continue
                    clean_default = _clean_text(value, max_len=128)
                    if clean_default is None:
                        return None
                    recommended_models["default_model"] = clean_default
                    if default_model is None:
                        default_model = clean_default
                    continue
                if not isinstance(value, list) or len(value) > 8:
                    return None
                clean_models = []
                for model in value:
                    clean_model = _clean_text(model, max_len=128)
                    if clean_model is None:
                        return None
                    clean_models.append(clean_model)
                recommended_models[key] = clean_models
        if recommended_models:
            for role in DYNAMIC_CANDIDATE_ROLES:
                role_models = recommended_models.get(role)
                if isinstance(role_models, list) and role_models and role not in candidates:
                    candidates[role] = list(role_models)
        if default_model and "analysis" not in candidates:
            candidates["analysis"] = [default_model]
        provider_locales: Optional[list[str]] = None
        if "locales" in row and row["locales"] is not None:
            parsed_locales = _parse_locale_list(row["locales"])
            if parsed_locales is None:
                return None
            provider_locales = parsed_locales[1]
        seen.add(pid)
        item: dict[str, Any] = {
            "id": pid,
            "name": name,
            "base_url": base_url.rstrip("/"),
            "register_url": register_url,
            "docs_url": docs_url,
            "placeholder": placeholder,
            "capabilities": caps,
            "group": group,
        }
        if hint:
            item["hint"] = hint
        if topup_url:
            item["topup_url"] = topup_url
        if offer:
            item["offer"] = offer
        if icon_url:
            item["icon_url"] = icon_url
        if candidates:
            item["candidates"] = candidates
        if recommended_models:
            item["recommended_models"] = recommended_models
        if default_model:
            item["default_model"] = default_model
        if provider_locales is not None:
            item["locales"] = provider_locales
        cleaned.append(item)
    return cleaned


def _host_of_url(value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        return ""
    raw = value.strip()
    if "://" not in raw:
        raw = "https://" + raw
    try:
        return (urlparse(raw).hostname or "").lower().rstrip(".")
    except ValueError:
        return ""


def match_dynamic_provider(
    providers: Any,
    *,
    provider: str = "",
    base_url: str = "",
    sponsor_id: str = "",
) -> Optional[dict[str, Any]]:
    """Match a dynamic sponsor provider by sponsor_id, provider id, or base_url host."""
    if not isinstance(providers, list) or not providers:
        return None
    wanted_ids = [
        item.strip().lower()
        for item in (sponsor_id, provider)
        if isinstance(item, str) and item.strip() and item.strip().lower() not in ("compatible", "other")
    ]
    for wanted in wanted_ids:
        for dp in providers:
            if isinstance(dp, Mapping) and str(dp.get("id") or "").strip().lower() == wanted:
                return dict(dp)
    wanted_host = _host_of_url(base_url)
    if wanted_host:
        for dp in providers:
            if not isinstance(dp, Mapping):
                continue
            if _host_of_url(dp.get("base_url")) == wanted_host:
                return dict(dp)
    return None


def dynamic_provider_recommended_models(dp: Optional[Mapping[str, Any]]) -> dict[str, list[str]]:
    """Extract ordered per-purpose candidate lists from a dynamic provider spec."""
    out: dict[str, list[str]] = {role: [] for role in ("analysis", "vision", "asr", "image")}
    if not isinstance(dp, Mapping):
        return out
    rec = dp.get("recommended_models") if isinstance(dp.get("recommended_models"), Mapping) else {}
    cand = dp.get("candidates") if isinstance(dp.get("candidates"), Mapping) else {}
    default_model = ""
    for raw_default in (rec.get("default_model") if isinstance(rec, Mapping) else None, dp.get("default_model")):
        if isinstance(raw_default, str) and raw_default.strip():
            default_model = raw_default.strip()
            break
    for role in ("analysis", "vision", "asr", "image"):
        ordered: list[str] = []
        for source in (rec.get(role) if isinstance(rec, Mapping) else None, cand.get(role) if isinstance(cand, Mapping) else None):
            if isinstance(source, list):
                for item in source:
                    if isinstance(item, str) and item.strip() and item.strip() not in ordered:
                        ordered.append(item.strip())
        if role == "analysis" and default_model and default_model not in ordered:
            ordered.append(default_model)
        out[role] = ordered
    return out


def validate_payload(
    payload: Any,
    *,
    app_version: str,
    now: datetime,
    hosts: Mapping[str, str],
    min_sequence: int,
    cache_sequence: Optional[int],
    retired: set[int],
    current_sequence: Optional[int] = None,
) -> PromoDecision:
    required = {"schema", "sequence", "issued_at", "expires_at", "min_app", "sponsors"}
    if not isinstance(payload, dict) or not required <= set(payload):
        return PromoDecision(False, "schema")
    schema = payload.get("schema")
    if schema not in SCHEMAS or not isinstance(payload.get("sponsors"), list):
        return PromoDecision(False, "schema")
    allowed_keys = PAYLOAD_KEYS_V2 if schema in (SCHEMA_V2, SCHEMA_V3) else PAYLOAD_KEYS
    # v1 schema explicitly forbids dynamic providers; other unknown future keys are stripped forward-compatibly.
    if schema == SCHEMA and "providers" in payload:
        return PromoDecision(False, "schema")
    sequence = payload.get("sequence")
    rollback_of = payload.get("rollback_of")
    if type(sequence) is not int or sequence < 1:
        return PromoDecision(False, "sequence")
    if rollback_of is not None and (type(rollback_of) is not int or rollback_of < 1):
        return PromoDecision(False, "sequence")
    if sequence in retired:
        return PromoDecision(False, "retired")
    if sequence < min_sequence:
        return PromoDecision(False, "below_min_sequence")
    high_water = cache_sequence or 0
    current = current_sequence if current_sequence is not None else (cache_sequence or 0)
    # Restoring old content uses a higher sequence. A lower sequence is never accepted.
    if high_water:
        if sequence == current:
            return PromoDecision(False, "replay")
        if sequence <= high_water:
            return PromoDecision(False, "downgrade")
    issued = _stamp(payload.get("issued_at"))
    expires = _stamp(payload.get("expires_at"))
    if issued is None or expires is None or issued > expires:
        return PromoDecision(False, "time")
    if issued > now + _CLOCK_SKEW:
        return PromoDecision(False, "not_yet_valid")
    if expires <= now:
        return PromoDecision(False, "expired")
    app = _version(app_version)
    minimum = _version(str(payload.get("min_app") or ""))
    maximum = _version(str(payload["max_app"])) if "max_app" in payload else None
    if app is None or minimum is None or (maximum is None and "max_app" in payload):
        return PromoDecision(False, "version")
    if app < minimum or (maximum is not None and app > maximum):
        return PromoDecision(False, "incompatible")
    dynamic_providers: list[dict[str, Any]] = []
    if schema in (SCHEMA_V2, SCHEMA_V3) and "providers" in payload:
        parsed_providers = _providers(payload["providers"])
        if parsed_providers is None:
            return PromoDecision(False, "providers")
        dynamic_providers = parsed_providers
    effective_hosts = dict(hosts)
    effective_allowed = set(notice_provider_ids())
    for dp in dynamic_providers:
        effective_allowed.add(dp["id"])
        host = (urlparse(dp["register_url"]).hostname or "").lower().rstrip(".")
        if host:
            effective_hosts[dp["id"]] = host
    sponsors = _sponsors(
        payload["sponsors"],
        effective_hosts,
        effective_allowed,
        allow_schedule=(schema == SCHEMA_V3),
    )
    if sponsors is None:
        return PromoDecision(False, "sponsors")
    cleaned = {k: v for k, v in payload.items() if k in allowed_keys}
    cleaned["sponsors"] = sponsors
    if dynamic_providers:
        cleaned["providers"] = dynamic_providers
    return PromoDecision(True, "ok", cleaned, None)


def _windows_overlap(
    a_start: Optional[datetime],
    a_end: Optional[datetime],
    b_start: Optional[datetime],
    b_end: Optional[datetime],
) -> bool:
    """Half-open UTC intervals [start, end). None means unbounded; touching boundary (a_end == b_start) is disjoint."""
    a_before_b_end = b_end is None or a_start is None or a_start < b_end
    b_before_a_end = a_end is None or b_start is None or b_start < a_end
    return a_before_b_end and b_before_a_end


def _sponsors(
    rows: list,
    hosts: Mapping[str, str],
    allowed: set[str],
    *,
    allow_schedule: bool = False,
) -> Optional[list]:
    if len(rows) > len(allowed):
        return None
    seen: set[str] = set()
    orders_windows: dict[int, list[tuple[Optional[datetime], Optional[datetime]]]] = {}
    defaults_by_locale: dict[str, list[tuple[Optional[datetime], Optional[datetime]]]] = {}
    cleaned = []
    for row in rows:
        if not isinstance(row, dict) or not {"id", "order", "status"} <= set(row):
            return None
        row_keys = set(row)
        if row_keys & _FORBIDDEN_SPONSOR_KEYS:
            return None
        if not allow_schedule and (row_keys & {"starts_at", "ends_at"}):
            return None
        sponsor_id = row.get("id")
        order = row.get("order")
        status = row.get("status")
        if not isinstance(sponsor_id, str) or not isinstance(status, str):
            return None
        if sponsor_id not in allowed or sponsor_id in seen or type(order) is not int or status not in STATUSES:
            return None
        if row.get("new_user_default") not in (None, True, False):
            return None
        if row.get("first_run") not in (None, True, False):
            return None
        raw_starts_at = row.get("starts_at")
        raw_ends_at = row.get("ends_at")
        starts_dt: Optional[datetime] = None
        ends_dt: Optional[datetime] = None
        if raw_starts_at is not None:
            starts_dt = _stamp(raw_starts_at)
            if starts_dt is None:
                return None
        if raw_ends_at is not None:
            ends_dt = _stamp(raw_ends_at)
            if ends_dt is None:
                return None
        if starts_dt is not None and ends_dt is not None and starts_dt >= ends_dt:
            return None
        raw_locales = row.get("locales")
        locales: Optional[list[str]] = None
        all_target_locales: Optional[list[str]] = None
        if raw_locales is not None:
            parsed_locales = _parse_locale_list(raw_locales)
            if parsed_locales is None:
                return None
            all_target_locales, locales = parsed_locales
        notices = row.get("notices", {})
        if not isinstance(notices, dict):
            return None
        text = {}
        for locale, notice in notices.items():
            if not _valid_locale_code(locale):
                return None
            cleaned_notice = _notice(notice)
            if cleaned_notice is None:
                return None
            if locale in LOCALES:
                text[locale] = cleaned_notice
        register_url = row.get("register_url")
        if register_url is not None and (not isinstance(register_url, str) or not _register_url(sponsor_id, register_url, hosts)):
            return None
        raw_register_urls = row.get("register_urls")
        localized_urls: dict[str, str] = {}
        if raw_register_urls is not None:
            if not isinstance(raw_register_urls, dict) or not raw_register_urls:
                return None
            for locale, url in raw_register_urls.items():
                if not _valid_locale_code(locale) or not isinstance(url, str) or not _register_url(sponsor_id, url, hosts):
                    return None
                if locale in LOCALES:
                    localized_urls[locale] = url
        raw_badge = row.get("badge")
        badge: Optional[Any] = None
        if "badge" in row and raw_badge is not None:
            if raw_badge == "":
                badge = ""
            else:
                parsed_badge = _localized_text(raw_badge, max_len=48, require_en=False)
                if parsed_badge is None:
                    return None
                if parsed_badge:
                    badge = parsed_badge
        if row.get("new_user_default") is True:
            if sponsor_id not in hosts:
                return None
            if all_target_locales is None:
                for existing_windows in defaults_by_locale.values():
                    if any(_windows_overlap(starts_dt, ends_dt, ws, we) for ws, we in existing_windows):
                        return None
                defaults_by_locale.setdefault("*", []).append((starts_dt, ends_dt))
                for locale in LOCALES:
                    defaults_by_locale.setdefault(locale, []).append((starts_dt, ends_dt))
            else:
                if any(_windows_overlap(starts_dt, ends_dt, ws, we) for ws, we in defaults_by_locale.get("*", [])):
                    return None
                for locale in all_target_locales:
                    if any(_windows_overlap(starts_dt, ends_dt, ws, we) for ws, we in defaults_by_locale.get(locale, [])):
                        return None
                    defaults_by_locale.setdefault(locale, []).append((starts_dt, ends_dt))
        if any(_windows_overlap(starts_dt, ends_dt, ws, we) for ws, we in orders_windows.get(order, [])):
            return None
        orders_windows.setdefault(order, []).append((starts_dt, ends_dt))
        seen.add(sponsor_id)
        item: dict[str, Any] = {
            "id": sponsor_id,
            "order": order,
            "status": status,
            "new_user_default": row.get("new_user_default") is True,
            "notices": text,
        }
        if register_url:
            item["register_url"] = register_url
        if localized_urls:
            item["register_urls"] = localized_urls
        if locales is not None:
            item["locales"] = locales
        if badge is not None:
            item["badge"] = badge
        if row.get("first_run") is False:
            item["first_run"] = False
        if raw_starts_at is not None:
            item["starts_at"] = raw_starts_at
        if raw_ends_at is not None:
            item["ends_at"] = raw_ends_at
        cleaned.append(item)
    return cleaned


def _resolve_register_url(row: Mapping[str, Any], locale_key: Optional[str]) -> Optional[str]:
    localized = row.get("register_urls")
    if isinstance(localized, Mapping) and locale_key:
        direct = localized.get(locale_key)
        if isinstance(direct, str) and direct:
            return direct
        if locale_key != "zh":
            fallback_en = localized.get("en")
            if isinstance(fallback_en, str) and fallback_en:
                return fallback_en
    url = row.get("register_url")
    if isinstance(url, str) and url:
        return url
    if isinstance(localized, Mapping):
        for key in ("en", "zh"):
            candidate = localized.get(key)
            if isinstance(candidate, str) and candidate:
                return candidate
    return None


def _locale_slice(visible: list[dict[str, Any]], locale_key: Optional[str]) -> dict[str, Any]:
    matched = [
        row for row in visible
        if row.get("locales") is None
        or (locale_key is None and bool(row["locales"]))
        or (locale_key is not None and locale_key in row["locales"])
    ]
    choices = [row["id"] for row in matched] + ["other"]
    marked = next((row["id"] for row in matched if row.get("new_user_default")), None)
    default = marked or (choices[0] if choices else "other")
    if default not in choices:
        default = "other"
    register_urls: dict[str, str] = {}
    for row in matched:
        resolved = _resolve_register_url(row, locale_key)
        if resolved:
            register_urls[row["id"]] = resolved
    out: dict[str, Any] = {
        "choices": choices,
        "default": default,
        "register_urls": register_urls,
    }
    pinned_top = [row["id"] for row in matched if row["order"] <= 0]
    if pinned_top:
        out["pinned_top"] = pinned_top
    if any(row.get("first_run") is False for row in visible):
        fr_matched = [row for row in matched if row.get("first_run") is not False]
        fr_choices = [row["id"] for row in fr_matched] + ["other"]
        fr_marked = next((row["id"] for row in fr_matched if row.get("new_user_default")), None)
        fr_default = fr_marked or (fr_choices[0] if fr_choices else "other")
        if fr_default not in fr_choices:
            fr_default = "other"
        out["first_run_choices"] = fr_choices
        out["first_run_default"] = fr_default
    return out


def _row_schedule_state(row: Mapping[str, Any], now: datetime) -> str:
    """Return 'upcoming' before starts_at, 'expired' at/after ends_at, or 'active'."""
    starts_dt = _stamp(row.get("starts_at")) if row.get("starts_at") is not None else None
    ends_dt = _stamp(row.get("ends_at")) if row.get("ends_at") is not None else None
    if starts_dt is not None and now < starts_dt:
        return "upcoming"
    if ends_dt is not None and now >= ends_dt:
        return "expired"
    return "active"


def promotion_view(
    payload: Mapping[str, Any],
    *,
    enabled: bool,
    source: str,
    locale: Optional[str] = None,
    now: Optional[datetime] = None,
) -> dict:
    """New-user choices exclude paused, non-promoted, upcoming, and expired providers.

    Expired dynamic providers remain in ``providers`` so already-configured users keep
    working, while their effective status becomes ``out_of_service`` so unconfigured
    users stop seeing them. Upcoming dynamic providers are omitted from ``providers``
    until ``starts_at``.
    """
    current_time = now if now is not None else datetime.now(timezone.utc)
    if current_time.tzinfo is None:
        current_time = current_time.replace(tzinfo=timezone.utc)
    rows = sorted(payload.get("sponsors") or [], key=lambda item: item["order"])
    dynamic_providers = [dp for dp in (payload.get("providers") or []) if isinstance(dp, Mapping) and isinstance(dp.get("id"), str)]
    dynamic_ids = {dp["id"] for dp in dynamic_providers}
    promoted = set(builtin_sponsor_hosts()) | dynamic_ids

    schedule_states = {row["id"]: _row_schedule_state(row, current_time) for row in rows}
    visible = [
        row for row in rows
        if row["status"] != "out_of_service"
        and row["id"] in promoted
        and schedule_states.get(row["id"]) == "active"
    ]
    effective_statuses = {
        row["id"]: ("out_of_service" if schedule_states.get(row["id"]) != "active" else row["status"])
        for row in rows
        if not (row["id"] in dynamic_ids and schedule_states.get(row["id"]) == "upcoming")
    }
    exposed_providers = [
        dp for dp in dynamic_providers
        if schedule_states.get(dp["id"]) != "upcoming"
    ]

    locale_key = normalize_locale(locale)
    active = _locale_slice(visible, locale_key)
    view: dict[str, Any] = {
        "source": source,
        "enabled": enabled,
        "choices": active["choices"],
        "default": active["default"],
        "statuses": effective_statuses,
        "notices": {
            row["id"]: row.get("notices") or {}
            for row in rows
            if row.get("notices") and schedule_states.get(row["id"]) != "upcoming"
        },
        "register_urls": active["register_urls"],
        "sequence": payload.get("sequence"),
    }
    if "first_run_choices" in active:
        view["first_run_choices"] = active["first_run_choices"]
        view["first_run_default"] = active["first_run_default"]
    if "pinned_top" in active:
        view["pinned_top"] = active["pinned_top"]
    if exposed_providers:
        view["providers"] = exposed_providers
    badges = {
        row["id"]: row["badge"]
        for row in rows
        if "badge" in row and schedule_states.get(row["id"]) == "active"
    }
    if badges:
        view["badges"] = badges
    if any(row.get("locales") is not None or row.get("register_urls") for row in rows):
        view["by_locale"] = {
            loc: _locale_slice(visible, loc)
            for loc in sorted(LOCALES)
        }
    return view
