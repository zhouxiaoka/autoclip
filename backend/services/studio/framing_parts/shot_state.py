"""Shared multi-dimensional shot framing state model (v1.8.2 Phase 1A).

Provides a single orthogonal 5-dimension representation of each continuous shot
for reuse across portrait framing, template matching, Style Clone, and AutoMotion.
"""
from __future__ import annotations

import statistics
from dataclasses import dataclass
from typing import Any, Literal

from backend.services.studio.framing_parts.detection import MOTION_THRESHOLD
from backend.services.studio.framing_parts.speaker_tracking import (
    CLUSTER_RADIUS,
    _is_extreme_closeup,
    _unique_talker,
    speaker_at,
)

PeopleCount = Literal["none", "solo", "duo", "group"]
ShotScale = Literal["wide", "medium", "closeup", "extreme_closeup"]
NarrativeRole = Literal["speaking", "reaction", "demo", "establishing"]
PrimarySubject = Literal["face", "body", "object", "text", "chart"]
SpeakerConfidence = Literal["high", "medium", "low", "unknown"]

_CHART_KINDS = frozenset({"chart", "slide", "diagram", "graph", "table", "screen"})
_TEXT_KINDS = frozenset({"text", "caption", "title", "lower_third", "subtitle"})


@dataclass(frozen=True)
class ShotFramingState:
    """Orthogonal 5-dimension shot representation shared across framing & downstream packaging."""

    people_count: PeopleCount
    shot_scale: ShotScale
    narrative_role: NarrativeRole
    primary_subject: PrimarySubject
    speaker_confidence: SpeakerConfidence
    shot_start: float
    shot_end: float
    active_speaker: str | None = None
    protected_regions: tuple[dict[str, Any], ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "people_count": self.people_count,
            "shot_scale": self.shot_scale,
            "narrative_role": self.narrative_role,
            "primary_subject": self.primary_subject,
            "speaker_confidence": self.speaker_confidence,
            "shot_start": round(float(self.shot_start), 3),
            "shot_end": round(float(self.shot_end), 3),
            "active_speaker": self.active_speaker,
            "protected_regions": [dict(r) for r in self.protected_regions],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ShotFramingState:
        return cls(
            people_count=data["people_count"],
            shot_scale=data["shot_scale"],
            narrative_role=data["narrative_role"],
            primary_subject=data["primary_subject"],
            speaker_confidence=data["speaker_confidence"],
            shot_start=float(data.get("shot_start", 0.0)),
            shot_end=float(data.get("shot_end", 0.0)),
            active_speaker=data.get("active_speaker"),
            protected_regions=tuple(dict(r) for r in (data.get("protected_regions") or ())),
        )


def _infer_box_kind(left: float, top: float, right: float, bottom: float) -> str:
    """Infer a semantic region kind for raw `[x1, y1, x2, y2]` detections from `evidence.text_regions`."""
    w = right - left
    h = bottom - top
    cx = (left + right) * 0.5
    if w >= 0.35 and h >= 0.16:
        return "slide"
    if top >= 0.72 and w >= 0.28 and h <= 0.14 and abs(cx - 0.5) <= 0.18:
        return "caption"
    if (top >= 0.66 and h <= 0.16) or bottom <= 0.22:
        return "lower_third"
    return "text"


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
    """True when two boxes overlap or sit within a tight spatial neighborhood (never merges distant regions)."""
    ix1, iy1 = max(a[0], b[0]), max(a[1], b[1])
    ix2, iy2 = min(a[2], b[2]), min(a[3], b[3])
    inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
    if inter > 0.0:
        area_a = max(1e-6, (a[2] - a[0]) * (a[3] - a[1]))
        area_b = max(1e-6, (b[2] - b[0]) * (b[3] - b[1]))
        iou = inter / max(1e-6, area_a + area_b - inter)
        if iou >= 0.15 or inter / min(area_a, area_b) >= 0.35:
            return True
    # Small positional jitter across frames (e.g. slight glyph pulse) within same local slot.
    pad_x, pad_y = 0.04, 0.03
    if (
        a[0] - pad_x <= b[2]
        and b[0] - pad_x <= a[2]
        and a[1] - pad_y <= b[3]
        and b[1] - pad_y <= a[3]
    ):
        # Guard against merging a tiny box into a distant huge box by checking center distance.
        acx, acy = (a[0] + a[2]) * 0.5, (a[1] + a[3]) * 0.5
        bcx, bcy = (b[0] + b[2]) * 0.5, (b[1] + b[3]) * 0.5
        max_dx = max(0.08, 0.5 * max(a[2] - a[0], b[2] - b[0]))
        max_dy = max(0.06, 0.5 * max(a[3] - a[1], b[3] - b[1]))
        if abs(acx - bcx) <= max_dx and abs(acy - bcy) <= max_dy:
            return True
    return False


def _normalize_regions(samples: list[dict[str, Any]]) -> tuple[dict[str, Any], ...]:
    """Collect spatially clustered, multi-frame-persistent protected regions across the shot.

    - Accepts both `[x1, y1, x2, y2]` lists/tuples (`evidence.text_regions`) and `dict` entries.
    - Clusters detections by spatial proximity within the same kind so independent regions
      (e.g. top-left channel bug + bottom nameplate) NEVER collapse into a full-screen box.
    - Filters transient single-frame noise when multiple frames are sampled.
    """
    n_samples = len(samples)
    if n_samples == 0:
        return ()

    # Each cluster: {"kind": str, "boxes": list[tuple], "frames": set[int], "anchor": tuple}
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
            "left": left,
            "top": top,
            "right": right,
            "bottom": bottom,
        })
    out.sort(key=lambda r: (r["kind"], r["top"], r["left"]))
    return tuple(out)


