"""Unified Dynamic ASR Catalog (bundled fallback + Ed25519-signed remote refresh).

Provides a single structured source of truth for:
1. Local ASR model weights (`faster-whisper`, plus forward-compatible `sherpa-onnx` / `mlx-audio` entries)
2. Cloud ASR provider routing metadata (`api88`, `openai`, `dashscope`, `glm`, `siliconflow`, etc.)
3. Hardware-aware default recommendation metadata (advisory only; never overwrites user settings)

Security & resilience contract:
- Mirrors `sponsor_promo` / `sponsor_promo_client`: canonical JSON + raw Ed25519 signature verification.
- Remote refresh is strictly fail-closed: offline, HTTP error, oversized body, bad JSON, invalid
  signature, expired document, app-version mismatch, or sequence rollback all preserve the last
  verified cache and fall back cleanly to the bundled `backend/presets/asr_catalog.json`.
- Cache persistence uses atomic temp-file + `os.replace()` with `.bak` recovery under `<data_dir>`.
"""
from __future__ import annotations

import base64
import ctypes
import json
import logging
import os
import platform
import re
import subprocess
import threading
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Mapping, Optional
from urllib.parse import urlparse

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

logger = logging.getLogger(__name__)

SCHEMA = "autoclip.asr-catalog/v1"
STATE_NAME = "asr-catalog-state.json"
BACKUP_NAME = "asr-catalog-state.bak"
_CLOCK_SKEW = timedelta(minutes=5)

SUPPORTED_ENGINES = frozenset({"faster-whisper", "sherpa-onnx", "mlx-audio"})
SUPPORTED_CLOUD_ADAPTERS = frozenset({"openai", "dashscope", "diarized"})
SUPPORTED_MIRROR_KEYS = frozenset({"huggingface", "hf-mirror", "modelscope"})
_MODEL_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
_PROVIDER_ID_RE = re.compile(r"^[a-z][a-z0-9_-]{1,31}$")
_REPO_ID_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_CLOUD_MODEL_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$")
_MAX_LOCAL_MODELS = 64
_MAX_CLOUD_PROVIDERS = 32
_MAX_PROVIDER_MODELS = 64
_MAX_TEXT_LEN = 200


@dataclass(frozen=True)
class AsrCatalogConfig:
    enabled: bool
    url: str
    public_key: str
    min_sequence: int = 1
    max_bytes: int = 131072
    timeout_seconds: float = 3.0
    refresh_seconds: float = 21600.0
    fallback_urls: tuple[str, ...] = ()


@dataclass(frozen=True)
class CatalogDecision:
    ok: bool
    reason: str
    payload: Optional[dict[str, Any]] = None


@dataclass(frozen=True)
class HardwareProfile:
    system: str
    machine: str
    ram_gb: Optional[float]
    is_apple_silicon: bool


def canonical_bytes(payload: Mapping[str, Any]) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _https_url(url: str) -> bool:
    try:
        parsed = urlparse(url)
        port = parsed.port
    except ValueError:
        return False
    return parsed.scheme == "https" and not parsed.username and bool(parsed.hostname) and port in (None, 443)


def _public_key_valid(value: str) -> bool:
    if not isinstance(value, str) or not value or "PRIVATE" in value:
        return False
    try:
        raw = base64.b64decode(value.strip(), validate=True)
    except Exception:  # noqa: BLE001
        return False
    return len(raw) == 32


def verify_signature(payload: Mapping[str, Any], signature: str, public_key: str) -> bool:
    if not isinstance(signature, str) or not isinstance(public_key, str):
        return False
    try:
        raw_key = base64.b64decode(public_key.strip(), validate=True)
        raw_sig = base64.b64decode(signature.strip(), validate=True)
        if len(raw_key) != 32 or len(raw_sig) != 64 or "PRIVATE" in public_key:
            return False
        Ed25519PublicKey.from_public_bytes(raw_key).verify(raw_sig, canonical_bytes(payload))
        return True
    except (InvalidSignature, ValueError):
        return False


