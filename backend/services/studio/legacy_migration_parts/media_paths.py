"""Path confinement, hardlink materialization, media probing, and parsing helpers."""
from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import shutil
from datetime import timezone
from pathlib import Path
from typing import Any

from backend.pipeline.quality import to_seconds

logger = logging.getLogger("backend.services.studio.legacy_migration")


def _mig():
    from backend.services.studio import legacy_migration

    return legacy_migration


def _iso_or_now(value: Any, fallback: str) -> str:
    if hasattr(value, "isoformat"):
        dt = value
        if getattr(dt, "tzinfo", None) is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.isoformat()
    if isinstance(value, str) and value.strip():
        return value.strip()
    return fallback


def _finite_score(value: Any) -> float:
    if value is None or isinstance(value, bool):
        return 0.0
    try:
        score = float(value)
    except (TypeError, ValueError):
        return 0.0
    return score if math.isfinite(score) else 0.0


def _parse_seconds(raw: Any, fallback: float = 0.0) -> float:
    if raw is None or isinstance(raw, bool):
        return fallback
    if isinstance(raw, (int, float)):
        val = float(raw)
        return val if math.isfinite(val) and val >= 0 else fallback
    if isinstance(raw, str) and raw.strip():
        text = raw.strip()
        try:
            val = float(text)
            return val if math.isfinite(val) and val >= 0 else fallback
        except ValueError:
            pass
        try:
            val = float(to_seconds(text))
            return val if math.isfinite(val) and val >= 0 else fallback
        except Exception:  # noqa: BLE001
            return fallback
    return fallback


def _is_confined_mp4(candidate: Path, allowed_roots: tuple[Path, ...]) -> bool:
    try:
        if candidate.is_symlink() or not candidate.is_file():
            return False
        if candidate.suffix.lower() != ".mp4" or candidate.stat().st_size <= 0:
            return False
        resolved = candidate.resolve()
    except OSError:
        return False
    for root in allowed_roots:
        try:
            resolved.relative_to(root)
            return True
        except ValueError:
            continue
    return False


def _confined_studio_output_dir(project_dir: Path) -> Path | None:
    """Validate and create ``<project_dir>/output/studio`` without traversing symlinks."""
    try:
        if project_dir.is_symlink() or not project_dir.is_dir():
            return None
        canon_root = project_dir.resolve()
        current = canon_root
        for part in ("output", "studio"):
            nxt = current / part
            if nxt.is_symlink():
                return None
            if not nxt.exists():
                nxt.mkdir(parents=False, exist_ok=True)
            if nxt.is_symlink() or not nxt.is_dir():
                return None
            resolved_nxt = nxt.resolve()
            try:
                resolved_nxt.relative_to(canon_root)
            except ValueError:
                return None
            current = resolved_nxt
        return current
    except OSError:
        return None


def _materialize_studio_video(src: Path, project_dir: Path, filename: str) -> bool:
    """Hardlink ``src`` into confined ``<project_dir>/output/studio/<filename>`` without altering ``src``."""
    studio_dir = _confined_studio_output_dir(project_dir)
    if studio_dir is None:
        logger.warning("Refusing unconfined studio output dir under %s", project_dir)
        return False
    dst = studio_dir / filename
    tmp = dst.with_suffix(f".{os.getpid()}.part.mp4")
    try:
        if dst.is_symlink():
            return False
        if dst.is_file() and dst.stat().st_size > 0:
            return True
        tmp.unlink(missing_ok=True)
        try:
            os.link(src, tmp)
        except OSError:
            shutil.copy2(src, tmp)
        os.replace(tmp, dst)
        return True
    except OSError as exc:
        logger.warning("Could not materialize legacy video %s -> %s: %s", src.name, dst.name, exc)
        return False
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass


