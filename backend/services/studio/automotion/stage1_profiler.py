"""Stage 1 — Multimodal Footage & Spatial Profiler for AutoMotion v8.

Facade module: core implementation is split by responsibility into
``backend/services/studio/automotion/stage1_profiler_parts/``.
"""
from __future__ import annotations

import logging
import re
import subprocess

from backend.services import render_limits
from backend.services.studio import burned_subtitles, framing
from backend.services.studio.automotion.stage1_profiler_parts.color_and_probe import (
    _decode_sampled_frames,
    _linear_channel_to_srgb,
    _probe_video,
    _rgb_frames_to_oklab,
    _srgb_channel_to_linear,
    classify_aspect_source,
    classify_photometry,
    hex_to_oklch,
    linear_srgb_to_oklab,
    oklab_to_linear_srgb,
    oklch_to_hex,
    srgb_to_oklch,
)
from backend.services.studio.automotion.stage1_profiler_parts.faces_and_framing import (
    _active_framing_point,
    _boundary_has_hard_cut,
    _build_face_track_samples,
    _detect_skin_or_foreground_head_box,
    _interpolate_boxes_within_shots,
    _interpolate_or_default_boxes,
    _run_production_auto_frame,
    _sanitize_framing_crop_track,
    _scan_raw_faces_and_busyness,
)
from backend.services.studio.automotion.stage1_profiler_parts.zones_and_turns import (
    _extract_no_overlay_zones,
    _merge_time_zones,
    detect_native_burned_subtitles,
    detect_native_wide_graphic_zones,
    infer_speaker_turns,
    run_stage1_profiler,
)
from backend.utils.ffmpeg_utils import get_ffmpeg_path, get_ffprobe_path

logger = logging.getLogger(__name__)

_HOST_PREFIX_RE = re.compile(
    r"^(?:>>+\s*|(?:主持人|记者|提问|问|Host|Interviewer|Moderator|Q)\s*[：:]\s*)",
    re.IGNORECASE,
)
_QUESTION_END_RE = re.compile(r"(?:\?|？|(?:吗|呢|对不对|是不是|怎么看|如何看)[”\"」』]?\s*$)")
_INTERVIEW_PROMPT_RE = re.compile(
    r"(?:你觉得|您觉得|你怎么看|您怎么看|你能聊聊|为什么当时|那你当时|what do you think|how did you|why did you|can you explain)",
    re.IGNORECASE,
)


__all__ = [
    "_HOST_PREFIX_RE",
    "_INTERVIEW_PROMPT_RE",
    "_QUESTION_END_RE",
    "_active_framing_point",
    "_boundary_has_hard_cut",
    "_build_face_track_samples",
    "_decode_sampled_frames",
    "_detect_skin_or_foreground_head_box",
    "_extract_no_overlay_zones",
    "_interpolate_boxes_within_shots",
    "_interpolate_or_default_boxes",
    "_linear_channel_to_srgb",
    "_merge_time_zones",
    "_probe_video",
    "_rgb_frames_to_oklab",
    "_run_production_auto_frame",
    "_sanitize_framing_crop_track",
    "_scan_raw_faces_and_busyness",
    "_srgb_channel_to_linear",
    "burned_subtitles",
    "classify_aspect_source",
    "classify_photometry",
    "detect_native_burned_subtitles",
    "detect_native_wide_graphic_zones",
    "framing",
    "get_ffmpeg_path",
    "get_ffprobe_path",
    "hex_to_oklch",
    "infer_speaker_turns",
    "linear_srgb_to_oklab",
    "logger",
    "oklab_to_linear_srgb",
    "oklch_to_hex",
    "render_limits",
    "run_stage1_profiler",
    "srgb_to_oklch",
    "subprocess",
]
