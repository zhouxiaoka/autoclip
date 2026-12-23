"""Sentry SDK initialization, anonymous user sync, and Studio/crash-recovery capture."""
from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

logger = logging.getLogger("backend.core.sentry_setup")


def _sentry():
    from backend.core import sentry_setup

    return sentry_setup


def clear_anonymous_user() -> None:
    """drop Sentry user.id in this process now, without reading privacy.json."""
    if not _sentry()._initialized:
        return
    try:
        import sentry_sdk

        sentry_sdk.get_global_scope().set_user(None)
    except Exception:  # noqa: BLE001
        logger.debug("Sentry anonymous user was not cleared", exc_info=True)


def sync_anonymous_user(distinct_id: str | None = None) -> None:
    """Align Sentry user.id with the PostHog anonymous distinct_id. Id only."""
    s = _sentry()
    if not s._initialized:
        return
    try:
        import sentry_sdk
        from backend.services.studio.qa.telemetry import _analytics_allowed, stored_distinct_id

        value = distinct_id if isinstance(distinct_id, str) else stored_distinct_id()
        scope = sentry_sdk.get_global_scope()
        if value and s._ANONYMOUS_ID.fullmatch(value) and _analytics_allowed():
            scope.set_user({"id": value})
        else:
            scope.set_user(None)
    except Exception:  # noqa: BLE001 - identity sync cannot break crash reporting
        logger.debug("Sentry anonymous user was not updated", exc_info=True)


def _event_distinct_id(event: dict) -> str | None:
    s = _sentry()
    try:
        from backend.services.studio.qa.telemetry import _analytics_allowed, stored_distinct_id
    except Exception:
        return None
    if not _analytics_allowed():
        return None
    stored = stored_distinct_id()
    if stored:
        return stored
    user = event.get("user") if isinstance(event.get("user"), dict) else {}
    candidate = user.get("id") if isinstance(user, dict) else None
    if isinstance(candidate, str) and s._ANONYMOUS_ID.fullmatch(candidate):
        return candidate
    return None


def _under_pytest() -> bool:
    return "PYTEST_CURRENT_TEST" in os.environ or "pytest" in sys.modules


def _running_from_source_tree() -> bool:
    """A checkout keeps backend/tests. The desktop bundle's copy of backend omits it."""
    try:
        backend_dir = Path(_sentry().__file__).resolve().parents[1]
    except (OSError, IndexError, RuntimeError):
        return True
    return (backend_dir / "tests").is_dir()


def _packaged_desktop_reporting(mode: str) -> bool:
    """True only for a packaged desktop production or validation build."""
    s = _sentry()
    if s._under_pytest() or s._running_from_source_tree():
        return False
    release = (os.getenv("AUTOCLIP_APP_VERSION") or os.getenv("SENTRY_RELEASE") or "").strip()
    build_environment = (os.getenv("AUTOCLIP_BUILD_ENVIRONMENT") or "").strip()
    if mode != "desktop" or release.lower() in {"", "unknown"}:
        return False
    return build_environment in s._REPORTING_BUILD_ENVIRONMENTS


def init_sentry(mode: str = "web") -> bool:
    """在 create_app 最早调用。返回是否真正启用。"""
    s = _sentry()
    if s._initialized:
        return True
    dsn = (os.getenv("SENTRY_DSN") or "").strip()
    if not dsn:
        return False
    if not s._packaged_desktop_reporting(mode):
        logger.info("非桌面正式版，跳过 Sentry")
        return False
    release = (os.getenv("AUTOCLIP_APP_VERSION") or os.getenv("SENTRY_RELEASE") or "").strip()
    build_environment = (os.getenv("AUTOCLIP_BUILD_ENVIRONMENT") or "").strip()
    if not s.crash_reports_enabled():
        logger.info("崩溃报告已关闭，跳过 Sentry")
        return False
    try:
        import sentry_sdk
        from sentry_sdk.integrations.fastapi import FastApiIntegration
        from sentry_sdk.integrations.logging import LoggingIntegration
    except ImportError:
        logger.warning("未安装 sentry-sdk，崩溃上报不可用")
        return False

    sentry_sdk.init(
        dsn=dsn,
        release=f"autoclip-backend@{release}",
        environment=mode,
        send_default_pii=False,
        traces_sample_rate=0.0,
        auto_session_tracking=False,
        auto_enabling_integrations=False,
        include_local_variables=False,
        include_source_context=False,
        max_request_body_size="never",
        max_breadcrumbs=0,
        before_send=s._before_send_limited,
        integrations=[
            FastApiIntegration(),
            LoggingIntegration(level=logging.ERROR, event_level=logging.ERROR),
        ],
    )
    scope = sentry_sdk.get_global_scope()
    scope.set_tag("runtime", "python")
    scope.set_tag("app_mode", mode)
    from backend.core.event_catalog import detect_arch, detect_os

    scope.set_tag("os", detect_os())
    scope.set_tag("arch", detect_arch())
    scope.set_tag("build_environment", build_environment)
    if build_environment == "validation":
        scope.set_tag("telemetry_test", "true")
    s._initialized = True
    s.sync_anonymous_user()
    logger.info("Sentry 已启用（backend）")
    return True


