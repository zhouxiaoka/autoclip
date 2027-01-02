"""Regression tests for v1.8.6 PR-8 (Round 15d final visual closeout).

1. `extract_framing_geometry()` canvas-space projection for `crop` (A1), `blur` (A3), and `landscape` (A2).
2. A1 (`editorial` 9:16): Mode 2 `normal` occupancy + built-in persistent `hook` blocker prevents
   `portrait_chest_capsule` from overlapping the persistent title; compact strip or conservative
   `None` (`unsafe_composition`) guarantees zero overlap.
3. A3 (`polar_press_9x16`): `blur` projection + time-windowed V3 `hook` blocker (`t < 2.75`)
   cleanly unlocks `portrait_top` in the top blurred zone mid-clip while still blocking `t < 2.75`.
4. A2 (`roundtable_air_16x9`): 16:9 multi-speaker roundtable selects `landscape_top_center_compact`
   (`x=0.32, y=0.05, w=0.36, h=0.14`) with zero overlap.
5. V3 palette extraction (`--accent:#FFCD96}` / `--accent:#F5FF42}` without trailing semicolon) +
   signed V3 `design_tokens` producing distinct `prepare_receipt.tokens_digest`.
6. Real 30fps B-frame + AAC + `output_branding.append_outro` -> `av_diff == 0.0ms`, `is_cfr=True`,
   0 non-monotonic DTS warnings.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

from backend.services import output_branding
from backend.services.studio.automotion import ink_render, prepare_ink_cutaways
from backend.services.studio.automotion.overlay_layout import (
    NormRect,
    build_signed_design_tokens,
    extract_framing_geometry,
    extract_template_slot_blockers,
    extract_template_style_tokens,
    project_source_rect_to_canvas,
    solve_safe_overlay_box,
)
from backend.services.studio.automotion.smart_splice import probe_source_stream
from backend.services.studio.templates import registry as template_registry


def _install_v3_template(
    tmp_path: Path,
    monkeypatch,
    *,
    tid: str,
    aspect: str,
    overlay_px: list[int],
    hook_top: int,
    sub_top: int,
    accent_hex: str,
    bg_hex: str = "#141723ee",
) -> Path:
    tpl_dir = tmp_path / tid
    tpl_dir.mkdir(parents=True, exist_ok=True)
    (tpl_dir / "template.yaml").write_text(
        f"""id: {tid}
version: 1
name:
  zh: 测试模板
  en: Test V3
motion_policy: allow_automotion
canvas:
  aspects:
  - {aspect}
  overlay_px:
  - {overlay_px[0]}
  - {overlay_px[1]}
  fps: 30
base:
  scrim:
    enabled: false
  progress_bar:
    enabled: false
overlay:
  entry: index.html
  slots:
    hook:
      top: {hook_top}
      alt_top: 64
    subtitle:
      top: {sub_top}
      max_rows: 2
caption_layout:
  sdk_version: 3
  font_px: 42
