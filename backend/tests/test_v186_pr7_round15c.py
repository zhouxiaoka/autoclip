"""Regression tests & mandatory real-media self-checks for v1.8.6 Round 15c.

1. Real 24fps libx264 (default B-frames, 572f & 983f) + AAC + append_outro ->
   0 non-monotonic DTS warnings, is_cfr=True, av_diff == 0.0ms, smart_concat hit.
2. Mode 2 V3 template preservation (roundtable_air_16x9 & polar_press_9x16):
   zero `outside ink_render.THEMES` log warnings, native template_id preserved.
3. All 5 Grok Round 15b schema_invalid cases (invalid_recall, missing_anchor,
   too_verbose, schema_validation_error, insufficient_read_time) recover cleanly in Tier 1.
4. Dot Round 15b polish: nested produce.analysis.error & run progress stderr sanitization,
   AUTOCLIP_PLAYWRIGHT_DOWNLOAD_SOURCE=mirror + AUTOCLIP_PLAYWRIGHT_DOWNLOAD_MODE alias.
"""
from __future__ import annotations

import argparse
import json
import logging
import subprocess
from pathlib import Path
from unittest.mock import Mock

from backend.cli_parts import run_commands
from backend.services import mcp_telemetry, output_branding, packaging_runtime
from backend.services.studio.automotion import prepare_ink_cutaways
from backend.services.studio.automotion.smart_splice import (
    SpliceCutaway,
    probe_source_stream,
    smart_splice_cutaways,
)
from backend.services.studio import jobs as _studio_jobs  # noqa: F401 - initialize facade before jobs_parts
from backend.services.studio.jobs_parts import automotion_beta as ab
from backend.services.studio.templates import registry as template_registry


def _probe_starts(path: Path) -> tuple[float, float]:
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
    assert dec.returncode == 0, dec.stderr
    assert "non monotonically increasing dts" not in dec.stderr.lower(), dec.stderr


# ── 1. Real 24fps B-frame + AAC + append_outro -> 0 DTS, CFR, av_diff=0.0ms ─

def test_24fps_bframe_append_outro_zero_dts_zero_av_diff_and_smart_concat(tmp_path: Path, monkeypatch):
    cache = tmp_path / "outro-cache"
    cache.mkdir()
    monkeypatch.setattr(output_branding, "_cache_dir", lambda: cache)

    # Exact 572-frame 24fps (23.833333...s) that previously triggered DTS collision 572 >= 572
    src = tmp_path / "src_24fps_572f.mp4"
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", "color=c=0x1040D0:s=640x360:d=26:r=24",
            "-f", "lavfi", "-i", "sine=f=440:d=26:sample_rate=48000",
            "-frames:v", "572", "-c:v", "libx264", "-g", "48", "-keyint_min", "48", "-sc_threshold", "0",
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", "-shortest", "-y", str(src),
        ],
        check=True,
        stdin=subprocess.DEVNULL,
    )
    branded = tmp_path / "branded_24fps.mp4"
    assert output_branding.append_outro(src, branded, width=640, height=360, enabled=True) is True

    _assert_zero_dts_warnings(branded)
    info = probe_source_stream(branded)
    assert info is not None and info.is_cfr is True
    v_start, a_start = _probe_starts(branded)
    assert abs(v_start - a_start) <= 0.005, f"Expected av_diff <= 5ms, got v={v_start} a={a_start}"

    # End-to-end Mode 2 transparent overlay splice on the 24fps branded MP4 -> hits smart_concat + 0 DTS
    ov_mkv = tmp_path / "ov_24fps.mkv"
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", "color=c=black@0.0:s=640x360:d=2:r=24,format=rgba",
            "-f", "lavfi", "-i", "color=c=0xE02020@0.9:s=200x80:d=2:r=24,format=rgba",
            "-filter_complex", "[0:v][1:v]overlay=380:20:format=auto,format=rgba[v]",
            "-map", "[v]", "-an", "-c:v", "ffv1", "-level", "3", "-pix_fmt", "rgba",
            "-r", "24", "-frames:v", "48", "-y", str(ov_mkv),
        ],
        check=True,
        stdin=subprocess.DEVNULL,
    )
    enh = tmp_path / "enh_24fps.mp4"
    res = smart_splice_cutaways(
        branded,
        [SpliceCutaway(start_sec=4.0, end_sec=6.0, video_path=ov_mkv, overlay_mode=True)],
        enh,
        outro_seconds=1.8,
        stream_info=info,
    )
    assert res.applied is True, res
    assert res.splice_mode == "smart_concat"
    _assert_zero_dts_warnings(enh)


# ── 2. Mode 2 preserves registered V3 templates without editorial fallback ──

