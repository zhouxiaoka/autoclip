"""Subprocess-isolated speaker scanning, trajectory export, and auto-framing orchestration."""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from backend.services.studio.framing_parts.detection import (
    frame_shot,
    sample_offsets,
    split_shots,
)
from backend.services.studio.framing_parts.geometry import merge_points, window_fraction
from backend.services.studio.framing_parts.shot_state import ShotFramingState, classify_shot_state
from backend.services.studio.framing_parts.speaker_tracking import (
    _dominant_talker,
    bind_speakers,
    frame_observed,
)
from backend.services.studio.models import Draft


def _framing():
    from backend.services.studio import framing

    return framing


def _run_worker_subprocess(cmd: list[str], *, timeout: float, env: dict[str, str]):
    from backend.core import project_cancellation

    if project_cancellation._current.get():
        return project_cancellation.run(cmd, capture_output=True, timeout=timeout, check=False, env=env)
    return _framing().subprocess.run(cmd, capture_output=True, timeout=timeout, check=False, env=env)


def _scan_speakers_in_process(
    video: Path,
    scenes,
    *,
    scratch_dir: Path | None = None,
) -> list[dict[str, Any]]:
    """Run cut detection and YuNet face sampling in the current process."""
    f = _framing()
    if not f.is_installed():
        raise RuntimeError("人物识别组件未安装")

    def _run_in(folder: Path) -> list[dict[str, Any]]:
        scans = []
        for scene in scenes:
            length = scene.end - scene.start
            shots = []
            faces = grabbed = 0
            for index, (shot_start, shot_end) in enumerate(split_shots(length, f.detect_cuts(video, scene.start, length))):
                samples: list[dict[str, Any]] = []
                offsets = sample_offsets(shot_start, shot_end)
                grabbed_shot = f._grab_shot(
                    video, scene.start + shot_start, scene.start + shot_end,
                    [scene.start + at for at in offsets], folder, f"{scene.id}-{index}",
                )
                for at, (_abs, pair) in zip(offsets, grabbed_shot):
                    if not pair:
                        continue
                    grabbed += 1
                    observed = f._observe_pair(pair)
                    if observed is None:
                        continue
                    if observed["frontal"] or observed["turned"] or observed.get("wide"):
                        faces += 1
                    samples.append({
                        "offset": at - shot_start,
                        "t": scene.start + at,
                        "frontal": observed["frontal"],
                        "turned": observed["turned"],
                        "wide": observed.get("wide") or [],
                        "regions": observed.get("regions", []),
                    })
                shots.append((shot_start, shot_end, samples))
            scans.append({"shots": shots, "faces": faces, "samples": grabbed})
        return scans

    if scratch_dir is not None:
        scratch_dir.mkdir(parents=True, exist_ok=True)
        return _run_in(scratch_dir)
    with tempfile.TemporaryDirectory(prefix="ac-framing-") as temp:
        return _run_in(Path(temp))