def capture_studio_exception(
    error: Exception, phase: str, *, analysis_mode=None, goal=None, http_status: int | None = None
):
    """Report caught worker errors without allowing monitoring to fail the worker."""
    s = _sentry()
    if not s._initialized or not s.crash_reports_enabled():
        return None
    from backend.core.project_cancellation import JobStopped, ProjectDeleted

    if isinstance(error, (ProjectDeleted, JobStopped)):
        return None
    if type(error).__name__ == "JobDurationExceeded":
        return None
    try:
        code = s.studio_error_code(error)
        if code in s.UNREPORTED_STUDIO_ERROR_CODES:
            return None
        import sentry_sdk

        with sentry_sdk.new_scope() as scope:
            scope.set_tag("area", "studio")
            scope.set_tag("phase", phase)
            scope.set_tag("error_code", code)
            stage = getattr(error, "stage", None)
            if isinstance(stage, str) and stage in s.PIPELINE_STAGES:
                scope.set_tag("pipeline_stage", stage)
            if analysis_mode:
                scope.set_tag("analysis_mode", analysis_mode)
            if goal:
                scope.set_tag("goal", goal)
            if http_status is not None:
                scope.set_tag("http_status", str(http_status))
            try:
                from backend.core.llm_telemetry import sentry_tags_for_error

                for key, value in sentry_tags_for_error(error, phase).items():
                    scope.set_tag(key, value)
            except Exception:
                pass
            detail = getattr(error, "probe_detail", None)
            if isinstance(detail, str) and detail:
                scope.set_context("source_probe", {"stderr_tail": detail[-600:]})
            return sentry_sdk.capture_exception(error)
    except Exception:
        return None


def capture_crash_recovery(instance: str, fields: dict | None = None) -> str | None:
    """One synthetic Sentry event per dead instance when restart_reason=crash (1.5.9 1E)."""
    s = _sentry()
    if not s._initialized or not s.crash_reports_enabled():
        return None
    if not instance or instance in s._crash_reported:
        return None
    fields = dict(fields or {})
    if fields.get("restart_reason", "crash") != "crash":
        return None
    try:
        import sentry_sdk
        from backend.services.studio import run_heartbeat, shutdown_marker
        from backend.services.studio.shutdown_marker import CRASH_EXITS, CRASH_STAGES, SHUTDOWN_KINDS, _root

        crash_exit = fields.get("crash_exit") if fields.get("crash_exit") in CRASH_EXITS else "unknown"
        crash_stage = fields.get("crash_stage") if fields.get("crash_stage") in CRASH_STAGES else "unknown"
        raw_shutdown_kind = fields.get("shutdown_kind") or shutdown_marker.shutdown_kind(instance)
        shutdown_kind = raw_shutdown_kind if raw_shutdown_kind in SHUTDOWN_KINDS else "unknown"
        phase = {
            "screening": "screening",
            "render": "render",
            "download": "production",
            "subtitle": "production",
            "analyze": "production",
        }.get(crash_stage, "dispatch")
        tags = {
            "area": "studio",
            "error_code": "service_restarted",
            "phase": phase,
            "crash_exit": crash_exit,
            "crash_stage": crash_stage,
            "shutdown_kind": shutdown_kind,
            "restart_reason": "crash",
            "crash_recovery": "true",
        }
        for key in ("crash_uptime_bucket", "crash_rss_bucket", "crash_disk_bucket"):
            value = fields.get(key)
            if isinstance(value, str) and value:
                tags[key] = value
        frames = []
        try:
            frames = run_heartbeat.read_fault_frames(_root() / instance)
            if frames:
                tags["crash_has_fault"] = "true"
        except Exception:  # noqa: BLE001
            frames = []
        crash_diag: dict[str, str] = {}
        try:
            exit_hex = shutdown_marker.read_raw_exit_hex(instance)
            if exit_hex:
                crash_diag["exit_hex"] = exit_hex
            stderr_tail = shutdown_marker.read_crash_stderr_tail(instance)
            if stderr_tail:
                crash_diag["stderr_tail"] = stderr_tail
        except Exception:  # noqa: BLE001
            crash_diag = {}
        payload = {
            "level": "error",
            "fingerprint": ["studio", "service_restarted", crash_exit, crash_stage],
            "tags": tags,
            **({"contexts": {"crash_diag": crash_diag}} if crash_diag else {}),
            "exception": {
                "values": [
                    {
                        "type": "ServiceRestarted",
                        "value": "[message omitted for privacy]",
                        "stacktrace": {"frames": frames},
                    }
                ]
            },
        }
        with sentry_sdk.new_scope() as scope:
            for key, value in tags.items():
                scope.set_tag(key, value)
            scope.fingerprint = payload["fingerprint"]
            event_id = sentry_sdk.capture_event(payload)
        s._crash_reported.add(instance)
        return event_id
    except Exception:  # noqa: BLE001
        return None
