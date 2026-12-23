"""Regressions from the PR #1335 CI/CodeRabbit review."""
from __future__ import annotations

import asyncio
from pathlib import Path

import pysrt
import pytest

from backend.core.failure_codes import UserFacingError
from backend.services import simple_pipeline_adapter as pipeline
from backend.services import simple_progress, whisper_runtime
from backend.services.pipeline_adapter_parts.audio_window import _apply_source_window_to_srt
from backend.services.studio import (
    game_highlights,
    intelligence,
    jobs,
    planning,
    preflight,
    readiness,
    source_resolver,
    store,
)
from backend.services.studio.jobs_parts import content_analysis, recovery_policy
from backend.services.studio.models import Draft, ImportOptions, Scene
from backend.services.studio.subtitle_codec import (
    SUBTITLE_MAX_BYTES,
    SubtitleTooLarge,
    inspect_subtitle_bytes,
    subtitle_input_limit,
)


SRT = "1\n00:00:00,000 --> 00:00:05,000\nhello\n"


def _large_srt(path: Path, payload: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"1\n00:00:00,000 --> 00:00:05,000\n{payload}\n", encoding="utf-8")
    assert path.stat().st_size > SUBTITLE_MAX_BYTES
    return path


def _video(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"controlled-video")
    return path


def test_generated_subtitle_above_attachment_limit_is_usable_everywhere(tmp_path):
    subtitle = _large_srt(tmp_path / "metadata" / "input.srt", "a" * (SUBTITLE_MAX_BYTES + 64))
    video = _video(tmp_path / "raw" / "input.mp4")
    probe = preflight.MaterialProbe(preflight.ProbeState.READABLE, video, 60.0, True)
    settings = preflight.SettingsSnapshot("whisper_local", "whisper_not_installed", False, "subtitle", False)
    inputs = preflight.ResolvedInputs(video, subtitle, entry="content")
    assert inputs.srt_available is True
    assert preflight.preflight(inputs, probe=probe, settings=settings).ok is True

    draft = Draft(id="d1", title="t", scenes=[Scene(id="s1", start=0, end=5)])
    destination = tmp_path / "output" / "source-clip.srt"
    import importlib
    render_export = importlib.import_module("backend.services.studio.jobs_parts.render_export")
    assert render_export._clip_aligned_subtitle(subtitle, draft, destination) == destination
    assert pysrt.open(str(destination), encoding="utf-8")[0].text.startswith("a")


def test_clip_aligned_subtitle_strips_non_speech_tags(tmp_path):
    subtitle = tmp_path / "source.srt"
    subtitle.write_text(
        "1\n00:00:00,000 --> 00:00:05,000\n[music] Hello ♪\n",
        encoding="utf-8",
    )
    draft = Draft(id="d1", title="t", scenes=[Scene(id="s1", start=0, end=5)])
    destination = tmp_path / "aligned.srt"
    import importlib
    render_export = importlib.import_module("backend.services.studio.jobs_parts.render_export")
    assert render_export._clip_aligned_subtitle(subtitle, draft, destination) == destination
    assert "Hello" in destination.read_text(encoding="utf-8")
    assert "[music]" not in destination.read_text(encoding="utf-8")


def test_clip_aligned_subtitle_clamps_to_frame_aligned_scene_end(tmp_path):
    subtitle = tmp_path / "source.srt"
    subtitle.write_text(
        "1\n00:00:00,000 --> 00:00:02,000\nlong cue\n",
        encoding="utf-8",
    )
    draft = Draft(
        id="d1",
        title="t",
        scenes=[
            Scene(id="s1", start=0, end=0.11),
            Scene(id="s2", start=0.11, end=1.0),
        ],
    )
    destination = tmp_path / "aligned.srt"
    import importlib
    render_export = importlib.import_module("backend.services.studio.jobs_parts.render_export")
    assert render_export._clip_aligned_subtitle(subtitle, draft, destination) == destination
    rows = pysrt.open(str(destination), encoding="utf-8")
    assert rows[0].end.ordinal == 100
    assert rows[1].start.ordinal == 100


