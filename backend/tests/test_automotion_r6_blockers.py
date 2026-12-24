"""Regression tests for Customer #0 Round 6 AutoMotion Beta & Wheel blockers.

1. Wheel packaging: `backend/services/diagnostics/allowlist.json` included in `pyproject.toml`
   package-data and enforced in `scripts/build_python_release.py` + `scripts/verify_python_wheel.py`.
2. `_composite_single_caption_pass`: sparse FFV1 caption overlay 1-2 frames shorter than the
   plate still outputs exact `expected_frames` with intact AAC audio (real FFmpeg + ffprobe),
   and failures record concrete error details in `export_receipt['error']`.
3. `infographic._NUMBER` + `ink_bridge`: `"decade of agents"` passes `infographic.direct()`,
   internal rejections expose `prepare_receipt['detail_reason']` (`bad_topic`, `missing_quote`,
   `invalid_json`), and default director budget is 40s.
4. Zombie `running` state recovery: dead `instance_id` (cross-process kill) or stale orphaned
   same-instance `_run_token` automatically recovers and allows retry, while an active live
   run remains strictly idempotent.
"""
from __future__ import annotations

import subprocess
import tomllib
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from backend.services.studio import jobs, store
from backend.services.studio.automotion import infographic as am
from backend.services.studio.automotion import ink_bridge
from backend.services.studio.automotion.studio_bridge import _probe_media_stats
from backend.services.studio.jobs_parts import automotion_beta as ab
from backend.utils.ffmpeg_utils import get_ffmpeg_path, get_ffprobe_path

ROOT = Path(__file__).resolve().parents[2]


# ---------------------------------------------------------------------------
# Blocker 1: Wheel packaging of diagnostics/allowlist.json & release gates
# ---------------------------------------------------------------------------
def test_pyproject_includes_diagnostics_allowlist_and_release_script_enforces_it(tmp_path):
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    pkg_data = pyproject["tool"]["setuptools"]["package-data"]["backend"]
    assert "services/diagnostics/allowlist.json" in pkg_data
    assert (ROOT / "backend" / "services" / "diagnostics" / "allowlist.json").is_file()

    # build_python_release.build() must reject a wheel missing allowlist.json
    from scripts import build_python_release

    version = pyproject["project"]["version"]
    bad_wheel = tmp_path / build_python_release.expected_wheel_name(version)
    with zipfile.ZipFile(bad_wheel, "w") as zf:
        for res in (
            "backend/assets/models/face_detection_yunet_2023mar.onnx",
            "backend/assets/models/face_detection_yunet-LICENSE.txt",
            "backend/assets/models/human_segmentation_pphumanseg_2023mar.onnx",
            "backend/presets/provider_presets.json",
            "backend/presets/provider_quality.json",
        ):
            zf.writestr(res, b"stub")
    with pytest.raises(ValueError, match="backend/services/diagnostics/allowlist.json"):
        build_python_release.build(bad_wheel, tmp_path / "out.zip")

    verify_src = (ROOT / "scripts" / "verify_python_wheel.py").read_text(encoding="utf-8")
    assert "allowlist.json" in verify_src
    assert "import backend.main" in verify_src


# ---------------------------------------------------------------------------
# Blocker 2: Sparse FFV1 caption overlay shorter by 2 frames -> exact expected_frames
# ---------------------------------------------------------------------------
def test_composite_single_caption_pass_handles_shorter_sparse_overlay(tmp_path):
    ffmpeg = get_ffmpeg_path()
    ffprobe = get_ffprobe_path()

    plate = tmp_path / "substituted_plate.mp4"
    overlay = tmp_path / "sparse_overlay.mkv"
    final_mp4 = tmp_path / "enhanced.mp4"

    # 90-frame (3.000s @ 30fps) plate with AAC audio
    subprocess.run(
        [
            ffmpeg, "-y", "-v", "error",
            "-f", "lavfi", "-i", "color=c=navy:s=320x180:r=30:d=3.0",
            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=3.0",
            "-frames:v", "90",
            "-c:v", "libx264", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-ar", "48000", "-ac", "2",
            str(plate),
        ],
        check=True,
    )
    # 88-frame (2.933s @ 30fps — 2 frames shorter!) transparent FFV1 overlay
    subprocess.run(
        [
            ffmpeg, "-y", "-v", "error",
            "-f", "lavfi", "-i", "color=c=0x00000000:s=320x180:r=30:d=2.9333",
            "-frames:v", "88",
            "-c:v", "ffv1", "-pix_fmt", "yuva420p",
            str(overlay),
        ],
        check=True,
    )

    overlay_stats = _probe_media_stats(overlay, ffprobe_bin=ffprobe)
    assert overlay_stats is not None and int(overlay_stats["nb_read_frames"]) == 88

    meta = ab._composite_single_caption_pass(
        plate,
        final_mp4,
        overlay_path=overlay,
        expected_frames=90,
        has_audio=True,
        project_id="proj-r6-b2",
    )
    assert final_mp4.is_file()
    assert meta["frames"] == 90
    assert meta["audio"] is True

    out_stats = _probe_media_stats(final_mp4, ffprobe_bin=ffprobe)
    assert out_stats is not None
    assert int(out_stats["nb_read_frames"]) == 90
    assert out_stats["has_audio"] is True


