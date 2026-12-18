"""Strict caption QA regression: complete speech, omitted speech, and the opt-in guard."""
from types import SimpleNamespace

import pytest

from backend.core.failure_codes import UserFacingError
from backend.services.studio.qa import caption_coverage


def test_missing_speech_detected_but_complete_and_punctuation_tolerated():
    audio = "they walked down the road and one person stayed behind quietly".split()
    full = ["They walked down", "the road and one person", "stayed behind quietly."]
    partial = ["They walked down the road", "stayed behind quietly."]
    assert caption_coverage.missing_phrases(partial, audio) == [(5, 8)]
    assert caption_coverage.missing_phrases(full, audio) == []
    assert caption_coverage.missing_phrases(["They walked down the road and one person stayed behind."], audio) == []


def _ready(monkeypatch, spoken):
    from backend.core import project_cancellation
    from backend.services import ai_model_settings, whisper_runtime
    from backend.services import whisper_model_manager

    settings = SimpleNamespace(
        transcription=SimpleNamespace(provider="whisper_local", model="large-v3-turbo")
    )
    monkeypatch.setattr(ai_model_settings, "load", lambda: settings)
    monkeypatch.setattr(whisper_runtime, "is_installed", lambda: True)
    monkeypatch.setattr(
        whisper_model_manager, "get_model_manager",
        lambda: SimpleNamespace(get_local_model_path=lambda _m: "/model/local"),
    )
    monkeypatch.setattr(project_cancellation, "checkpoint", lambda *_args: None)
    monkeypatch.setattr(caption_coverage.subprocess, "run", lambda *_a, **_kw: None)
    monkeypatch.setattr(
        caption_coverage, "_independent_words",
        lambda _p, _m: [
            {"text": text, "start": 0.2 + i * 0.5, "end": 0.45 + i * 0.5}
            for i, text in enumerate(spoken)
        ],
    )


def test_source_language_strict_preflight_rejects_missing_and_accepts_complete(tmp_path, monkeypatch):
    speech = "they walked down the road and one person stayed behind quietly".split()
    _ready(monkeypatch, speech)
    scene = SimpleNamespace(start=0, end=14)
    complete = [{"start_time": "00:00:00,000", "end_time": "00:00:14,000",
                 "text": "They walked down the road and one person stayed behind quietly."}]
    missing = [{"start_time": "00:00:00,000", "end_time": "00:00:14,000",
                "text": "They walked down the road stayed behind quietly."}]
    caption_coverage.require_caption_coverage(tmp_path/"source.wav", [scene], complete)
    with pytest.raises(UserFacingError, match="omit spoken words") as error:
        caption_coverage.require_caption_coverage(tmp_path/"source.wav", [scene], missing)
    assert error.value.code == "subtitle_setup"


def test_strict_preflight_fails_closed_for_missing_model_and_unsupported_scenes(tmp_path, monkeypatch):
    _ready(monkeypatch, ["hello"])
    scene = SimpleNamespace(start=0, end=.4)
    entries = [{"start_time": "00:00:00,000", "end_time": "00:00:01,000", "text": "hello"}]
    with pytest.raises(UserFacingError, match="too short"):
        caption_coverage.require_caption_coverage(tmp_path/"a.wav", [scene], entries)
    with pytest.raises(UserFacingError, match="No captions"):
        caption_coverage.require_caption_coverage(
            tmp_path/"a.wav", [SimpleNamespace(start=0, end=14)], []
        )


def test_blocked_caption_does_not_fall_back_to_plain_export():
    from backend.services.studio import jobs

    draft = SimpleNamespace(subtitles=True)
    kwargs = {"features": {"qa_gate_blocking": "block"}, "html_template": "style"}
    assert jobs._is_plain_fallback_eligible(
        UserFacingError("A missing phrase", code="subtitle_setup"), draft, kwargs
    ) is False


def test_studio_render_invokes_blocking_qa_before_encoding(monkeypatch):
    from pathlib import Path
    from backend.services.studio import render

    draft = SimpleNamespace(
        scenes=[SimpleNamespace(start=0, end=14)],
        aspect="portrait", original_audio=True, subtitles=True,
        packaging=None, language="source", hook="", title_style="plain",
    )
    entries = [{"start_time": "00:00:00,000", "end_time": "00:00:14,000", "text": "A complete sentence"}]
    monkeypatch.setattr(render, "_probe", lambda _video: {"width": 1080, "height": 1920})
    monkeypatch.setattr(render, "_clamp_scenes_to_video_stream", lambda draft, _info: draft)
    monkeypatch.setattr(render, "validate_scenes", lambda *_a: None)
    monkeypatch.setattr(render, "_source_duration_for_render", lambda *_a: 14)
    monkeypatch.setattr(render.audio, "has_audio", lambda *_a: True)
    for name in ("recover_empty_packaging", "_restore_source_captions",
                 "_translate_unedited_packaging_cues", "_stack_simultaneous_source_captions"):
        monkeypatch.setattr(render, name, lambda _project, d, *_args: d
                            if _project is not d else d)
    # Two helpers accept just the draft, not (project, draft).
    monkeypatch.setattr(render, "_stack_simultaneous_source_captions", lambda d: d)
    monkeypatch.setattr(render, "_translate_unedited_packaging_cues", lambda d, _warnings: d)
    monkeypatch.setattr(render, "_load_srt_entries", lambda _project: entries)
    monkeypatch.setattr(render, "resolve_cjk_font", lambda: None)
    monkeypatch.setattr(render.project_cancellation, "checkpoint", lambda *_a: None)
    calls = []
    monkeypatch.setattr(render, "_encode_draft", lambda *_a, **_kw: calls.append("encode"))
    monkeypatch.setattr(
        caption_coverage, "require_caption_coverage",
        lambda *_a: calls.append("coverage"),
    )
    render.render_draft("project", Path("/safe/test-input.mp4"), draft, "job", lambda *_a: None,
                        features={"qa_gate_blocking": "block"})
    assert calls == ["coverage", "encode"]
    calls.clear()
    render.render_draft("project", Path("/safe/test-input.mp4"), draft, "job", lambda *_a: None,
                        features={"qa_gate_blocking": "shadow"})
    assert calls == ["encode"]