def _region_area(regions: tuple[dict[str, Any], ...]) -> float:
    return sum(max(0.0, (r["right"] - r["left"]) * (r["bottom"] - r["top"])) for r in regions)


def classify_shot_state(
    samples: list[dict[str, Any]],
    shot_start: float,
    shot_end: float,
    fraction: float,
    *,
    cues: list[dict[str, Any]] | None = None,
    binding: dict[str, float] | None = None,
    dominant: float | None = None,
) -> ShotFramingState:
    """Classify a single continuous shot along all 5 orthogonal framing dimensions."""
    dict_samples = [s for s in (samples or []) if isinstance(s, dict)]
    regions = _normalize_regions(dict_samples)
    if not dict_samples:
        return ShotFramingState(
            people_count="none",
            shot_scale="wide",
            narrative_role="establishing",
            primary_subject="object",
            speaker_confidence="unknown",
            shot_start=shot_start,
            shot_end=shot_end,
            active_speaker=None,
            protected_regions=regions,
        )

    counts: list[int] = []
    all_faces: list[dict[str, float]] = []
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

    # 1. people_count
    med_count = int(round(statistics.median(counts))) if counts else 0
    if med_count <= 0:
        people_count: PeopleCount = "none"
    elif med_count == 1:
        people_count = "solo"
    elif med_count == 2:
        people_count = "duo"
    else:
        people_count = "group"

    # 2. shot_scale
    if ecu_votes > 0 and ecu_votes * 2 >= len(dict_samples):
        shot_scale: ShotScale = "extreme_closeup"
    elif all_faces:
        med_w = float(statistics.median(float(f.get("w", 0.0)) for f in all_faces))
        if med_w >= 0.16:
            shot_scale = "closeup"
        elif med_w >= 0.08:
            shot_scale = "medium"
        else:
            shot_scale = "wide"
    else:
        shot_scale = "wide"

    # 3. primary_subject
    reg_kinds = {r["kind"] for r in regions}
    reg_area = _region_area(regions)
    if people_count == "none":
        if reg_kinds & _CHART_KINDS:
            primary_subject: PrimarySubject = "chart"
        elif reg_kinds & _TEXT_KINDS or regions:
            primary_subject = "text"
        else:
            primary_subject = "object"
    elif regions and reg_area >= 0.25 and talking_samples == 0:
        primary_subject = "chart" if (reg_kinds & _CHART_KINDS) else "text"
    elif all_faces:
        primary_subject = "face"
    else:
        primary_subject = "body"

    # 4. active_speaker
    active_speaker: str | None = None
    if speaker_votes:
        active_speaker = max(speaker_votes.items(), key=lambda item: item[1])[0]

    # 5. speaker_confidence & narrative_role
    n = len(dict_samples)
    talking_ratio = talking_samples / max(1, n)
    cluster_stability = 0.0
    if talking_xs:
        med_x = float(statistics.median(talking_xs))
        near_n = sum(1 for x in talking_xs if abs(x - med_x) <= CLUSTER_RADIUS)
        cluster_stability = near_n / len(talking_xs)

    if primary_subject in ("text", "chart") and talking_samples == 0:
        narrative_role: NarrativeRole = "demo"
        speaker_confidence: SpeakerConfidence = "unknown"
    elif people_count == "none":
        narrative_role = "establishing"
        speaker_confidence = "unknown"
    elif talking_samples == 0:
        if people_count == "solo" and active_speaker is not None:
            narrative_role = "reaction"
            speaker_confidence = "low"
        elif people_count == "group" or shot_scale == "wide":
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

    return ShotFramingState(
        people_count=people_count,
        shot_scale=shot_scale,
        narrative_role=narrative_role,
        primary_subject=primary_subject,
        speaker_confidence=speaker_confidence,
        shot_start=shot_start,
        shot_end=shot_end,
        active_speaker=active_speaker,
        protected_regions=regions,
    )
