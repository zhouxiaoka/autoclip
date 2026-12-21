"""TDD regression suite for v1.8.2 Phase 1A: ShotFramingState & shot-local speaker tracking.

Covers all 7 required architectural scenarios:
1. Labeled duo interview camera-angle swap (Bill & Melinda Gates P0-1 repro)
2. Silent listener reaction close-up (must not mis-lock crop onto silent listener)
3. Unlabeled duo interview cross-shot side flip (shot-local _dominant_talker)
4. Same-shot dialogue handoff (A -> B smooth eased transition, no jitter)
5. False shot cut on identical camera framing (stable track, 0 switches)
6. Extreme close-up (#1321 contract) and demo/text-dominant shot
7. User manual framing hard constraint (never overwritten by auto_frame)
"""
from __future__ import annotations

from pathlib import Path

from backend.services.studio import framing
from backend.services.studio.models import CropPoint, Draft, Scene

SOURCE = (1920, 1080)
PORTRAIT = (1080, 1920)


def _face(x: float, *, w: float = 0.14, top: float = 0.18, bottom: float = 0.44, motion: float = 0.2, score: float = 0.95) -> dict:
    return {
        "x": x,
        "w": w,
        "top": top,
        "bottom": bottom,
        "motion": motion,
        "area": w * (bottom - top) * 1920 * 1080,
        "score": score,
    }


def _sample(offset: float, t: float, *, frontal=None, turned=None, wide=None, regions=None) -> dict:
    return {
        "offset": offset,
        "t": t,
        "frontal": list(frontal or []),
        "turned": list(turned or []),
        "wide": list(wide or []),
        "regions": list(regions or []),
    }


def _draft(end: float = 20.0, **scene_kwargs) -> Draft:
    return Draft(
        id="d1",
        title="Test",
        scenes=[Scene(id="s1", start=0.0, end=end, **scene_kwargs)],
        aspect="portrait",
        layout="crop",
    )


def _point_at(track: list[dict], t: float) -> dict:
    chosen = track[0]
    for pt in track:
        if float(pt["start"]) <= t + 1e-6:
            chosen = pt
        else:
            break
    return chosen


# ---------------------------------------------------------------------------
# 1. Labeled duo interview camera-angle swap (Bill & Melinda Gates repro)
# ---------------------------------------------------------------------------

def test_1_labeled_duo_camera_angle_swap_rebinds_per_shot(tmp_path):
    """Shot 1: MG talks on left (0.24). Shot 2: camera flips, MG talks on right (0.75)."""
    shot1 = [
        _sample(i * 1.5, i * 1.5, frontal=[_face(0.24, motion=8.0), _face(0.76, motion=0.2)])
        for i in range(6)
    ]
    shot2 = [
        _sample(i * 1.5, 10.0 + i * 1.5, frontal=[_face(0.24, motion=0.2), _face(0.75, motion=8.0)])
        for i in range(6)
    ]
    scans = [{"shots": [(0.0, 10.0, shot1), (10.0, 20.0, shot2)], "faces": 12, "samples": 12}]
    cues = [
        {"start": 0.0, "end": 20.0, "speaker": "MG", "text": "MG: speaking across angle cut"},
    ]
    res = framing.auto_frame(tmp_path / "gates.mp4", _draft(20.0), *SOURCE, window=PORTRAIT, scans=scans, cues=cues)
    scene = res["scenes"][0]
    track = scene["crop_track"]

    p1 = _point_at(track, 3.0)
    p2 = _point_at(track, 14.0)
    assert p1["mode"] == "crop" and p1["crop_x"] < 0.30
    # Must follow MG to the right (~0.75 -> crop_x ~ 0.86), never stay locked at 0.20!
    assert p2["mode"] == "crop" and p2["crop_x"] > 0.70

    states = scene.get("shot_states")
    assert isinstance(states, list) and len(states) == 2
    assert states[0]["people_count"] == "duo"
    assert states[0]["narrative_role"] == "speaking"
    assert states[0]["active_speaker"] == "MG"
    assert states[0]["speaker_confidence"] in ("high", "medium")
    assert states[1]["people_count"] == "duo"
    assert states[1]["narrative_role"] == "speaking"
    assert states[1]["active_speaker"] == "MG"


