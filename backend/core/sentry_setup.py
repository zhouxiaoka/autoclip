"""
Sentry 崩溃上报（Facade，核心实现按职责拆至 sentry_parts/）。
DSN 未配置或用户关闭时全程 no-op，不发网络请求。

桌面端 DSN 由 Rust 启动器注入（构建时 SENTRY_DSN）；Docker / 脚本模式读环境变量。
不含视频内容、字幕、API key；send_default_pii=False。
"""
from __future__ import annotations

import json
import logging
import os
import re
import tempfile
import threading
import time
from collections import OrderedDict, deque
from pathlib import Path
from typing import Any, Optional

from backend.core.failure_codes import sentry_codes
from backend.core.sentry_parts.capture import (
    _event_distinct_id,
    _packaged_desktop_reporting,
    _running_from_source_tree,
    _under_pytest,
    capture_crash_recovery,
    capture_studio_exception,
    clear_anonymous_user,
    init_sentry,
    sync_anonymous_user,
)
from backend.core.sentry_parts.error_codes import (
    _DISK_ERRNOS,
    _DISK_WINERRORS,
    _EMPTY_MODEL_REPLY,
    _PIPELINE_FAILURE_STAGES,
    _SHARING_WINERRORS,
    _empty_model_reply,
    _local_io_code,
    _transport_code,
    studio_error_code,
    studio_failure_context,
)
from backend.core.sentry_parts.noise_filters import (
    _BACKEND_RELEASE_RE,
    _LEGACY_BACKEND_RELEASE_MAX,
    _PROACTOR_ACCEPT_TEARDOWN_FUNCTIONS,
    _PROACTOR_ACCEPT_TEARDOWN_TYPES,
    _PROACTOR_DISCONNECT_TYPES,
    _PROACTOR_DISCONNECT_WINERRORS,
    _PROACTOR_FILENAMES,
    _PROACTOR_MODULES,
    _PROVIDER_ATTR_TAG_KEYS,
    _SOCKETPAIR_NOISE_TYPES,
    _event_frames,
    _event_has_backend_frame,
    _event_has_proactor_accept_frame,
    _event_has_proactor_frame,
    _exception_type_name,
    _frame_is_backend,
    _frame_is_proactor,
    _import_monitoring_fields,
    _is_benign_non_crash,
    _is_expected_studio_noise,
    _is_harmless_proactor_disconnect,
    _is_harmless_windows_socketpair_noise,
    _is_job_duration_exceeded,
    _is_legacy_backend_release,
    _logging_provider_expected,
    _provider_expected,
    _raised_value,
    _traceback_has_backend,
    _traceback_has_proactor,
    _traceback_has_proactor_accept,
    before_send,
)
from backend.core.sentry_parts.rate_limit import (
    _before_send_limited,
    _daily_path,
    _daily_record,
    _daily_state,
    _daily_would_send,
    _exception_frames,
    _polling_endpoint,
    _read_daily,
    _sampled_in,
    _volume_allows,
    _volume_key,
    _write_daily,
)

_ANONYMOUS_ID = re.compile(r"^(?:[A-Fa-f0-9]{32}|[A-Fa-f0-9]{8}(?:-[A-Fa-f0-9]{4}){3}-[A-Fa-f0-9]{12})$")

logger = logging.getLogger(__name__)

STUDIO_ERROR_CODES = sentry_codes()
UNREPORTED_STUDIO_ERROR_CODES = {
    "source_blocked",
    "file_locked",
    "source_not_found",
    "source_too_short",
    "source_no_audio",
    "service_restarted",
}
POSTHOG_ONLY_STUDIO_ERROR_CODES = frozenset({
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
    "connection",
    "network",
    "source_unsupported",
    "source_unreadable",
})
EXPECTED_PROVIDER_HTTP = frozenset({400, 401, 402, 403, 404, 408, 409, 429, 502, 503, 504})
EXPECTED_PROVIDER_UPSTREAM = frozenset({
    "invalid_key",
    "insufficient_quota",
    "permission_denied",
    "model_not_found",
    "bad_endpoint",
    "rate_limited",
    "upstream_unavailable",
    "output_truncated",
})
EXPECTED_STUDIO_NOISE_CODES = frozenset({"timeout", "output_truncated"})
UNREPORTED_IMPORT_FAILURE_KINDS = {"source-input"}
PIPELINE_STAGES = {"INGEST", "SUBTITLE", "ANALYZE", "HIGHLIGHT", "EXPORT", "DONE"}

PRIVACY_FILE = "privacy.json"
_initialized = False
_privacy_lock = threading.Lock()

EVENTS_PER_FINGERPRINT_PER_HOUR = 2
DAILY_HARD_CAP = 15
DAILY_FULL_FIDELITY = 8
DAILY_SAMPLE_EVERY = 10
_DAILY_FILE = "sentry-daily.json"
_VOLUME_WINDOW_SECONDS = 3600.0
_VOLUME_MAX_KEYS = 512
POLLING_FUNCTIONS = frozenset({
    "get_processing_status",
    "get_ai_models",
    "workspace",
    "get_projects",
    "get_project",
    "import_readiness",
    "template_clone_readiness",
    "nle_destinations",
    "rendered_video",
    "list_replays",
})
_POLLING_QUALIFIED = frozenset({
    ("backend.api.v1.obs", "status"),
    ("backend.services.obs.worker", "latest"),
    ("backend.services.obs.worker", "replays"),
})
_volume_lock = threading.Lock()
_volume_sent: "OrderedDict[tuple, deque]" = OrderedDict()
_polling_reported: set[str] = set()
_clock = time.monotonic

