"""Editing & Motion Spec v3 — unified IR for AI Auto Edit, Visual Storytelling, and Style Cloning 2.0.

All v3 capabilities are gated behind the ``studio_motion_spec_v3`` feature flag (default False,
forced False under ``autoclip_safe_mode``) and degrade cleanly to the existing classic/template
pipeline on any validation or runtime failure.
"""
from __future__ import annotations

import html
import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from backend.services.studio.features import flag_enabled

MOTION_SPEC_V3_FLAG = 'studio_motion_spec_v3'
MOTION_CUSTOM_SCENE_FLAG = 'studio_motion_custom_scene_v1'
CUSTOM_SCENE_MAX_BYTES = 16_384

MotionSkin = Literal['kinetic_frameless', 'warm_paper_collage', 'swiss_editorial']

# Architectural ceiling: built-in storytelling components are permanently capped at these 8.
# Future generative micro-motions use the sandboxed ``custom_scene`` extension slot.
BUILTIN_CARD_KINDS: frozenset[str] = frozenset({
    'stat_kpi',
    'bullet_list',
    'keyword_pop',
    'trend_spark',
    'compare_ab',
    'timeline_steps',
    'quote_callout',
    'chapter_stamp',
})

CardKind = Literal[
    'stat_kpi',
    'bullet_list',
    'keyword_pop',
    'trend_spark',
    'compare_ab',
    'timeline_steps',
    'quote_callout',
    'chapter_stamp',
    'custom_scene',
]
PR1_SUPPORTED_CARDS: frozenset[str] = frozenset({
    'stat_kpi',
    'bullet_list',
    'keyword_pop',
    'trend_spark',
    'compare_ab',
})

_UNSAFE_CUSTOM_SCENE_RE = re.compile(
    r'(<\s*(?:script|iframe|object|embed|foreignobject|link|meta|base|style|image|feimage|audio|video|source|form|input|button)\b|'
    r'\bon[a-z]+\s*=|javascript\s*:|vbscript\s*:|data\s*:\s*(?:text|application)/|'
    r'@\s*import\b|expression\s*\(|behavior\s*:|-moz-binding\s*:|'
    r'https?\s*://|file\s*://|ftp\s*://|'
    r'\beval\s*\(|\bFunction\s*\(|\bMath\.random\b|\bDate\.now\b|\bperformance\.now\b)',
    re.IGNORECASE,
)
_CSS_COMMENT_RE = re.compile(r'/\*[\s\S]*?\*/')
_CSS_URL_RE = re.compile(r'url\s*\(\s*([^)]*)\)', re.IGNORECASE)
_SVG_HREF_RE = re.compile(r'(?:xlink:)?href\s*=\s*["\']\s*([^"\']+)', re.IGNORECASE)

BuiltinCardKind = Literal[
    'stat_kpi',
    'bullet_list',
    'keyword_pop',
    'trend_spark',
    'compare_ab',
    'timeline_steps',
    'quote_callout',
    'chapter_stamp',
]


_W3C_SVG_XMLNS_RE = re.compile(
    r'\bxmlns(?::[a-z]+)?\s*=\s*["\']https?://www\.w3\.org/(?:2000/svg|1999/xlink)["\']',
    re.IGNORECASE,
)


def _check_custom_scene_blob(blob: str, *, is_css: bool = False) -> None:
    """Hard-reject scripts, event handlers, CSS @import, external URLs, and entity/comment evasion."""
    decoded = html.unescape(blob or '')
    scrubbed = _W3C_SVG_XMLNS_RE.sub('', decoded) if not is_css else decoded
    cleaned = _CSS_COMMENT_RE.sub('', scrubbed) if is_css else scrubbed
    # Reject CSS backslash escape evasion (e.g. \75rl or \69mport)
    if is_css and '\\' in cleaned:
        raise ValueError('custom_scene CSS backslash escapes are forbidden')
    if _UNSAFE_CUSTOM_SCENE_RE.search(scrubbed) or _UNSAFE_CUSTOM_SCENE_RE.search(cleaned):
        raise ValueError('custom_scene contains forbidden tag, event handler, script, @import, or network URL')
    for m in _CSS_URL_RE.finditer(cleaned):
        target = m.group(1).strip().strip('\'"').strip()
        if not target.startswith('#'):
            raise ValueError(f'custom_scene forbids external or non-fragment url(): {target!r}')
    if not is_css:
        for m in _SVG_HREF_RE.finditer(decoded):
            target = m.group(1).strip()
            if not target.startswith('#'):
                raise ValueError(f'custom_scene forbids external href: {target!r}')


