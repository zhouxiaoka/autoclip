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
    monkeypatch.setattr(render, "_check_render_disk_space", lambda *_a, **_k: None)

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


@pytest.mark.parametrize("strict", [False, True])
def test_classic_scene_render_degrades_to_clean_video_when_subtitle_filter_fails(monkeypatch, tmp_path, strict):
    """Only non-strict exports may retry without captions."""
    monkeypatch.chdir(tmp_path)
    from types import SimpleNamespace
    from backend.services import video_encoder
    from backend.services.studio import audio, render
    from backend.services.studio.models import Draft, Scene

    proj = tmp_path / "proj"
    (proj / "output" / "studio").mkdir(parents=True)
    monkeypatch.setattr(render, "directory", lambda _pid: proj)
    monkeypatch.setattr(render.project_cancellation, "checkpoint", lambda _pid: None)
    monkeypatch.setattr(render.project_cancellation, "run", lambda cmd, **kw: (Path(cmd[-1]).write_bytes(b"mp4"), SimpleNamespace(returncode=0, stdout=b"", stderr=b""))[1])
    monkeypatch.setattr(render, "_probe", lambda _p: {"width": 1080, "height": 1920, "duration": 10.0, "fps": 30.0})
    monkeypatch.setattr(render, "_decoded_video_seconds", lambda _p, _fps, _exp: 10.0)
    monkeypatch.setattr(render, "_replace_output", lambda src, dst: dst.write_bytes(src.read_bytes()))
    monkeypatch.setattr("backend.services.output_branding.append_outro", lambda src, dst, **_k: (dst.write_bytes(src.read_bytes()), False)[1])
    monkeypatch.setattr(audio, "scene_duration", lambda s: s.end - s.start)

    seen_cmds = []

    def fake_run_with_fallback(build_fn, _run_fn):
        full = build_fn("libx264")
        seen_cmds.append(full)
        if len(seen_cmds) == 1:
            return SimpleNamespace(returncode=1, stderr="libass subtitle filter failed")
        Path(full[-1]).write_bytes(b"mkv")
        return SimpleNamespace(returncode=0, stderr="")

    monkeypatch.setattr(video_encoder, "run_with_fallback", fake_run_with_fallback)

    draft = Draft(
        id="d1",
        title="Subtitle fallback",
        scenes=[Scene(id="s1", label="A", start=0.0, end=10.0)],
        subtitles=True,
        hook="开场标题",
        title_style="plain",
        aspect="portrait",
    )
    entries = [{"start_time": "00:00:00,000", "end_time": "00:00:05,000", "text": "字幕内容"}]
    warnings = []
    from backend.services.studio.packaging_render import FONT_DIR
    from contextlib import nullcontext
    from backend.core.failure_codes import UserFacingError
    features = {"qa_gate_blocking": "block"} if strict else None
    with pytest.raises(UserFacingError, match="caption") if strict else nullcontext():
        result = render._encode_draft(
            "p1", tmp_path / "src.mp4", draft, "j1", lambda _p: None,
            {"width": 1080, "height": 1920, "duration": 20.0},
            1080, 1920, warnings, strict, entries, "开场标题", FONT_DIR / "NotoSansSC-Medium.ttf",
            brand_outro=False, html_template=None, html_fallback=None,
            features=features, safe_area="xiaohongshu", requested_template=None,
        )
    if strict:
        assert len(seen_cmds) == 1
        assert not (proj / "output" / "studio" / "j1.mp4").exists()
        return
    assert len(seen_cmds) == 2
    assert "subtitles=" in " ".join(seen_cmds[0])
    assert "subtitles=" not in " ".join(seen_cmds[1])
    assert "drawtext=" not in " ".join(seen_cmds[1])
    assert any("降级" in w for w in result["warnings"])


def test_store_replace_state_survives_four_transient_windows_locks_with_wider_window(monkeypatch, tmp_path):
    """_replace_state stays within 5 total attempts while widening total backoff >= 1.5s for Defender/Explorer locks."""
    from backend.services.studio import store

    src = tmp_path / "a.tmp"
    dst = tmp_path / "a.json"
    src.write_text("{}", encoding="utf-8")

    attempts = {"n": 0}
    slept = []
    real_replace = store.os.replace

    def flaky_replace(a, b):
        attempts["n"] += 1
        if attempts["n"] <= 4:
            err = PermissionError("sharing violation")
            err.winerror = 32
            raise err
        return real_replace(a, b)

    monkeypatch.setattr(store.os, "replace", flaky_replace)
    monkeypatch.setattr(store, "sleep", lambda s: slept.append(s))
    store._replace_state(src, dst)
    assert attempts["n"] == 5
    assert sum(slept) >= 1.5
    assert dst.read_text(encoding="utf-8") == "{}"


