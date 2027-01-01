"""Deterministic Mode 2 (in-frame transparent overlay) layout solver & V3 style token extractor.

Pure geometry + local template metadata parsing. Never calls an LLM or network.
"""
from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal

from . import ink_render

_HEX6_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
_HEX3_RE = re.compile(r"^#([0-9a-fA-F])([0-9a-fA-F])([0-9a-fA-F])$")
_FFMPEG_HEX_RE = re.compile(r"^0x([0-9a-fA-F]{6})(?:@[0-9.]+)?$", re.IGNORECASE)
_CSS_VAR_RE = re.compile(r"--([a-zA-Z0-9_-]+)\s*:\s*([^;}{]+);")
_CSS_COLOR_RE = re.compile(r"(?<![a-zA-Z0-9-])color\s*:\s*(#[0-9a-fA-F]{3,6})\b", re.IGNORECASE)
_CSS_BG_RE = re.compile(r"background(?:-color)?\s*:\s*(#[0-9a-fA-F]{3,6})\b", re.IGNORECASE)
_CSS_FONT_RE = re.compile(r"font-family\s*:\s*([^;}{]+);", re.IGNORECASE)


@dataclass(frozen=True)
class NormRect:
    x: float
    y: float
    w: float
    h: float

    @property
    def right(self) -> float:
        return self.x + self.w

    @property
    def bottom(self) -> float:
        return self.y + self.h

    @property
    def cx(self) -> float:
        return self.x + self.w * 0.5

    def intersects(self, other: NormRect, *, margin: float = 0.0) -> bool:
        return not (
            self.right + margin <= other.x
            or other.right + margin <= self.x
            or self.bottom + margin <= other.y
            or other.bottom + margin <= self.y
        )


@dataclass(frozen=True)
class OverlayBox:
    x: float
    y: float
    w: float
    h: float
    placement: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "x": round(self.x, 4),
            "y": round(self.y, 4),
            "w": round(self.w, 4),
            "h": round(self.h, 4),
            "placement": self.placement,
        }

    def to_rect(self) -> NormRect:
        return NormRect(self.x, self.y, self.w, self.h)


def _coerce_rect(item: Any) -> NormRect | None:
    if item is None:
        return None
    if isinstance(item, NormRect):
        return item if item.w > 0 and item.h > 0 else None
    if isinstance(item, dict):
        if isinstance(item.get("bounds"), dict):
            return _coerce_rect(item["bounds"])
        try:
            if "left" in item or "right" in item or "top" in item or "bottom" in item:
                left = float(item.get("left", item.get("x", 0.0)))
                top = float(item.get("top", item.get("y", 0.0)))
                right = float(item.get("right", left + float(item.get("w", 0.0))))
                bottom = float(item.get("bottom", top + float(item.get("h", 0.0))))
                x, y, w, h = left, top, right - left, bottom - top
            else:
                x = float(item.get("x", 0.0))
                y = float(item.get("y", 0.0))
                w = float(item.get("w", 0.0))
                h = float(item.get("h", 0.0))
        except (TypeError, ValueError):
            return None
        if w <= 0 or h <= 0:
            return None
        x0 = max(0.0, min(1.0, x))
        y0 = max(0.0, min(1.0, y))
        return NormRect(x0, y0, min(1.0 - x0, w), min(1.0 - y0, h))
    # Pydantic Rect or object with x, y, w, h attributes
    try:
        x = float(getattr(item, "x"))
        y = float(getattr(item, "y"))
        w = float(getattr(item, "w"))
        h = float(getattr(item, "h"))
    except (AttributeError, TypeError, ValueError):
        return None
    if w <= 0 or h <= 0:
        return None
    x0 = max(0.0, min(1.0, x))
    y0 = max(0.0, min(1.0, y))
    return NormRect(x0, y0, min(1.0 - x0, w), min(1.0 - y0, h))


def extract_framing_geometry(
    enriched_scenes: Sequence[Any],
) -> tuple[list[NormRect], list[NormRect]]:
    """Extract normalized subject/face boxes and protected regions from `ShotFramingState.to_dict()`.

    Reads `subject_union` (`{left, top, right, bottom}` or `{x, y, w, h}`), `protected_regions`,
    and optional `face_boxes` emitted on each scene's `shot_states`.
    """
    face_boxes: list[NormRect] = []
    protected: list[NormRect] = []
    for sc in enriched_scenes or ():
        if not isinstance(sc, dict):
            continue
        for st_row in sc.get("shot_states") or ():
            if not isinstance(st_row, dict):
                continue
            su = _coerce_rect(st_row.get("subject_union"))
            if su is not None:
                face_boxes.append(su)
            for fb in st_row.get("face_boxes") or ():
                rect = _coerce_rect(fb)
                if rect is not None:
                    face_boxes.append(rect)
            for reg in st_row.get("protected_regions") or ():
                rect = _coerce_rect(reg)
                if rect is not None:
                    protected.append(rect)
    return face_boxes, protected