def test_clip_source_candidates_falls_back_to_next_usable_file(tmp_path):
    missing = tmp_path / "missing.srt"
    invalid = tmp_path / "invalid.srt"
    invalid.write_bytes(b"not a subtitle")
    usable = tmp_path / "usable.srt"
    usable.write_text("1\n00:00:00,000 --> 00:00:05,000\nusable\n", encoding="utf-8")
    draft = Draft(id="d1", title="t", scenes=[Scene(id="s1", start=0, end=5)])
    destination = tmp_path / "output" / "source-clip.srt"
    import importlib
    render_export = importlib.import_module("backend.services.studio.jobs_parts.render_export")
    assert render_export._clip_first_usable_subtitle(
        [missing, invalid, usable], draft, destination
    ) == destination
    assert "usable" in destination.read_text(encoding="utf-8")


def test_recovery_policy_uses_generated_limit_and_rejects_invalid_subtitle(tmp_path, monkeypatch):
    video = _video(tmp_path / "video.mp4")
    subtitle = _large_srt(tmp_path / "metadata" / "input.srt", "a" * (SUBTITLE_MAX_BYTES + 64))
    monkeypatch.setattr(content_analysis, "_resolve_project_srt", lambda *_: subtitle)
    error = UserFacingError("vision unavailable", code="vision_unavailable_subtitle_fallback")
    policy = recovery_policy.DEFAULT_RECOVERY_POLICY
    assert policy.can_fallback_visual_to_subtitle(
        error, video, {"analysis_preferences": {"analysis_mode": "auto"}}, "p1"
    ) is True

    monkeypatch.setattr(content_analysis, "_resolve_project_srt", lambda *_: None)
    (video.parent / "input.srt").write_bytes(b"not a subtitle")
    monkeypatch.setattr(intelligence, "_probe", lambda *_: {"audio": True})
    monkeypatch.setattr(readiness, "transcription_check", lambda: {"ok": False})
    assert policy.can_fallback_visual_to_subtitle(
        error, video, {"analysis_preferences": {"analysis_mode": "auto"}}
    ) is False