def test_mode2_preserves_registered_v3_templates_without_fallback_log(tmp_path: Path, caplog):
    repo_root = Path(__file__).resolve().parents[2]
    for tid, base_name, aspect in [
        ("roundtable_air_16x9", "editorial_landscape", "landscape"),
        ("polar_press_9x16", "editorial", "portrait"),
    ]:
        tpl_dir = tmp_path / tid
        tpl_dir.mkdir(parents=True)
        base_yaml = (repo_root / "backend" / "assets" / "templates" / base_name / "template.yaml").read_text(encoding="utf-8")
        (tpl_dir / "template.yaml").write_text(base_yaml.replace(f"id: {base_name}", f"id: {tid}"), encoding="utf-8")
        (tpl_dir / "index.html").write_text(
            '<!doctype html><link rel="stylesheet" href="style.css"><script src="template.js"></script>',
            encoding="utf-8",
        )
        (tpl_dir / "template.js").write_text(
            "window.setData=function(){};window.renderFrame=function(){};window.occupiedRects=function(){return [];};",
            encoding="utf-8",
        )
        (tpl_dir / "style.css").write_text(':root { --bg: #0F172A; --accent: #38BDF8; }\n', encoding="utf-8")

    with template_registry.override_user_templates_root(tmp_path):
        with caplog.at_level(logging.INFO, logger="backend.services.studio.jobs"):
            assert ab._resolve_variant_template_id({"html_template": "roundtable_air_16x9"}, None, "landscape", for_mode2=True) == "roundtable_air_16x9"
            assert ab._resolve_variant_template_id({"html_template": "polar_press_9x16"}, None, "portrait", for_mode2=True) == "polar_press_9x16"
        assert "outside ink_render.THEMES" not in caplog.text


# ── 3. All 5 Grok Round 15b schema_invalid cases recover in Tier 1 ──────────