def _scan_speakers_subprocess(video: Path, scenes) -> list[dict[str, Any]]:
    """Execute ``_scan_speakers_in_process`` inside a short-lived isolated worker subprocess."""
    import json

    from backend.core.project_cancellation import (
        JobStopped,
        ProjectDeleted,
        ServiceRestarted,
    )

    f = _framing()
    if not f.is_installed():
        raise RuntimeError("人物识别组件未安装")
    scene_list = list(scenes)
    total_sec = sum(max(0.0, float(s.end) - float(s.start)) for s in scene_list)
    timeout_sec = max(180.0, total_sec * 5.0 + 90.0)
    payload = {
        "video": str(video),
        "scenes": [s.model_dump() if hasattr(s, "model_dump") else dict(s) for s in scene_list],
    }
    env = {
        **os.environ,
        "PYTHONUTF8": "1",
        "PYTHONIOENCODING": "utf-8",
        "PYTHONFAULTHANDLER": "1",
        "OPENCV_LOG_LEVEL": "ERROR",
        "AUTOCLIP_FRAMING_IN_PROCESS": "1",
    }
    with tempfile.TemporaryDirectory(prefix="ac-framing-worker-", ignore_cleanup_errors=True) as tmp_dir:
        scan_dir = Path(tmp_dir) / "scan"
        scan_dir.mkdir(parents=True, exist_ok=True)
        payload["scratch_dir"] = str(scan_dir)
        in_path = Path(tmp_dir) / "input.json"
        out_path = Path(tmp_dir) / "output.json"
        in_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        cmd = [sys.executable, str(f._FRAMING_WORKER_SCRIPT), "--input", str(in_path), "--output", str(out_path)]
        try:
            completed = f._run_worker_subprocess(cmd, timeout=timeout_sec, env=env)
        except (JobStopped, ProjectDeleted, ServiceRestarted):
            raise
        except subprocess.TimeoutExpired:
            from backend.core.failure_codes import UserFacingError

            raise UserFacingError(
                "人物画面扫描超时，已自动中止；请缩短片段时长或改用居中/全画面构图后重试",
                code="timeout",
            ) from None
        if completed.returncode != 0 or not out_path.is_file():
            raise RuntimeError(f"人物取景子进程异常退出（exit={completed.returncode}）")
        raw_scans = json.loads(out_path.read_text(encoding="utf-8"))
    restored: list[dict[str, Any]] = []
    for scan in raw_scans:
        shots = [(float(shot[0]), float(shot[1]), shot[2]) for shot in (scan.get("shots") or [])]
        restored.append({"shots": shots, "faces": int(scan.get("faces") or 0), "samples": int(scan.get("samples") or 0)})
    return restored


def scan_speakers(video: Path, scenes) -> list[dict[str, Any]]:
    """Shots and sampled faces per scene: the expensive part, independent of the output window.

    Runs in a short-lived isolated subprocess by default so native OpenCV/ONNX crashes
    or OOM cannot terminate the main backend. Falls back to in-process execution inside
    the worker itself (``AUTOCLIP_FRAMING_IN_PROCESS=1``) or when unit tests patch
    internal detection helpers directly.
    """
    f = _framing()
    in_process_requested = (
        os.getenv("AUTOCLIP_FRAMING_IN_PROCESS") == "1"
        or f.detect_cuts is not f._DETECT_CUTS_ORIG
        or f._grab_shot is not f._GRAB_SHOT_ORIG
        or f._observe_pair is not f._OBSERVE_PAIR_ORIG
    )
    if in_process_requested:
        return _scan_speakers_in_process(video, scenes)
    return _scan_speakers_subprocess(video, scenes)


