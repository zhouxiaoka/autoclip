"""Regression tests for v1.7.7 final 5-fix PR (CX, timeline_empty, CV, CY, CT)."""
from __future__ import annotations

import builtins
import sqlite3
import subprocess
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException

from backend.core.failure_codes import UserFacingError
from backend.core.optional_deps import reset_optional_import_warnings
from backend.services import example_project
from backend.services.studio import boundaries
from backend.services.studio import import_queue as iq
from backend.services.studio.import_queue_parts import storage as iq_storage
from backend.services.studio.jobs_parts.recovery_policy import DEFAULT_RECOVERY_POLICY


def test_cx_boundaries_adaptive_voice_band_degrades_on_broken_numpy(monkeypatch, tmp_path):
    """PYTHON-FASTAPI-CX: broken numpy wheel must degrade to [] instead of crashing boundaries.py."""
    reset_optional_import_warnings()
    real_import = builtins.__import__

    def _boom(name: str, *args, **kwargs):
        if name == "numpy" or name.startswith("numpy."):
            raise OSError("DLL load failed while importing _multiarray_umath")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", _boom)
    assert boundaries._adaptive_voice_band_silences(tmp_path / "video.mp4", 0.0, 5.0) == []


def test_timeline_empty_user_facing_error_is_rescuable_but_auth_is_not():
    """production/timeline_empty: UserFacingError(code='timeline_empty') must trigger local_quick_cut rescue."""
    err_empty = UserFacingError("没有提取到可用内容片段", code="timeline_empty")
    err_auth = UserFacingError("API Key 无效", code="auth")
    err_quota = UserFacingError("余额不足", code="quota")
    assert DEFAULT_RECOVERY_POLICY.can_rescue_subtitle_analyze(err_empty) is True
    assert DEFAULT_RECOVERY_POLICY.can_rescue_subtitle_analyze(err_auth) is False
    assert DEFAULT_RECOVERY_POLICY.can_rescue_subtitle_analyze(err_quota) is False


def test_timeline_empty_content_analysis_salvages_local_quick_cut(monkeypatch, tmp_path):
    """content_analysis subtitle route must salvage local_quick_cut when run_content raises UserFacingError(timeline_empty)."""
    from backend.services.studio import jobs
    from backend.services.studio.jobs_parts import content_analysis
    from backend.services.studio.models import Preferences

    video = tmp_path / "src.mp4"
    video.write_bytes(b"fake")
    prefs = Preferences(goal="content", duration=30, aspect="portrait")
    plan = {
        "selected_goals": ["content"],
        "recommended_analysis": "subtitle",
        "preferences": prefs.model_dump(),
        "source_duration": 60.0,
    }
    salvaged_draft = {"id": "quick-1", "title": "快速切片", "fallback_origin": "local_quick_cut", "scenes": []}

    monkeypatch.setattr(jobs.store, "read", lambda _pid: {})
    monkeypatch.setattr(jobs, "run_content", lambda *_a, **_kw: (_ for _ in ()).throw(
        UserFacingError("没有提取到可用内容片段", code="timeline_empty")
    ))
    monkeypatch.setattr(jobs.intelligence, "_probe", lambda _v: {"duration": 60.0})
    monkeypatch.setattr(
        content_analysis,
        "_salvage_srt_local_quick_cut_drafts",
        lambda *_a, **_kw: [salvaged_draft],
    )

    drafts = content_analysis._content_drafts("proj-1", plan, video)
    assert len(drafts) == 1
    assert drafts[0]["fallback_origin"] == "local_quick_cut"


def test_cv_validate_stored_draft_returns_422_on_legacy_invalid_draft():
    """PYTHON-FASTAPI-CV: invalid/legacy draft JSON must return HTTP 422, not raw 500 ValidationError."""
    from backend.api.v1.studio_routes.editor_export import _validate_stored_draft

    with pytest.raises(HTTPException) as exc_info:
        _validate_stored_draft({"id": "legacy-draft", "scenes": "not-a-list"})
    assert exc_info.value.status_code == 422


def test_cy_import_queue_create_schema_sets_busy_timeout_and_retries(monkeypatch):
    """PYTHON-FASTAPI-CY: _create_schema sets PRAGMA busy_timeout and retries transient SQLite locks."""
    executed: list[str] = []
    attempts = {"user_version": 0}
    sleeps: list[float] = []

    class _FlakyConn:
        def execute(self, sql: str):
            executed.append(sql)
            if sql.startswith("PRAGMA user_version="):
                attempts["user_version"] += 1
                if attempts["user_version"] <= 4:
                    raise sqlite3.OperationalError("database is locked")

        def executescript(self, sql: str):
            executed.append("EXECUTESCRIPT")

    monkeypatch.setattr(iq.time, "sleep", lambda d: sleeps.append(d))
    iq_storage._create_schema(_FlakyConn())  # type: ignore[arg-type]

    assert any(sql.startswith("PRAGMA busy_timeout=") for sql in executed)
    assert attempts["user_version"] == 5
    assert len(sleeps) == 4
    assert "EXECUTESCRIPT" in executed


def test_ct_example_project_cut_clip_retries_without_faststart_and_raises_clean_timeout(monkeypatch, tmp_path):
    """PYTHON-FASTAPI-CT: cut_clip retries once without +faststart on TimeoutExpired and maps double timeout to UserFacingError."""
    src = tmp_path / "sample.mp4"
    src.write_bytes(b"fake")
    target = tmp_path / "clip.mp4"
    commands: list[list[str]] = []

    def _timeout_then_ok(cmd, **_kw):
        commands.append(list(cmd))
        if len(commands) == 1:
            target.write_bytes(b"partial")
            raise subprocess.TimeoutExpired(cmd, 240)
        target.write_bytes(b"ok")
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(example_project.subprocess, "run", _timeout_then_ok)
    example_project.cut_clip(src, 0.0, 10.0, target)
    assert len(commands) == 2
    assert "+faststart" in commands[0]
    assert "+faststart" not in commands[1]
    assert "-nostdin" in commands[0]
    assert target.read_bytes() == b"ok"

    # Both attempts time out -> UserFacingError(code='timeout'), and API maps to HTTP 504
    monkeypatch.setattr(
        example_project.subprocess,
        "run",
        lambda cmd, **_kw: (_ for _ in ()).throw(subprocess.TimeoutExpired(cmd, 240)),
    )
    with pytest.raises(UserFacingError) as exc_info:
        example_project.cut_clip(src, 0.0, 10.0, target)
    assert exc_info.value.code == "timeout"

    from backend.api.v1 import example_project as api_example

    monkeypatch.setattr(example_project, "find_existing", lambda _db: None)
    monkeypatch.setattr(example_project, "create", lambda _db: (_ for _ in ()).throw(exc_info.value))
    with pytest.raises(HTTPException) as http_exc:
        api_example.create_example_project(db=MagicMock())
    assert http_exc.value.status_code == 504