# ---------------------------------------------------------------------------
# Blocker 3: "decade of agents" allowed, detail_reason exposed, 40s default budget
# ---------------------------------------------------------------------------
def _sample_ink_clip_context(cues: list[dict]) -> dict:
    return {
        "base": {
            "revision": "a" * 64,
            "aspect": "portrait",
            "width": 1080,
            "height": 1920,
            "fps_num": 30,
            "fps_den": 1,
            "frames": 900,
            "stage": "layered",
            "capabilities": ["live", "cutaway"],
            "plate_ref": "plate_r6",
            "matte_ref": None,
            "caption_owner": "html_template",
            "caption_enabled": True,
            "motion_allowed": True,
            "locked_template": "editorial",
            "timing": "cue",
        },
        "scenes": [
            {
                "start": 0.0,
                "end": 30.0,
                "shot_states": [
                    {
                        "person_count": "solo",
                        "shot_scale": "closeup",
                        "narrative_role": "speaking",
                        "speaker_confidence": "high",
                        "shot_start": 0.0,
                        "shot_end": 12.0,
                        "protected_regions": [],
                    },
                    {
                        "person_count": "solo",
                        "shot_scale": "closeup",
                        "narrative_role": "speaking",
                        "speaker_confidence": "high",
                        "shot_start": 12.0,
                        "shot_end": 30.0,
                        "protected_regions": [],
                    },
                ],
            }
        ],
        "source_cues": cues,
        "template_id": "editorial",
        "template_digest": "b" * 64,
        "caption_safe_rect": {"x": 0.0, "y": 0.74, "w": 1.0, "h": 0.26},
        "language": "en",
        "clip_title": "Decade of agents",
        "llm_policy": {"max_calls": 1, "timeout_s": 40.0, "allow_cloud_llm": True},
    }


