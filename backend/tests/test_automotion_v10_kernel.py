"""Unit & portable-Python safety tests for AutoMotion v10.1 4-Layer Plugin Kernel."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

import backend.services.studio.automotion.v10.blocks  # noqa: F401
from backend.services.studio.automotion.v10 import (
    GLOBAL_BLOCK_REGISTRY,
    AsrCue,
    AutoMotionOrchestrator,
    AutoMotionV10Engine,
    BlockSpec,
    CameraCut,
    FaceBox,
    GenreProfile,
    ProfileRegistry,
    TimelineSignals,
)
from backend.services.studio.automotion.v10.blocks.inframe_card import (
    compute_inframe_card_geometry,
)
from backend.services.studio.automotion.v10.engine import (
    build_default_proposals,
    parse_srt_to_asr_cues,
)

_REPO_ROOT = Path(__file__).resolve().parents[2]


def _make_signals(
    *,
    duration_sec: float = 45.0,
    width: int = 1920,
    height: int = 1080,
    native_cuts: int = 10,
    sacred_windows: list[tuple[float, float]] | None = None,
    pauses: list[float] | None = None,
) -> TimelineSignals:
    cuts = [CameraCut(t=round(i * (duration_sec / max(1, native_cuts)), 2)) for i in range(native_cuts)]
    return TimelineSignals(
        duration_sec=duration_sec,
        width=width,
        height=height,
        fps=30.0,
        source_mean_luma=120.0,
        asr_cues=[
            AsrCue(start=1.0, end=5.0, text="Opening thesis about system design."),
            AsrCue(start=15.0, end=20.0, text="This is the decisive engineering insight that changes everything."),
            AsrCue(start=32.0, end=38.0, text="And that is why simplicity wins in production."),
        ],
        face_boxes=[FaceBox(t=float(i), x=0.25, y=0.28, w=0.22, h=0.30) for i in range(int(duration_sec))],
        camera_cuts=cuts,
        speech_pauses=pauses or [1.2, 6.5, 14.8, 22.0, 31.5],
        sacred_face_windows=sacred_windows or [],
    )


def test_all_five_cinema_blocks_registered_with_metadata() -> None:
    meta = {m["name"]: m for m in GLOBAL_BLOCK_REGISTRY.list_metadata()}
    expected = {
        "inframe_card",
        "doc_highlight",
        "data_motion",
        "dynamic_broll",
        "clean_face_cut",
    }
    assert expected.issubset(meta.keys())
    assert meta["inframe_card"]["face_safety_mode"] == "avoid_face_bbox"
    assert meta["clean_face_cut"]["face_safety_mode"] == "sacred_face_only"
    assert meta["dynamic_broll"]["cost_tier"] == "paid_gen"
    assert "16:9" in meta["inframe_card"]["supported_aspects"]
    assert "9:16" in meta["inframe_card"]["supported_aspects"]


def test_declarative_profile_registry_and_zero_code_extensibility(tmp_path: Path) -> None:
    # Built-in 3 profiles load cleanly
    builtin = ProfileRegistry()
    assert {"explainer", "documentary", "interview"}.issubset(set(builtin.list_ids()))
    assert builtin.get("explainer").cut_timing_mode == "pause_snap"
    assert builtin.get("interview").cut_timing_mode == "j_l_cut_breath"

    # Drop a brand-new declarative genre JSON with zero orchestrator code changes
    gaming_json = {
        "id": "gaming",
        "display_name": "Gaming Highlights",
        "description": "Fast punch-ins with restrained SFX.",
        "asl_range_sec": [1.8, 3.5],
        "max_continuous_talking_head_sec": [4.0, 7.0],
        "cut_timing_mode": "pause_snap",
        "j_cut_lead_range_ms": [0, 80],
        "hard_cut_min_ratio": 0.92,
        "face_first_sacred_enabled": True,
        "broll_max_share": 0.25,
        "single_camera_broll_cap": 0.10,
        "max_interventions_per_45s": 6,
        "adaptive_luma_enabled": True,
        "broll_darken_when_source_luma_above": 110.0,
        "broll_target_luma_delta": -15.0,
        "sfx_style": "micro_foley",
        "max_sfx_per_45s": 4,
        "block_weights": {"inframe_card": 1.0, "clean_face_cut": 1.2},
        "signal_triggers": ["visual_events", "audio_peaks"],
    }
    (tmp_path / "gaming.json").write_text(json.dumps(gaming_json), encoding="utf-8")

    custom_reg = ProfileRegistry(profiles_dir=tmp_path)
    assert custom_reg.list_ids() == ["gaming"]
    prof = custom_reg.get("gaming")
    plan = AutoMotionOrchestrator().plan(
        prof,
        _make_signals(),
        [BlockSpec(kind="inframe_card", start=2.0, end=5.2, params={"headline": "Clutch Play"})],
        aspect="16:9",
    )
    assert len(plan.accepted_specs) == 1
    assert plan.profile_id == "gaming"

    # Hard SFX restraint cap (>5 per 45s rejected)
    bad = dict(gaming_json, id="noisy", max_sfx_per_45s=9)
    with pytest.raises(ValueError, match="hard SFX restraint cap"):
        GenreProfile.from_dict(bad)


def test_face_first_sacred_window_auto_downgrades_to_clean_face_cut() -> None:
    profile = ProfileRegistry().get("explainer")
    signals = _make_signals(sacred_windows=[(10.0, 18.0)])
    proposals = [
        BlockSpec(kind="doc_highlight", start=11.0, end=14.5, params={"quote": "Emotional climax"}),
        BlockSpec(kind="inframe_card", start=2.0, end=5.0, params={"headline": "Normal window"}),
    ]
    plan = AutoMotionOrchestrator().plan(profile, signals, proposals, aspect="16:9")
    kinds = [s.kind for s in plan.accepted_specs]
    assert kinds == ["inframe_card", "clean_face_cut"]
    assert any(
        entry["action"] == "downgraded_to_clean_face_cut_sacred_window"
        for entry in plan.guardrail_log
    )


def test_single_camera_broll_cap_and_missing_broll_graceful_skip(tmp_path: Path) -> None:
    profile = ProfileRegistry().get("explainer")
    # Single-camera static clip (0 native cuts => single_camera_broll_cap=0.15 => 6.75s max on 45s)
    signals = _make_signals(duration_sec=45.0, native_cuts=0)
    assert signals.is_single_camera_static is True

    fake_broll = tmp_path / "broll.mp4"
    fake_broll.write_bytes(b"placeholder")

    proposals = [
        # Missing broll_path -> gracefully skipped without crashing pure-local blocks
        BlockSpec(kind="dynamic_broll", start=2.0, end=5.0, params={}),
        # Pure local block -> still accepted
        BlockSpec(kind="inframe_card", start=6.5, end=10.0, params={"headline": "Local Card"}),
        # Valid B-Roll #1 (5.0s <= 6.75s) -> accepted
        BlockSpec(kind="dynamic_broll", start=12.0, end=17.0, params={"broll_path": str(fake_broll)}),
        # Valid B-Roll #2 (+4.0s = 9.0s > 6.75s) -> throttled by single-camera cap
        BlockSpec(kind="dynamic_broll", start=20.0, end=24.0, params={"broll_path": str(fake_broll)}),
    ]
    plan = AutoMotionOrchestrator().plan(profile, signals, proposals, aspect="16:9")
    assert [s.kind for s in plan.accepted_specs] == ["inframe_card", "dynamic_broll"]
    actions = [entry["action"] for entry in plan.guardrail_log]
    assert "skipped_no_broll_source" in actions
    assert "throttled_broll_cap" in actions


def test_compute_inframe_card_geometry_16x9_ots_and_9x16_crown_safe() -> None:
    # 16:9 speaker on left -> card on right shoulder
    x_r, y_r, cw_r, ch_r, place_r = compute_inframe_card_geometry(1920, 1080, "16:9", 0.32, 0.25, 0.30)
    assert place_r == "ots_right"
    assert x_r > 1920 * 0.55
    assert cw_r > 0 and ch_r > 0

    # 16:9 speaker on right -> card on left shoulder
    x_l, _y_l, cw_l, _ch_l, place_l = compute_inframe_card_geometry(1920, 1080, "16:9", 0.72, 0.25, 0.30)
    assert place_l == "ots_left"
    assert x_l + cw_l < 1920 * 0.45

    # 9:16 portrait -> crown-safe top card above hairline (face_y - 0.12*face_h)
    x_p, y_p, cw_p, ch_p, place_p = compute_inframe_card_geometry(1080, 1920, "9:16", 0.50, 0.30, 0.22)
    assert place_p == "portrait_top_crown_safe"
    crown_y_px = int((0.30 - 0.12 * 0.22) * 1920)
    assert y_p + ch_p <= crown_y_px
    assert x_p == (1080 - cw_p) // 2

    # 9:16 portrait with high face (insufficient crown headroom) -> skips instead of overlapping face
    _x_hi, _y_hi, cw_hi, ch_hi, place_hi = compute_inframe_card_geometry(1080, 1920, "9:16", 0.50, 0.15, 0.22)
    assert cw_hi == 0 and ch_hi == 0
    assert place_hi == "portrait_skip_face_conflict"

    # 16:9 multi-sample window with faces on both left and right -> skips instead of colliding
    _x_bi, _y_bi, cw_bi, ch_bi, place_bi = compute_inframe_card_geometry(
        1920,
        1080,
        "16:9",
        0.30,
        0.25,
        0.30,
        face_boxes=[(0.20, 0.25, 0.20, 0.30), (0.70, 0.25, 0.20, 0.30)],
    )
    assert cw_bi == 0 and ch_bi == 0
    assert place_bi == "ots_skip_face_conflict"


def test_default_proposals_never_hardcode_broll_and_parse_srt(tmp_path: Path) -> None:
    srt = tmp_path / "clip.srt"
    srt.write_text(
        "1\n00:00:01,000 --> 00:00:04,500\nFirst thesis line.\n\n"
        "2\n00:00:14,000 --> 00:00:18,500\nDecisive quote about architecture.\n",
        encoding="utf-8",
    )
    cues = parse_srt_to_asr_cues(srt)
    assert len(cues) == 2
    assert cues[0].start == pytest.approx(1.0)
    assert cues[1].text == "Decisive quote about architecture."

    signals = _make_signals(duration_sec=35.0)
    proposals = build_default_proposals(signals, title="Test Clip")
    assert len(proposals) >= 2
    assert all(p.kind != "dynamic_broll" for p in proposals)
    card_spec = next(p for p in proposals if p.kind == "inframe_card")
    assert card_spec.params["tag"] == "KEY TAKEAWAY"
    assert card_spec.params["title"] == "Test Clip"
    doc_spec = next(p for p in proposals if p.kind == "doc_highlight")
    assert doc_spec.params["source"] == "EDITORIAL QUOTE"
    assert doc_spec.params["headline"] == "Test Clip"


def test_compositor_command_amix_normalize_zero_burn_captions_and_video_only(tmp_path: Path) -> None:
    from backend.services.studio.automotion.v10.compositor import build_composite_command
    from backend.services.studio.automotion.v10.registry import BlockContext, LayerArtifact

    src = tmp_path / "src.mp4"
    src.write_bytes(b"mp4")
    srt = tmp_path / "clip.srt"
    srt.write_text("1\n00:00:00,000 --> 00:00:02,000\nHello world\n", encoding="utf-8")
    profile = ProfileRegistry().get("explainer")
    art = LayerArtifact(
        kind="clean_face_cut",
        start=2.0,
        end=5.0,
        mode="camera_zoom",
        zoom=1.08,
        sfx_cue="soft_card_pop",
    )

    # 1. With audio + burn_captions=True -> normalize=0 and subtitles filter applied after visual layers
    ctx_audio = BlockContext(
        width=1920,
        height=1080,
        aspect="16:9",
        fps=30.0,
        signals=_make_signals(),
        profile=profile,
        source_video=src,
        work_dir=tmp_path,
    )
    cmd = build_composite_command(ctx_audio, [art], tmp_path / "out.mp4", burn_srt_path=srt)
    assert cmd is not None
    fc = cmd[cmd.index("-filter_complex") + 1]
    assert "normalize=0" in fc
    assert "subtitles=" in fc
    assert fc.index("overlay=") < fc.index("subtitles=")

    # 2. Video-only source (has_audio=False) -> never references [0:a] in filter_complex
    sig_no_audio = _make_signals()
    sig_no_audio.has_audio = False
    ctx_video_only = BlockContext(
        width=1920,
        height=1080,
        aspect="16:9",
        fps=30.0,
        signals=sig_no_audio,
        profile=profile,
        source_video=src,
        work_dir=tmp_path,
    )
    cmd_vo = build_composite_command(ctx_video_only, [art], tmp_path / "out_vo.mp4", burn_srt_path=None)
    assert cmd_vo is not None
    fc_vo = cmd_vo[cmd_vo.index("-filter_complex") + 1]
    assert "[0:a]" not in fc_vo
    assert "subtitles=" not in fc_vo


def test_v10_kernel_and_studio_bridge_portable_python_no_numpy_pil_cv2(tmp_path: Path) -> None:
    """Strict portable-Python contract: zero top-level numpy/PIL/cv2 imports & clean Fail-Safe."""
    video = tmp_path / "clean_template.mp4"
    video.write_bytes(b"CLEAN-TEMPLATE-V10-BYTES")
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)

    prelude = """