_daily_lock = threading.Lock()
_daily_memory: dict[str, int] = {}
_REPORTING_BUILD_ENVIRONMENTS = frozenset({"production", "validation"})
_crash_reported: set[str] = set()


def _privacy_path() -> Optional[Path]:
    raw = os.getenv("AUTOCLIP_APP_DIR") or os.getenv("AUTOCLIP_DATA_DIR")
    if raw:
        return Path(raw).expanduser() / PRIVACY_FILE
    from backend.core.path_utils import get_data_directory

    return get_data_directory() / PRIVACY_FILE


def crash_reports_enabled() -> bool:
    """设置页「崩溃报告」写入 privacy.json；缺省为开。"""
    path = _privacy_path()
    if path is None or not path.exists():
        return True
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return bool(data.get("crash_reports", True))
    except Exception:  # noqa: BLE001
        return False


def write_privacy(*, crash_reports: Optional[bool] = None, analytics: Optional[bool] = None) -> Path:
    """Single writer: only the backend API process writes privacy.json (settings endpoints);
    worker processes only read it.
    atomic (temp file + os.replace) so a concurrent reader never sees a
    truncated privacy.json; read-modify-write is serialized in-process. An unreadable
    existing file keeps collection OFF unless this call sets analytics explicitly."""
    path = _privacy_path()
    if path is None:
        raise RuntimeError("未设置 AUTOCLIP_APP_DIR / AUTOCLIP_DATA_DIR，写不了隐私开关")
    with _privacy_lock:
        current: dict[str, Any] = {}
        if path.exists():
            try:
                loaded = json.loads(path.read_text(encoding="utf-8"))
                current = loaded if isinstance(loaded, dict) else {"analytics": False, "crash_reports": False}
            except Exception:  # noqa: BLE001
                current = {"analytics": False, "crash_reports": False}
        if crash_reports is not None:
            current["crash_reports"] = bool(crash_reports)
        if analytics is not None:
            current["analytics"] = bool(analytics)
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".privacy-", suffix=".tmp", dir=str(path.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(json.dumps(current, ensure_ascii=False, indent=2))
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp, path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
    return path


__all__ = [
    "DAILY_FULL_FIDELITY",
    "DAILY_HARD_CAP",
    "DAILY_SAMPLE_EVERY",
    "EVENTS_PER_FINGERPRINT_PER_HOUR",
    "EXPECTED_PROVIDER_HTTP",
    "EXPECTED_PROVIDER_UPSTREAM",
    "EXPECTED_STUDIO_NOISE_CODES",
    "PIPELINE_STAGES",
    "POLLING_FUNCTIONS",
    "POSTHOG_ONLY_STUDIO_ERROR_CODES",
    "PRIVACY_FILE",
    "STUDIO_ERROR_CODES",
    "UNREPORTED_IMPORT_FAILURE_KINDS",
    "UNREPORTED_STUDIO_ERROR_CODES",
    "_ANONYMOUS_ID",
    "_BACKEND_RELEASE_RE",
    "_DAILY_FILE",
    "_DISK_ERRNOS",
    "_DISK_WINERRORS",
    "_EMPTY_MODEL_REPLY",
    "_LEGACY_BACKEND_RELEASE_MAX",
    "_PIPELINE_FAILURE_STAGES",
    "_POLLING_QUALIFIED",
    "_PROACTOR_ACCEPT_TEARDOWN_FUNCTIONS",
    "_PROACTOR_ACCEPT_TEARDOWN_TYPES",
    "_PROACTOR_DISCONNECT_TYPES",
    "_PROACTOR_DISCONNECT_WINERRORS",
    "_PROACTOR_FILENAMES",
    "_PROACTOR_MODULES",
    "_PROVIDER_ATTR_TAG_KEYS",
    "_REPORTING_BUILD_ENVIRONMENTS",
    "_SHARING_WINERRORS",
    "_SOCKETPAIR_NOISE_TYPES",
    "_VOLUME_MAX_KEYS",
    "_VOLUME_WINDOW_SECONDS",
    "_before_send_limited",
    "_clock",
    "_crash_reported",
    "_daily_lock",
    "_daily_memory",
    "_daily_path",
    "_daily_record",
    "_daily_state",
    "_daily_would_send",
    "_empty_model_reply",
    "_event_distinct_id",
    "_event_frames",
    "_event_has_backend_frame",
    "_event_has_proactor_accept_frame",
    "_event_has_proactor_frame",
    "_exception_frames",
    "_exception_type_name",
    "_frame_is_backend",
    "_frame_is_proactor",
    "_import_monitoring_fields",
    "_initialized",
    "_is_benign_non_crash",
    "_is_expected_studio_noise",
    "_is_harmless_proactor_disconnect",
    "_is_harmless_windows_socketpair_noise",
    "_is_job_duration_exceeded",
    "_is_legacy_backend_release",
    "_local_io_code",
    "_logging_provider_expected",
    "_packaged_desktop_reporting",
    "_polling_endpoint",
    "_polling_reported",
    "_privacy_lock",
    "_privacy_path",
    "_provider_expected",
    "_raised_value",
    "_read_daily",
    "_running_from_source_tree",
    "_sampled_in",
    "_traceback_has_backend",
    "_traceback_has_proactor",
    "_traceback_has_proactor_accept",
    "_transport_code",
    "_under_pytest",
    "_volume_allows",
    "_volume_key",
    "_volume_lock",
    "_volume_sent",
    "_write_daily",
    "before_send",
    "capture_crash_recovery",
    "capture_studio_exception",
    "clear_anonymous_user",
    "crash_reports_enabled",
    "init_sentry",
    "studio_error_code",
    "studio_failure_context",
    "sync_anonymous_user",
    "write_privacy",
]