def test_infographic_allows_decade_of_agents_and_exposes_detail_reason():
    assert ab.AUTOMOTION_BETA_BUDGET_SEC == 40.0
    assert ink_bridge.DEFAULT_INK_BUDGET_SEC == 40.0
    assert not am._has_number("decade of agents")

    cues = [
        {"start": 0.0, "end": 3.0, "text": "Welcome back to the studio today."},
        {"start": 3.2, "end": 7.0, "text": "This is the decade of agents in software."},
        {"start": 7.2, "end": 11.5, "text": "People think it is just a brief trend."},
        {"start": 12.5, "end": 14.8, "text": "Models show strong coding speed already."},
        {"start": 15.0, "end": 18.0, "text": "Teams still need reliable memory systems."},
    ]
    ctx = _sample_ink_clip_context(cues)

    # 1. "decade of agents" opening label MUST pass (no longer rejected as bad_topic)
    def ok_director(prompt, data, *, timeout_s=40.0):
        opening_w = data["opening_windows"][0]
        payoff_w = next(
            name for name, w in data["windows"].items()
            if name != opening_w and len(w["cues"]) >= 2 and w["start_seconds"] >= 10.0
        )
        opening_cue = data["windows"][opening_w]["cues"][0]
        payoff_cues = data["windows"][payoff_w]["cues"]
        return {
            "opening": {"window": opening_w, "cue": opening_cue, "label": "decade of agents"},
            "scenes": [
                {
                    "window": payoff_w,
                    "kind": "contrast",
                    "relation": "pair",
                    "axis": "horizontal",
                    "emphasis": 1,
                    "sweep": "inward",
                    "curvature": 0.2,
                    "reason": "contrast current capability against remaining work",
                    "beats": [
                        {"cue": payoff_cues[0], "label": "strong coding speed", "detail": ""},
                        {"cue": payoff_cues[1], "label": "reliable memory systems", "detail": ""},
                    ],
                }
            ],
        }

    prep_ok = ink_bridge.prepare_ink_cutaways(ctx, None, ok_director)
    assert prep_ok.receipt.status == "enhanced", prep_ok.receipt.to_dict()
    assert "detail_reason" not in prep_ok.receipt.to_dict()

    # 2. Real rejection (unquoted label -> missing_quote) MUST expose detail_reason
    def bad_quote_director(prompt, data, *, timeout_s=40.0):
        payoff_w = next(
            name for name, w in data["windows"].items()
            if len(w["cues"]) >= 2 and w["start_seconds"] >= 10.0
        )
        payoff_cues = data["windows"][payoff_w]["cues"]
        return {
            "opening": None,
            "scenes": [
                {
                    "window": payoff_w,
                    "kind": "contrast",
                    "relation": "pair",
                    "axis": "horizontal",
                    "emphasis": 0,
                    "sweep": "inward",
                    "curvature": 0.2,
                    "reason": "contrast invented label against transcript",
                    "beats": [
                        {"cue": payoff_cues[0], "label": "invented phrase", "detail": ""},
                        {"cue": payoff_cues[1], "label": "reliable memory systems", "detail": ""},
                    ],
                }
            ],
        }

    prep_bad = ink_bridge.prepare_ink_cutaways(ctx, None, bad_quote_director)
    rec_bad = prep_bad.receipt.to_dict()
    assert rec_bad["status"] == "fallback"
    assert rec_bad["reason"] == "schema_invalid"
    assert rec_bad["detail_reason"] == "missing_quote"

    # 3. Malformed JSON from model exposes detail_reason="invalid_json"
    prep_json = ink_bridge.prepare_ink_cutaways(ctx, None, lambda p, d, *, timeout_s=40.0: "{not valid json")
    rec_json = prep_json.receipt.to_dict()
    assert rec_json["reason"] == "schema_invalid"
    assert rec_json["detail_reason"] == "invalid_json"


# ---------------------------------------------------------------------------
# Blocker 4: Zombie running state recovery across dead process / stale token
# ---------------------------------------------------------------------------
def test_zombie_running_state_recovers_on_dead_instance_and_stale_token(tmp_path, monkeypatch):
    from backend.tests.test_automotion_beta_backend import _setup_studio_project

    pid, vid, _orig_job_id, _orig_mp4, _video = _setup_studio_project(tmp_path, monkeypatch)
    submitted: list[tuple] = []

    class FakeExecutor:
        def submit(self, fn, *args, **kwargs):
            submitted.append((fn, args, kwargs))

    monkeypatch.setattr(jobs, "render_executor", FakeExecutor())

    # 1. Cross-process crash: persisted `running` with a dead instance_id MUST recover & re-submit
    store.change(
        pid,
        lambda d: d["output_variants"][0].__setitem__(
            "automotion_beta",
            {
                "status": "running",
                "stage": "rendering",
                "active_version": "original",
                "instance": "dead-process-9999",
                "instance_id": "dead-process-9999",
                "_run_token": "zombie-token-1",
                "updated_at": store.now(),
            },
        ),
    )

    resp1 = ab.request_automotion_beta(pid, vid)
    assert resp1["automotion_beta"]["status"] == "running"
    assert len(submitted) == 1
    live_am = store.read(pid)["output_variants"][0]["automotion_beta"]
    assert live_am["instance_id"] == store.INSTANCE
    assert live_am["_run_token"] != "zombie-token-1"

    # 2. While that live run_token is active in-process, a second request is strictly idempotent
    resp2 = ab.request_automotion_beta(pid, vid)
    assert resp2["automotion_beta"]["status"] == "running"
    assert len(submitted) == 1

    # 3. Same-instance orphaned token (not in _ACTIVE_RUN_TOKENS & older than grace) recovers too
    ab._unregister_active_run(live_am["_run_token"])
    stale_ts = (datetime.now(timezone.utc) - timedelta(seconds=120)).isoformat()
    store.change(
        pid,
        lambda d: d["output_variants"][0]["automotion_beta"].__setitem__("updated_at", stale_ts),
    )
    resp3 = ab.request_automotion_beta(pid, vid)
    assert resp3["automotion_beta"]["status"] == "running"
    assert len(submitted) == 2

    # Clean up active token registry
    ab._unregister_active_run(store.read(pid)["output_variants"][0]["automotion_beta"]["_run_token"])
