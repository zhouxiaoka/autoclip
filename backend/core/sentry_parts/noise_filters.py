"""Sentry event sanitization, noise filtering, and before_send scrubbing."""
from __future__ import annotations

import errno
import logging
import re
from typing import Optional

logger = logging.getLogger("backend.core.sentry_setup")

_LEGACY_BACKEND_RELEASE_MAX = (1, 5, 6)
_BACKEND_RELEASE_RE = re.compile(r"^autoclip-backend@(\d+)\.(\d+)\.(\d+)(?:[-+].*)?$")

_PROVIDER_ATTR_TAG_KEYS = frozenset({
    "http_status",
    "upstream_error_type",
    "provider",
    "base_url_host",
})

_PROACTOR_DISCONNECT_TYPES = frozenset({
    "ConnectionResetError",
    "ConnectionAbortedError",
    "BrokenPipeError",
})
_PROACTOR_DISCONNECT_WINERRORS = frozenset({6, 64, 109, 995, 10022, 10038, 10052, 10053, 10054, 10058})
_PROACTOR_MODULES = frozenset({"asyncio.proactor_events", "asyncio.windows_events"})
_PROACTOR_FILENAMES = frozenset({"proactor_events.py", "windows_events.py"})
_PROACTOR_ACCEPT_TEARDOWN_FUNCTIONS = frozenset({
    "accept_coro",
    "finish_accept",
    "_accept_connection",
    "_accept_connection2",
})
_PROACTOR_ACCEPT_TEARDOWN_TYPES = frozenset({
    "OSError",
    "ConnectionResetError",
    "ConnectionAbortedError",
    "BrokenPipeError",
    "PermissionError",
    "TimeoutError",
})
_SOCKETPAIR_NOISE_TYPES = frozenset({
    "ConnectionError",
    "ConnectionResetError",
    "ConnectionAbortedError",
    "ConnectionRefusedError",
    "BrokenPipeError",
})


def _sentry():
    from backend.core import sentry_setup

    return sentry_setup


def _import_monitoring_fields(event: dict, hint: Optional[dict]) -> tuple[Optional[str], Optional[list[str]]]:
    """缺字幕 / 缺密钥要单独归组。"""
    try:
        from backend.pipeline.import_errors import (
            fingerprint_for_import_kind,
            import_failure_kind_for_type,
            kind_of_exception,
        )
    except Exception:
        logger.debug("导入失败分类不可用", exc_info=True)
        return None, None

    kind = None
    if hint:
        exc_info = hint.get("exc_info")
        if isinstance(exc_info, tuple) and len(exc_info) >= 2 and isinstance(exc_info[1], BaseException):
            kind = kind_of_exception(exc_info[1])
    if not kind:
        values = (event.get("exception") or {}).get("values") or []
        if values and isinstance(values[-1], dict):
            kind = import_failure_kind_for_type(str(values[-1].get("type") or ""))
    if not kind:
        return None, None
    return kind, fingerprint_for_import_kind(kind)


def _frame_is_proactor(filename: object, module: object) -> bool:
    name = str(filename or "").replace("\\", "/").rsplit("/", 1)[-1]
    return str(module or "") in _PROACTOR_MODULES or name in _PROACTOR_FILENAMES


def _raised_value(event: dict) -> Optional[dict]:
    values = (event.get("exception") or {}).get("values") or []
    if values and isinstance(values[-1], dict):
        return values[-1]
    return None


def _frame_is_backend(filename: object, module: object) -> bool:
    if str(module or "").startswith("backend."):
        return True
    path = str(filename or "").replace("\\", "/")
    return path.startswith("backend/") or "/backend/" in f"/{path}"


def _event_frames(event: dict):
    value = _raised_value(event)
    if value is None:
        return
    for frame in (value.get("stacktrace") or {}).get("frames") or []:
        if isinstance(frame, dict):
            yield frame


def _event_has_proactor_frame(event: dict) -> bool:
    return any(
        _frame_is_proactor(frame.get("filename") or frame.get("abs_path"), frame.get("module"))
        for frame in _event_frames(event)
    )


def _event_has_backend_frame(event: dict) -> bool:
    return any(
        _frame_is_backend(frame.get("filename") or frame.get("abs_path"), frame.get("module"))
        for frame in _event_frames(event)
    )


