"""Resolve project-owned subtitles and same-stem sibling SRT files."""
from __future__ import annotations

import json
import os
import uuid
from pathlib import Path
from typing import Any


SUBTITLE_MAX_BYTES = 2 * 1024 * 1024


class SourceReferenceError(FileNotFoundError):
    code = "source_unavailable"


class InvalidSubtitle(SourceReferenceError):
    code = "subtitle_invalid"


def _project_directory(project_id: str) -> Path:
    """Resolve a validated project directory inside the configured projects root."""
    from backend.services.studio import store

    projects_root = Path(store.get_projects_directory()).resolve()
    directory = store.directory(project_id)
    resolved = directory.resolve()
    if not resolved.is_relative_to(projects_root):
        raise ValueError("project directory escapes projects root")
    return resolved


def project_subtitle_path(project_id: str) -> Path:
    """Canonical writable location for a project-owned subtitle."""
    project = _project_directory(project_id)
    path = project / "raw" / "input.srt"
    (project / "raw").mkdir(parents=True, exist_ok=True)
    return path


def _source_is_project_owned(scan_parent: Path, canonical_parent: Path) -> bool:
    from backend.services.studio import store

    try:
        projects_root = Path(store.get_projects_directory()).resolve()
    except OSError:
        return False
    return (
        scan_parent.is_relative_to(projects_root)
        and canonical_parent.is_relative_to(projects_root)
    )


def _external_sibling_scan_allowed(scan_parent: Path, canonical_parent: Path) -> bool:
    if _source_is_project_owned(scan_parent, canonical_parent):
        return True
    from backend.core.path_utils import is_desktop_mode

    return is_desktop_mode()


def _sibling_candidates(source: str | Path) -> list[Path]:
    """Return direct same-stem SRT candidates in deterministic priority order."""
    media = Path(source)
    try:
        canonical_parent = media.resolve(strict=True).parent
        scan_parent = media.parent.resolve(strict=True)
        if not _external_sibling_scan_allowed(scan_parent, canonical_parent):
            return []
        matches = []
        for entry in media.parent.iterdir():
            if (
                entry.suffix.lower() != ".srt"
                or entry.stem.casefold() != media.stem.casefold()
                or entry.is_symlink()
            ):
                continue
            try:
                if entry.is_file() and entry.resolve(strict=True).parent == canonical_parent:
                    matches.append(entry)
            except (OSError, RuntimeError):
                continue
    except (OSError, RuntimeError):
        return []
    return sorted(matches, key=lambda path: (path.stem != media.stem, path.name.casefold()))


def sibling_subtitle(source: str | Path) -> Path | None:
    """Find the first usable direct same-stem SRT without following candidate links."""
    from backend.services.studio.subtitle_codec import (
        SUBTITLE_GENERATED_MAX_BYTES,
        has_usable_subtitle,
    )

    for path in _sibling_candidates(source):
        if has_usable_subtitle(path, max_bytes=SUBTITLE_GENERATED_MAX_BYTES):
            return path
    return None


def read_subtitle_bytes(path: str | Path) -> bytes:
    """Read and normalize a bounded, structurally usable SRT file."""
    from backend.services.studio.subtitle_codec import (
        SubtitleTooLarge,
        SubtitleValidationError,
        normalize_subtitle_bytes,
    )

    try:
        with Path(path).open("rb") as stream:
            data = stream.read(SUBTITLE_MAX_BYTES * 4 + 1)
    except OSError as error:
        raise SourceReferenceError("subtitle file is unreadable") from error
    try:
        return normalize_subtitle_bytes(data, max_bytes=SUBTITLE_MAX_BYTES)
    except SubtitleTooLarge as error:
        raise SourceReferenceError("subtitle is empty or too large") from error
    except SubtitleValidationError as error:
        raise InvalidSubtitle("subtitle is invalid") from error


def atomic_write_bytes(path: Path, payload: bytes, *, mode: int = 0o600) -> None:
    """Atomically replace one project-private file and flush it before publication."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        descriptor = os.open(
            temporary,
            os.O_WRONLY
            | os.O_CREAT
            | os.O_EXCL
            | getattr(os, "O_BINARY", 0)
            | getattr(os, "O_NOFOLLOW", 0),
            mode,
        )
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    atomic_write_bytes(
        path,
        json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8"),
    )


def _atomic_json(path: Path, payload: dict[str, Any]) -> None:
    atomic_write_json(path, payload)


def resolve_subtitle(
    project_id: str,
    source: str | Path | None = None,
    *,
    duration: float | None = None,
    include_generated: bool = True,
) -> Path | None:
    """Resolve the first usable project subtitle, then a same-stem sibling.

    When ``include_generated`` is false, project-owned generated metadata files
    are excluded; callers that validate a source fingerprint own their reuse.
    """
    from backend.services.studio.subtitle_codec import (
        SUBTITLE_GENERATED_MAX_BYTES,
        has_usable_subtitle,
    )

    project = _project_directory(project_id)
    candidates: list[Path] = [project / "raw" / "input.srt"]
    if include_generated:
        candidates.append(project / "metadata" / "input.srt")
        metadata = project / "metadata"
        if metadata.is_dir():
            candidates.extend(
                path for path in sorted(metadata.glob("*.srt"))
                if path != project / "metadata" / "input.srt"
            )
    if source is not None:
        candidates.extend(_sibling_candidates(source))
    for path in candidates:
        if has_usable_subtitle(
            path,
            duration=duration,
            max_bytes=SUBTITLE_GENERATED_MAX_BYTES,
        ):
            return path
    return None


__all__ = [
    "InvalidSubtitle",
    "SUBTITLE_MAX_BYTES",
    "SourceReferenceError",
    "atomic_write_bytes",
    "atomic_write_json",
    "project_subtitle_path",
    "read_subtitle_bytes",
    "resolve_subtitle",
    "sibling_subtitle",
]