def _parse_version(value: Any) -> Optional[tuple[int, int, int]]:
    if not isinstance(value, str):
        return None
    text = value.strip().lstrip("vV").split("-", 1)[0]
    parts = text.split(".")
    if len(parts) != 3:
        return None
    try:
        return (int(parts[0]), int(parts[1]), int(parts[2]))
    except ValueError:
        return None


def _parse_stamp(value: Any) -> Optional[datetime]:
    if not isinstance(value, str) or len(value) != 20 or not value.endswith("Z"):
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _clean_text(value: Any, *, default: str = "", max_len: int = _MAX_TEXT_LEN) -> Optional[str]:
    if value is None:
        return default
    if not isinstance(value, str):
        return None
    text = value.strip()
    if len(text) > max_len or any(ord(ch) < 32 for ch in text):
        return None
    return text


def _validate_local_model(raw: Any) -> Optional[dict[str, Any]]:
    if not isinstance(raw, dict):
        return None
    engine = raw.get("engine")
    model_id = raw.get("model_id")
    repo_id = raw.get("repo_id")
    if engine not in SUPPORTED_ENGINES:
        return None
    if not isinstance(model_id, str) or not _MODEL_ID_RE.match(model_id):
        return None
    if not isinstance(repo_id, str) or not _REPO_ID_RE.match(repo_id) or ".." in repo_id:
        return None

    size_bytes = raw.get("size_bytes")
    if type(size_bytes) is not int or size_bytes <= 0 or size_bytes > 50 * 1024 * 1024 * 1024:
        return None
    min_ram_gb = raw.get("min_ram_gb", 2)
    if not isinstance(min_ram_gb, (int, float)) or isinstance(min_ram_gb, bool) or min_ram_gb < 1 or min_ram_gb > 512:
        return None
    supports_word_ts = raw.get("supports_word_timestamps")
    if not isinstance(supports_word_ts, bool):
        return None

    raw_langs = raw.get("languages")
    if not isinstance(raw_langs, list) or not raw_langs or len(raw_langs) > 128:
        return None
    languages: list[str] = []
    for lang in raw_langs:
        cleaned = _clean_text(lang, max_len=32)
        if not cleaned:
            return None
        languages.append(cleaned)

    mirrors: dict[str, str] = {}
    raw_mirrors = raw.get("mirrors")
    if raw_mirrors is not None:
        if not isinstance(raw_mirrors, dict):
            return None
        for source, mirror_repo in raw_mirrors.items():
            if source not in SUPPORTED_MIRROR_KEYS:
                return None
            if not isinstance(mirror_repo, str) or not _REPO_ID_RE.match(mirror_repo) or ".." in mirror_repo:
                return None
            mirrors[source] = mirror_repo
    mirrors.setdefault("huggingface", repo_id)
    mirrors.setdefault("hf-mirror", repo_id)
    mirrors.setdefault("modelscope", repo_id)

    size_label = _clean_text(raw.get("size"), default=f"~{max(1, round(size_bytes / (1024 * 1024)))} MB", max_len=32)
    tier = _clean_text(raw.get("tier"), default="balanced", max_len=32)
    accuracy = _clean_text(raw.get("accuracy"), default="中等", max_len=32)
    speed = _clean_text(raw.get("speed"), default="中等", max_len=32)
    description = _clean_text(raw.get("description"), default="", max_len=_MAX_TEXT_LEN)
    if None in (size_label, tier, accuracy, speed, description):
        return None

    deprecated = raw.get("deprecated", False)
    if not isinstance(deprecated, bool):
        return None

    return {
        "engine": engine,
        "model_id": model_id,
        "repo_id": repo_id,
        "mirrors": mirrors,
        "size": size_label,
        "size_bytes": size_bytes,
        "min_ram_gb": float(min_ram_gb),
        "languages": languages,
        "supports_word_timestamps": supports_word_ts,
        "tier": tier,
        "accuracy": accuracy,
        "speed": speed,
        "description": description,
        "deprecated": deprecated,
    }


