"""Stage 4 Viewer-First Single-Pass Atomic FFmpeg Stage Compositor.

Facade module: core implementation is split by responsibility into
``backend/services/studio/automotion/stage4_compositor_parts/``.
"""
from __future__ import annotations

import logging
import re
import subprocess
import tempfile

from backend.services import video_encoder
from backend.services.studio import audio, framing
from backend.services.studio.automotion.stage4_composer import (
    CANVAS_H,
    CANVAS_W,
    FONTS_DIR,
    build_editorial_strap_cue,
    render_cue_artifact,
    resolve_pip_reserved_rect_1080x1920,
)
from backend.services.studio.automotion.stage4_compositor_parts.composite import (
    composite_viewer_first_film,
)
from backend.services.studio.automotion.stage4_compositor_parts.framing import (
    _adapt_framing_layout_filter,
    _build_breathing_zoom_filter,
    _build_corner_pip_crop_filter,
    _build_portrait_framing_scene,
    _compute_unbroken_portrait_stretches,
    _extract_face_center_x_frac,
    _extract_face_center_y_frac,
    _ffmpeg_supports_ass_filter,
    _oklch_to_srgb_bytes,
    _refine_dark_studio_cut_points,
    _remap_crop_x_for_precrop_height,
    _resolve_ambient_tint_hex,
    _resolve_burned_subtitle_treatment,
    _resolve_wide_graphic_windows,
    probe_video_stream,
)
from backend.services.studio.automotion.stage4_compositor_parts.masks_and_captions import (
    _escape_ffmpeg_filter_path,
    _format_ass_ts,
    _hex_to_rgb_safe,
    _is_artifact_light_surface,
    _parse_srt_fallback,
    _render_pillow_caption_mov_fallback,
    _resolve_ass_font_family,
    _rgb_to_ass_bgr,
    _split_caption_span_by_light_windows,
    _srgb_rel_lum,
    _write_corner_pip_mask_and_decor,
    _write_speaker_window_mask,
    _write_tactile_sfx_wav,
    _write_viewer_first_ass,
    _write_wide_cinema_mask,
)
from backend.utils.ffmpeg_utils import get_ffmpeg_path, get_ffprobe_path

logger = logging.getLogger(__name__)

# Exact split_stage geometry in 1080x1920 Viewer-First coordinates
SPLIT_TOP_X = 36
SPLIT_TOP_Y = 84
SPLIT_TOP_W = 1008
SPLIT_TOP_H = 970

SPLIT_SPEAKER_X = 36
SPLIT_SPEAKER_Y = 1084
SPLIT_SPEAKER_W = 1008
SPLIT_SPEAKER_H = 568

# Editorial Cinema 16:9 uncropped safeguard geometry for wide_graphic_zones
WIDE_CINEMA_X = 36
WIDE_CINEMA_Y = 640
WIDE_CINEMA_W = 1008
WIDE_CINEMA_H = 567
_WIDE_CINEMA_STREAM_H = 568  # 567px visible 16:9 + 1px transparent bottom row for 4:2:0 safety

_PIP_SHADOW_PAD = 14
_CJK_CAPTION_RE = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uac00-\ud7af]")
GOLDEN_CAPTION_MARGIN_V = 420  # y_bottom = 1920 - 420 = 1500px (occupying y ~ 1400..1505)
GOLDEN_CAPTION_CJK_PX = 68
GOLDEN_CAPTION_EN_PX = 62
_GOLDEN_CAPTION_BAND_Y = 1340
_GOLDEN_CAPTION_BAND_H = 240


__all__ = [
    "CANVAS_H",
    "CANVAS_W",
    "FONTS_DIR",
    "GOLDEN_CAPTION_CJK_PX",
    "GOLDEN_CAPTION_EN_PX",
    "GOLDEN_CAPTION_MARGIN_V",
    "SPLIT_SPEAKER_H",
    "SPLIT_SPEAKER_W",
    "SPLIT_SPEAKER_X",
    "SPLIT_SPEAKER_Y",
    "SPLIT_TOP_H",
    "SPLIT_TOP_W",
    "SPLIT_TOP_X",
    "SPLIT_TOP_Y",
    "WIDE_CINEMA_H",
    "WIDE_CINEMA_W",
    "WIDE_CINEMA_X",
    "WIDE_CINEMA_Y",
    "_CJK_CAPTION_RE",
    "_GOLDEN_CAPTION_BAND_H",
    "_GOLDEN_CAPTION_BAND_Y",
    "_PIP_SHADOW_PAD",
    "_WIDE_CINEMA_STREAM_H",
    "_adapt_framing_layout_filter",
    "_build_breathing_zoom_filter",
    "_build_corner_pip_crop_filter",
    "_build_portrait_framing_scene",
    "_compute_unbroken_portrait_stretches",
    "_escape_ffmpeg_filter_path",
    "_extract_face_center_x_frac",
    "_extract_face_center_y_frac",
    "_ffmpeg_supports_ass_filter",
    "_format_ass_ts",
    "_hex_to_rgb_safe",
    "_is_artifact_light_surface",
    "_oklch_to_srgb_bytes",
    "_parse_srt_fallback",
    "_refine_dark_studio_cut_points",
    "_remap_crop_x_for_precrop_height",
    "_render_pillow_caption_mov_fallback",
    "_resolve_ambient_tint_hex",
    "_resolve_ass_font_family",
    "_resolve_burned_subtitle_treatment",
    "_resolve_wide_graphic_windows",
    "_rgb_to_ass_bgr",
    "_split_caption_span_by_light_windows",
    "_srgb_rel_lum",
    "_write_corner_pip_mask_and_decor",
    "_write_speaker_window_mask",
    "_write_tactile_sfx_wav",
    "_write_viewer_first_ass",
    "_write_wide_cinema_mask",
    "audio",
    "build_editorial_strap_cue",
    "composite_viewer_first_film",
    "framing",
    "get_ffmpeg_path",
    "get_ffprobe_path",
    "logger",
    "probe_video_stream",
    "render_cue_artifact",
    "resolve_pip_reserved_rect_1080x1920",
    "subprocess",
    "tempfile",
    "video_encoder",
]
