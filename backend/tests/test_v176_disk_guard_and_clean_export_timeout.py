"""Pre-v1.7.6 high-ROI 3-shot reliability regression tests.

Covers:
1. Dynamic disk guard (max(512 MiB, min(2 GiB, source_size * 3))), HTTP 507 intake precheck,
   and batch import queue immediate pause on disk_full.
2. PYTHON-FASTAPI-CN & CB: ModelResponseInvalid rescue in subtitle_drafts and visual select_highlights.
3. PYTHON-FASTAPI-CK / FRONTEND-Y: dynamic clean-export FFmpeg timeout and structured HTTP 504/507.
"""
from __future__ import annotations

import asyncio
import errno
import shutil
import subprocess
from collections import namedtuple
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from backend.api.v1.studio_routes import editor_export, intake
from backend.core import desktop_env_guard as deg
from backend.core.failure_attribution import ModelResponseInvalid
from backend.services.studio.import_queue_parts import worker as queue_worker
from backend.services.studio.jobs_parts.recovery_policy import AnalysisRecoveryPolicy

_DiskUsage = namedtuple("_DiskUsage", ["total", "used", "free"])


# ---------------------------------------------------------------------------
# Target 1: Dynamic disk threshold + 507 intake + batch queue pause on disk_full
# ---------------------------------------------------------------------------


def test_required_disk_bytes_scales_with_source_size(monkeypatch):
    monkeypatch.delenv("AUTOCLIP_MIN_FREE_DISK_BYTES", raising=False)
    mib = 1024 * 1024
    gib = 1024 * mib

    # Small video (100 MiB * 3 = 300 MiB) -> floor at 512 MiB
    assert deg.required_disk_bytes_for_source(100 * mib) == 512 * mib
    # Medium video (400 MiB * 3 = 1200 MiB) -> 1200 MiB
    assert deg.required_disk_bytes_for_source(400 * mib) == 1200 * mib
    # Large video (1.5 GiB * 3 = 4.5 GiB) -> ceiling at 2 GiB
    assert deg.required_disk_bytes_for_source(int(1.5 * gib)) == 2 * gib
    # Unknown size (e.g. remote URL) -> 2 GiB default
    assert deg.required_disk_bytes_for_source(None) == 2 * gib


def test_check_heavy_job_disk_space_allows_1gib_free_for_small_video(monkeypatch, tmp_path):
    monkeypatch.delenv("AUTOCLIP_MIN_FREE_DISK_BYTES", raising=False)
    mib = 1024 * 1024

    # 1 GiB free: passes for a 100 MiB video (needs 512 MiB), fails for a 500 MiB video (needs 1500 MiB)
    monkeypatch.setattr(shutil, "disk_usage", lambda _p: _DiskUsage(10_000 * mib, 9_000 * mib, 1024 * mib))
    deg.check_heavy_job_disk_space((tmp_path,), source_size_bytes=100 * mib)

    with pytest.raises(OSError) as exc_info:
        deg.check_heavy_job_disk_space((tmp_path,), source_size_bytes=500 * mib)
    assert exc_info.value.errno == errno.ENOSPC


def test_stage_upload_returns_http_507_before_writing_when_disk_low(monkeypatch, tmp_path):
    monkeypatch.delenv("AUTOCLIP_MIN_FREE_DISK_BYTES", raising=False)
    mib = 1024 * 1024
    monkeypatch.setattr(shutil, "disk_usage", lambda _p: _DiskUsage(10_000 * mib, 9_800 * mib, 200 * mib))

    fake_studio = SimpleNamespace(store=SimpleNamespace(get_projects_directory=lambda: tmp_path / "projects"))
    monkeypatch.setattr(intake, "_studio", lambda: fake_studio)

    class _FakeUpload:
        size = 100 * mib

        async def read(self, _n):
            return b""

    with pytest.raises(HTTPException) as exc_info:
        asyncio.run(intake.stage_upload(_FakeUpload(), b"hdr", ".mp4"))

    assert exc_info.value.status_code == 507
    assert exc_info.value.detail["code"] == "disk_full"


