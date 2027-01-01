"""Single-core ShotFramingSolver & 5-dimension ShotFramingState (v1.8.2 P0).

Replaces ad-hoc cross-shot state accumulation with a clean per-shot decision kernel:
  1. Unified ProtectedRegion adapter accepting both `[x1, y1, x2, y2]` detector lists
     and `dict` regions with spatial clustering + multi-frame persistence filtering.
  2. Orthogonal 5-dimension ShotFramingState (`person_count`, `shot_scale`,
     `narrative_role`, `speaker_confidence`, `protected_regions`).
  3. Safety-first `fit` vs `crop` decision kernel with ZERO cross-cut position memory
     leakage across real camera cuts and instant `ease=0.0` cuts on shot boundaries.
"""
from __future__ import annotations

import statistics
from dataclasses import dataclass
from typing import Any, Literal

from backend.services.studio.framing_parts.detection import MOTION_THRESHOLD
from backend.services.studio.framing_parts.speaker_tracking import (
    CLUSTER_RADIUS,
    _dominant_talker,
    _is_extreme_closeup,
    _unique_talker,
    bind_speakers,
    frame_observed,
    speaker_at,
)

PersonCount = Literal["none", "solo", "duo", "group"]
ShotScale = Literal["wide", "medium", "closeup", "ecu"]
NarrativeRole = Literal["speaking", "reaction", "demo_slide", "establishing"]
SpeakerConfidence = Literal["high", "medium", "low", "unknown"]

_WIDE_FACE_MAX_W = 0.065
_CLOSEUP_FACE_MIN_W = 0.14


@dataclass(frozen=True)
class ShotFramingState:
    """Orthogonal 5-dimension shot representation shared across framing & downstream packaging."""

    person_count: PersonCount
    shot_scale: ShotScale
    narrative_role: NarrativeRole
    speaker_confidence: SpeakerConfidence
    shot_start: float
    shot_end: float
    active_speaker: str | None = None
    protected_regions: tuple[dict[str, Any], ...] = ()
    subject_union: dict[str, float] | None = None

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "person_count": self.person_count,
            "shot_scale": self.shot_scale,
            "narrative_role": self.narrative_role,
            "speaker_confidence": self.speaker_confidence,
            "shot_start": round(float(self.shot_start), 3),
            "shot_end": round(float(self.shot_end), 3),
            "active_speaker": self.active_speaker,
            "protected_regions": [dict(r) for r in self.protected_regions],
        }
        if self.subject_union is not None:
            out["subject_union"] = dict(self.subject_union)
        return out


def _infer_box_kind(left: float, top: float, right: float, bottom: float) -> str:
    w = right - left
    h = bottom - top
    cx = (left + right) * 0.5
    if w >= 0.35 and h >= 0.16:
        return "slide_or_demo"
    if top >= 0.72 and w >= 0.28 and h <= 0.14 and abs(cx - 0.5) <= 0.18:
        return "burned_caption"
    if (top >= 0.66 and h <= 0.16) or bottom <= 0.22:
        return "nameplate_lower_third"
    # Tiny edge-anchored channel logo / podcast watermark is not a full slide/demo.
    if w <= 0.18 and h <= 0.10 and (left <= 0.08 or right >= 0.92):
        return "nameplate_lower_third"
    return "slide_or_demo"


def normalize_region_box(reg: Any) -> tuple[str, tuple[float, float, float, float]] | None:
    """Unified adapter accepting both `evidence.text_regions` `[x1, y1, x2, y2]` lists/tuples and dicts."""
    if isinstance(reg, dict):
        try:
            left = max(0.0, min(1.0, float(reg.get("left", reg.get("x", 0.0)))))
            top = max(0.0, min(1.0, float(reg.get("top", reg.get("y", 0.0)))))
            right = max(left, min(1.0, float(reg.get("right", left + float(reg.get("w", 0.0))))))
            bottom = max(top, min(1.0, float(reg.get("bottom", top + float(reg.get("h", 0.0))))))
        except (TypeError, ValueError):
            return None
        if right - left <= 1e-4 or bottom - top <= 1e-4:
            return None
        raw_kind = str(reg.get("kind") or "").strip().lower()
        kind = raw_kind or _infer_box_kind(left, top, right, bottom)
        return kind, (left, top, right, bottom)
    if isinstance(reg, (list, tuple)) and len(reg) >= 4:
        try:
            left = max(0.0, min(1.0, float(reg[0])))
            top = max(0.0, min(1.0, float(reg[1])))
            right = max(left, min(1.0, float(reg[2])))
            bottom = max(top, min(1.0, float(reg[3])))
        except (TypeError, ValueError):
            return None
        if right - left <= 1e-4 or bottom - top <= 1e-4:
            return None
        return _infer_box_kind(left, top, right, bottom), (left, top, right, bottom)
    return None


