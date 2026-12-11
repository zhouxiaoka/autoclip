"""SQLite/manifest legacy record snapshotting and Studio recovery predicates."""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from backend.models.clip import Clip, ClipStatus
from backend.models.collection import Collection, CollectionStatus, clip_collection
from backend.models.project import Project

from .media_paths import _finite_score, _iso_or_now, _parse_seconds

logger = logging.getLogger("backend.services.studio.legacy_migration")


def _mig():
    from backend.services.studio import legacy_migration

    return legacy_migration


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
                    if isinstance(loaded, dict) and isinstance(loaded.get(list_key), list):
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
        config = dict((getattr(project, "processing_config", None) or {}) if project else {})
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
                    "meta_id": str(meta.get("id")) if meta.get("id") is not None else None,
                    "title": str(
                        meta.get("generated_title") or row.title or meta.get("outline") or ""
                    ).strip(),
                    "raw_title": str(row.title or "").strip(),
                    "description": str(
                        row.recommendation_reason or row.description or meta.get("recommend_reason") or ""
                    ).strip(),
                    "start": _parse_seconds(meta.get("start_time"), _parse_seconds(row.start_time, 0.0)),
                    "end": _parse_seconds(meta.get("end_time"), _parse_seconds(row.end_time, 0.0)),
                    "score": _finite_score(row.score if row.score is not None else meta.get("final_score")),
                    "video_path": row.video_path or meta.get("video_path"),
                    "tags": row.tags if isinstance(row.tags, list) else meta.get("tags"),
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
            if str(status_val).lower() in (CollectionStatus.DELETED.value, CollectionStatus.ERROR.value):
                continue
            cmeta = col.collection_metadata if isinstance(col.collection_metadata, dict) else {}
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
                    str(assoc.clip_id) for assoc in assoc_rows if getattr(assoc, "clip_id", None)
                ]
            cols_out.append(
                {
                    "id": str(col.id),
                    "orig_id": str(cmeta.get("original_id") or "").strip(),
                    "name": str(col.name or cmeta.get("collection_title") or "").strip(),
                    "description": str(col.description or cmeta.get("collection_summary") or "").strip(),
                    "clip_ids": ordered_ids,
                    "video_path": col.export_path or col.video_path,
                    "tags": col.tags if isinstance(col.tags, list) else cmeta.get("tags"),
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
    except Exception:  # noqa: BLE001
        logger.debug("Skipping SQLite legacy query for %s", project_id, exc_info=True)
        config, clips_out, cols_out = {}, [], []

    if not clips_out:
        for idx, meta in enumerate(
            _read_filesystem_manifest_list(project_dir, ("clips_metadata.json",), "clips"),
            start=1,
        ):
            cid = str(meta.get("id") or idx)
            clips_out.append(
                {
                    "id": cid,
                    "meta_id": cid,
                    "title": str(
                        meta.get("generated_title") or meta.get("title") or meta.get("outline") or ""
                    ).strip(),
                    "raw_title": str(meta.get("title") or "").strip(),
                    "description": str(
                        meta.get("recommend_reason") or meta.get("recommendation_reason") or ""
                    ).strip(),
                    "start": _parse_seconds(meta.get("start_time_seconds", meta.get("start_time")), 0.0),
                    "end": _parse_seconds(meta.get("end_time_seconds", meta.get("end_time")), 0.0),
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
        manifest_ids = {str(cmeta.get("id") or idx) for idx, cmeta in enumerate(manifest_rows, start=1)}
        if not deleted_ids or deleted_ids.issubset(manifest_ids):
            for idx, cmeta in enumerate(manifest_rows, start=1):
                cid = str(cmeta.get("id") or idx)
                if cid in deleted_ids:
                    continue
                raw_ids = cmeta.get("clip_ids")
                ordered_ids = [str(x) for x in raw_ids if x is not None] if isinstance(raw_ids, list) else []
                cols_out.append(
                    {
                        "id": cid,
                        "orig_id": cid,
                        "name": str(cmeta.get("collection_title") or cmeta.get("name") or "").strip(),
                        "description": str(
                            cmeta.get("collection_summary") or cmeta.get("description") or ""
                        ).strip(),
                        "clip_ids": ordered_ids,
                        "video_path": cmeta.get("export_path") or cmeta.get("video_path"),
                        "tags": cmeta.get("tags"),
                        "created_at": "",
                    }
                )
    return config, clips_out, cols_out


def _has_native_studio_state(data: dict[str, Any]) -> bool:
    if (
        bool(data.get("output_variants"))
        or data.get("plan") is not None
        or data.get("generation") is not None
        or data.get("analysis") is not None
    ):
        return True
    drafts = [d for d in (data.get("drafts") or []) if isinstance(d, dict)]
    return bool(drafts) and any(d.get("origin") not in ("legacy", "legacy-collection") for d in drafts)


def _needs_store_recovery(project_id: str, data: dict[str, Any]) -> bool:
    """True only when ``store.recover`` would mutate or settle stale/pending state."""
    store = _mig().store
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
