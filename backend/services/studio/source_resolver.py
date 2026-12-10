"""Resolve Studio project media without assuming every source lives in ``raw/input.*``.

Desktop imports may reference a user-selected file in place. The project directory then
contains a small, durable pointer instead of a second copy of a multi-gigabyte video.
Web/Docker and legacy uploads keep the managed ``raw/input.*`` contract.
"""
from __future__ import annotations

import json
import hashlib
import os
import stat
import sys
import uuid
from pathlib import Path
from typing import Any


VIDEO_EXTENSION_ORDER = (
    ".mp4",
    ".mov",
    ".mkv",
    ".webm",
    ".avi",
    ".m4v",
    ".flv",
    ".ts",
    ".mts",
    ".m2ts",
    ".mpg",
    ".mpeg",
    ".wmv",
    ".3gp",
    ".ogv",
    ".vob",
)
VIDEO_SUFFIXES = frozenset(VIDEO_EXTENSION_ORDER)
SOURCE_LINK_NAME = "source-link.json"
SOURCE_LINK_SCHEMA = 1
SUBTITLE_MAX_BYTES = 2 * 1024 * 1024
SOURCE_TRANSITION_NAME = "source-transition.json"
SOURCE_TRANSITION_DIR = ".source-transition"


class SourceReferenceError(FileNotFoundError):
    code = "source_unavailable"


class LinkedSourceMissing(SourceReferenceError):
    code = "missing_source"


class LinkedSourceChanged(SourceReferenceError):
    code = "source_changed"


class InvalidSubtitle(SourceReferenceError):
    code = "subtitle_invalid"


def strip_windows_verbatim_prefix(value: str | Path) -> str:
    """Remove ``\\\\?\\`` from ordinary drive/UNC paths before passing them to media tools."""
    text = str(value)
    if sys.platform != "win32" or not text.startswith("\\\\?\\"):
        return text
    if text.startswith("\\\\?\\UNC\\"):
        return "\\\\" + text[len("\\\\?\\UNC\\") :]
    return text[len("\\\\?\\") :]


def _project_directory(project_id: str) -> Path:
    from backend.core.path_utils import get_projects_directory

    return get_projects_directory() / project_id


def source_link_path(project_id: str) -> Path:
    return _project_directory(project_id) / "raw" / SOURCE_LINK_NAME


def source_transition_path(project_id: str) -> Path:
    return _project_directory(project_id) / "metadata" / SOURCE_TRANSITION_NAME


def source_transition_backup_dir(project_id: str) -> Path:
    return _project_directory(project_id) / "metadata" / SOURCE_TRANSITION_DIR


def project_subtitle_path(project_id: str) -> Path:
    """Canonical writable location for a project-owned or attached subtitle."""
    path = _project_directory(project_id) / "raw" / "input.srt"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def canonical_media_file(path: str | Path, *, allowed_suffixes: set[str] | frozenset[str] = VIDEO_SUFFIXES) -> Path:
    """Canonicalize one readable regular media file and reject directories/special files."""
    value = str(path).strip()
    if not value:
        raise LinkedSourceMissing("source path is empty")
    raw = Path(value)
    try:
        resolved = Path(strip_windows_verbatim_prefix(raw.resolve(strict=True)))
        mode = resolved.stat().st_mode
    except (OSError, RuntimeError) as error:
        raise LinkedSourceMissing("source file is missing or inaccessible") from error
    if not stat.S_ISREG(mode):
        raise SourceReferenceError("source path is not a regular file")
    if resolved.suffix.lower() not in allowed_suffixes:
        raise SourceReferenceError("unsupported source file type")
    try:
        with resolved.open("rb"):
            pass
    except OSError as error:
        raise LinkedSourceMissing("source file is missing or inaccessible") from error
    return resolved


def fingerprint(path: str | Path) -> dict[str, int | str]:
    media = Path(path)
    info = media.stat()
    return {
        "path": strip_windows_verbatim_prefix(media),
        "name": media.name,
        "size": int(info.st_size),
        "mtime_ns": int(getattr(info, "st_mtime_ns", int(info.st_mtime * 1_000_000_000))),
    }


def sibling_subtitle(source: str | Path) -> Path | None:
    media = Path(source)
    try:
        canonical_parent = media.resolve(strict=True).parent
        matches = []
        for entry in media.parent.iterdir():
            if (
                entry.suffix.lower() != ".srt"
                or entry.stem.casefold() != media.stem.casefold()
            ):
                continue
            try:
                if entry.is_file() and entry.resolve(strict=True).parent == canonical_parent:
                    matches.append(entry)
            except (OSError, RuntimeError):
                continue
    except (OSError, RuntimeError):
        return None
    return sorted(matches, key=lambda path: (path.stem != media.stem, path.name.casefold()))[0] if matches else None


def read_subtitle_bytes(path: str | Path) -> bytes:
    """Read and normalize a bounded, structurally usable SRT file."""
    from backend.services.studio.subtitle_codec import (
        SUBTITLE_MAX_BYTES as CODEC_SUBTITLE_MAX_BYTES,
        SubtitleTooLarge,
        SubtitleValidationError,
        normalize_subtitle_bytes,
    )

    try:
        with Path(path).open("rb") as stream:
            data = stream.read(min(SUBTITLE_MAX_BYTES, CODEC_SUBTITLE_MAX_BYTES) + 1)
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
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0),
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