def _validate_cloud_provider(provider_id: Any, raw: Any) -> Optional[dict[str, Any]]:
    if not isinstance(provider_id, str) or not _PROVIDER_ID_RE.match(provider_id):
        return None
    if not isinstance(raw, dict):
        return None
    raw_models = raw.get("models")
    if not isinstance(raw_models, list) or len(raw_models) > _MAX_PROVIDER_MODELS:
        return None
    models: list[str] = []
    for item in raw_models:
        if not isinstance(item, str) or not _CLOUD_MODEL_ID_RE.match(item):
            return None
        if item not in models:
            models.append(item)

    raw_sync = raw.get("sync_models", [])
    if not isinstance(raw_sync, list) or len(raw_sync) > _MAX_PROVIDER_MODELS:
        return None
    sync_models: list[str] = []
    for item in raw_sync:
        if not isinstance(item, str) or not _CLOUD_MODEL_ID_RE.match(item):
            return None
        if item not in sync_models:
            sync_models.append(item)

    raw_unsupported = raw.get("unsupported_models", [])
    if not isinstance(raw_unsupported, list) or len(raw_unsupported) > _MAX_PROVIDER_MODELS:
        return None
    unsupported_models: list[str] = []
    for item in raw_unsupported:
        if not isinstance(item, str) or not _CLOUD_MODEL_ID_RE.match(item):
            return None
        if item not in unsupported_models:
            unsupported_models.append(item)

    default_adapter = raw.get("adapter")
    if default_adapter is not None and default_adapter not in SUPPORTED_CLOUD_ADAPTERS:
        return None

    adapters: dict[str, str] = {}
    raw_adapters = raw.get("adapters", {})
    if not isinstance(raw_adapters, dict) or len(raw_adapters) > _MAX_PROVIDER_MODELS:
        return None
    for model_name, adapter_name in raw_adapters.items():
        if not isinstance(model_name, str) or not _CLOUD_MODEL_ID_RE.match(model_name):
            return None
        if adapter_name not in SUPPORTED_CLOUD_ADAPTERS:
            return None
        adapters[model_name] = adapter_name

    supports_word_ts = raw.get("supports_word_timestamps", bool(default_adapter or adapters))
    if not isinstance(supports_word_ts, bool):
        return None

    return {
        "models": models,
        "sync_models": sync_models,
        "unsupported_models": unsupported_models,
        "adapter": default_adapter,
        "adapters": adapters,
        "supports_word_timestamps": supports_word_ts,
    }


def validate_payload(
    payload: Any,
    *,
    app_version: str = "",
    now: Optional[datetime] = None,
    min_sequence: int = 1,
    require_timestamps: bool = True,
) -> CatalogDecision:
    if not isinstance(payload, dict):
        return CatalogDecision(False, "payload_not_object")
    if payload.get("schema") != SCHEMA:
        return CatalogDecision(False, "invalid_schema")
    seq = payload.get("sequence")
    if type(seq) is not int or seq < max(1, min_sequence):
        return CatalogDecision(False, "invalid_sequence")

    if require_timestamps:
        current = now or datetime.now(timezone.utc)
        issued = _parse_stamp(payload.get("issued_at"))
        expires = _parse_stamp(payload.get("expires_at"))
        if issued is None or expires is None:
            return CatalogDecision(False, "invalid_timestamps")
        if expires <= issued:
            return CatalogDecision(False, "invalid_time_window")
        if issued > current + _CLOCK_SKEW:
            return CatalogDecision(False, "issued_in_future")
        if expires < current - _CLOCK_SKEW:
            return CatalogDecision(False, "expired")

    if app_version:
        cur_ver = _parse_version(app_version)
        if cur_ver is not None:
            min_app = payload.get("min_app")
            if min_app is not None:
                parsed_min = _parse_version(min_app)
                if parsed_min is None:
                    return CatalogDecision(False, "invalid_min_app")
                if cur_ver < parsed_min:
                    return CatalogDecision(False, "app_below_min")
            max_app = payload.get("max_app")
            if max_app is not None:
                parsed_max = _parse_version(max_app)
                if parsed_max is None:
                    return CatalogDecision(False, "invalid_max_app")
                if cur_ver > parsed_max:
                    return CatalogDecision(False, "app_above_max")

    raw_local = payload.get("local_models", [])
    if not isinstance(raw_local, list) or len(raw_local) > _MAX_LOCAL_MODELS:
        return CatalogDecision(False, "invalid_local_models")
    local_models: list[dict[str, Any]] = []
    seen_local: set[tuple[str, str]] = set()
    for entry in raw_local:
        cleaned = _validate_local_model(entry)
        if cleaned is None:
            return CatalogDecision(False, "invalid_local_model_entry")
        key = (cleaned["engine"], cleaned["model_id"])
        if key in seen_local:
            return CatalogDecision(False, "duplicate_local_model")
        seen_local.add(key)
        local_models.append(cleaned)

    raw_cloud = payload.get("cloud_providers", {})
    if not isinstance(raw_cloud, dict) or len(raw_cloud) > _MAX_CLOUD_PROVIDERS:
        return CatalogDecision(False, "invalid_cloud_providers")
    cloud_providers: dict[str, dict[str, Any]] = {}
    for pid, pspec in raw_cloud.items():
        cleaned_provider = _validate_cloud_provider(pid, pspec)
        if cleaned_provider is None:
            return CatalogDecision(False, "invalid_cloud_provider_entry")
        cloud_providers[pid] = cleaned_provider

    return CatalogDecision(
        True,
        "ok",
        {
            "schema": SCHEMA,
            "sequence": seq,
            "issued_at": payload.get("issued_at"),
            "expires_at": payload.get("expires_at"),
            "local_models": local_models,
            "cloud_providers": cloud_providers,
        },
    )