# ---------------------------------------------------------------------------
# 2. Silent listener single-face reaction close-up
# ---------------------------------------------------------------------------

def test_2_silent_listener_reaction_closeup_does_not_mislock_crop(tmp_path):
    """Single frontal face with zero mouth motion during another speaker's cue -> reaction / fit."""
    shot1 = [
        _sample(i * 1.5, i * 1.5, frontal=[_face(0.25, motion=8.0), _face(0.75, motion=0.2)])
        for i in range(6)
    ]
    # Shot 2: cutaway reaction close-up of silent listener (1 frontal face, motion=0.1) while MG speaks off-screen
    shot2 = [
        _sample(i * 1.5, 10.0 + i * 1.5, frontal=[_face(0.68, motion=0.1)])
        for i in range(5)
    ]
    scans = [{"shots": [(0.0, 10.0, shot1), (10.0, 18.0, shot2)], "faces": 11, "samples": 11}]
    cues = [{"start": 0.0, "end": 18.0, "speaker": "MG", "text": "MG: talking over cutaway"}]

    res = framing.auto_frame(tmp_path / "reaction.mp4", _draft(18.0), *SOURCE, window=PORTRAIT, scans=scans, cues=cues)
    scene = res["scenes"][0]
    p2 = _point_at(scene["crop_track"], 14.0)
    assert p2["mode"] == "fit"

    states = scene["shot_states"]
    assert states[1]["people_count"] == "solo"
    assert states[1]["narrative_role"] == "reaction"
    assert states[1]["speaker_confidence"] in ("low", "unknown")


# ---------------------------------------------------------------------------
# 3. Unlabeled duo interview cross-shot side flip
# ---------------------------------------------------------------------------

def test_3_unlabeled_duo_cross_shot_side_flip_follows_shot_local_talker(tmp_path):
    """Without cues, Shot 1 talker on left (6 samples) must NOT force Shot 2 (4 samples, talker on right) left."""
    shot1 = [
        _sample(i * 1.5, i * 1.5, frontal=[_face(0.24, motion=8.0), _face(0.76, motion=0.2)])
        for i in range(6)
    ]
    shot2 = [
        _sample(i * 1.5, 10.0 + i * 1.5, frontal=[_face(0.24, motion=0.2), _face(0.76, motion=7.8)])
        for i in range(4)
    ]
    scans = [{"shots": [(0.0, 10.0, shot1), (10.0, 18.0, shot2)], "faces": 10, "samples": 10}]

    res = framing.auto_frame(tmp_path / "unlabeled.mp4", _draft(18.0), *SOURCE, window=PORTRAIT, scans=scans, cues=[])
    scene = res["scenes"][0]
    p1 = _point_at(scene["crop_track"], 3.0)
    p2 = _point_at(scene["crop_track"], 13.0)
    assert p1["mode"] == "crop" and p1["crop_x"] < 0.30
    assert p2["mode"] == "crop" and p2["crop_x"] > 0.70


# ---------------------------------------------------------------------------
# 4. Same-shot dialogue handoff (A -> B smoothly within one continuous shot)
# ---------------------------------------------------------------------------

def test_4_same_shot_dialogue_handoff_switches_smoothly(tmp_path):
    """Single continuous shot: A speaks 0..8s on left, B speaks 8..16s on right."""
    samples = []
    for i in range(6):
        samples.append(_sample(i * 1.2, i * 1.2, frontal=[_face(0.25, motion=8.0), _face(0.75, motion=0.2)]))
    for i in range(6):
        t = 8.0 + i * 1.2
        samples.append(_sample(t, t, frontal=[_face(0.25, motion=0.2), _face(0.75, motion=8.0)]))
    scans = [{"shots": [(0.0, 16.0, samples)], "faces": 12, "samples": 12}]

    res = framing.auto_frame(tmp_path / "handoff.mp4", _draft(16.0), *SOURCE, window=PORTRAIT, scans=scans, cues=[])
    track = res["scenes"][0]["crop_track"]
    p_a = _point_at(track, 2.0)
    p_b = _point_at(track, 12.0)
    assert p_a["mode"] == "crop" and p_a["crop_x"] < 0.30
    assert p_b["mode"] == "crop" and p_b["crop_x"] > 0.70
    assert any(float(pt.get("ease") or 0) > 0 for pt in track[1:])


