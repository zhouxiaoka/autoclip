"""Idempotent, non-destructive bridge projecting legacy Clip/Collection projects into Studio.

Pre-Studio releases (and bundled example / CLI pipelines) persisted finished clips and
collections as SQLAlchemy ``Clip`` / ``Collection`` rows plus ``output/clips/*.mp4`` and
``metadata/clips_metadata.json``, without a ``metadata/studio.json`` workspace.

When such a project is opened in Studio, ``ensure_legacy_migrated`` projects its historical
clips and collections into valid Studio ``Draft`` records and zero-copy completed ``jobs``
(hard-linking existing project-confined ``.mp4`` files into ``output/studio/<job_id>.mp4``),
stamping ``legacy_migrated_at`` so repeated reads are O(1) and subsequent user edits or
deletions in Studio are never overwritten.

Invariants:
- Never mutates or deletes original ``Clip`` / ``Collection`` rows or legacy ``.mp4`` files.
- Never opens or settles Studio ``attempts`` / ``generation`` / ``analysis`` records, so
  PostHog v4 success-rate and failure-attribution telemetry is never polluted.
- Strictly confines linked media paths to ``project_dir`` or ``<data_dir>/output`` (refusing
  symlinks and out-of-tree paths).
- Performs SQLite reads and media probing outside ``store.project_lock(project_id)`` to
  preserve ``db -> store.project_lock`` lock ordering (#953).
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


def _materialize_studio_video(src: Path, dst: Path) -> bool:
    """Hardlink ``src`` to ``dst`` (falling back to ``copy2`` across filesystems) without altering ``src``."""
    try:
        if dst.is_file() and not dst.is_symlink() and dst.stat().st_size > 0:
            return True
        dst.parent.mkdir(parents=True, exist_ok=True)
        tmp = dst.with_suffix(f".{os.getpid()}.part.mp4")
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


def _read_filesystem_clips_fallback(project_dir: Path) -> list[dict[str, Any]]:
    for rel in (
        Path("metadata") / "clips_metadata.json",
        Path("output") / "metadata" / "clips_metadata.json",
        Path("clips_metadata.json"),
    ):
        cand = project_dir / rel
        if cand.is_file() and not cand.is_symlink():
            try:
                loaded = json.loads(cand.read_text(encoding="utf-8"))
                if isinstance(loaded, dict) and isinstance(loaded.get("clips"), list):
                    loaded = loaded["clips"]
                if isinstance(loaded, list):
                    return [row for row in loaded if isinstance(row, dict)]
            except (OSError, ValueError):
                continue
    return []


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
                    "score": float(
                        row.score
                        if row.score is not None
                        else (meta.get("final_score") or 0.0)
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
            _read_filesystem_clips_fallback(project_dir), start=1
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
                    "score": float(meta.get("final_score") or 0.0),
                    "video_path": meta.get("video_path"),
                    "tags": meta.get("tags"),
                    "created_at": "",
                }
            )
    return config, clips_out, cols_out


def _resolve_legacy_video(
    raw_path: Any,
    *,
    project_dir: Path,
    allowed_roots: tuple[Path, ...],
    subdir: str,
    prefixes: tuple[str, ...],
) -> Path | None:
    candidates: list[Path] = []
    if isinstance(raw_path, str) and raw_path.strip():
        p = Path(raw_path.strip())
        candidates.append(p if p.is_absolute() else (project_dir / p))
    media_dir = project_dir / "output" / subdir
    if media_dir.is_dir() and not media_dir.is_symlink():
        for prefix in prefixes:
            if prefix and all(ch.isalnum() or ch in "-_" for ch in prefix):
                candidates.extend(sorted(media_dir.glob(f"{prefix}_*.mp4")))
                candidates.append(media_dir / f"{prefix}.mp4")
    for cand in candidates:
        if _is_confined_mp4(cand, allowed_roots):
            return cand
    return None


def ensure_legacy_migrated(
    project_id: str,
    db: Session | None = None,
    *,
    force_backfill: bool = False,
) -> dict[str, Any]:
    """Ensure legacy Clip/Collection records for ``project_id`` are projected into ``studio.json``.

    By default, runs automatically when ``studio.json`` has no drafts or Studio runs yet.
    Pass ``force_backfill=True`` to backfill unlinked legacy clips into a partially edited workspace.
    """
    data = store.recover(project_id)
    if data.get("legacy_migrated_at"):
        return data
    if not force_backfill and (
        bool(data.get("drafts"))
        or bool(data.get("output_variants"))
        or data.get("plan") is not None
        or data.get("generation") is not None
        or data.get("analysis") is not None
    ):
        return data

    project_dir = store.directory(project_id)
    config, raw_clips, raw_collections = _snapshot_legacy_records(
        project_id, project_dir, db
    )
    if not raw_clips and not raw_collections:
        return data

    try:
        from backend.services.publish_export import find_source_video

        source_video: Path | None = find_source_video(project_id)
    except FileNotFoundError:
        source_video = None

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

    # Resolve valid clip spans and confined video paths outside project_lock.
    valid_clips: list[dict[str, Any]] = []
    clips_by_id: dict[str, dict[str, Any]] = {}
    for item in raw_clips:
        start = float(item["start"])
        end = float(item["end"])
        if source_duration > 0 and end > source_duration:
            end = source_duration
        if (
            not (math.isfinite(start) and math.isfinite(end))
            or start < 0
            or end - start < 0.1
        ):
            continue
        prefixes = tuple(
            dict.fromkeys(p for p in (item["id"], item.get("meta_id") or "") if p)
        )
        mp4 = _resolve_legacy_video(
            item.get("video_path"),
            project_dir=project_dir,
            allowed_roots=allowed_roots,
            subdir="clips",
            prefixes=prefixes,
        )
        media_info = (
            _probe_optional(mp4) if (mp4 is not None and not source_info) else {}
        )
        enriched = {
            **item,
            "start": round(start, 3),
            "end": round(end, 3),
            "mp4": mp4,
            "width": int(media_info.get("width") or default_w),
            "height": int(media_info.get("height") or default_h),
        }
        valid_clips.append(enriched)
        clips_by_id[item["id"]] = enriched
        if item.get("meta_id"):
            clips_by_id.setdefault(str(item["meta_id"]), enriched)

    # Sort standalone clips by descending score (then chronological) so Studio mirrors the legacy board.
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
            project_dir=project_dir,
            allowed_roots=allowed_roots,
            subdir="collections",
            prefixes=(col["id"],),
        )
        media_info = (
            _probe_optional(mp4) if (mp4 is not None and not source_info) else {}
        )
        prepared_collections.append(
            {
                **col,
                "members": member_clips,
                "mp4": mp4,
                "width": int(media_info.get("width") or default_w),
                "height": int(media_info.get("height") or default_h),
            }
        )

    with store.project_lock(project_id):
        data = store.recover(project_id)
        if data.get("legacy_migrated_at"):
            return data
        if not force_backfill and bool(data.get("drafts")):
            return data

        project_dir.mkdir(parents=True, exist_ok=True)
        stamp = store.now()
        existing_drafts: list[dict[str, Any]] = list(data.get("drafts") or [])
        existing_draft_ids = {
            d.get("id") for d in existing_drafts if isinstance(d, dict)
        }
        existing_jobs: list[dict[str, Any]] = list(data.get("jobs") or [])
        existing_job_ids = {
            j.get("job_id") for j in existing_jobs if isinstance(j, dict)
        }
        legacy_links: dict[str, str] = dict(data.get("legacy_editors") or {})

        new_drafts: list[dict[str, Any]] = []
        new_jobs: list[dict[str, Any]] = []
        studio_out = project_dir / "output" / "studio"

        # 1. Collections first (multi-scene compilations), then individual clips.
        for col in prepared_collections:
            member_ids = [m["id"] for m in col["members"]]
            skey = _source_key(member_ids)
            linked_id = legacy_links.get(skey)
            if linked_id and linked_id in existing_draft_ids:
                continue
            col_id = col["id"]
            draft_id = f"legacy-col-{hashlib.sha1(f'{project_id}:{col_id}'.encode('utf-8')).hexdigest()[:16]}"
            if draft_id in existing_draft_ids:
                legacy_links[skey] = draft_id
                continue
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
            created_at = col["created_at"] or stamp
            title = (col["name"] or "历史合集")[:200]
            draft_obj = Draft(
                id=draft_id,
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
            )
            draft_dict = draft_obj.model_dump()
            new_drafts.append(draft_dict)
            existing_draft_ids.add(draft_id)
            legacy_links[skey] = draft_id

            if col["mp4"] is not None:
                job_id = hashlib.md5(
                    f"legacy-col-job:{project_id}:{col['id']}".encode("utf-8")
                ).hexdigest()
                if job_id not in existing_job_ids and _materialize_studio_video(
                    col["mp4"], studio_out / f"{job_id}.mp4"
                ):
                    total_dur = round(sum(s.end - s.start for s in scenes), 3)
                    post = PostCopy(
                        title=title[:100],
                        description=col["description"][:2000],
                        tags=_sanitize_tags(col.get("tags")),
                    ).model_dump()
                    new_jobs.append(
                        {
                            "job_id": job_id,
                            "draft_id": draft_id,
                            "title": title,
                            "revision": 1,
                            "status": "completed",
                            "percent": 100,
                            "brand_outro": False,
                            "template": "classic",
                            "requested_template": "classic",
                            "created_at": created_at,
                            "finished_at": created_at,
                            "post": post,
                            "snapshot": draft_dict,
                            "result": {
                                "width": col["width"],
                                "height": col["height"],
                                "duration": total_dur,
                                "warnings": [],
                            },
                        }
                    )
                    existing_job_ids.add(job_id)

        # 2. Individual legacy clips.
        for clip in ordered_clips:
            skey = _source_key([clip["id"]])
            linked_id = legacy_links.get(skey)
            if linked_id and linked_id in existing_draft_ids:
                continue
            clip_id = clip["id"]
            draft_id = f"legacy-clip-{hashlib.sha1(f'{project_id}:{clip_id}'.encode('utf-8')).hexdigest()[:16]}"
            if draft_id in existing_draft_ids:
                legacy_links[skey] = draft_id
                continue
            title = (clip["title"] or clip["raw_title"] or "历史切片")[:200]
            scene = Scene(
                id=f"sc-{hashlib.sha1(f'{project_id}:scene:{clip_id}'.encode('utf-8')).hexdigest()[:12]}",
                label=title[:120],
                start=clip["start"],
                end=clip["end"],
                evidence=clip["description"][:1000],
            )
            created_at = clip["created_at"] or stamp
            draft_obj = Draft(
                id=draft_id,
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
            )
            draft_dict = draft_obj.model_dump()
            new_drafts.append(draft_dict)
            existing_draft_ids.add(draft_id)
            legacy_links[skey] = draft_id

            if clip["mp4"] is not None:
                job_id = hashlib.md5(
                    f"legacy-clip-job:{project_id}:{clip['id']}".encode("utf-8")
                ).hexdigest()
                if job_id not in existing_job_ids and _materialize_studio_video(
                    clip["mp4"], studio_out / f"{job_id}.mp4"
                ):
                    post = PostCopy(
                        title=title[:100],
                        description=clip["description"][:2000],
                        tags=_sanitize_tags(clip.get("tags")),
                    ).model_dump()
                    new_jobs.append(
                        {
                            "job_id": job_id,
                            "draft_id": draft_id,
                            "title": title,
                            "revision": 1,
                            "status": "completed",
                            "percent": 100,
                            "brand_outro": False,
                            "template": "classic",
                            "requested_template": "classic",
                            "created_at": created_at,
                            "finished_at": created_at,
                            "post": post,
                            "snapshot": draft_dict,
                            "result": {
                                "width": clip["width"],
                                "height": clip["height"],
                                "duration": round(clip["end"] - clip["start"], 3),
                                "warnings": [],
                            },
                        }
                    )
                    existing_job_ids.add(job_id)

        data["drafts"] = existing_drafts + new_drafts
        data["jobs"] = existing_jobs + new_jobs
        if legacy_links:
            data["legacy_editors"] = legacy_links
        data["legacy_migrated_at"] = stamp
        store.write(project_id, data)
        return store.read(project_id)
