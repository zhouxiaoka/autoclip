"""Translate Studio source scenes and scene-local solver times onto the final plate."""

from __future__ import annotations

import hashlib
import math
from dataclasses import asdict, is_dataclass
from fractions import Fraction
from typing import Any, Literal

from pydantic import BaseModel, Field

from .director import ID, Context, Record, Rect, Region, Shot, require
from .infographic import WindowBudget


class ModelPolicy(Record):
    allow_cloud_llm: bool
    max_calls: int = Field(ge=0, le=1)
    timeout_s: float = Field(default=40, gt=0)


class ClipContext(Record):
    protocol: Literal["autoclip.motion/0.2"] = "autoclip.motion/0.2"
    base: dict
    template_id: ID
    template_digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    llm_policy: ModelPolicy
    budget: WindowBudget = Field(default_factory=WindowBudget)
    caption_safe_rect: Rect | None = None
    language: str = ""
    clip_title: str = ""
    clip_summary: str = ""
    # Exactly one clock source: ordered Studio scenes, a single clip-local
    # sequence of solver states, or already frozen v0.1 shots.
    scenes: list[Any] | None = None
    shot_states: list[Any] | None = None
    protected_regions: list[Any] = Field(default_factory=list)
    source_cues: list[Any] | None = None


def _row(item):
    if isinstance(item, BaseModel):
        return item.model_dump()
    if is_dataclass(item):
        return asdict(item)
    require(isinstance(item, dict), "bad_row")
    return item


def _is_benign_interview_graphic(r: dict[str, Any]) -> bool:
    """Return True for small non-manual lower-third nameplates or top-corner channel bugs.

    Real demos/slides/screens (`slide_or_demo`), burned captions (`burned_caption`),
    mid-frame graphics, and any `manual` protected region are NEVER treated as benign.
    """
    source = str(r.get("source") or "framing_evidence")
    if source == "manual":
        return False
    kind = str(r.get("kind") or "")
    if kind in ("slide_or_demo", "burned_caption"):
        return False
    try:
        y = float(r["y"])
        w = float(r["w"])
        h = float(r["h"])
    except (KeyError, TypeError, ValueError):
        return False
    # Lower-third speaker nameplate badge (matches framing_parts/evidence.py lower-third band)
    if kind == "nameplate_lower_third" and y >= 0.66 and h <= 0.16 and w <= 0.45:
        return True
    # Small top-corner channel logo / watermark / podcast header badge
    if kind in ("nameplate_lower_third", "subject") and (y + h) <= 0.22 and h <= 0.10 and w <= 0.25:
        return True
    return False


def _regions(rows):
    # Solver clusters also include left/top/right/bottom. Use the same
    # normalized x/y/w/h as composition_protocol.ProtectedRegion.
    result = []
    for raw in rows:
        r = _row(raw)
        if _is_benign_interview_graphic(r):
            continue
        result.append(
            Region(
                kind=r["kind"],
                x=r["x"],
                y=r["y"],
                w=r["w"],
                h=r["h"],
                confidence=r.get("confidence", 1.0),
                source=r.get("source", "framing_evidence"),
            )
        )
    return result


def _time(value):
    require(type(value) in (float, int) and 0 <= value < 1e9, "bad_time")
    return Fraction(str(value))


def _speaker_id(name):
    if name is None:
        return None
    require(isinstance(name, str), "speaker_id")
    return hashlib.sha256(name.encode()).hexdigest()


