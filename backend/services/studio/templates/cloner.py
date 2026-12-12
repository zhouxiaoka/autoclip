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

from pydantic import BaseModel, ConfigDict, Field

from backend.core.path_utils import get_data_directory, get_project_root
from backend.services.studio.templates import registry
from backend.services.studio.templates.cloner_parts.jobs import (
    _job_dir,
    get_clone_job,
    refine_clone_job,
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
  "caption_motion": "karaoke_pill | spring_pop | blur_in | kinetic_slam | serif_focus",
  "header_style": "none | pill_hook | issue_line | kpi_pill",
  "font_style": "sans | serif | condensed",
  "font_scale": "S | M | L",
  "depth_enabled": true or false (true if giant typography passes behind the speaker's head/shoulders),
  "grain_enabled": true or false,
  "vignette_strength": 0.0 to 0.75,
  "category": "general | knowledge | interview | gaming"
}
Return valid JSON only, no markdown fences."""


class StyleBlueprint(BaseModel):
    """Structured visual & motion DNA extracted from a reference clip or prompt."""
    model_config = ConfigDict(extra='ignore')
    name_zh: str = Field(default='灵感风格', min_length=1, max_length=24)
    name_en: str = Field(default='Custom Vibe', min_length=1, max_length=28)
    desc_zh: str = Field(default='从参考视频克隆的自定义模板', max_length=120)
    desc_en: str = Field(default='Custom style cloned from reference video', max_length=120)
    accent_color: str = '#FFE548'
    text_color: str = '#FFFFFF'
    caption_motion: Literal['karaoke_pill', 'spring_pop', 'blur_in', 'kinetic_slam', 'serif_focus'] = 'karaoke_pill'
    header_style: Literal['none', 'pill_hook', 'issue_line', 'kpi_pill'] = 'pill_hook'
    font_style: Literal['sans', 'serif', 'condensed'] = 'sans'
    font_scale: Literal['S', 'M', 'L'] = 'M'
    depth_enabled: bool = False
    grain_enabled: bool = False
    vignette_strength: float = Field(default=0.45, ge=0.0, le=0.85)
    category: Literal['general', 'knowledge', 'interview', 'gaming'] = 'general'

    def normalized(self) -> 'StyleBlueprint':
        acc = self.accent_color.strip() if isinstance(self.accent_color, str) else '#FFE548'
        if not _HEX_RE.match(acc):
            acc = '#FFE548'
        txt = self.text_color.strip() if isinstance(self.text_color, str) else '#FFFFFF'
        if not _HEX_RE.match(txt):
            txt = '#FFFFFF'
        return self.model_copy(update={'accent_color': acc.upper(), 'text_color': txt.upper()})


# In-memory async clone job registry (backed by <data_dir>/tmp/template_clone)
_jobs_lock = threading.Lock()
_jobs: dict[str, dict[str, Any]] = {}


__all__ = [
    'StyleBlueprint',
    '_BACKEND_ROOT',
    '_BLUEPRINT_PROMPT',
    '_HEX_RE',
    '_SLUG_CLEAN_RE',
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
