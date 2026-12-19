"""In-app AI Style Cloner: turn any reference short video or prompt into a reusable local template.

Facade module: core implementation is split by responsibility into
``backend/services/studio/templates/cloner_parts/``.
"""
from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Literal

from pydantic import ConfigDict, Field

from backend.core.path_utils import get_data_directory, get_project_root
from backend.services.studio.templates import registry
from backend.services.studio.templates.cloner_parts.caption_spec import (
    CaptionBackdropSpec,
    CaptionFillSpec,
    CaptionFontSpec,
    CaptionGeometrySpec,
    CaptionGlowSpec,
    CaptionMotionSpec,
    CaptionStrokeSpec,
    CaptionStyleSpec,
)
from backend.services.studio.templates.cloner_parts.jobs import (
    _job_dir,
    get_clone_job,
    refine_clone_job,
    reopen_clone_job,
    resolve_clone_asset,
    revert_clone_job,
    save_clone_job,
    start_clone_job,
)
from backend.services.studio.templates.cloner_parts.media_and_vision import (
    _example_source_video,
    _ffmpeg_bin,
    _ffprobe_bin,
    _safe_validate_blueprint,
    _shared_sdk_path,
    _ytdlp_cmd,
    clone_jobs_root,
    download_reference_url,
    extract_reference_frames,
    infer_blueprint,
    refine_blueprint_with_instruction,
    vision_readiness,
)
from backend.services.studio.templates.cloner_parts.style_document import StyleSettings
from backend.services.studio.templates.cloner_parts.visual_fallback import (
    infer_blueprint_from_visual_rules,
)
from backend.services.studio.templates.cloner_parts.synthesis_and_preview import (
    _probe_duration,
    _replace_with_retry,
    _safe_rmtree,
    export_template_zip,
    make_unique_slug,
    pack_template_archive,
    render_clone_preview,
    synthesize_template_dir,
)

logger = logging.getLogger(__name__)

_HEX_RE = re.compile(r'^#[0-9A-Fa-f]{6}$')
_SLUG_CLEAN_RE = re.compile(r'[^a-z0-9_]+')
_BACKEND_ROOT = Path(__file__).resolve().parents[3]

_BLUEPRINT_PROMPT = """You are an elite short-form video art director for AutoClip.
Analyze the reference frames (or user description) and return ONLY a compact JSON object matching this exact schema:
{
  "name_zh": "2-5 Chinese chars evocative style name (e.g. 霓虹穿影, 猩红急停)",
  "name_en": "1-2 word iconic English name (e.g. Neon Depth, Crimson Drop)",
  "desc_zh": "1 concise Chinese sentence describing the look",
  "desc_en": "1 concise English sentence describing the look",
  "accent_color": "#RRGGBB primary highlight hex",
  "text_color": "#FFFFFF or #RRGGBB caption text hex",
  "caption_align": "left | center | right",
  "caption_y": 0.55 (vertical CENTER of recurring dialogue block divided by frame height, 0.35-0.88),
  "caption_px": 74 (integer font size on a 1080x1920 portrait or 1920x1080 landscape canvas, 32-120),
  "caption_width": 0.78 (typical maximum line width divided by frame width, 0.45-0.9),
  "caption_rows": 1 or 2 (maximum simultaneous lines of dialogue),
  "caption_paint": "plain | highlight | word_box | line_box | white_box | black_box",
  "uppercase": true or false,
  "stroke_px": 5 (visible dark outline thickness on 1080 canvas, 0-12),
  "tilt_deg": 0 (integer, clockwise positive, -10 to 10),
  "letter_samples": [{"frame":1,"line":"exact visible text","box":[left,top,right,bottom],"angle":0}],
  "glow_px": 0 (0-32, radius of colored outer glow, 0 for ordinary shadow or outline),
  "emoji_position": "none | above | below" (only when actual emoji accompany speech),
  "emphasis_scale": 1.0 (1.0-1.35, ratio of accent word height to normal words),
  "caption_motion": "karaoke_pill | spring_pop | blur_in | kinetic_slam | serif_focus",
  "layers": [{"role":"title | kicker","align":"left | center | right","y":0.12,"width":0.8,"size":72,"color":"#FFFFFF","family":"sans | serif | mono","weight":800}],
  "header_style": "none | pill_hook | issue_line | kpi_pill | serif_title",
  "font_style": "sans | serif | condensed",
  "font_scale": "S | M | L",
  "depth_enabled": true only for giant type occluded by the speaker, not decorative graphics,
  "depth_frames": [1-based still indices showing letters occluded by the speaker in at least two frames],
  "grain_enabled": true or false,
  "vignette_strength": 0.0 to 0.75,
  "category": "general | knowledge | interview | gaming"
}
For Chinese subtitles include "caption_weight" (500 regular, 700 bold, 900 heavy).
Identify Song/Ming as serif and Hei as sans. Estimate each heading weight independently (100-900).
Layers are optional. Use at most one per role. Omit uncertain layers. Include title and kicker only for a
separate recurring heading and its small label. A recurring editorial name/date pair
also qualifies even in the lower half: use title for the name and kicker for the date.
For each layer include width_scale (0.55..1.25, 1 normal, <1 for narrow glyphs),
uppercase (boolean), and track_em (-0.05..0.25, letter spacing in em, 0 normal).
For italic dialogue set caption_italic=true. For italic layers set italic=true. Use title for the dominant line and kicker for its smaller companion regardless of order.
Do not treat editorial name cards as dialogue. When no dialogue exists omit letter_samples
and use unobtrusive plain dialogue defaults well below the pair. Use caption_align for dialogue. y is the normalized
vertical center, width is the fraction of the screen, size is in canonical pixels. Never copy reference wording into layers.
For each image supply ONE letter_samples entry for its clearest single subtitle row, in frame order.
Use 1-based frame numbers. Copy case, punctuation and spaces exactly. Exclude icons, headings and
other rows. Box tightly bounds visible ink only, coordinates normalized 0..1000 on EACH axis.
Angle is clockwise degrees of this line, negative if rising to right. Omit unreadable samples.
Measure the recurring spoken subtitles across frames, ignoring logos, cutaways and stickers.
Separate paint from movement. Use plain for uniform lettering (set text_color to the actual ink,
even neon); highlight for differently colored WORDS without a box; word_box only if one word
has a colored background; line_box for solid accent behind the WHOLE line (accent_color is
background, text_color is ink); white_box or black_box for neutral strips independent of accent.
For boxes set stroke_px=0. Never infer a header from dialogue. Use none unless there is
a separate recurring top headline. For an oversized serif heading at the top use serif_title.
Return valid JSON only, no markdown fences."""


