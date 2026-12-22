#!/usr/bin/env python3
"""Offline Clip Quality Evaluation Harness (v1.8.2 Phase 1A).

Compares frozen v1.8.1 baseline (`31bca1929`) snapshots against the current
v1.8.2 shot-local `ShotFramingState` engine across canonical regression benchmarks.

Separates:
  - `visual_behavior_pass`: framing geometry / mode / switch behavior only.
  - `protocol_contract_pass`: `shot_states`, `protected_regions`, and `framing_source` contracts.

Reports 6 anti-over-conservative product metrics:
  1. `wrong_speaker_closeup_ratio`
  2. `active_speaker_closeup_coverage`
  3. `effective_subject_area_ratio`
  4. `unnecessary_cut_count`
  5. `native_info_retention_rate`
  6. `human_publish_readiness` (structured blind-review slot: `null | "publish" | "reject"`)

Usage:
    python scripts/eval_clip_quality_harness.py
    python scripts/eval_clip_quality_harness.py --json /tmp/clip_quality_eval.json
"""
from __future__ import annotations

import argparse
import copy
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Literal

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.services.studio import framing  # noqa: E402
from backend.services.studio.models import CropPoint, Draft, Scene  # noqa: E402

SOURCE = (1920, 1080)
PORTRAIT = (1080, 1920)
HumanPublishReadiness = Literal["publish", "reject"] | None

# Frozen baseline outputs recorded directly from commit `31bca1929` (v1.8.1 global
# bind_speakers + scene-wide _dominant_talker). Frozen as static data so future edits
# to `speaker_tracking.py` can never silently mutate the historical baseline.
FROZEN_BASELINE_31BCA1929: dict[str, dict[str, Any]] = {
    "01_labeled_camera_swap": {
        "scenes": [{
            "id": "s1",
            "crop_x": 0.12,
            "crop_track": [{"start": 0.0, "crop_x": 0.12, "mode": "crop"}],
            "switches": 0,
            "shot_states": [],
        }],
    },
    "02_silent_listener_reaction": {
        "scenes": [{
            "id": "s1",
            "crop_x": 0.134,
            "crop_track": [
                {"start": 0.0, "crop_x": 0.134, "mode": "crop"},
                {"start": 10.0, "crop_x": 0.763, "mode": "crop"},
            ],
            "switches": 1,
            "shot_states": [],
        }],
    },
    "03_unlabeled_side_flip": {
        "scenes": [{
            "id": "s1",
            "crop_x": 0.12,
            "crop_track": [{"start": 0.0, "crop_x": 0.12, "mode": "crop"}],
            "switches": 0,
            "shot_states": [],
        }],
    },
    "04_same_shot_handoff": {
        "scenes": [{
            "id": "s1",
            "crop_x": 0.134,
            "crop_track": [
                {"start": 0.0, "crop_x": 0.134, "mode": "crop"},
                {"start": 8.0, "crop_x": 0.866, "mode": "crop", "ease": 0.45},
            ],
            "switches": 1,
            "shot_states": [],
        }],
    },
    "05_false_shot_cut": {
        "scenes": [{
            "id": "s1",
            "crop_x": 0.178,
            "crop_track": [{"start": 0.0, "crop_x": 0.178, "mode": "crop"}],
            "switches": 0,
            "shot_states": [],
        }],
    },
    "06_ecu_and_demo_fit": {
        "scenes": [{
            "id": "s1",
            "crop_x": 0.5,
            "crop_track": [{"start": 0.0, "crop_x": 0.5, "mode": "fit"}],
            "switches": 0,
            "shot_states": [],
        }],
    },
    "07_manual_framing_hard_constraint": {
        "scenes": [{
            "id": "s1",
            "crop_x": 0.939,
            "crop_track": [{"start": 0.0, "crop_x": 0.939, "mode": "crop"}],
            "switches": 0,
            "shot_states": [],
        }],
    },
}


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


def _run_legacy_31bca1929(case_id: str) -> dict[str, Any]:
    """Return frozen `31bca1929` baseline output snapshot for `case_id`."""
    return copy.deepcopy(FROZEN_BASELINE_31BCA1929[case_id])


def _run_v2(draft: Draft, scans: list[dict[str, Any]], cues: list[dict[str, Any]]) -> dict[str, Any]:
    return framing.auto_frame(Path("synthetic.mp4"), draft, *SOURCE, window=PORTRAIT, scans=scans, cues=cues)


