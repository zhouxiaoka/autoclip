"""Model-authored SVG geometry with data-only GSAP animation instructions."""

import re
from typing import Annotated, Literal
from xml.etree import ElementTree as ET

from pydantic import Field, model_validator

from backend.services.studio.automotion.choreography import Schema, Time, Unit

TAGS = {
    "g",
    "path",
    "rect",
    "ellipse",
    "circle",
    "line",
    "polyline",
    "polygon",
    "text",
    "defs",
    "linearGradient",
    "radialGradient",
    "stop",
}
NUMERIC = {
    "x",
    "y",
    "x1",
    "x2",
    "y1",
    "y2",
    "rx",
    "ry",
    "r",
    "cx",
    "cy",
    "fx",
    "fy",
    "width",
    "height",
    "stroke-width",
    "stroke-dashoffset",
    "opacity",
    "fill-opacity",
    "stroke-opacity",
    "offset",
    "stop-opacity",
    "font-size",
    "font-weight",
    "letter-spacing",
}
IDENT = r"[a-zA-Z][a-zA-Z0-9_-]{0,63}"
VALUES = {
    "id": IDENT,
    "d": r"[MmLlHhVvCcSsQqTtAaZzEe0-9.,+\s-]+",
    "points": r"[0-9Ee.,+\s-]+",
    "transform": r"(?:\s*(?:translate|rotate|scale)\([0-9Ee.,+\s-]+\)\s*)+",
    "stroke-dasharray": r"[0-9.,\s]+",
    "stroke-linecap": r"round|butt|square",
    "stroke-linejoin": r"round|bevel|miter",
    "text-anchor": r"middle|start|end",
    "gradientUnits": r"userSpaceOnUse|objectBoundingBox",
    "fill-rule": r"evenodd|nonzero",
}
NUMBER = r"[-+]?(?:\d*\.\d+|\d+\.?\d*)(?:[eE][+-]?\d+)?"
COLOR = rf"#[a-fA-F0-9]{{6}}|none|url\(#{IDENT}\)"


def checked_tree(svg, *, takeover=False, defer_gradients=False):
    # No document declarations, entities, inline styles, scripts or external links.
    if "<!" in svg or "<?" in svg:
        raise ValueError("No XML declarations")
    try:
        root = ET.fromstring("<g>" + svg + "</g>")
    except ET.ParseError as exc:
        raise ValueError("Invalid SVG fragment") from exc
    ids = {}
    refs = set()
    count = 0

    def visit(node, depth):
        nonlocal count
        count += 1
        if node.tag not in TAGS or depth > 12 or count > (241 if takeover else 151):
            raise ValueError("Unsupported SVG structure")
        text = (node.text or "").strip()
        if (node.tail or "").strip() or (text and node.tag != "text") or len(text) > 96:
            raise ValueError("Unexpected text")
        for name, value in node.attrib.items():
            rule = VALUES.get(name)
            if name in NUMERIC:
                rule = NUMBER + "%?"
            elif name in ("fill", "stroke", "stop-color"):
                rule = COLOR
            if not rule or not re.fullmatch(rule, value):
                raise ValueError(f"Unsupported SVG attribute {name}")
            if (
                name in NUMERIC
                or name
                in (
                    "points",
                    "d",
                    "transform",
                    "stroke-dasharray",
                )
            ) and any(abs(float(n)) > 10000 for n in re.findall(NUMBER, value)):
                raise ValueError("Excessive coordinate")
            if name == "id":
                if value in ids:
                    raise ValueError("Duplicate SVG id")
                ids[value] = node.tag
            if value.startswith("url(#"):
                refs.add(value[5:-1])
        return {
            "tag": node.tag,
            "attrs": node.attrib,
            "text": text,
            "children": [visit(c, depth + 1) for c in node],
        }

    tree = visit(root, 0)
    if not defer_gradients and any(
        ids.get(ref) not in ("linearGradient", "radialGradient") for ref in refs
    ):
        raise ValueError("Unknown gradient")
    return tree, ids