def verify_signed_document(
    document: Any,
    *,
    public_key: str,
    app_version: str = "",
    now: Optional[datetime] = None,
    min_sequence: int = 1,
) -> CatalogDecision:
    if not isinstance(document, dict):
        return CatalogDecision(False, "document_not_object")
    payload = document.get("payload")
    signature = document.get("signature")
    if not isinstance(payload, dict) or not isinstance(signature, str):
        return CatalogDecision(False, "missing_envelope")
    if not verify_signature(payload, signature, public_key):
        return CatalogDecision(False, "invalid_signature")
    return validate_payload(
        payload,
        app_version=app_version,
        now=now,
        min_sequence=min_sequence,
        require_timestamps=True,
    )


def load_bundled_catalog() -> dict[str, Any]:
    from importlib.resources import files

    raw = json.loads(files("backend.presets").joinpath("asr_catalog.json").read_text(encoding="utf-8"))
    decision = validate_payload(raw, require_timestamps=False)
    if not decision.ok or decision.payload is None:
        raise RuntimeError(f"Bundled asr_catalog.json is invalid: {decision.reason}")
    return decision.payload


def parse_config(raw: Any) -> AsrCatalogConfig:
    if not isinstance(raw, dict):
        return AsrCatalogConfig(False, "", "")
    enabled = raw.get("enabled") is True
    url = raw.get("url") if isinstance(raw.get("url"), str) else ""
    key = raw.get("public_key") if isinstance(raw.get("public_key"), str) else ""
    if not enabled or not _https_url(url) or not _public_key_valid(key):
        return AsrCatalogConfig(False, "", "")
    fallback_urls: list[str] = []
    if isinstance(raw.get("fallback_urls"), list):
        for item in raw["fallback_urls"]:
            if isinstance(item, str):
                cleaned = item.strip()
                if cleaned and cleaned != url and cleaned not in fallback_urls and _https_url(cleaned):
                    fallback_urls.append(cleaned)
                    if len(fallback_urls) >= 4:
                        break
    return AsrCatalogConfig(
        enabled=True,
        url=url.strip(),
        public_key=key.strip(),
        min_sequence=raw.get("min_sequence") if type(raw.get("min_sequence")) is int and raw["min_sequence"] >= 1 else 1,
        max_bytes=raw.get("max_bytes") if type(raw.get("max_bytes")) is int and 1024 <= raw["max_bytes"] <= 262144 else 131072,
        timeout_seconds=float(raw["timeout_seconds"]) if isinstance(raw.get("timeout_seconds"), (int, float)) and 0 < float(raw["timeout_seconds"]) <= 10 else 3.0,
        refresh_seconds=float(raw["refresh_seconds"]) if isinstance(raw.get("refresh_seconds"), (int, float)) and float(raw["refresh_seconds"]) >= 60 else 21600.0,
        fallback_urls=tuple(fallback_urls),
    )