def _scenarios() -> list[dict[str, Any]]:
    def _d(end: float, **kw) -> Draft:
        return Draft(id="eval", title="Eval", scenes=[Scene(id="s1", start=0.0, end=end, **kw)], aspect="portrait", layout="crop")

    cases: list[dict[str, Any]] = []

    # 1. Labeled duo camera-angle swap (Bill & Melinda Gates)
    s1 = [_sample(i * 1.5, i * 1.5, frontal=[_face(0.24, motion=8.0), _face(0.76, motion=0.2)]) for i in range(6)]
    s2 = [_sample(i * 1.5, 10.0 + i * 1.5, frontal=[_face(0.24, motion=0.2), _face(0.75, motion=8.0)]) for i in range(6)]
    cases.append({
        "id": "01_labeled_camera_swap",
        "title": "Labeled duo interview camera-angle swap (MG 0.24 -> 0.75)",
        "draft": _d(20.0),
        "scans": [{"shots": [(0.0, 10.0, s1), (10.0, 20.0, s2)], "faces": 12, "samples": 12}],
        "cues": [{"start": 0.0, "end": 20.0, "speaker": "MG", "text": "MG: speaking"}],
        "expected_max_switches": 1,
        "segments": [
            (0.0, 10.0, "active_speaker", (0.0, 0.35)),
            (10.0, 20.0, "active_speaker", (0.65, 1.0)),
        ],
        "visual_check": lambda res: (
            _point_at(res["scenes"][0]["crop_track"], 2.0)["crop_x"] < 0.35
            and _point_at(res["scenes"][0]["crop_track"], 14.0)["crop_x"] > 0.70,
            f"shot2_crop_x={_point_at(res['scenes'][0]['crop_track'], 14.0)['crop_x']}",
        ),
        "contract_check": lambda res: (
            len(res["scenes"][0].get("shot_states") or []) == 2
            and all(st.get("narrative_role") == "speaking" for st in (res["scenes"][0].get("shot_states") or [])),
            f"states={len(res['scenes'][0].get('shot_states') or [])}",
        ),
    })

    # 2. Silent listener reaction close-up
    r1 = [_sample(i * 1.5, i * 1.5, frontal=[_face(0.25, motion=8.0), _face(0.75, motion=0.2)]) for i in range(6)]
    r2 = [_sample(i * 1.5, 10.0 + i * 1.5, frontal=[_face(0.68, motion=0.1)]) for i in range(5)]
    cases.append({
        "id": "02_silent_listener_reaction",
        "title": "Silent listener reaction cutaway must vote fit",
        "draft": _d(18.0),
        "scans": [{"shots": [(0.0, 10.0, r1), (10.0, 18.0, r2)], "faces": 11, "samples": 11}],
        "cues": [{"start": 0.0, "end": 18.0, "speaker": "MG", "text": "MG: speaking"}],
        "expected_max_switches": 1,
        "segments": [
            (0.0, 10.0, "active_speaker", (0.0, 0.35)),
            (10.0, 18.0, "reaction_or_protected", None),
        ],
        "visual_check": lambda res: (
            _point_at(res["scenes"][0]["crop_track"], 14.0)["mode"] == "fit",
            f"shot2_mode={_point_at(res['scenes'][0]['crop_track'], 14.0)['mode']}",
        ),
        "contract_check": lambda res: (
            len(res["scenes"][0].get("shot_states") or []) == 2
            and res["scenes"][0]["shot_states"][1].get("narrative_role") == "reaction",
            f"shot2_role={(res['scenes'][0].get('shot_states') or [{}, {}])[1].get('narrative_role') if len(res['scenes'][0].get('shot_states') or []) >= 2 else None}",
        ),
    })

    # 3. Unlabeled duo cross-shot side flip
    u1 = [_sample(i * 1.5, i * 1.5, frontal=[_face(0.24, motion=8.0), _face(0.76, motion=0.2)]) for i in range(6)]
    u2 = [_sample(i * 1.5, 10.0 + i * 1.5, frontal=[_face(0.24, motion=0.2), _face(0.76, motion=7.8)]) for i in range(4)]
    cases.append({
        "id": "03_unlabeled_side_flip",
        "title": "Unlabeled duo cross-shot side flip follows shot-local talker",
        "draft": _d(18.0),
        "scans": [{"shots": [(0.0, 10.0, u1), (10.0, 18.0, u2)], "faces": 10, "samples": 10}],
        "cues": [],
        "expected_max_switches": 1,
        "segments": [
            (0.0, 10.0, "active_speaker", (0.0, 0.35)),
            (10.0, 18.0, "active_speaker", (0.65, 1.0)),
        ],
        "visual_check": lambda res: (
            _point_at(res["scenes"][0]["crop_track"], 13.0)["crop_x"] > 0.70,
            f"shot2_crop_x={_point_at(res['scenes'][0]['crop_track'], 13.0)['crop_x']}",
        ),
        "contract_check": lambda res: (
            len(res["scenes"][0].get("shot_states") or []) == 2
            and res["scenes"][0]["shot_states"][1].get("speaker_confidence") in ("high", "medium"),
            f"states={len(res['scenes'][0].get('shot_states') or [])}",
        ),
    })

    # 4. Same-shot dialogue handoff
    h = (
        [_sample(i * 1.2, i * 1.2, frontal=[_face(0.25, motion=8.0), _face(0.75, motion=0.2)]) for i in range(6)]
        + [_sample(8.0 + i * 1.2, 8.0 + i * 1.2, frontal=[_face(0.25, motion=0.2), _face(0.75, motion=8.0)]) for i in range(6)]
    )
    cases.append({
        "id": "04_same_shot_handoff",
        "title": "Same-shot A -> B dialogue handoff transitions smoothly",
        "draft": _d(16.0),
        "scans": [{"shots": [(0.0, 16.0, h)], "faces": 12, "samples": 12}],
        "cues": [],
        "expected_max_switches": 1,
        "segments": [
            (0.0, 8.0, "active_speaker", (0.0, 0.35)),
            (8.0, 16.0, "active_speaker", (0.65, 1.0)),
        ],
        "visual_check": lambda res: (
            _point_at(res["scenes"][0]["crop_track"], 2.0)["crop_x"] < 0.30
            and _point_at(res["scenes"][0]["crop_track"], 12.0)["crop_x"] > 0.70,
            f"t2={_point_at(res['scenes'][0]['crop_track'], 2.0)['crop_x']}, t12={_point_at(res['scenes'][0]['crop_track'], 12.0)['crop_x']}",
        ),
        "contract_check": lambda res: (
            len(res["scenes"][0].get("shot_states") or []) == 1
            and res["scenes"][0]["shot_states"][0].get("people_count") == "duo",
            f"states={len(res['scenes'][0].get('shot_states') or [])}",
        ),
    })

    # 5. False shot cut
    f1 = [_sample(i * 1.5, i * 1.5, frontal=[_face(0.28, motion=7.5)]) for i in range(5)]
    f2 = [_sample(i * 1.5, 8.0 + i * 1.5, frontal=[_face(0.29, motion=7.5)]) for i in range(5)]
    cases.append({
        "id": "05_false_shot_cut",
        "title": "False cut on identical framing stays stable (0 switches)",
        "draft": _d(16.0),
        "scans": [{"shots": [(0.0, 8.0, f1), (8.0, 16.0, f2)], "faces": 10, "samples": 10}],
        "cues": [],
        "expected_max_switches": 0,
        "segments": [
            (0.0, 16.0, "active_speaker", (0.0, 0.40)),
        ],
        "visual_check": lambda res: (
            res["scenes"][0]["switches"] == 0,
            f"switches={res['scenes'][0]['switches']}",
        ),
        "contract_check": lambda res: (
            len(res["scenes"][0].get("shot_states") or []) == 2
            and all(st.get("people_count") == "solo" for st in (res["scenes"][0].get("shot_states") or [])),
            f"states={len(res['scenes'][0].get('shot_states') or [])}",
        ),
    })

    # 6. Extreme close-up + demo/text shot (uses real evidence.text_regions [x1, y1, x2, y2] list format)
    e1 = [_sample(i * 1.0, i * 1.0, frontal=[_face(0.50, w=0.27, top=0.06, bottom=0.62, motion=7.0)]) for i in range(5)]
    e2 = [_sample(i * 1.0, 6.0 + i * 1.0, frontal=[], regions=[[0.1, 0.15, 0.9, 0.80]]) for i in range(5)]
    cases.append({
        "id": "06_ecu_and_demo_fit",
        "title": "Extreme close-up and demo/text shot vote fit with ShotFramingState",
        "draft": _d(12.0),
        "scans": [{"shots": [(0.0, 6.0, e1), (6.0, 12.0, e2)], "faces": 5, "samples": 10}],
        "cues": [],
        "expected_max_switches": 0,
        "segments": [
            (0.0, 6.0, "reaction_or_protected", None),
            (6.0, 12.0, "reaction_or_protected", None),
        ],
        "visual_check": lambda res: (
            _point_at(res["scenes"][0]["crop_track"], 2.0)["mode"] == "fit"
            and _point_at(res["scenes"][0]["crop_track"], 9.0)["mode"] == "fit",
            f"m2={_point_at(res['scenes'][0]['crop_track'], 2.0)['mode']}, m9={_point_at(res['scenes'][0]['crop_track'], 9.0)['mode']}",
        ),
        "contract_check": lambda res: (
            len(res["scenes"][0].get("shot_states") or []) == 2
            and res["scenes"][0]["shot_states"][0].get("shot_scale") == "extreme_closeup"
            and res["scenes"][0]["shot_states"][1].get("narrative_role") == "demo"
            and res["scenes"][0]["shot_states"][1].get("primary_subject") in ("text", "chart")
            and len(res["scenes"][0]["shot_states"][1].get("protected_regions") or []) >= 1,
            f"states={len(res['scenes'][0].get('shot_states') or [])}, shot2_regs={len((res['scenes'][0].get('shot_states') or [{}, {}])[1].get('protected_regions') or []) if len(res['scenes'][0].get('shot_states') or []) >= 2 else 0}",
        ),
    })

    # 7. User manual framing override
    m1 = [_sample(i * 1.5, i * 1.5, frontal=[_face(0.80, motion=9.0)]) for i in range(5)]
    cases.append({
        "id": "07_manual_framing_hard_constraint",
        "title": "Manual user framing is never overwritten by auto_frame",
        "draft": _d(10.0, crop_x=0.33, crop_track=[CropPoint(start=0.0, crop_x=0.33, mode="crop")], framing_source="manual", framing_adjusted=True),
        "scans": [{"shots": [(0.0, 10.0, m1)], "faces": 5, "samples": 5}],
        "cues": [],
        "expected_max_switches": 0,
        "segments": [
            (0.0, 10.0, "manual", (0.30, 0.36)),
        ],
        "visual_check": lambda res: (
            abs(float(res["scenes"][0]["crop_x"]) - 0.33) < 1e-6,
            f"crop_x={res['scenes'][0]['crop_x']}",
        ),
        "contract_check": lambda res: (
            res["scenes"][0].get("framing_source") == "manual",
            f"source={res['scenes'][0].get('framing_source')}",
        ),
    })

    return cases


