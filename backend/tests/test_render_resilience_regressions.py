"""Regression tests for Sprint 3 render resilience: bundled font fallback, video tail clamp, overlay/title degradation."""
from __future__ import annotations

import json
from pathlib import Path

import pytest


def test_resolve_cjk_font_falls_back_to_bundled_font_and_maps_family(monkeypatch):
    """When no OS CJK font exists, resolve_cjk_font falls back to the bundled NotoSansSC font."""
    from backend.services import publish_export
    from backend.services.studio.packaging_render import FONT_DIR

    bundled = FONT_DIR / "NotoSansSC-Medium.ttf"
    assert bundled.is_file(), "bundled NotoSansSC-Medium.ttf must exist in backend/assets/fonts"

    real_exists = Path.exists

    def fake_exists(self: Path) -> bool:
        if self == bundled:
            return real_exists(self)
        return False

    monkeypatch.setattr(Path, "exists", fake_exists)
    found = publish_export.resolve_cjk_font()
    assert found == bundled
    assert publish_export.cjk_font_family(found) == "Noto Sans SC Medium"


def test_probe_extracts_video_duration_and_render_draft_clamps_scene_tail(monkeypatch, tmp_path):
    """_probe exposes video_duration and render_draft clamps scene.end when video stream is shorter than container."""
    from backend.services import publish_export
    from backend.services.studio import audio, render
    from backend.services.studio.models import Draft, Scene

    # 1. _probe captures stream duration into video_duration
    ffprobe_json = json.dumps({
        "streams": [{"width": 1920, "height": 1080, "avg_frame_rate": "30/1", "codec_name": "h264", "duration": "58.20"}],
        "format": {"duration": "60.00"},
    })
    seen_cmd = []

    def fake_check_output(cmd, **kwargs):
        seen_cmd.append(cmd)
        return ffprobe_json

    monkeypatch.setattr(publish_export.subprocess, "check_output", fake_check_output)
    info = publish_export._probe(tmp_path / "clip.mp4")
    assert info["duration"] == 60.0
    assert info["video_duration"] == 58.2
    assert any("duration" in arg and "stream=" in arg for arg in seen_cmd[0])

    # 2. render_draft clamps scene.end from 60.0 to 58.2 before passing draft to _encode_draft
    captured = {}

    def fake_encode(project_id, video, draft, job_id, progress, info, w, h, warnings, keep_audio, entries, hook, font, **kw):
        captured["scenes"] = [(s.start, s.end) for s in draft.scenes]
        return {"title": draft.title, "duration": 8.2, "width": w, "height": h, "warnings": warnings}

    monkeypatch.setattr(render, "_probe", lambda _v: {"width": 1920, "height": 1080, "duration": 60.0, "video_duration": 58.2})
    monkeypatch.setattr(audio, "has_audio", lambda _v: True)
    monkeypatch.setattr(render, "_load_srt_entries", lambda _pid: [])
    monkeypatch.setattr(render, "_encode_draft", fake_encode)
    monkeypatch.setattr(render.project_cancellation, "checkpoint", lambda _pid: None)

    draft = Draft(
        id="d1",
        title="Tail clamp test",
        scenes=[Scene(id="s1", label="Ending", start=50.0, end=60.0)],
        subtitles=False,
    )
    render.render_draft("p1", tmp_path / "clip.mp4", draft, "j1", lambda _p: None)
    assert captured["scenes"] == [(50.0, 58.2)]


def test_html_overlay_unexpected_error_downgrades_to_classic_instead_of_failing_render(monkeypatch, tmp_path):
    """Any non-cancellation exception during HTML overlay prep downgrades to classic instead of crashing render."""
    from backend.services.studio import packaging_html, render
    from backend.services.studio.models import Draft, Scene
    from backend.services.studio.templates import registry as template_registry

    reported = []
    monkeypatch.setattr(template_registry, "is_html_template", lambda name: name == "editorial_v1")
    monkeypatch.setattr(
        template_registry,
        "get",
        lambda name: (_ for _ in ()).throw(RuntimeError("unexpected template runtime crash")),
    )
    monkeypatch.setattr(packaging_html, "report_overlay_failure", lambda err: reported.append(err))

    # Stop right after overlay prep before invoking real ffmpeg by letting directory() point to a missing dir
    # only AFTER verifying overlay prep didn't raise RuntimeError — we intercept directory() with a sentinel.
    class _ReachedPostOverlay(Exception):
        pass

    monkeypatch.setattr(render, "directory", lambda _pid: (_ for _ in ()).throw(_ReachedPostOverlay()))

    draft = Draft(
        id="d1",
        title="Overlay fallback",
        scenes=[Scene(id="s1", label="A", start=0.0, end=10.0)],
        subtitles=False,
    )
    with pytest.raises(_ReachedPostOverlay):
        render._encode_draft(
            "p1", tmp_path / "src.mp4", draft, "j1", lambda _p: None,
            {"width": 1080, "height": 1920, "duration": 20.0},
            1080, 1920, [], False, [], "", None,
            brand_outro=False, html_template="editorial_v1", html_fallback=None,
            features=None, safe_area="xiaohongshu", requested_template="editorial_v1",
        )
    assert len(reported) == 1
    assert isinstance(reported[0], RuntimeError)


def test_template_filters_truncates_overlong_hook_instead_of_aborting_render(tmp_path):
    """template_filters fits an overlong hook into <=3 lines with ellipsis instead of raising UserFacingError."""
    from backend.services.studio import titles
    from backend.services.studio.packaging_render import FONT_DIR

    long_hook = "这是一段非常非常长的自动生成开头吸引语标题，用来模拟模型偶尔输出超长文本导致渲染阶段失败的场景" * 3
    font = FONT_DIR / "NotoSansSC-Medium.ttf"
    parts, last = titles.template_filters(long_hook, "impact", 1080, 1920, tmp_path, font, "0:v", 10.0)
    assert parts
    assert last.startswith("title")
    written = sorted(tmp_path.glob("title-line-*.txt"))
    assert 1 <= len(written) <= 3
    assert written[-1].read_text(encoding="utf-8").endswith("…")

    # Direct title_layout contract remains strict for validation tests.
    with pytest.raises(ValueError, match="太长"):
        titles.title_layout("非常长的文字" * 100, "card", 1080, 1920)