def _traceback_has_proactor(exc: BaseException) -> bool:
    tb = exc.__traceback__
    while tb is not None:
        if _frame_is_proactor(tb.tb_frame.f_code.co_filename, ""):
            return True
        tb = tb.tb_next
    return False


def _traceback_has_backend(exc: BaseException) -> bool:
    tb = exc.__traceback__
    while tb is not None:
        if _frame_is_backend(tb.tb_frame.f_code.co_filename, ""):
            return True
        tb = tb.tb_next
    return False


def _event_has_proactor_accept_frame(event: dict) -> bool:
    return any(
        frame.get("function") in _PROACTOR_ACCEPT_TEARDOWN_FUNCTIONS
        and _frame_is_proactor(frame.get("filename") or frame.get("abs_path"), frame.get("module"))
        for frame in _event_frames(event)
    )


def _traceback_has_proactor_accept(exc: BaseException) -> bool:
    tb = exc.__traceback__
    while tb is not None:
        code = tb.tb_frame.f_code
        if code.co_name in _PROACTOR_ACCEPT_TEARDOWN_FUNCTIONS and _frame_is_proactor(code.co_filename, ""):
            return True
        tb = tb.tb_next
    return False


def _is_harmless_proactor_disconnect(event: dict, hint: Optional[dict]) -> bool:
    """Drop peer-disconnect and accept-teardown noise that never entered backend code."""
    exc = None
    info = (hint or {}).get("exc_info") if hint else None
    if isinstance(info, tuple) and len(info) >= 2 and isinstance(info[1], BaseException):
        exc = info[1]
    value = _raised_value(event)
    type_name = str(value.get("type")) if value else ""
    typed = type_name in _PROACTOR_DISCONNECT_TYPES or isinstance(
        exc, (ConnectionResetError, ConnectionAbortedError, BrokenPipeError)
    )
    winerror = getattr(exc, "winerror", None) if isinstance(exc, OSError) else None
    coded = isinstance(winerror, int) and winerror in _PROACTOR_DISCONNECT_WINERRORS
    accept_teardown = (type_name in _PROACTOR_ACCEPT_TEARDOWN_TYPES or isinstance(exc, OSError)) and (
        _event_has_proactor_accept_frame(event) or (exc is not None and _traceback_has_proactor_accept(exc))
    )
    if not typed and not coded and not accept_teardown:
        return False
    on_proactor = _event_has_proactor_frame(event) or (exc is not None and _traceback_has_proactor(exc))
    if not on_proactor:
        return False
    if _event_has_backend_frame(event) or (exc is not None and _traceback_has_backend(exc)):
        return False
    return True


def _is_harmless_windows_socketpair_noise(event: dict, hint: Optional[dict]) -> bool:
    """Drop stdlib-only socket._fallback_socketpair ConnectionError noise (PYTHON-FASTAPI-97)."""
    exc = None
    info = (hint or {}).get("exc_info") if hint else None
    if isinstance(info, tuple) and len(info) >= 2 and isinstance(info[1], BaseException):
        exc = info[1]
    value = _raised_value(event)
    type_name = str(value.get("type")) if value else ""
    if type_name not in _SOCKETPAIR_NOISE_TYPES and not isinstance(exc, ConnectionError):
        return False
    has_socketpair_frame = any(
        frame.get("function") == "_fallback_socketpair"
        and (
            str(frame.get("module") or "") == "socket"
            or str(frame.get("filename") or frame.get("abs_path") or "").replace("\\", "/").endswith("/socket.py")
            or str(frame.get("filename") or "") == "socket.py"
        )
        for frame in _event_frames(event)
    )
    if not has_socketpair_frame and exc is not None:
        tb = exc.__traceback__
        while tb is not None:
            code = tb.tb_frame.f_code
            fname = str(code.co_filename or "").replace("\\", "/")
            if code.co_name == "_fallback_socketpair" and (fname.endswith("/socket.py") or fname == "socket.py"):
                has_socketpair_frame = True
                break
            tb = tb.tb_next
    if not has_socketpair_frame:
        return False
    if _event_has_backend_frame(event) or (exc is not None and _traceback_has_backend(exc)):
        return False
    return True


