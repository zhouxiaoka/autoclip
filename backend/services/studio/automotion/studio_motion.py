"""Opt-in Studio adapter. No automatic rendering, persistence or model calls."""

from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import asdict, dataclass
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from ..models import Draft
from ..packaging_render import NAMEPLATE_SEC, timeline, to_output
from ..templates.cloner_parts.style_document import StyleDocument
from .motion_document import (
    MotionDocument,
    QuestionCue,
    Window,
    plan_motion,
    plan_studio_motion,
    render_motion_html,
)
from .v11.html_overlay import SubtitleCue
from .v11.style_kits import StyleKit


class StudioMotionPlan(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    revision: str = Field(pattern="^[a-f0-9]{64}$")
    document: MotionDocument


@dataclass(frozen=True)
class MotionLayer:
    """Preview seeks this HTML; export captures the same bytes at its frame times."""

    html: str | None
    width: int
    height: int
    duration_ms: int


def _occupied(
    draft: Draft, fill: dict, duration_ms: int, reserved: tuple[Window, ...]
) -> tuple[Window, ...]:
    packaging = draft.packaging
    assert packaging is not None
    rows = timeline(draft.scenes)
    occupied = set(reserved)

    def add(left, right):
        start = max(0, math.floor(left * 1000))
        end = min(duration_ms, math.ceil(right * 1000))
        if start < end:
            occupied.add(Window(start_ms=start, end_ms=end))

    # ASS nameplates and tag pills consume source seconds. HTML elements
    # already carry final output frames, including the animated number hold.
    for marks, seconds in [
        (packaging.speakers, NAMEPLATE_SEC),
        (packaging.tags if packaging.tags_enabled else [], 1.8),
    ]:
        for mark in marks:
            at = to_output(mark.at, rows)
            if at is not None:
                add(at, at + seconds)
    elements = list(fill.get("gloss") or [])
    if fill.get("number"):
        elements.append(fill["number"])
    if elements:
        fps = fill["fps"]
        if not math.isfinite(fps) or fps <= 0:
            raise ValueError("Invalid fill frame rate")
        for item in elements:
            add(
                item["start_frame"] / fps,
                max(item["end_frame"], item.get("hold_frame", 0)) / fps,
            )
    return tuple(sorted(occupied, key=lambda w: (w.start_ms, w.end_ms)))


def _questions(draft: Draft) -> tuple[SubtitleCue, ...]:
    """Only join adjacent complete pages in the same shot, in one speaker turn."""
    packaging = draft.packaging
    assert packaging is not None
    from ..audio import scene_duration

    result = []
    ordered = sorted(packaging.cues, key=lambda c: c.start)
    for scene, (left, right, offset) in zip(draft.scenes, timeline(draft.scenes)):
        limit = offset + scene_duration(scene)
        pages = []
        for c in ordered:
            if not left <= c.start < c.end <= right:
                pages = []
                continue
            if pages and (
                pages[-1].speaker != c.speaker
                or not -0.05 <= c.start - pages[-1].end <= 0.25
            ):
                pages = []
            pages.append(c)
            if not c.text.rstrip().endswith((".", "!", "?", "。", "！", "？")):
                continue
            # Avoid adding whitespace at Chinese subtitle page boundaries.
            text = re.sub(
                r"(?<=[一-鿿]) (?=[一-鿿])",
                "",
                " ".join(page.text.strip() for page in pages),
            )
            steps = tuple(
                (offset + (page.start - left), page.text.strip()) for page in pages
            )
            start = steps[0][0]
            pages = []
            if len(steps) > 3 or not re.fullmatch(r"[^.!?。！？]{7,47}[?？]", text):
                continue
            if re.match(r"(or|but|on|to|with|of)\b", text, re.IGNORECASE):
                continue
            end = min(limit, offset + (c.end - left))
            if round(end * 1000) > round(start * 1000) and steps[-1][0] < end:
                result.append(QuestionCue(start, end, text, (text,), pages=steps))
    return tuple(result)


def _resolve(
    draft: Draft,
    *,
    source_revision: str,
    style: StyleDocument,
    kit: StyleKit,
    fill: dict | None = None,
    reserved: tuple[Window, ...] = (),
    questions: bool = False,
):
    if not source_revision.strip() or draft.packaging is None or not draft.scenes:
        raise ValueError("Expected source revision, scenes and packaging")
    if draft.aspect not in ("portrait", "landscape"):
        raise ValueError("Resolve the canvas before planning")
    from ..audio import scene_duration

    duration = sum(scene_duration(s) for s in draft.scenes)
    if fill is None:
        fill = {}
        if draft.packaging.version == 2:
            from ..overlay_fill import build_fill

            fill = build_fill(
                draft.packaging,
                duration,
                scenes=draft.scenes,
                template=draft.packaging.template,
            )
    windows = _occupied(draft, fill, round(duration * 1000), reserved)
    doc, cues = plan_studio_motion(
        draft.scenes, draft.packaging.cues, style=style, reserved=windows
    )
    if questions and not doc.events:
        candidates = _questions(draft)
        if candidates:
            fallback = plan_motion(
                candidates,
                style=style,
                duration_ms=doc.duration_ms,
                reserved=windows,
                cuts_ms=doc.cuts_ms,
            )
            if fallback.events:
                doc = fallback.model_copy(update={"events": fallback.events[:1]})
                cues = candidates
    inputs = [
        source_revision,
        draft.model_dump(mode="json"),
        style.model_dump(mode="json"),
        asdict(kit),
        questions,
        doc.model_dump(mode="json"),
    ]
    revision = hashlib.sha256(
        json.dumps(inputs, sort_keys=True, allow_nan=False).encode()
    ).hexdigest()
    return StudioMotionPlan(revision=revision, document=doc), cues


def prepare_motion(draft: Draft, **context) -> StudioMotionPlan:
    return _resolve(draft, **context)[0]


def compile_plan(
    plan: StudioMotionPlan, draft: Draft, *, kit: StyleKit, **context
) -> MotionLayer:
    """Re-derive evidence from the current draft. Only timing and enabled are editable."""
    current, cues = _resolve(draft, kit=kit, **context)
    doc = plan.document
    if plan.revision != current.revision or doc.model_dump(
        exclude={"events"}
    ) != current.document.model_dump(exclude={"events"}):
        raise ValueError("Composition changed; replan motion")

    def identity(d):
        return [(e.cue_index, e.kind) for e in d.events]

    if identity(doc) != identity(current.document):
        raise ValueError("Changed motion evidence; replan motion")
    portrait = draft.aspect == "portrait"
    gsap = Path(__file__).resolve().parents[3] / "assets/automotion_sdk/gsap.min.js"
    html = render_motion_html(
        doc, cues, kit, aspect="9:16" if portrait else "16:9", gsap_src=gsap.as_uri()
    )
    return MotionLayer(
        html, 720 if portrait else 1280, 1280 if portrait else 720, doc.duration_ms
    )