def _boxes_spatially_close(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> bool:
    """True when two boxes overlap or sit in the same tight local neighborhood (never merges distant regions)."""
    ix1, iy1 = max(a[0], b[0]), max(a[1], b[1])
    ix2, iy2 = min(a[2], b[2]), min(a[3], b[3])
    inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
    if inter > 0.0:
        area_a = max(1e-6, (a[2] - a[0]) * (a[3] - a[1]))
        area_b = max(1e-6, (b[2] - b[0]) * (b[3] - b[1]))
        iou = inter / max(1e-6, area_a + area_b - inter)
        if iou >= 0.15 or inter / min(area_a, area_b) >= 0.35:
            return True
    pad_x, pad_y = 0.04, 0.03
    if (
        a[0] - pad_x <= b[2]
        and b[0] - pad_x <= a[2]
        and a[1] - pad_y <= b[3]
        and b[1] - pad_y <= a[3]
    ):
        acx, acy = (a[0] + a[2]) * 0.5, (a[1] + a[3]) * 0.5
        bcx, bcy = (b[0] + b[2]) * 0.5, (b[1] + b[3]) * 0.5
        max_dx = max(0.08, 0.5 * max(a[2] - a[0], b[2] - b[0]))
        max_dy = max(0.06, 0.5 * max(a[3] - a[1], b[3] - b[1]))
        if abs(acx - bcx) <= max_dx and abs(acy - bcy) <= max_dy:
            return True
    return False


def normalize_protected_regions(samples: list[dict[str, Any]]) -> tuple[dict[str, Any], ...]:
    """Spatially cluster and multi-frame-filter protected regions across a continuous shot."""
    n_samples = len(samples)
    if n_samples == 0:
        return ()

    clusters: list[dict[str, Any]] = []
    for frame_idx, sample in enumerate(samples):
        for reg in sample.get("regions") or []:
            parsed = normalize_region_box(reg)
            if parsed is None:
                continue
            kind, box = parsed
            matched = None
            for cluster in clusters:
                if cluster["kind"] == kind and _boxes_spatially_close(cluster["anchor"], box):
                    matched = cluster
                    break
            if matched is None:
                clusters.append({"kind": kind, "boxes": [box], "frames": {frame_idx}, "anchor": box})
            else:
                matched["boxes"].append(box)
                matched["frames"].add(frame_idx)
                bs = matched["boxes"]
                matched["anchor"] = (
                    float(statistics.median(b[0] for b in bs)),
                    float(statistics.median(b[1] for b in bs)),
                    float(statistics.median(b[2] for b in bs)),
                    float(statistics.median(b[3] for b in bs)),
                )

    min_frames = 1 if n_samples < 2 else max(2, round(n_samples * 0.25))
    out: list[dict[str, Any]] = []
    for cluster in clusters:
        if len(cluster["frames"]) < min_frames:
            continue
        bs = cluster["boxes"]
        left = round(float(statistics.median(b[0] for b in bs)), 4)
        top = round(float(statistics.median(b[1] for b in bs)), 4)
        right = round(float(statistics.median(b[2] for b in bs)), 4)
        bottom = round(float(statistics.median(b[3] for b in bs)), 4)
        if right <= left or bottom <= top:
            continue
        out.append({
            "kind": cluster["kind"],
            "x": left,
            "y": top,
            "w": round(right - left, 4),
            "h": round(bottom - top, 4),
            "left": left,
            "top": top,
            "right": right,
            "bottom": bottom,
        })
    out.sort(key=lambda r: (r["kind"], r["top"], r["left"]))
    return tuple(out)


def _is_corner_pip_demo(
    samples: list[dict[str, Any]],
    regions: tuple[dict[str, Any], ...],
) -> bool:
    """True when a single small face sits in a corner PiP bubble over a screen/UI demo.

    Preserves normal solo interviews/keynotes where the speaker is centered/upper-frame
    or fills a normal medium/closeup proportion; triggers only when a small face sits
    pinned near a left/right corner (bottom or top) alongside screen/UI structure.
    """
    pip_votes = 0
    face_frames = 0
    region_frames = 0
    face_ws: list[float] = []
    face_bots: list[float] = []
    for sample in samples:
        if sample.get("regions"):
            region_frames += 1
        visible = list(sample.get("frontal") or []) + list(sample.get("turned") or [])
        if len(visible) != 1:
            continue
        face_frames += 1
        f = visible[0]
        cx = float(f.get("x", 0.5))
        w = float(f.get("w", 0.0))
        top = float(f.get("top", 0.0))
        bottom = float(f.get("bottom", 0.0))
        cy = 0.5 * (top + bottom)
        face_ws.append(w)
        face_bots.append(bottom)
        in_side_margin = cx <= 0.28 or cx >= 0.72
        in_bottom_corner = cy >= 0.58 or bottom >= 0.76
        in_top_corner = cy <= 0.25 and top <= 0.15
        is_small_pip = w <= 0.13 and (bottom - top) <= 0.26
        if in_side_margin and (in_bottom_corner or in_top_corner) and is_small_pip:
            pip_votes += 1
    if face_frames == 0 or pip_votes * 2 < face_frames:
        return False
    has_screen_ui = bool(regions) or (region_frames * 3 >= max(1, len(samples)))
    if has_screen_ui:
        return True
    med_w = float(statistics.median(face_ws))
    med_bot = float(statistics.median(face_bots))
    return med_w <= 0.10 and med_bot >= 0.74


def classify_shot_state(
    samples: list[dict[str, Any]],
    shot_start: float,
    shot_end: float,
    fraction: float,
    *,
    cues: list[dict[str, Any]] | None = None,
) -> ShotFramingState:
    """Classify one continuous shot along all 5 orthogonal framing dimensions."""
    dict_samples = [s for s in (samples or []) if isinstance(s, dict)]
    regions = normalize_protected_regions(dict_samples)
    if not dict_samples:
        return ShotFramingState(
            person_count="none",
            shot_scale="wide",
            narrative_role="demo_slide" if regions else "establishing",
            speaker_confidence="unknown",
            shot_start=shot_start,
            shot_end=shot_end,
            active_speaker=None,
            protected_regions=regions,
        )

    counts: list[int] = []
    all_faces: list[dict[str, float]] = []
    union_faces: list[dict[str, float]] = []
    talking_xs: list[float] = []
    talking_samples = 0
    conflict_samples = 0
    ecu_votes = 0
    speaker_votes: dict[str, int] = {}

    for sample in dict_samples:
        frontals = list(sample.get("frontal") or [])
        turned = list(sample.get("turned") or [])
        wide = list(sample.get("wide") or [])
        people = frontals + turned + wide
        counts.append(len(people))
        visible = frontals + turned
        all_faces.extend(visible)
        union_faces.extend(people)

        if len(visible) == 1 and _is_extreme_closeup(visible[0], fraction):
            ecu_votes += 1

        moving = [f for f in visible if float(f.get("motion", 0.0)) >= MOTION_THRESHOLD]
        if moving:
            talking_samples += 1
            chosen_x = _unique_talker(visible, fraction)
            if chosen_x is not None:
                talking_xs.append(chosen_x)
            elif len(moving) >= 2:
                conflict_samples += 1

        if cues:
            spk = speaker_at(cues, float(sample.get("t", 0.0)))
            if spk:
                speaker_votes[spk] = speaker_votes.get(spk, 0) + 1

    # 1. person_count
    med_count = int(round(statistics.median(counts))) if counts else 0
    if med_count <= 0:
        person_count: PersonCount = "none"
    elif med_count == 1:
        person_count = "solo"
    elif med_count == 2:
        person_count = "duo"
    else:
        person_count = "group"

    # 2. shot_scale
    if ecu_votes > 0 and ecu_votes * 2 >= len(dict_samples):
        shot_scale: ShotScale = "ecu"
    elif all_faces:
        med_w = float(statistics.median(float(f.get("w", 0.0)) for f in all_faces))
        if med_w >= _CLOSEUP_FACE_MIN_W:
            shot_scale = "closeup"
        elif med_w >= _WIDE_FACE_MAX_W:
            shot_scale = "medium"
        else:
            shot_scale = "wide"
    else:
        shot_scale = "wide"

    # 3. active_speaker
    active_speaker: str | None = None
    if speaker_votes:
        active_speaker = max(speaker_votes.items(), key=lambda item: item[1])[0]

    # 4. speaker_confidence & narrative_role
    n = len(dict_samples)
    talking_ratio = talking_samples / max(1, n)
    cluster_stability = 0.0
    if talking_xs:
        med_x = float(statistics.median(talking_xs))
        near_n = sum(1 for x in talking_xs if abs(x - med_x) <= CLUSTER_RADIUS)
        cluster_stability = near_n / len(talking_xs)

    if person_count == "none":
        narrative_role: NarrativeRole = "demo_slide" if regions else "establishing"
        speaker_confidence: SpeakerConfidence = "unknown"
    elif person_count == "solo" and _is_corner_pip_demo(dict_samples, regions):
        narrative_role = "demo_slide"
        speaker_confidence = "low"
    elif talking_samples == 0:
        if person_count == "solo" and active_speaker is not None:
            narrative_role = "reaction"
            speaker_confidence = "low"
        elif person_count == "group" or shot_scale == "wide":
            narrative_role = "establishing"
            speaker_confidence = "unknown"
        else:
            narrative_role = "reaction"
            speaker_confidence = "unknown"
    elif conflict_samples > 0 and conflict_samples >= len(talking_xs):
        narrative_role = "speaking"
        speaker_confidence = "low"
    elif len(talking_xs) >= 3 and talking_ratio >= 0.4 and cluster_stability >= 0.7:
        narrative_role = "speaking"
        speaker_confidence = "high"
    elif len(talking_xs) >= 1:
        narrative_role = "speaking"
        speaker_confidence = "medium"
    else:
        narrative_role = "speaking"
        speaker_confidence = "low"

    subject_union: dict[str, float] | None = None
    if union_faces:
        lefts = [max(0.0, float(f.get("x", 0.5)) - float(f.get("w", 0.0)) / 2.0) for f in union_faces]
        rights = [min(1.0, float(f.get("x", 0.5)) + float(f.get("w", 0.0)) / 2.0) for f in union_faces]
        tops = [
            max(0.0, float(f["top"]))
            if f.get("top") is not None
            else max(0.0, float(f.get("y", 0.5)) - float(f.get("h", 0.0)) / 2.0)
            for f in union_faces
        ]
        bottoms = [
            min(1.0, float(f["bottom"]))
            if f.get("bottom") is not None
            else min(1.0, float(f.get("y", 0.5)) + float(f.get("h", 0.0)) / 2.0)
            for f in union_faces
        ]
        u_l, u_r = min(lefts), max(rights)
        u_t, u_b = min(tops), max(bottoms)
        if u_b <= u_t:
            u_t, u_b = 0.0, 1.0
        if u_r > u_l:
            subject_union = {
                "left": round(u_l, 4),
                "top": round(u_t, 4),
                "right": round(u_r, 4),
                "bottom": round(u_b, 4),
            }

    return ShotFramingState(
        person_count=person_count,
        shot_scale=shot_scale,
        narrative_role=narrative_role,
        speaker_confidence=speaker_confidence,
        shot_start=shot_start,
        shot_end=shot_end,
        active_speaker=active_speaker,
        protected_regions=regions,
        subject_union=subject_union,
    )


def _is_continuous_false_cut(
    prev_samples: list[dict[str, Any]] | None,
    curr_samples: list[dict[str, Any]] | None,
    prev_dominant_x: float | None,
) -> bool:
    """True only when a cut boundary is a false split of the exact same camera framing."""
    if prev_dominant_x is None or not prev_samples or not curr_samples:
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
    return any(abs(float(cf.get("x", 0.0)) - prev_dominant_x) <= 0.05 for cf in curr_faces)


def _is_wide_split_duo(samples: list[dict[str, Any]], fraction: float) -> bool:
    """True when a wide duo shot has two small faces separated wider than the portrait crop window."""
    spans: list[float] = []
    for sample in samples:
        visible = list(sample.get("frontal") or []) + list(sample.get("turned") or [])
        if len(visible) >= 2:
            xs = [float(f.get("x", 0.5)) for f in visible]
            spans.append(max(xs) - min(xs))
    if not spans:
        return False
    return float(statistics.median(spans)) > fraction * 1.15


def solve_scene_shots(
    shots: list[tuple[float, float, list[Any]]],
    fraction: float,
    cues: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], bool]:
    """Single-core per-shot framing solver.

    Returns ``(points, shot_states, has_demo_slide)``:
      - Zero cross-cut position memory leakage across real camera cuts.
      - Instant ``ease=0.0`` hard cuts at shot boundaries (no cross-shot pan lag).
      - Safety-first ``fit`` for ECU, demo/slide, wide split duo, group, and unverified reactions.
      - High-coverage ``crop`` for solo close/medium speakers and tight active-speaker two-shots.
    """
    from backend.services.studio.framing_parts.detection import frame_shot

    points: list[dict[str, Any]] = []
    shot_states: list[dict[str, Any]] = []
    has_demo_slide = False

    prev_samples: list[dict[str, Any]] | None = None
    prev_dominant_x: float | None = None
    prev_turned_x: float | None = None
    had_confident_speaker = False

    for shot_start, shot_end, samples in shots:
        if not samples or not isinstance(samples[0], dict):
            prev_samples = None
            prev_dominant_x = None
            points += frame_shot(samples, shot_start, shot_end - shot_start, fraction)
            continue

        false_cut = _is_continuous_false_cut(prev_samples, samples, prev_dominant_x)
        if not false_cut:
            # Hard camera cut: immediately clear position memory.
            prev_dominant_x = None

        shot_binding = bind_speakers(samples, cues)
        shot_dominant = None if shot_binding else _dominant_talker(samples, fraction)
        state = classify_shot_state(samples, shot_start, shot_end, fraction, cues=cues)
        shot_states.append(state.to_dict())
        if state.narrative_role == "demo_slide":
            has_demo_slide = True

        max_turned_motion = max(
            (float(f.get("motion", 0.0)) for s in samples for f in (s.get("turned") or [])),
            default=0.0,
        )
        is_turned_profile_closeup = (
            not any(s.get("frontal") for s in samples)
            and max_turned_motion >= 0.5
        )

        # Determine shot-local dominant (only false-cut pauses or turned profile close-ups inherit).
        effective_dominant = shot_dominant
        if shot_dominant is not None:
            prev_dominant_x = shot_dominant
            if any(
                abs(float(f.get("x", 0.0)) - shot_dominant) <= CLUSTER_RADIUS
                for s in samples
                for f in (s.get("turned") or [])
            ):
                prev_turned_x = shot_dominant
        elif false_cut and not shot_binding and state.narrative_role == "reaction":
            effective_dominant = prev_dominant_x
        elif is_turned_profile_closeup and prev_turned_x is not None and not shot_binding:
            effective_dominant = prev_turned_x

        is_unverified_reaction = (
            state.narrative_role == "reaction"
            and state.speaker_confidence in ("low", "unknown")
            and (state.active_speaker is not None or had_confident_speaker)
            and not false_cut
            and not is_turned_profile_closeup
        )
        is_wide_duo_fit = (
            state.person_count == "duo"
            and state.shot_scale == "wide"
            and _is_wide_split_duo(samples, fraction)
        )
        must_fit = (
            state.shot_scale == "ecu"
            or state.narrative_role == "demo_slide"
            or state.person_count == "group"
            or is_wide_duo_fit
            or is_unverified_reaction
        )

        if must_fit:
            shot_pts = [{"start": round(shot_start, 2), "crop_x": 0.5, "mode": "fit"}]
        else:
            shot_pts = frame_observed(
                samples,
                shot_start,
                shot_end - shot_start,
                fraction,
                cues,
                shot_binding,
                effective_dominant,
            )
            # Enforce instant cut (ease=0.0) on shot boundary so we never pan across a hard cut.
            if shot_pts:
                shot_pts[0].pop("ease", None)

        points.extend(shot_pts)
        if state.narrative_role == "speaking" and state.speaker_confidence in ("high", "medium"):
            had_confident_speaker = True
        prev_samples = samples

    return points, shot_states, has_demo_slide