def extract_template_slot_blockers(
    template_id: str | None,
    aspect: Literal["portrait", "landscape"],
) -> list[NormRect]:
    """Derive conservative normalized caption/hook slot blockers from a raw HTML template's `template.yaml`.

    Used when the original plate was rendered with a template outside `ink_render.THEMES` so
    Mode 2 overlay placement still avoids that raw template's native caption/hook slots.
    """
    tid = str(template_id or "").strip()
    if not tid or tid in ("classic", "none"):
        return []
    try:
        from backend.services.studio.templates import registry as template_registry

        if not template_registry.is_html_template(tid):
            return []
        folder = template_registry.resolve_dir(tid)
        yaml_path = folder / "template.yaml"
        if not yaml_path.is_file():
            return []
        import yaml

        raw_yaml = yaml.safe_load(yaml_path.read_text(encoding="utf-8", errors="ignore")) or {}
        if not isinstance(raw_yaml, dict):
            return []
        overlay_px = (raw_yaml.get("canvas") or {}).get("overlay_px") or (
            [1920, 1080] if aspect == "landscape" else [1080, 1920]
        )
        cw = max(1.0, float(overlay_px[0]))
        ch = max(1.0, float(overlay_px[1]))
        slots = (raw_yaml.get("overlay") or {}).get("slots") or {}
        if not isinstance(slots, dict):
            return []
        blockers: list[NormRect] = []
        sub = slots.get("subtitle")
        if isinstance(sub, dict) and sub.get("top") is not None:
            top_n = max(0.0, min(0.95, float(sub["top"]) / ch))
            # Reserve full-width band covering subtitle lines (conservative 16% height).
            h_n = min(1.0 - top_n, 0.18 if aspect == "portrait" else 0.16)
            if h_n > 0.02:
                blockers.append(NormRect(0.04, top_n, 0.92, h_n))
        hook = slots.get("hook")
        if isinstance(hook, dict) and hook.get("top") is not None:
            top_n = max(0.0, min(0.95, float(hook["top"]) / ch))
            h_n = min(1.0 - top_n, 0.14)
            if h_n > 0.02:
                blockers.append(NormRect(0.04, top_n, 0.92, h_n))
        for g in slots.get("gloss") or ():
            if isinstance(g, dict) and g.get("top") is not None:
                top_n = max(0.0, min(0.95, float(g["top"]) / ch))
                left_n = max(0.0, min(0.95, float(g.get("left", 0.0)) / cw))
                w_n = max(0.10, min(1.0 - left_n, float(g.get("width", cw * 0.4)) / cw))
                h_n = min(1.0 - top_n, 0.10)
                if h_n > 0.02:
                    blockers.append(NormRect(left_n, top_n, w_n, h_n))
        return blockers
    except Exception:  # noqa: BLE001 - unreadable template metadata must not crash Mode 2
        return []


