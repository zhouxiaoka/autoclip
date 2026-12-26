"""Same-stem SRT discovery, origin preservation, and ASR skip behavior."""
from __future__ import annotations

import asyncio
import os

import pytest

from backend.pipeline.failures import PipelineFailure
from backend.services import simple_pipeline_adapter as pipeline
from backend.services import simple_progress, whisper_runtime
from backend.services.studio import pipeline_resume, preflight, source_resolver, store
from backend.tests.test_studio import root


def test_sibling_subtitle_matches_case_insensitive_chinese_space_and_suffix(tmp_path):
    folder = tmp_path / "中文 目录"
    folder.mkdir()
    video = folder / "访谈 片段.FLV"
    subtitle = folder / "访谈 片段.SRT"
    video.write_bytes(b"flv")
    subtitle.write_text(
        "1\n00:00:00,000 --> 00:00:01,000\n你好\n",
        encoding="utf-8",
    )

    assert source_resolver.sibling_subtitle(video) is None  # web/server: no external scan
    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setenv("AUTOCLIP_DESKTOP_MODE", "1")
        assert source_resolver.sibling_subtitle(video) == subtitle


def test_sibling_subtitle_directly_rejects_symlink_candidates(tmp_path, monkeypatch):
    source_dir = tmp_path / "source"
    outside_dir = tmp_path / "outside"
    source_dir.mkdir()
    outside_dir.mkdir()
    video = source_dir / "movie.mp4"
    outside = outside_dir / "movie.srt"
    link = source_dir / "movie.srt"
    video.write_bytes(b"video")
    outside.write_text(
        "1\n00:00:00,000 --> 00:00:01,000\noutside\n",
        encoding="utf-8",
    )
    try:
        os.symlink(outside, link)
    except OSError as error:
        pytest.skip(f"symlink unavailable: {error}")

    monkeypatch.setenv("AUTOCLIP_DESKTOP_MODE", "1")
    assert source_resolver.sibling_subtitle(video) is None


def test_external_sibling_subtitle_skips_asr_and_records_attached_sibling(
    root, tmp_path, monkeypatch
):
    video = tmp_path / "movie.mp4"
    subtitle = tmp_path / "movie.srt"
    video.write_bytes(b"controlled-video")
    subtitle.write_text(
        "1\n00:00:00,000 --> 00:01:00,000\n有效的人声字幕。\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("AUTOCLIP_DESKTOP_MODE", "1")
    store.write(
        root.name,
        {
            "drafts": [],
            "events": [],
            "jobs": [],
            "analysis": {"status": "running"},
            "output_variants": [],
        },
    )
    monkeypatch.setattr(pipeline, "clear_progress", lambda *a: None)
    monkeypatch.setattr(pipeline, "emit_progress", lambda *a, **k: None)
    monkeypatch.setattr(simple_progress, "emit_progress", lambda *a, **k: None)
    monkeypatch.setattr(pipeline, "_plan_source_window", lambda _: None)
    monkeypatch.setattr(whisper_runtime, "get_status", lambda: {"status": "installed"})
    monkeypatch.setattr(
        preflight,
        "probe_material",
        lambda path: preflight.MaterialProbe(preflight.ProbeState.READABLE, path, 60, True),
    )
    monkeypatch.setattr(
        preflight,
        "snapshot_settings",
        lambda: preflight.SettingsSnapshot("whisper_local", None, True, "subtitle", False),
    )
    adapter = pipeline.SimplePipelineAdapter("p1", "sibling-srt-task")
    monkeypatch.setattr(adapter, "_prompt_files", lambda _: {})
    monkeypatch.setattr(adapter, "_preflight_llm", lambda: None)

    def analyse(_path, *_args):
        raise PipelineFailure("ANALYZE", "stop after subtitle acceptance", code="fixture_stop")

    def should_not_transcribe(*_args, **_kwargs):
        raise AssertionError("same-stem external SRT must skip ASR")

    monkeypatch.setattr(adapter, "_find_clips_in_one_pass", analyse)
    monkeypatch.setattr(
        "backend.utils.speech_recognizer.generate_subtitle_for_video",
        should_not_transcribe,
    )

    result = asyncio.run(
        adapter.process_project_sync(
            str(video),
            "",
            clips_only=True,
            resume=True,
        )
    )

    assert result["error_code"] == "fixture_stop"
    analysis = store.read("p1")["analysis"]
    assert analysis["transcription"] == {
        "state": "skipped",
        "origin": "attached_sibling",
        "source": "existing_srt",
    }


def test_fresh_redo_preserves_attached_sibling_origin_hint(root):
    raw = root / "raw"
    metadata = root / "metadata"
    raw.mkdir(parents=True, exist_ok=True)
    metadata.mkdir(parents=True, exist_ok=True)
    video = raw / "input.mp4"
    subtitle = raw / "input.srt"
    video.write_bytes(b"video")
    subtitle.write_text(
        "1\n00:00:00,000 --> 00:00:01,000\nsibling\n",
        encoding="utf-8",
    )
    store.write(
        "p1",
        {
            "drafts": [],
            "events": [],
            "jobs": [],
            "analysis": {"status": "running"},
            "output_variants": [],
        },
    )
    pipeline_resume.record_srt_origin(metadata, "attached_sibling", video=video)
    preserved_origin = (pipeline_resume.read_stamp(metadata) or {}).get("srt_origin")

    pipeline_resume.clear_pipeline_cache(metadata, raw_dir=raw)
    assert subtitle.is_file()
    pipeline.mark_transcription_skipped(
        "p1",
        metadata,
        origin_hint=preserved_origin,
    )

    assert store.read("p1")["analysis"]["transcription"]["origin"] == "attached_sibling"
