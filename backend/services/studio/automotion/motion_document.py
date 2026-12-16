"""Opt-in, clip-clock motion planning. No I/O or dependency on an installed renderer."""

from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from ..models import PackagingCue, Scene

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..templates.cloner_parts.style_document import StyleDocument
from .v11.html_overlay import (
    HtmlOverlayScene,
    OverlayBeat,
    SubtitleCue,
    compute_min_dwell_sec,
    render_overlay_html,
)
from .v11.style_kits import StyleKit


@dataclass(frozen=True)
class QuestionCue(SubtitleCue):
    pages: tuple[tuple[float, str], ...] = ()


class _Record(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class Window(_Record):
    start_ms: int = Field(ge=0)
    end_ms: int = Field(gt=0)

    @model_validator(mode="after")
    def ordered(self):
        if self.start_ms >= self.end_ms:
            raise ValueError("Empty motion interval")
        return self

    def intersects(self, other: Window) -> bool:
        return self.start_ms < other.end_ms and other.start_ms < self.end_ms


class Event(Window):
    cue_index: int = Field(ge=0)
    kind: Literal["kinetic_quote", "kpi_counter"]
    enabled: bool = True


class MotionDocument(_Record):
    schema_version: Literal[1]
    duration_ms: int = Field(gt=0)
    source_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    accent: str = Field(pattern=r"^#[0-9A-Fa-f]{6}$")
    events: tuple[Event, ...]
    reserved: tuple[Window, ...] = ()
    cuts_ms: tuple[int, ...] = ()

    @model_validator(mode="after")
    def check_schedule(self):
        if any(w.end_ms > self.duration_ms for w in (*self.events, *self.reserved)):
            raise ValueError("Window outside clip")
        if len({e.cue_index for e in self.events}) != len(self.events):
            raise ValueError("Duplicate cue")
        if any(not 0 < cut < self.duration_ms for cut in self.cuts_ms):
            raise ValueError("Invalid cut")
        last = 0
        for event in self.events:
            if not event.enabled:
                continue
            if event.start_ms < last or any(event.intersects(w) for w in self.reserved):
                raise ValueError("Overlapping visual events")
            if any(event.start_ms < cut < event.end_ms for cut in self.cuts_ms):
                raise ValueError("Event crosses an edit")
            last = event.end_ms
        return self


def _fingerprint(cues: tuple[SubtitleCue, ...]) -> str:
    # Preserve the v1 digest for existing single-page drafts.
    rows = []
    for c in cues:
        row = (c.start, c.end, c.text, c.secondary_text, c.highlights)
        rows.append((*row, c.pages) if isinstance(c, QuestionCue) else row)
    return hashlib.sha256(json.dumps(rows, allow_nan=False).encode()).hexdigest()


def _percentage(text: str) -> int | None:
    # v11 rounds its counter. Avoid decimals, signs, ranges and comparisons
    # across unrelated quantities. A quote can still carry the original text.
    tokens = re.findall(r"[0-9]+", text)
    if len(tokens) != 1 or re.search(r"[?？]", text):
        return None
    match = re.search(r"(?<![0-9.,+−–—-])(100|[1-9]?[0-9])[%％]", text)
    if not match or re.search(r"[+−–—-]\s*$", text[: match.start()]):
        return None
    # Never turn a bound, estimate or change of sign into a point estimate.
    if re.search(
        r"[<>≤≥≈~～±≃≳≲]|"
        r"\b(over|under|above|below|about|around|roughly|nearly|almost|approximately|"
        r"more than|less than|at least|at most|up to|plus|minus|circa|approx\.?)\s*$|"
        r"(约|大约|将近|接近|超过|超|低于|高于|不足|至多|至少|不满|不到|大概|近|负)\s*$",
        text[: match.start()].rstrip(),
        re.IGNORECASE,
    ) or re.match(
        r"\s*(?:[+–—-]|以上|以下|左右|上下|多|or (?:more|less)\b)",
        text[match.end() :],
        re.IGNORECASE,
    ):
        return None
    return int(match[1])


def _beat(event: Event, cue: SubtitleCue) -> OverlayBeat:
    text = cue.text.strip()
    if not text or len(text) > 48:
        raise ValueError("Unsupported cue length")
    if event.start_ms < round(cue.start * 1000) or event.start_ms >= round(
        cue.end * 1000
    ):
        raise ValueError("Event must enter during its source cue")
    if event.kind == "kpi_counter":
        value = _percentage(text)
        if value is None:
            raise ValueError("No unambiguous whole percentage")
        payload = {
            "target_value": value,
            "suffix": "%",
            "mark_pct": value,
            "note": text,
        }
    else:
        payload = {"quote": text}
        if isinstance(cue, QuestionCue):
            payload["quote_pages"] = cue.pages
    return OverlayBeat(
        beat_id=f"cue_{event.cue_index}",
        kind=event.kind,
        start=event.start_ms / 1000,
        end=event.end_ms / 1000,
        title="",
        kicker="",
        payload=payload,
    )


def _dwell(beat: OverlayBeat) -> float:
    minimum = compute_min_dwell_sec(beat)
    pages = beat.payload.get("quote_pages")
    if pages:
        # Allow time to read the last page after it is actually revealed.
        start, text = pages[-1]
        minimum = max(minimum, start - beat.start + 1.0 + len(text) * 0.04)
    return minimum


def plan_motion(
    cues: tuple[SubtitleCue, ...],
    *,
    duration_ms: int,
    style: StyleDocument,
    reserved: tuple[Window, ...] = (),
    cuts_ms: tuple[int, ...] = (),
) -> MotionDocument:
    """Input cues are already cut/reordered; never feed source-file timestamps."""
    events: list[Event] = []
    for index, cue in enumerate(cues):
        start, end = round(cue.start * 1000), round(cue.end * 1000)
        if not 0 <= start < end <= duration_ms or (
            index and cue.start < cues[index - 1].start
        ):
            raise ValueError("Expected ordered, clip-aligned cues")
        text = cue.text.strip()
        if not text or len(text) > 48:
            continue
        if not isinstance(cue, QuestionCue) and _percentage(text) is not None:
            kind = "kpi_counter"
        elif any(h.strip() and h in text for h in cue.highlights):
            kind = "kinetic_quote"
        else:
            continue
        event = Event(cue_index=index, kind=kind, start_ms=start, end_ms=end)
        dwell = math.ceil(1000 * _dwell(_beat(event, cue)))
        # Leave 1 ms for float conversion at the v11 seconds boundary.
        stop = max(end, start + dwell)
        if stop / 1000 - start / 1000 < dwell / 1000:
            stop += 1
        if any(start < cut < stop for cut in cuts_ms):
            continue
        if stop > duration_ms or (events and start < events[-1].end_ms):
            continue
        event = Event(cue_index=index, kind=kind, start_ms=start, end_ms=stop)
        if not any(event.intersects(w) for w in reserved):
            events.append(event)
    return MotionDocument(
        schema_version=1,
        duration_ms=duration_ms,
        source_sha256=_fingerprint(cues),
        accent=style.caption.fill.accent_color,
        events=tuple(events),
        reserved=reserved,
        cuts_ms=cuts_ms,
    )


def compile_motion(
    doc: MotionDocument, cues: tuple[SubtitleCue, ...]
) -> tuple[OverlayBeat, ...]:
    """Reconstruct text and numbers from evidence at replay, never from editable payloads."""
    doc = MotionDocument.model_validate(doc.model_dump())
    if _fingerprint(cues) != doc.source_sha256:
        raise ValueError("Source changed; replan motion")
    beats = []
    for event in doc.events:
        if event.cue_index >= len(cues):
            raise ValueError("Missing source cue")
        if not event.enabled:
            continue
        beat = _beat(event, cues[event.cue_index])
        if beat.end - beat.start < _dwell(beat):
            raise ValueError("Insufficient reading time")
        beats.append(beat)
    return tuple(beats)


def render_motion_html(
    doc: MotionDocument,
    cues: tuple[SubtitleCue, ...],
    kit: StyleKit,
    *,
    aspect: Literal["9:16", "16:9"],
    gsap_src: str,
) -> str | None:
    """Compile an overlay only. Studio keeps ownership of captions and footage."""
    beats = compile_motion(doc, cues)
    if not beats:
        return None
    width, height = (720, 1280) if aspect == "9:16" else (1280, 720)
    scene = HtmlOverlayScene(
        chapter_label="",
        duration_sec=doc.duration_ms / 1000,
        beats=beats,
        subtitles=(),
        aspect=aspect,
        width=width,
        height=height,
    )
    styled = replace(kit, css_tokens={**kit.css_tokens, "ac-accent": doc.accent})
    return render_overlay_html(scene, styled, gsap_src=gsap_src)


def plan_studio_motion(
    scenes: list[Scene],
    source: list[PackagingCue],
    *,
    style: StyleDocument,
    reserved: tuple[Window, ...] = (),
) -> tuple[MotionDocument, tuple[SubtitleCue, ...]]:
    """Resolve Studio edits on the same frame clock as packaging.

    Partial speech is not evidence for a complete quote or metric. Repeated
    scenes legitimately create distinct events even with identical wording.
    """
    from ..audio import scene_duration
    from ..packaging_render import timeline

    if not scenes:
        raise ValueError("No kept scenes")
    rows = timeline(scenes)
    cues = []
    for scene, (start, end, offset) in zip(scenes, rows):
        for cue in source:
            if not start <= cue.start < cue.end <= end:
                continue
            left = offset + (cue.start - start)
            right = offset + min(scene_duration(scene), cue.end - start)
            if round(right * 1000) <= round(left * 1000):
                continue
            cues.append(
                SubtitleCue(
                    start=left,
                    end=right,
                    text=cue.text,
                    highlights=(cue.emphasis,) if cue.emphasis else (),
                )
            )
    aligned = tuple(sorted(cues, key=lambda cue: cue.start))
    duration = round((rows[-1][2] + scene_duration(scenes[-1])) * 1000)
    cuts = tuple(round(row[2] * 1000) for row in rows[1:])
    return plan_motion(
        aligned, duration_ms=duration, style=style, reserved=reserved, cuts_ms=cuts
    ), aligned
