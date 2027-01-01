"""Regression tests for v1.8.6 PR-3:
1. B-frame-less (Apple Silicon h264_videotoolbox / -bf 0) outro concat CFR parity (0% fps drift).
2. Windows AV/Explorer WinError 5 retry on automotion-settings.json and output-branding.json.
3. AutoMotion ink_provider schema_invalid reduction (<thought>/<reasoning>, unfenced prose lead-in, bare scene list).
"""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from unittest.mock import Mock

import pytest

from backend.services import automotion_settings, output_branding
from backend.services.studio.automotion import ink_provider, prepare_ink_cutaways
from backend.services.studio.automotion.smart_splice import probe_source_stream


def _make_win_permission_error(winerror: int = 5) -> PermissionError:
    err = PermissionError(13, "Access is denied")
    err.winerror = winerror  # type: ignore[attr-defined]
    return err


# ── 1. B-frame-less / Apple Silicon h264_videotoolbox outro CFR parity ──────

def test_no_bframe_source_append_outro_preserves_exact_cfr(tmp_path: Path, monkeypatch):
    cache = tmp_path / "outro-cache"
    cache.mkdir()
    monkeypatch.setattr(output_branding, "_cache_dir", lambda: cache)

    src = tmp_path / "no_bframes_30fps.mp4"
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", "color=c=blue:s=640x360:d=5:r=30",
            "-f", "lavfi", "-i", "sine=f=440:d=5:sample_rate=48000",
            "-shortest", "-c:v", "libx264", "-bf", "0", "-pix_fmt", "yuv420p",
            "-video_track_timescale", "15360",
            "-c:a", "aac", "-b:a", "160k", "-y", str(src),
        ],
        check=True,
        stdin=subprocess.DEVNULL,
    )
    params = output_branding._stream_params(src)
    assert params.get("has_b_frames") == 0

    out = tmp_path / "branded.mp4"
    assert output_branding.append_outro(src, out, width=640, height=360, enabled=True) is True
    info = probe_source_stream(out)
    assert info is not None
    drift = abs(float(info.avg_frame_rate) - float(info.r_frame_rate)) / float(info.r_frame_rate)
    assert info.is_cfr is True, f"Expected CFR after append_outro, got r={info.r_frame_rate} avg={info.avg_frame_rate} drift={drift:.4%}"
    assert drift < 0.0005, f"Unexpected fps drift: {drift:.4%}"


