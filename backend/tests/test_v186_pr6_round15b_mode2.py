"""Regression tests for v1.8.6 Round 15b (Mode 2 Track A P0/P1/P2 fixes).

1. P0a: 23.976fps / 30fps libx264 + append_outro -> exact 0.0000% CFR drift -> smart_concat hit + 0 DTS errors.
2. P0b: single_pass_fallback Mode 2 overlay -> v_start == a_start (av_diff == 0.0ms) + 0 non-monotonic DTS.
3. P0c: schema_invalid reduction (missing_metric, bilingual missing_quote, bad_relation) in Tier 1.
4. P1: V3 templates (e.g. roundtable_air_16x9) natively keep template_id & style tokens in Mode 2.
5. P2: 9:16 gesture avoidance prefers upper headroom band (y in [0.06, 0.28]) and slimmer chest capsule.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path
from unittest.mock import Mock

from backend.services import output_branding
from backend.services.studio.automotion import prepare_ink_cutaways
from backend.services.studio.automotion.overlay_layout import (
    extract_template_style_tokens,
    solve_safe_overlay_box,
)
from backend.services.studio.automotion.smart_splice import (
    SpliceCutaway,
    _run_single_pass_fallback,
    probe_source_stream,
    smart_splice_cutaways,
)
from backend.services.studio.templates import registry as template_registry


def _probe_stream_starts(path: Path) -> tuple[float, float]:
    raw = subprocess.run(
        [
            "ffprobe", "-v", "error",
            "-show_entries", "stream=codec_type,start_time",
            "-of", "json", str(path),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        stdin=subprocess.DEVNULL,
        check=True,
    ).stdout
    streams = json.loads(raw).get("streams", [])
    v = next(s for s in streams if s.get("codec_type") == "video")
    a = next(s for s in streams if s.get("codec_type") == "audio")
    return float(v.get("start_time") or 0.0), float(a.get("start_time") or 0.0)


def _assert_zero_dts_warnings(path: Path) -> None:
    dec = subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-v", "error",
            "-i", str(path),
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
    assert dec.returncode == 0, f"Strict decode failed: {dec.stderr}"
    assert "non monotonically increasing dts" not in dec.stderr.lower(), dec.stderr


def _make_transparent_overlay(path: Path, *, fps: str, frames: int) -> None:
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", f"color=c=black@0.0:s=640x360:d=3:r={fps},format=rgba",
            "-f", "lavfi", "-i", f"color=c=0xE02020@0.9:s=200x80:d=3:r={fps},format=rgba",
            "-filter_complex", "[0:v][1:v]overlay=380:20:format=auto,format=rgba[v]",
            "-map", "[v]", "-an", "-c:v", "ffv1", "-level", "3", "-pix_fmt", "rgba",
            "-r", fps, "-frames:v", str(frames), "-y", str(path),
        ],
        check=True,
        stdin=subprocess.DEVNULL,
    )


# ── 1. P0a & P0b: 23.976fps outro CFR + smart_concat + single_pass_fallback ─

def test_23976_outro_preserves_exact_cfr_hits_smart_concat_and_fallback_zero_av_diff(tmp_path: Path, monkeypatch):
    cache = tmp_path / "outro-cache"
    cache.mkdir()
    monkeypatch.setattr(output_branding, "_cache_dir", lambda: cache)

    src = tmp_path / "src_23976.mp4"
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", "color=c=0x1040D0:s=640x360:d=8:r=24000/1001",
            "-f", "lavfi", "-i", "sine=f=440:d=8:sample_rate=48000",
            "-shortest", "-c:v", "libx264", "-g", "48", "-keyint_min", "48", "-sc_threshold", "0",
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", "-y", str(src),
        ],
        check=True,
        stdin=subprocess.DEVNULL,
    )
    branded = tmp_path / "branded_23976.mp4"
    assert output_branding.append_outro(src, branded, width=640, height=360, enabled=True) is True

    info = probe_source_stream(branded)
    assert info is not None
    drift = abs(float(info.avg_frame_rate) - float(info.r_frame_rate)) / float(info.r_frame_rate)
    assert info.is_cfr is True, f"23.976fps + outro must stay CFR, got drift={drift:.4%}"
    assert drift < 0.0005

    ov_mkv = tmp_path / "ov_23976.mkv"
    _make_transparent_overlay(ov_mkv, fps="24000/1001", frames=48)

    # P0a: smart_splice MUST hit smart_concat on 23.976fps branded output
    out_sc = tmp_path / "enh_smart_concat.mp4"
    res_sc = smart_splice_cutaways(
        branded,
        [SpliceCutaway(start_sec=2.0, end_sec=4.0, video_path=ov_mkv, overlay_mode=True)],
        out_sc,
        outro_seconds=1.8,
        stream_info=info,
    )
    assert res_sc.applied is True, res_sc
    assert res_sc.splice_mode == "smart_concat"
    _assert_zero_dts_warnings(out_sc)

    # P0b: single_pass_fallback MUST also guarantee av_diff == 0.0ms and 0 non-monotonic DTS
    out_fb = tmp_path / "enh_fallback.mp4"
    res_fb = _run_single_pass_fallback(
        branded,
        [SpliceCutaway(start_sec=2.0, end_sec=4.0, video_path=ov_mkv, overlay_mode=True)],
        out_fb,
        stream=info,
        outro_seconds=1.8,
        ffmpeg_bin="ffmpeg",
        ffprobe_bin="ffprobe",
    )
    assert res_fb.applied is True, res_fb
    v_start, a_start = _probe_stream_starts(out_fb)
    assert abs(v_start - a_start) <= 0.002, f"Expected av_diff ~0.0ms, got v={v_start} a={a_start}"
    _assert_zero_dts_warnings(out_fb)


# ── 2. P0c: schema_invalid reduction (missing_metric, missing_quote, bad_relation) ─

def _clip_with_cues(cues):
    return {
        "base": {
            "revision": "rev-r15b",
            "aspect": "portrait",
            "width": 1080,
            "height": 1920,
            "fps_num": 30,
            "fps_den": 1,
            "frames": 600,
            "stage": "layered",
            "capabilities": ["live", "cutaway"],
            "plate_ref": "plate_1",
            "matte_ref": None,
            "caption_owner": "html_template",
            "caption_enabled": True,
            "motion_allowed": True,
            "locked_template": "editorial",
            "timing": "cue",
            "cues": cues,
            "shots": [
                {
                    "id": "s0",
                    "start": 0,
                    "end": 600,
                    "source_start_us": 0,
                    "source_end_us": 20_000_000,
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


def test_tier1_recovers_missing_metric_bilingual_missing_quote_and_bad_relation():
    # A2-like: LLM picks kind='metric' for non-numeric interview contrast
    cues_a2 = [
        {"id": "q0", "start": 30, "end": 120, "text": "Small teams move faster than big companies"},
        {"id": "q1", "start": 125, "end": 220, "text": "Because small teams ship every day"},
    ]
    out_a2 = prepare_ink_cutaways(
        _clip_with_cues(cues_a2),
        None,
        Mock(
            return_value={
                "scenes": [
                    {
                        "window": "w0",
                        "kind": "metric",
                        "relation": "focus",
                        "beats": [
                            {"cue": "q0", "label": "big companies"},
                            {"cue": "q1", "label": "small teams"},
                        ],
                        "reason": "Compare speed.",
                    }
                ]
            }
        ),
        budget_sec=25.0,
    )
    assert out_a2.receipt.status == "enhanced", out_a2.receipt

    # A3-like: Bilingual cue where LLM mixes EN + ZH separator
    cues_a3 = [
        {"id": "q0", "start": 30, "end": 120, "text": "Lawyers discover hidden risks\n律师发现隐藏风险"},
        {"id": "q1", "start": 125, "end": 220, "text": "Founders sign without reading\n创始人不看条款就签字"},
    ]
    out_a3 = prepare_ink_cutaways(
        _clip_with_cues(cues_a3),
        None,
        Mock(
            return_value={
                "scenes": [
                    {
                        "window": "w0",
                        "kind": "contrast",
                        "relation": "pair",
                        "beats": [
                            {"cue": "q0", "label": "Lawyers discover | 发现风险"},
                            {"cue": "q1", "label": "Founders sign | 直接签字"},
                        ],
                        "reason": "Contrast behavior.",
                    }
                ]
            }
        ),
        budget_sec=25.0,
    )
    assert out_a3.receipt.status == "enhanced", out_a3.receipt

    # A4b-like: bad_relation (contrast with 3 beats -> auto-reconciled to process/parts)
    cues_a4 = [
        {"id": "q0", "start": 30, "end": 100, "text": "First build the prototype"},
        {"id": "q1", "start": 105, "end": 175, "text": "Then test with real users"},
        {"id": "q2", "start": 180, "end": 250, "text": "Finally scale the factory"},
    ]
    out_a4 = prepare_ink_cutaways(
        _clip_with_cues(cues_a4),
        None,
        Mock(
            return_value={
                "scenes": [
                    {
                        "window": "w0",
                        "kind": "contrast",
                        "relation": "pair",
                        "beats": [
                            {"cue": "q0", "label": "build the prototype"},
                            {"cue": "q1", "label": "test with real users"},
                            {"cue": "q2", "label": "scale the factory"},
                        ],
                        "reason": "Three steps.",
                    }
                ]
            }
        ),
        budget_sec=25.0,
    )
    assert out_a4.receipt.status == "enhanced", out_a4.receipt


# ── 3. P2: 9:16 gesture avoidance (upper headroom priority + slimmer capsule) ─

def test_portrait_prefers_upper_headroom_for_gesture_avoidance_and_slimmer_chest_fallback():
    # Medium-close speaker (face.top = 0.22): MUST prefer portrait_top above head, away from hands
    box_top = solve_safe_overlay_box(
        aspect="portrait",
        face_boxes=[{"x": 0.24, "y": 0.22, "w": 0.52, "h": 0.34}],
        caption_safe_rect={"x": 0.05, "y": 0.78, "w": 0.90, "h": 0.14},
        occupied_rects=[],
        has_framing_state=True,
    )
    assert box_top is not None
    assert box_top.placement == "portrait_top"
    assert box_top.y + box_top.h <= 0.22 - 0.04 + 1e-6

    # Tight close-up (face.top = 0.10, face.bottom = 0.50): falls back to slimmer chest capsule
    box_chest = solve_safe_overlay_box(
        aspect="portrait",
        face_boxes=[{"x": 0.22, "y": 0.10, "w": 0.56, "h": 0.40}],
        caption_safe_rect={"x": 0.05, "y": 0.78, "w": 0.90, "h": 0.14},
        occupied_rects=[],
        has_framing_state=True,
    )
    assert box_chest is not None
    assert box_chest.placement == "portrait_chest_capsule"
    assert box_chest.w <= 0.80 + 1e-6
    assert box_chest.h <= 0.13 + 1e-6
    assert box_chest.y >= 0.50 + 0.04 - 1e-6
    assert box_chest.y + box_chest.h <= 0.78 - 0.03 + 1e-6


# ── 4. P1: V3 template style tokens without editorial fallback ──────────────

def test_v3_roundtable_landscape_extracts_native_tokens(tmp_path: Path):
    tpl_dir = tmp_path / "roundtable_air_16x9"
    tpl_dir.mkdir(parents=True)
    repo_root = Path(__file__).resolve().parents[2]
    base_yaml = (
        repo_root / "backend" / "assets" / "templates" / "editorial_landscape" / "template.yaml"
    ).read_text(encoding="utf-8")
    (tpl_dir / "template.yaml").write_text(
        base_yaml.replace("id: editorial_landscape", "id: roundtable_air_16x9"),
        encoding="utf-8",
    )
    (tpl_dir / "index.html").write_text(
        '<!doctype html><link rel="stylesheet" href="style.css"><script src="template.js"></script>',
        encoding="utf-8",
    )
    (tpl_dir / "template.js").write_text(
        "window.setData=function(){};window.renderFrame=function(){};window.occupiedRects=function(){return [];};",
        encoding="utf-8",
    )
    (tpl_dir / "style.css").write_text(
        ':root { --bg: #111827; --accent: #38BDF8; --text: #F9FAFB; }\n'
        'html, body { font-family: "Inter Tight", sans-serif; }\n',
        encoding="utf-8",
    )
    with template_registry.override_user_templates_root(tmp_path):
        tokens = extract_template_style_tokens("roundtable_air_16x9", "landscape")
    assert tokens["source_template"] == "roundtable_air_16x9"
    assert tokens["ink"] == "#111827"
    assert tokens["foil"] == "#38BDF8"