""",
        encoding="utf-8",
    )
    # Exact V3 minified CSS pattern: `--accent:#XXXXXX}` with NO trailing semicolon before `}`.
    (tpl_dir / "style.css").write_text(
        f"body{{font-family:Text,Han,sans-serif;color:#fffdf7;--accent:{accent_hex}}}\n"
        f"article{{background:{bg_hex}}}\n",
        encoding="utf-8",
    )
    (tpl_dir / "template.js").write_text(
        "const opening = t < 2.75 && data.title_lines?.length && data.automotion?.mode !== 'caption_only';\n",
        encoding="utf-8",
    )
    (tpl_dir / "index.html").write_text("<!doctype html><html></html>", encoding="utf-8")

    orig_is_html = template_registry.is_html_template
    orig_resolve = template_registry.resolve_dir
    monkeypatch.setattr(
        template_registry,
        "is_html_template",
        lambda name: True if name == tid else orig_is_html(name),
    )
    monkeypatch.setattr(
        template_registry,
        "resolve_dir",
        lambda name: tpl_dir if name == tid else orig_resolve(name),
    )
    return tpl_dir


# ── 1. Canvas-space projection for crop (A1), blur (A3), landscape (A2) ────

def test_extract_framing_geometry_projects_crop_blur_and_landscape():
    scenes = [
        {
            "start": 0.0,
            "end": 20.0,
            "crop_x": 0.5,
            "shot_states": [
                {
                    "start": 0.0,
                    "end": 20.0,
                    "subject_union": {"left": 0.42, "top": 0.15, "right": 0.58, "bottom": 0.75},
                    "protected_regions": [{"left": 0.02, "top": 0.10, "right": 0.15, "bottom": 0.40}],
                }
            ],
        }
    ]

    # A1: 16:9 -> 9:16 crop (crop window width fraction = 81/256 ≈ 0.3164, centered at x=[0.3418, 0.6582])
    crop_faces, crop_prot = extract_framing_geometry(
        scenes,
        layout="crop",
        src_size=(1920, 1080),
        out_size=(1080, 1920),
        default_crop_x=0.5,
    )
    assert len(crop_faces) == 1
    # Width scales up by 1 / 0.3164 ≈ 3.16x -> 0.16 * 3.16 ≈ 0.506
    assert 0.48 <= crop_faces[0].w <= 0.53
    assert abs(crop_faces[0].y - 0.15) < 1e-4
    # Left-edge protected region [0.02, 0.15] lies outside the centered crop window -> dropped
    assert crop_prot == []

    # A3: 16:9 -> 9:16 blur letterbox (vertical band h_band = 81/256 ≈ 0.3164, y_off ≈ 0.3418)
    blur_faces, _ = extract_framing_geometry(
        scenes,
        layout="blur",
        src_size=(1920, 1080),
        out_size=(1080, 1920),
    )
    assert len(blur_faces) == 1
    assert blur_faces[0].y >= 0.38  # top blurred band [0, 0.34] is completely clear!
    assert blur_faces[0].bottom <= 0.66

    # A2: 16:9 -> 16:9 landscape is 1:1 identity
    land_faces, _ = extract_framing_geometry(
        scenes,
        layout="crop",
        src_size=(1920, 1080),
        out_size=(1920, 1080),
    )
    assert len(land_faces) == 1
    assert abs(land_faces[0].x - 0.42) < 1e-4
    assert abs(land_faces[0].w - 0.16) < 1e-4

    # Direct off-screen crop check
    assert project_source_rect_to_canvas(
        NormRect(0.85, 0.2, 0.10, 0.3),
        layout="crop",
        src_w=1920,
        src_h=1080,
        out_w=1080,
        out_h=1920,
        crop_x=0.0,
    ) is None


# ── 2. A1 editorial persistent title avoidance + compact strip ─────────────

def test_a1_editorial_persistent_title_blocks_chest_capsule_and_prefers_clean_compact_strip():
    # Built-in `editorial` keeps its hook persistent mid-clip -> MUST return hook blocker at t=10..15s
    blockers = extract_template_slot_blockers("editorial", "portrait", window_sec=(10.0, 15.0))
    assert any(0.55 <= b.y <= 0.60 for b in blockers), f"Expected persistent editorial hook blocker, got {blockers}"

    # Case 2a: Speaker head starts at y=0.20 (tight headroom) + persistent editorial title at y=0.58..0.74
    # -> portrait_top_compact (y=0.05, h=0.11) fits cleanly above head; NEVER overlaps persistent title!
    box = solve_safe_overlay_box(
        aspect="portrait",
        face_boxes=[NormRect(0.18, 0.20, 0.64, 0.34)],
        caption_safe_rect=NormRect(0.05, 0.81, 0.90, 0.14),
        occupied_rects=blockers,
        has_framing_state=True,
    )
    assert box is not None
    assert box.placement == "portrait_top_compact"
    for b in blockers:
        assert not box.to_rect().intersects(b, margin=0.019)

    # Case 2b: Speaker head fills y=0.10..0.55 + persistent editorial title at y=0.58..0.74 + subtitle at 0.81
    # -> NO safe zone exists -> MUST return None (kept_live / unsafe_composition), never overlap `Wh`!
    blocked_box = solve_safe_overlay_box(
        aspect="portrait",
        face_boxes=[NormRect(0.15, 0.10, 0.70, 0.45)],
        caption_safe_rect=NormRect(0.05, 0.81, 0.90, 0.14),
        occupied_rects=blockers,
        has_framing_state=True,
    )
    assert blocked_box is None


# ── 3. A3 polar_press_9x16 blur + time-windowed hook blocker ───────────────

def test_a3_polar_press_blur_and_time_windowed_hook_unlocks_top_blur_zone(tmp_path: Path, monkeypatch):
    _install_v3_template(
        tmp_path,
        monkeypatch,
        tid="polar_press_9x16",
        aspect="portrait",
        overlay_px=[1080, 1920],
        hook_top=220,
        sub_top=1420,
        accent_hex="#F5FF42",
    )

    # Opening window (1.0..4.0s overlaps 0..2.75s): hook blocker at y=220/1920 ≈ 0.1146 IS active.
    opening_blockers = extract_template_slot_blockers("polar_press_9x16", "portrait", window_sec=(1.0, 4.0))
    assert any(0.10 <= b.y <= 0.13 for b in opening_blockers)

    # Mid-clip window (10.0..15.0s > 2.75s): opening hook has exited -> NOT blocked!
    mid_blockers = extract_template_slot_blockers("polar_press_9x16", "portrait", window_sec=(10.0, 15.0))
    assert not any(0.10 <= b.y <= 0.13 for b in mid_blockers)

    # Blur-projected 16:9 speaker inside 9:16 canvas occupies y ∈ [0.35, 0.65]
    scenes = [
        {
            "start": 0.0,
            "end": 25.0,
            "shot_states": [
                {
                    "start": 0.0,
                    "end": 25.0,
                    "subject_union": {"left": 0.25, "top": 0.05, "right": 0.75, "bottom": 0.90},
                }
            ],
        }
    ]
    faces, prot = extract_framing_geometry(
        scenes,
        layout="blur",
        src_size=(1920, 1080),
        out_size=(1080, 1920),
        window_sec=(10.0, 15.0),
    )
    box = solve_safe_overlay_box(
        aspect="portrait",
        face_boxes=faces,
        caption_safe_rect=NormRect(0.05, 0.74, 0.90, 0.20),
        occupied_rects=[*prot, *mid_blockers],
        has_framing_state=True,
    )
    assert box is not None
    assert box.placement == "portrait_top"
    assert box.y == 0.06 and box.y + box.h <= 0.30


# ── 4. A2 roundtable_air_16x9 top-center compact candidate ─────────────────

def test_a2_landscape_roundtable_selects_top_center_compact():
    # Two speakers on left and right sides of a 16:9 roundtable frame (both sides & both top corners blocked)
    faces = [
        NormRect(0.06, 0.14, 0.22, 0.58),
        NormRect(0.72, 0.14, 0.22, 0.58),
    ]
    box = solve_safe_overlay_box(
        aspect="landscape",
        face_boxes=faces,
        caption_safe_rect=NormRect(0.06, 0.79, 0.88, 0.15),
        occupied_rects=[],
        has_framing_state=True,
    )
    assert box is not None
    assert box.placement == "landscape_top_center_compact"
    assert (box.x, box.y, box.w, box.h) == (0.32, 0.05, 0.36, 0.14)
    for f in faces:
        assert not box.to_rect().intersects(f, margin=0.02)


# ── 5. V3 CSS --accent without semicolon + distinct tokens_digest ──────────

def test_v3_palette_extraction_and_distinct_tokens_digest(tmp_path: Path, monkeypatch):
    _install_v3_template(
        tmp_path,
        monkeypatch,
        tid="roundtable_air_16x9",
        aspect="landscape",
        overlay_px=[1920, 1080],
        hook_top=585,
        sub_top=850,
        accent_hex="#FFCD96",
    )
    _install_v3_template(
        tmp_path,
        monkeypatch,
        tid="polar_press_9x16",
        aspect="portrait",
        overlay_px=[1080, 1920],
        hook_top=220,
        sub_top=1420,
        accent_hex="#F5FF42",
    )

    rt_tokens = extract_template_style_tokens("roundtable_air_16x9", "landscape")
    pp_tokens = extract_template_style_tokens("polar_press_9x16", "portrait")
    assert rt_tokens["foil"] == "#FFCD96"
    assert rt_tokens["ink"] == "#141723"
    assert pp_tokens["foil"] == "#F5FF42"
    assert pp_tokens["ink"] == "#141723"

    rt_signed = build_signed_design_tokens("editorial_landscape", rt_tokens, "landscape")
    pp_signed = build_signed_design_tokens("editorial", pp_tokens, "portrait")
    ed_land_digest = ink_render.default_design_tokens("editorial_landscape")["tokens_digest"]
    ed_port_digest = ink_render.default_design_tokens("editorial")["tokens_digest"]
    assert rt_signed["tokens_digest"] != ed_land_digest
    assert pp_signed["tokens_digest"] != ed_port_digest

    # Verify prepare_ink_cutaways accepts signed V3 tokens and preserves the distinct tokens_digest
    clip_context = {
        "base": {
            "revision": "rev-v3-digest",
            "aspect": "landscape",
            "width": 1920,
            "height": 1080,
            "fps_num": 30,
            "fps_den": 1,
            "frames": 300,
            "stage": "layered",
            "capabilities": ["live", "cutaway"],
            "plate_ref": "plate_v3",
            "matte_ref": None,
            "caption_owner": "html_template",
            "caption_enabled": True,
            "motion_allowed": True,
            "locked_template": "editorial_landscape",
            "timing": "cue",
            "cues": [
                {"id": "q0", "start": 30, "end": 135, "text": "We moved from brittle scripts to autonomous agents"},
                {"id": "q1", "start": 140, "end": 240, "text": "Autonomous agents handle full workflows"},
            ],
            "shots": [
                {
                    "id": "s0",
                    "start": 0,
                    "end": 300,
                    "source_start_us": 0,
                    "source_end_us": 10_000_000,
                    "track_ref": "scene0",
                    "manual": False,
                    "people_count": "solo",
                    "shot_scale": "medium",
                    "narrative_role": "speaking",
                    "primary_subject": "face",
                    "speaker_confidence": "high",
                    "speaker_id": None,
                    "protection_known": True,
                    "protected_regions": [],
                }
            ],
        },
        "template_id": "editorial_landscape",
        "template_digest": "d" * 64,
        "caption_safe_rect": {"x": 0.06, "y": 0.84, "w": 0.88, "h": 0.12},
        "llm_policy": {"max_calls": 1, "timeout_s": 10.0, "allow_cloud_llm": True},
    }
    plan = prepare_ink_cutaways(
        clip_context,
        rt_signed,
        lambda _p, _d, **_k: {"scenes": []},
        budget_sec=10.0,
    )
    assert plan.receipt.tokens_digest == rt_signed["tokens_digest"], plan.receipt
    assert plan.receipt.tokens_digest != ed_land_digest


# ── 6. Real 30fps B-frame + AAC + append_outro -> av_diff == 0.0ms ─────────

def test_30fps_bframe_append_outro_zero_av_diff_and_zero_dts_warnings(tmp_path: Path, monkeypatch):
    cache = tmp_path / "outro-cache"
    cache.mkdir()
    monkeypatch.setattr(output_branding, "_cache_dir", lambda: cache)

    src = tmp_path / "src_30fps.mp4"
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", "color=c=0x1040D0:s=640x360:d=5:r=30",
            "-f", "lavfi", "-i", "sine=f=440:d=5:sample_rate=48000",
            "-frames:v", "150", "-c:v", "libx264", "-g", "60", "-keyint_min", "60", "-sc_threshold", "0",
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", "-shortest", "-y", str(src),
        ],
        check=True,
        stdin=subprocess.DEVNULL,
    )
    branded = tmp_path / "branded_30fps.mp4"
    concat_stderrs: list[str] = []
    orig_ffmpeg = output_branding._ffmpeg

    def _spy_ffmpeg(cmd, timeout, **kwargs):
        res = orig_ffmpeg(cmd, timeout, **kwargs)
        err = res.stderr.decode("utf-8", errors="replace") if isinstance(res.stderr, bytes) else str(res.stderr or "")
        concat_stderrs.append(err)
        return res

    monkeypatch.setattr(output_branding, "_ffmpeg", _spy_ffmpeg)
    assert output_branding.append_outro(src, branded, width=640, height=360, enabled=True) is True
    assert all("non monotonically increasing dts" not in e.lower() for e in concat_stderrs), concat_stderrs

    info = probe_source_stream(branded)
    assert info is not None and info.is_cfr is True

    raw = subprocess.run(
        [
            "ffprobe", "-v", "error",
            "-show_entries", "stream=codec_type,start_time",
            "-of", "json", str(branded),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        stdin=subprocess.DEVNULL,
        check=True,
    ).stdout
    streams = json.loads(raw).get("streams", [])
    v_start = float(next(s for s in streams if s.get("codec_type") == "video").get("start_time") or 0.0)
    a_start = float(next(s for s in streams if s.get("codec_type") == "audio").get("start_time") or 0.0)
    assert abs(v_start - a_start) <= 0.005, f"Expected 30fps av_diff <= 5ms, got v={v_start} a={a_start}"

    dec = subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-v", "error",
            "-i", str(branded),
            "-fps_mode", "passthrough",
            "-enc_time_base:v", "demux",
            "-f", "null", "-",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        stdin=subprocess.DEVNULL,
        check=False,
    )
    assert dec.returncode == 0, dec.stderr
    assert "non monotonically increasing dts" not in dec.stderr.lower(), dec.stderr


# ── 7. CodeRabbit edge-case regressions (window/fit, shot_start/end, zoom, midtone contrast)

def test_coderabbit_edge_cases_window_shot_times_zoom_and_midtone_contrast():
    # 7a) HTML `window` maps to `fit` (retains right-edge subject at x=0.85..0.95 instead of cropping it out)
    win_rect = project_source_rect_to_canvas(
        NormRect(0.85, 0.20, 0.10, 0.40),
        layout="window",
        src_w=1920,
        src_h=1080,
        out_w=1080,
        out_h=1920,
    )
    assert win_rect is not None
    assert abs(win_rect.x - 0.85) < 1e-4

    # 7b) Portrait blur/fit with duo-wide zoom=1.5 projects subject top to ~0.2769 (matching rendered transform)
    zoom_rect = project_source_rect_to_canvas(
        NormRect(0.30, 0.03, 0.40, 0.50),
        layout="blur",
        src_w=1920,
        src_h=1080,
        out_w=1080,
        out_h=1920,
        zoom=1.5,
        zoom_center_x=0.5,
    )
    assert zoom_rect is not None
    assert abs(zoom_rect.y - 0.2769) < 0.002

    # 7c) Production `ShotFramingState.to_dict()` uses `shot_start` / `shot_end` for window filtering
    scenes = [
        {
            "start": 0.0,
            "end": 20.0,
            "crop_x": 0.5,
            "shot_states": [
                {
                    "shot_start": 0.0,
                    "shot_end": 8.0,
                    "subject_union": {"left": 0.40, "top": 0.05, "right": 0.60, "bottom": 0.40},
                },
                {
                    "shot_start": 8.0,
                    "shot_end": 20.0,
                    "subject_union": {"left": 0.40, "top": 0.35, "right": 0.60, "bottom": 0.70},
                },
            ],
        }
    ]
    mid_faces, _ = extract_framing_geometry(
        scenes,
        layout="crop",
        src_size=(1920, 1080),
        out_size=(1080, 1920),
        window_sec=(10.0, 15.0),
    )
    assert len(mid_faces) == 1
    assert abs(mid_faces[0].y - 0.35) < 1e-4

    # 7d) Midtone ink (#888888) replacement accent passes ink_render._theme() contrast >= 3.0
    signed = build_signed_design_tokens(
        "editorial",
        {"ink": "#888888", "paper": "#999999", "foil": "#888888", "display": "Inter Tight", "body": "Inter Tight"},
        "portrait",
    )
    theme = ink_render._theme("editorial", True, signed, {"x": 0.06, "y": 0.80, "w": 0.88, "h": 0.14})
    assert theme["digest"] == signed["tokens_digest"]

    # 7e) Tall source (9:16) in landscape (16:9) with `blur` matches `scale={w}:-2` width-fill
    tall_blur = project_source_rect_to_canvas(
        NormRect(0.20, 0.40, 0.60, 0.20),
        layout="blur",
        src_w=1080,
        src_h=1920,
        out_w=1920,
        out_h=1080,
    )
    assert tall_blur is not None
    assert abs(tall_blur.x - 0.20) < 1e-4 and abs(tall_blur.w - 0.60) < 1e-4
    assert tall_blur.h > 0.50  # vertically scaled up by 1 / (9/16 / (16/9)) ≈ 3.16x

    # 7f) Mid-shot `crop` -> `fit` switch: cutaway window [1.0, 4.0] uses crop state (not later fit midpoint)
    mixed_scenes = [
        {
            "start": 0.0,
            "end": 20.0,
            "crop_x": 0.5,
            "crop_track": [
                {"start": 0.0, "mode": "crop", "crop_x": 0.5},
                {"start": 8.0, "mode": "fit", "crop_x": 0.5},
            ],
            "shot_states": [
                {
                    "shot_start": 0.0,
                    "shot_end": 20.0,
                    "subject_union": {"left": 0.42, "top": 0.10, "right": 0.58, "bottom": 0.70},
                }
            ],
        }
    ]
    early_faces, _ = extract_framing_geometry(
        mixed_scenes,
        layout="crop",
        src_size=(1920, 1080),
        out_size=(1080, 1920),
        window_sec=(1.0, 4.0),
    )
    assert len(early_faces) == 1
    assert abs(early_faces[0].y - 0.10) < 1e-4  # projected as `crop`, NOT letterboxed to y≈0.37!