def _compute_metrics(case_results: list[tuple[dict[str, Any], dict[str, Any]]]) -> dict[str, Any]:
    """Compute the 6 anti-over-conservative product metrics across all benchmark scenarios."""
    total_dur = 0.0
    wrong_speaker_dur = 0.0
    active_speaker_total_dur = 0.0
    active_speaker_closeup_dur = 0.0
    weighted_area = 0.0
    unnecessary_cuts = 0
    protected_total_dur = 0.0
    protected_retained_dur = 0.0

    for spec, res in case_results:
        scene = res["scenes"][0]
        track = scene["crop_track"]
        unnecessary_cuts += max(0, int(scene.get("switches", 0)) - int(spec["expected_max_switches"]))
        for t0, t1, kind, target_range in spec["segments"]:
            dur = max(0.0, float(t1) - float(t0))
            if dur <= 0:
                continue
            mid = 0.5 * (t0 + t1)
            pt = _point_at(track, mid)
            mode = pt.get("mode", "crop")
            cx = float(pt.get("crop_x", 0.5))
            total_dur += dur

            if kind == "active_speaker":
                active_speaker_total_dur += dur
                in_target = target_range is not None and (target_range[0] <= cx <= target_range[1])
                if mode == "crop" and in_target:
                    active_speaker_closeup_dur += dur
                    weighted_area += dur * 0.68
                elif mode == "crop":
                    wrong_speaker_dur += dur
                    weighted_area += dur * 0.0
                else:
                    weighted_area += dur * 0.316
            elif kind == "reaction_or_protected":
                protected_total_dur += dur
                if mode == "fit":
                    protected_retained_dur += dur
                    weighted_area += dur * 0.316
                else:
                    wrong_speaker_dur += dur
                    weighted_area += dur * 0.0
            elif kind == "manual":
                in_target = target_range is not None and (target_range[0] <= cx <= target_range[1])
                if mode == "crop" and in_target:
                    weighted_area += dur * 0.68
                elif mode == "crop":
                    wrong_speaker_dur += dur
                    weighted_area += dur * 0.0
                else:
                    weighted_area += dur * 0.316

    return {
        "wrong_speaker_closeup_ratio": round(wrong_speaker_dur / max(1e-6, total_dur), 4),
        "active_speaker_closeup_coverage": round(active_speaker_closeup_dur / max(1e-6, active_speaker_total_dur), 4),
        "effective_subject_area_ratio": round(weighted_area / max(1e-6, total_dur), 4),
        "unnecessary_cut_count": int(unnecessary_cuts),
        "native_info_retention_rate": round(protected_retained_dur / max(1e-6, protected_total_dur), 4),
        "human_publish_readiness": None,  # structured blind-review slot: null | "publish" | "reject"
    }