def test_videotoolbox_source_append_outro_preserves_cfr_when_available(tmp_path: Path, monkeypatch):
    enc = subprocess.run(
        ["ffmpeg", "-hide_banner", "-encoders"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        stdin=subprocess.DEVNULL,
        check=False,
    )
    cache = tmp_path / "outro-cache-vt"
    cache.mkdir()
    monkeypatch.setattr(output_branding, "_cache_dir", lambda: cache)

    src = tmp_path / "vt_30fps.mp4"
    encoded_vt = False
    if "h264_videotoolbox" in enc.stdout:
        res = subprocess.run(
            [
                "ffmpeg", "-hide_banner", "-loglevel", "error",
                "-f", "lavfi", "-i", "color=c=green:s=640x360:d=4:r=30",
                "-f", "lavfi", "-i", "sine=f=440:d=4:sample_rate=48000",
                "-shortest", "-c:v", "h264_videotoolbox", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "160k", "-y", str(src),
            ],
            capture_output=True,
            stdin=subprocess.DEVNULL,
            check=False,
        )
        encoded_vt = res.returncode == 0 and src.is_file() and src.stat().st_size > 0
    if not encoded_vt:
        # On Linux/Windows CI without Apple VideoToolbox, exercise the identical has_b_frames=0 contract.
        subprocess.run(
            [
                "ffmpeg", "-hide_banner", "-loglevel", "error",
                "-f", "lavfi", "-i", "color=c=green:s=640x360:d=4:r=30",
                "-f", "lavfi", "-i", "sine=f=440:d=4:sample_rate=48000",
                "-shortest", "-c:v", "libx264", "-bf", "0", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "160k", "-y", str(src),
            ],
            check=True,
            stdin=subprocess.DEVNULL,
        )

    out = tmp_path / "vt_branded.mp4"
    assert output_branding.append_outro(src, out, width=640, height=360, enabled=True) is True
    info = probe_source_stream(out)
    assert info is not None
    assert info.is_cfr is True
    assert abs(float(info.avg_frame_rate) - float(info.r_frame_rate)) / float(info.r_frame_rate) < 0.0005


# ── 2. Windows WinError 5 retry on settings saves ───────────────────────────

def test_automotion_and_branding_settings_retry_winerror_5(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(automotion_settings, "settings_path", lambda: tmp_path / "automotion-settings.json")
    monkeypatch.setattr(output_branding, "settings_path", lambda: tmp_path / "output-branding.json")

    real_replace = os.replace
    attempts = {"count": 0}

    def flaky_replace(src, dst):
        attempts["count"] += 1
        if attempts["count"] in (1, 2, 4, 5):
            raise _make_win_permission_error(5)
        return real_replace(src, dst)

    monkeypatch.setattr(os, "replace", flaky_replace)

    saved_am = automotion_settings.save_settings({"auto_motion_mode": "all"})
    assert saved_am.auto_motion_mode == "all"
    assert automotion_settings.load_settings().auto_motion_mode == "all"

    saved_br = output_branding.save_settings(output_branding.BrandingSettings(enabled=False))
    assert saved_br.enabled is False
    assert output_branding.load_settings().enabled is False
    assert attempts["count"] == 6


# ── 3. ink_provider schema_invalid reduction ────────────────────────────────

def _sample_clip():
    return {
        "base": {
            "revision": "rev-pr3",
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
            "cues": [
                {"id": "q0", "start": 10, "end": 90, "text": "旧架构非常慢"},
                {"id": "q1", "start": 100, "end": 180, "text": "AI时代成本下降了约50%"},
                {"id": "q2", "start": 185, "end": 250, "text": "新架构提速五倍"},
            ],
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


def test_ink_provider_strips_thought_and_reasoning_tags_and_rejects_unclosed():
    scene = {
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
    raw_thought = "<thought>planning carefully</thought>\n" + json.dumps(scene, ensure_ascii=False)
    assert ink_provider.decision(raw_thought) == scene

    raw_reasoning = "<reasoning>step 1</reasoning>\n```json\n" + json.dumps(scene, ensure_ascii=False) + "\n```"
    assert ink_provider.decision(raw_reasoning) == scene

    with pytest.raises(ValueError, match="unfinished_reasoning"):
        ink_provider.decision("<thought>cut off before closing")


def test_ink_provider_accepts_unfenced_prose_leadin_and_bare_scene_list():
    scene_list = [
        {
            "window": "w0",
            "kind": "metric",
            "relation": "focus",
            "beats": [{"cue": "q1", "label": "约50%"}],
            "reason": "Highlight cost drop.",
        }
    ]
    raw_prose = "Here is the visual plan:\n" + json.dumps({"scenes": scene_list}, ensure_ascii=False)
    out_prose = prepare_ink_cutaways(_sample_clip(), None, Mock(return_value=raw_prose), budget_sec=25.0)
    assert out_prose.receipt.status == "enhanced"

    raw_list = json.dumps(scene_list, ensure_ascii=False)
    out_list = prepare_ink_cutaways(_sample_clip(), None, Mock(return_value=raw_list), budget_sec=25.0)
    assert out_list.receipt.status == "enhanced"

    envelope_list = {"choices": [{"finish_reason": "stop", "message": {"content": raw_list}}]}
    assert ink_provider.decision(envelope_list) == {"scenes": scene_list}

    with pytest.raises(ValueError, match="invalid_response"):
        ink_provider.decision("[]")
    with pytest.raises(ValueError, match="invalid_response"):
        ink_provider.decision({"error": "upstream failed"})