_DUO_WIDE_MIN_ZOOM = 1.12
_DUO_WIDE_MAX_ZOOM = 1.50
_DUO_WIDE_HORIZONTAL_MARGIN = 0.11
_DUO_WIDE_MIN_FACE_EDGE_MARGIN = 0.06
_DUO_WIDE_MIN_DURATION_RATIO = 0.40


def _is_top_corner_watermark(reg: dict[str, Any], rx: float, rr: float) -> bool:
    """Small top-left/top-right channel bug (e.g. network logo), not a lower-third or caption."""
    try:
        ry = float(reg.get("top", reg.get("y", 1.0)))
        rb = float(reg.get("bottom", ry + float(reg.get("h", 0.0))))
    except (TypeError, ValueError):
        return False
    width = rr - rx
    height = rb - ry
    return rb <= 0.15 and width <= 0.22 and height <= 0.08 and (rx <= 0.18 or rr >= 0.82)


def compute_safe_duo_wide_zoom(
    scene: Any,
    *,
    layout: str,
    w: int,
    h: int,
    src_w: int | None = None,
    src_h: int | None = None,
) -> dict[str, Any]:
    """Compute a conservative horizontal zoom for portrait `blur`/`fit` duo wide shots.

    Guardrails:
    - Portrait (`h > w`) and `layout in ('blur', 'fit')` only.
    - When source dimensions are known, caps zoom at `(h * src_w) / (w * src_h)` so the
      horizontally cropped foreground never exceeds the output canvas height (portrait 9:16
      sources stay strictly 1.0x with zero vertical clipping).
    - Strictly 1.0x when 0-face, `demo_slide` / `has_demo_slide`, or any non-face
      content `protected_regions` (lower-thirds, burned-in captions, slides) force full width.
    - Requires duo/group wide shots to cover >= 40% of the scene duration and expands
      the union of all detected faces by 11% frame width on both sides so both people,
      shoulders, and chairs stay 100% inside the frame.
    - Small top-corner channel watermarks are either kept whole or cleanly cropped past
      (never half-sliced).
    """
    default = {"zoom": 1.0, "center_x": 0.5, "applied": False, "note": ""}
    if h <= w or layout not in ("blur", "fit"):
        return default
    max_zoom = _DUO_WIDE_MAX_ZOOM
    if src_w and src_h and src_w > 0 and src_h > 0:
        max_zoom = min(_DUO_WIDE_MAX_ZOOM, (float(h) * float(src_w)) / (float(w) * float(src_h)))
        if max_zoom < _DUO_WIDE_MIN_ZOOM:
            return default
    if getattr(scene, "has_demo_slide", False):
        return default
    raw_states = getattr(scene, "shot_states", None)
    if not raw_states and isinstance(scene, dict):
        raw_states = scene.get("shot_states")
    states = [s for s in (raw_states or []) if isinstance(s, dict)]
    if not states:
        return default

    total_dur = 0.0
    duo_wide_dur = 0.0
    face_lefts: list[float] = []
    face_rights: list[float] = []
    protected_spans: list[tuple[float, float]] = []
    corner_watermarks: list[tuple[float, float]] = []

    for st in states:
        role = str(st.get("narrative_role") or "")
        pcount = str(st.get("person_count") or "none")
        scale = str(st.get("shot_scale") or "wide")
        # Never zoom scenes containing slides/demos/0-face shots (Case 09 & Case 16 guardrail).
        if role in ("demo_slide", "screen_recording", "ppt", "slide", "screen") or pcount == "none":
            return default
        dur = max(0.0, float(st.get("shot_end", 0.0) or 0.0) - float(st.get("shot_start", 0.0) or 0.0))
        total_dur += dur

        union = st.get("subject_union")
        if isinstance(union, dict):
            try:
                ul = float(union["left"])
                ur = float(union["right"])
                if 0.0 <= ul < ur <= 1.0:
                    face_lefts.append(ul)
                    face_rights.append(ur)
                    if pcount in ("duo", "group") and scale in ("wide", "medium"):
                        duo_wide_dur += dur
            except (KeyError, TypeError, ValueError):
                pass

        for reg in st.get("protected_regions") or ():
            if not isinstance(reg, dict):
                continue
            kind = str(reg.get("kind") or "")
            if kind == "face":
                continue
            try:
                rx = float(reg.get("left", reg.get("x", 0.0)))
                rr = float(reg.get("right", rx + float(reg.get("w", 0.0))))
                if 0.0 <= rx < rr <= 1.0:
                    if _is_top_corner_watermark(reg, rx, rr):
                        corner_watermarks.append((rx, rr))
                    else:
                        protected_spans.append((rx, rr))
            except (TypeError, ValueError):
                continue

    if total_dur <= 0 or (duo_wide_dur / total_dur) < _DUO_WIDE_MIN_DURATION_RATIO:
        return default
    if not face_lefts or not face_rights:
        return default

    min_face_l = min(face_lefts)
    max_face_r = max(face_rights)
    safe_left = max(0.0, min_face_l - _DUO_WIDE_HORIZONTAL_MARGIN)
    safe_right = min(1.0, max_face_r + _DUO_WIDE_HORIZONTAL_MARGIN)
    for rx, rr in protected_spans:
        safe_left = min(safe_left, rx)
        safe_right = max(safe_right, rr)

    # Avoid slicing a small top-corner channel watermark in half: cleanly crop past it if
    # there is still >= 6% margin to the nearest face and no protected region is clipped;
    # otherwise keep it whole.
    for rx, rr in corner_watermarks:
        if rx < safe_left < rr:
            cand = rr + 0.005
            if (
                cand <= min_face_l - _DUO_WIDE_MIN_FACE_EDGE_MARGIN
                and all(cand <= px for px, _pr in protected_spans)
                and not any(wx < cand < wr for wx, wr in corner_watermarks)
            ):
                safe_left = cand
            else:
                safe_left = min(safe_left, rx)
        if rx < safe_right < rr:
            cand = rx - 0.005
            if (
                cand >= max_face_r + _DUO_WIDE_MIN_FACE_EDGE_MARGIN
                and all(cand >= pr for _px, pr in protected_spans)
                and not any(wx < cand < wr for wx, wr in corner_watermarks)
            ):
                safe_right = cand
            else:
                safe_right = max(safe_right, rr)

    # Final safety pass: never violate any protected_span or slice any watermark.
    for px, pr in protected_spans:
        safe_left = min(safe_left, px)
        safe_right = max(safe_right, pr)
    for wx, wr in corner_watermarks:
        if wx < safe_left < wr:
            safe_left = min(safe_left, wx)
        if wx < safe_right < wr:
            safe_right = max(safe_right, wr)

    span = safe_right - safe_left
    if span <= 0.0:
        return default
    zoom = min(max_zoom, 1.0 / max(span, 1.0 / max_zoom))
    if zoom < _DUO_WIDE_MIN_ZOOM:
        return {"zoom": 1.0, "center_x": 0.5, "applied": False, "note": "wide_duo_subjects_small"}

    crop_w = 1.0 / zoom
    raw_cx = (safe_left + safe_right) / 2.0
    center_x = max(crop_w / 2.0, min(1.0 - crop_w / 2.0, raw_cx))
    return {
        "zoom": round(zoom, 3),
        "center_x": round(center_x, 4),
        "applied": True,
        "note": "duo_wide_safe_zoom",
    }
