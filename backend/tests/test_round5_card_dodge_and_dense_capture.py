"""Regression tests for Customer #0 Round 5 fixes:
1. Unified `safe_portrait_hook_y` + `titles.template_filters(..., y_ratio=...)` so `classic`
   `card` / `impact` / `title_art` / `plain` opening hooks dodge the speaker's face & forehead.
2. Adaptive dense-animation quantization in `packaging_html.capture_changed` + `extract_exact_frames`:
   - Continuous per-frame animations (e.g. `podcast_dark` dial needle) step by `stride=5`
     while keeping `sum(count) == frame_count` exact and preserving every `exact_frames` cut.
   - Sparse templates (`editorial`, `dialogue_turns`) and short clips (`< 180` frames) are untouched.
"""
from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

from backend.services.studio import packaging_html, titles
from backend.services.studio.models import CropPoint, Draft, Scene


# ---------------------------------------------------------------------------
# 1. Unified classic hook face-avoidance (`card`, `title_art`, `plain`)
# ---------------------------------------------------------------------------

def test_safe_portrait_hook_y_dodges_forehead_and_passes_to_card_template(tmp_path):
    # All-In / Dario close-up: YuNet brow-to-chin is [0.12, 0.63], head_top = 0.02 -> overlaps y=0.12
    scene = Scene(
        id="s1",
        start=0.0,
        end=10.0,
        crop_x=0.55,
        crop_track=[CropPoint(start=0.0, crop_x=0.55, mode="crop", face_band=(0.12, 0.63))],
    )
    draft = Draft(
        id="d-card",
        title="All-In",
        hook="400,000 viewers and a 99% Polymarket call",
        scenes=[scene],
        aspect="portrait",
        layout="crop",
        title_style="card",
    )
    safe_y = titles.safe_portrait_hook_y(draft, scene)
    card_h = titles._estimated_card_height_frac(draft)
    assert safe_y >= 0.50 and safe_y + card_h <= 0.75, f"expected card below face and above subtitles, got y={safe_y} h={card_h}"

    parts, last = titles.template_filters(
        draft.hook, "card", 1080, 1920, tmp_path, None, "base", 10.0, y_ratio=safe_y,
    )
    assert last.startswith("title")
    expected_px = round(1920 * safe_y)
    assert any(f"y={expected_px}:" in p for p in parts), parts


def test_safe_portrait_hook_y_places_above_head_when_top_margin_is_clear():
    # Lower-framed speaker: brow at 0.42 -> head_top = 0.32 >= 0.24 -> card lifts cleanly above head
    scene = Scene(
        id="s1",
        start=0.0,
        end=10.0,
        crop_x=0.5,
        crop_track=[CropPoint(start=0.0, crop_x=0.5, mode="crop", face_band=(0.42, 0.72))],
    )
    draft = Draft(
        id="d-low-face",
        title="Demo",
        hook="Clear top margin",
        scenes=[scene],
        aspect="portrait",
        layout="crop",
        title_style="card",
    )
    # Default y=0.12..0.30 does not overlap head_top=0.32, so stays at 0.12
    assert titles.safe_portrait_hook_y(draft, scene) == 0.12

    # Slightly higher face (brow at 0.35 -> head_top = 0.25 overlaps 0.12..0.30, yet head_top >= 0.24)
    draft_tall = draft.model_copy(update={"hook": "400,000 viewers and a 99% Polymarket call"})
    scene2 = Scene(
        id="s2",
        start=0.0,
        end=10.0,
        crop_x=0.5,
        crop_track=[CropPoint(start=0.0, crop_x=0.5, mode="crop", face_band=(0.35, 0.65))],
    )
    safe_y = titles.safe_portrait_hook_y(draft_tall, scene2)
    assert safe_y < 0.12 and safe_y >= 0.04