def export_framing_track(
    draft: Draft,
    source_w: int,
    source_h: int,
    *,
    window: tuple[int, int] | None = None,
    scenes_override: list[dict[str, Any]] | None = None,
    fps: float = 10.0,
    out_path: Path | None = None,
) -> list[dict[str, Any]]:
    """Export per-frame crop/fit box trajectory `[{t, x, y, w, h, src_w, src_h, layout, speaker_id}]`."""
    import json

    src_w, src_h = max(1, int(source_w)), max(1, int(source_h))
    out_w, out_h = window or {"portrait": (1080, 1920), "landscape": (1920, 1080)}.get(draft.aspect, (src_w, src_h))
    frac = window_fraction(src_w, src_h, out_w, out_h)
    crop_h = src_h
    crop_w = min(src_w, max(1, int(round(src_w * frac))))
    max_x = max(0, src_w - crop_w)
    step = 1.0 / max(1.0, float(fps))
    override_by_id = {str(s.get("id")): s for s in (scenes_override or []) if isinstance(s, dict)}

    points: list[dict[str, Any]] = []
    t_offset = 0.0
    for sc in draft.scenes:
        sc_dur = max(0.0, float(sc.end) - float(sc.start))
        ov = override_by_id.get(str(sc.id))
        raw_track = ov.get("crop_track") if (ov and ov.get("crop_track")) else (sc.crop_track or [])
        track: list[dict[str, Any]] = []
        for pt in raw_track:
            if isinstance(pt, dict):
                track.append(pt)
            else:
                track.append({
                    "start": float(pt.start),
                    "crop_x": float(pt.crop_x),
                    "mode": str(getattr(pt, "mode", "crop") or "crop"),
                    "ease": float(getattr(pt, "ease", 0.0) or 0.0),
                })
        track.sort(key=lambda p: float(p.get("start", 0.0)))
        fallback_cx = float(
            (ov.get("crop_x") if ov and ov.get("crop_x") is not None else None)
            if (ov and ov.get("crop_x") is not None)
            else (getattr(sc, "crop_x", 0.5) if getattr(sc, "crop_x", None) is not None else 0.5)
        )
        n_steps = max(1, int(round(sc_dur / step)) + 1)
        for i in range(n_steps):
            rel_t = min(sc_dur, round(i * step, 3))
            abs_t = round(t_offset + rel_t, 3)
            if draft.layout == "fit":
                mode, cx_frac, spk_id = "fit", 0.5, None
            elif not track:
                mode, cx_frac, spk_id = "crop", fallback_cx, None
            else:
                cur_idx = 0
                for j, pt in enumerate(track):
                    if float(pt.get("start", 0.0)) <= rel_t + 1e-6:
                        cur_idx = j
                    else:
                        break
                cur = track[cur_idx]
                mode = str(cur.get("mode") or "crop")
                cx_frac = float(cur.get("crop_x", 0.5))
                ease = float(cur.get("ease") or 0.0)
                if cur_idx > 0 and ease > 0.0 and mode == "crop":
                    prev = track[cur_idx - 1]
                    if str(prev.get("mode") or "crop") == "crop":
                        dt = rel_t - float(cur.get("start", 0.0))
                        if 0.0 <= dt < ease:
                            u = dt / ease
                            su = u * u * (3.0 - 2.0 * u)
                            prev_cx = float(prev.get("crop_x", 0.5))
                            cx_frac = prev_cx + (cx_frac - prev_cx) * su
                spk_id = f"scene_{sc.id}_k{cur_idx}"
            cx_frac = max(0.0, min(1.0, cx_frac))
            if mode == "fit":
                x, y, w, h = 0, 0, src_w, src_h
            else:
                x = int(round(max_x * cx_frac))
                y, w, h = 0, crop_w, crop_h
            points.append({
                "t": abs_t,
                "x": x,
                "y": y,
                "w": w,
                "h": h,
                "src_w": src_w,
                "src_h": src_h,
                "layout": mode,
                "speaker_id": spk_id,
            })
        t_offset += sc_dur

    if out_path is not None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(points, ensure_ascii=False, indent=2), encoding="utf-8")
    return points


def _face_bands(track, shots, fraction):
    """Keep a single conservative vertical envelope per crop, even after merging pans."""
    from bisect import bisect_right

    from .evidence import protected_edges

    regions = [[] for _ in track]
    starts = [point["start"] for point in track]
    for start, _, samples in shots:
        for sample in samples:
            if not isinstance(sample, dict) or "offset" not in sample:
                continue
            index = bisect_right(starts, round(start + sample["offset"], 2)) - 1
            if index < 0 or track[index]["mode"] != "crop":
                continue
            point = track[index]
            regions[index].append(sample.get("regions", []))
            left = (1 - fraction) * point["crop_x"]
            for face in [*sample.get("frontal", []), *sample.get("turned", [])]:
                if "top" not in face or "bottom" not in face or not left <= face["x"] <= left + fraction:
                    continue
                if not 0 <= round(face["top"], 4) < round(face["bottom"], 4) <= 1:
                    continue
                top, bottom = point.get("face_band", (1, 0))
                point["face_band"] = [round(min(top, face["top"]), 4), round(max(bottom, face["bottom"]), 4)]
    for point, observations in zip(track, regions):
        protected_edges(point, observations, fraction)


