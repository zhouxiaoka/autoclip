"""Validated, atomic per-window LLM result cache.

Only hashes of provider/route/prompt/source identity are persisted. Cache
payloads contain the normalized model result, never the outbound prompt,
subtitle window, API key, request headers, or host filesystem path.
"""
from __future__ import annotations

import hashlib
import inspect
import json
import logging
import os
import time
import uuid
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

SCHEMA_VERSION = 1
CACHE_DIR_NAME = "analysis_shards"
GENERATION_FILE = ".analysis_shards_generation"
MAX_CACHE_BYTES = 16 * 1024 * 1024
_FRESH_BYPASS_ROOTS: set[str] = set()
_FORBIDDEN_KEY_FIELDS = frozenset({
    "api_key",
    "authorization",
    "cookie",
    "headers",
    "http_headers",
    "_http_headers_text",
    "base_url",
    "source_text",
    "raw_prompt",
    "raw_source",
    "source_path",
    "video_path",
})


def canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)


def digest(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def source_fingerprint(value: Any) -> str:
    return digest(value)


def route_identity(route: Any = None) -> dict[str, str]:
    """Public provider/model identity plus an endpoint digest, never the endpoint."""
    try:
        if route is not None:
            info = getattr(route, "info", None)
            settings = getattr(route, "settings", None)
            info = info if isinstance(info, Mapping) else {}
            settings = settings if isinstance(settings, Mapping) else {}
            endpoint = str(
                info.get("base_url")
                or settings.get("openai_base_url")
                or settings.get("dashscope_base_url")
                or ""
            )
            return {
                "provider": str(
                    info.get("provider")
                    or settings.get("connection_provider")
                    or settings.get("llm_provider_preset")
                    or settings.get("llm_provider")
                    or "other"
                ),
                "model": str(info.get("model") or settings.get("model_name") or ""),
                "endpoint_hash": digest(endpoint.rstrip("/")) if endpoint else "",
            }
        from backend.core.llm_manager import get_llm_manager

        manager = get_llm_manager()
        info = manager.get_current_provider_info() or {}
        settings = manager.settings if isinstance(manager.settings, Mapping) else {}
        endpoint = str(
            info.get("base_url")
            or settings.get("openai_base_url")
            or settings.get("dashscope_base_url")
            or ""
        )
        return {
            "provider": str(info.get("provider") or settings.get("llm_provider") or "other"),
            "model": str(info.get("model") or settings.get("model_name") or ""),
            "endpoint_hash": digest(endpoint.rstrip("/")) if endpoint else "",
        }
    except Exception:  # noqa: BLE001 - caching remains usable with a conservative identity
        return {"provider": "other", "model": "", "endpoint_hash": ""}


def pin_call_route(call: Callable[[str, Any], Any]) -> tuple[Callable[[str, Any], Any], dict[str, str]]:
    """Freeze the LLM manager route and use that same route for cache identity and calls."""
    client = getattr(call, "__self__", None)
    manager = getattr(client, "llm_manager", None)
    if manager is None and callable(getattr(client, "_snapshot_call_route", None)):
        manager = client
    if manager is None:
        try:
            from backend.core.llm_manager import get_llm_manager

            manager = get_llm_manager()
        except Exception:  # noqa: BLE001 - custom callables keep their original route
            manager = None
    snapshot = getattr(manager, "_snapshot_call_route", None)
    try:
        signature = inspect.signature(call)
        accepts_route = "_route" in signature.parameters or any(
            parameter.kind is inspect.Parameter.VAR_KEYWORD
            for parameter in signature.parameters.values()
        )
    except (TypeError, ValueError):
        accepts_route = False
    if callable(snapshot) and accepts_route:
        try:
            route = snapshot()
            return (
                lambda prompt, payload: call(prompt, payload, _route=route),
                route_identity(route),
            )
        except Exception:  # noqa: BLE001 - custom callables keep their original route
            pass
    return call, route_identity()


def make_key(
    *,
    engine: str,
    engine_version: int,
    source: Any,
    prompt: str,
    payload: Any,
    window: Mapping[str, Any],
    route: Mapping[str, Any] | None = None,
    generation: int | None = None,
) -> dict[str, Any]:
    route_value = dict(route or route_identity())
    key = {
        "schema_version": SCHEMA_VERSION,
        "engine": str(engine),
        "engine_version": int(engine_version),
        "source_hash": source_fingerprint(source),
        "provider": str(route_value.get("provider") or "other"),
        "model": str(route_value.get("model") or ""),
        "endpoint_hash": str(route_value.get("endpoint_hash") or ""),
        "prompt_hash": digest(str(prompt or "")),
        "payload_hash": digest(payload),
        "window": {str(k): value for k, value in window.items()},
    }
    if generation is not None:
        key["generation"] = max(0, int(generation))
    return key


def cache_path(metadata_dir: Path, key: Mapping[str, Any]) -> Path:
    key_hash = digest(key)
    engine = str(key.get("engine") or "unknown").replace(os.sep, "_").replace("/", "_")
    version = int(key.get("engine_version") or 1)
    captured = key.get("generation")
    generation = int(captured) if isinstance(captured, int) else _read_generation(Path(metadata_dir))
    generation = 0 if generation is None else generation
    return (
        Path(metadata_dir)
        / CACHE_DIR_NAME
        / f"generation-{generation}"
        / f"v{SCHEMA_VERSION}"
        / engine
        / f"engine-v{version}"
        / key_hash[:2]
        / f"{key_hash}.json"
    )


def _generation_path(metadata_dir: Path) -> Path:
    return Path(metadata_dir) / GENERATION_FILE


def _read_generation(metadata_dir: Path) -> int | None:
    try:
        return max(0, int(_generation_path(metadata_dir).read_text(encoding="utf-8").strip()))
    except FileNotFoundError:
        return 0
    except (OSError, ValueError, TypeError):
        # An existing but unreadable/corrupt marker disables reuse. Falling back
        # to generation 0 here could resurrect shards from a previous fresh run.
        return None


def generation(metadata_dir: Path) -> int | None:
    """Return the generation captured by callers before starting a model request."""
    return _read_generation(Path(metadata_dir))


def _write_generation(metadata_dir: Path) -> int:
    target = _generation_path(metadata_dir)
    current = _read_generation(metadata_dir)
    if current is not None:
        generation = current + 1
    else:
        try:
            generations = [
                int(path.name.removeprefix("generation-"))
                for path in (metadata_dir / CACHE_DIR_NAME).glob("generation-*")
                if path.is_dir() and path.name.removeprefix("generation-").isdigit()
            ]
        except OSError:
            generations = [uuid.uuid4().int]
        generation = (max(generations) if generations else 0) + 1
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")
    fd: int | None = None
    try:
        fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            fd = None
            stream.write(str(generation))
            stream.flush()
            os.fsync(stream.fileno())
        _replace_with_retry(temp, target)
        return generation
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass


def _assert_cache_safe(key: Mapping[str, Any]) -> None:
    forbidden = _FORBIDDEN_KEY_FIELDS.intersection(str(name).lower() for name in key)
    if forbidden:
        raise ValueError("unsafe cache metadata field")


def load(
    metadata_dir: Path,
    key: Mapping[str, Any],
    *,
    validate: Callable[[Any], Any] | None = None,
) -> Any | None:
    _assert_cache_safe(key)
    if str(Path(metadata_dir).resolve()).casefold() in _FRESH_BYPASS_ROOTS:
        return None
    current_generation = _read_generation(Path(metadata_dir))
    if current_generation is None:
        return None
    key_generation = key.get("generation")
    if isinstance(key_generation, int) and key_generation != current_generation:
        return None
    target = cache_path(metadata_dir, key)
    try:
        if not target.is_file() or target.stat().st_size > MAX_CACHE_BYTES:
            return None
        envelope = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return None
    if not isinstance(envelope, dict) or envelope.get("key") != dict(key):
        return None
    if envelope.get("schema_version") != SCHEMA_VERSION:
        return None
    if envelope.get("generation") != current_generation:
        return None
    result = envelope.get("result")
    if validate is None:
        return result
    try:
        return validate(result)
    except Exception:  # noqa: BLE001 - corrupt or stale results become a cache miss
        return None


def _replace_with_retry(temp: Path, target: Path) -> None:
    delays = (0.0, 0.01, 0.025, 0.05, 0.1, 0.2, 0.35)
    last_error: PermissionError | None = None
    for delay in delays:
        if delay:
            time.sleep(delay)
        try:
            os.replace(temp, target)
            return
        except PermissionError as error:
            last_error = error
    if last_error is not None:
        raise last_error


def store(
    metadata_dir: Path,
    key: Mapping[str, Any],
    result: Any,
    *,
    validate: Callable[[Any], Any] | None = None,
) -> bool:
    """Validate the result, then durably publish it with temp + fsync + replace."""
    if validate is not None:
        try:
            result = validate(result)
        except Exception:  # noqa: BLE001 - invalid model output must never be published
            return False
    temp: Path | None = None
    fd: int | None = None
    try:
        _assert_cache_safe(key)
        generation = _read_generation(Path(metadata_dir))
        if generation is None:
            return False
        key_generation = key.get("generation")
        if isinstance(key_generation, int) and key_generation != generation:
            return False
        target = cache_path(metadata_dir, key)
        target.parent.mkdir(parents=True, exist_ok=True)
        envelope = {
            "schema_version": SCHEMA_VERSION,
            "generation": generation,
            "key": dict(key),
            "result": result,
        }
        payload = json.dumps(envelope, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        if len(payload.encode("utf-8")) > MAX_CACHE_BYTES:
            return False
        temp = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")
        fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            fd = None
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        _replace_with_retry(temp, target)
        return True
    except (OSError, ValueError, TypeError) as error:
        logger.warning("Shard cache write skipped: %s", type(error).__name__)
        return False
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
        if temp is not None:
            try:
                temp.unlink(missing_ok=True)
            except OSError:
                pass


def clear_analysis_shards(metadata_dir: Path) -> None:
    """Remove only ``metadata/analysis_shards``; sibling subtitle/stamp files stay."""
    metadata_dir = Path(metadata_dir)
    metadata_root = str(metadata_dir.resolve()).casefold()
    try:
        _write_generation(metadata_dir)
        _FRESH_BYPASS_ROOTS.discard(metadata_root)
    except (OSError, ValueError, TypeError):
        # If the generation marker cannot be written, force cache misses for
        # this process rather than reusing residue from the pre-fresh run.
        _FRESH_BYPASS_ROOTS.add(metadata_root)
    root = metadata_dir / CACHE_DIR_NAME
    if not root.exists():
        return
    for path in sorted(root.rglob("*"), key=lambda item: len(item.parts), reverse=True):
        try:
            if path.is_dir():
                path.rmdir()
            else:
                path.unlink(missing_ok=True)
        except PermissionError:
            time.sleep(0.02)
            try:
                path.unlink(missing_ok=True) if path.is_file() else path.rmdir()
            except OSError:
                pass
        except OSError:
            pass
    try:
        root.rmdir()
    except OSError:
        pass