def test_safe_portrait_hook_y_respects_user_custom_y_and_landscape():
    scene = Scene(
        id="s1",
        start=0.0,
        end=10.0,
        crop_x=0.5,
        crop_track=[CropPoint(start=0.0, crop_x=0.5, mode="crop", face_band=(0.12, 0.63))],
    )
    custom = Draft(
        id="d-custom",
        title="Demo",
        hook="User dragged",
        scenes=[scene],
        aspect="portrait",
        layout="crop",
        title_style="card",
        title_y=0.25,
    )
    assert titles.safe_portrait_hook_y(custom, scene) == 0.25

    landscape = Draft(
        id="d-land",
        title="Demo",
        hook="Landscape",
        scenes=[scene],
        aspect="landscape",
        layout="fit",
        title_style="card",
    )
    assert titles.safe_portrait_hook_y(landscape, scene) == 0.12


def _capture_plain_hook_filter_graph(tmp_path: Path, monkeypatch, draft: Draft, *, w: int = 1080, h: int = 1920) -> str:
    from backend.services import video_encoder
    from backend.services.studio import audio, render
    from backend.services.studio.packaging_render import FONT_DIR

    proj = tmp_path / draft.id
    (proj / "output" / "studio").mkdir(parents=True, exist_ok=True)
    src = proj / "src.mp4"
    src.write_bytes(b"src")

    monkeypatch.setattr(render, "directory", lambda _pid: proj)
    monkeypatch.setattr(render, "_check_render_disk_space", lambda *_a, **_kw: None)
    monkeypatch.setattr(render.project_cancellation, "checkpoint", lambda _pid: None)
    monkeypatch.setattr(
        render.project_cancellation,
        "run",
        lambda cmd, **_kw: (Path(cmd[-1]).write_bytes(b"mp4"), SimpleNamespace(returncode=0, stdout="", stderr=""))[1],
    )
    monkeypatch.setattr(render, "_probe", lambda _p: {"width": w, "height": h, "duration": 10.0, "fps": 30.0})
    monkeypatch.setattr(render, "_decoded_video_seconds", lambda _p, _fps, _exp: 10.0)
    monkeypatch.setattr(render, "_replace_output", lambda s, dst: dst.write_bytes(s.read_bytes()))
    monkeypatch.setattr(
        "backend.services.output_branding.append_outro",
        lambda s, dst, **_k: (dst.write_bytes(s.read_bytes()), False)[1],
    )
    monkeypatch.setattr(audio, "scene_duration", lambda sc: sc.end - sc.start)

    seen_cmds: list[list[str]] = []

    def fake_run_with_fallback(build_fn, _run_fn):
        full = build_fn("libx264")
        seen_cmds.append(full)
        Path(full[-1]).write_bytes(b"mkv")
        return SimpleNamespace(returncode=0, stderr="")

    monkeypatch.setattr(video_encoder, "run_with_fallback", fake_run_with_fallback)

    render._encode_draft(
        draft.id,
        src,
        draft,
        "job-plain",
        lambda _p: None,
        {"width": w, "height": h, "duration": 10.0, "fps": 30.0},
        w,
        h,
        [],
        False,
        [],
        draft.hook,
        FONT_DIR / "NotoSansSC-Medium.ttf",
        brand_outro=False,
        html_template=None,
        html_fallback=None,
        features=None,
        safe_area="none",
        requested_template=None,
    )
    assert len(seen_cmds) == 1
    cmd = seen_cmds[0]
    return cmd[cmd.index("-filter_complex") + 1]


def test_plain_portrait_hook_applies_face_dodge_y_offset_in_filter_graph(tmp_path, monkeypatch):
    scene = Scene(
        id="s1",
        start=0.0,
        end=10.0,
        crop_x=0.55,
        crop_track=[CropPoint(start=0.0, crop_x=0.55, mode="crop", face_band=(0.12, 0.63))],
    )
    draft = Draft(
        id="d-plain-dodge",
        title="Plain face dodge",
        hook="400,000 viewers and a 99% Polymarket call",
        scenes=[scene],
        aspect="portrait",
        layout="crop",
        title_style="plain",
        subtitles=False,
    )
    expected_y = titles.safe_portrait_hook_y(draft, scene)
    assert expected_y >= 0.50

    graph = _capture_plain_hook_filter_graph(tmp_path, monkeypatch, draft)
    assert f":y=h*{expected_y:.4f}:" in graph, graph
    assert ":y=h*0.05:" not in graph, graph


