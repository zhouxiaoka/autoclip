"""Regression tests for Studio job orchestration: render retry, metadata SRT resume, translation fallback, and zero-draft failure."""
from __future__ import annotations

import json
import time
from pathlib import Path
from types import SimpleNamespace

import pytest


def test_render_transient_file_lock_retries_once_and_completes(monkeypatch, tmp_path):
    """A single transient file-lock error during render_draft retries once instead of settling as failed/partial."""
    from backend.services.studio import jobs, store
    from backend.services.studio.models import Draft, Scene

    pid = "retry-render-proj"
    job_id = "job-1"
    draft = Draft(id="d1", title="Demo", scenes=[Scene(id="s1", start=0.0, end=5.0)])
    video = tmp_path / "input.mp4"
    video.write_bytes(b"fake")

    state = {
        "drafts": [draft.model_dump()],
        "jobs": [{"job_id": job_id, "draft_id": "d1", "status": "queued", "percent": 0}],
        "output_variants": [{"id": "v1", "draft_id": "d1", "render_job_id": job_id, "status": "queued"}],
        "generation": {"status": "rendering"},
    }
    monkeypatch.setattr(store, "read", lambda p: state)
    monkeypatch.setattr(store, "change", lambda p, fn: fn(state))
    monkeypatch.setattr(store, "mark_render_finished", lambda p, j: None)
    monkeypatch.setattr(jobs, "source", lambda p: video)
    monkeypatch.setattr(jobs, "_design_covers", lambda *a, **k: None)
    monkeypatch.setattr(jobs, "_sync_variant_status", lambda p, j, st, err=None: state["output_variants"][0].update(status=st))
    monkeypatch.setattr(time, "sleep", lambda _s: None)

    calls = []

    def flaky_render(*args, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            err = PermissionError("file in use")
            err.winerror = 32  # type: ignore[attr-defined]
            raise err
        return {"filename": "out.mp4", "duration": 5.0}

    monkeypatch.setattr(jobs, "render_draft", flaky_render)
    jobs._render(pid, draft, job_id)

    assert len(calls) == 2
    assert state["jobs"][0]["status"] == "completed"
    assert state["output_variants"][0]["status"] == "completed"


def test_pipeline_resume_reuses_transcribed_srt_in_metadata_and_clears_on_fresh(tmp_path):
    """Transcribed projects write SRT to metadata/{stem}.srt; resume must detect it and fresh redo must clear it."""
    from backend.services.studio import pipeline_resume

    raw_dir = tmp_path / "raw"
    meta_dir = tmp_path / "metadata"
    raw_dir.mkdir()
    meta_dir.mkdir()
    video = raw_dir / "source_clip.mp4"
    video.write_bytes(b"video-bytes")
    meta_srt = meta_dir / "source_clip.srt"
    meta_srt.write_text("1\n00:00:00,000 --> 00:00:05,000\n你好，这是一句完整台词。\n", encoding="utf-8")
    (meta_dir / "step4_titles.json").write_text(
        json.dumps([{"id": "1", "start_time": "00:00:00,000", "end_time": "00:00:05,000", "generated_title": "开场"}]),
        encoding="utf-8",
    )
    pipeline_resume.write_stamp(meta_dir, video=video, extra={"srt_origin": "asr"})

    decision = pipeline_resume.decide_resume(
        video=video,
        srt=None,
        metadata_dir=meta_dir,
        fresh=False,
        clips_only=True,
    )
    assert decision["skip_transcription"] is True
    assert decision["resumed_from"] == "step4"
    assert decision["start_step"] == "done"
    assert decision.get("srt_path") == str(meta_srt)

    # Fresh redo must delete generated metadata SRT while preserving any user-attached raw/input.srt.
    attached = raw_dir / "input.srt"
    attached.write_text("1\n00:00:00,000 --> 00:00:02,000\n用户上传字幕\n", encoding="utf-8")
    pipeline_resume.write_stamp(meta_dir, video=video, extra={"srt_origin": "attached"})
    pipeline_resume.clear_pipeline_cache(meta_dir, raw_dir=raw_dir)
    assert not meta_srt.exists()
    assert attached.exists()


def test_translation_step_budget_timeout_keeps_source_captions_when_parent_budget_remains(monkeypatch):
    """When the 300s translation step cap expires but parent job budget remains, keep source captions with warning."""
    from backend.core import job_budget
    from backend.services.studio import render

    entries = [{"start": 0.0, "end": 2.0, "text": "原始中文字幕"}]
    warnings: list[str] = []

    def slow_translate(prompt, payload):
        raise job_budget.JobDurationExceeded()

    monkeypatch.setattr(render, "text_json", slow_translate)

    # Parent budget still has plenty of time -> degrade cleanly to original subtitles.
    with job_budget.bound_clip_job(1200):
        hook = render._translate_hook_and_cues("en", "原标题", entries, warnings)
    assert hook == "原标题"
    assert entries[0]["text"] == "原始中文字幕"
    assert warnings

    # Parent budget itself expired -> must still propagate JobDurationExceeded.
    now = [100.0]
    monkeypatch.setattr(job_budget.time, "monotonic", lambda: now[0])

    def exhaust_parent(prompt, payload):
        now[0] += 600.0
        raise job_budget.JobDurationExceeded()

    monkeypatch.setattr(render, "text_json", exhaust_parent)
    with job_budget.bound_clip_job(60), pytest.raises(job_budget.JobDurationExceeded):
        render._translate_hook_and_cues("en", "原标题", entries, [])


def test_manual_content_goal_with_zero_drafts_fails_with_timeline_empty(monkeypatch, tmp_path):
    """Manual confirmed content goal that yields 0 drafts (e.g. excluded by source_window) must fail, not complete."""
    from backend.services.studio import intelligence, jobs, store

    pid = "manual-zero-draft"
    video = tmp_path / "input.mp4"
    video.write_bytes(b"fake")
    plan = {
        "id": "plan-1",
        "confirmed_analysis": "subtitle",
        "selected_goals": ["content"],
        "preferences": {"goal": "content", "language": "zh", "aspect": "portrait", "duration": 30},
        "confirmed_preferences": {"goal": "content", "language": "zh", "aspect": "portrait", "duration": 30},
        "overrides": {"source_window": {"start": 100.0, "end": 200.0}},
    }
    state = {
        "plan": plan,
        "drafts": [],
        "analysis": {"status": "running", "phase": "production", "run_id": "r1"},
        "generation": {"status": "production", "attempt_id": "a1"},
    }
    monkeypatch.setattr(store, "read", lambda p: state)
    monkeypatch.setattr(store, "change", lambda p, fn: fn(state))
    monkeypatch.setattr(jobs, "source", lambda p: video)
    monkeypatch.setattr(jobs, "mark_project", lambda *a, **k: None)
    monkeypatch.setattr(intelligence, "_probe", lambda _v: {"duration": 300.0})
    monkeypatch.setattr(
        jobs,
        "run_content",
        lambda *a, **k: [{"id": "1", "start_time": "00:00:05,000", "end_time": "00:00:35,000", "generated_title": "窗口外"}],
    )

    jobs._produce_selected(pid, plan)

    assert state["analysis"]["status"] == "failed"
    assert state["analysis"]["error_code"] == "timeline_empty"
