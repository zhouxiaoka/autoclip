"""Bounded local subtitle evidence, without model calls or transcription."""
from pathlib import Path

from backend.services.studio.subtitle_codec import (
    SubtitleTooLarge,
    SubtitleValidationError,
    inspect_subtitle_bytes,
)

MAX_SUBTITLE_BYTES = 256 * 1024
_SRT_UNSET = object()


def inspect_subtitles(video: Path, duration: float, srt_path: Path | None | object = _SRT_UNSET):
    path = Path(video).parent / 'input.srt' if srt_path is _SRT_UNSET else srt_path
    evidence = {'subtitle_status': 'missing', 'valid_cues': 0, 'covered_seconds': 0.0}
    if path is None:
        return evidence
    try:
        with path.open('rb') as stream:
            raw = stream.read(MAX_SUBTITLE_BYTES + 1)
    except FileNotFoundError:
        return evidence
    except OSError:
        return {**evidence, 'subtitle_status': 'unreadable'}
    if len(raw) > MAX_SUBTITLE_BYTES:
        return {**evidence, 'subtitle_status': 'too_large'}
    try:
        inspection = inspect_subtitle_bytes(raw, duration=duration, max_bytes=MAX_SUBTITLE_BYTES)
    except SubtitleTooLarge:
        return {**evidence, 'subtitle_status': 'too_large'}
    except SubtitleValidationError:
        return {**evidence, 'subtitle_status': 'invalid'}
    return {
        'subtitle_status': 'available',
        'valid_cues': len(inspection.valid_ranges),
        'covered_seconds': inspection.covered_seconds,
    }
