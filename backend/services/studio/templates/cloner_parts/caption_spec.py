"""7-axis orthogonal CaptionStyleSpec IR for Style Clone v3.

Separates typography, fill, stroke, glow, backdrop, geometry, and motion into
independent primitives while preserving 100% backward compatibility with legacy
flat StyleBlueprint JSON payloads.
"""
from __future__ import annotations

import re
from itertools import pairwise
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

_HEX_RE = re.compile(r'^#[0-9A-Fa-f]{6}$')


def _norm_hex(value: Any, default: str) -> str:
    text = value.strip() if isinstance(value, str) else default
    return text.upper() if _HEX_RE.match(text) else default


class CaptionFontSpec(BaseModel):
    model_config = ConfigDict(extra='ignore')
    italic: bool = False
    family: str = Field(default='', max_length=32)
    weight: int = Field(default=900, ge=100, le=900)
    script: Literal['latin', 'cjk', 'mixed'] = 'mixed'
    size_px: int = Field(default=50, ge=32, le=120)


class CaptionFillSpec(BaseModel):
    model_config = ConfigDict(extra='ignore')
    text_color: str = '#FFFFFF'
    accent_color: str = '#FFE548'
    follow_row: bool = False
    accent_cycle: list[Annotated[str, Field(pattern=r'^#[0-9a-fA-F]{6}$')]] = Field(default_factory=list, max_length=6)
    uppercase: bool = False


class CaptionStrokeSpec(BaseModel):
    model_config = ConfigDict(extra='ignore')
    width_px: int = Field(default=5, ge=0, le=12)
    color: str = '#090909'


class CaptionGlowSpec(BaseModel):
    model_config = ConfigDict(extra='ignore')
    enabled: bool = False
    color: str = '#FFFFFF'
    radius_px: int = Field(default=0, ge=0, le=32)
    strength: float = Field(default=1.0, ge=0.0, le=2.0)


class CaptionBackdropSpec(BaseModel):
    model_config = ConfigDict(extra='ignore')
    mode: Literal['none', 'word', 'line', 'card'] = 'none'
    color: str = ''
    follow_accent: bool = False
    radius_px: int = Field(default=0, ge=0, le=48)
    pad_x: float = Field(default=0.20, ge=0.0, le=1.0)
    pad_y: float = Field(default=0.12, ge=0.0, le=1.0)


class CaptionGeometrySpec(BaseModel):
    align: Literal['left', 'center', 'right'] = 'center'
    model_config = ConfigDict(extra='ignore')
    anchor_y: float = Field(default=0.75, ge=0.35, le=0.90)
    max_width_ratio: float = Field(default=0.84, ge=0.45, le=0.92)
    max_rows: Literal[1, 2] = 2
    line_height: float = Field(default=1.14, ge=1.0, le=1.6)
    angle_pattern: Literal['none', 'fixed', 'alternating'] = 'none'
    tilt_deg: int = Field(default=0, ge=-10, le=10)
    angles: list[int] = Field(default_factory=list, max_length=6)


class MotionPoint(BaseModel):
    ms: int = Field(ge=0, le=1000)
    scale: float = Field(ge=0.5, le=1.5)
    rotation: float = Field(ge=-10, le=10)


class CaptionMotionSpec(BaseModel):
    heading_ms: tuple[int, int] | None = None
    focus_font: Literal["serif", "sans", "mono"] | None = None

    kicker_ms: tuple[int, int] | None = None
    focus_weight: int | None = Field(default=None, ge=100, le=900)
    focus_italic: bool | None = None
    focus_pop_ms: int = Field(default=0, ge=0, le=400)

    @field_validator("heading_ms", "kicker_ms")
    @classmethod
    def check_heading(cls, value):
        if value is not None and not 0 <= value[0] < value[1] <= 6000:
            raise ValueError("Invalid heading interval")
        return value

    word_pop_ms: int = Field(default=0, ge=0, le=400)
    emoji_sides: list[Literal['above', 'below']] = Field(default_factory=list, max_length=4)
    emoji_height: float = Field(default=0, ge=0, le=0.15)
    emoji_delay_ms: int = Field(default=0, ge=0, le=600)
    emoji_pop_ms: int = Field(default=0, ge=0, le=400)
    tilt_delta_deg: int = Field(default=0, ge=-8, le=8)
    curve: list[MotionPoint] = Field(default_factory=list, max_length=25)

    @field_validator("curve")
    @classmethod
    def ordered(cls, points):
        if points and (
            len(points) < 2
            or points[0].ms != 0
            or any(a.ms >= b.ms for a, b in pairwise(points))
        ):
            raise ValueError(
                "An entrance curve must start at zero and increase in time"
            )
        return points

    model_config = ConfigDict(extra='ignore')
    entry: Literal['none', 'pop', 'slam', 'blur_in', 'fade'] = 'pop'
    emphasis_mode: Literal['none', 'word_color', 'word_box'] = 'none'
    emphasis_scale: float = Field(default=1.0, ge=1.0, le=1.35)