class CustomScenePayload(BaseModel):
    """Zero-JS deterministic SVG + Scoped CSS sandbox contract (PR-4).

    Allows strong models to synthesize constrained offline declarative SVG micro-scenes
    driven by parent-injected CSS variables (--ac-p, --ac-t, --ac-accent, --ac-ink) under
    strict CSP (script-src 'none'; default-src 'none') and 16 KB size budget.
    """

    model_config = ConfigDict(extra='forbid')

    sandbox_version: Literal['1.0'] = '1.0'
    markup: str = Field(min_length=1, max_length=16384)
    css_scoped: str = Field(default='', max_length=8192)
    uses_brand_vars: bool = True
    fallback_kind: BuiltinCardKind = 'keyword_pop'
    fallback_props: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode='after')
    def _validate_sandbox_safety(self) -> 'CustomScenePayload':
        total_bytes = len(self.markup.encode('utf-8')) + len(self.css_scoped.encode('utf-8'))
        if total_bytes > CUSTOM_SCENE_MAX_BYTES:
            raise ValueError(f'custom_scene exceeds {CUSTOM_SCENE_MAX_BYTES} byte limit ({total_bytes} bytes)')
        stripped = self.markup.strip()
        if not (stripped.lower().startswith('<svg') and stripped.lower().endswith('</svg>')):
            raise ValueError('custom_scene markup must be a single declarative <svg>...</svg> element')
        _check_custom_scene_blob(self.markup, is_css=False)
        _check_custom_scene_blob(self.css_scoped, is_css=True)
        return self

CardZone = Literal['upper_third', 'lower_mid', 'top_banner', 'center_stage']

# 6 deterministic video-grade motion primitives (zero generic fade-slide-up monotony)
MotionPrimitive = Literal[
    'rule_draw',
    'clip_wipe',
    'svg_stroke_draw',
    'slam_spring',
    'counter_roll',
    'stagger_cascade',
]
MotionOutKind = Literal['clip_out', 'fade_slide_down', 'fade_out', 'snap_out']
SfxKind = Literal['none', 'whoosh_in', 'pop_crisp', 'tick_soft']


class WordToken(BaseModel):
    """Single word with stable ID and output-timeline timing."""

    model_config = ConfigDict(extra='ignore')

    id: str = Field(min_length=1, max_length=64)
    text: str = Field(min_length=1, max_length=120)
    start: float = Field(ge=0.0)
    end: float = Field(ge=0.0)

    @model_validator(mode='after')
    def _order(self) -> 'WordToken':
        if self.end < self.start:
            self.end = self.start
        return self


class ColdOpenSpec(BaseModel):
    model_config = ConfigDict(extra='forbid')

    enabled: bool = False
    source_start: float = Field(default=0.0, ge=0.0)
    source_end: float = Field(default=0.0, ge=0.0)
    kicker: str = Field(default='', max_length=36)
    hook_headline: str = Field(default='', max_length=64)
    sfx: SfxKind = 'whoosh_in'

    @model_validator(mode='after')
    def _validate_range(self) -> 'ColdOpenSpec':
        if self.enabled and self.source_end <= self.source_start:
            raise ValueError('cold_open requires source_end > source_start when enabled')
        return self


class SilencePolicySpec(BaseModel):
    model_config = ConfigDict(extra='forbid')

    min_silence_ms: int = Field(default=380, ge=150, le=2000)
    keep_pad_ms: int = Field(default=90, ge=20, le=300)
    remove_fillers: bool = True


class CutSegmentSpec(BaseModel):
    model_config = ConfigDict(extra='forbid')

    id: str = Field(min_length=1, max_length=64)
    source_start: float = Field(ge=0.0)
    source_end: float = Field(gt=0.0)
    role: Literal['cold_open', 'setup', 'proof', 'climax', 'outro', 'body'] = 'body'

    @model_validator(mode='after')
    def _check_span(self) -> 'CutSegmentSpec':
        if self.source_end <= self.source_start:
            raise ValueError(f'cut {self.id} requires source_end > source_start')
        return self


class PacingPlanSpec(BaseModel):
    model_config = ConfigDict(extra='forbid')

    cold_open: ColdOpenSpec = Field(default_factory=ColdOpenSpec)
    silence_policy: SilencePolicySpec = Field(default_factory=SilencePolicySpec)
    cuts: list[CutSegmentSpec] = Field(default_factory=list)


class Depth3DSpec(BaseModel):
    model_config = ConfigDict(extra='forbid')

    enabled: bool = False
    mode: Literal['none', 'behind_subject_hook', 'behind_subject_keyword'] = 'behind_subject_keyword'