def test_sensevoice_worker_uses_project_cancellation_and_bounded_timeout(monkeypatch, tmp_path):
    """SenseVoice worker runs via project_cancellation.run, transcribe bounds timeout, and worker sets HF timeouts."""
    import wave
    from types import SimpleNamespace
    from backend.core import project_cancellation
    from backend.services import sensevoice_runtime

    called = []

    def fake_cancel_run(cmd, **kwargs):
        called.append((cmd, kwargs))
        # When ffmpeg extracts audio, write a valid 1-second wav file
        if "-ac" in cmd:
            wav_path = Path(cmd[-1])
            with wave.open(str(wav_path), "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(16000)
                wf.writeframes(b"\x00\x00" * 16000)
        elif "sensevoice_worker.py" in " ".join(cmd):
            res_idx = cmd.index("--result") + 1
            Path(cmd[res_idx]).write_text('[{"text": "你好", "words": ["你", "好"], "timestamp": [[0, 400], [450, 900]]}]', encoding="utf-8")
        return SimpleNamespace(returncode=0, stdout=b"", stderr=b"")

    monkeypatch.setattr(project_cancellation, "run", fake_cancel_run)
    monkeypatch.setattr(sensevoice_runtime, "root", lambda: tmp_path)
    monkeypatch.setattr(sensevoice_runtime, "status", lambda: {"status": "ready"})

    with project_cancellation.bind("p1"):
        out = sensevoice_runtime.transcribe(tmp_path / "in.mp4", output=tmp_path / "out.srt", timeout=0)
    assert out.is_file()
    worker_calls = [(c, kw) for c, kw in called if "sensevoice_worker.py" in " ".join(c)]
    assert len(worker_calls) == 1
    assert isinstance(worker_calls[0][1].get("timeout"), (int, float))
    assert worker_calls[0][1]["timeout"] >= 600

    worker_src = (Path(sensevoice_runtime.__file__).with_name("sensevoice_worker.py")).read_text(encoding="utf-8")
    assert "HF_HUB_DOWNLOAD_TIMEOUT" in worker_src
    assert "HF_HUB_ETAG_TIMEOUT" in worker_src


def test_classic_window_layout_bare_retry_preserves_portrait_canvas(monkeypatch, tmp_path):
    """Regression: bare retry for portrait layout='window' must still scale/pad to requested 1080x1920 canvas."""
    from types import SimpleNamespace
    from backend.services import video_encoder
    from backend.services.studio import audio, render
    from backend.services.studio.models import Draft, Packaging, Scene

    proj = tmp_path / "proj"
    (proj / "output" / "studio").mkdir(parents=True)
    monkeypatch.setattr(render, "directory", lambda _pid: proj)
    monkeypatch.setattr(render.project_cancellation, "checkpoint", lambda _pid: None)
    monkeypatch.setattr(render.project_cancellation, "run", lambda cmd, **kw: (Path(cmd[-1]).write_bytes(b"mp4"), SimpleNamespace(returncode=0, stdout=b"", stderr=b""))[1])
    monkeypatch.setattr(render, "_probe", lambda _p: {"width": 1080, "height": 1920, "duration": 10.0, "fps": 30.0})
    monkeypatch.setattr(render, "_decoded_video_seconds", lambda _p, _fps, _exp: 10.0)
    monkeypatch.setattr(render, "_replace_output", lambda src, dst: dst.write_bytes(src.read_bytes()))
    monkeypatch.setattr("backend.services.output_branding.append_outro", lambda src, dst, **_k: (dst.write_bytes(src.read_bytes()), False)[1])
    monkeypatch.setattr(audio, "scene_duration", lambda s: s.end - s.start)

    seen_cmds = []

    def fake_run_with_fallback(build_fn, _run_fn):
        full = build_fn("libx264")
        seen_cmds.append(full)
        if len(seen_cmds) == 1:
            return SimpleNamespace(returncode=1, stderr="ass packaged filter failed")
        Path(full[-1]).write_bytes(b"mkv")
        return SimpleNamespace(returncode=0, stderr="")

    monkeypatch.setattr(video_encoder, "run_with_fallback", fake_run_with_fallback)

    draft = Draft(
        id="d-win",
        title="Window fallback",
        scenes=[Scene(id="s1", label="A", start=0.0, end=10.0)],
        subtitles=True,
        hook="开场标题",
        layout="window",
        aspect="portrait",
        packaging=Packaging(template="interview_zh", audience_language="zh", palette="azure"),
    )
    entries = [{"start_time": "00:00:00,000", "end_time": "00:00:05,000", "text": "字幕内容"}]
    from backend.services.studio.packaging_render import FONT_DIR
    render._encode_draft(
        "p1", tmp_path / "src.mp4", draft, "j1", lambda _p: None,
        {"width": 1920, "height": 1080, "duration": 20.0},
        1080, 1920, [], False, entries, "开场标题", FONT_DIR / "NotoSansSC-Medium.ttf",
        brand_outro=False, html_template=None, html_fallback=None,
        features=None, safe_area="xiaohongshu", requested_template=None,
    )
    assert len(seen_cmds) == 2
    retry_cmd = " ".join(seen_cmds[1])
    assert "-filter_complex" in retry_cmd
    assert "scale=1080:1920" in retry_cmd
    assert "pad=1080:1920" in retry_cmd