def solve_safe_overlay_box(
    *,
    aspect: Literal["portrait", "landscape"],
    face_boxes: Sequence[Any] = (),
    caption_safe_rect: Any = None,
    occupied_rects: Sequence[Any] = (),
    has_framing_state: bool = True,
    margin: float = 0.02,
) -> OverlayBox | None:
    """Solve a non-overlapping normalized box for Mode 2 transparent in-frame overlay.

    Guardrails:
    - Portrait (`9:16`):
      - With `ShotFramingState`: prefers top headroom band `y in [0.06, 0.34]`, then falls
        back to a chest/shoulder compact capsule `y in [0.56, 0.72]` strictly satisfying
        `top >= max(face.bottom) + 0.04` and `bottom <= caption_top - 0.03`.
      - Without `ShotFramingState`: only allows conservative top mini-card `y in [0.06, 0.24]`.
    - Landscape (`16:9`):
      - With `ShotFramingState`: prefers side opposite the speaker, then top-right / top-left
        compact corner cards (`w <= 0.36, h <= 0.26`).
      - Without `ShotFramingState`: only allows conservative top-right / top-left corner
        mini-cards (`w <= 0.36, h <= 0.26`).
    - Every candidate strictly avoids `face_boxes`, `caption_safe_rect`, and `occupied_rects`.
    - Returns `None` if no safe zone exists (caller falls back to Mode 1 cutaway).
    """
    faces = [r for r in (_coerce_rect(f) for f in face_boxes) if r is not None]
    caption = _coerce_rect(caption_safe_rect)
    occupied = [r for r in (_coerce_rect(o) for o in occupied_rects) if r is not None]
    blockers = [*faces, *occupied]
    if caption is not None:
        blockers.append(caption)

    caption_top = caption.y if caption is not None else (0.76 if aspect == "portrait" else 0.84)

    def _is_clear(box: OverlayBox, *, extra_face_margin: float = 0.0) -> bool:
        rect = box.to_rect()
        if rect.x < 0.03 or rect.y < 0.03 or rect.right > 0.97 or rect.bottom > 0.97:
            return False
        if rect.w < 0.24 or rect.h < 0.12:
            return False
        for f in faces:
            if rect.intersects(f, margin=max(margin, extra_face_margin)):
                return False
        for o in occupied:
            if rect.intersects(o, margin=margin):
                return False
        if caption is not None and rect.intersects(caption, margin=margin):
            return False
        return True

    candidates: list[OverlayBox] = []
    if aspect == "portrait":
        if has_framing_state:
            # 1) Priority 1: Upper headroom band y in [0.06, 0.28] (best gesture avoidance:
            #    stays cleanly above the speaker's head & raised hands, >= 0.04 above face.top).
            top_y = 0.06
            max_bottom = min(0.28, caption_top - 0.03)
            if faces:
                min_face_top = min(f.y for f in faces)
                if min_face_top > top_y + 0.14:
                    max_bottom = min(max_bottom, min_face_top - 0.04)
                else:
                    max_bottom = 0.0
            top_h = max_bottom - top_y
            if top_h >= 0.12:
                candidates.append(OverlayBox(0.06, top_y, 0.88, min(0.22, top_h), "portrait_top"))

            # 2) Priority 2: Compact, slimmer chest / shoulder capsule y in [0.58, 0.71]
            #    (strictly top >= face_box.bottom + 0.04 and bottom <= caption_safe_rect.top - 0.03,
            #    narrower width/height to minimize overlap with raised hand gestures).
            min_chest_top = 0.58
            if faces:
                min_chest_top = max(min_chest_top, max(f.bottom for f in faces) + 0.04)
            max_chest_bottom = min(0.71, caption_top - 0.03)
            chest_h = max_chest_bottom - min_chest_top
            if chest_h >= 0.12:
                candidates.append(
                    OverlayBox(0.10, min_chest_top, 0.80, min(0.13, chest_h), "portrait_chest_capsule")
                )
        else:
            # Conservative no-ShotFramingState fallback: top mini-card y in [0.06, 0.24]
            max_bottom = min(0.24, caption_top - 0.03)
            if max_bottom - 0.06 >= 0.14:
                candidates.append(
                    OverlayBox(0.08, 0.06, 0.84, min(0.18, max_bottom - 0.06), "portrait_top_conservative")
                )
    else:
        # 16:9 landscape
        if has_framing_state and faces:
            avg_cx = sum(f.cx for f in faces) / len(faces)
            side_h = min(0.56, max(0.24, caption_top - 0.13))
            if avg_cx <= 0.50:
                candidates.append(OverlayBox(0.56, 0.10, 0.39, side_h, "landscape_side_right"))
                candidates.append(OverlayBox(0.05, 0.10, 0.39, side_h, "landscape_side_left"))
            else:
                candidates.append(OverlayBox(0.05, 0.10, 0.39, side_h, "landscape_side_left"))
                candidates.append(OverlayBox(0.56, 0.10, 0.39, side_h, "landscape_side_right"))
        # Corner mini-cards (both primary fallback and conservative no-ShotFramingState fallback):
        # strictly w <= 0.36, h <= 0.26
        corner_h = min(0.26, max(0.16, caption_top - 0.10))
        candidates.append(OverlayBox(0.59, 0.07, 0.36, corner_h, "landscape_corner_top_right"))
        candidates.append(OverlayBox(0.05, 0.07, 0.36, corner_h, "landscape_corner_top_left"))

    for cand in candidates:
        if _is_clear(cand):
            return cand
    return None


def _normalize_hex(raw: str | None) -> str | None:
    if not raw:
        return None
    text = str(raw).strip().strip("'\"")
    if _HEX6_RE.match(text):
        return text.upper()
    m3 = _HEX3_RE.match(text)
    if m3:
        return ("#" + "".join(ch * 2 for ch in m3.groups())).upper()
    mff = _FFMPEG_HEX_RE.match(text)
    if mff:
        return ("#" + mff.group(1)).upper()
    return None


def _luminance(hex_color: str) -> float:
    rgb = [int(hex_color[i : i + 2], 16) / 255.0 for i in (1, 3, 5)]
    linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
    return sum(c * w for c, w in zip(linear, (0.2126, 0.7152, 0.0722))) + 0.05


