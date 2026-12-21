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


def _normalize_regions(samples: list[dict[str, Any]]) -> tuple[dict[str, Any], ...]:
    """Collect normalized protected region envelopes observed across the shot."""
    by_kind: dict[str, list[tuple[float, float, float, float]]] = {}
    for sample in samples:
        for reg in sample.get("regions") or []:
            if not isinstance(reg, dict):
                continue
            try:
                left = max(0.0, min(1.0, float(reg.get("left", reg.get("x", 0.0)))))
                top = max(0.0, min(1.0, float(reg.get("top", reg.get("y", 0.0)))))
                right = max(left, min(1.0, float(reg.get("right", left + float(reg.get("w", 0.0))))))
                bottom = max(top, min(1.0, float(reg.get("bottom", top + float(reg.get("h", 0.0))))))
            except (TypeError, ValueError):
                continue
            if right <= left or bottom <= top:
                continue
            kind = str(reg.get("kind") or "text").strip().lower() or "text"
            by_kind.setdefault(kind, []).append((left, top, right, bottom))
    out: list[dict[str, Any]] = []
    for kind, boxes in sorted(by_kind.items()):
        out.append({
            "kind": kind,
            "left": round(min(b[0] for b in boxes), 4),
            "top": round(min(b[1] for b in boxes), 4),
            "right": round(max(b[2] for b in boxes), 4),
            "bottom": round(max(b[3] for b in boxes), 4),
        })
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