import sys
from importlib.abc import MetaPathFinder

class _BlockNativeMediaDeps(MetaPathFinder):
    def find_spec(self, fullname, path, target=None):
        root = fullname.split('.')[0]
        if root in {'numpy', 'PIL', 'cv2'}:
            raise ModuleNotFoundError(f"No module named '{root}'")
        return None

sys.meta_path.insert(0, _BlockNativeMediaDeps())
"""
    script = f"""
import json
from pathlib import Path
import backend.services.studio.automotion.v10 as v10
import backend.services.studio.automotion.v10.blocks
from backend.services import labs_settings
from backend.services.studio.automotion import studio_bridge
from backend.services.studio.automotion.v10.blocks.inframe_card import compute_inframe_card_geometry

# 1. Pure-Python planning & geometry work with zero native media deps
reg = v10.ProfileRegistry()
assert "explainer" in reg.list_ids()
x, y, cw, ch, place = compute_inframe_card_geometry(1920, 1080, "16:9", 0.30, 0.25, 0.30)
assert place == "ots_right"

# 2. studio_bridge resolves AutoMotionV11Engine by default and fails safe without numpy/PIL/cv2
assert studio_bridge._get_automotion_engine_cls().__name__ == "AutoMotionV11Engine"
labs_settings.save_settings(labs_settings.LabsSettings(automotion_enabled=True))
target = Path({str(video)!r})
out_path, meta = studio_bridge.apply_automotion_post_packaging(target, None, title="Portable Test")
assert out_path == target
assert meta == {{"automotion_enabled": True, "automotion_fallback": True}}
assert target.read_bytes() == b"CLEAN-TEMPLATE-V10-BYTES"
print(json.dumps({{"ok": True, "engine": studio_bridge._get_automotion_engine_cls().__name__}}))
"""
    env = {
        **os.environ,
        "PYTHONPATH": str(_REPO_ROOT),
        "AUTOCLIP_DATA_DIR": str(data_dir),
    }
    env.pop("AUTOCLIP_AUTOMOTION", None)
    proc = subprocess.run(
        [sys.executable, "-c", prelude + "\n" + script],
        capture_output=True,
        text=True,
        env=env,
        timeout=30,
        check=False,
    )
    assert proc.returncode == 0, f"Portable Python v10 check failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    payload = json.loads(proc.stdout.strip().splitlines()[-1])
    assert payload == {"ok": True, "engine": "AutoMotionV11Engine"}