class CameraBeatSpec(BaseModel):
    model_config = ConfigDict(extra='forbid')

    id: str = Field(min_length=1, max_length=64)
    anchor_word_id: str | None = Field(default=None, max_length=64)
    anchor_phrase: str | None = Field(default=None, max_length=80)
    start_sec: float | None = Field(default=None, ge=0.0)
    hold_until_word_id: str | None = Field(default=None, max_length=64)
    end_sec: float | None = Field(default=None, ge=0.0)
    action: Literal['punch_in', 'slow_creep', 'hold', 'reset'] = 'punch_in'
    target_scale: float = Field(default=1.12, ge=1.0, le=1.28)
    duration_ms: int = Field(default=240, ge=80, le=1200)
    ease: Literal['linear', 'power2.out', 'power2.inOut', 'back.out'] = 'power2.out'


class CameraPlanSpec(BaseModel):
    model_config = ConfigDict(extra='forbid')

    base_framing: Literal['full_face', 'window', 'square'] = 'full_face'
    depth_3d: Depth3DSpec = Field(default_factory=Depth3DSpec)
    beats: list[CameraBeatSpec] = Field(default_factory=list)


class VisualCardSpec(BaseModel):
    """Word-anchored semantic storytelling card rendered by ac-motion-kit."""

    model_config = ConfigDict(extra='forbid')

    id: str = Field(min_length=1, max_length=64)
    kind: CardKind
    anchor_word_id: str | None = Field(default=None, max_length=64)
    end_word_id: str | None = Field(default=None, max_length=64)
    anchor_phrase: str | None = Field(default=None, max_length=80)
    start_sec: float | None = Field(default=None, ge=0.0)
    end_sec: float | None = Field(default=None, ge=0.0)
    min_hold_ms: int = Field(default=1400, ge=800, le=6000)
    zone: CardZone = 'lower_mid'
    depth_layer: Literal['front', 'back'] = 'front'
    motion_in: MotionPrimitive = 'clip_wipe'
    motion_out: MotionOutKind = 'clip_out'
    sfx_in: SfxKind = 'pop_crisp'
    priority: int = Field(default=1, ge=1, le=5)
    card_scale: float = Field(default=1.0, ge=0.75, le=1.12)
    auto_scrim: bool = False
    props: dict[str, Any] = Field(default_factory=dict)


class StorytellingPlanSpec(BaseModel):
    model_config = ConfigDict(extra='forbid')

    max_concurrent_cards: int = Field(default=1, ge=1, le=1)
    min_gap_ms: int = Field(default=1200, ge=800, le=5000)
    cards: list[VisualCardSpec] = Field(default_factory=list)


class RhythmProfileSpec(BaseModel):
    model_config = ConfigDict(extra='forbid')

    target_cuts_per_min: float = Field(default=12.0, ge=1.0, le=45.0)
    punch_in_amplitude: float = Field(default=0.12, ge=0.0, le=0.25)
    card_density: Literal['low', 'medium', 'high'] = 'medium'
    sfx_gain_db: float = Field(default=-14.0, ge=-30.0, le=-4.0)


class StyleRecipeV3(BaseModel):
    """Single-skin locked visual recipe inherited by every card in the clip."""

    model_config = ConfigDict(extra='forbid')

    skin: MotionSkin = 'kinetic_frameless'
    template_id: str = Field(default='kinetic_slam_pro', min_length=1, max_length=64)
    variables: dict[str, Any] = Field(
        default_factory=lambda: {
            'accent_color': '#FF4522',
            'ink_color': '#FAF8F5',
            'surface_color': '#141416',
            'font_scale': 1.0,
            'depth_enabled': True,
        }
    )
    rhythm_profile: RhythmProfileSpec = Field(default_factory=RhythmProfileSpec)


class EditingMotionSpecV3(BaseModel):
    """Unified Editing & Motion Spec v3 IR."""

    model_config = ConfigDict(extra='forbid')

    schema_version: Literal['3.0'] = '3.0'
    mode: Literal['auto_edit', 'clip', 'remix', 'style_clone'] = 'auto_edit'
    recipe_id: str = Field(default='default_frameless_v3', min_length=1, max_length=64)
    pacing: PacingPlanSpec = Field(default_factory=PacingPlanSpec)
    camera: CameraPlanSpec = Field(default_factory=CameraPlanSpec)
    storytelling: StorytellingPlanSpec = Field(default_factory=StorytellingPlanSpec)
    style_recipe: StyleRecipeV3 = Field(default_factory=StyleRecipeV3)


def motion_spec_v3_enabled(features: dict[str, Any] | None) -> bool:
    """Return True only when studio_motion_spec_v3 is enabled and not in safe mode."""
    if not isinstance(features, dict):
        return False
    if features.get('autoclip_safe_mode'):
        return False
    return flag_enabled(features, MOTION_SPEC_V3_FLAG)


def custom_scene_v1_enabled(features: dict[str, Any] | None) -> bool:
    """Return True only when both studio_motion_spec_v3 and studio_motion_custom_scene_v1 are enabled (and not safe mode)."""
    if not motion_spec_v3_enabled(features):
        return False
    return flag_enabled(features, MOTION_CUSTOM_SCENE_FLAG)