class CaptionStyleSpec(BaseModel):
    """Canonical 7-axis orthogonal subtitle style intermediate representation."""

    model_config = ConfigDict(extra='ignore')
    font: CaptionFontSpec = Field(default_factory=CaptionFontSpec)
    fill: CaptionFillSpec = Field(default_factory=CaptionFillSpec)
    stroke: CaptionStrokeSpec = Field(default_factory=CaptionStrokeSpec)
    glow: CaptionGlowSpec = Field(default_factory=CaptionGlowSpec)
    backdrop: CaptionBackdropSpec = Field(default_factory=CaptionBackdropSpec)
    geometry: CaptionGeometrySpec = Field(default_factory=CaptionGeometrySpec)
    motion: CaptionMotionSpec = Field(default_factory=CaptionMotionSpec)

    def normalized(self) -> 'CaptionStyleSpec':
        text_color = _norm_hex(self.fill.text_color, '#FFFFFF')
        accent_color = _norm_hex(self.fill.accent_color, '#FFE548')
        stroke_color = _norm_hex(self.stroke.color, '#090909')
        glow_color = _norm_hex(self.glow.color, text_color)
        bg_color = _norm_hex(self.backdrop.color, '') if self.backdrop.color else ''
        clamped_angles = [max(-10, min(10, int(a))) for a in self.geometry.angles[:6]]
        return self.model_copy(
            update={
                'fill': self.fill.model_copy(
                    update={'text_color': text_color, 'accent_color': accent_color}
                ),
                'stroke': self.stroke.model_copy(update={'color': stroke_color}),
                'glow': self.glow.model_copy(
                    update={
                        'enabled': bool(self.glow.enabled and self.glow.radius_px > 0),
                        'color': glow_color,
                    }
                ),
                'backdrop': self.backdrop.model_copy(update={'color': bg_color}),
                'geometry': self.geometry.model_copy(update={'angles': clamped_angles}),
            }
        )

    @classmethod
    def from_blueprint(cls, bp: Any, *, matched_weight: int | None = None) -> 'CaptionStyleSpec':
        """Normalize a legacy or v3 StyleBlueprint into the 7-axis orthogonal IR."""
        existing = getattr(bp, 'caption_spec', None)
        if isinstance(existing, cls):
            return existing.normalized()
        if isinstance(existing, dict):
            return cls.model_validate(existing).normalized()

        paint = getattr(bp, 'caption_paint', 'auto')
        motion_raw = getattr(bp, 'caption_motion', 'karaoke_pill')
        if paint == 'auto':
            paint = 'word_box' if motion_raw == 'karaoke_pill' else 'highlight'

        text_color = _norm_hex(getattr(bp, 'text_color', '#FFFFFF'), '#FFFFFF')
        accent_color = _norm_hex(getattr(bp, 'accent_color', '#FFE548'), '#FFE548')
        caption_px = int(getattr(bp, 'caption_px', 50))
        glow_px = int(getattr(bp, 'glow_px', 0))
        stroke_px = int(getattr(bp, 'stroke_px', 5))
        tilt_deg = int(getattr(bp, 'tilt_deg', 0))
        raw_angles = [max(-10, min(10, int(a))) for a in (getattr(bp, 'angle_pattern', None) or [])[:6]]
        emphasis_scale = float(getattr(bp, 'emphasis_scale', 1.0))

        # Backdrop primitive
        if paint == 'line_box':
            backdrop = CaptionBackdropSpec(
                mode='line',
                color=accent_color,
                follow_accent=True,
                radius_px=round(caption_px * 0.2),
                pad_x=0.20,
                pad_y=0.06,
            )
        elif paint == 'white_box':
            backdrop = CaptionBackdropSpec(
                mode='card',
                color='#FFFFFF',
                radius_px=round(caption_px * 0.2),
                pad_x=0.20,
                pad_y=0.35,
            )
        elif paint == 'black_box':
            backdrop = CaptionBackdropSpec(
                mode='card',
                color='#111111',
                radius_px=round(caption_px * 0.2),
                pad_x=0.20,
                pad_y=0.35,
            )
        elif paint == 'word_box':
            backdrop = CaptionBackdropSpec(
                mode='word',
                color=accent_color,
                follow_accent=True,
                radius_px=10,
                pad_x=0.08,
                pad_y=0.04,
            )
        else:
            backdrop = CaptionBackdropSpec(mode='none', color='', radius_px=0)

        # Motion & emphasis primitives
        entry_map: dict[str, Literal['none', 'pop', 'slam', 'blur_in', 'fade']] = {
            'spring_pop': 'pop',
            'kinetic_slam': 'slam',
            'blur_in': 'blur_in',
            'serif_focus': 'fade',
            'karaoke_pill': 'none',
        }
        entry = entry_map.get(motion_raw, 'none')
        emphasis_mode: Literal['none', 'word_color', 'word_box'] = (
            'word_box' if paint == 'word_box' else 'word_color' if paint == 'highlight' else 'none'
        )

        # Geometry angle pattern
        if raw_angles and any(a != 0 for a in raw_angles):
            angle_mode: Literal['none', 'fixed', 'alternating'] = (
                'alternating' if len(set(raw_angles)) > 1 else 'fixed'
            )
        elif tilt_deg != 0:
            angle_mode = 'fixed'
        else:
            angle_mode = 'none'

        matched_face = str(getattr(bp, 'matched_face', '') or '')
        script: Literal['latin', 'cjk', 'mixed'] = getattr(bp, 'caption_script', 'mixed')
        if script != 'mixed':
            pass
        elif matched_face.startswith(('notosanssc', 'notoserifsc', 'zcool')):
            script = 'cjk'
        elif matched_face:
            script = 'latin'

        weight = matched_weight if matched_weight is not None else 900
        if matched_weight is None and matched_face:
            from .font_fit import FACES

            face_meta = FACES.get(matched_face)
            if face_meta:
                weight = face_meta[1]

        return cls(
            font=CaptionFontSpec(
                family=matched_face,
                weight=weight,
                script=script,
                size_px=caption_px,
            ),
            fill=CaptionFillSpec(
                text_color=text_color,
                accent_color=accent_color,
                uppercase=bool(getattr(bp, 'uppercase', False)),
            ),
            stroke=CaptionStrokeSpec(
                width_px=0 if backdrop.mode in ('line', 'card', 'word') else stroke_px,
                color='#090909',
            ),
            glow=CaptionGlowSpec(
                enabled=glow_px > 0,
                color=text_color,
                radius_px=glow_px,
                strength=1.0 if glow_px > 0 else 0.0,
            ),
            backdrop=backdrop,
            geometry=CaptionGeometrySpec(
                align=getattr(bp, 'caption_align', 'center'),
                anchor_y=float(getattr(bp, 'caption_y', 0.75)),
                max_width_ratio=float(getattr(bp, 'caption_width', 0.84)),
                max_rows=int(getattr(bp, 'caption_rows', 2)),
                line_height=round(max(1.14, emphasis_scale + 0.07), 3),
                angle_pattern=angle_mode,
                tilt_deg=tilt_deg,
                angles=raw_angles,
            ),
            motion=CaptionMotionSpec(
                entry=entry,
                emphasis_mode=emphasis_mode,
                emphasis_scale=emphasis_scale,
            ),
        ).normalized()