def test_plain_hook_applies_custom_title_y_in_filter_graph(tmp_path, monkeypatch):
    scene = Scene(id="s1", start=0.0, end=10.0)
    draft = Draft(
        id="d-plain-custom-y",
        title="Plain custom y",
        hook="Custom positioned plain title",
        scenes=[scene],
        aspect="portrait",
        layout="fit",
        title_style="plain",
        title_y=0.25,
        subtitles=False,
    )
    graph = _capture_plain_hook_filter_graph(tmp_path, monkeypatch, draft)
    assert ":y=h*0.2500:" in graph, graph
    assert ":y=h*0.05:" not in graph, graph


def test_plain_devanagari_hook_applies_y_offset_to_overlay_expression(tmp_path, monkeypatch):
    scene = Scene(
        id="s1",
        start=0.0,
        end=10.0,
        crop_x=0.5,
        crop_track=[CropPoint(start=0.0, crop_x=0.5, mode="crop", face_band=(0.12, 0.63))],
    )
    draft = Draft(
        id="d-plain-hindi",
        title="Hindi plain dodge",
        hook="भक्ति की शक्ति",
        scenes=[scene],
        aspect="portrait",
        layout="crop",
        title_style="plain",
        subtitles=False,
    )
    expected_y = titles.safe_portrait_hook_y(draft, scene)
    assert expected_y >= 0.50

    graph = _capture_plain_hook_filter_graph(tmp_path, monkeypatch, draft)
    assert f":y=H*{expected_y:.4f}:" in graph, graph
    assert ":y=H*0.05:" not in graph, graph


def test_plain_default_non_colliding_hook_keeps_005_y_offset(tmp_path, monkeypatch):
    scene = Scene(
        id="s1",
        start=0.0,
        end=10.0,
        crop_x=0.5,
        crop_track=[CropPoint(start=0.0, crop_x=0.5, mode="crop", face_band=(0.42, 0.72))],
    )
    draft = Draft(
        id="d-plain-default",
        title="Plain default",
        hook="Clear top margin",
        scenes=[scene],
        aspect="portrait",
        layout="crop",
        title_style="plain",
        subtitles=False,
    )
    assert titles.safe_portrait_hook_y(draft, scene) == 0.12

    graph = _capture_plain_hook_filter_graph(tmp_path, monkeypatch, draft)
    assert ":y=h*0.05:" in graph, graph


def test_plain_portrait_short_hook_keeps_005_above_tall_face(tmp_path, monkeypatch):
    # Tall face: face_band=(0.22, 0.80) -> head_top=0.12.
    # Plain 52px single-line "Demo" at y=0.05 already clears head_top=0.12 and must NOT
    # be moved down onto the face (e.g. y=0.635 inside [0.22, 0.80]).
    scene = Scene(
        id="s1",
        start=0.0,
        end=10.0,
        crop_x=0.5,
        crop_track=[CropPoint(start=0.0, crop_x=0.5, mode="crop", face_band=(0.22, 0.80))],
    )
    draft = Draft(
        id="d-plain-tall-face",
        title="Plain tall face",
        hook="Demo",
        scenes=[scene],
        aspect="portrait",
        layout="crop",
        title_style="plain",
        subtitles=False,
    )
    assert titles.safe_portrait_hook_y(draft, scene) == 0.12

    graph = _capture_plain_hook_filter_graph(tmp_path, monkeypatch, draft)
    assert ":y=h*0.05:" in graph, graph
    assert ":y=h*0.6350:" not in graph, graph

    # Even a two-line plain hook must not move from y=0.05 (above brows f_top=0.22)
    # onto the face band [0.22, 0.80] when no safer below-face slot exists.
    two_line_draft = draft.model_copy(
        update={
            "id": "d-plain-tall-face-2line",
            "hook": "400,000 viewers and a 99% Polymarket call",
        }
    )
    assert titles.safe_portrait_hook_y(two_line_draft, scene) == 0.12
    two_line_graph = _capture_plain_hook_filter_graph(tmp_path, monkeypatch, two_line_draft)
    assert ":y=h*0.05:" in two_line_graph, two_line_graph

    # Contrast: when the forehead truly collides with y=0.05 and space exists below the face,
    # the short plain hook still moves cleanly below the face.
    high_face_scene = Scene(
        id="s2",
        start=0.0,
        end=10.0,
        crop_x=0.5,
        crop_track=[CropPoint(start=0.0, crop_x=0.5, mode="crop", face_band=(0.12, 0.63))],
    )
    high_face_draft = draft.model_copy(update={"id": "d-plain-high-face", "scenes": [high_face_scene]})
    moved_y = titles.safe_portrait_hook_y(high_face_draft, high_face_scene)
    assert moved_y > 0.63 and moved_y + titles._estimated_card_height_frac(high_face_draft) <= 0.75
    high_face_graph = _capture_plain_hook_filter_graph(tmp_path, monkeypatch, high_face_draft)
    assert f":y=h*{moved_y:.4f}:" in high_face_graph, high_face_graph
    assert ":y=h*0.05:" not in high_face_graph, high_face_graph