def _contrast(a: str, b: str) -> float:
    ratio = _luminance(a) / _luminance(b)
    return max(ratio, 1.0 / ratio)


def _map_installed_font(raw_css: str | None, fallback: str) -> str:
    text = str(raw_css or "").lower()
    if "anton" in text or "bebas" in text or "impact" in text or "oswald" in text:
        return "Anton"
    if "serif" in text and "sans-serif" not in text.split(",")[0]:
        return "Instrument Serif"
    if "inter" in text or "sans" in text:
        return "Inter Tight"
    return fallback


def extract_template_style_tokens(template_id: str | None, aspect: Literal["portrait", "landscape"]) -> dict[str, Any]:
    """Extract real palette & font tokens for built-in and V3 user-installed templates.

    Inspects the actual template folder (`template.yaml` + `style.css`) before falling back
    to `editorial` / `editorial_landscape`, so V3 templates inherit their own accent/ink/font.
    """
    tid = str(template_id or "").strip()
    fallback_id = "editorial_landscape" if aspect == "landscape" else "editorial"
    base_ink, base_paper, base_foil, base_display = ink_render.THEMES.get(
        tid,
        ink_render.THEMES[fallback_id],
    )
    if tid in ink_render.THEMES:
        return {
            "ink": base_ink,
            "paper": base_paper,
            "foil": base_foil,
            "display": base_display,
            "body": "Inter Tight",
            "source_template": tid,
        }

    ink = base_ink
    paper = base_paper
    foil = base_foil
    display = base_display
    body = "Inter Tight"
    source_template = fallback_id

    if tid and tid not in ("classic", "none"):
        try:
            from backend.services.studio.templates import registry as template_registry

            if template_registry.is_html_template(tid):
                folder = template_registry.resolve_dir(tid)
                source_template = tid
                # 1) Parse template.yaml scrim / progress_bar colors
                yaml_path = folder / "template.yaml"
                if yaml_path.is_file():
                    import yaml

                    raw_yaml = yaml.safe_load(yaml_path.read_text(encoding="utf-8", errors="ignore")) or {}
                    base_cfg = raw_yaml.get("base") if isinstance(raw_yaml, dict) else {}
                    if isinstance(base_cfg, dict):
                        scrim_col = _normalize_hex((base_cfg.get("scrim") or {}).get("color"))
                        if scrim_col:
                            ink = scrim_col
                        bar_col = _normalize_hex((base_cfg.get("progress_bar") or {}).get("color"))
                        if bar_col:
                            foil = bar_col

                # 2) Parse style.css custom properties & primary colors/fonts
                css_path = folder / "style.css"
                if css_path.is_file():
                    css_text = css_path.read_text(encoding="utf-8", errors="ignore")
                    css_vars = {k.lower(): v.strip() for k, v in _CSS_VAR_RE.findall(css_text)}
                    for var_key, var_val in css_vars.items():
                        hx = _normalize_hex(var_val)
                        if not hx:
                            continue
                        if any(tok in var_key for tok in ("accent", "highlight", "brand", "foil", "primary")):
                            foil = hx
                        elif any(tok in var_key for tok in ("bg", "surface", "panel", "card", "ink")):
                            ink = hx
                        elif any(tok in var_key for tok in ("text", "fg", "paper", "foreground")):
                            paper = hx

                    # Fallback to direct CSS color / background rules if vars didn't override
                    if foil == base_foil:
                        # Look for non-white/non-black vibrant accent colors in style.css
                        for col_raw in _CSS_COLOR_RE.findall(css_text):
                            hx = _normalize_hex(col_raw)
                            if hx and hx not in ("#FFFFFF", "#000000", "#F4EFE6") and _contrast(ink, hx) >= 3.0:
                                foil = hx
                                break
                    if ink == base_ink:
                        for bg_raw in _CSS_BG_RE.findall(css_text):
                            hx = _normalize_hex(bg_raw)
                            if hx and _luminance(hx) < 0.35:
                                ink = hx
                                break
                    font_matches = _CSS_FONT_RE.findall(css_text)
                    if font_matches:
                        display = _map_installed_font(font_matches[0], base_display)
        except Exception:  # noqa: BLE001 - unreadable user template falls back safely
            pass

    # Guarantee readable high-contrast overlay card colors
    if _contrast(ink, paper) < 4.5:
        paper = "#F7F4EC" if _luminance(ink) < 0.3 else "#141418"
    if _contrast(ink, foil) < 3.0:
        foil = "#F2D98C" if _luminance(ink) < 0.3 else "#B45309"

    return {
        "ink": ink,
        "paper": paper,
        "foil": foil,
        "display": display,
        "body": body,
        "source_template": source_template,
    }
