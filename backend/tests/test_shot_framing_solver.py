"""Comprehensive regression tests for single-core ShotFramingSolver (v1.8.2 P0)."""

from __future__ import annotations

import pytest

from backend.services.studio import framing
from backend.services.studio.framing_parts.evidence import protected_edges
from backend.services.studio.framing_parts.shot_solver import (
    classify_shot_state,
    normalize_protected_regions,
)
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
        "area": w * (bottom - top) * SOURCE[0] * SOURCE[1],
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


def _draft(end: float = 20.0, **scene_kw) -> Draft:
    return Draft(
        id="solver_test",
        title="Solver Test",
        scenes=[Scene(id="s1", start=0.0, end=end, **scene_kw)],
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


def test_xyxy_protected_regions_clustered_without_giant_box_and_noise_filtered():
    """Real detector [left, top, right, bottom] lists survive into ProtectedRegion without giant-box collapse."""
    samples = []
    for i in range(6):
        regs = [
            [0.02 + i * 0.001, 0.03, 0.16 + i * 0.001, 0.10],  # persistent top-left badge
            [0.08, 0.80 + i * 0.001, 0.42, 0.88 + i * 0.001],  # persistent bottom nameplate
        ]
        if i == 2:
            regs.append([0.45, 0.45, 0.55, 0.50])  # single-frame noise
        samples.append(_sample(i * 1.0, i * 1.0, frontal=[_face(0.50, motion=6.0)], regions=regs))

    regs = normalize_protected_regions(samples)
    assert len(regs) == 2
    for reg in regs:
        assert (reg["bottom"] - reg["top"]) < 0.20

    # Legacy protected_edges consumer still unpacks the exact same [x1, y1, x2, y2] lists
    pt = {"crop_x": 0.2}
    protected_edges(pt, [s["regions"] for s in samples], 0.5)
    assert "clear_y" in pt


def test_zero_face_chinese_slide_preserves_fit_track_instead_of_center_crop(tmp_path):
    """Case 09: 0-face landscape slide with detected text bands keeps mode='fit' track (never wiped to None)."""
    slide_samples = [
        _sample(i * 1.0, i * 1.0, frontal=[], regions=[[0.15, 0.42, 0.85, 0.54], [0.20, 0.58, 0.80, 0.68]])
        for i in range(6)
    ]
    scans = [{"shots": [(0.0, 6.0, slide_samples)], "faces": 0, "samples": 6}]
    res = framing.auto_frame(tmp_path / "z2_slide.mp4", _draft(6.0), *SOURCE, window=PORTRAIT, scans=scans, cues=[])
    sc = res["scenes"][0]
    assert sc["has_demo_slide"] is True
    assert sc["crop_track"] == [{"start": 0.0, "crop_x": 0.5, "mode": "fit"}]
    assert sc["shot_states"][0]["narrative_role"] == "demo_slide"
    assert len(sc["shot_states"][0]["protected_regions"]) == 2


def test_dario_wide_split_duo_cuts_instantly_to_fit_while_solo_stays_crop(tmp_path):
    """Dario 5s solo -> crop; 13.5s wide split duo -> instant fit (ease=0); 19.5s solo -> crop; 32.5s ECU -> fit."""
    solo1 = [_sample(i * 1.0, 3.0 + i, frontal=[_face(0.55, w=0.17, top=0.12, bottom=0.60, motion=15.0)]) for i in range(6)]
    wide_duo = [
        _sample(i * 1.0, 13.5 + i, frontal=[_face(0.25, w=0.052, motion=3.0), _face(0.75, w=0.053, motion=28.0)])
        for i in range(6)
    ]
    solo2 = [_sample(i * 1.0, 19.5 + i, frontal=[_face(0.55, w=0.17, top=0.13, bottom=0.61, motion=22.0)]) for i in range(6)]
    ecu = [_sample(i * 1.0, 32.5 + i, frontal=[_face(0.50, w=0.28, top=0.06, bottom=0.64, motion=8.0)]) for i in range(5)]

    scans = [{
        "shots": [
            (0.0, 13.5, solo1),
            (13.5, 19.5, wide_duo),
            (19.5, 32.5, solo2),
            (32.5, 38.0, ecu),
        ],
        "faces": 29,
        "samples": 23,
    }]
    res = framing.auto_frame(tmp_path / "dario.mp4", _draft(38.0), *SOURCE, window=PORTRAIT, scans=scans, cues=[])
    track = res["scenes"][0]["crop_track"]

    assert _point_at(track, 5.0)["mode"] == "crop"
    p16 = _point_at(track, 16.0)
    assert p16["mode"] == "fit"
    assert p16["start"] == pytest.approx(13.5, abs=0.01)
    assert p16.get("ease", 0) == 0

    p21 = _point_at(track, 21.0)
    assert p21["mode"] == "crop"
    assert p21.get("ease", 0) == 0

    assert _point_at(track, 36.0)["mode"] == "fit"


def test_codex_duo_interview_tracks_right_speaker_and_never_leaks_last_talker_x(tmp_path):
    """Labeled & unlabeled duo swap tracks right speaker (>0.70); unlabeled reaction at x=0.25 & 0.68 both vote fit."""
    shot_left = [_sample(i * 1.5, i * 1.5, frontal=[_face(0.24, w=0.12, motion=8.0), _face(0.76, w=0.12, motion=0.2)]) for i in range(6)]
    shot_right = [_sample(i * 1.5, 10.0 + i * 1.5, frontal=[_face(0.24, w=0.12, motion=0.2), _face(0.76, w=0.12, motion=8.5)]) for i in range(6)]
    scans = [{"shots": [(0.0, 10.0, shot_left), (10.0, 20.0, shot_right)], "faces": 12, "samples": 12}]

    # Both labeled and unlabeled follow right speaker on shot 2
    for cues in ([{"start": 0.0, "end": 20.0, "speaker": "MG", "text": "MG: talking"}], []):
        res = framing.auto_frame(tmp_path / "duo.mp4", _draft(20.0), *SOURCE, window=PORTRAIT, scans=scans, cues=cues)
        assert _point_at(res["scenes"][0]["crop_track"], 14.0)["crop_x"] > 0.70

    # Unlabeled reaction cutaway: both x=0.25 (same side as previous talker!) and x=0.68 MUST vote fit
    for listener_x in (0.25, 0.68):
        rx = [_sample(i * 1.5, 10.0 + i * 1.5, frontal=[_face(listener_x, w=0.12, motion=0.1)]) for i in range(5)]
        rx_scans = [{"shots": [(0.0, 10.0, shot_left), (10.0, 18.0, rx)], "faces": 11, "samples": 11}]
        res_rx = framing.auto_frame(tmp_path / f"rx_{listener_x}.mp4", _draft(18.0), *SOURCE, window=PORTRAIT, scans=rx_scans, cues=[])
        assert _point_at(res_rx["scenes"][0]["crop_track"], 14.0)["mode"] == "fit"


def test_manual_framing_preserved_end_to_end_through_local_speaker_framing_reopen(tmp_path, monkeypatch):
    """Manual framing survives _local_speaker_framing -> Draft.model_validate reopen -> second _local_speaker_framing."""
    from backend.services import publish_export
    from backend.services.studio import jobs as studio_jobs

    monkeypatch.setattr(framing, "is_installed", lambda: True)
    monkeypatch.setattr(publish_export, "_probe", lambda _v: {"width": 1920, "height": 1080})

    draft_dict = {
        "id": "mixed",
        "title": "Mixed Manual + Auto",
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
    auto_samps = [_sample(i * 1.5, i * 1.5, frontal=[_face(0.76, motion=8.0)]) for i in range(5)]
    man_samps = [_sample(i * 1.5, 10.0 + i * 1.5, frontal=[_face(0.82, motion=9.0)]) for i in range(5)]
    scans_cache = {
        ((0.0, 10.0), (10.0, 20.0)): [
            {"shots": [(0.0, 10.0, auto_samps)], "faces": 5, "samples": 5},
            {"shots": [(0.0, 10.0, man_samps)], "faces": 5, "samples": 5},
        ]
    }

    scenes1, mode1 = studio_jobs._local_speaker_framing(
        draft_dict, tmp_path / "clip.mp4", window=PORTRAIT, wait_sec=5, scans=scans_cache, cues=[]
    )
    assert mode1 == "speaker" and scenes1 is not None
    by1 = {s["id"]: s for s in scenes1}
    assert by1["s_manual"]["crop_x"] == 0.33
    assert by1["s_manual"]["framing_source"] == "manual"
    assert by1["s_manual"]["framing_adjusted"] is True
    assert len(by1["s_auto"]["shot_states"]) == 1

    reopened = Draft.model_validate({**draft_dict, "scenes": scenes1}).model_dump(mode="json")
    scenes2, mode2 = studio_jobs._local_speaker_framing(
        reopened, tmp_path / "clip.mp4", window=PORTRAIT, wait_sec=5, scans=scans_cache, cues=[]
    )
    assert mode2 == "speaker" and scenes2 is not None
    by2 = {s["id"]: s for s in scenes2}
    assert by2["s_manual"]["crop_x"] == 0.33
    assert by2["s_manual"]["framing_source"] == "manual"
    assert by2["s_manual"]["framing_adjusted"] is True
    assert len(by2["s_auto"]["shot_states"]) == 1