# ---------------------------------------------------------------------------
# 5. False shot cut (identical camera angle split into two shots -> 0 switches)
# ---------------------------------------------------------------------------

def test_5_false_shot_cut_stays_stable_without_jump(tmp_path):
    shot1 = [_sample(i * 1.5, i * 1.5, frontal=[_face(0.28, motion=7.5)]) for i in range(5)]
    shot2 = [_sample(i * 1.5, 8.0 + i * 1.5, frontal=[_face(0.29, motion=7.5)]) for i in range(5)]
    scans = [{"shots": [(0.0, 8.0, shot1), (8.0, 16.0, shot2)], "faces": 10, "samples": 10}]

    res = framing.auto_frame(tmp_path / "false_cut.mp4", _draft(16.0), *SOURCE, window=PORTRAIT, scans=scans, cues=[])
    scene = res["scenes"][0]
    assert scene["switches"] == 0
    assert len(scene["crop_track"]) == 1
    assert scene["crop_track"][0]["mode"] == "crop"


# ---------------------------------------------------------------------------
# 6. Extreme close-up (#1321) and demo/text-dominant shot
# ---------------------------------------------------------------------------

def test_6_extreme_closeup_and_demo_text_subject_vote_fit(tmp_path):
    ecu_shot = [_sample(i * 1.0, i * 1.0, frontal=[_face(0.50, w=0.27, top=0.06, bottom=0.62, motion=7.0)]) for i in range(5)]
    demo_shot = [
        _sample(
            i * 1.0,
            6.0 + i * 1.0,
            frontal=[],
            regions=[{"kind": "text", "left": 0.1, "top": 0.15, "right": 0.9, "bottom": 0.80}],
        )
        for i in range(5)
    ]
    scans = [{"shots": [(0.0, 6.0, ecu_shot), (6.0, 12.0, demo_shot)], "faces": 5, "samples": 10}]

    res = framing.auto_frame(tmp_path / "ecu_demo.mp4", _draft(12.0), *SOURCE, window=PORTRAIT, scans=scans, cues=[])
    scene = res["scenes"][0]
    assert _point_at(scene["crop_track"], 2.0)["mode"] == "fit"
    assert _point_at(scene["crop_track"], 9.0)["mode"] == "fit"

    states = scene["shot_states"]
    assert states[0]["shot_scale"] == "extreme_closeup"
    assert states[1]["narrative_role"] == "demo"
    assert states[1]["primary_subject"] in ("text", "chart")
    assert len(states[1]["protected_regions"]) >= 1


# ---------------------------------------------------------------------------
# 7. User manual framing hard constraint (never overwritten)
# ---------------------------------------------------------------------------

def test_7_manual_framing_is_hard_constraint_never_overwritten(tmp_path):
    manual_draft = _draft(
        10.0,
        crop_x=0.33,
        crop_track=[CropPoint(start=0.0, crop_x=0.33, mode="crop")],
        framing_source="manual",
        framing_adjusted=True,
    )
    shot1 = [_sample(i * 1.5, i * 1.5, frontal=[_face(0.80, motion=9.0)]) for i in range(5)]
    scans = [{"shots": [(0.0, 10.0, shot1)], "faces": 5, "samples": 5}]

    res = framing.auto_frame(tmp_path / "manual.mp4", manual_draft, *SOURCE, window=PORTRAIT, scans=scans, cues=[])
    scene = res["scenes"][0]
    assert scene["crop_x"] == 0.33
    assert scene["crop_track"] == [{"start": 0.0, "crop_x": 0.33, "mode": "crop"}]
    assert scene.get("framing_source") == "manual"