# ---------------------------------------------------------------------------
# 2. Adaptive dense-animation quantization in packaging_html.capture_changed
# ---------------------------------------------------------------------------

def test_capture_changed_quantizes_dense_continuous_animation_with_exact_frame_sum():
    frame_count = 300
    fps = 30
    fill = {
        "moments": [
            {"t0": 0.0, "t1": 3.0, "zh": [{"s": "A", "t0": 0.0, "t1": 3.0}]},
            {"t0": 3.0, "t1": 6.0, "zh": [{"s": "B", "t0": 3.0, "t1": 6.0}]},
            {"t0": 6.0, "t1": 10.0, "zh": [{"s": "C", "t0": 6.0, "t1": 10.0}]},
        ],
    }
    exact = packaging_html.extract_exact_frames(fill, frame_count, fps)
    assert {0, 90, 180, 299}.issubset(exact)

    shot_indices: list[int] = []

    async def render(_page, seconds):
        # Continuous animation: unique hash on every single frame
        return f"needle-{seconds:.6f}"

    async def shoot(_page, index):
        shot_indices.append(index)
        return b"png"

    frames = asyncio.run(
        packaging_html.capture_changed(
            frame_count,
            fps,
            render,
            shoot,
            pages=2,
            exact_frames=exact,
        )
    )
    # Exact total frame duration preserved (zero drift)
    assert sum(f["count"] for f in frames) == frame_count
    # Massive reduction vs 300 unquantized screenshots
    assert len(shot_indices) < 120, f"expected dense quantization speedup, got {len(shot_indices)} shots"
    # Every pinned subtitle transition boundary was captured on its exact frame
    shot_set = set(shot_indices)
    for boundary in (0, 90, 180, 299):
        assert boundary in shot_set, f"missed exact subtitle boundary frame {boundary}"


def test_capture_changed_leaves_sparse_templates_and_short_clips_untouched():
    # Sparse template (hash changes only every 30 frames = 1s)
    frame_count = 300
    fps = 30
    exact = frozenset({0, 299})
    render_calls = 0

    async def sparse_render(_page, seconds):
        nonlocal render_calls
        render_calls += 1
        return f"cue-{int(seconds)}"

    async def shoot(_page, _index):
        return b"png"

    frames = asyncio.run(
        packaging_html.capture_changed(
            frame_count,
            fps,
            sparse_render,
            shoot,
            pages=2,
            exact_frames=exact,
        )
    )
    assert sum(f["count"] for f in frames) == frame_count
    # Sparse template never triggered quantization: every frame was evaluated normally
    assert render_calls == frame_count

    # Short clip (< 180 frames) with continuous animation stays 100% unquantized
    short_shots = 0

    async def dense_render(_page, seconds):
        return f"f-{seconds:.6f}"

    async def count_shoot(_page, _index):
        nonlocal short_shots
        short_shots += 1
        return b"png"

    short_frames = asyncio.run(
        packaging_html.capture_changed(
            90,
            fps,
            dense_render,
            count_shoot,
            pages=2,
            exact_frames=frozenset({0, 89}),
        )
    )
    assert sum(f["count"] for f in short_frames) == 90
    assert short_shots == 90
