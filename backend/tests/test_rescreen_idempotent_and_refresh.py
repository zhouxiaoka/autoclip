"""Regression tests for PR 2 (P1-4):
1. Idempotent retry while analysis/generation is running -> returns active run_id (0 HTTP 422/409).
2. Explicit fresh retry & PUT /plan while running -> cleanly cancels old run instead of HTTP 409.
3. Fast deduplicated `POST /studio/{pid}/rescreen` -> reuses persisted transcript (strictly 0 Whisper
   and 0 download calls), injects `exclude_ranges` + `angle_hint` into `editorial_v2`, filters
   overlapping prior ranges, and preserves existing drafts/exports.
4. Genuine input errors (e.g. missing transcript) still raise UserFacingError (HTTP 422).
"""
from __future__ import annotations

import pytest

from backend.core.failure_codes import UserFacingError
from backend.pipeline.editorial_v2 import engine as v2_engine
from backend.pipeline.editorial_v2.contracts import GenreEnvelope
from backend.pipeline.editorial_v2.prompts import build_compact_discovery_prompt, build_discovery_prompt
from backend.services.studio import jobs, store
from backend.services.studio.models import Draft, ImportOptions, Scene


def _setup_project_with_srt(tmp_path, monkeypatch, *, with_srt: bool = True):
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path))
    monkeypatch.setattr("backend.services.studio.readiness.ensure_analysis_usable", lambda: None)
    monkeypatch.setattr(jobs, "mark_project", lambda *a, **kw: None)

    pid = "proj-r2-rescreen"
    proj_dir = store.directory(pid)
    raw_dir = proj_dir / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    video = raw_dir / "input.mp4"
    video.write_bytes(b"fake-video")
    if with_srt:
        (raw_dir / "input.srt").write_text(
            "1\n00:00:00,000 --> 00:00:10,000\n第一段老观点，我们已经选过这个片段。\n\n"
            "2\n00:00:10,500 --> 00:00:25,000\n第一段老观点的结尾总结。\n\n"
            "3\n00:00:30,000 --> 00:00:45,000\n第二段全新话题，探讨 AI Agent 为什么会爆发。\n\n"
            "4\n00:00:45,500 --> 00:01:02,000\n因为工具调用和长记忆终于打通了闭环。\n",
            encoding="utf-8",
        )

    existing_draft = Draft(
        id="draft-old-1",
        title="旧片段",
        origin="content",
        scenes=[Scene(id="s1", start=0.0, end=25.0, label="旧片段")],
    ).model_dump()
    store.write(
        pid,
        {
            "schema_version": 2,
            "drafts": [existing_draft],
            "output_variants": [
                {
                    "id": "var-old-1",
                    "draft_id": "draft-old-1",
                    "strategy_id": "douyin",
                    "status": "completed",
                    "render_job_id": "job-old-1",
                }
            ],
            "jobs": [{"job_id": "job-old-1", "draft_id": "draft-old-1", "status": "completed"}],
            "generation": {"status": "completed", "requested_platforms": ["douyin"], "auto_start": True},
            "analysis": {"status": "completed", "phase": "production", "run_id": "run-initial-1"},
        },
    )
    return pid, video