def load_packaged_config() -> AsrCatalogConfig:
    from importlib.resources import files

    try:
        raw = json.loads(files("backend.presets").joinpath("asr_catalog_config.json").read_text(encoding="utf-8"))
        return parse_config(raw)
    except Exception:  # noqa: BLE001
        return AsrCatalogConfig(False, "", "")


def merge_catalogs(bundled: Mapping[str, Any], remote: Optional[Mapping[str, Any]]) -> dict[str, Any]:
    """Merge a verified remote catalog onto bundled defaults without losing bundled safety."""
    if not remote:
        return {
            "source": "bundled",
            "sequence": int(bundled.get("sequence", 1)),
            "local_models": [dict(item) for item in bundled.get("local_models", [])],
            "cloud_providers": {pid: dict(spec) for pid, spec in bundled.get("cloud_providers", {}).items()},
        }

    merged_local_by_key: dict[tuple[str, str], dict[str, Any]] = {}
    order: list[tuple[str, str]] = []
    for item in bundled.get("local_models", []):
        key = (item["engine"], item["model_id"])
        merged_local_by_key[key] = dict(item)
        order.append(key)

    for item in remote.get("local_models", []):
        key = (item["engine"], item["model_id"])
        if item.get("deprecated"):
            merged_local_by_key.pop(key, None)
            continue
        if key not in merged_local_by_key:
            order.append(key)
        merged_local_by_key[key] = dict(item)

    merged_local = [merged_local_by_key[k] for k in order if k in merged_local_by_key]

    merged_cloud: dict[str, dict[str, Any]] = {
        pid: {
            "models": list(spec.get("models", [])),
            "sync_models": list(spec.get("sync_models", [])),
            "unsupported_models": list(spec.get("unsupported_models", [])),
            "adapter": spec.get("adapter"),
            "adapters": dict(spec.get("adapters", {})),
            "supports_word_timestamps": bool(spec.get("supports_word_timestamps", False)),
        }
        for pid, spec in bundled.get("cloud_providers", {}).items()
    }
    for pid, spec in remote.get("cloud_providers", {}).items():
        if pid not in merged_cloud:
            merged_cloud[pid] = {
                "models": list(spec.get("models", [])),
                "sync_models": list(spec.get("sync_models", [])),
                "unsupported_models": list(spec.get("unsupported_models", [])),
                "adapter": spec.get("adapter"),
                "adapters": dict(spec.get("adapters", {})),
                "supports_word_timestamps": bool(spec.get("supports_word_timestamps", False)),
            }
            continue
        cur = merged_cloud[pid]
        for model_name in spec.get("models", []):
            if model_name not in cur["models"]:
                cur["models"].append(model_name)
        for model_name in spec.get("sync_models", []):
            if model_name not in cur["sync_models"]:
                cur["sync_models"].append(model_name)
        for model_name in spec.get("unsupported_models", []):
            if model_name not in cur["unsupported_models"]:
                cur["unsupported_models"].append(model_name)
        if spec.get("adapter") is not None:
            cur["adapter"] = spec["adapter"]
        cur["adapters"].update(spec.get("adapters", {}))
        if spec.get("supports_word_timestamps"):
            cur["supports_word_timestamps"] = True

    return {
        "source": "remote",
        "sequence": int(remote.get("sequence", bundled.get("sequence", 1))),
        "local_models": merged_local,
        "cloud_providers": merged_cloud,
    }