def _is_continuous_framing_cut(
    prev_samples: list[dict[str, Any]] | None,
    curr_samples: list[dict[str, Any]] | None,
    last_talker_x: float | None,
) -> bool:
    """True only when a cut boundary looks like a false split of the exact same camera framing.

    Requires identical visible face count and tight position + scale continuity across the
    cut boundary, plus alignment with the previous dominant talker. Any real camera cut
    (e.g. duo -> solo reaction cutaway, or angle/scale jump) returns False so stale
    position memory is cleared.
    """
    if last_talker_x is None or not prev_samples or not curr_samples:
        return False
    prev_last = prev_samples[-1]
    curr_first = curr_samples[0]
    if not isinstance(prev_last, dict) or not isinstance(curr_first, dict):
        return False
    prev_faces = sorted(
        list(prev_last.get("frontal") or []) + list(prev_last.get("turned") or []),
        key=lambda f: float(f.get("x", 0.5)),
    )
    curr_faces = sorted(
        list(curr_first.get("frontal") or []) + list(curr_first.get("turned") or []),
        key=lambda f: float(f.get("x", 0.5)),
    )
    if not prev_faces or len(prev_faces) != len(curr_faces):
        return False
    for pf, cf in zip(prev_faces, curr_faces):
        if abs(float(pf.get("x", 0.0)) - float(cf.get("x", 0.0))) > 0.04:
            return False
        pw, cw = float(pf.get("w", 0.0)), float(cf.get("w", 0.0))
        if abs(pw - cw) / max(pw, cw, 1e-4) > 0.15:
            return False
        if abs(float(pf.get("top", 0.0)) - float(cf.get("top", 0.0))) > 0.05:
            return False
        if abs(float(pf.get("bottom", 0.0)) - float(cf.get("bottom", 0.0))) > 0.05:
            return False
    return any(abs(float(cf.get("x", 0.0)) - last_talker_x) <= 0.05 for cf in curr_faces)