def test_batch_import_queue_pauses_immediately_on_disk_full(monkeypatch, tmp_path):
    paused_calls: list[tuple] = []
    src_file = tmp_path / "clip.mp4"
    src_file.write_bytes(b"video")

    fake_iq = SimpleNamespace(
        _project_id=lambda item_id: f"proj-{item_id}",
        _preferences=lambda item: SimpleNamespace(goal="auto"),
        _batch_features=lambda item: {},
        QueueInvalid=type("QueueInvalid", (Exception,), {}),
        QueueConflict=type("QueueConflict", (Exception,), {}),
        _QueueStopped=type("_QueueStopped", (Exception,), {}),
        item_directory=lambda _id: tmp_path,
        _raw_video=lambda _pid: src_file,
        _ensure_project=lambda item, prefs: ("proj-1", src_file),
        _update_item=lambda *args, **kwargs: None,
        _wait_for_project=lambda item, prefs, pid, features: ("failed", "磁盘可用空间不足（剩余约 120 MB）"),
        _generation_state=lambda _pid: ("failed", {"error_code": "disk"}, {}),
        _mark_item_and_pause=lambda item_id, status, issue, reason: paused_calls.append((item_id, status, issue, reason)),
    )
    monkeypatch.setattr(queue_worker, "_iq", lambda: fake_iq)
    monkeypatch.setattr("backend.services.studio.readiness.ensure_analysis_usable", lambda: None)
    monkeypatch.setattr("backend.services.studio.preflight.check", lambda _inputs: None)

    queue_worker._run_claimed({"id": "item-1", "source_rel": "clip.mp4"})

    assert len(paused_calls) == 1
    assert paused_calls[0][0] == "item-1"
    assert paused_calls[0][1] == "blocked"
    assert paused_calls[0][3] == "disk_full"


# ---------------------------------------------------------------------------
# Target 2: PYTHON-FASTAPI-CN & CB — ModelResponseInvalid rescue
# ---------------------------------------------------------------------------


def test_visual_recovery_rescues_model_response_invalid_but_not_plain_value_error():
    """ModelResponseInvalid subclasses ValueError; recovery must rescue it (CB) while keeping plain ValueError non-rescuable."""
    policy = AnalysisRecoveryPolicy()
    err = ModelResponseInvalid("视觉模型返回的候选格式无效，请重试")
    assert isinstance(err, ValueError)
    assert policy.can_rescue_visual_local_quick_cut(err) is True
    assert policy.can_rescue_visual_local_quick_cut(ValueError("plain bad arg")) is False


# ---------------------------------------------------------------------------
# Target 3: PYTHON-FASTAPI-CK / FRONTEND-Y — dynamic timeout + HTTP 504/507
# ---------------------------------------------------------------------------


def test_clean_export_timeout_scales_with_duration():
    assert editor_export._clean_export_timeout_seconds(20.0) == 180
    assert editor_export._clean_export_timeout_seconds(60.0) == 270
    assert editor_export._clean_export_timeout_seconds(240.0) == 720
    assert editor_export._clean_export_timeout_seconds(600.0) == 900


def test_clean_source_video_returns_http_504_on_timeout_and_507_on_enospc(monkeypatch, tmp_path):
    src = tmp_path / "src.mp4"
    src.write_bytes(b"mp4")

    fake_studio = SimpleNamespace(
        project_or_404=lambda pid, db: None,
        call=lambda fn, *args, **kwargs: fn(*args, **kwargs),
        validate_draft=lambda pid, draft: None,
        jobs=SimpleNamespace(source=lambda pid: src),
        store=SimpleNamespace(
            read=lambda pid: {
                "drafts": [
                    {
                        "id": "d1",
                        "title": "Long clip",
                        "aspect": "portrait",
                        "scenes": [{"id": "s1", "start": 0.0, "end": 180.0}],
                    }
                ]
            },
            directory=lambda pid: tmp_path,
        ),
        capture_studio_exception=lambda *args, **kwargs: None,
    )
    monkeypatch.setattr(editor_export, "_studio", lambda: fake_studio)

    # 1. TimeoutExpired -> structured HTTP 504
    monkeypatch.setattr(
        editor_export,
        "_render_clean_source_mp4",
        lambda *args, **kwargs: (_ for _ in ()).throw(subprocess.TimeoutExpired(["ffmpeg"], 570)),
    )
    with pytest.raises(HTTPException) as exc_504:
        editor_export.clean_source_video("proj-1", "d1", download=True, db=SimpleNamespace(close=lambda: None))
    assert exc_504.value.status_code == 504
    assert exc_504.value.detail["code"] == "clean_export_timeout"

    # 2. OSError(ENOSPC) -> structured HTTP 507
    monkeypatch.setattr(
        editor_export,
        "_render_clean_source_mp4",
        lambda *args, **kwargs: (_ for _ in ()).throw(OSError(errno.ENOSPC, "磁盘可用空间不足")),
    )
    with pytest.raises(HTTPException) as exc_507:
        editor_export.clean_source_video("proj-1", "d1", download=True, db=SimpleNamespace(close=lambda: None))
    assert exc_507.value.status_code == 507
    assert exc_507.value.detail["code"] == "disk_full"