def _detect_total_ram_gb() -> Optional[float]:
    try:
        if hasattr(os, "sysconf") and "SC_PHYS_PAGES" in os.sysconf_names and "SC_PAGE_SIZE" in os.sysconf_names:
            pages = int(os.sysconf("SC_PHYS_PAGES"))
            page_size = int(os.sysconf("SC_PAGE_SIZE"))
            if pages > 0 and page_size > 0:
                return round((pages * page_size) / (1024 ** 3), 2)
    except Exception:  # noqa: BLE001
        pass

    sys_name = platform.system()
    if sys_name == "Darwin":
        try:
            out = subprocess.run(
                ["sysctl", "-n", "hw.memsize"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=1.5,
                check=False,
            )
            if out.returncode == 0 and out.stdout.strip().isdigit():
                return round(int(out.stdout.strip()) / (1024 ** 3), 2)
        except Exception:  # noqa: BLE001
            pass
    elif sys_name == "Windows":
        try:
            class _MemoryStatusEx(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            stat = _MemoryStatusEx()
            stat.dwLength = ctypes.sizeof(_MemoryStatusEx)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
                return round(stat.ullTotalPhys / (1024 ** 3), 2)
        except Exception:  # noqa: BLE001
            pass
    return None


def detect_hardware_profile() -> HardwareProfile:
    sys_name = platform.system()
    machine = (platform.machine() or "").lower()
    is_apple_silicon = sys_name == "Darwin" and machine in {"arm64", "aarch64"}
    return HardwareProfile(
        system=sys_name,
        machine=machine,
        ram_gb=_detect_total_ram_gb(),
        is_apple_silicon=is_apple_silicon,
    )


def recommend_local_whisper_model(
    hardware: Optional[HardwareProfile] = None,
    available_models: Optional[Mapping[str, Any]] = None,
) -> str:
    """Advisory hardware-aware recommendation; never overwrites an existing user selection."""
    hw = hardware or detect_hardware_profile()
    ram = hw.ram_gb
    if ram is not None and ram >= 15.5:
        preferred = "large-v3-turbo"
    elif (hw.is_apple_silicon and (ram is None or ram >= 7.5)) or (ram is not None and ram >= 7.5):
        preferred = "small"
    else:
        preferred = "base"

    if available_models is not None and preferred not in available_models:
        for fallback in ("small", "base", "tiny"):
            if fallback in available_models:
                return fallback
        return next(iter(available_models), "base")
    return preferred


def _default_http_get(url: str, timeout: float, max_bytes: int) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "AutoClip-ASR-Catalog/1"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = resp.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise ValueError("asr_catalog_response_too_large")
    return data


def _atomic_write_json(path: Path, backup: Path, data: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_file():
        try:
            backup.write_bytes(path.read_bytes())
        except OSError:
            pass
    tmp = path.with_suffix(".json.tmp")
    encoded = json.dumps(data, ensure_ascii=False, indent=2)
    tmp.write_text(encoded, encoding="utf-8")
    os.replace(tmp, path)


class AsrCatalogClient:
    def __init__(
        self,
        config: AsrCatalogConfig,
        *,
        data_dir: Path,
        app_version: str,
        http_get: Optional[Callable[[str, float, int], bytes]] = None,
        now: Optional[Callable[[], datetime]] = None,
        bundled: Optional[dict[str, Any]] = None,
    ):
        self.config = config
        self.data_dir = data_dir
        self.app_version = app_version
        self._http_get = http_get or _default_http_get
        self._now = now or (lambda: datetime.now(timezone.utc))
        self._bundled = bundled if bundled is not None else load_bundled_catalog()
        self._lock = threading.Lock()
        self._inflight = False
        self._last_attempt: Optional[datetime] = None
        self._remote_payload: Optional[dict[str, Any]] = None
        self._last_error: Optional[str] = None
        self._load_cached_state()

    @property
    def state_path(self) -> Path:
        return self.data_dir / STATE_NAME

    @property
    def backup_path(self) -> Path:
        return self.data_dir / BACKUP_NAME

    def _load_cached_state(self) -> None:
        if not self.config.public_key:
            return
        for candidate in (self.state_path, self.backup_path):
            if not candidate.is_file():
                continue
            try:
                doc = json.loads(candidate.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            decision = verify_signed_document(
                doc,
                public_key=self.config.public_key,
                app_version=self.app_version,
                now=self._now(),
                min_sequence=self.config.min_sequence,
            )
            if decision.ok and decision.payload is not None:
                self._remote_payload = decision.payload
                return

    def active_catalog(self, *, trigger_refresh: bool = False) -> dict[str, Any]:
        if trigger_refresh:
            self.refresh_async()
        with self._lock:
            remote = self._remote_payload
        return merge_catalogs(self._bundled, remote)

    def _remote_disabled(self) -> bool:
        if not self.config.enabled:
            return True
        flag = (os.environ.get("AUTOCLIP_ASR_CATALOG_DISABLE_REMOTE") or "").strip().lower()
        return flag in {"1", "true", "yes", "on"}

    def refresh_async(self) -> bool:
        if self._remote_disabled():
            return False
        now = self._now()
        with self._lock:
            if self._inflight:
                return False
            if self._last_attempt is not None and (now - self._last_attempt).total_seconds() < self.config.refresh_seconds:
                return False
            self._inflight = True
            self._last_attempt = now

        def _worker() -> None:
            try:
                self.refresh_now()
            finally:
                with self._lock:
                    self._inflight = False

        threading.Thread(target=_worker, name="asr-catalog-refresh", daemon=True).start()
        return True

    def refresh_now(self) -> CatalogDecision:
        if self._remote_disabled():
            return CatalogDecision(False, "remote_disabled")
        urls = [self.config.url, *self.config.fallback_urls]
        last_reason = "fetch_failed"
        current_seq = max(
            self.config.min_sequence,
            int((self._remote_payload or {}).get("sequence", 0)),
        )
        for url in urls:
            try:
                raw_bytes = self._http_get(url, self.config.timeout_seconds, self.config.max_bytes)
                if len(raw_bytes) > self.config.max_bytes:
                    last_reason = "response_too_large"
                    continue
                doc = json.loads(raw_bytes.decode("utf-8"))
            except Exception as exc:  # noqa: BLE001
                last_reason = f"fetch_error:{type(exc).__name__}"
                continue

            decision = verify_signed_document(
                doc,
                public_key=self.config.public_key,
                app_version=self.app_version,
                now=self._now(),
                min_sequence=current_seq,
            )
            if not decision.ok or decision.payload is None:
                last_reason = decision.reason
                logger.warning("Remote ASR catalog from %s rejected: %s", url, decision.reason)
                continue

            try:
                _atomic_write_json(self.state_path, self.backup_path, doc)
            except OSError as exc:
                logger.warning("Failed to persist verified ASR catalog cache: %s", exc)
            with self._lock:
                self._remote_payload = decision.payload
                self._last_error = None
            return decision

        with self._lock:
            self._last_error = last_reason
        return CatalogDecision(False, last_reason)


_client_lock = threading.Lock()
_client: Optional[AsrCatalogClient] = None


def _default_data_dir() -> Path:
    try:
        from backend.core.path_utils import get_data_directory

        return Path(get_data_directory())
    except Exception:  # noqa: BLE001
        return Path(os.environ.get("AUTOCLIP_DATA_DIR") or (Path.home() / ".autoclip"))


def _default_app_version() -> str:
    try:
        from backend import __version__

        return str(__version__)
    except Exception:  # noqa: BLE001
        return "0.0.0"


def get_asr_catalog_client() -> AsrCatalogClient:
    global _client
    with _client_lock:
        if _client is None:
            _client = AsrCatalogClient(
                load_packaged_config(),
                data_dir=_default_data_dir(),
                app_version=_default_app_version(),
            )
        return _client


def reset_asr_catalog_client() -> None:
    global _client
    with _client_lock:
        _client = None


def get_active_catalog(*, trigger_refresh: bool = False) -> dict[str, Any]:
    return get_asr_catalog_client().active_catalog(trigger_refresh=trigger_refresh)


def get_local_whisper_models(*, trigger_refresh: bool = False) -> dict[str, dict[str, Any]]:
    """Return faster-whisper local models keyed by `model_id` for WhisperModelManager."""
    catalog = get_active_catalog(trigger_refresh=trigger_refresh)
    result: dict[str, dict[str, Any]] = {}
    for entry in catalog.get("local_models", []):
        if entry.get("engine") != "faster-whisper":
            continue
        model_id = entry["model_id"]
        result[model_id] = dict(entry)
    return result


def valid_whisper_model_names() -> set[str]:
    """All valid faster-whisper model names (including legacy aliases `large` and `turbo`)."""
    names = set(get_local_whisper_models().keys())
    names.update({"large", "turbo"})
    return names