def _is_legacy_backend_release(release: object) -> bool:
    """True for autoclip-backend@1.5.6 and earlier. Unparseable releases are kept."""
    if not isinstance(release, str):
        return False
    match = _BACKEND_RELEASE_RE.match(release.strip())
    if not match:
        return False
    version = (int(match.group(1)), int(match.group(2)), int(match.group(3)))
    return version <= _LEGACY_BACKEND_RELEASE_MAX


def _exception_type_name(event: dict, hint: Optional[dict]) -> str:
    info = (hint or {}).get("exc_info") if hint else None
    if isinstance(info, tuple) and len(info) >= 2 and isinstance(info[1], BaseException):
        return type(info[1]).__name__
    value = _raised_value(event)
    if value is not None:
        return str(value.get("type") or "")
    return ""


def _is_job_duration_exceeded(event: dict, hint: Optional[dict]) -> bool:
    """Wall-clock job cap: PostHog only, never Sentry."""
    return _exception_type_name(event, hint) == "JobDurationExceeded"


def _is_benign_non_crash(event: dict, hint: Optional[dict]) -> bool:
    """Drop benign user-initiated cancellations, expected <2GB disk guard, and reference-URL rejections."""
    exc_type = _exception_type_name(event, hint)
    if exc_type in {"ProjectDeleted", "JobStopped"}:
        return True
    info = (hint or {}).get("exc_info") if hint else None
    exc = info[1] if isinstance(info, tuple) and len(info) >= 2 and isinstance(info[1], BaseException) else None
    if exc_type == "OSError" or isinstance(exc, OSError):
        if exc is None or getattr(exc, "errno", None) == errno.ENOSPC:
            for frame in _event_frames(event):
                fn = frame.get("function")
                mod = str(frame.get("module") or "")
                fname = str(frame.get("filename") or frame.get("abs_path") or "").replace("\\", "/").rsplit("/", 1)[-1]
                if fn == "check_heavy_job_disk_space" and (
                    mod.endswith(".desktop_env_guard") or fname == "desktop_env_guard.py"
                ):
                    return True
            tb = exc.__traceback__ if exc is not None else None
            while tb is not None:
                code = tb.tb_frame.f_code
                fname = str(code.co_filename or "").replace("\\", "/").rsplit("/", 1)[-1]
                if code.co_name == "check_heavy_job_disk_space" and fname == "desktop_env_guard.py":
                    return True
                tb = tb.tb_next
    if exc_type == "UserFacingError":
        for frame in _event_frames(event):
            fn = frame.get("function")
            mod = str(frame.get("module") or "")
            fname = str(frame.get("filename") or frame.get("abs_path") or "").replace("\\", "/").rsplit("/", 1)[-1]
            if fn == "download_reference_url" and (mod.endswith(".cloner") or fname == "cloner.py"):
                return True
        tb = exc.__traceback__ if exc is not None else None
        while tb is not None:
            code = tb.tb_frame.f_code
            fname = str(code.co_filename or "").replace("\\", "/").rsplit("/", 1)[-1]
            if code.co_name == "download_reference_url" and fname == "cloner.py":
                return True
            tb = tb.tb_next
    return False


def _is_expected_studio_noise(event: dict, hint: Optional[dict]) -> bool:
    """Drop Vision/provider timeouts and truncations already recorded in PostHog."""
    s = _sentry()
    tags = event.get("tags") or {}
    if tags.get("error_code") not in s.EXPECTED_STUDIO_NOISE_CODES:
        return False
    if _exception_type_name(event, hint) == "VisionRequestError":
        return True
    return any(isinstance(tags.get(key), str) and tags.get(key) for key in _PROVIDER_ATTR_TAG_KEYS)


def _provider_expected(status: object, upstream: object) -> bool:
    """401/429/503 and the other provider answers belong in PostHog, not Sentry."""
    s = _sentry()
    if isinstance(status, bool):
        status = None
    if isinstance(status, str) and status.isdigit():
        status = int(status)
    if isinstance(status, int) and status in s.EXPECTED_PROVIDER_HTTP:
        return True
    return isinstance(upstream, str) and upstream in s.EXPECTED_PROVIDER_UPSTREAM


