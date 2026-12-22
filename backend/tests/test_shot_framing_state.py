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


# ---------------------------------------------------------------------------
# 8-9. P1-1: evidence.text_regions [x1, y1, x2, y2] adapter, clustering & noise filter
# ---------------------------------------------------------------------------

def test_8_xyxy_regions_clustered_without_giant_box_and_noise_filtered(tmp_path):
    from backend.services.studio.framing_parts.evidence import protected_edges
    from backend.services.studio.framing_parts.shot_state import classify_shot_state

    # 6 frames: persistent top-left bug + persistent bottom nameplate + 1-frame transient noise
    samples = []
    for i in range(6):
        regs = [
            [0.02 + i * 0.001, 0.03, 0.16 + i * 0.001, 0.10],  # top-left corner bug
            [0.08, 0.80 + i * 0.001, 0.42, 0.88 + i * 0.001],  # bottom nameplate
        ]
        if i == 2:
            regs.append([0.45, 0.45, 0.55, 0.50])  # single-frame noise
        samples.append(_sample(i * 1.0, i * 1.0, frontal=[_face(0.50, motion=6.0)], regions=regs))

    st = classify_shot_state(samples, 0.0, 6.0, 0.316)
    assert st.primary_subject == "face"
    assert len(st.protected_regions) == 2
    # Must remain two independent boxes (never merged into a giant full-height envelope)
    for reg in st.protected_regions:
        assert (reg["bottom"] - reg["top"]) < 0.20

    # Legacy protected_edges consumer still unpacks the same [x1, y1, x2, y2] lists cleanly
    pt = {"crop_x": 0.2}
    protected_edges(pt, [s["regions"] for s in samples], 0.5)
    assert "clear_y" in pt


def test_9_xyxy_demo_box_recognized_as_demo_and_non_empty(tmp_path):
    ecu_shot = [_sample(i * 1.0, i * 1.0, frontal=[_face(0.50, w=0.27, top=0.06, bottom=0.62, motion=7.0)]) for i in range(5)]
    demo_shot = [
        _sample(i * 1.0, 6.0 + i * 1.0, frontal=[], regions=[[0.1, 0.15, 0.9, 0.80]])
        for i in range(5)
    ]
    scans = [{"shots": [(0.0, 6.0, ecu_shot), (6.0, 12.0, demo_shot)], "faces": 5, "samples": 10}]
    res = framing.auto_frame(tmp_path / "xyxy_demo.mp4", _draft(12.0), *SOURCE, window=PORTRAIT, scans=scans, cues=[])
    scene = res["scenes"][0]
    assert _point_at(scene["crop_track"], 9.0)["mode"] == "fit"
    st2 = scene["shot_states"][1]
    assert st2["narrative_role"] == "demo"
    assert st2["primary_subject"] in ("text", "chart")
    assert len(st2["protected_regions"]) == 1
    assert st2["protected_regions"][0]["left"] == 0.1
    assert st2["protected_regions"][0]["right"] == 0.9


# ---------------------------------------------------------------------------
# 10-12. P1-2: last_talker_x cross-cut memory clearing vs false-cut continuity
# ---------------------------------------------------------------------------

def test_10_unlabeled_reaction_same_side_vs_opposite_side_both_vote_fit(tmp_path):
    """Exact repro from PR #1326 review: unlabeled reaction listener at x=0.25 vs x=0.68 must both vote fit."""
    shot1 = [_sample(i * 1.5, i * 1.5, frontal=[_face(0.25, motion=8.0), _face(0.75, motion=0.2)]) for i in range(6)]
    for listener_x in (0.68, 0.25):
        shot2 = [_sample(i * 1.5, 10.0 + i * 1.5, frontal=[_face(listener_x, motion=0.1)]) for i in range(5)]
        scans = [{"shots": [(0.0, 10.0, shot1), (10.0, 18.0, shot2)], "faces": 11, "samples": 11}]
        res = framing.auto_frame(tmp_path / f"rx_{listener_x}.mp4", _draft(18.0), *SOURCE, window=PORTRAIT, scans=scans, cues=[])
        scene = res["scenes"][0]
        assert scene["shot_states"][1]["narrative_role"] == "reaction"
        assert _point_at(scene["crop_track"], 14.0)["mode"] == "fit", f"listener_x={listener_x} leaked crop!"


def test_11_same_person_brief_pause_across_false_cut_stays_crop(tmp_path):
    """False cut during a brief pause of the same solo speaker (identical framing) keeps crop."""
    shot1 = [_sample(i * 1.0, i * 1.0, frontal=[_face(0.28, w=0.14, top=0.18, bottom=0.44, motion=7.5)]) for i in range(5)]
    shot2 = [_sample(i * 1.0, 5.0 + i * 1.0, frontal=[_face(0.29, w=0.14, top=0.18, bottom=0.44, motion=0.1)]) for i in range(3)]
    scans = [{"shots": [(0.0, 5.0, shot1), (5.0, 8.0, shot2)], "faces": 8, "samples": 8}]
    res = framing.auto_frame(tmp_path / "pause_false_cut.mp4", _draft(8.0), *SOURCE, window=PORTRAIT, scans=scans, cues=[])
    pt2 = _point_at(res["scenes"][0]["crop_track"], 6.5)
    assert pt2["mode"] == "crop"
    assert pt2["crop_x"] < 0.35