def test_retry_while_running_is_idempotent_no_422_and_fresh_cancels_no_409(tmp_path, monkeypatch):
    pid, _video = _setup_project_with_srt(tmp_path, monkeypatch)
    submitted: list[tuple] = []

    class FakeExec:
        def submit(self, fn, *args, **kwargs):
            submitted.append((fn, args, kwargs))

    monkeypatch.setattr(jobs, "executor", FakeExec())
    monkeypatch.setattr(jobs, "_prepare_speaker_framing", lambda *a, **kw: None)

    # Mark analysis as actively running
    store.change(
        pid,
        lambda d: d["analysis"].update(
            status="running",
            phase="production",
            run_id="run-live-123",
            instance=store.INSTANCE,
        ),
    )

    opts = ImportOptions(auto_start=True, platforms=["douyin"])
    # 1. Non-fresh retry while running -> idempotently returns active run_id (0 422, 0 duplicate submit)
    returned_id = jobs.inspect_project(
        pid,
        opts,
        retry={"scope": "analysis", "key": "retry-key-1", "fresh": False},
    )
    assert returned_id == "run-live-123"
    assert len(submitted) == 0

    # 2. Same for scope='project' while generation is active -> returns active run_id (0 409)
    store.change(pid, lambda d: d["generation"].update(status="production", run_id="run-live-123"))
    returned_id2 = jobs.inspect_project(
        pid,
        opts,
        retry={"scope": "project", "key": "retry-key-2", "fresh": False},
    )
    assert returned_id2 == "run-live-123"
    assert len(submitted) == 0

    # 3. Explicit fresh=True retry while running -> cancels active run cleanly and starts new run (0 409/422)
    cancelled: list[str] = []
    orig_cancel = jobs.cancel_project

    def spy_cancel(project_id: str):
        cancelled.append(project_id)
        return orig_cancel(project_id)

    monkeypatch.setattr(jobs, "cancel_project", spy_cancel)
    new_run_id = jobs.inspect_project(
        pid,
        opts,
        retry={"scope": "project", "key": "retry-key-3", "fresh": True},
    )
    assert cancelled == [pid]
    assert new_run_id and new_run_id != "run-live-123"
    assert len(submitted) == 1


def test_editorial_v2_prompts_and_engine_exclude_prior_ranges():
    env = GenreEnvelope(
        genre="monologue_insight",
        soft_min_sec=20.0,
        sweet_spot_sec=(30.0, 90.0),
        safety_max_sec=300.0,
        topics_hint=(2, 6),
    )
    full = build_discovery_prompt(
        "monologue_insight",
        env,
        count_lo=2,
        count_hi=4,
        exclude_ranges=[(0.0, 25.0), (60.0, 95.0)],
        angle_hint="优先挑选开头前 3 秒更有冲突感的强钩子段落",
    )
    compact = build_compact_discovery_prompt(
        "monologue_insight",
        env,
        count_lo=2,
        count_hi=4,
        exclude_ranges=[(0.0, 25.0)],
        angle_hint="换个话题",
    )
    assert "00:00–00:25" in full and "01:00–01:35" in full
    assert "排重换一批要求" in full and "强钩子段落" in full
    assert "00:00–00:25" in compact and "换个话题" in compact


def test_rescreen_project_reuses_transcript_zero_whisper_and_deduplicates(tmp_path, monkeypatch):
    pid, _video = _setup_project_with_srt(tmp_path, monkeypatch, with_srt=True)

    # Strictly forbid Whisper & download during rescreen!
    def forbid(*_a, **_kw):
        raise AssertionError("rescreen must NEVER invoke Whisper or video download")

    monkeypatch.setattr("backend.utils.speech_recognizer.SpeechRecognizer.generate_subtitle", forbid)
    monkeypatch.setattr(jobs, "download", forbid)

    # Capture what exclude_ranges & angle_hint are passed into find_editorial_clips
    captured: dict = {}

    def fake_find_editorial_clips(srt_entries, call, **kwargs):
        captured["srt_count"] = len(srt_entries)
        captured["exclude_ranges"] = kwargs.get("exclude_ranges")
        captured["angle_hint"] = kwargs.get("angle_hint")
        return [
            {
                "id": "clip-new-1",
                "start_time": "00:00:30,000",
                "end_time": "00:01:02,000",
                "generated_title": "AI Agent 为什么现在才真正爆发",
                "recommend_reason": "观点鲜明且避开了旧片段",
                "final_score": 0.91,
            }
        ]

    monkeypatch.setattr(v2_engine, "find_editorial_clips", fake_find_editorial_clips)

    class InlineExec:
        def submit(self, fn, *args, **kwargs):
            fn(*args, **kwargs)

    monkeypatch.setattr(jobs, "executor", InlineExec())

    # Even if an older run is still running, rescreen cancels it cleanly instead of 409
    store.change(pid, lambda d: d["analysis"].update(status="running", run_id="stale-run-9"))

    receipt = jobs.rescreen_project(pid, angle_hint="sharper_hook", direction="聚焦技术拐点")
    assert receipt["ok"] is True
    assert receipt["status"] == "running"
    assert receipt["reused_transcript"] is True
    assert receipt["excluded_count"] == 1
    assert receipt["rescreen_round"] == 2

    # Verified: reused persisted SRT (4 rows), auto-excluded old draft range (0, 25), passed angle hint
    assert captured["srt_count"] == 4
    assert captured["exclude_ranges"] == [(0.0, 25.0)]
    assert "强钩子" in captured["angle_hint"] and "聚焦技术拐点" in captured["angle_hint"]

    # Verified: old completed draft & export preserved, new draft & on_demand variant prepended
    final_state = store.read(pid)
    assert final_state["analysis"]["status"] == "completed"
    draft_ids = [d["id"] for d in final_state["drafts"]]
    assert "draft-old-1" in draft_ids
    assert any(d.get("rescreen_round") == 2 for d in final_state["drafts"])
    assert final_state["output_variants"][0]["status"] == "on_demand"
    assert any(v["id"] == "var-old-1" and v["status"] == "completed" for v in final_state["output_variants"])