def auto_frame(video: Path, draft: Draft, source_w: int, source_h: int, *, window: tuple[int, int] | None = None,
               scans: list[dict[str, Any]] | None = None, cues=None,
               track_out_path: Path | None = None) -> dict[str, Any]:
    """Shot-aligned crop tracks per scene.

    Scenes get a track only when somebody is visible somewhere in the draft; a clip with no
    people at all (gameplay, screen recording) keeps the layout the user chose untouched.
    `window` overrides the output size, e.g. the 4:3 window of the interview template.
    `scans` reuses a `scan_speakers` pass, so several windows cost one detection.
    `cues` are speaker-labelled transcript rows (`start`, `end`, `speaker`); without them the
    window follows the mouth that is moving, and holds that person across shots when one
    talker dominates. A group that does not fit the window is still shown whole.
    Tuple samples from an older scan keep the previous centre-only path.
    `track_out_path`, when given, also writes per-frame pixel trajectories to JSON.
    """
    f = _framing()
    if scans is None:
        scans = f.scan_speakers(video, draft.scenes)
    out_w, out_h = window or {"portrait": (1080, 1920), "landscape": (1920, 1080)}.get(draft.aspect, (source_w, source_h))
    fraction = window_fraction(source_w, source_h, out_w, out_h)
    cue_rows = cues or []
    scenes = []
    for scene, scan in zip(draft.scenes, scans):
        # Hard constraint: user manual framing is authoritative and must never be overwritten.
        is_manual = (
            getattr(scene, "framing_source", None) == "manual"
            or (bool(getattr(scene, "framing_adjusted", False)) and (scene.crop_x is not None or bool(scene.crop_track)))
        )
        if is_manual:
            manual_track = []
            for pt in (scene.crop_track or []):
                raw = pt.model_dump(exclude_none=True) if hasattr(pt, "model_dump") else dict(pt)
                if raw.get("ease") == 0:
                    raw.pop("ease", None)
                manual_track.append(raw)
            manual_x = scene.crop_x if scene.crop_x is not None else (manual_track[0]["crop_x"] if manual_track else 0.5)
            scenes.append({
                "id": scene.id,
                "crop_x": manual_x,
                "crop_track": manual_track or [{"start": 0.0, "crop_x": manual_x, "mode": "crop"}],
                "faces": scan["faces"],
                "samples": scan["samples"],
                "shots": len(scan["shots"]),
                "fit_shots": sum(p.get("mode") == "fit" for p in manual_track),
                "switches": max(0, len(manual_track) - 1),
                "framing_source": "manual",
                "shot_states": [],
            })
            continue

        points: list[dict[str, Any]] = []
        shot_states: list[dict[str, Any]] = []
        last_talker_x: float | None = None
        last_turned_talker_x: float | None = None
        prev_samples: list[dict[str, Any]] | None = None
        had_prior_speaking_shot = False
        for shot_start, shot_end, samples in scan["shots"]:
            if samples and isinstance(samples[0], dict):
                continuous_false_cut = _is_continuous_framing_cut(prev_samples, samples, last_talker_x)
                if not continuous_false_cut:
                    # Clear position memory across real camera cuts so a silent listener
                    # sitting on the same side as the previous shot's speaker never inherits crop.
                    last_talker_x = None

                # Re-bind speaker screen positions and dominant talker strictly per continuous shot
                # so camera-angle cuts never carry stale left/right coordinates across shots.
                shot_binding = bind_speakers(samples, cue_rows)
                shot_dominant = None if shot_binding else _dominant_talker(samples, fraction)
                state = classify_shot_state(
                    samples,
                    shot_start,
                    shot_end,
                    fraction,
                    cues=cue_rows,
                    binding=shot_binding,
                    dominant=shot_dominant,
                )
                shot_states.append(state.to_dict())

                max_turned_motion = max(
                    (float(f.get("motion", 0.0)) for s in samples for f in (s.get("turned") or [])),
                    default=0.0,
                )
                is_turned_profile_closeup = (
                    not any(s.get("frontal") for s in samples)
                    and max_turned_motion >= 0.5
                )

                effective_dominant = shot_dominant
                if shot_dominant is not None:
                    last_talker_x = shot_dominant
                    if any(
                        abs(float(f.get("x", 0.0)) - shot_dominant) <= 0.18
                        for s in samples
                        for f in (s.get("turned") or [])
                    ):
                        last_turned_talker_x = shot_dominant
                elif continuous_false_cut and not shot_binding and state.narrative_role == "reaction":
                    # Same-camera false cut during a brief speaker pause: retain continuity.
                    effective_dominant = last_talker_x
                elif is_turned_profile_closeup and last_turned_talker_x is not None and not shot_binding:
                    # Side-profile close-up of a previously talking profile speaker (low lip motion).
                    effective_dominant = last_turned_talker_x

                is_unverified_reaction = (
                    state.narrative_role == "reaction"
                    and state.speaker_confidence in ("low", "unknown")
                    and (state.active_speaker is not None or had_prior_speaking_shot)
                    and not continuous_false_cut
                    and not is_turned_profile_closeup
                )
                if (
                    is_unverified_reaction
                    or (state.narrative_role == "demo" and state.primary_subject in ("text", "chart"))
                ):
                    points.append({"start": round(shot_start, 2), "crop_x": 0.5, "mode": "fit"})
                else:
                    points += frame_observed(
                        samples,
                        shot_start,
                        shot_end - shot_start,
                        fraction,
                        cue_rows,
                        shot_binding,
                        effective_dominant,
                    )
                if state.narrative_role == "speaking" and state.speaker_confidence in ("high", "medium"):
                    had_prior_speaking_shot = True
                prev_samples = samples
            else:
                last_talker_x = None
                prev_samples = None
                points += frame_shot(samples, shot_start, shot_end - shot_start, fraction)
        track = merge_points(points)
        if out_w < out_h and source_w > source_h:
            _face_bands(track, scan["shots"], fraction)
        scenes.append({
            "id": scene.id,
            "crop_x": track[0]["crop_x"],
            "crop_track": track,
            "faces": scan["faces"],
            "samples": scan["samples"],
            "shots": len(scan["shots"]),
            "fit_shots": sum(p["mode"] == "fit" for p in track),
            "switches": len(track) - 1,
            "shot_states": shot_states,
        })
    if not any(s["faces"] for s in scenes):
        for s in scenes:
            if s.get("framing_source") == "manual":
                continue
            s.update(crop_x=None, crop_track=None, fit_shots=0, switches=0)
    result: dict[str, Any] = {"scenes": scenes, "window_fraction": round(fraction, 3)}
    if track_out_path is not None:
        pts = export_framing_track(
            draft, source_w, source_h, window=window, scenes_override=scenes, fps=10.0, out_path=track_out_path,
        )
        result["framing_track_path"] = str(track_out_path)
        result["framing_track_points"] = len(pts)
    return result