def _probe_optional(video: Path | None) -> dict[str, Any]:
    if video is None:
        return {}
    try:
        from backend.services.publish_export import _probe

        info = _probe(video)
        return info if isinstance(info, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def _source_key(clip_ids: list[str]) -> str:
    return hashlib.sha256(json.dumps(clip_ids).encode("utf-8")).hexdigest()


def _sanitize_tags(raw_tags: Any) -> list[str]:
    if not isinstance(raw_tags, list):
        return []
    out: list[str] = []
    for item in raw_tags:
        if isinstance(item, str) and item.strip():
            out.append(item.strip()[:40])
        if len(out) >= 12:
            break
    return out


def _collection_candidate_names(col: dict[str, Any]) -> tuple[str, ...]:
    from backend.utils.video_processor import VideoProcessor

    names: list[str] = []
    title = col.get("name") or ""
    safe_title = VideoProcessor.sanitize_filename(title) if title else ""
    for prefix in dict.fromkeys(p for p in (col.get("id") or "", col.get("orig_id") or "") if p):
        if title:
            names.append(f"{prefix}_{title}.mp4")
        if safe_title:
            names.append(f"{prefix}_{safe_title}.mp4")
        names.append(f"collection_{prefix}.mp4")
        names.append(f"{prefix}.mp4")
    if safe_title:
        names.append(f"{safe_title}.mp4")
    if title:
        names.append(f"{title}.mp4")
    return tuple(dict.fromkeys(names))


def _find_existing_source_video(project_dir: Path) -> Path | None:
    """Locate source video inside ``project_dir / 'raw'`` without creating directories."""
    raw_dir = project_dir / "raw"
    if raw_dir.is_symlink() or not raw_dir.is_dir():
        return None
    preferred = raw_dir / "input.mp4"
    if not preferred.is_symlink() and preferred.is_file():
        return preferred
    media_exts = {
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
    }
    try:
        for entry in sorted(raw_dir.iterdir()):
            if not entry.is_symlink() and entry.is_file() and entry.suffix.lower() in media_exts:
                return entry
    except OSError:
        return None
    return None


def _resolve_legacy_video(
    raw_path: Any,
    *,
    project_id: str,
    project_dir: Path,
    allowed_roots: tuple[Path, ...],
    subdir: str,
    prefixes: tuple[str, ...] = (),
    explicit_names: tuple[str, ...] = (),
) -> Path | None:
    candidates: list[Path] = []
    if isinstance(raw_path, str) and raw_path.strip():
        p = Path(raw_path.strip())
        candidates.append(p if p.is_absolute() else (project_dir / p))
    local_dir = project_dir / "output" / subdir
    if local_dir.is_dir() and not local_dir.is_symlink():
        for fname in explicit_names:
            if fname and "/" not in fname and "\\" not in fname and fname not in (".", ".."):
                candidates.append(local_dir / fname)
        for prefix in prefixes:
            if prefix and all(ch.isalnum() or ch in "-_" for ch in prefix):
                candidates.extend(sorted(local_dir.glob(f"{prefix}_*.mp4")))
                candidates.append(local_dir / f"{prefix}.mp4")
    shared_dir = _mig().get_data_directory() / "output" / subdir
    if shared_dir.is_dir() and not shared_dir.is_symlink():
        safe_pid = project_id if project_id and all(ch.isalnum() or ch in "-_" for ch in project_id) else ""
        for prefix in prefixes:
            if not (prefix and all(ch.isalnum() or ch in "-_" for ch in prefix)):
                continue
            if safe_pid:
                candidates.extend(sorted(shared_dir.glob(f"{prefix}_{safe_pid}*.mp4")))
                candidates.extend(sorted(shared_dir.glob(f"{safe_pid}_{prefix}*.mp4")))
            if len(prefix) >= 32 and "-" in prefix:
                candidates.extend(sorted(shared_dir.glob(f"{prefix}_*.mp4")))
                candidates.append(shared_dir / f"{prefix}.mp4")
    for cand in candidates:
        if _is_confined_mp4(cand, allowed_roots):
            return cand
    return None