def test_12_unlabeled_same_shot_handoff_still_transitions(tmp_path):
    samples = (
        [_sample(i * 1.2, i * 1.2, frontal=[_face(0.25, motion=8.0), _face(0.75, motion=0.2)]) for i in range(5)]
        + [_sample(6.0 + i * 1.2, 6.0 + i * 1.2, frontal=[_face(0.25, motion=0.2), _face(0.75, motion=8.0)]) for i in range(5)]
    )
    scans = [{"shots": [(0.0, 12.0, samples)], "faces": 10, "samples": 10}]
    res = framing.auto_frame(tmp_path / "handoff_unlabeled.mp4", _draft(12.0), *SOURCE, window=PORTRAIT, scans=scans, cues=[])
    assert _point_at(res["scenes"][0]["crop_track"], 2.0)["crop_x"] < 0.30
    assert _point_at(res["scenes"][0]["crop_track"], 10.0)["crop_x"] > 0.70


# ---------------------------------------------------------------------------
# 13-14. P2-3: _local_speaker_framing manual preservation & shot_states passthrough
# ---------------------------------------------------------------------------

def test_13_local_speaker_framing_preserves_manual_and_passes_shot_states_across_reopen(tmp_path, monkeypatch):
    from backend.services import publish_export
    from backend.services.studio.jobs_parts import framing_packaging

    monkeypatch.setattr(framing, "is_installed", lambda: True)
    monkeypatch.setattr(publish_export, "_probe", lambda _video: {"width": 1920, "height": 1080})

    draft_dict = {
        "id": "mixed_draft",
        "title": "Mixed Auto + Manual",
        "aspect": "portrait",
        "layout": "crop",
        "scenes": [
            {"id": "s_auto", "start": 0.0, "end": 10.0},
            {
                "id": "s_manual",
                "start": 10.0,
                "end": 20.0,
                "crop_x": 0.33,
                "crop_track": [{"start": 0.0, "crop_x": 0.33, "mode": "crop"}],
                "framing_source": "manual",
                "framing_adjusted": True,
            },
        ],
    }
    auto_samples = [_sample(i * 1.5, i * 1.5, frontal=[_face(0.76, motion=8.0)]) for i in range(5)]
    manual_samples = [_sample(i * 1.5, 10.0 + i * 1.5, frontal=[_face(0.82, motion=9.0)]) for i in range(5)]
    scan_key = ((0.0, 10.0), (10.0, 20.0))
    scans_cache = {
        scan_key: [
            {"shots": [(0.0, 10.0, auto_samples)], "faces": 5, "samples": 5},
            {"shots": [(0.0, 10.0, manual_samples)], "faces": 5, "samples": 5},
        ]
    }

    # First pass
    scenes_1, mode_1 = framing_packaging._local_speaker_framing(
        draft_dict, tmp_path / "clip.mp4", window=PORTRAIT, wait_sec=5, scans=scans_cache, cues=[]
    )
    assert mode_1 == "speaker"
    assert scenes_1 is not None
    by_id_1 = {s["id"]: s for s in scenes_1}
    assert by_id_1["s_manual"]["crop_x"] == 0.33
    assert by_id_1["s_manual"]["framing_source"] == "manual"
    assert by_id_1["s_manual"]["framing_adjusted"] is True
    assert by_id_1["s_auto"]["framing_source"] == "auto"
    assert by_id_1["s_auto"]["framing_adjusted"] is False
    assert len(by_id_1["s_auto"]["shot_states"]) == 1

    # Save -> Reopen (round-trip through Pydantic Draft) -> Second _local_speaker_framing pass
    reopened = Draft.model_validate({**draft_dict, "scenes": scenes_1}).model_dump(mode="json")
    scenes_2, mode_2 = framing_packaging._local_speaker_framing(
        reopened, tmp_path / "clip.mp4", window=PORTRAIT, wait_sec=5, scans=scans_cache, cues=[]
    )
    assert mode_2 == "speaker"
    assert scenes_2 is not None
    by_id_2 = {s["id"]: s for s in scenes_2}
    assert by_id_2["s_manual"]["crop_x"] == 0.33
    assert by_id_2["s_manual"]["framing_source"] == "manual"
    assert by_id_2["s_manual"]["framing_adjusted"] is True
    assert len(by_id_2["s_auto"]["shot_states"]) == 1


def test_14_local_speaker_framing_no_face_fallback(tmp_path, monkeypatch):
    from backend.services import publish_export
    from backend.services.studio.jobs_parts import framing_packaging

    monkeypatch.setattr(framing, "is_installed", lambda: True)
    monkeypatch.setattr(publish_export, "_probe", lambda _video: {"width": 1920, "height": 1080})

    draft_dict = {
        "id": "no_face_draft",
        "title": "No Face",
        "aspect": "portrait",
        "layout": "crop",
        "scenes": [{"id": "s1", "start": 0.0, "end": 10.0}],
    }
    scan_key = ((0.0, 10.0),)
    scans_cache = {scan_key: [{"shots": [(0.0, 10.0, [_sample(0.0, 0.0)])], "faces": 0, "samples": 1}]}

    scenes, mode = framing_packaging._local_speaker_framing(
        draft_dict, tmp_path / "clip.mp4", window=PORTRAIT, wait_sec=5, scans=scans_cache, cues=[]
    )
    assert scenes is None
    assert mode == "full_frame"
