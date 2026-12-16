"""Regression tests for Wave 6 PR A (P0-1 through P0-4 reliability fixes)."""
from __future__ import annotations

import logging
from pathlib import Path
from types import SimpleNamespace

from backend.services import sensevoice_runtime
from backend.services.studio import intelligence, jobs, restart_recovery
from backend.services.studio.jobs_parts import content_analysis

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_p0_1_update_is_auto_resumable_and_non_crash_classifier():
    assert "update" not in restart_recovery._AUTO_RESUME_SKIP_REASONS
    assert "user_quit" in restart_recovery._AUTO_RESUME_SKIP_REASONS
    assert restart_recovery.is_non_crash_restart("user_quit") is True
    assert restart_recovery.is_non_crash_restart("update") is True
    assert restart_recovery.is_non_crash_restart("crash") is False
    assert restart_recovery.is_non_crash_restart(None) is False

    # Verify Tauri watchdog uses monotonic Instant wake detection and explicit exit:handle_lost fallback
    rs = (REPO_ROOT / "src-tauri" / "src" / "backend_manager.rs").read_text(encoding="utf-8")
    assert "last_mono_tick" in rs
    assert 'record_crash_exit(dir, &instance_id, "exit:handle_lost")' in rs


def test_p0_2_salvage_srt_respects_source_window_and_falls_back_to_visual_quick_cut(tmp_path: Path, monkeypatch):
    video = tmp_path / "input.mp4"
    video.write_bytes(b"fake-mp4")
    # Write SRT with cues ONLY at 0..5s, while source_window is 30..80s -> SRT slice inside window is empty
    (tmp_path / "input.srt").write_text(
        "1\n00:00:01,000 --> 00:00:04,000\nIntro line outside window.\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(intelligence, "_probe", lambda _v: {"duration": 90.0, "audio": True})
    prefs = SimpleNamespace(aspect="portrait", goal="content")
    plan = {"overrides": {"source_window": {"start": 30.0, "end": 80.0}, "goal": "content"}}

    drafts = content_analysis._salvage_srt_local_quick_cut_drafts("proj-p0-2", video, prefs, plan, 90.0)
    assert drafts, "must fall back to visual local_quick_cut when window-filtered SRT yields 0 drafts"
    for d in drafts:
        for sc in d.get("scenes") or []:
            assert sc["start"] >= 30.0 - 0.1 and sc["end"] <= 80.0 + 0.1


def test_p0_2_visual_route_empty_drafts_falls_back_to_visual_quick_cut(tmp_path: Path, monkeypatch):
    video = tmp_path / "input.mp4"
    video.write_bytes(b"fake-mp4")
    monkeypatch.setattr(jobs.intelligence, "ready", lambda: True)
    monkeypatch.setattr(jobs.intelligence, "_probe", lambda _v: {"duration": 60.0, "audio": True})
    monkeypatch.setattr(jobs, "analyze", lambda *a, **k: ([], {}))
    monkeypatch.setattr(jobs, "make_drafts", lambda *a, **k: [])

    plan = {
        "recommended_analysis": "visual",
        "preferences": {"goal": "highlight", "aspect": "portrait"},
        "overrides": {"goal": "highlight"},
    }
    drafts, _events, coverage = content_analysis._content_drafts("proj-p0-2-vis", plan, video)
    assert drafts, "visual route must rescue empty drafts via _build_visual_local_quick_cut_drafts"
    assert plan.get("fallback_origin") == "local_quick_cut"
    assert coverage.get("rescued") is True


def test_p0_3_rescuable_visual_codes_and_non_vision_errors_and_stage_relaxation():
    # Rescuable visual codes now include output_truncated, rate_limited, timeout
    for code in ("invalid_response", "upstream_unavailable", "provider_error", "output_truncated", "rate_limited", "timeout"):
        assert content_analysis._should_rescue_visual_with_local_quick_cut(
            intelligence.VisionRequestError(code, f"err:{code}")
        ) is True

    # Non-VisionRequestError transient upstream failure (e.g. generic RuntimeError with code/http_status or TimeoutError)
    generic_503 = RuntimeError("upstream 503")
    generic_503.http_status = 503  # type: ignore[attr-defined]
    assert content_analysis._should_rescue_visual_with_local_quick_cut(generic_503) is True
    assert content_analysis._should_rescue_visual_with_local_quick_cut(TimeoutError("read timed out")) is True

    # ValueError / auth / quota / vision_unsupported must still NOT rescue
    assert content_analysis._should_rescue_visual_with_local_quick_cut(ValueError("silent")) is False
    assert content_analysis._should_rescue_visual_with_local_quick_cut(
        intelligence.VisionRequestError("authentication", "401", http_status=401)
    ) is False

    # Subtitle rescue stage relaxed beyond ANALYZE to HIGHLIGHT/PRODUCTION
    err_prod = jobs.ContentPipelineFailure("PRODUCTION", "ollama 500", code="provider_error")
    err_prod.http_status = 500
    assert content_analysis._should_rescue_subtitle_analyze_with_local_quick_cut(err_prod) is True


def test_p0_4_transcription_empty_allows_content_goal_visual_fallback_and_sensevoice_prepare_logs_warning(
    tmp_path: Path, monkeypatch, caplog
):
    video = tmp_path / "input.mp4"
    video.write_bytes(b"fake-mp4")
    monkeypatch.setattr(jobs.intelligence, "_probe", lambda _v: {"duration": 45.0, "audio": True})
    monkeypatch.setattr(jobs.intelligence, "source_frame_analysis_allowed", lambda: True)
    monkeypatch.setattr(jobs.intelligence, "ready", lambda: True)

    err = jobs.ContentPipelineFailure("SUBTITLE", "empty transcript", code="transcription_empty")
    plan = {"overrides": {"goal": "content"}, "analysis_preferences": {"analysis_mode": "auto"}}
    assert content_analysis._can_fallback_subtitle_to_visual(err, plan, video) is True

    # SenseVoice start_prepare failure logs WARNING (not ERROR) so Sentry LoggingIntegration stays quiet
    class _DummyLock:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    monkeypatch.setattr(sensevoice_runtime, "operation", lambda: _DummyLock())
    monkeypatch.setattr(sensevoice_runtime, "_state", lambda *a, **k: None)
    monkeypatch.setattr(sensevoice_runtime, "status", lambda: {"status": "installing"})
    monkeypatch.setattr(sensevoice_runtime, "_prepare", lambda: (_ for _ in ()).throw(RuntimeError("pip timeout")))

    started_threads = []
    orig_thread = sensevoice_runtime.threading.Thread

    class _SyncThread:
        def __init__(self, target, daemon=True):
            self._target = target

        def start(self):
            started_threads.append(self._target)
            self._target()

    monkeypatch.setattr(sensevoice_runtime.threading, "Thread", _SyncThread)
    with caplog.at_level(logging.WARNING, logger=sensevoice_runtime.__name__):
        sensevoice_runtime.start_prepare()
    monkeypatch.setattr(sensevoice_runtime.threading, "Thread", orig_thread)
    assert started_threads
    assert any(r.levelno == logging.WARNING for r in caplog.records)
    assert not any(r.levelno >= logging.ERROR for r in caplog.records)