Offset = Annotated[float, Field(ge=-3000, le=3000)]


class Move(Schema):
    id: str = Field(pattern="^" + IDENT + "$")
    at: Time
    duration: float = Field(ge=0.08, le=9)
    x: Offset | None = None
    y: Offset | None = None
    rotation: Offset | None = None
    opacity: Unit | None = None
    scale: float | None = Field(default=None, ge=0, le=10)
    ease: Literal[
        "none",
        "power1.inOut",
        "power2.out",
        "power2.inOut",
        "power3.out",
        "sine.inOut",
        "back.out",
    ] = "power2.out"


class Event(Schema):
    macro: bool = Field(default=False, strict=True)
    takeover: bool = Field(default=False, strict=True)
    start: Time
    end: Time
    reason: str = Field(max_length=900)
    svg: str = Field(min_length=1, max_length=32000)
    moves: list[Move] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def valid(self):
        if self.macro and not self.takeover:
            raise ValueError("Lens finish requires full-screen art")
        _, ids = checked_tree(self.svg, takeover=self.takeover)
        length = self.end - self.start
        if not 1.1999 <= length <= 9.0001:
            raise ValueError("Invalid graphic duration")
        for m in self.moves:
            if ids.get(m.id) not in TAGS - {
                "defs",
                "linearGradient",
                "radialGradient",
                "stop",
            }:
                raise ValueError("Unknown animation target")
            if m.at + m.duration > length + 0.001:
                raise ValueError("Animation exceeds event")
            if all(v is None for v in (m.x, m.y, m.rotation, m.opacity, m.scale)):
                raise ValueError("Empty tween")
        return self


class Film(Schema):
    source_panels: bool = Field(default=False, strict=True)

    def retain(self, previous, cues, duration):
        events = list(self.events)
        for event in previous.events:
            if any(a < event.end and b > event.start for a, b in self.native):
                continue
            if any(e.start < event.end and e.end > event.start for e in events):
                continue
            if (
                len(events) >= 8
                or sum(e.end - e.start for e in events) + event.end - event.start > 24
            ):
                continue
            events.append(event)
        return self.model_copy(
            update={"events": sorted(events, key=lambda e: e.start)}
        ).check(cues, duration)

    native: list[tuple[Time, Time]] = Field(default_factory=list, max_length=40)

    def uses_native(self, t):
        return any(a <= t < b for a, b in self.native)

    def takes_over(self, t):
        return any(e.takeover and e.start <= t < e.end for e in self.events)

    intent: str = Field(max_length=1600)
    events: list[Event] = Field(max_length=8)

    def check(self, cues, duration):
        previous = 0
        for a, b in self.native:
            if a < previous or b <= a or b > duration + 0.001:
                raise ValueError("Invalid native dialogue interval")
            if any(e.start < b and e.end > a for e in self.events):
                raise ValueError("Artwork cannot cover native dialogue")
            previous = b
        last = 0
        if sum(e.end - e.start for e in self.events) > 24.001:
            raise ValueError("Graphic duration budget exceeded")
        for e in self.events:
            if e.start < last or e.end > duration + 0.001:
                raise ValueError("Overlapping or out-of-range graphics")
            last = e.end
            speech = " ".join(
                c.text for c in cues if c.start < e.end and c.end > e.start
            )

            def numbers(value):
                return set(re.findall(r"\d+(?:[.,]\d+)*", value))

            for node in ET.fromstring("<g>" + e.svg + "</g>").iter("text"):
                if numbers(node.text or "") - numbers(speech):
                    raise ValueError("Unsupported number")
        return self


class Review(Schema):
    reason: str = Field(min_length=1, max_length=1400)
    drop: list[Annotated[int, Field(strict=True, ge=0, le=7)]] = Field(max_length=8)

    def apply(self, film):
        if len(set(self.drop)) != len(self.drop) or any(
            i >= len(film.events) for i in self.drop
        ):
            raise ValueError("Invalid event removal")
        return film.model_copy(
            update={
                "events": [e for i, e in enumerate(film.events) if i not in self.drop]
            }
        )
