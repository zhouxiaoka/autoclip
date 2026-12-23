"""Unified Frame Composition Protocol: ProtectedRegion & OccupiedRect (v1.8.2 Phase 2A).

Shared, unambiguous geometry & status contract consumed by:
  - Portrait/landscape framing (`framing_parts/evidence.py`, `ShotFramingState`)
  - HTML template overlay & packaging (`packaging_html.py`, `ac-template-sdk.js`)
  - Motion Kit (`ac-motion-kit.js`)
  - Style Clone (`layer_renderer.js`)
  - Smart template matching & AutoMotion
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal, Mapping, Sequence

ProtectedRegionKind = Literal[
    "face",
    "burned_caption",
    "nameplate_lower_third",
    "slide_or_demo",
    "subject",
]
ProtectedRegionSource = Literal[
    "framing_face",
    "framing_evidence",
    "burned_detector",
    "manual",
]
OccupiedRectKind = Literal["caption", "title", "badge", "decoration", "unknown"]
OccupiedRectsStatus = Literal["reported", "empty_unverified", "unsupported"]


@dataclass(frozen=True)
class ProtectedRegion:
    """Normalized [0, 1] protected region in either source or output canvas coordinates."""

    x: float
    y: float
    w: float
    h: float
    kind: ProtectedRegionKind
    confidence: float = 1.0
    source: ProtectedRegionSource = "framing_evidence"

    def __post_init__(self) -> None:
        if not (0.0 <= self.x <= 1.0 and 0.0 <= self.y <= 1.0):
            raise ValueError(f"ProtectedRegion origin out of [0,1]: ({self.x}, {self.y})")
        if not (self.w > 0.0 and self.h > 0.0):
            raise ValueError(f"ProtectedRegion size must be positive: ({self.w}, {self.h})")
        if not (0.0 <= self.confidence <= 1.0):
            raise ValueError(f"ProtectedRegion confidence out of [0,1]: {self.confidence}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "x": round(self.x, 4),
            "y": round(self.y, 4),
            "w": round(self.w, 4),
            "h": round(self.h, 4),
            "kind": self.kind,
            "confidence": round(self.confidence, 4),
            "source": self.source,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> ProtectedRegion:
        return cls(
            x=float(data["x"]),
            y=float(data["y"]),
            w=float(data["w"]),
            h=float(data["h"]),
            kind=data["kind"],
            confidence=float(data.get("confidence", 1.0)),
            source=data.get("source", "framing_evidence"),
        )


@dataclass(frozen=True)
class OccupiedRect:
    """Normalized [0, 1] rectangle occupied by a rendered overlay element on the output canvas."""

    x: float
    y: float
    w: float
    h: float
    kind: OccupiedRectKind = "unknown"
    slot: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "x": round(self.x, 4),
            "y": round(self.y, 4),
            "w": round(self.w, 4),
            "h": round(self.h, 4),
            "kind": self.kind,
            "slot": self.slot,
        }


@dataclass(frozen=True)
class OccupiedRectsReport:
    """Normalized occupiedRects result with anti-spoofing empty_unverified distinction."""

    status: OccupiedRectsStatus
    rects: tuple[OccupiedRect, ...]
    has_rendered_layers: bool

    def is_verified_clear(self) -> bool:
        """True only when occupiedRects was reliably reported (never on empty_unverified / unsupported)."""
        return self.status == "reported"

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "has_rendered_layers": self.has_rendered_layers,
            "rects": [r.to_dict() for r in self.rects],
        }


def project_source_region_to_canvas(
    rect: ProtectedRegion,
    *,
    crop_x: float,
    fraction: float,
    mode: Literal["crop", "fit"],
    source_w: int,
    source_h: int,
    canvas_w: int,
    canvas_h: int,
) -> ProtectedRegion | None:
    """Project a normalized source-frame ProtectedRegion into final output canvas [0, 1] coordinates.

    Returns ``None`` when the region is completely clipped outside the output frame.
    """
    del fraction  # derived exactly from source/canvas aspect ratios below
    sw_i, sh_i = max(1, int(source_w)), max(1, int(source_h))
    cw_i, ch_i = max(1, int(canvas_w)), max(1, int(canvas_h))
    cx = max(0.0, min(1.0, float(crop_x)))

    if mode == "fit":
        scale = min(cw_i / sw_i, ch_i / sh_i)
        fw, fh = sw_i * scale, sh_i * scale
        ox = (cw_i - fw) * 0.5
        oy = (ch_i - fh) * 0.5
        px1 = ox + rect.x * fw
        py1 = oy + rect.y * fh
        px2 = ox + (rect.x + rect.w) * fw
        py2 = oy + (rect.y + rect.h) * fh
    else:
        scale = max(cw_i / sw_i, ch_i / sh_i)
        sw, sh = sw_i * scale, sh_i * scale
        ox = (sw - cw_i) * cx
        oy = (sh - ch_i) * 0.5
        px1 = rect.x * sw - ox
        py1 = rect.y * sh - oy
        px2 = (rect.x + rect.w) * sw - ox
        py2 = (rect.y + rect.h) * sh - oy

    clamped_x1 = max(0.0, min(float(cw_i), px1))
    clamped_y1 = max(0.0, min(float(ch_i), py1))
    clamped_x2 = max(0.0, min(float(cw_i), px2))
    clamped_y2 = max(0.0, min(float(ch_i), py2))

    nx = clamped_x1 / cw_i
    ny = clamped_y1 / ch_i
    nw = (clamped_x2 - clamped_x1) / cw_i
    nh = (clamped_y2 - clamped_y1) / ch_i
    if nw <= 1e-4 or nh <= 1e-4:
        return None
    return ProtectedRegion(
        x=round(nx, 4),
        y=round(ny, 4),
        w=round(min(nw, 1.0 - nx), 4),
        h=round(min(nh, 1.0 - ny), 4),
        kind=rect.kind,
        confidence=rect.confidence,
        source=rect.source,
    )


def _infer_occupied_kind(raw_kind: str, slot: str) -> OccupiedRectKind:
    token = (raw_kind or slot or "").strip().lower()
    if token in ("caption", "title", "badge", "decoration"):
        return token  # type: ignore[return-value]
    if any(k in token for k in ("cap", "sub", "zh", "en", "lyric", "dialogue")):
        return "caption"
    if any(k in token for k in ("title", "hook", "head", "kicker", "deck", "headline")):
        return "title"
    if any(k in token for k in ("badge", "num", "topic", "speaker", "tag", "pill", "label", "nameplate")):
        return "badge"
    if any(k in token for k in ("prog", "brand", "sticker", "decor", "frame", "border", "back")):
        return "decoration"
    return "unknown"


def normalize_occupied_rects(
    raw: Sequence[Mapping[str, Any]] | None,
    *,
    canvas_w: int,
    canvas_h: int,
    has_rendered_layers: bool = True,
    hook_present: bool = True,
) -> OccupiedRectsReport:
    """Adapt Template SDK ({x,y,w,h}), Motion Kit ({x,y,width,height}), and pixel/norm coords.

    Critically distinguishes ``empty_unverified`` (hook returned ``[]`` while layers were rendered)
    from ``reported`` so empty hooks can never masquerade as zero-collision passes.
    """
    if not hook_present or raw is None:
        return OccupiedRectsReport(
            status="unsupported",
            rects=(),
            has_rendered_layers=has_rendered_layers,
        )

    cw = max(1.0, float(canvas_w))
    ch = max(1.0, float(canvas_h))
    normalized: list[OccupiedRect] = []

    for item in raw:
        if not isinstance(item, Mapping):
            continue
        try:
            rx = float(item.get("x", item.get("left", 0.0)))
            ry = float(item.get("y", item.get("top", 0.0)))
            rw = float(item["w"] if "w" in item else item["width"])
            rh = float(item["h"] if "h" in item else item["height"])
        except (KeyError, TypeError, ValueError):
            continue
        if rw <= 0.0 or rh <= 0.0:
            continue

        # Detect pixel vs already-normalized [0, 1] coordinates
        is_pixel = rx > 1.05 or ry > 1.05 or rw > 1.05 or rh > 1.05 or (rx + rw) > 1.05 or (ry + rh) > 1.05
        if is_pixel:
            nx1 = max(0.0, min(1.0, rx / cw))
            ny1 = max(0.0, min(1.0, ry / ch))
            nx2 = max(nx1, min(1.0, (rx + rw) / cw))
            ny2 = max(ny1, min(1.0, (ry + rh) / ch))
        else:
            nx1 = max(0.0, min(1.0, rx))
            ny1 = max(0.0, min(1.0, ry))
            nx2 = max(nx1, min(1.0, rx + rw))
            ny2 = max(ny1, min(1.0, ry + rh))

        nw, nh = nx2 - nx1, ny2 - ny1
        if nw <= 1e-4 or nh <= 1e-4:
            continue
        slot = str(item.get("slot") or item.get("id") or "").strip()
        kind = _infer_occupied_kind(str(item.get("kind") or ""), slot)
        normalized.append(OccupiedRect(x=nx1, y=ny1, w=nw, h=nh, kind=kind, slot=slot))

    if normalized:
        return OccupiedRectsReport(
            status="reported",
            rects=tuple(normalized),
            has_rendered_layers=has_rendered_layers,
        )
    if has_rendered_layers:
        return OccupiedRectsReport(
            status="empty_unverified",
            rects=(),
            has_rendered_layers=True,
        )
    return OccupiedRectsReport(
        status="reported",
        rects=(),
        has_rendered_layers=False,
    )