def run_harness() -> dict[str, Any]:
    try:
        sha = subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], cwd=REPO_ROOT, text=True).strip()
    except Exception:
        sha = "unknown"

    rows = []
    base_pairs: list[tuple[dict[str, Any], dict[str, Any]]] = []
    v2_pairs: list[tuple[dict[str, Any], dict[str, Any]]] = []

    for spec in _scenarios():
        base_out = _run_legacy_31bca1929(spec["id"])
        v2_out = _run_v2(spec["draft"], spec["scans"], spec["cues"])
        base_pairs.append((spec, base_out))
        v2_pairs.append((spec, v2_out))

        b_vis_ok, b_vis_detail = spec["visual_check"](base_out)
        b_con_ok, b_con_detail = spec["contract_check"](base_out)
        v_vis_ok, v_vis_detail = spec["visual_check"](v2_out)
        v_con_ok, v_con_detail = spec["contract_check"](v2_out)

        rows.append({
            "id": spec["id"],
            "title": spec["title"],
            "baseline_31bca1929_visual_pass": bool(b_vis_ok),
            "baseline_31bca1929_contract_pass": bool(b_con_ok),
            "baseline_31bca1929_pass": bool(b_vis_ok and b_con_ok),
            "baseline_detail": f"vis:{b_vis_detail} | con:{b_con_detail}",
            "v2_visual_pass": bool(v_vis_ok),
            "v2_contract_pass": bool(v_con_ok),
            "v2_pass": bool(v_vis_ok and v_con_ok),
            "v2_detail": f"vis:{v_vis_detail} | con:{v_con_detail}",
            "human_publish_readiness": None,
        })

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "commit": sha,
        "baseline_commit": "31bca1929",
        "total": len(rows),
        "baseline_31bca1929_visual_passed": sum(1 for r in rows if r["baseline_31bca1929_visual_pass"]),
        "baseline_31bca1929_contract_passed": sum(1 for r in rows if r["baseline_31bca1929_contract_pass"]),
        "baseline_31bca1929_passed": sum(1 for r in rows if r["baseline_31bca1929_pass"]),
        "v2_visual_passed": sum(1 for r in rows if r["v2_visual_pass"]),
        "v2_contract_passed": sum(1 for r in rows if r["v2_contract_pass"]),
        "v2_passed": sum(1 for r in rows if r["v2_pass"]),
        "baseline_metrics": _compute_metrics(base_pairs),
        "v2_metrics": _compute_metrics(v2_pairs),
        "cases": rows,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Offline Clip Quality Evaluation Harness")
    parser.add_argument("--json", dest="json_path", help="Optional path to write JSON report")
    args = parser.parse_args()

    report = run_harness()
    print(f"Clip Quality Eval Harness (commit={report['commit']} vs frozen baseline={report['baseline_commit']})")
    print(f"{'Case':<34} | {'Base Vis/Con':<14} | {'v2 Vis/Con':<14} | {'v2 Detail'}")
    print("-" * 100)
    for row in report["cases"]:
        b = f"{'P' if row['baseline_31bca1929_visual_pass'] else 'F'}/{'P' if row['baseline_31bca1929_contract_pass'] else 'F'}"
        v = f"{'P' if row['v2_visual_pass'] else 'F'}/{'P' if row['v2_contract_pass'] else 'F'}"
        print(f"{row['id']:<34} | {b:<14} | {v:<14} | {row['v2_detail']}")
    print("-" * 100)
    print(
        f"Summary: baseline visual={report['baseline_31bca1929_visual_passed']}/{report['total']} "
        f"(contract={report['baseline_31bca1929_contract_passed']}/{report['total']}) -> "
        f"v2 visual={report['v2_visual_passed']}/{report['total']} "
        f"(contract={report['v2_contract_passed']}/{report['total']})"
    )
    print("\nProduct Metrics (Baseline 31bca1929 -> v1.8.2 ShotLocal):")
    bm, vm = report["baseline_metrics"], report["v2_metrics"]
    for key in (
        "wrong_speaker_closeup_ratio",
        "active_speaker_closeup_coverage",
        "effective_subject_area_ratio",
        "unnecessary_cut_count",
        "native_info_retention_rate",
        "human_publish_readiness",
    ):
        print(f"  {key:<34}: {bm[key]} -> {vm[key]}")

    if args.json_path:
        out = Path(args.json_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0 if (report["v2_visual_passed"] == report["total"] and report["v2_contract_passed"] == report["total"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
