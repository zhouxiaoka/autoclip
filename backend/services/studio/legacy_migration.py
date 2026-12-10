"""Idempotent, non-destructive bridge projecting legacy Clip/Collection projects into Studio.

Pre-Studio releases (and bundled example / CLI pipelines) persisted finished clips and
collections as SQLAlchemy ``Clip`` / ``Collection`` rows plus ``output/clips/*.mp4`` and
``metadata/clips_metadata.json``, without a ``metadata/studio.json`` workspace.

When such a project is opened in Studio, ``ensure_legacy_migrated`` projects its historical
clips and collections into valid Studio ``Draft`` records and zero-copy completed ``jobs``
(hard-linking existing project-confined ``.mp4`` files into ``output/studio/<job_id>.mp4``),
stamping ``legacy_migrated_at`` once all drafts and available media jobs are persisted so
repeated reads are O(1) and subsequent user edits or deletions in Studio are never overwritten.
"""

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

from sqlalchemy.orm import Session

from backend.core.path_utils import get_data_directory
from backend.models.clip import Clip, ClipStatus
from backend.models.collection import Collection, CollectionStatus, clip_collection
from backend.models.project import Project
from backend.pipeline.quality import to_seconds
from backend.services.studio import store
from backend.services.studio.models import Draft, PostCopy, Preferences, Scene

logger = logging.getLogger(__name__)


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
        logger.warning(
            "Could not materialize legacy video %s -> %s: %s", src.name, dst.name, exc
        )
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


def _read_filesystem_manifest_list(
    project_dir: Path,
    filenames: tuple[str, ...],
    list_key: str,
) -> list[dict[str, Any]]:
    subdirs = (
        Path("metadata"),
        Path("output") / "metadata",
        Path("step6_video"),
        Path("."),
    )
    for sub in subdirs:
        for fn in filenames:
            cand = project_dir / sub / fn
            if cand.is_file() and not cand.is_symlink():
                try:
                    loaded = json.loads(cand.read_text(encoding="utf-8"))
                    if isinstance(loaded, dict) and isinstance(
                        loaded.get(list_key), list
                    ):
                        loaded = loaded[list_key]
                    if isinstance(loaded, list):
                        return [row for row in loaded if isinstance(row, dict)]
                except (OSError, ValueError):
                    continue
    return []


