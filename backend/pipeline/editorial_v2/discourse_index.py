"""Layer 1: Deterministic discourse, pause-valley, turn, and genre indexer
(Facade; implementation split into discourse_index_parts/).

Zero external model downloads (no pyannote / HuggingFace / PyTorch).
Builds a structured ``DiscourseDocument`` from raw SRT entries and an optional
local media file via single-pass FFmpeg 16kHz voice-band RMS + NumPy acoustic
clustering.
"""
from __future__ import annotations

import logging

from .discourse_index_parts.srt_acoustics import (
    _ACOUSTIC_VALLEY_GAP_SEC,
    _F0_FRAME_LEN,
    _F0_FREQS,
    _F0_HIGH_MASK,
    _F0_HOP,
    _F0_LOW_MASK,
    _F0_MID_MASK,
    _F0_WINDOW,
    _FRAME_MS,
    _FRAME_SAMPLES,
    _INLINE_HTML_TAG_RE,
    _LOCAL_WINDOW_SEC,
    _PAUSE_TAG_MIN_SEC,
    _SAMPLE_RATE,
    _VALLEY_CONTRAST_MIN,
    _cluster_acoustic_speakers,
    _extract_6d_acoustic_features,
    _inject_pauses,
    _parse_entry_time,
    _resolve_ffmpeg_bin,
    build_voice_valley_index,
    normalize_srt_rows,
    np,
)
from .discourse_index_parts.turns_genre import (
    _build_turns,
    _classify_turn_role,
    _format_clock,
    build_discourse_document,
    classify_genre,
    format_discourse_rows,
)

logger = logging.getLogger(__name__)

__all__ = [
    "_ACOUSTIC_VALLEY_GAP_SEC",
    "_F0_FRAME_LEN",
    "_F0_FREQS",
    "_F0_HIGH_MASK",
    "_F0_HOP",
    "_F0_LOW_MASK",
    "_F0_MID_MASK",
    "_F0_WINDOW",
    "_FRAME_MS",
    "_FRAME_SAMPLES",
    "_INLINE_HTML_TAG_RE",
    "_LOCAL_WINDOW_SEC",
    "_PAUSE_TAG_MIN_SEC",
    "_SAMPLE_RATE",
    "_VALLEY_CONTRAST_MIN",
    "_build_turns",
    "_classify_turn_role",
    "_cluster_acoustic_speakers",
    "_extract_6d_acoustic_features",
    "_format_clock",
    "_inject_pauses",
    "_parse_entry_time",
    "_resolve_ffmpeg_bin",
    "build_discourse_document",
    "build_voice_valley_index",
    "classify_genre",
    "format_discourse_rows",
    "normalize_srt_rows",
    "np",
]
