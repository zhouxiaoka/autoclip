"""Bounded still-frame analysis through Gemini-native or OpenAI-compatible endpoints.

Facade module: core implementation is split by responsibility into
``backend/services/studio/intelligence_parts/``.
"""
from __future__ import annotations

import contextvars
import logging
import re
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from typing import Literal

from pydantic import Field

from backend.core import gemini_transport
from backend.core.failure_attribution import ModelResponseInvalid
from backend.core.failure_codes import UserFacingError
from backend.core.llm_stream import StreamError
from backend.services.publish_export import _probe
from backend.services.studio.intelligence_parts.json_and_text import (
    decode_json,
    ready,
    source_frame_analysis_allowed,
    text_json,
    visual_config,
)
from backend.services.studio.intelligence_parts.sampling_and_analysis import (
    _coerce_highlight_item,
    _resolve_analyze_window,
    _sampling_bounds,
    analyze,
    assemble_sequences,
    make_drafts,
    sample,
    select_highlights,
    validate_scenes,
)
from backend.services.studio.intelligence_parts.vision_transport import (
    _http_error_detail,
    _rejects_vision_400,
    _step_down_vision_frames,
    _vision_call_accepts,
    vision_call,
    vision_call_at,
    vision_degrade_hook,
)
from backend.services.studio.models import Draft, Preferences, Scene
from backend.utils.ffmpeg_utils import get_ffmpeg_path, get_ffprobe_path

logger = logging.getLogger(__name__)

_THINK_BLOCK_RE = re.compile(
    r'<(?:think|thought|thinking)\b[^>]*>[\s\S]*?</(?:think|thought|thinking)>',
    re.IGNORECASE,
)
_OPEN_THINK_TAG_RE = re.compile(r'<(?:think|thought|thinking)\b[^>]*>', re.IGNORECASE)
_FENCED_JSON_RE = re.compile(r'```(?:json)?\s*([\s\S]*?)```', re.IGNORECASE)

_VISION_REJECT_400_TOKENS = (
    'image_url',
    'does not support image',
    'does not support vision',
    'not support image',
    'not support vision',
    'not a multimodal',
    'multimodal',
    'cannot read image',
    'invalid image',
    'unsupported content type',
    'vision is not supported',
    '不支持图片',
    '不支持图像',
    '不支持视觉',
    '不支持多模态',
)

_vision_before_emit_hook: contextvars.ContextVar = contextvars.ContextVar(
    'vision_before_emit_hook', default=None
)

NON_PLAY_EVENTS = {'menu', 'reward_screen', 'loading'}


class VisionRequestError(RuntimeError):
    """Stable diagnostics without URLs, prompts, keys or provider response bodies."""

    def __init__(self, code, message, *, elapsed_seconds=0, http_status=None, upstream_error_type=None):
        super().__init__(message)
        self.code = code
        self.elapsed_seconds = round(max(0, elapsed_seconds), 2)
        self.http_status = http_status
        self.upstream_error_type = upstream_error_type
        self.phase = 'request'

    def diagnostics(self):
        result = {'code': self.code, 'phase': self.phase, 'elapsed_seconds': self.elapsed_seconds}
        if self.http_status is not None:
            result['http_status'] = self.http_status
        return result


class FrameExtractError(VisionRequestError):
    """ffmpeg could not extract frames from the local source. A local media
    problem, not a vision-service outage; callers that only know VisionRequestError still
    get a safe message and diagnostics."""

    def __init__(self, message):
        super().__init__('frame_extract_failed', message)
        self.phase = 'sample'


class HighlightCandidate(Scene):
    """Model estimates for editing priority, never advertising-performance evidence.

    Optional fields allow older compatible endpoints to return plain Scene objects.
    Keep this analysis-only metadata out of saved scenes and historical drafts.
    """

    event_type: Literal['gameplay', 'menu', 'reward_screen', 'loading', 'other', 'unknown'] = 'unknown'
    watch_score: int | None = Field(default=None, ge=0, le=100, strict=True)
    selection_reason: str = Field(default='', max_length=500)


__all__ = [
    "Draft",
    "FrameExtractError",
    "HighlightCandidate",
    "ModelResponseInvalid",
    "NON_PLAY_EVENTS",
    "Preferences",
    "Scene",
    "StreamError",
    "UserFacingError",
    "VisionRequestError",
    "_FENCED_JSON_RE",
    "_OPEN_THINK_TAG_RE",
    "_THINK_BLOCK_RE",
    "_VISION_REJECT_400_TOKENS",
    "_coerce_highlight_item",
    "_http_error_detail",
    "_probe",
    "_rejects_vision_400",
    "_resolve_analyze_window",
    "_sampling_bounds",
    "_step_down_vision_frames",
    "_vision_before_emit_hook",
    "_vision_call_accepts",
    "analyze",
    "assemble_sequences",
    "decode_json",
    "gemini_transport",
    "get_ffmpeg_path",
    "get_ffprobe_path",
    "logger",
    "make_drafts",
    "ready",
    "sample",
    "select_highlights",
    "source_frame_analysis_allowed",
    "subprocess",
    "tempfile",
    "text_json",
    "time",
    "urllib",
    "validate_scenes",
    "vision_call",
    "vision_call_at",
    "vision_degrade_hook",
    "visual_config",
]
