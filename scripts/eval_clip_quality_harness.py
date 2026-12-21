#!/usr/bin/env python3
"""Offline Clip Quality Evaluation Harness (v1.8.2 Phase 1A).

Compares frozen v1.8.1 baseline (`31bca1929` global speaker binding / scene-wide
dominant talker) against the current v1.8.2 shot-local `ShotFramingState` engine
across canonical synthetic regression benchmarks. Designed to be extended in
PR 2A (ClipBoundaryContract), PR 2B (SelectionBudget), and Phase 2.

Usage:
    python scripts/eval_clip_quality_harness.py
    python scripts/eval_clip_quality_harness.py --json /tmp/clip_quality_eval.json
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.services.studio import framing  # noqa: E402
from backend.services.studio.framing_parts.geometry import merge_points, window_fraction  # noqa: E402
from backend.services.studio.framing_parts.speaker_tracking import (  # noqa: E402
    _dominant_talker,
    bind_speakers,
    frame_observed,
)
from backend.services.studio.models import CropPoint, Draft, Scene  # noqa: E402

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


def _point_at(track: list[dict[str, Any]], t: float) -> dict[str, Any]:
    chosen = track[0]
    for pt in track:
        if float(pt["start"]) <= t + 1e-6:
            chosen = pt
        else:
            break
    return chosen


def _run_legacy_31bca1929(draft: Draft, scans: list[dict[str, Any]], cues: list[dict[str, Any]]) -> dict[str, Any]:
    """Frozen reproduction of v1.8.1 (`31bca1929`) global bind_speakers + scene-wide _dominant_talker."""
    fraction = window_fraction(*SOURCE, *PORTRAIT)
    observed = [s for scan in scans for _a, _b, samples in scan["shots"] for s in samples if isinstance(s, dict)]
    binding = bind_speakers(observed, cues)
    scenes = []
    for scene, scan in zip(draft.scenes, scans):
        points: list[dict[str, Any]] = []
        scene_samples = [s for _a, _b, samples in scan["shots"] for s in samples if isinstance(s, dict)]
        dominant = None if binding else _dominant_talker(scene_samples, fraction)
        for shot_start, shot_end, samples in scan["shots"]:
            points += frame_observed(samples, shot_start, shot_end - shot_start, fraction, cues, binding, dominant)
        track = merge_points(points)
        scenes.append({
            "id": scene.id,
            "crop_x": track[0]["crop_x"],
            "crop_track": track,
            "switches": len(track) - 1,
            "shot_states": [],
        })
    return {"scenes": scenes}


def _run_v2(draft: Draft, scans: list[dict[str, Any]], cues: list[dict[str, Any]]) -> dict[str, Any]:
    return framing.auto_frame(Path("synthetic.mp4"), draft, *SOURCE, window=PORTRAIT, scans=scans, cues=cues)


def _scenarios() -> list[tuple[str, str, Draft, list[dict[str, Any]], list[dict[str, Any]], Callable[[dict[str, Any]], tuple[bool, str]]]]:
    def _d(end: float, **kw) -> Draft:
        return Draft(id="eval", title="Eval", scenes=[Scene(id="s1", start=0.0, end=end, **kw)], aspect="portrait", layout="crop")

    cases = []

    # 1. Labeled duo camera-angle swap (Bill & Melinda Gates)
    s1 = [_sample(i * 1.5, i * 1.5, frontal=[_face(0.24, motion=8.0), _face(0.76, motion=0.2)]) for i in range(6)]
    s2 = [_sample(i * 1.5, 10.0 + i * 1.5, frontal=[_face(0.24, motion=0.2), _face(0.75, motion=8.0)]) for i in range(6)]
    cases.append((
        "01_labeled_camera_swap",
        "Labeled duo interview camera-angle swap (MG 0.24 -> 0.75)",
        _d(20.0),
        [{"shots": [(0.0, 10.0, s1), (10.0, 20.0, s2)], "faces": 12, "samples": 12}],
        [{"start": 0.0, "end": 20.0, "speaker": "MG", "text": "MG: speaking"}],
        lambda res: (
            _point_at(res["scenes"][0]["crop_track"], 14.0)["crop_x"] > 0.70,
            f"shot2_crop_x={_point_at(res['scenes'][0]['crop_track'], 14.0)['crop_x']}",
        ),
    ))

    # 2. Silent listener reaction close-up
    r1 = [_sample(i * 1.5, i * 1.5, frontal=[_face(0.25, motion=8.0), _face(0.75, motion=0.2)]) for i in range(6)]
    r2 = [_sample(i * 1.5, 10.0 + i * 1.5, frontal=[_face(0.68, motion=0.1)]) for i in range(5)]
    cases.append((
        "02_silent_listener_reaction",
        "Silent listener reaction cutaway must vote fit",
        _d(18.0),
        [{"shots": [(0.0, 10.0, r1), (10.0, 18.0, r2)], "faces": 11, "samples": 11}],
        [{"start": 0.0, "end": 18.0, "speaker": "MG", "text": "MG: speaking"}],
        lambda res: (
            _point_at(res["scenes"][0]["crop_track"], 14.0)["mode"] == "fit",
            f"shot2_mode={_point_at(res['scenes'][0]['crop_track'], 14.0)['mode']}",
        ),
    ))

    # 3. Unlabeled duo cross-shot side flip
    u1 = [_sample(i * 1.5, i * 1.5, frontal=[_face(0.24, motion=8.0), _face(0.76, motion=0.2)]) for i in range(6)]
    u2 = [_sample(i * 1.5, 10.0 + i * 1.5, frontal=[_face(0.24, motion=0.2), _face(0.76, motion=7.8)]) for i in range(4)]
    cases.append((
        "03_unlabeled_side_flip",
        "Unlabeled duo cross-shot side flip follows shot-local talker",
        _d(18.0),
        [{"shots": [(0.0, 10.0, u1), (10.0, 18.0, u2)], "faces": 10, "samples": 10}],
        [],
        lambda res: (
            _point_at(res["scenes"][0]["crop_track"], 13.0)["crop_x"] > 0.70,
            f"shot2_crop_x={_point_at(res['scenes'][0]['crop_track'], 13.0)['crop_x']}",
        ),
    ))

    # 4. Same-shot dialogue handoff
    h = (
        [_sample(i * 1.2, i * 1.2, frontal=[_face(0.25, motion=8.0), _face(0.75, motion=0.2)]) for i in range(6)]
        + [_sample(8.0 + i * 1.2, 8.0 + i * 1.2, frontal=[_face(0.25, motion=0.2), _face(0.75, motion=8.0)]) for i in range(6)]
    )
    cases.append((
        "04_same_shot_handoff",
        "Same-shot A -> B dialogue handoff transitions smoothly",
        _d(16.0),
        [{"shots": [(0.0, 16.0, h)], "faces": 12, "samples": 12}],
        [],
        lambda res: (
            _point_at(res["scenes"][0]["crop_track"], 2.0)["crop_x"] < 0.30
            and _point_at(res["scenes"][0]["crop_track"], 12.0)["crop_x"] > 0.70,
            f"t2={_point_at(res['scenes'][0]['crop_track'], 2.0)['crop_x']}, t12={_point_at(res['scenes'][0]['crop_track'], 12.0)['crop_x']}",
        ),
    ))

    # 5. False shot cut
    f1 = [_sample(i * 1.5, i * 1.5, frontal=[_face(0.28, motion=7.5)]) for i in range(5)]
    f2 = [_sample(i * 1.5, 8.0 + i * 1.5, frontal=[_face(0.29, motion=7.5)]) for i in range(5)]
    cases.append((
        "05_false_shot_cut",
        "False cut on identical framing stays stable (0 switches)",
        _d(16.0),
        [{"shots": [(0.0, 8.0, f1), (8.0, 16.0, f2)], "faces": 10, "samples": 10}],
        [],
        lambda res: (
            res["scenes"][0]["switches"] == 0,
            f"switches={res['scenes'][0]['switches']}",
        ),
    ))

    # 6. Extreme close-up + demo/text shot
    e1 = [_sample(i * 1.0, i * 1.0, frontal=[_face(0.50, w=0.27, top=0.06, bottom=0.62, motion=7.0)]) for i in range(5)]
    e2 = [_sample(i * 1.0, 6.0 + i * 1.0, frontal=[], regions=[{"kind": "text", "left": 0.1, "top": 0.15, "right": 0.9, "bottom": 0.80}]) for i in range(5)]
    cases.append((
        "06_ecu_and_demo_fit",
        "Extreme close-up and demo/text shot vote fit with ShotFramingState",
        _d(12.0),
        [{"shots": [(0.0, 6.0, e1), (6.0, 12.0, e2)], "faces": 5, "samples": 10}],
        [],
        lambda res: (
            _point_at(res["scenes"][0]["crop_track"], 2.0)["mode"] == "fit"
            and _point_at(res["scenes"][0]["crop_track"], 9.0)["mode"] == "fit"
            and len(res["scenes"][0].get("shot_states") or []) == 2,
            f"states={len(res['scenes'][0].get('shot_states') or [])}",
        ),
    ))

    # 7. User manual framing override
    m1 = [_sample(i * 1.5, i * 1.5, frontal=[_face(0.80, motion=9.0)]) for i in range(5)]
    cases.append((
        "07_manual_framing_hard_constraint",
        "Manual user framing is never overwritten by auto_frame",
        _d(10.0, crop_x=0.33, crop_track=[CropPoint(start=0.0, crop_x=0.33, mode="crop")], framing_source="manual", framing_adjusted=True),
        [{"shots": [(0.0, 10.0, m1)], "faces": 5, "samples": 5}],
        [],
        lambda res: (
            abs(float(res["scenes"][0]["crop_x"]) - 0.33) < 1e-6,
            f"crop_x={res['scenes'][0]['crop_x']}",
        ),
    ))

    return cases


def run_harness() -> dict[str, Any]:
    try:
        sha = subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], cwd=REPO_ROOT, text=True).strip()
    except Exception:
        sha = "unknown"

    rows = []
    for case_id, title, draft, scans, cues, check in _scenarios():
        base_ok, base_detail = check(_run_legacy_31bca1929(draft, scans, cues))
        v2_ok, v2_detail = check(_run_v2(draft, scans, cues))
        rows.append({
            "id": case_id,
            "title": title,
            "baseline_31bca1929_pass": bool(base_ok),
            "baseline_detail": base_detail,
            "v2_pass": bool(v2_ok),
            "v2_detail": v2_detail,
        })

    base_passed = sum(1 for r in rows if r["baseline_31bca1929_pass"])
    v2_passed = sum(1 for r in rows if r["v2_pass"])
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "commit": sha,
        "total": len(rows),
        "baseline_31bca1929_passed": base_passed,
        "v2_passed": v2_passed,
        "cases": rows,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Offline Clip Quality Evaluation Harness")
    parser.add_argument("--json", dest="json_path", help="Optional path to write JSON report")
    args = parser.parse_args()

    report = run_harness()
    print(f"Clip Quality Eval Harness (commit={report['commit']})")
    print(f"{'Case':<34} | {'Baseline (31bca1929)':<22} | {'v1.8.2 ShotLocal':<22}")
    print("-" * 84)
    for row in report["cases"]:
        b = ("PASS" if row["baseline_31bca1929_pass"] else "FAIL") + f" ({row['baseline_detail']})"
        v = ("PASS" if row["v2_pass"] else "FAIL") + f" ({row['v2_detail']})"
        print(f"{row['id']:<34} | {b:<22} | {v:<22}")
    print("-" * 84)
    print(f"Summary: baseline={report['baseline_31bca1929_passed']}/{report['total']} -> v2={report['v2_passed']}/{report['total']}")

    if args.json_path:
        out = Path(args.json_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0 if report["v2_passed"] == report["total"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
