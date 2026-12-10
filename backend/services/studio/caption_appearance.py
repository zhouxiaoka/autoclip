"""Unified CaptionAppearance preset contract shared by ASS, HTML templates, and StudioEditor."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

CaptionFontPreset = Literal["default", "sans", "serif", "rounded"]
CaptionSizePreset = Literal["small", "medium", "large"]
CaptionColorPreset = Literal["classic_white", "cinema_yellow", "high_contrast", "warm_gold"]
CaptionPositionPreset = Literal["upper", "bottom", "lower"]


class CaptionAppearance(BaseModel):
    """Minimalist 4-axis caption appearance preset (progressive disclosure, zero parameter wall)."""

    model_config = ConfigDict(extra="forbid")

    font_preset: CaptionFontPreset = "default"
    size_preset: CaptionSizePreset = "medium"
    color_preset: CaptionColorPreset = "classic_white"
    position_preset: CaptionPositionPreset = "bottom"

    def is_default(self) -> bool:
        return (
            self.font_preset == "default"
            and self.size_preset == "medium"
            and self.color_preset == "classic_white"
            and self.position_preset == "bottom"
        )

    def to_fill_dict(self) -> dict[str, str] | None:
        if self.is_default():
            return None
        return {
            "font_preset": self.font_preset,
            "size_preset": self.size_preset,
            "color_preset": self.color_preset,
            "position_preset": self.position_preset,
        }


@dataclass(frozen=True)
class ResolvedCaptionAppearance:
    font_preset: CaptionFontPreset
    size_preset: CaptionSizePreset
    color_preset: CaptionColorPreset
    position_preset: CaptionPositionPreset
    is_default: bool
    ass_font_override: str | None
    size_scale: float
    ass_primary: str
    ass_outline_colour: str
    ass_back_colour: str
    ass_border_style: int
    position_offset_frac: float
    css_font_family: str | None
    css_color: str
    css_bg: str | None
    css_translate_y_px: int


_FONT_ASS_MAP: dict[CaptionFontPreset, str | None] = {
    "default": None,
    "sans": "Noto Sans CJK SC",
    "serif": "Noto Serif CJK SC",
    "rounded": "PingFang SC",
}

_FONT_CSS_MAP: dict[CaptionFontPreset, str | None] = {
    "default": None,
    "sans": '"Noto Sans CJK SC", "PingFang SC", "Microsoft YaHei", system-ui, sans-serif',
    "serif": '"Noto Serif SC", "Noto Serif CJK SC", "Songti SC", Georgia, serif',
    "rounded": '"PingFang SC", "Hiragino Maru Gothic ProN", "Arial Rounded MT Bold", "Microsoft YaHei", sans-serif',
}

_SIZE_SCALE_MAP: dict[CaptionSizePreset, float] = {
    "small": 0.86,
    "medium": 1.0,
    "large": 1.16,
}

# ASS colours are &HAABBGGRR
_COLOR_MAP: dict[CaptionColorPreset, tuple[str, str, str, int, str, str | None]] = {
    "classic_white": ("&H00FFFFFF", "&H00000000", "&H80000000", 1, "#FFFFFF", None),
    "cinema_yellow": ("&H004CE0FF", "&H00000000", "&H80000000", 1, "#FFE04C", None),
    "high_contrast": ("&H00FFFFFF", "&H20101012", "&H20101012", 3, "#FFFFFF", "rgba(12, 13, 16, 0.84)"),
    "warm_gold": ("&H0066D2FF", "&H000A141E", "&H80000000", 1, "#FFD266", None),
}

_POSITION_OFFSET_MAP: dict[CaptionPositionPreset, tuple[float, int]] = {
    "upper": (-0.10, -140),
    "bottom": (0.0, 0),
    "lower": (0.045, 72),
}


def coerce_caption_appearance(value: CaptionAppearance | dict[str, Any] | None) -> CaptionAppearance:
    if isinstance(value, CaptionAppearance):
        return value
    if isinstance(value, dict):
        return CaptionAppearance.model_validate(value)
    return CaptionAppearance()


def resolve_caption_appearance(value: CaptionAppearance | dict[str, Any] | None) -> ResolvedCaptionAppearance:
    model = coerce_caption_appearance(value)
    ass_primary, ass_outline, ass_back, ass_border_style, css_color, css_bg = _COLOR_MAP[model.color_preset]
    pos_frac, pos_px = _POSITION_OFFSET_MAP[model.position_preset]
    return ResolvedCaptionAppearance(
        font_preset=model.font_preset,
        size_preset=model.size_preset,
        color_preset=model.color_preset,
        position_preset=model.position_preset,
        is_default=model.is_default(),
        ass_font_override=_FONT_ASS_MAP[model.font_preset],
        size_scale=_SIZE_SCALE_MAP[model.size_preset],
        ass_primary=ass_primary,
        ass_outline_colour=ass_outline,
        ass_back_colour=ass_back,
        ass_border_style=ass_border_style,
        position_offset_frac=pos_frac,
        css_font_family=_FONT_CSS_MAP[model.font_preset],
        css_color=css_color,
        css_bg=css_bg,
        css_translate_y_px=pos_px,
    )


def build_html_caption_css(value: CaptionAppearance | dict[str, Any] | None) -> str:
    """Build a scoped CSS override block for HTML overlay templates (#cap / .ac-mk-caption).

    Returns an empty string for the default preset so untouched templates remain pixel-identical.
    """
    resolved = resolve_caption_appearance(value)
    if resolved.is_default:
        return ""

    container_rules: list[str] = []
    text_rules: list[str] = []
    transforms: list[str] = []

    if resolved.css_font_family:
        text_rules.append(f"font-family: {resolved.css_font_family} !important;")
    if resolved.css_translate_y_px != 0:
        transforms.append(f"translateY({resolved.css_translate_y_px}px)")
    if resolved.size_scale != 1.0:
        transforms.append(f"scale({resolved.size_scale:.2f})")
        container_rules.append("transform-origin: center center !important;")
    if transforms:
        container_rules.append(f"transform: {' '.join(transforms)} !important;")
    if resolved.color_preset != "classic_white":
        text_rules.append(f"color: {resolved.css_color} !important;")
    if resolved.css_bg:
        container_rules.append(
            f"background: {resolved.css_bg} !important; "
            "padding: 10px 22px !important; border-radius: 12px !important; "
            "box-shadow: 0 4px 18px rgba(0,0,0,0.35) !important;"
        )

    blocks: list[str] = []
    if container_rules:
        joined = " ".join(container_rules)
        blocks.append(f"#cap, .ac-mk-caption {{ {joined} }}")
    if text_rules:
        joined = " ".join(text_rules)
        blocks.append(f"#cap, #cap *, .ac-mk-caption, .ac-mk-caption-line, .ac-mk-caption-word {{ {joined} }}")
    return "\n".join(blocks)