def _read_deleted_collection_ids(project_dir: Path) -> set[str]:
    deleted: set[str] = set()
    for cand in (
        project_dir / "deleted_collections.json",
        project_dir / "metadata" / "deleted_collections.json",
    ):
        if not cand.is_file() or cand.is_symlink():
            continue
        try:
            loaded = json.loads(cand.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        raw = loaded.get("deleted_collection_ids") if isinstance(loaded, dict) else None
        if isinstance(raw, list):
            deleted.update(str(x) for x in raw if x is not None)
    return deleted


def _snapshot_legacy_records(
    project_id: str,
    project_dir: Path,
    db: Session | None,
) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    """Read SQLite legacy Project/Clip/Collection rows into plain dicts outside store locks."""

    def _query(
        session: Session,
    ) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
        project = session.query(Project).filter(Project.id == project_id).first()
        config = dict(
            (getattr(project, "processing_config", None) or {}) if project else {}
        )
        raw_clips = (
            session.query(Clip)
            .filter(Clip.project_id == project_id)
            .order_by(Clip.start_time.asc(), Clip.created_at.asc())
            .all()
        )
        clips_out: list[dict[str, Any]] = []
        for row in raw_clips:
            status_val = getattr(row.status, "value", row.status)
            if str(status_val).lower() != ClipStatus.COMPLETED.value:
                continue
            meta = row.clip_metadata if isinstance(row.clip_metadata, dict) else {}
            clips_out.append(
                {
                    "id": str(row.id),
                    "meta_id": str(meta.get("id"))
                    if meta.get("id") is not None
                    else None,
                    "title": str(
                        meta.get("generated_title")
                        or row.title
                        or meta.get("outline")
                        or ""
                    ).strip(),
                    "raw_title": str(row.title or "").strip(),
                    "description": str(
                        row.recommendation_reason
                        or row.description
                        or meta.get("recommend_reason")
                        or ""
                    ).strip(),
                    "start": _parse_seconds(
                        meta.get("start_time"), _parse_seconds(row.start_time, 0.0)
                    ),
                    "end": _parse_seconds(
                        meta.get("end_time"), _parse_seconds(row.end_time, 0.0)
                    ),
                    "score": _finite_score(
                        row.score if row.score is not None else meta.get("final_score")
                    ),
                    "video_path": row.video_path or meta.get("video_path"),
                    "tags": row.tags
                    if isinstance(row.tags, list)
                    else meta.get("tags"),
                    "created_at": _iso_or_now(getattr(row, "created_at", None), ""),
                }
            )

        raw_cols = (
            session.query(Collection)
            .filter(Collection.project_id == project_id)
            .order_by(Collection.created_at.asc())
            .all()
        )
        cols_out: list[dict[str, Any]] = []
        for col in raw_cols:
            status_val = getattr(col.status, "value", col.status)
            if str(status_val).lower() in (
                CollectionStatus.DELETED.value,
                CollectionStatus.ERROR.value,
            ):
                continue
            cmeta = (
                col.collection_metadata
                if isinstance(col.collection_metadata, dict)
                else {}
            )
            ordered_ids: list[str] = []
            raw_ids = cmeta.get("clip_ids")
            if isinstance(raw_ids, list) and raw_ids:
                ordered_ids = [str(cid) for cid in raw_ids if cid is not None]
            if not ordered_ids:
                assoc_rows = session.execute(
                    clip_collection.select()
                    .where(clip_collection.c.collection_id == col.id)
                    .order_by(clip_collection.c.order_index.asc())
                ).fetchall()
                ordered_ids = [
                    str(assoc.clip_id)
                    for assoc in assoc_rows
                    if getattr(assoc, "clip_id", None)
                ]
            cols_out.append(
                {
                    "id": str(col.id),
                    "orig_id": str(cmeta.get("original_id") or "").strip(),
                    "name": str(
                        col.name or cmeta.get("collection_title") or ""
                    ).strip(),
                    "description": str(
                        col.description or cmeta.get("collection_summary") or ""
                    ).strip(),
                    "clip_ids": ordered_ids,
                    "video_path": col.export_path or col.video_path,
                    "tags": col.tags
                    if isinstance(col.tags, list)
                    else cmeta.get("tags"),
                    "created_at": _iso_or_now(getattr(col, "created_at", None), ""),
                }
            )
        return config, clips_out, cols_out

    try:
        if db is not None:
            config, clips_out, cols_out = _query(db)
        else:
            from backend.core.database import SessionLocal

            with SessionLocal() as session:
                config, clips_out, cols_out = _query(session)
    except Exception:  # noqa: BLE001 - mock/uninitialized DB sessions fall back cleanly
        logger.debug("Skipping SQLite legacy query for %s", project_id, exc_info=True)
        config, clips_out, cols_out = {}, [], []

    if not clips_out:
        for idx, meta in enumerate(
            _read_filesystem_manifest_list(
                project_dir, ("clips_metadata.json",), "clips"
            ),
            start=1,
        ):
            cid = str(meta.get("id") or idx)
            clips_out.append(
                {
                    "id": cid,
                    "meta_id": cid,
                    "title": str(
                        meta.get("generated_title")
                        or meta.get("title")
                        or meta.get("outline")
                        or ""
                    ).strip(),
                    "raw_title": str(meta.get("title") or "").strip(),
                    "description": str(
                        meta.get("recommend_reason")
                        or meta.get("recommendation_reason")
                        or ""
                    ).strip(),
                    "start": _parse_seconds(
                        meta.get("start_time_seconds", meta.get("start_time")), 0.0
                    ),
                    "end": _parse_seconds(
                        meta.get("end_time_seconds", meta.get("end_time")), 0.0
                    ),
                    "score": _finite_score(meta.get("final_score")),
                    "video_path": meta.get("video_path"),
                    "tags": meta.get("tags"),
                    "created_at": "",
                }
            )

    if not cols_out:
        deleted_ids = _read_deleted_collection_ids(project_dir)
        manifest_rows = _read_filesystem_manifest_list(
            project_dir,
            ("collections_metadata.json", "step5_collections.json"),
            "collections",
        )
        manifest_ids = {
            str(cmeta.get("id") or idx)
            for idx, cmeta in enumerate(manifest_rows, start=1)
        }
        # If deleted_collections.json holds DB UUID tombstones that cannot map to manifest IDs
        # after the last DB collection was deleted, skip manifest resurrection completely.
        if not deleted_ids or deleted_ids.issubset(manifest_ids):
            for idx, cmeta in enumerate(manifest_rows, start=1):
                cid = str(cmeta.get("id") or idx)
                if cid in deleted_ids:
                    continue
                raw_ids = cmeta.get("clip_ids")
                ordered_ids = (
                    [str(x) for x in raw_ids if x is not None]
                    if isinstance(raw_ids, list)
                    else []
                )
                cols_out.append(
                    {
                        "id": cid,
                        "orig_id": cid,
                        "name": str(
                            cmeta.get("collection_title") or cmeta.get("name") or ""
                        ).strip(),
                        "description": str(
                            cmeta.get("collection_summary")
                            or cmeta.get("description")
                            or ""
                        ).strip(),
                        "clip_ids": ordered_ids,
                        "video_path": cmeta.get("export_path")
                        or cmeta.get("video_path"),
                        "tags": cmeta.get("tags"),
                        "created_at": "",
                    }
                )
    return config, clips_out, cols_out


def _collection_candidate_names(col: dict[str, Any]) -> tuple[str, ...]:
    from backend.utils.video_processor import VideoProcessor

    names: list[str] = []
    title = col.get("name") or ""
    safe_title = VideoProcessor.sanitize_filename(title) if title else ""
    for prefix in dict.fromkeys(
        p for p in (col.get("id") or "", col.get("orig_id") or "") if p
    ):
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
            if (
                not entry.is_symlink()
                and entry.is_file()
                and entry.suffix.lower() in media_exts
            ):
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
            if (
                fname
                and "/" not in fname
                and "\\" not in fname
                and fname not in (".", "..")
            ):
                candidates.append(local_dir / fname)
        for prefix in prefixes:
            if prefix and all(ch.isalnum() or ch in "-_" for ch in prefix):
                candidates.extend(sorted(local_dir.glob(f"{prefix}_*.mp4")))
                candidates.append(local_dir / f"{prefix}.mp4")
    shared_dir = get_data_directory() / "output" / subdir
    if shared_dir.is_dir() and not shared_dir.is_symlink():
        safe_pid = (
            project_id
            if project_id and all(ch.isalnum() or ch in "-_" for ch in project_id)
            else ""
        )
        for prefix in prefixes:
            if not (prefix and all(ch.isalnum() or ch in "-_" for ch in prefix)):
                continue
            # Shared output directory requires explicit project-id scoping or a globally unique UUID prefix.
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


def _has_native_studio_state(data: dict[str, Any]) -> bool:
    if (
        bool(data.get("output_variants"))
        or data.get("plan") is not None
        or data.get("generation") is not None
        or data.get("analysis") is not None
    ):
        return True
    drafts = [d for d in (data.get("drafts") or []) if isinstance(d, dict)]
    return bool(drafts) and any(
        d.get("origin") not in ("legacy", "legacy-collection") for d in drafts
    )


def _needs_store_recovery(project_id: str, data: dict[str, Any]) -> bool:
    """True only when ``store.recover`` would mutate or settle stale/pending state."""
    path = store.directory(project_id) / "metadata" / "studio.json"
    if path in store._io_failures or path in store._pending_links:
        return True
    if store.has_pending_receipts(project_id):
        return True
    if store.interrupted_run(data):
        return True
    instance = store.INSTANCE
    analysis = data.get("analysis")
    if isinstance(analysis, dict) and analysis.get("status") == "running" and not analysis.get("instance"):
        return True
    variants_by_id = {
        v.get("id"): v
        for v in (data.get("output_variants") or [])
        if isinstance(v, dict) and v.get("id")
    }
    for job in data.get("jobs") or []:
        if not isinstance(job, dict):
            continue
        if job.get("status") == "completed" and job.get("cover_pending") and job.get("instance") != instance:
            return True
        if job.get("status") in ("queued", "running") and job.get("instance") != instance:
            return True
        links = job.get("variant_links")
        if job.get("status") == "completed" and isinstance(links, list):
            for entry in links:
                if isinstance(entry, str):
                    vid = entry
                elif isinstance(entry, (list, tuple)) and len(entry) == 5 and isinstance(entry[0], str):
                    vid = entry[0]
                else:
                    continue
                linked = variants_by_id.get(vid)
                if linked and linked.get("status") in ("queued", "running", "preparing"):
                    return True
    for variant in data.get("output_variants") or []:
        if not isinstance(variant, dict):
            continue
        cover_job = variant.get("cover_job") or {}
        if cover_job.get("status") in ("queued", "running") and cover_job.get("instance") != instance:
            return True
        if (
            variant.get("status") == "queued"
            and not variant.get("render_job_id")
            and variant.get("render_dispatch_claimed")
            and variant.get("render_dispatch_instance") != instance
        ):
            return True
        if variant.get("status") == "preparing" and variant.get("instance") != instance:
            return True
    return False


def ensure_legacy_migrated(
    project_id: str,
    db: Session | None = None,
    *,
    force_backfill: bool = False,
) -> dict[str, Any]:
    """Ensure legacy Clip/Collection records for ``project_id`` are projected into ``studio.json``."""
    # Truly lock-free fast path (Sentry PYTHON-FASTAPI-B3): read the atomically-replaced
    # studio.json snapshot without acquiring project_lock when the project is already
    # migrated or native Studio and has no stale/pending recovery work.
    fast_data = store.read_unlocked_snapshot(project_id)
    if fast_data is not None:
        fast_pending = set(fast_data.get("legacy_media_pending") or [])
        already_ready = (
            (bool(fast_data.get("legacy_migrated_at")) and not fast_pending)
            or (not force_backfill and not fast_pending and _has_native_studio_state(fast_data))
        )
        if already_ready and not _needs_store_recovery(project_id, fast_data):
            return fast_data

    data = store.recover(project_id)
    pending_media = set(data.get("legacy_media_pending") or [])
    if data.get("legacy_migrated_at") and not pending_media:
        return data
    if not force_backfill and not pending_media and _has_native_studio_state(data):
        return data

    project_dir = store.directory(project_id)
    if not project_dir.is_dir():
        return data
    config, raw_clips, raw_collections = _snapshot_legacy_records(
        project_id, project_dir, db
    )
    if not raw_clips and not raw_collections:
        return data

    source_video = _find_existing_source_video(project_dir)

    source_info = _probe_optional(source_video)
    source_duration = float(source_info.get("duration") or 0.0)
    default_w = int(source_info.get("width") or 1920)
    default_h = int(source_info.get("height") or 1080)

    allowed_roots = (
        project_dir.resolve(),
        (get_data_directory() / "output").resolve(),
    )

    try:
        prefs = Preferences.model_validate(config.get("creative") or {})
    except Exception:  # noqa: BLE001
        prefs = Preferences()
    aspect = prefs.aspect
    layout = "blur" if aspect == "portrait" else "fit"
    language = prefs.language

    valid_clips: list[dict[str, Any]] = []
    clips_by_id: dict[str, dict[str, Any]] = {}
    for item in raw_clips:
        start_raw = float(item["start"])
        end_raw = float(item["end"])
        if source_duration > 0 and end_raw > source_duration:
            end_raw = source_duration
        if not (math.isfinite(start_raw) and math.isfinite(end_raw)) or start_raw < 0:
            continue
        start = round(start_raw, 3)
        end = round(end_raw, 3)
        if end - start < 0.1:
            continue
        prefixes = tuple(
            dict.fromkeys(p for p in (item["id"], item.get("meta_id") or "") if p)
        )
        mp4 = _resolve_legacy_video(
            item.get("video_path"),
            project_id=project_id,
            project_dir=project_dir,
            allowed_roots=allowed_roots,
            subdir="clips",
            prefixes=prefixes,
        )
        media_info = _probe_optional(mp4) if mp4 is not None else {}
        probed_dur = float(media_info.get("duration") or 0.0)
        enriched = {
            **item,
            "start": start,
            "end": end,
            "mp4": mp4,
            "width": int(media_info.get("width") or default_w),
            "height": int(media_info.get("height") or default_h),
            "delivered_duration": round(probed_dur, 3)
            if math.isfinite(probed_dur) and probed_dur > 0
            else round(end - start, 3),
        }
        valid_clips.append(enriched)
        clips_by_id[item["id"]] = enriched
        if item.get("meta_id"):
            clips_by_id.setdefault(str(item["meta_id"]), enriched)

    ordered_clips = sorted(
        valid_clips, key=lambda c: (-c["score"], c["start"], c["id"])
    )

    prepared_collections: list[dict[str, Any]] = []
    for col in raw_collections:
        member_clips = [
            clips_by_id[cid] for cid in col["clip_ids"] if cid in clips_by_id
        ][:30]
        if not member_clips:
            continue
        mp4 = _resolve_legacy_video(
            col.get("video_path"),
            project_id=project_id,
            project_dir=project_dir,
            allowed_roots=allowed_roots,
            subdir="collections",
            prefixes=tuple(
                dict.fromkeys(p for p in (col["id"], col.get("orig_id") or "") if p)
            ),
            explicit_names=_collection_candidate_names(col),
        )
        media_info = _probe_optional(mp4) if mp4 is not None else {}
        probed_dur = float(media_info.get("duration") or 0.0)
        scene_dur = round(sum(m["end"] - m["start"] for m in member_clips), 3)
        prepared_collections.append(
            {
                **col,
                "members": member_clips,
                "mp4": mp4,
                "width": int(media_info.get("width") or default_w),
                "height": int(media_info.get("height") or default_h),
                "delivered_duration": round(probed_dur, 3)
                if math.isfinite(probed_dur) and probed_dur > 0
                else scene_dur,
            }
        )

    with store.project_lock(project_id):
        from backend.core.project_cancellation import is_cancelled

        data = store.recover(project_id)
        if is_cancelled(project_id) or not project_dir.is_dir():
            return data
        pending_media = set(data.get("legacy_media_pending") or [])
        if data.get("legacy_migrated_at") and not pending_media:
            return data
        if not force_backfill and not pending_media and _has_native_studio_state(data):
            return data

        stamp = store.now()
        existing_drafts: list[dict[str, Any]] = list(data.get("drafts") or [])
        drafts_by_id: dict[str, dict[str, Any]] = {
            str(d.get("id")): d
            for d in existing_drafts
            if isinstance(d, dict) and d.get("id")
        }
        existing_jobs: list[dict[str, Any]] = list(data.get("jobs") or [])
        existing_job_ids = {
            j.get("job_id") for j in existing_jobs if isinstance(j, dict)
        }
        legacy_links: dict[str, str] = dict(data.get("legacy_editors") or {})
        migrated_records: set[str] = set(data.get("legacy_migrated_records") or [])

        new_drafts: list[dict[str, Any]] = []
        new_jobs: list[dict[str, Any]] = []
        still_pending_media: list[str] = []
        expected_job_for_key: dict[str, str] = {}
        expected_draft_for_key: dict[str, str] = {}

        # 1. Collections first (multi-scene compilations), deduplicated by record ID.
        for col in prepared_collections:
            col_id = col["id"]
            record_key = f"col:{col_id}"
            member_ids = [m["id"] for m in col["members"]]
            skey = _source_key(member_ids)
            det_draft_id = (
                "legacy-col-"
                + hashlib.sha1(f"{project_id}:{col_id}".encode("utf-8")).hexdigest()[
                    :16
                ]
            )
            job_id = hashlib.md5(
                f"legacy-col-job:{project_id}:{col_id}".encode("utf-8")
            ).hexdigest()
            expected_job_for_key[record_key] = job_id
            created_at = col["created_at"] or stamp
            title = (col["name"] or "历史合集")[:200]
            scenes = [
                Scene(
                    id="sc-"
                    + hashlib.sha1(
                        f"{col_id}:{idx}:{m['id']}".encode("utf-8")
                    ).hexdigest()[:12],
                    label=(m["title"] or m["raw_title"] or f"片段 {idx + 1}")[:120],
                    start=m["start"],
                    end=m["end"],
                    evidence=m["description"][:1000],
                )
                for idx, m in enumerate(col["members"])
            ]
            canonical_draft = Draft(
                id=det_draft_id,
                title=title,
                hook=col["description"][:120],
                scenes=scenes,
                language=language,
                aspect=aspect,
                layout=layout,
                subtitles=True,
                revision=1,
                updated_at=created_at,
                origin="legacy-collection",
            ).model_dump()

            draft_dict = drafts_by_id.get(det_draft_id)
            if draft_dict is None and record_key not in migrated_records:
                draft_dict = canonical_draft
                new_drafts.append(draft_dict)
                drafts_by_id[det_draft_id] = draft_dict
            migrated_records.add(record_key)
            legacy_links.setdefault(skey, det_draft_id)
            if draft_dict is not None:
                expected_draft_for_key[record_key] = str(draft_dict["id"])

            if col["mp4"] is not None and draft_dict is not None:
                if job_id not in existing_job_ids:
                    if _materialize_studio_video(
                        col["mp4"], project_dir, f"{job_id}.mp4"
                    ):
                        post = PostCopy(
                            title=title[:100],
                            description=col["description"][:2000],
                            tags=_sanitize_tags(col.get("tags")),
                        ).model_dump()
                        draft_rev = int(draft_dict.get("revision") or 1)
                        is_edited = (
                            draft_rev != 1
                            or draft_dict.get("scenes") != canonical_draft["scenes"]
                        )
                        job_rev = 0 if is_edited else 1
                        job_snap = (
                            {**canonical_draft, "id": draft_dict["id"], "revision": 0}
                            if is_edited
                            else draft_dict
                        )
                        new_jobs.append(
                            {
                                "job_id": job_id,
                                "draft_id": draft_dict["id"],
                                "title": title if is_edited else draft_dict["title"],
                                "revision": job_rev,
                                "status": "completed",
                                "percent": 100,
                                "brand_outro": False,
                                "template": "classic",
                                "requested_template": "classic",
                                "created_at": created_at,
                                "finished_at": created_at,
                                "post": post,
                                "snapshot": job_snap,
                                "result": {
                                    "width": col["width"],
                                    "height": col["height"],
                                    "duration": col["delivered_duration"],
                                    "warnings": [],
                                },
                            }
                        )
                        existing_job_ids.add(job_id)
                    else:
                        still_pending_media.append(record_key)

        # 2. Individual legacy clips, deduplicated by clip record ID (while honoring pre-upgrade single-clip edits).
        for clip in ordered_clips:
            clip_id = clip["id"]
            record_key = f"clip:{clip_id}"
            skey = _source_key([clip_id])
            det_draft_id = (
                "legacy-clip-"
                + hashlib.sha1(f"{project_id}:{clip_id}".encode("utf-8")).hexdigest()[
                    :16
                ]
            )
            job_id = hashlib.md5(
                f"legacy-clip-job:{project_id}:{clip_id}".encode("utf-8")
            ).hexdigest()
            expected_job_for_key[record_key] = job_id
            created_at = clip["created_at"] or stamp
            title = (clip["title"] or clip["raw_title"] or "历史切片")[:200]
            scene = Scene(
                id="sc-"
                + hashlib.sha1(
                    f"{project_id}:scene:{clip_id}".encode("utf-8")
                ).hexdigest()[:12],
                label=title[:120],
                start=clip["start"],
                end=clip["end"],
                evidence=clip["description"][:1000],
            )
            canonical_draft = Draft(
                id=det_draft_id,
                title=title,
                hook="",
                scenes=[scene],
                language=language,
                aspect=aspect,
                layout=layout,
                subtitles=True,
                revision=1,
                updated_at=created_at,
                origin="legacy",
            ).model_dump()

            linked_id = legacy_links.get(skey)
            pre_edited = (
                drafts_by_id.get(linked_id)
                if linked_id
                and linked_id != det_draft_id
                and not linked_id.startswith("legacy-col-")
                and linked_id in drafts_by_id
                else None
            )
            draft_dict = pre_edited or drafts_by_id.get(det_draft_id)
            if draft_dict is None and record_key not in migrated_records:
                draft_dict = canonical_draft
                new_drafts.append(draft_dict)
                drafts_by_id[det_draft_id] = draft_dict
            migrated_records.add(record_key)
            if draft_dict is not None:
                expected_draft_for_key[record_key] = str(draft_dict["id"])
                if skey not in legacy_links or legacy_links[skey].startswith(
                    "legacy-col-"
                ):
                    legacy_links[skey] = draft_dict["id"]

            if clip["mp4"] is not None and draft_dict is not None:
                if job_id not in existing_job_ids:
                    if _materialize_studio_video(
                        clip["mp4"], project_dir, f"{job_id}.mp4"
                    ):
                        post = PostCopy(
                            title=title[:100],
                            description=clip["description"][:2000],
                            tags=_sanitize_tags(clip.get("tags")),
                        ).model_dump()
                        draft_rev = int(draft_dict.get("revision") or 1)
                        is_edited = (
                            pre_edited is not None
                            or draft_rev != 1
                            or draft_dict.get("scenes") != canonical_draft["scenes"]
                        )
                        job_rev = 0 if is_edited else 1
                        job_snap = (
                            {**canonical_draft, "id": draft_dict["id"], "revision": 0}
                            if is_edited
                            else draft_dict
                        )
                        new_jobs.append(
                            {
                                "job_id": job_id,
                                "draft_id": draft_dict["id"],
                                "title": title if is_edited else draft_dict["title"],
                                "revision": job_rev,
                                "status": "completed",
                                "percent": 100,
                                "brand_outro": False,
                                "template": "classic",
                                "requested_template": "classic",
                                "created_at": created_at,
                                "finished_at": created_at,
                                "post": post,
                                "snapshot": job_snap,
                                "result": {
                                    "width": clip["width"],
                                    "height": clip["height"],
                                    "duration": clip["delivered_duration"],
                                    "warnings": [],
                                },
                            }
                        )
                        existing_job_ids.add(job_id)
                    else:
                        still_pending_media.append(record_key)

        for pkey in sorted(pending_media):
            if pkey in still_pending_media:
                continue
            p_job = expected_job_for_key.get(pkey)
            if p_job and p_job in existing_job_ids:
                continue
            p_draft = expected_draft_for_key.get(pkey)
            if pkey in migrated_records and not p_draft:
                continue
            if p_draft and p_draft not in drafts_by_id:
                continue
            still_pending_media.append(pkey)

        data["drafts"] = existing_drafts + new_drafts
        data["jobs"] = existing_jobs + new_jobs
        if legacy_links:
            data["legacy_editors"] = legacy_links
        data["legacy_migrated_records"] = sorted(migrated_records)
        if still_pending_media:
            data["legacy_media_pending"] = still_pending_media
        else:
            data.pop("legacy_media_pending", None)
            data["legacy_migrated_at"] = data.get("legacy_migrated_at") or stamp
        store.write(project_id, data)
        return store.read(project_id)
