"""Canonical SRT decoding and validation shared by import and analysis paths."""
from __future__ import annotations

from codecs import BOM_UTF16_BE, BOM_UTF16_LE, BOM_UTF32_BE, BOM_UTF32_LE, BOM_UTF8
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import pysrt

# User-attached subtitles are bounded by their canonical UTF-8 representation.
# ASR-generated transcripts live on the project disk and are not attachments;
# they still get a generous safety ceiling without inheriting the 2 MiB upload cap.
SUBTITLE_MAX_BYTES = 2 * 1024 * 1024
SUBTITLE_GENERATED_MAX_BYTES = 64 * 1024 * 1024


def subtitle_input_limit(max_bytes: int = SUBTITLE_MAX_BYTES) -> int:
    """Bounded encoded input allowance before normalization to UTF-8."""
    return max_bytes * 4


class SubtitleValidationError(ValueError):
    """A subtitle that cannot be used without guessing at its contents."""

    code = "subtitle_invalid"

    def __init__(self, message: str = "subtitle is invalid", *, status: str = "invalid"):
        self.status = status
        super().__init__(message)


class SubtitleTooLarge(SubtitleValidationError):
    def __init__(self):
        super().__init__("subtitle file is too large", status="too_large")


class SubtitleEmpty(SubtitleValidationError):
    def __init__(self):
        super().__init__("subtitle file is empty", status="empty")


@dataclass(frozen=True)
class SubtitleCue:
    start: float
    end: float
    text: str
    index: int


@dataclass(frozen=True)
class SubtitleInspection:
    canonical_bytes: bytes
    cues: tuple[SubtitleCue, ...]
    valid_ranges: tuple[tuple[float, float], ...]
    encoding: str

    @property
    def covered_seconds(self) -> float:
        covered = 0.0
        end = 0.0
        for start, stop in self.valid_ranges:
            covered += max(0.0, stop - max(start, end))
            end = max(end, stop)
        return round(covered, 3)


def _bom_encoding(raw: bytes) -> str | None:
    if raw.startswith(BOM_UTF32_BE):
        return "utf-32-be"
    if raw.startswith(BOM_UTF32_LE):
        return "utf-32-le"
    if raw.startswith(BOM_UTF16_BE):
        return "utf-16-be"
    if raw.startswith(BOM_UTF16_LE):
        return "utf-16-le"
    if raw.startswith(BOM_UTF8):
        return "utf-8-sig"
    return None


def _candidate_encodings(raw: bytes) -> Iterable[str]:
    bom = _bom_encoding(raw)
    if bom is not None:
        yield bom
        return
    # A BOM-less UTF-16 file is valid UTF-8 byte-for-byte because NUL is allowed.
    # Parsing after each decode is therefore part of detection, not only a decode check.
    yield "utf-8-sig"
    if b"\x00" in raw:
        yield from ("utf-16-le", "utf-16-be", "utf-32-le", "utf-32-be")
    yield from ("gb18030", "cp1252", "latin-1")


def _cue_ranges(cues: Iterable[pysrt.SubRipItem], duration: float | None) -> tuple[tuple[float, float], ...]:
    ranges: list[tuple[float, float]] = []
    for cue in cues:
        if not cue.text.strip():
            continue
        start = cue.start.ordinal / 1000
        end = cue.end.ordinal / 1000
        if start < 0 or end <= start:
            continue
        if duration is not None:
            limit = float(duration)
            if limit <= 0 or start >= limit:
                continue
            # A cue that starts inside the video and runs past its last frame is
            # still useful evidence for the portion that overlaps the video.
            end = min(end, limit)
            if end <= start:
                continue
        ranges.append((start, end))
    return tuple(sorted(set(ranges)))


def _normalize_text(text: str) -> str:
    text = text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    return text if not text or text.endswith("\n") else f"{text}\n"


def inspect_subtitle_bytes(
    raw: bytes,
    *,
    duration: float | None = None,
    max_bytes: int = SUBTITLE_MAX_BYTES,
    max_input_bytes: int | None = None,
) -> SubtitleInspection:
    if not raw:
        raise SubtitleEmpty()
    input_limit = max_input_bytes if max_input_bytes is not None else subtitle_input_limit(max_bytes)
    if input_limit <= 0 or len(raw) > input_limit:
        raise SubtitleTooLarge()
    for encoding in _candidate_encodings(raw):
        try:
            text = _normalize_text(raw.decode(encoding))
            canonical_bytes = text.encode("utf-8")
            parsed = pysrt.from_string(text)
        except (TypeError, UnicodeError, ValueError):
            continue
        ranges = _cue_ranges(parsed, duration)
        if not ranges:
            continue
        # Only the encoding that actually produced usable cues is compared with the
        # canonical limit. A BOM-less UTF-16 file is also byte-valid UTF-8, and the
        # wrong decoding inflates its length with NULs; rejecting it before parsing
        # would prevent the later UTF-16 candidates from being tried.
        if len(canonical_bytes) > max_bytes:
            raise SubtitleTooLarge()
        cues: list[SubtitleCue] = []
        for position, cue in enumerate(parsed, start=1):
            if not cue.text.strip() or cue.end.ordinal <= cue.start.ordinal:
                continue
            # pysrt accepts unnumbered cues and exposes ``index=None``. Persist
            # a stable one-based index instead of leaking ``int(None)``.
            raw_index = cue.index
            index = raw_index if isinstance(raw_index, int) and not isinstance(raw_index, bool) else position
            cues.append(
                SubtitleCue(
                    start=cue.start.ordinal / 1000,
                    end=cue.end.ordinal / 1000,
                    text=cue.text.strip(),
                    index=index,
                )
            )
        return SubtitleInspection(
            canonical_bytes=canonical_bytes,
            cues=tuple(cues),
            valid_ranges=ranges,
            encoding=encoding,
        )
    raise SubtitleValidationError()


def read_subtitle(
    path: str | Path,
    *,
    duration: float | None = None,
    max_bytes: int = SUBTITLE_MAX_BYTES,
    max_input_bytes: int | None = None,
) -> SubtitleInspection:
    input_limit = max_input_bytes if max_input_bytes is not None else subtitle_input_limit(max_bytes)
    try:
        with Path(path).open("rb") as stream:
            raw = stream.read(input_limit + 1)
    except FileNotFoundError as error:
        raise SubtitleValidationError("subtitle file is missing", status="missing") from error
    except OSError as error:
        raise SubtitleValidationError("subtitle file is unreadable", status="unreadable") from error
    return inspect_subtitle_bytes(
        raw,
        duration=duration,
        max_bytes=max_bytes,
        max_input_bytes=input_limit,
    )


def normalize_subtitle_bytes(raw: bytes, *, max_bytes: int = SUBTITLE_MAX_BYTES) -> bytes:
    return inspect_subtitle_bytes(raw, max_bytes=max_bytes).canonical_bytes


def has_usable_subtitle(
    path: str | Path | None,
    *,
    duration: float | None = None,
    max_bytes: int = SUBTITLE_MAX_BYTES,
) -> bool:
    if path is None or not Path(path).is_file():
        return False
    try:
        read_subtitle(path, duration=duration, max_bytes=max_bytes)
    except SubtitleValidationError:
        return False
    return True