def _append_shots(
    shots, scene, global_regions, rate, frames, index, start, offset, duration, final
):
    manual = (
        scene.get("framing_source") == "manual"
        or scene.get("framing_adjusted", False)
        or scene.get("manual", False)
    )
    regions = global_regions + _regions(scene.get("protected_regions", []))

    states = [_row(row) for row in scene.get("shot_states") or []]
    unlocalized_demo = scene.get("has_demo_slide") and not any(
        row.get("narrative_role") == "demo_slide" for row in states
    )

    def add(lo, hi, state=None):
        if hi <= lo:
            return
        known = state is not None
        s = state or {}
        role = s.get("narrative_role", "establishing")
        if unlocalized_demo:
            # There is an unlocalized screen/demo warning for the whole scene.
            role = "demo"
        if role in ("demo_slide", "screen_recording", "ppt", "slide", "screen"):
            role = "demo"
        scale = s.get("shot_scale", "wide")

        def stamp(frame):
            return round((start + max(0, frame / rate - offset)) * 1_000_000)

        require(len(shots) < 128, "shot_budget")
        shots.append(
            Shot(
                id=f"s{len(shots)}",
                start=lo,
                end=hi,
                source_start_us=stamp(lo),
                source_end_us=stamp(hi),
                track_ref=f"scene{index}",
                manual=manual or s.get("manual", False),
                people_count=s.get("person_count", "none"),
                shot_scale="extreme_closeup" if scale == "ecu" else scale,
                narrative_role=role,
                primary_subject=s.get(
                    "primary_subject", "face" if role == "speaking" else "object"
                ),
                speaker_confidence=s.get("speaker_confidence", "unknown"),
                speaker_id=_speaker_id(s.get("active_speaker")),
                protection_known=known
                and "protected_regions" in s
                and s.get("protection_known", True),
                protected_regions=regions + _regions(s.get("protected_regions", [])),
            )
        )

    # Round *in* on both sides of safe speech. Even a fractional frame
    # shared with a protected shot is left live, as are detector gaps.
    cursor = math.floor(offset * rate)
    last = Fraction(0)
    stop = min(frames, math.floor((offset + duration) * rate))
    for s in states:
        lo, hi = _time(s["shot_start"]), _time(s["shot_end"])
        require(last <= lo < hi <= duration + Fraction(1, 1000), "state_clock")
        last = hi
        a = min(stop, math.ceil((offset + lo) * rate))
        b = min(stop, math.floor((offset + hi) * rate))
        add(cursor, a)
        add(a, b, s)
        cursor = max(a, b)
    add(cursor, frames if final else stop)


def _timeline(c: ClipContext, base: dict):
    rate = Fraction(base["fps_num"], base["fps_den"])
    frames = base["frames"]
    require(rate > 0 and frames > 0, "clock")
    scenes = c.scenes
    if scenes is None:
        scenes = [{"start": 0, "end": frames / rate, "shot_states": c.shot_states}]
    require(0 < len(scenes) <= 128, "scene_count")
    shots, cues = [], []
    blocked = set()
    global_regions = _regions(c.protected_regions)
    offset = Fraction(0)
    for index, raw in enumerate(scenes):
        scene = _row(raw)
        start = _time(scene["start"])
        duration = (
            _time(scene["end"]) - start if c.scenes is not None else frames / rate
        )
        require(duration > 0, "scene_clock")
        _append_shots(
            shots,
            scene,
            global_regions,
            rate,
            frames,
            index,
            start,
            offset,
            duration,
            index == len(scenes) - 1,
        )
        if c.source_cues is not None:
            for raw_cue in c.source_cues:
                q = _row(raw_cue)
                a, b = _time(q["start"]), _time(q["end"])
                require(a < b, "cue_clock")
                lo = max(0, math.ceil((offset + max(a, start) - start) * rate))
                hi = min(
                    frames,
                    math.floor((offset + min(b, start + duration) - start) * rate),
                )
                if hi <= lo:
                    # A dropped word can qualify either neighbour (e.g. "percent"
                    # or "not"). Mark both as context-only without fabricating
                    # a frame for the word or disabling unrelated windows.
                    if max(a, start) < min(b, start + duration) and q["text"].strip():
                        blocked.update((len(cues) - 1, len(cues)))
                    continue
                require(len(cues) < 256, "cue_budget")
                cues.append(
                    {
                        "id": f"q{len(cues)}",
                        "start": lo,
                        "end": hi,
                        "text": q["text"],
                    }
                )
        offset += duration
    require(abs(offset * rate - frames) < 1, "plate_duration")
    base["shots"] = shots
    if c.source_cues is not None:
        require(not base.get("cues"), "ambiguous_cues")
        base["cues"] = cues
    context = Context.model_validate(base)
    return context, frozenset(q.id for i, q in enumerate(context.cues) if i in blocked)


def freeze(c: ClipContext) -> tuple[Context, frozenset[str]]:
    blocked = frozenset()
    base = dict(c.base)
    require(not (c.scenes is not None and c.shot_states is not None), "ambiguous_clock")
    if c.scenes is not None or c.shot_states is not None:
        require(not base.get("shots"), "ambiguous_shots")
        context, blocked = _timeline(c, base)
    else:
        require(c.source_cues is None, "source_requires_scenes")
        context = Context.model_validate(base).model_copy(deep=True)
        regions = _regions(c.protected_regions)
        for s in context.shots:
            s.protected_regions.extend(regions)
    for shot in context.shots:
        if shot.people_count == "none" or shot.speaker_confidence in ("low", "unknown"):
            shot.protection_known = False
    require(context.locked_template in (None, c.template_id), "template_mismatch")
    return context, blocked
