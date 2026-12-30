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
    max_calls: int = Field(ge=0, le=2)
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


def _is_benign_interview_graphic(r: dict[str, Any], *, aspect: str = "portrait") -> bool:
    """Return True for small non-manual lower-third nameplates or corner channel bugs.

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
        x = float(r["x"])
        y = float(r["y"])
        w = float(r["w"])
        h = float(r["h"])
    except (KeyError, TypeError, ValueError):
        return False
    # Lower-third speaker nameplate badge (wider allowance on 16:9 landscape lower-thirds)
    max_lt_w = 0.55 if aspect == "landscape" else 0.45
    if kind == "nameplate_lower_third" and y >= 0.66 and h <= 0.16 and w <= max_lt_w:
        return True
    # Small top-corner channel logo / watermark / podcast header badge
    if kind in ("nameplate_lower_third", "subject") and (y + h) <= 0.22 and h <= 0.10 and w <= 0.25:
        return True
    # Tiny edge-anchored channel bug / studio watermark (never center content)
    if kind == "nameplate_lower_third" and h <= 0.10 and w <= 0.18 and (x <= 0.08 or (x + w) >= 0.92):
        return True
    return False


def _regions(rows, *, aspect: str = "portrait"):
    # Solver clusters also include left/top/right/bottom. Use the same
    # normalized x/y/w/h as composition_protocol.ProtectedRegion.
    result = []
    for raw in rows:
        r = _row(raw)
        if _is_benign_interview_graphic(r, aspect=aspect):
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
    shots, scene, global_regions, rate, frames, index, start, offset, duration, final, *, aspect: str = "portrait"
):
    manual = (
        scene.get("framing_source") == "manual"
        or scene.get("framing_adjusted", False)
        or scene.get("manual", False)
    )
    regions = global_regions + _regions(scene.get("protected_regions", []), aspect=aspect)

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
                protected_regions=regions + _regions(s.get("protected_regions", []), aspect=aspect),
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


def _cue_overlap_frames(shot: Shot, cues: list[dict[str, Any]]) -> int:
    """Return total frames within `shot` covered by active speech cues."""
    intervals = sorted(
        (max(shot.start, int(q["start"])), min(shot.end, int(q["end"])))
        for q in cues
        if int(q["end"]) > shot.start and int(q["start"]) < shot.end and str(q.get("text") or "").strip()
    )
    total = 0
    cur_s, cur_e = -1, -1
    for a, b in intervals:
        if b <= a:
            continue
        if a > cur_e:
            if cur_e > cur_s:
                total += cur_e - cur_s
            cur_s, cur_e = a, b
        else:
            cur_e = max(cur_e, b)
    if cur_e > cur_s:
        total += cur_e - cur_s
    return total


def _promote_speech_backed_talking_shots(
    shots: list[Shot],
    cues: list[dict[str, Any]],
    *,
    aspect: str,
    rate: Fraction,
) -> list[Shot]:
    """Unlock talking-head & landscape podcast shots where lip-motion missed active speech.

    Strictly preserves all `demo`, `manual`, `protection_known=False`, `people_count=='none'`,
    and any shot carrying non-benign `protected_regions` (`slide_or_demo`, `burned_caption`, etc.).
    """
    if not cues:
        return shots
    out: list[Shot] = []
    min_solo_speech = math.ceil(2 * rate)
    min_duo_speech = math.ceil(3 * rate)
    for shot in shots:
        if (
            shot.manual
            or not shot.protection_known
            or shot.protected_regions
            or shot.narrative_role != "establishing"
            or aspect != "landscape"
        ):
            out.append(shot)
            continue
        shot_len = shot.end - shot.start
        if shot_len <= 0:
            out.append(shot)
            continue
        overlap = _cue_overlap_frames(shot, cues)
        coverage = overlap / shot_len
        promote_solo = (
            shot.people_count == "solo"
            and (coverage >= 0.45 or overlap >= min_solo_speech)
        )
        promote_landscape_group = (
            shot.people_count in ("duo", "group")
            and (coverage >= 0.50 or overlap >= min_duo_speech)
        )
        if promote_solo or promote_landscape_group:
            out.append(
                shot.model_copy(
                    update={
                        "narrative_role": "speaking",
                        "primary_subject": "face",
                        "speaker_confidence": "medium" if shot.speaker_confidence in ("low", "unknown") else shot.speaker_confidence,
                    }
                )
            )
        else:
            out.append(shot)
    return out


def _coalesce_replaceable_speaking_shots(shots: list[Shot]) -> list[Shot]:
    """Coalesce adjacent identical-speaker, zero-protected-region speaking shots within the same scene.

    Eliminates false `all_shots_too_short` splits caused by detector micro-cuts while
    strictly preserving demo/manual/protected/cross-scene boundaries.
    """
    if len(shots) < 2:
        return shots
    merged: list[Shot] = []
    for shot in shots:
        if (
            merged
            and merged[-1].end == shot.start
            and merged[-1].track_ref == shot.track_ref
            and not merged[-1].manual
            and not shot.manual
            and merged[-1].protection_known
            and shot.protection_known
            and not merged[-1].protected_regions
            and not shot.protected_regions
            and merged[-1].narrative_role == "speaking"
            and shot.narrative_role == "speaking"
            and merged[-1].primary_subject in ("face", "body")
            and shot.primary_subject in ("face", "body")
            and merged[-1].speaker_confidence in ("medium", "high")
            and shot.speaker_confidence in ("medium", "high")
            and merged[-1].people_count == shot.people_count
            and merged[-1].speaker_id is not None
            and merged[-1].speaker_id == shot.speaker_id
            and shot.source_end_us > merged[-1].source_start_us
        ):
            merged[-1] = merged[-1].model_copy(
                update={
                    "end": shot.end,
                    "source_end_us": shot.source_end_us,
                }
            )
        else:
            merged.append(shot)
    return [s.model_copy(update={"id": f"s{i}"}) for i, s in enumerate(merged)]


def _timeline(c: ClipContext, base: dict):
    rate = Fraction(base["fps_num"], base["fps_den"])
    frames = base["frames"]
    aspect = str(base.get("aspect") or "portrait")
    require(rate > 0 and frames > 0, "clock")
    scenes = c.scenes
    if scenes is None:
        scenes = [{"start": 0, "end": frames / rate, "shot_states": c.shot_states}]
    require(0 < len(scenes) <= 128, "scene_count")
    shots, cues = [], []
    blocked = set()
    global_regions = _regions(c.protected_regions, aspect=aspect)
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
            aspect=aspect,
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
    effective_cues = cues if c.source_cues is not None else [_row(q) for q in (base.get("cues") or [])]
    shots = _promote_speech_backed_talking_shots(shots, effective_cues, aspect=aspect, rate=rate)
    shots = _coalesce_replaceable_speaking_shots(shots)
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