def _logging_provider_expected(event: dict, hint: Optional[dict]) -> bool:
    """Drop expected upstream `_LogSafeLLMError`s captured by LoggingIntegration without tags."""
    if not (event.get("logger") or (hint and hint.get("log_record"))):
        return False
    info = (hint or {}).get("exc_info") if hint else None
    if not (isinstance(info, tuple) and len(info) >= 2 and isinstance(info[1], BaseException)):
        return False
    exc = info[1]
    from backend.core.llm_telemetry import _LogSafeLLMError

    if not isinstance(exc, _LogSafeLLMError):
        return False
    snap = getattr(exc, "attribution", None)
    status = getattr(exc, "http_status", None) or getattr(exc, "status_code", None)
    if status is None and snap is not None:
        status = getattr(snap, "http_status", None)
    upstream = getattr(snap, "upstream_error_type", None) if snap is not None else None
    if not upstream:
        from backend.core.upstream_errors import classify_exception

        upstream = classify_exception(exc).error_type.value
    return _provider_expected(status, upstream)


def before_send(event: dict, hint: Optional[dict] = None) -> Optional[dict]:
    """Recheck consent for every event, including long-running worker processes."""
    s = _sentry()
    if not s.crash_reports_enabled():
        return None
    if _is_harmless_proactor_disconnect(event, hint):
        return None
    if _is_harmless_windows_socketpair_noise(event, hint):
        return None
    if _is_legacy_backend_release(event.get("release")):
        return None
    if _is_job_duration_exceeded(event, hint):
        return None
    if _is_benign_non_crash(event, hint):
        return None
    clean = {
        k: event[k]
        for k in ("event_id", "timestamp", "platform", "level", "release", "environment", "sdk")
        if k in event
    }
    values = []
    for value in event.get("exception", {}).get("values", []):
        frames = []
        for frame in value.get("stacktrace", {}).get("frames", []):
            safe = {k: frame[k] for k in ("function", "module", "lineno", "colno", "in_app") if k in frame}
            if frame.get("filename"):
                safe["filename"] = frame["filename"].replace("\\", "/").rsplit("/", 1)[-1]
            frames.append(safe)
        values.append(
            {
                "type": value.get("type", "Error"),
                "value": "[message omitted for privacy]",
                "stacktrace": {"frames": frames},
            }
        )
    if not values:
        return None
    tags_preview = event.get("tags") or {}
    if tags_preview.get("error_code") in s.POSTHOG_ONLY_STUDIO_ERROR_CODES:
        return None
    if tags_preview.get("error_code") == "validation":
        from backend.core.failure_codes import UserFacingError

        exc_info = (hint or {}).get("exc_info") if isinstance(hint, dict) else None
        raised_val = exc_info[1] if isinstance(exc_info, tuple) and len(exc_info) >= 2 else None
        if isinstance(raised_val, UserFacingError) or all(
            v.get("type") == "UserFacingError" for v in values
        ):
            return None
    if tags_preview.get("error_code") == "disk" and tags_preview.get("phase") == "render":
        return None
    if tags_preview.get("error_code") in s.UNREPORTED_STUDIO_ERROR_CODES:
        if not (tags_preview.get("crash_recovery") == "true" and tags_preview.get("restart_reason") == "crash"):
            return None
    incoming = event.get("tags") or {}
    if _provider_expected(incoming.get("http_status"), incoming.get("upstream_error_type")):
        return None
    if _logging_provider_expected(event, hint):
        return None
    if _is_expected_studio_noise(event, hint):
        return None
    clean["exception"] = {"values": values}
    kind, fingerprint = _import_monitoring_fields(event, hint)
    if kind in s.UNREPORTED_IMPORT_FAILURE_KINDS:
        return None
    tags = event.get("tags") or {}
    from backend.core.llm_telemetry import (
        ASR_PROVIDERS,
        FAILURE_STAGES,
        MODEL_PATTERN,
        TELEMETRY_PROVIDERS,
        hostname_of_base_url,
    )
    from backend.core.upstream_errors import UPSTREAM_ERROR_TYPES
    from backend.services.studio.shutdown_marker import (
        CRASH_DISK_BUCKETS,
        CRASH_EXITS,
        CRASH_RSS_BUCKETS,
        CRASH_STAGES,
        CRASH_UPTIME_BUCKETS,
        SHUTDOWN_KINDS,
        _REDACT_PATTERNS,
    )

    allowed = {
        "area": {"studio"},
        "error_code": s.STUDIO_ERROR_CODES,
        "phase": {
            "screening",
            "production",
            "render",
            "analysis",
            "dispatch",
            "vision_test",
            "rewrite",
            "auto_frame",
            "framing_install",
            "qa",
            "packaging_html",
            "packaging_runtime",
            "model_download",
        },
        "analysis_mode": {"subtitle", "visual"},
        "goal": {"content", "highlight", "promo"},
        "runtime": {"python"},
        "app_mode": {"web", "desktop"},
        "os": {"macos", "windows", "linux", "unknown"},
        "arch": {"aarch64", "x86_64", "unknown"},
        "build_environment": {"production", "development", "validation", "unknown"},
        "telemetry_test": {"true"},
        "pipeline_stage": s.PIPELINE_STAGES,
        "upstream_error_type": UPSTREAM_ERROR_TYPES,
        "failure_stage": FAILURE_STAGES,
        "attribution_source": {"request", "phase", "local"},
        "provider": TELEMETRY_PROVIDERS | ASR_PROVIDERS,
        "crash_exit": set(CRASH_EXITS),
        "crash_stage": set(CRASH_STAGES),
        "crash_uptime_bucket": set(CRASH_UPTIME_BUCKETS),
        "crash_rss_bucket": set(CRASH_RSS_BUCKETS),
        "crash_disk_bucket": set(CRASH_DISK_BUCKETS),
        "shutdown_kind": set(SHUTDOWN_KINDS),
        "restart_reason": {"crash"},
        "crash_recovery": {"true"},
        "crash_has_fault": {"true"},
    }
    clean_tags = {
        key: value
        for key, value in tags.items()
        if key in allowed and isinstance(value, str) and value in allowed[key]
    }
    model = tags.get("model")
    if isinstance(model, str) and MODEL_PATTERN.fullmatch(model) and "sk-" not in model.lower():
        clean_tags["model"] = model
    host = tags.get("base_url_host")
    if isinstance(host, str) and (host == "local" or hostname_of_base_url(host) == host):
        clean_tags["base_url_host"] = host
    status = tags.get("http_status")
    if isinstance(status, str) and status.isdigit() and 400 <= int(status) <= 599:
        clean_tags["http_status"] = status
    user_id = s._event_distinct_id(event)
    if user_id:
        clean["user"] = {"id": user_id}
    if kind:
        clean_tags["import_failure"] = kind
        if kind in {"missing-subtitle", "missing-key"}:
            clean["level"] = "warning"
    if clean_tags:
        clean["tags"] = clean_tags
    if clean_tags.get("crash_recovery") == "true":
        raw_diag = (event.get("contexts") or {}).get("crash_diag")
        if isinstance(raw_diag, dict):
            safe_diag: dict[str, str] = {}
            exit_hex = raw_diag.get("exit_hex")
            if isinstance(exit_hex, str) and exit_hex.strip():
                safe_diag["exit_hex"] = exit_hex.strip()[:32]
            stderr_tail = raw_diag.get("stderr_tail")
            if isinstance(stderr_tail, str) and stderr_tail.strip():
                redacted = stderr_tail.strip()
                for pattern, repl in _REDACT_PATTERNS:
                    redacted = pattern.sub(repl, redacted)
                safe_diag["stderr_tail"] = redacted[-600:]
            if safe_diag:
                clean["contexts"] = {"crash_diag": safe_diag}
    if clean_tags.get("area") == "studio" and clean_tags.get("error_code") in {
        "validation",
        "missing_resource",
        "authentication",
        "rate_limited",
        "refused",
        "llm_not_configured",
        "llm_auth_invalid",
        "whisper_not_installed",
        "whisper_install_failed",
        "transcription_empty",
        "subtitle_setup",
        "timeline_empty",
    }:
        clean["level"] = "warning"
        clean["fingerprint"] = ["studio", clean_tags.get("phase", "unknown"), clean_tags["error_code"]]
    if fingerprint:
        clean["fingerprint"] = fingerprint
    return clean