def write_source_link(
    project_id: str,
    video: str | Path,
    *,
    subtitle_origin: str | None = None,
    expected_fingerprint: dict[str, Any] | None = None,
) -> dict[str, Any]:
    media = canonical_media_file(video)
    current = fingerprint(media)
    if expected_fingerprint is not None and (
        current["size"] != expected_fingerprint.get("size")
        or current["mtime_ns"] != expected_fingerprint.get("mtime_ns")
    ):
        raise LinkedSourceChanged("linked source file changed")
    previous = read_source_link(project_id) or {}
    retained_origin = subtitle_origin if subtitle_origin is not None else previous.get("subtitle_origin")
    payload = {
        "schema_version": SOURCE_LINK_SCHEMA,
        "kind": "linked",
        **({"subtitle_origin": retained_origin} if retained_origin else {}),
        **current,
    }
    _atomic_json(source_link_path(project_id), payload)
    return payload


def clear_source_link(project_id: str) -> None:
    source_link_path(project_id).unlink(missing_ok=True)


def read_source_link(project_id: str) -> dict[str, Any] | None:
    path = source_link_path(project_id)
    if not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise LinkedSourceChanged("linked source metadata is invalid") from error
    if (
        not isinstance(payload, dict)
        or payload.get("schema_version") != SOURCE_LINK_SCHEMA
        or payload.get("kind") != "linked"
        or not isinstance(payload.get("path"), str)
    ):
        raise LinkedSourceChanged("linked source metadata is invalid")
    return payload


def transition_blocks_resolution(project_id: str) -> bool:
    """Fail closed while a source switch is only partially published."""
    path = source_transition_path(project_id)
    if not path.is_file():
        return False
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return True
    return not isinstance(payload, dict) or payload.get("phase") != "db_committed"


def input_snapshot_token(project_id: str, video: str | Path, subtitle: str | Path | None) -> str:
    """Hash the exact local input pair without exposing its path in public responses."""
    digest = hashlib.sha256()
    link = source_link_path(project_id)
    try:
        if link.is_file():
            digest.update(link.read_bytes())
    except OSError:
        digest.update(b"link-unreadable")
    for value in (video, subtitle):
        if value is None:
            digest.update(b"\0none")
            continue
        path = Path(value)
        try:
            info = path.stat()
            digest.update(
                f"\0{info.st_size}\0{getattr(info, 'st_mtime_ns', int(info.st_mtime * 1_000_000_000))}".encode()
            )
            if subtitle is not None and path == Path(subtitle):
                with path.open("rb") as stream:
                    digest.update(stream.read(SUBTITLE_MAX_BYTES + 1))
        except OSError:
            digest.update(b"\0missing")
    return digest.hexdigest()


def _managed_source(raw: Path) -> Path | None:
    if not raw.is_dir():
        return None
    preferred = [raw / f"input{suffix}" for suffix in VIDEO_EXTENSION_ORDER]
    candidates = [path for path in preferred if path.is_file()]
    candidates.extend(
        path
        for path in sorted(raw.glob("input.*"))
        if path.stem == "input" and path.suffix.lower() in VIDEO_SUFFIXES and path.is_file()
    )
    return candidates[0] if candidates else None


def resolve_source(project_id: str, *, verify: bool = True) -> Path:
    """Return the link record when present, otherwise the managed ``raw/input.*`` source."""
    if transition_blocks_resolution(project_id):
        raise SourceReferenceError("source transition is incomplete")
    raw = _project_directory(project_id) / "raw"
    linked = read_source_link(project_id)
    if linked is not None:
        try:
            media = canonical_media_file(linked["path"])
        except SourceReferenceError as error:
            raise LinkedSourceMissing("linked source file is missing or inaccessible") from error
        if verify:
            current = fingerprint(media)
            if current["size"] != linked.get("size") or current["mtime_ns"] != linked.get("mtime_ns"):
                raise LinkedSourceChanged("linked source file changed")
        return media
    managed = _managed_source(raw)
    if managed is not None:
        return managed
    raise FileNotFoundError(f"项目 {project_id} 没有源视频")


def resolve_subtitle(project_id: str, source: str | Path | None = None) -> Path | None:
    if transition_blocks_resolution(project_id):
        raise SourceReferenceError("source transition is incomplete")
    project = _project_directory(project_id)
    explicit = [project / "raw" / "input.srt", project / "metadata" / "input.srt"]
    for path in explicit:
        if path.is_file() and path.stat().st_size > 0:
            return path
    metadata = project / "metadata"
    if metadata.is_dir():
        for path in sorted(metadata.glob("*.srt")):
            try:
                if path.is_file() and path.stat().st_size > 0:
                    return path
            except OSError:
                continue
    if source is not None:
        sibling = sibling_subtitle(source)
        try:
            if sibling is not None and sibling.is_file() and sibling.stat().st_size > 0:
                return sibling
        except OSError:
            pass
    return None


def project_inputs(project_id: str, *, verify_linked: bool = True) -> tuple[Path, Path | None]:
    source = resolve_source(project_id, verify=verify_linked)
    return source, resolve_subtitle(project_id, source)


__all__ = [
    "LinkedSourceChanged",
    "LinkedSourceMissing",
    "InvalidSubtitle",
    "SOURCE_LINK_NAME",
    "SOURCE_TRANSITION_DIR",
    "SOURCE_TRANSITION_NAME",
    "SUBTITLE_MAX_BYTES",
    "SourceReferenceError",
    "VIDEO_SUFFIXES",
    "canonical_media_file",
    "clear_source_link",
    "fingerprint",
    "input_snapshot_token",
    "project_inputs",
    "project_subtitle_path",
    "read_source_link",
    "read_subtitle_bytes",
    "resolve_source",
    "resolve_subtitle",
    "source_transition_backup_dir",
    "source_transition_path",
    "sibling_subtitle",
    "source_link_path",
    "strip_windows_verbatim_prefix",
    "transition_blocks_resolution",
    "atomic_write_bytes",
    "atomic_write_json",
    "write_source_link",
]