def test_resolver_duration_skips_non_overlapping_candidates(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("AUTOCLIP_DESKTOP_MODE", "1")
    video = _video(tmp_path / "source" / "movie.mp4")
    project = tmp_path / "projects" / "p1"
    raw = project / "raw" / "input.srt"
    raw.parent.mkdir(parents=True)
    raw.write_text("1\n00:02:00,000 --> 00:02:05,000\noutside\n", encoding="utf-8")
    sibling = video.with_suffix(".srt")
    sibling.write_text(SRT, encoding="utf-8")

    assert source_resolver.resolve_subtitle("p1", video, duration=30) == sibling
    assert source_resolver.resolve_subtitle("p1", video) == raw


def test_recovery_policy_skips_subtitle_that_does_not_overlap_video(tmp_path, monkeypatch):
    video = _video(tmp_path / "video.mp4")
    subtitle = tmp_path / "metadata" / "input.srt"
    subtitle.parent.mkdir(parents=True)
    subtitle.write_text("1\n00:02:00,000 --> 00:02:05,000\noutside\n", encoding="utf-8")
    monkeypatch.setattr(content_analysis, "_resolve_project_srt", lambda *a, **k: subtitle)
    monkeypatch.setattr(intelligence, "_probe", lambda *_: {"duration": 30.0, "audio": True})
    monkeypatch.setattr(readiness, "transcription_check", lambda: {"ok": False})
    error = UserFacingError("vision unavailable", code="vision_unavailable_subtitle_fallback")
    assert recovery_policy.DEFAULT_RECOVERY_POLICY.can_fallback_visual_to_subtitle(
        error, video, {"analysis_preferences": {"analysis_mode": "auto"}}, "p1"
    ) is False


def test_planning_recommend_does_not_reset_process_wide_limiter(tmp_path, monkeypatch):
    video = _video(tmp_path / "video.mp4")
    monkeypatch.setattr(planning.analysis_preferences, "load", lambda: planning.analysis_preferences.AnalysisPreferences(analysis_mode="subtitle"))
    monkeypatch.setattr(planning.intelligence, "_probe", lambda *_: {"duration": 20, "width": 1920, "height": 1080})
    monkeypatch.setattr(planning, "_require_local_transcription", lambda *a, **k: None)
    monkeypatch.setattr(planning, "_subtitle_blockers", lambda *a, **k: (False, False))
    monkeypatch.setattr(planning, "_local_recommendation", lambda *a, **k: ({}, planning.Recommendation(
        content_type="talk", goal="content", reason="talk", confidence=.8,
        aspect="original", duration=30, suggested_goals=["content"],
    )))
    import backend.pipeline.concurrency as concurrency
    called = []
    monkeypatch.setattr(concurrency, "reset_limiter", lambda: called.append(True))
    planning.recommend(video, ImportOptions())
    assert called == []


@pytest.mark.parametrize("encoding", ["utf-8", "utf-16", "utf-16-le"])
def test_commentary_rows_use_shared_codec_for_utf16(tmp_path, encoding):
    subtitle = tmp_path / "input.srt"
    if encoding == "utf-16-le":
        subtitle.write_bytes(SRT.encode(encoding))
    else:
        subtitle.write_text(SRT, encoding=encoding)
    assert game_highlights._commentary_rows(subtitle, 30) == [(0.0, 5.0, "hello")]


def test_codec_checks_canonical_limit_after_utf16_candidate_is_valid():
    # The UTF-8 misdecode of this BOM-less UTF-16 file contains NULs and
    # exceeds 2 MiB before parsing; only the parsed UTF-16 text is canonical.
    text = "1\n00:00:00,000 --> 00:00:05,000\n" + ("a" * (SUBTITLE_MAX_BYTES // 2 + 100)) + "\n"
    raw = text.encode("utf-16-le")
    assert len(raw) > SUBTITLE_MAX_BYTES
    with pytest.raises(SubtitleTooLarge):
        inspect_subtitle_bytes(raw, max_bytes=SUBTITLE_MAX_BYTES // 2)
    assert inspect_subtitle_bytes(raw, max_bytes=SUBTITLE_MAX_BYTES).cues[0].text.startswith("a")
    small = "1\n00:00:00,000 --> 00:00:05,000\nhello\n"
    assert inspect_subtitle_bytes(small.encode("utf-16-le")).cues[0].text == "hello"


def test_source_resolver_skips_invalid_project_candidate_and_uses_sibling(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("AUTOCLIP_DESKTOP_MODE", "1")
    video = _video(tmp_path / "source" / "movie.mp4")
    sibling = tmp_path / "source" / "movie.srt"
    sibling.write_text(SRT, encoding="utf-8")
    project_raw = tmp_path / "projects" / "p1" / "raw"
    project_raw.mkdir(parents=True)
    (project_raw / "input.srt").write_bytes(b"not a subtitle")
    assert source_resolver.resolve_subtitle("p1", video) == sibling


def test_sibling_subtitle_tries_all_matching_candidates_in_priority_order(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path))
    folder = tmp_path / "source"
    folder.mkdir()
    video = folder / "movie.mp4"
    bad = folder / "movie.srt"
    good = folder / "fallback.srt"
    video.write_bytes(b"video")
    bad.write_bytes(b"not a subtitle")
    good.write_text(SRT, encoding="utf-8")
    monkeypatch.setattr(source_resolver, "_sibling_candidates", lambda _: [bad, good])
    assert source_resolver.sibling_subtitle(video) == good
    assert source_resolver.resolve_subtitle("p1", video) == good


def test_audio_window_decodes_bomless_utf16_without_mutating_source(tmp_path):
    source = tmp_path / "input.srt"
    source.write_bytes(
        ("1\n00:00:00,000 --> 00:00:05,000\nearly\n\n"
         "2\n00:01:40,000 --> 00:01:50,000\nmid\n").encode("utf-16-le")
    )
    before = source.read_bytes()
    out = _apply_source_window_to_srt(source, 50, 120, dest=tmp_path / "window.srt")
    assert pysrt.open(str(out), encoding="utf-8")[0].text == "mid"
    assert source.read_bytes() == before


def test_project_path_rejects_traversal_without_creating_outside(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path / "data"))
    with pytest.raises(Exception):
        source_resolver.project_subtitle_path("../escape")
    assert not (tmp_path / "escape").exists()


@pytest.mark.parametrize("desktop", [False, True])
def test_sibling_scan_gate_and_symlink_rejection(tmp_path, monkeypatch, desktop):
    folder = tmp_path / "source"
    folder.mkdir()
    video = folder / "movie.mp4"
    sibling = folder / "movie.srt"
    video.write_bytes(b"video")
    sibling.write_text(SRT, encoding="utf-8")
    monkeypatch.delenv("AUTOCLIP_MODE", raising=False)
    monkeypatch.setenv("AUTOCLIP_DESKTOP_MODE", "1" if desktop else "0")
    expected = sibling if desktop else None
    assert source_resolver.sibling_subtitle(video) == expected

    if desktop:
        link = folder / "movie.SRT"
        try:
            link.symlink_to(sibling)
        except OSError:
            pytest.skip("symlink unavailable")
        sibling.unlink()
        assert source_resolver.sibling_subtitle(video) is None


def test_stage_for_gate_bounds_subtitle_read():
    from fastapi import HTTPException, UploadFile
    import io
    from backend.api.v1 import projects

    class Bounded(io.BytesIO):
        def __init__(self, payload):
            super().__init__(payload)
            self.requested = []
        def read(self, size=-1):
            self.requested.append(size)
            return super().read(size)

    stream = Bounded(b"x" * (subtitle_input_limit() + 1))
    upload = UploadFile(filename="big.srt", file=stream)
    with pytest.raises(HTTPException):
        asyncio.run(projects._stage_for_gate(UploadFile(filename="v.mp4", file=io.BytesIO(b"v")), srt_file=upload))
    assert stream.requested == [subtitle_input_limit() + 1]


def test_stage_for_gate_accepts_utf16_below_normalized_limit(tmp_path, monkeypatch):
    from fastapi import UploadFile
    import io
    from backend.api.v1 import projects

    text = (
        "1\n00:00:00,000 --> 00:00:05,000\n"
        + ("a" * (SUBTITLE_MAX_BYTES // 2 + 1024))
        + "\n"
    )
    raw = text.encode("utf-16")
    assert len(raw) > SUBTITLE_MAX_BYTES
    staged = tmp_path / "staged.mp4"
    async def fake_stage(video_file, first_chunk, ext, *, subtitle_bytes, route):
        assert len(subtitle_bytes) < SUBTITLE_MAX_BYTES
        return staged

    monkeypatch.setattr(projects, "stage_for_gate", fake_stage)
    result = asyncio.run(
        projects._stage_for_gate(
            UploadFile(filename="video.mp4", file=io.BytesIO(b"video")),
            srt_file=UploadFile(filename="captions.srt", file=io.BytesIO(raw)),
        )
    )
    assert result == (staged, text.encode("utf-8"))


def test_fresh_failure_keeps_cache_and_stamp(tmp_path, monkeypatch):
    from backend.core import path_utils
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(path_utils, "get_project_directory", lambda _: tmp_path)
    metadata = tmp_path / "metadata"
    metadata.mkdir(parents=True)
    video = _video(tmp_path / "raw" / "input.mp4")
    from backend.services.studio import pipeline_resume
    pipeline_resume.write_stamp(metadata, video=video, extra={"srt_origin": "attached_sibling"})
    cached = metadata / "step4_titles.json"
    cached.write_text('[{"id":"cached"}]', encoding="utf-8")
    store.directory("p1").mkdir(parents=True, exist_ok=True)
    store.write("p1", {"drafts": [], "events": [], "jobs": [], "analysis": {"status": "running"}, "output_variants": []})
    monkeypatch.setattr(pipeline, "clear_progress", lambda *a: None)
    monkeypatch.setattr(pipeline, "emit_progress", lambda *a, **k: None)
    monkeypatch.setattr(simple_progress, "emit_progress", lambda *a, **k: None)
    monkeypatch.setattr(pipeline, "_plan_source_window", lambda _: None)
    monkeypatch.setattr(preflight, "probe_material", lambda p: preflight.MaterialProbe(preflight.ProbeState.UNREADABLE, p))
    adapter = pipeline.SimplePipelineAdapter("p1", "t1")
    monkeypatch.setattr(adapter, "_prompt_files", lambda _: {})
    result = asyncio.run(adapter.process_project_sync(str(video), "", clips_only=True, fresh=True))
    assert result["status"] == "failed"
    assert cached.exists()
    assert pipeline_resume.read_stamp(metadata) is not None


def test_fresh_cancellation_keeps_cache_and_stamp(tmp_path, monkeypatch):
    from backend.core import path_utils
    from backend.core import project_cancellation
    from backend.core.project_cancellation import JobStopped

    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(path_utils, "get_project_directory", lambda _: tmp_path)
    metadata = tmp_path / "metadata"
    metadata.mkdir(parents=True)
    video = _video(tmp_path / "raw" / "input.mp4")
    from backend.services.studio import pipeline_resume
    pipeline_resume.write_stamp(metadata, video=video)
    cached = metadata / "step4_titles.json"
    cached.write_text('[{"id":"cached"}]', encoding="utf-8")
    store.directory("p1").mkdir(parents=True, exist_ok=True)
    store.write("p1", {"drafts": [], "events": [], "jobs": [], "analysis": {"status": "running"}, "output_variants": []})
    monkeypatch.setattr(pipeline, "clear_progress", lambda *a: None)
    monkeypatch.setattr(pipeline, "emit_progress", lambda *a, **k: None)
    monkeypatch.setattr(simple_progress, "emit_progress", lambda *a, **k: None)
    monkeypatch.setattr(pipeline, "_plan_source_window", lambda _: None)
    real_checkpoint = project_cancellation.checkpoint
    calls = {"count": 0}
    def cancel_at_second_check(*a, **k):
        calls["count"] += 1
        if calls["count"] == 2:
            raise JobStopped()
        return real_checkpoint(*a, **k)

    monkeypatch.setattr(preflight, "probe_material", lambda p: preflight.MaterialProbe(preflight.ProbeState.READABLE, p, 60, True))
    monkeypatch.setattr(preflight, "snapshot_settings", lambda: preflight.SettingsSnapshot("whisper_local", None, True, "subtitle", False))
    monkeypatch.setattr(project_cancellation, "checkpoint", cancel_at_second_check)
    adapter = pipeline.SimplePipelineAdapter("p1", "t1")
    monkeypatch.setattr(adapter, "_prompt_files", lambda _: {})
    monkeypatch.setattr(adapter, "_preflight_llm", lambda: None)
    with pytest.raises(JobStopped):
        asyncio.run(adapter.process_project_sync(str(video), "", clips_only=True, fresh=True))
    assert cached.exists()
    assert pipeline_resume.read_stamp(metadata) is not None


def test_run_content_excludes_generated_srt_after_source_change(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path))
    video = _video(tmp_path / "raw" / "input.mp4")
    raw = tmp_path / "raw" / "input.srt"
    raw.write_text(SRT, encoding="utf-8")
    generated = tmp_path / "metadata" / "input.srt"
    generated.parent.mkdir(parents=True)
    generated.write_text(SRT, encoding="utf-8")
    seen = {}
    import backend.pipeline.runner as runner
    monkeypatch.setattr(runner, "process_video_pipeline", lambda **kw: seen.update(kw) or {"success": True, "result": {"result": {"titled_clips": [{"id": "1"}]}}})
    content_analysis.run_content("p1", video)
    assert seen["input_srt_path"] == str(raw)


def test_run_content_marks_explicit_sibling_origin(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("AUTOCLIP_DESKTOP_MODE", "1")
    video = _video(tmp_path / "raw" / "movie.mp4")
    sibling = tmp_path / "raw" / "movie.srt"
    sibling.write_text(SRT, encoding="utf-8")
    seen = {}
    import backend.pipeline.runner as runner
    monkeypatch.setattr(runner, "process_video_pipeline", lambda **kw: seen.update(kw) or {"success": True, "result": {"result": {"titled_clips": [{"id": "1"}]}}})
    content_analysis.run_content("p1", video)
    assert seen["input_srt_path"] == str(sibling)
    assert pipeline._infer_sibling_origin(video, seen["input_srt_path"], project_dir=tmp_path) == "attached_sibling"


def test_run_content_ignores_generated_srt_only_when_source_changed(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path))
    video = _video(tmp_path / "raw" / "input.mp4")
    generated = tmp_path / "metadata" / "input.srt"
    generated.parent.mkdir(parents=True)
    generated.write_text(SRT, encoding="utf-8")
    from backend.services.studio import pipeline_resume
    pipeline_resume.write_stamp(generated.parent, video=video, extra={"srt_origin": "asr"})
    video.write_bytes(b"changed-video-fingerprint")
    seen = {}
    import backend.pipeline.runner as runner
    monkeypatch.setattr(runner, "process_video_pipeline", lambda **kw: seen.update(kw) or {"success": True, "result": {"result": {"titled_clips": [{"id": "1"}]}}})
    content_analysis.run_content("p1", video)
    assert seen["input_srt_path"] is None


def test_adapter_marks_explicit_subtitle_reuse_when_resume_does_not_skip(tmp_path, monkeypatch):
    from backend.core import path_utils
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(path_utils, "get_project_directory", lambda _: tmp_path)
    project_dir = tmp_path / "metadata"
    project_dir.mkdir(parents=True)
    video = tmp_path / "raw" / "input.mp4"
    video.parent.mkdir(parents=True)
    video.write_bytes(b"video")
    subtitle = tmp_path / "raw" / "input.srt"
    subtitle.write_text(SRT, encoding="utf-8")
    store.directory("p1").mkdir(parents=True, exist_ok=True)
    store.write("p1", {"drafts": [], "events": [], "jobs": [], "analysis": {"status": "running"}, "output_variants": []})
    monkeypatch.setattr(pipeline, "clear_progress", lambda *a: None)
    monkeypatch.setattr(pipeline, "emit_progress", lambda *a, **k: None)
    monkeypatch.setattr(simple_progress, "emit_progress", lambda *a, **k: None)
    monkeypatch.setattr(pipeline, "_plan_source_window", lambda _: None)
    monkeypatch.setattr(whisper_runtime, "get_status", lambda: {"status": "installed"})
    monkeypatch.setattr(preflight, "probe_material", lambda p: preflight.MaterialProbe(preflight.ProbeState.READABLE, p, 60, True))
    monkeypatch.setattr(preflight, "snapshot_settings", lambda: preflight.SettingsSnapshot("whisper_local", None, True, "subtitle", False))
    adapter = pipeline.SimplePipelineAdapter("p1", "t1")
    monkeypatch.setattr(adapter, "_prompt_files", lambda _: {})
    monkeypatch.setattr(adapter, "_preflight_llm", lambda: None)
    monkeypatch.setattr(
        "backend.services.studio.pipeline_resume.decide_resume",
        lambda **kw: {"resumed_from": "none", "skip_transcription": False, "start_step": "step1", "reuse_steps": frozenset(), "stamp_ok": False},
    )
    def stop(*a, **k):
        raise RuntimeError("stop after subtitle acceptance")
    monkeypatch.setattr(adapter, "_find_clips_in_one_pass", stop)
    result = asyncio.run(adapter.process_project_sync(str(video), str(subtitle), clips_only=True, resume=True))
    assert result["status"] == "failed"
    assert store.read("p1")["analysis"]["transcription"] == {
        "state": "skipped",
        "origin": "attached",
        "source": "existing_srt",
    }


def test_adapter_records_explicit_resolver_sibling_origin(tmp_path, monkeypatch):
    from backend.core import path_utils
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("AUTOCLIP_DESKTOP_MODE", "1")
    project_dir = tmp_path / "project"
    monkeypatch.setattr(path_utils, "get_project_directory", lambda _: project_dir)
    video = _video(tmp_path / "external" / "movie.mp4")
    sibling = tmp_path / "external" / "movie.srt"
    sibling.write_text(SRT, encoding="utf-8")
    store.directory("p1").mkdir(parents=True, exist_ok=True)
    store.write("p1", {"drafts": [], "events": [], "jobs": [], "analysis": {"status": "running"}, "output_variants": []})
    monkeypatch.setattr(pipeline, "clear_progress", lambda *a: None)
    monkeypatch.setattr(pipeline, "emit_progress", lambda *a, **k: None)
    monkeypatch.setattr(simple_progress, "emit_progress", lambda *a, **k: None)
    monkeypatch.setattr(pipeline, "_plan_source_window", lambda _: None)
    monkeypatch.setattr(preflight, "probe_material", lambda p: preflight.MaterialProbe(preflight.ProbeState.READABLE, p, 60, True))
    monkeypatch.setattr(preflight, "snapshot_settings", lambda: preflight.SettingsSnapshot("whisper_local", None, True, "subtitle", False))
    adapter = pipeline.SimplePipelineAdapter("p1", "t1")
    monkeypatch.setattr(adapter, "_prompt_files", lambda _: {})
    monkeypatch.setattr(adapter, "_preflight_llm", lambda: None)
    monkeypatch.setattr(
        "backend.services.studio.pipeline_resume.decide_resume",
        lambda **kw: {"resumed_from": "none", "skip_transcription": False, "start_step": "step1", "reuse_steps": frozenset(), "stamp_ok": False},
    )
    def stop(*a, **k):
        raise RuntimeError("stop after subtitle acceptance")
    monkeypatch.setattr(adapter, "_find_clips_in_one_pass", stop)
    result = asyncio.run(adapter.process_project_sync(str(video), str(sibling), clips_only=True, resume=True))
    assert result["status"] == "failed"
    assert store.read("p1")["analysis"]["transcription"]["origin"] == "attached_sibling"


def test_fresh_redo_uses_asr_gate_and_preserves_attached_sibling(tmp_path, monkeypatch):
    from backend.core import path_utils
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(path_utils, "get_project_directory", lambda _: tmp_path)
    metadata = tmp_path / "metadata"
    metadata.mkdir(parents=True)
    video = tmp_path / "raw" / "input.mp4"
    video.parent.mkdir(parents=True)
    video.write_bytes(b"video")
    subtitle = tmp_path / "raw" / "input.srt"
    subtitle.write_text(SRT, encoding="utf-8")
    from backend.services.studio import pipeline_resume
    pipeline_resume.record_srt_origin(metadata, "attached_sibling", video=video)
    store.directory("p1").mkdir(parents=True, exist_ok=True)
    store.write("p1", {"drafts": [], "events": [], "jobs": [], "analysis": {"status": "running"}, "output_variants": []})
    monkeypatch.setattr(pipeline, "clear_progress", lambda *a: None)
    monkeypatch.setattr(pipeline, "emit_progress", lambda *a, **k: None)
    monkeypatch.setattr(simple_progress, "emit_progress", lambda *a, **k: None)
    monkeypatch.setattr(pipeline, "_plan_source_window", lambda _: None)
    monkeypatch.setattr(whisper_runtime, "get_status", lambda: {"status": "missing"})
    monkeypatch.setattr(preflight, "probe_material", lambda p: preflight.MaterialProbe(preflight.ProbeState.READABLE, p, 60, True))
    monkeypatch.setattr(preflight, "snapshot_settings", lambda: preflight.SettingsSnapshot("whisper_local", "whisper_not_installed", False, "subtitle", False))
    seen = {}
    original = preflight.preflight
    def capture(inputs, **kw):
        seen["subtitle"] = inputs.subtitle
        return original(inputs, **kw)
    monkeypatch.setattr(preflight, "preflight", capture)
    adapter = pipeline.SimplePipelineAdapter("p1", "t1")
    monkeypatch.setattr(adapter, "_prompt_files", lambda _: {})
    monkeypatch.setattr(adapter, "_preflight_llm", lambda: None)
    result = asyncio.run(adapter.process_project_sync(str(video), "", clips_only=True, fresh=True))
    assert result["error_code"] == "whisper_not_installed"
    assert seen["subtitle"] is None


def test_fresh_without_resume_does_not_skip_transcription(tmp_path, monkeypatch):
    from backend.core import path_utils
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(path_utils, "get_project_directory", lambda _: tmp_path)
    metadata = tmp_path / "metadata"
    metadata.mkdir(parents=True)
    video = _video(tmp_path / "raw" / "input.mp4")
    subtitle = video.with_suffix(".srt")
    subtitle.write_text(SRT, encoding="utf-8")
    store.directory("p1").mkdir(parents=True, exist_ok=True)
    store.write("p1", {"drafts": [], "events": [], "jobs": [], "analysis": {"status": "running"}, "output_variants": []})
    monkeypatch.setattr(pipeline, "clear_progress", lambda *a: None)
    monkeypatch.setattr(pipeline, "emit_progress", lambda *a, **k: None)
    monkeypatch.setattr(simple_progress, "emit_progress", lambda *a, **k: None)
    monkeypatch.setattr(pipeline, "_plan_source_window", lambda _: None)
    monkeypatch.setattr(whisper_runtime, "get_status", lambda: {"status": "installed"})
    monkeypatch.setattr(preflight, "probe_material", lambda p: preflight.MaterialProbe(preflight.ProbeState.READABLE, p, 60, True))
    monkeypatch.setattr(preflight, "snapshot_settings", lambda: preflight.SettingsSnapshot("whisper_local", None, True, "subtitle", False))
    adapter = pipeline.SimplePipelineAdapter("p1", "t1")
    monkeypatch.setattr(adapter, "_prompt_files", lambda _: {})
    monkeypatch.setattr(adapter, "_preflight_llm", lambda: None)
    async def stop(*a, **k):
        raise RuntimeError("ASR attempted")
    monkeypatch.setattr(adapter, "_generate_subtitle_automatically", stop)
    result = asyncio.run(adapter.process_project_sync(str(video), "", clips_only=True, fresh=True, resume=False))
    assert result["status"] == "failed"
    assert store.read("p1")["analysis"].get("transcription", {}).get("state") != "skipped"
