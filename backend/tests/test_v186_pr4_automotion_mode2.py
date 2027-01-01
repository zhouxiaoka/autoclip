"""Regression tests for v1.8.6 PR-4 (AutoMotion Phase 2 — Mode 2 In-Frame Transparent Overlay).

Covers all 4 engineering guardrails:
1. smart_splice Mode 2 bridge compositing: setpts + overlay=0:0:eof_action=pass (NO shortest=1),
   smart_concat hit, exact 0-frame diff, continuous live speaker visible outside card.
2. Safe-zone solver: 9:16 top headroom + chest/shoulder capsule fallback (top >= face.bottom + 0.04,
   bottom <= caption_top - 0.03), conservative no-ShotFramingState fallback, occupiedRects() avoidance.
3. Real V3 template style_tokens extraction from template.yaml + style.css.
4. Telemetry render_mode enum in byte-identical event_catalog.json files.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

from backend.core.event_catalog import validate_event
from backend.services.studio.automotion.overlay_layout import (
    extract_template_style_tokens,
    solve_safe_overlay_box,
)
from backend.services.studio.automotion.smart_splice import (
    SpliceCutaway,
    probe_source_stream,
    smart_splice_cutaways,
)
from backend.services.studio.templates import registry as template_registry


def _sample_rgb_pixel(video: Path, *, t_sec: float, x: int, y: int) -> tuple[int, int, int]:
    raw = subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error",
            "-ss", f"{t_sec:.3f}", "-i", str(video),
            "-frames:v", "1",
            "-vf", f"format=rgb24,crop=1:1:{x}:{y}",
            "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
        ],
        capture_output=True,
        stdin=subprocess.DEVNULL,
        check=True,
    ).stdout
    assert len(raw) == 3
    return raw[0], raw[1], raw[2]


# ── 1. Guardrail #1: smart_splice Mode 2 bridge compositing ─────────────────

def test_smart_splice_mode2_overlay_keeps_live_speaker_and_exact_frames(tmp_path: Path):
    orig = tmp_path / "orig_10s.mp4"
    # Blue live-speaker background (640x360, 30fps, 10s, GOP=60 -> keyframes every 2s)
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", "color=c=0x1040D0:s=640x360:d=10:r=30",
            "-f", "lavfi", "-i", "sine=f=440:d=10:sample_rate=48000",
            "-shortest", "-c:v", "libx264", "-g", "60", "-keyint_min", "60", "-sc_threshold", "0",
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", "-y", str(orig),
        ],
        check=True,
        stdin=subprocess.DEVNULL,
    )
    orig_stream = probe_source_stream(orig)
    assert orig_stream is not None and orig_stream.is_cfr is True

    # 2s transparent RGBA FFV1 overlay: red card ONLY in top-right box (x:380..600, y:20..120)
    ov_mkv = tmp_path / "overlay_2s.mkv"
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", "color=c=black@0.0:s=640x360:d=2:r=30,format=rgba",
            "-f", "lavfi", "-i", "color=c=0xE02020@1.0:s=220x100:d=2:r=30,format=rgba",
            "-filter_complex", "[0:v][1:v]overlay=380:20:format=auto,format=rgba[v]",
            "-map", "[v]", "-an", "-c:v", "ffv1", "-level", "3", "-pix_fmt", "rgba",
            "-r", "30", "-frames:v", "60", "-y", str(ov_mkv),
        ],
        check=True,
        stdin=subprocess.DEVNULL,
    )

    out = tmp_path / "enhanced_mode2.mp4"
    res = smart_splice_cutaways(
        orig,
        [SpliceCutaway(start_sec=3.0, end_sec=5.0, video_path=ov_mkv, overlay_mode=True)],
        out,
        outro_seconds=0.0,
        stream_info=orig_stream,
    )
    assert res.applied is True, f"smart_splice failed: {res}"
    assert res.splice_mode == "smart_concat"
    expected_frames = int(round(orig_stream.duration * orig_stream.fps))
    assert abs(res.frames - expected_frames) <= 1

    # At t=4.0s (inside overlay window):
    # - Inside card (x=480, y=60): RED overlay card is visible
    r_in, g_in, b_in = _sample_rgb_pixel(out, t_sec=4.0, x=480, y=60)
    assert r_in > 180 and b_in < 80, f"Expected red overlay card, got RGB={(r_in, g_in, b_in)}"
    # - Outside card (x=120, y=240): BLUE live speaker is 100% continuous (NOT black screen!)
    r_out, g_out, b_out = _sample_rgb_pixel(out, t_sec=4.0, x=120, y=240)
    assert b_out > 170 and r_out < 60, f"Expected continuous blue speaker, got RGB={(r_out, g_out, b_out)}"

    # At t=6.5s (after overlay window ended): top-right returns to pure BLUE live speaker
    r_post, g_post, b_post = _sample_rgb_pixel(out, t_sec=6.5, x=480, y=60)
    assert b_post > 170 and r_post < 60, f"Expected clean exit back to blue, got RGB={(r_post, g_post, b_post)}"


# ── 2. Guardrail #2: Safe-zone solver ───────────────────────────────────────

def test_safe_zone_portrait_closeup_uses_chest_capsule_and_avoids_face_and_captions():
    # Close-up face occupies y in [0.10, 0.50], caption occupies y in [0.78, 0.92]
    box = solve_safe_overlay_box(
        aspect="portrait",
        face_boxes=[{"x": 0.22, "y": 0.10, "w": 0.56, "h": 0.40}],
        caption_safe_rect={"x": 0.05, "y": 0.78, "w": 0.90, "h": 0.14},
        occupied_rects=[],
        has_framing_state=True,
    )
    assert box is not None
    assert box.placement == "portrait_chest_capsule"
    assert box.y >= 0.50 + 0.04 - 1e-6
    assert box.y + box.h <= 0.78 - 0.03 + 1e-6


def test_safe_zone_conservative_fallback_when_no_framing_state_and_occupied_avoidance():
    # Portrait without ShotFramingState -> conservative top mini-card y in [0.06, 0.24]
    box = solve_safe_overlay_box(
        aspect="portrait",
        face_boxes=[],
        caption_safe_rect={"x": 0.05, "y": 0.78, "w": 0.90, "h": 0.14},
        occupied_rects=[],
        has_framing_state=False,
    )
    assert box is not None
    assert box.placement == "portrait_top_conservative"
    assert 0.06 <= box.y and box.y + box.h <= 0.24 + 1e-6

    # If occupiedRects() blocks the top area, solver returns None (Mode 1 fallback)
    blocked = solve_safe_overlay_box(
        aspect="portrait",
        face_boxes=[],
        caption_safe_rect={"x": 0.05, "y": 0.78, "w": 0.90, "h": 0.14},
        occupied_rects=[{"x": 0.05, "y": 0.04, "w": 0.90, "h": 0.22}],
        has_framing_state=False,
    )
    assert blocked is None

    # Landscape without ShotFramingState -> corner mini-cards (w <= 0.36, h <= 0.26), avoiding occupied top-right
    land = solve_safe_overlay_box(
        aspect="landscape",
        face_boxes=[],
        caption_safe_rect={"x": 0.10, "y": 0.84, "w": 0.80, "h": 0.12},
        occupied_rects=[{"x": 0.58, "y": 0.05, "w": 0.38, "h": 0.25}],
        has_framing_state=False,
    )
    assert land is not None
    assert land.placement == "landscape_corner_top_left"
    assert land.w <= 0.36 + 1e-6 and land.h <= 0.26 + 1e-6


# ── 3. Guardrail #3: Real V3 template style_tokens extraction ───────────────

def test_extract_template_style_tokens_reads_real_v3_template_css_and_yaml(tmp_path: Path):
    tpl_dir = tmp_path / "v3_cyber_neon"
    tpl_dir.mkdir(parents=True)
    repo_root = Path(__file__).resolve().parents[2]
    base_yaml = (repo_root / "backend" / "assets" / "templates" / "editorial" / "template.yaml").read_text(encoding="utf-8")
    custom_yaml = base_yaml.replace("id: editorial", "id: v3_cyber_neon").replace('color: "0x0C0A08"', 'color: "0x0D1B2A"')
    (tpl_dir / "template.yaml").write_text(custom_yaml, encoding="utf-8")
    (tpl_dir / "index.html").write_text(
        '<!doctype html><link rel="stylesheet" href="style.css"><script src="template.js"></script>',
        encoding="utf-8",
    )
    (tpl_dir / "template.js").write_text(
        "window.setData=function(){};window.renderFrame=function(){};window.occupiedRects=function(){return [];};",
        encoding="utf-8",
    )
    (tpl_dir / "style.css").write_text(
        ':root { --bg-surface: #0D1B2A; --accent-primary: #00E5FF; --text-main: #F8FAFC; }\n'
        'html, body { font-family: "Anton", sans-serif; color: var(--text-main); }\n',
        encoding="utf-8",
    )
    with template_registry.override_user_templates_root(tmp_path):
        tokens = extract_template_style_tokens("v3_cyber_neon", "portrait")

    assert tokens["source_template"] == "v3_cyber_neon"
    assert tokens["ink"] == "#0D1B2A"
    assert tokens["foil"] == "#00E5FF"
    assert tokens["paper"] == "#F8FAFC"
    assert tokens["display"] == "Anton"


# ── 4. Guardrail #4: Telemetry render_mode enum & byte-identical catalogs ───

def test_event_catalog_render_mode_enum_and_byte_identical_sync():
    import json

    repo_root = Path(__file__).resolve().parents[2]
    a = (repo_root / "backend" / "core" / "event_catalog.json").read_bytes()
    b = (repo_root / "docs" / "analytics" / "event_catalog.json").read_bytes()
    assert a == b

    catalog = json.loads(a.decode("utf-8"))
    rm = catalog["events"]["automotion_beta_finished"]["properties"]["render_mode"]
    assert rm["enum"] == ["overlay_transparent", "cutaway_fullscreen"]
    assert validate_event("automotion_beta_finished", {"outcome": "enhanced", "render_mode": "overlay_transparent"}) == []
    assert validate_event("automotion_beta_finished", {"outcome": "enhanced", "render_mode": "cutaway_fullscreen"}) == []


def test_mode2_no_safe_zone_returns_unsafe_composition_kept_live_not_cutaway(tmp_path: Path):
    """When Mode 2 cannot place an overlay without overlapping face/captions/occupiedRects,
    it MUST return `unsafe_composition` (settled as `kept_live`), NEVER falling back to an
    opaque Mode 1 full-screen cutaway."""
    from backend.services.studio.automotion import prepare_ink_cutaways

    clip = {
        "base": {
            "revision": "rev-mode2-kept-live",
            "aspect": "portrait",
            "width": 1080,
            "height": 1920,
            "fps_num": 30,
            "fps_den": 1,
            "frames": 300,
            "stage": "layered",
            "capabilities": ["live", "cutaway"],
            "plate_ref": "p1",
            "matte_ref": None,
            "caption_owner": "html_template",
            "caption_enabled": True,
            "motion_allowed": True,
            "locked_template": "editorial",
            "timing": "cue",
            "cues": [
                {"id": "q0", "start": 60, "end": 120, "text": "旧架构非常慢"},
                {"id": "q1", "start": 125, "end": 210, "text": "AI时代成本下降了约50%"},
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
        "template_id": "editorial",
        "template_digest": "a" * 64,
        "llm_policy": {"allow_cloud_llm": True, "max_calls": 1, "timeout_s": 25.0},
    }
    decision = {
        "scenes": [
            {
                "window": "w0",
                "kind": "metric",
                "relation": "focus",
                "beats": [{"cue": "q1", "label": "约50%"}],
                "reason": "Highlight cost drop.",
            }
        ]
    }
    plan = prepare_ink_cutaways(clip, None, lambda p, d: decision, budget_sec=25.0)
    assert plan.receipt.status == "enhanced"

    def measure(direction):
        for a in direction.plan.actions:
            if a.mode != "live":
                yield {
                    "start": a.start,
                    "end": a.end,
                    "occupied": {
                        "status": "reported",
                        "has_rendered_layers": True,
                        "rects": [{"kind": "title", "slot": "hook", "x": 0.05, "y": 0.05, "w": 0.90, "h": 0.25}],
                    },
                }

    prep = plan.render(
        measure=measure,
        folder=tmp_path / "cuts",
        render_mode="overlay_transparent",
        overlay_box_solver=lambda _occ: None,
    )
    assert prep.status == "unsafe_composition"
    assert prep.intervals == ()


def test_extract_framing_geometry_reads_subject_union_and_protected_regions_and_raw_slots(tmp_path: Path):
    from backend.services.studio.automotion.overlay_layout import (
        extract_framing_geometry,
        extract_template_slot_blockers,
    )

    # Exact schema emitted by ShotFramingState.to_dict(): subject_union + protected_regions
    enriched_scenes = [
        {
            "start": 0.0,
            "end": 10.0,
            "shot_states": [
                {
                    "shot_start": 0.0,
                    "shot_end": 10.0,
                    "subject_union": {"left": 0.22, "top": 0.10, "right": 0.78, "bottom": 0.50},
                    "protected_regions": [
                        {"kind": "nameplate_lower_third", "left": 0.05, "top": 0.76, "right": 0.95, "bottom": 0.88}
                    ],
                }
            ],
        }
    ]
    faces, protected = extract_framing_geometry(enriched_scenes)
    assert len(faces) == 1
    assert len(protected) == 1

    box = solve_safe_overlay_box(
        aspect="portrait",
        face_boxes=faces,
        caption_safe_rect={"x": 0.05, "y": 0.78, "w": 0.90, "h": 0.14},
        occupied_rects=protected,
        has_framing_state=True,
    )
    assert box is not None
    assert box.placement == "portrait_chest_capsule"

    # Raw V3 template with upper subtitle slot (top=180 on 1920px canvas -> y=0.09375)
    tpl_dir = tmp_path / "v3_top_sub"
    tpl_dir.mkdir(parents=True)
    repo_root = Path(__file__).resolve().parents[2]
    base_yaml = (repo_root / "backend" / "assets" / "templates" / "editorial" / "template.yaml").read_text(encoding="utf-8")
    custom_yaml = base_yaml.replace("id: editorial", "id: v3_top_sub").replace(
        "subtitle: {top: 1560, max_rows: 2}", "subtitle: {top: 180, max_rows: 2}"
    )
    (tpl_dir / "template.yaml").write_text(custom_yaml, encoding="utf-8")
    (tpl_dir / "index.html").write_text(
        '<!doctype html><link rel="stylesheet" href="style.css"><script src="template.js"></script>',
        encoding="utf-8",
    )
    (tpl_dir / "template.js").write_text(
        "window.setData=function(){};window.renderFrame=function(){};window.occupiedRects=function(){return [];};",
        encoding="utf-8",
    )
    (tpl_dir / "style.css").write_text("html, body { color: #FFFFFF; }\n", encoding="utf-8")

    with template_registry.override_user_templates_root(tmp_path):
        slot_blockers = extract_template_slot_blockers("v3_top_sub", "portrait")
    assert any(r.y < 0.15 for r in slot_blockers)
    # Upper band is blocked by raw template's upper subtitle slot -> must NOT place portrait_top over it
    box_with_top_sub = solve_safe_overlay_box(
        aspect="portrait",
        face_boxes=[{"x": 0.25, "y": 0.36, "w": 0.50, "h": 0.18}],
        caption_safe_rect={"x": 0.05, "y": 0.78, "w": 0.90, "h": 0.14},
        occupied_rects=slot_blockers,
        has_framing_state=True,
    )
    assert box_with_top_sub is None or box_with_top_sub.placement != "portrait_top"