class StyleBlueprint(StyleSettings):
    """Structured visual & motion DNA extracted from a reference clip or prompt."""
    model_config = ConfigDict(extra='ignore')
    fit_error: tuple[float, float] | None = None
    accent_color: str = '#FFE548'
    text_color: str = '#FFFFFF'
    caption_align: Literal['left','center','right'] = 'center'
    caption_y: float = Field(default=0.75, ge=0.35, le=0.90)
    caption_px: int = Field(default=50, ge=32, le=120)
    caption_width: float = Field(default=0.84, ge=0.45, le=0.92)
    caption_rows: Literal[1, 2] = 2
    caption_paint: Literal['auto', 'plain', 'highlight', 'word_box', 'line_box', 'white_box', 'black_box'] = 'auto'
    uppercase: bool = False
    stroke_px: int = Field(default=5, ge=0, le=12)
    matched_face: str = Field(default='', max_length=32)
    caption_script: Literal['latin', 'cjk', 'mixed'] = 'mixed'
    glow_px: int = Field(default=0, ge=0, le=32)
    emphasis_scale: float = Field(default=1.0, ge=1.0, le=1.35)
    angle_pattern: list[int] = Field(default_factory=list, max_length=6)
    tilt_deg: int = Field(default=0, ge=-10, le=10)
    caption_motion: Literal['karaoke_pill', 'spring_pop', 'blur_in', 'kinetic_slam', 'serif_focus'] = 'karaoke_pill'
    caption_spec: CaptionStyleSpec | None = None

    def resolved_caption_spec(self) -> CaptionStyleSpec:
        """Return the canonical 7-axis orthogonal CaptionStyleSpec for this blueprint."""
        return CaptionStyleSpec.from_blueprint(self)

    def normalized(self) -> StyleBlueprint:
        acc = self.accent_color.strip() if isinstance(self.accent_color, str) else '#FFE548'
        if not _HEX_RE.match(acc):
            acc = '#FFE548'
        txt = self.text_color.strip() if isinstance(self.text_color, str) else '#FFFFFF'
        if not _HEX_RE.match(txt):
            txt = '#FFFFFF'
        spec = self.caption_spec.normalized() if isinstance(self.caption_spec, CaptionStyleSpec) else None
        return self.model_copy(
            update={'accent_color': acc.upper(), 'text_color': txt.upper(), 'caption_spec': spec}
        )


# In-memory async clone job registry (backed by <data_dir>/tmp/template_clone)
_jobs_lock = threading.Lock()
_jobs: dict[str, dict[str, Any]] = {}


__all__ = [
    '_BACKEND_ROOT',
    '_BLUEPRINT_PROMPT',
    '_HEX_RE',
    '_SLUG_CLEAN_RE',
    'CaptionBackdropSpec',
    'CaptionFillSpec',
    'CaptionFontSpec',
    'CaptionGeometrySpec',
    'CaptionGlowSpec',
    'CaptionMotionSpec',
    'CaptionStrokeSpec',
    'CaptionStyleSpec',
    'StyleBlueprint',
    '_example_source_video',
    '_ffmpeg_bin',
    '_ffprobe_bin',
    '_job_dir',
    '_jobs',
    '_jobs_lock',
    '_probe_duration',
    '_replace_with_retry',
    '_safe_rmtree',
    '_safe_validate_blueprint',
    '_shared_sdk_path',
    '_ytdlp_cmd',
    'clone_jobs_root',
    'download_reference_url',
    'export_template_zip',
    'extract_reference_frames',
    'get_clone_job',
    'get_data_directory',
    'get_project_root',
    'infer_blueprint',
    'logger',
    'make_unique_slug',
    'os',
    'pack_template_archive',
    'refine_blueprint_with_instruction',
    'refine_clone_job',
    'registry',
    'render_clone_preview',
    'reopen_clone_job',
    'resolve_clone_asset',
    'revert_clone_job',
    'save_clone_job',
    'shutil',
    'start_clone_job',
    'subprocess',
    'synthesize_template_dir',
    'time',
    'vision_readiness',
]
