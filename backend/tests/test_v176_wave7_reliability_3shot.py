"""Wave 7 (v1.7.6) 3-Shot Reliability regression tests.

Covers the 3 high-impact live failure buckets from v1.7.5 T+10.5h telemetry:
1. PYTHON-FASTAPI-CJ: Game-highlights chapter window bounds & pydantic.ValidationError rescue.
2. PYTHON-FASTAPI-CH/CG/CF/CE: SQLite QueuePool headroom + early db.close() in media endpoints.
3. production/timeline_empty + vision/provider_error local quick-cut rescue with Fail-Closed guards.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from backend.core.database import sqlite_engine_kwargs
from backend.core.failure_codes import UserFacingError
from backend.pipeline.failures import (
    AttributedPipelineFailure as ContentPipelineFailure,
)
from backend.services.studio import game_highlights as gh
from backend.services.studio.game_highlights_parts import chapters_and_subtitles as cas
from backend.services.studio.intelligence import VisionRequestError
from backend.services.studio.jobs_parts.recovery_policy import AnalysisRecoveryPolicy
from backend.services.studio.models import Scene

# ---------------------------------------------------------------------------
# Target 1: PYTHON-FASTAPI-CJ — analyze_game_chapters bounds + ValidationError rescue
# ---------------------------------------------------------------------------


def _patch_game_chapters_io(monkeypatch, events_payload):
    monkeypatch.setattr(gh, "reaction_times", lambda *args, **kwargs: [])
    monkeypatch.setattr(gh, "_read_game_objectives", lambda *args, **kwargs: [])
    monkeypatch.setattr(gh, "_read_counter_grid", lambda *args, **kwargs: {"goal": "", "mode": "", "values": []})
    monkeypatch.setattr(gh, "_reconcile_counter_tracks", lambda *args, **kwargs: None)
    monkeypatch.setattr(gh, "_visible_goal_changes", lambda *args, **kwargs: [])
    monkeypatch.setattr(gh.intelligence, "sample", lambda video, times, out_dir: [{"type": "text", "text": "t"}])
    monkeypatch.setattr(gh.intelligence, "vision_call_at", lambda kind, parts: {"events": events_payload})

    def fake_review(video, scenes, lang, *, reaction_anchors, selection, rollover_goals, evidence_times):
        for sc in scenes:
            selection[sc.id] = {
                "scene_id": sc.id,
                "outcome": "boss_kill",
                "objective": None,
                "disposition": "keep",
            }
        return list(scenes)

    monkeypatch.setattr(gh, "review_outcomes", fake_review)
    monkeypatch.setattr(gh, "_confirm_rollover", lambda *args, **kwargs: True)


def test_analyze_game_chapters_uses_window_end_not_span_duration(monkeypatch, tmp_path):
    """When window_start > 0 (e.g. window [120, 240] with span duration=120),
    Scene(end=...) must clamp to window_end (240), not duration (120), avoiding ValidationError."""
    video = tmp_path / "game.mp4"
    video.write_bytes(b"fake")

    _patch_game_chapters_io(
        monkeypatch,
        events_payload=[{"before": 10, "after": 20, "objective": None, "evidence": "Boss defeated cleanly"}],
    )

    prefs = SimpleNamespace(duration=30.0, language="zh")
    kept, meta = cas.analyze_game_chapters(
        video=video,
        prefs=prefs,
        duration=120.0,  # window span (< window_start!), which previously caused end=120 < start=130
        instruction="",
        on_stage=None,
        window_start=120.0,
    )

    assert len(kept) >= 1
    for scene in kept:
        assert scene.start >= 120.0
        assert scene.end <= 240.0
        assert scene.end > scene.start
    assert meta["duration"] == 120.0


def test_analyze_game_chapters_skips_degenerate_bounds_without_raising_validation_error(monkeypatch, tmp_path):
    """If prefs.duration <= 0 causes clip_end <= clip_start, analyze_game_chapters skips
    the malformed candidate and raises UserFacingError(timeline_empty) rather than bare ValidationError."""
    video = tmp_path / "game.mp4"
    video.write_bytes(b"fake")

    _patch_game_chapters_io(
        monkeypatch,
        events_payload=[{"before": 10, "after": 20, "objective": None, "evidence": "Degenerate clip"}],
    )

    prefs = SimpleNamespace(duration=0.0, language="zh")
    with pytest.raises(UserFacingError) as exc_info:
        cas.analyze_game_chapters(
            video=video,
            prefs=prefs,
            duration=60.0,
            instruction="",
            on_stage=None,
            window_start=0.0,
        )

    assert exc_info.value.code == "timeline_empty"


def test_visual_recovery_rescues_pydantic_validation_error_but_not_plain_value_error():
    """pydantic.ValidationError subclasses ValueError; recovery must rescue ValidationError
    while keeping plain ValueError non-rescuable."""
    policy = AnalysisRecoveryPolicy()

    with pytest.raises(ValidationError) as exc_info:
        Scene(id="bad-1", start=50.0, end=10.0)

    assert isinstance(exc_info.value, ValueError)
    assert policy.can_rescue_visual_local_quick_cut(exc_info.value) is True
    assert policy.can_rescue_visual_local_quick_cut(ValueError("invalid user parameter")) is False


# ---------------------------------------------------------------------------
# Target 2: PYTHON-FASTAPI-CH/CG/CF/CE — SQLite QueuePool + early db.close()
# ---------------------------------------------------------------------------


def test_sqlite_engine_kwargs_wave7_pool_headroom():
    kwargs = sqlite_engine_kwargs("sqlite:///tmp/autoclip_wave7.db")
    assert kwargs["pool_size"] == 8
    assert kwargs["max_overflow"] == 24
    assert kwargs["pool_timeout"] == 30
    assert kwargs["pool_recycle"] == 300


def test_studio_streaming_routes_close_db_before_media_io(monkeypatch, tmp_path):
    """Streaming and ffmpeg frame routes must release their SQLite session via db.close()
    BEFORE returning FileResponse or running ffmpeg I/O."""
    from backend.api.v1.studio_routes import editor_export, workspace

    media_file = tmp_path / "source.mp4"
    media_file.write_bytes(b"mp4bytes")

    events: list[str] = []

    class TrackingDB:
        def close(self):
            events.append("db.close")

    def fake_call(fn, *args, **kwargs):
        events.append("media_io")
        return fn(*args, **kwargs)

    fake_studio = SimpleNamespace(
        project_or_404=lambda pid, db: events.append("project_or_404"),
        call=fake_call,
        jobs=SimpleNamespace(source=lambda pid: media_file),
        store=SimpleNamespace(
            read=lambda pid: {
                "jobs": [{"job_id": "j1", "status": "completed", "draft_id": "d1", "title": "demo"}],
                "drafts": [{"id": "d1", "title": "demo"}],
            },
            directory=lambda pid: tmp_path,
        ),
    )

    monkeypatch.setattr(workspace, "_studio", lambda: fake_studio)
    monkeypatch.setattr(editor_export, "_studio", lambda: fake_studio)

    # 1. source_video
    events.clear()
    resp = workspace.source_video("proj-1", db=TrackingDB())
    assert Path(resp.path) == media_file
    assert events == ["project_or_404", "db.close", "media_io"]

    # 2. source_frame
    events.clear()
    monkeypatch.setattr("backend.services.studio.thumbnails.source_frame_at", lambda pid, t: b"jpeg")
    resp2 = workspace.source_frame("proj-1", t=1.5, db=TrackingDB())
    assert resp2.body == b"jpeg"
    assert events == ["project_or_404", "db.close", "media_io"]

    # 3. rendered_video
    out_dir = tmp_path / "output" / "studio"
    out_dir.mkdir(parents=True, exist_ok=True)
    rendered = out_dir / "j1.mp4"
    rendered.write_bytes(b"rendered")
    events.clear()
    resp3 = editor_export.rendered_video("proj-1", "j1", download=False, db=TrackingDB())
    assert Path(resp3.path) == rendered
    assert events[:2] == ["project_or_404", "db.close"]


# ---------------------------------------------------------------------------
# Target 3: production/timeline_empty + vision/provider_error rescue + Fail-Closed
# ---------------------------------------------------------------------------


def test_subtitle_analyze_rescues_timeline_empty():
    policy = AnalysisRecoveryPolicy()
    err = ContentPipelineFailure("ANALYZE", "模型未识别出有效片段", code="timeline_empty")
    assert policy.can_rescue_subtitle_analyze(err) is True


def test_visual_recovery_rescues_provider_error_from_studio_code(monkeypatch):
    """VisionRequestError or generic provider failure classified as studio_code='provider_error'
    must trigger local quick-cut rescue."""
    policy = AnalysisRecoveryPolicy()

    err_provider = VisionRequestError(
        "provider_error",
        "upstream openai vision returned 500 error",
        upstream_error_type="unknown",
    )
    assert policy.can_rescue_visual_local_quick_cut(err_provider) is True

    # Also verify studio_code fallback when direct_code/upstream_code are absent
    err_unclassified = RuntimeError("opaque upstream gateway failure")
    monkeypatch.setattr(
        "backend.services.studio.jobs_parts.recovery_policy.studio_error_code",
        lambda _err: "provider_error",
    )
    assert policy.can_rescue_visual_local_quick_cut(err_unclassified) is True

    err_conn = RuntimeError("connection reset by peer")
    err_conn.code = "connection"
    assert policy.can_rescue_visual_local_quick_cut(err_conn) is True

    err_upstream = RuntimeError("upstream gateway failure")
    err_upstream.code = "upstream_error"
    assert policy.can_rescue_visual_local_quick_cut(err_upstream) is True


@pytest.mark.parametrize(
    "status,code,msg",
    [
        (401, "authentication", "Invalid API key"),
        (402, "insufficient_quota", "Insufficient quota"),
        (403, "authentication", "Forbidden"),
        (400, "vision_unsupported", "Model does not support image input"),
    ],
)
def test_visual_recovery_remains_fail_closed_for_hard_stops(status, code, msg):
    policy = AnalysisRecoveryPolicy()
    err = VisionRequestError(code, msg, http_status=status)
    assert policy.can_rescue_visual_local_quick_cut(err) is False