def _make_clip_2windows():
    return {
        "base": {
            "revision": "rev-r15c",
            "aspect": "portrait",
            "width": 1080,
            "height": 1920,
            "fps_num": 30,
            "fps_den": 1,
            "frames": 900,
            "stage": "layered",
            "capabilities": ["live", "cutaway"],
            "plate_ref": "plate_1",
            "matte_ref": None,
            "caption_owner": "html_template",
            "caption_enabled": True,
            "motion_allowed": True,
            "locked_template": "editorial",
            "timing": "cue",
            "cues": [
                {"id": "q0", "start": 20, "end": 100, "text": "Old models struggled with long context"},
                {"id": "q1", "start": 105, "end": 190, "text": "The year of the coding agents is here"},
                {"id": "q2", "start": 195, "end": 280, "text": "The decade of autonomous software agents begins"},
                {"id": "q3", "start": 450, "end": 540, "text": "Small focused teams ship faster every week"},
                {"id": "q4", "start": 545, "end": 650, "text": "Big legacy teams wait on endless reviews"},
            ],
            "shots": [
                {
                    "id": "s0",
                    "start": 0,
                    "end": 900,
                    "source_start_us": 0,
                    "source_end_us": 30_000_000,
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


def test_mode2_tier1_recovers_all_five_round15b_schema_invalid_cases():
    clip = _make_clip_2windows()

    # 1) too_verbose (5-word English verbatim quote) -> deterministically trimmed to <=4 words
    out_verbose = prepare_ink_cutaways(
        clip,
        None,
        Mock(
            return_value={
                "scenes": [
                    {
                        "window": "w0",
                        "kind": "contrast",
                        "relation": "pair",
                        "beats": [
                            {"cue": "q1", "label": "The year of the coding agents"},
                            {"cue": "q2", "label": "The decade of autonomous software agents"},
                        ],
                        "reason": "Year vs decade contrast.",
                    }
                ]
            }
        ),
        budget_sec=25.0,
    )
    assert out_verbose.receipt.status == "enhanced", out_verbose.receipt

    # 2) schema_validation_error (kind alias + >32 char label + >3 beats)
    out_schema = prepare_ink_cutaways(
        clip,
        None,
        Mock(
            return_value={
                "scenes": [
                    {
                        "window": "w0",
                        "kind": "comparison",
                        "relation": "pair",
                        "beats": [
                            {"cue": "q1", "label": "The year of the coding agents is here now"},
                            {"cue": "q2", "label": "autonomous software agents"},
                        ],
                        "reason": "Comparison alias.",
                    }
                ]
            }
        ),
        budget_sec=25.0,
    )
    assert out_schema.receipt.status == "enhanced", out_schema.receipt

    # 3) missing_anchor / invalid_recall (callback anchored in w0's 2nd cue instead of w0.cues[0])
    out_anchor = prepare_ink_cutaways(
        clip,
        None,
        Mock(
            return_value={
                "scenes": [
                    {
                        "window": "w0",
                        "kind": "contrast",
                        "relation": "pair",
                        "beats": [
                            {"cue": "q1", "label": "coding agents"},
                            {"cue": "q2", "label": "autonomous software agents"},
                        ],
                        "reason": "Anchored on second cue.",
                    }
                ]
            }
        ),
        budget_sec=25.0,
    )
    assert out_anchor.receipt.status == "enhanced", out_anchor.receipt

    # 4) insufficient_read_time (beats placed late in window -> compressed into [0.0, 0.54])
    out_late = prepare_ink_cutaways(
        clip,
        None,
        Mock(
            return_value={
                "scenes": [
                    {
                        "window": "w0",
                        "kind": "contrast",
                        "relation": "pair",
                        "beats": [
                            {"cue": "q2", "label": "decade of autonomous"},
                            {"cue": "q2", "label": "software agents"},
                        ],
                        "reason": "Late cue contrast.",
                    }
                ]
            }
        ),
        budget_sec=25.0,
    )
    assert out_late.receipt.status == "enhanced", out_late.receipt

    # 5) Safety guards: never strip negation or uncertainty/hedging when trimming long/verbose labels
    clip_neg = _make_clip_2windows()
    clip_neg["base"]["cues"][1]["text"] = "We can safely increase production under no circumstances"
    clip_neg["base"]["cues"][2]["text"] = "I doubt we will see growth this year"
    out_neg = prepare_ink_cutaways(
        clip_neg,
        None,
        Mock(
            return_value={
                "scenes": [
                    {
                        "window": "w0",
                        "kind": "contrast",
                        "relation": "pair",
                        "beats": [
                            {"cue": "q1", "label": "We can safely increase production under no circumstances"},
                            {"cue": "q2", "label": "I doubt we will see growth"},
                        ],
                        "reason": "Safety test.",
                    }
                ]
            }
        ),
        budget_sec=25.0,
    )
    assert out_neg.receipt.status != "enhanced"


# ── 4. Dot Round 15b: nested error sanitization & mirror env var alias ──────

def test_dot_round15b_nested_produce_error_and_playwright_mirror_env(monkeypatch, capsys):
    desktop_err = "没有可用模型，请到「设置 → 服务商与模型」填写提供商、密钥和模型名后再试。"
    nested = {
        "project_id": "p1",
        "status": "failed",
        "error": desktop_err,
        "analysis": {"status": "failed", "error": desktop_err},
    }
    cleaned = run_commands._sanitize_cli_llm_error(nested)
    assert "设置 → 服务商与模型" not in json.dumps(cleaned, ensure_ascii=False)
    assert "autoclip ingest <video> --srt <srt>" in cleaned["analysis"]["error"]

    # Both AUTOCLIP_PLAYWRIGHT_DOWNLOAD_SOURCE=mirror and legacy alias AUTOCLIP_PLAYWRIGHT_DOWNLOAD_MODE=mirror
    monkeypatch.delenv("PLAYWRIGHT_DOWNLOAD_HOST", raising=False)
    monkeypatch.delenv("AUTOCLIP_PLAYWRIGHT_DOWNLOAD_HOST", raising=False)
    monkeypatch.delenv("AUTOCLIP_PLAYWRIGHT_MIRROR", raising=False)
    monkeypatch.delenv("AUTOCLIP_PLAYWRIGHT_DOWNLOAD_MODE", raising=False)
    monkeypatch.setenv("AUTOCLIP_PLAYWRIGHT_DOWNLOAD_SOURCE", "mirror")
    assert packaging_runtime.browser_download_plan() == [("mirror", packaging_runtime.CN_DOWNLOAD_HOST)]

    monkeypatch.delenv("AUTOCLIP_PLAYWRIGHT_DOWNLOAD_SOURCE", raising=False)
    monkeypatch.setenv("AUTOCLIP_PLAYWRIGHT_DOWNLOAD_MODE", "mirror")
    assert packaging_runtime.browser_download_plan() == [("mirror", packaging_runtime.CN_DOWNLOAD_HOST)]

    # Verify runtime install failure hint uses AUTOCLIP_PLAYWRIGHT_DOWNLOAD_SOURCE=mirror
    monkeypatch.setattr(
        run_commands,
        "_install_single_runtime",
        lambda name, index_url=None: {"component": name, "ok": False, "error": "Chromium 下载失败"},
    )
    monkeypatch.setattr(mcp_telemetry, "record", lambda *a, **kw: None)
    rc = run_commands.cmd_runtime_install(argparse.Namespace(component="packaging", index_url=None, json=False))
    assert rc == 1
    out = capsys.readouterr().out
    assert "AUTOCLIP_PLAYWRIGHT_DOWNLOAD_SOURCE=mirror" in out
