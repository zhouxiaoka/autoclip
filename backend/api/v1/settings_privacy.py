"""Privacy and analytics consent/identity endpoints (mounted under /settings)."""

from __future__ import annotations

import os

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

def register_routes(router: APIRouter) -> None:
    router.get("/privacy")(get_privacy)
    router.put("/analytics-identity")(put_analytics_identity)
    router.put("/analytics-consent")(put_analytics_consent)
    router.put("/privacy")(put_privacy)


class PrivacySettings(BaseModel):
    crash_reports: bool = True


async def get_privacy():
    """崩溃报告与统计开关（桌面数据目录 privacy.json）。

    ``analytics`` is the backend opt-out. The UI must not rewrite it from an
    implicit local default. ``distinct_id`` is the anonymous id already stored,
    so a launch-frozen SDK id cannot clobber a newer one.
    """
    from backend.core.sentry_setup import crash_reports_enabled
    from backend.services.studio.qa.telemetry import _analytics_allowed, stored_distinct_id
    return {
        "crash_reports": crash_reports_enabled(),
        "analytics": _analytics_allowed(),
        "distinct_id": stored_distinct_id(),
    }


class AnalyticsIdentity(BaseModel):
    distinct_id: str = Field(min_length=8, max_length=200)


async def put_analytics_identity(body: AnalyticsIdentity):
    """Remember the UI's anonymous PostHog id. Backend QA events reuse it."""
    from backend.services.studio.qa.telemetry import remember_distinct_id
    if not remember_distinct_id(body.distinct_id):
        raise HTTPException(status_code=422, detail="invalid distinct_id")
    return {"ok": True}


class AnalyticsConsent(BaseModel):
    enabled: bool


async def put_analytics_consent(body: AnalyticsConsent):
    """The UI analytics switch. Off: backend Sentry stops attaching user.id in every process
    (before_send rereads privacy.json); this process's scope user is cleared now."""
    from backend.core.sentry_setup import clear_anonymous_user, sync_anonymous_user, write_privacy
    from backend.services.studio.qa.telemetry import set_runtime_analytics_off
    if not body.enabled:
        # stop collection in this process (API + worker threads) and drop the Sentry
        # identity BEFORE touching disk; a failed write leaves it off.
        # (known limit): the runtime flag is in-process only. Standalone worker
        # processes (e.g. a separate Celery/CLI worker) learn the preference solely by
        # re-reading privacy.json, so if the disk write below fails they cannot be reached
        # and keep the last persisted value until the write succeeds (the UI keeps retrying OFF).
        set_runtime_analytics_off(True)
        clear_anonymous_user()
    try:
        write_privacy(analytics=body.enabled)
    except (RuntimeError, OSError) as exc:
        raise HTTPException(status_code=500 if isinstance(exc, OSError) else 400,
                            detail="隐私设置保存失败" if isinstance(exc, OSError) else str(exc)) from exc
    if body.enabled:
        set_runtime_analytics_off(False)
    sync_anonymous_user()
    return {"enabled": body.enabled}


async def put_privacy(body: PrivacySettings):
    from backend.core.sentry_setup import write_privacy, crash_reports_enabled, init_sentry
    try:
        write_privacy(crash_reports=body.crash_reports)
        if body.crash_reports:
            init_sentry(os.getenv("AUTOCLIP_MODE", "web"))
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return PrivacySettings(crash_reports=crash_reports_enabled())
