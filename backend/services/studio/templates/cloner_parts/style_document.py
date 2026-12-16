"""Editable template source. Only the compatibility adapter knows flat caption names."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .caption_spec import CaptionStyleSpec
from .font_fit import FACES

SOURCE_FILE = "style-source.json"
SCALES = {"S": 0.88, "M": 1.0, "L": 1.15}


class TextLayer(BaseModel):
    """Target content slot, independent of reference text and clip duration."""

    model_config = ConfigDict(extra="forbid")
    role: Literal["title", "kicker"]
    align: Literal["left", "center", "right"] = "center"
    y: float = Field(ge=0.04, le=0.94)
    width: float = Field(default=0.84, ge=0.06, le=0.94)
    size: int = Field(default=76, ge=22, le=180)
    color: str = Field(default="#FFFFFF", pattern=r"^#[0-9a-fA-F]{6}$")
    plate: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")
    italic: bool = False
    width_scale: float = Field(default=1, ge=0.55, le=1.25)
    track_em: float = Field(default=0, ge=-0.05, le=0.25)
    uppercase: bool = False
    stroke_px: int = Field(default=0, ge=0, le=12)
    weight: int = Field(default=800, ge=100, le=900)
    family: Literal["sans", "serif", "mono"] = "sans"


class StyleSettings(BaseModel):
    layers: list[TextLayer] = Field(default_factory=list, max_length=2)
    emoji_policy: Literal["auto", "explicit"] = "auto"

    @field_validator("layers")
    @classmethod
    def unique_roles(cls, layers):
        if len({layer.role for layer in layers}) != len(layers):
            raise ValueError("Each content slot can only appear once")
        return layers

    model_config = ConfigDict(extra="forbid")
    name_zh: str = Field(default="灵感风格", min_length=1, max_length=24)
    name_en: str = Field(default="Custom Vibe", min_length=1, max_length=28)
    desc_zh: str = Field(default="从参考视频克隆的自定义模板", max_length=120)
    desc_en: str = Field(
        default="Custom style cloned from reference video", max_length=120
    )
    matched_frames: int = Field(default=0, ge=0, le=6)
    emoji_position: Literal["none", "above", "below"] = "none"
    header_style: Literal[
        "none", "pill_hook", "issue_line", "kpi_pill", "serif_title"
    ] = "none"
    font_style: Literal["sans", "serif", "condensed"] = "sans"
    font_scale: Literal["S", "M", "L"] = "M"
    depth_enabled: bool = False
    grain_enabled: bool = False
    vignette_strength: float = Field(default=0.45, ge=0.0, le=0.85)
    category: Literal["general", "knowledge", "interview", "gaming"] = "general"


# Simple aliases are bidirectional. Presets and derived fields are handled separately.
_FIELDS = {
    "caption_px": ("font", "size_px"),
    "matched_face": ("font", "family"),
    "caption_script": ("font", "script"),
    "text_color": ("fill", "text_color"),
    "accent_color": ("fill", "accent_color"),
    "uppercase": ("fill", "uppercase"),
    "stroke_px": ("stroke", "width_px"),
    "caption_align": ("geometry", "align"),
    "caption_y": ("geometry", "anchor_y"),
    "caption_width": ("geometry", "max_width_ratio"),
    "caption_rows": ("geometry", "max_rows"),
    "tilt_deg": ("geometry", "tilt_deg"),
    "angle_pattern": ("geometry", "angles"),
    "emphasis_scale": ("motion", "emphasis_scale"),
}
_ENTRIES = {
    "pop": "spring_pop",
    "slam": "kinetic_slam",
    "blur_in": "blur_in",
    "fade": "serif_focus",
    "none": "karaoke_pill",
}


def _paint(spec: CaptionStyleSpec) -> str:
    bg = spec.backdrop
    if bg.mode == "card":
        return "white_box" if bg.color == "#FFFFFF" else "black_box"
    if bg.mode == "none" and spec.motion.emphasis_mode == "word_box":
        return "word_box"
    if bg.mode in ("line", "word"):
        return bg.mode + "_box"
    return "highlight" if spec.motion.emphasis_mode == "word_color" else "plain"


class StyleDocument(BaseModel):
    """Revision and disk format. The old blueprint is only an input/output projection."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    schema_version: Literal[2]

    @field_validator("schema_version", mode="before")
    @classmethod
    def upgrade_source(cls, version):
        # v1 has no layers or measured curve. Their empty defaults are lossless.
        return 2 if type(version) is int and version == 1 else version

    settings: StyleSettings
    caption: CaptionStyleSpec

    @classmethod
    def from_blueprint(cls, bp):
        fields = bp.model_dump(include=set(StyleSettings.model_fields))
        spec = bp.resolved_caption_spec()
        return cls(schema_version=2, settings=StyleSettings(**fields), caption=spec)

    def blueprint(self):
        from ..cloner import StyleBlueprint

        spec = self.caption.normalized()
        flat = {
            k: getattr(getattr(spec, axis), field)
            for k, (axis, field) in _FIELDS.items()
        }
        return StyleBlueprint(
            **self.settings.model_dump(),
            **flat,
            caption_spec=spec,
            glow_px=spec.glow.radius_px if spec.glow.enabled else 0,
            caption_paint=_paint(spec),
            caption_motion=_ENTRIES[spec.motion.entry],
        )

    def apply(self, changes: dict[str, Any]) -> StyleDocument:
        """Convert legacy patches or full responses once. Explicit nested edits win."""
        bp = self.blueprint()
        old = bp.model_dump()
        delta = {
            k: v
            for k, v in changes.items()
            if k in old and k != "caption_spec" and v != old[k]
        }
        data = self.caption.model_dump()
        nested = changes.get("caption_spec") or {}
        patches = {}
        for axis, fields in data.items():
            if axis in nested:
                patches[axis] = {
                    k: v
                    for k, v in nested[axis].items()
                    if k in fields and fields[k] != v
                }
        if "font_scale" in delta and "caption_px" not in delta:
            ratio = SCALES[delta["font_scale"]] / SCALES[bp.font_scale]
            delta["caption_px"] = max(32, min(120, round(bp.caption_px * ratio)))
        # Validate legacy enums and reuse the import adapter for paint, motion and angles.
        from ..cloner import StyleBlueprint

        legacy = StyleBlueprint.model_validate(
            {**old, **delta, "caption_spec": None}
        ).normalized()
        preset = legacy.resolved_caption_spec()
        for key, (axis, field) in _FIELDS.items():
            if key in delta:
                data[axis][field] = getattr(legacy, key)
        if "caption_paint" in delta:
            data["backdrop"] = preset.backdrop.model_dump()
            data["motion"]["emphasis_mode"] = preset.motion.emphasis_mode
        if "caption_motion" in delta:
            data["motion"]["entry"] = preset.motion.entry
            data["motion"]["curve"] = []
        if "angle_pattern" in delta or "tilt_deg" in delta:
            data["geometry"]["angle_pattern"] = preset.geometry.angle_pattern
        if "glow_px" in delta:
            glow = data["glow"]
            glow.update(radius_px=legacy.glow_px, enabled=legacy.glow_px > 0)
            if legacy.glow_px and not glow["strength"]:
                glow["strength"] = 1.0
        if "entry" in patches.get("motion", {}):
            data["motion"]["curve"] = []
        if "emoji_position" in delta:
            data["motion"]["emoji_sides"] = []
        if "accent_color" in delta or "accent_color" in patches.get("fill", {}):
            data["fill"].update(accent_cycle=[], follow_row=False)
        if "caption_motion" in delta or "entry" in patches.get("motion", {}):
            data["motion"].update(word_pop_ms=0, tilt_delta_deg=0, emoji_delay_ms=0, emoji_pop_ms=0)
        for axis, patch in patches.items():
            data[axis].update(patch)
        bg = data["backdrop"]
        if (
            "color" in patches.get("backdrop", {})
            and "follow_accent" not in patches["backdrop"]
        ):
            bg["follow_accent"] = False
        if bg["follow_accent"]:
            bg["color"] = data["fill"]["accent_color"]
        font = data["font"]
        if font["family"] in FACES:
            font["weight"] = FACES[font["family"]][1]
        return StyleDocument.from_blueprint(
            legacy.model_copy(
                update={"caption_spec": CaptionStyleSpec.model_validate(data)}
            )
        )