def test_rescreen_project_without_transcript_still_raises_422_user_error(tmp_path, monkeypatch):
    pid, _video = _setup_project_with_srt(tmp_path, monkeypatch, with_srt=False)
    with pytest.raises(UserFacingError, match="字幕转写"):
        jobs.rescreen_project(pid)



def test_project_cancellation_bind_epoch_isolates_new_worker_from_prior_stop(tmp_path, monkeypatch):
    from backend.core import project_cancellation

    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path / "data"))
    pid = "proj_epoch_iso"
    (tmp_path / "data" / "projects" / pid / "metadata").mkdir(parents=True, exist_ok=True)

    # Simulate an old worker still bound when stop() fires, then a new worker binds concurrently.
    with project_cancellation.bind(pid):
        assert not project_cancellation.is_stopped(pid)
        project_cancellation.stop(pid)
        # Old worker sees stop immediately.
        assert project_cancellation.is_stopped(pid)

        # New worker enters bind while old worker is still draining (depth > 0).
        with project_cancellation.bind(pid):
            assert not project_cancellation.is_stopped(pid)
            # A *new* stop after the new worker started must stop the new worker too.
            project_cancellation.stop(pid)
            assert project_cancellation.is_stopped(pid)


def test_collect_existing_clip_ranges_handles_multi_scene_and_unordered():
    from backend.services.studio.jobs_parts.pipeline import _collect_existing_clip_ranges

    state = {
        "drafts": [
            {
                "id": "d1",
                "scenes": [
                    {"start": 50.0, "end": 75.0},
                    {"start": 10.0, "end": 30.0},
                ],
            }
        ]
    }
    ranges = _collect_existing_clip_ranges(state)
    assert (50.0, 75.0) in ranges
    assert (10.0, 30.0) in ranges


def test_run_rescreen_clips_preserves_plan_aspect(tmp_path, monkeypatch):
    from backend.services.studio import jobs, store
    from backend.services.studio.jobs_parts import pipeline as studio_pipeline

    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path / "data"))
    pid = "proj_rescreen_aspect"
    pdir = store.directory(pid)
    (pdir / "metadata").mkdir(parents=True, exist_ok=True)
    run_id = "run_aspect_1"
    store.write(
        pid,
        {
            "analysis": {"status": "running", "phase": "production", "run_id": run_id},
            "generation": {"status": "production", "run_id": run_id, "requested_platforms": ["douyin"]},
            "plan": {"confirmed_preferences": {"aspect": "portrait"}},
            "drafts": [],
            "output_variants": [],
        },
    )

    monkeypatch.setattr(
        "backend.pipeline.editorial_v2.engine.find_editorial_clips",
        lambda *a, **kw: [
            {
                "start_time": "00:00:10,000",
                "end_time": "00:00:35,000",
                "generated_title": "新观点片段",
                "final_score": 0.91,
            }
        ],
    )
    monkeypatch.setattr(jobs, "mark_project", lambda *a, **kw: None)

    studio_pipeline._run_rescreen_clips(
        pid,
        run_id,
        pdir / "source.mp4",
        [{"start_time": "00:00:00,000", "end_time": "00:00:40,000", "text": "hello"}],
        [],
        "",
        2,
        None,
    )
    updated = store.read(pid)
    assert len(updated["drafts"]) == 1
    assert updated["drafts"][0]["aspect"] == "portrait"
