"""Synchronize filesystem pipeline artifacts into SQLite project/clip/collection tables."""

from __future__ import annotations

from datetime import datetime
import json
import logging
from pathlib import Path
import shutil
from typing import Any, Dict, List, Optional
from sqlalchemy.orm import Session

from backend.core.path_utils import get_data_directory, get_project_directory
from backend.models.clip import Clip, ClipStatus
from backend.models.collection import Collection, CollectionStatus, clip_collection
from backend.models.project import Project, ProjectStatus, ProjectType

logger = logging.getLogger(__name__)


def _safe_slug(text: str) -> str:
    return (
        "".join(c for c in text if c.isalnum() or c in (" ", "-", "_"))
        .rstrip()
        .replace(" ", "_")
    )


def _read_first_json(candidates: List[Path], list_key: Optional[str] = None) -> Any:
    for path in candidates:
        if path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if list_key and isinstance(data, dict) and list_key in data:
                    data = data[list_key]
                return data
            except Exception as exc:
                logger.warning("Failed reading %s: %s", path, exc)
    return None


class DataSyncService:
    """Filesystem-to-database synchronization service."""

    def __init__(self, db: Session):
        self.db = db

    def sync_all_projects_from_filesystem(self, data_dir: Path) -> Dict[str, Any]:
        """Synchronize all project directories under ``data_dir / 'projects'`` into SQLite."""
        try:
            projects_dir = data_dir / "projects"
            if not projects_dir.exists():
                return {"success": False, "error": "项目目录不存在"}
            synced_projects: List[str] = []
            failed_projects: List[Dict[str, Any]] = []
            for project_dir in projects_dir.iterdir():
                if project_dir.is_dir() and not project_dir.name.startswith("."):
                    project_id = project_dir.name
                    try:
                        res = self.sync_project_from_filesystem(project_id, project_dir)
                        if res.get("success"):
                            synced_projects.append(project_id)
                        else:
                            failed_projects.append(
                                {"project_id": project_id, "error": res.get("error")}
                            )
                    except Exception as exc:
                        logger.error("同步项目 %s 失败: %s", project_id, exc)
                        failed_projects.append(
                            {"project_id": project_id, "error": str(exc)}
                        )
            return {
                "success": True,
                "synced_projects": synced_projects,
                "failed_projects": failed_projects,
                "total_synced": len(synced_projects),
                "total_failed": len(failed_projects),
            }
        except Exception as exc:
            logger.error("同步所有项目失败: %s", exc)
            return {"success": False, "error": str(exc)}

    def sync_project_from_filesystem(
        self,
        project_id: str,
        project_dir: Path,
        metadata_dir: Optional[Path] = None,
    ) -> Dict[str, Any]:
        try:
            existing = self.db.query(Project).filter(Project.id == project_id).first()
            if not existing:
                meta = _read_first_json(
                    [
                        project_dir / "project.json",
                        project_dir / "metadata.json",
                        project_dir / "info.json",
                    ]
                ) or {
                    "project_name": f"项目_{project_id[:8]}",
                    "created_at": datetime.now().isoformat(),
                    "status": "pending",
                }
                project = Project(
                    id=project_id,
                    name=meta.get("project_name", f"项目_{project_id[:8]}"),
                    description=meta.get("description", ""),
                    project_type=ProjectType.KNOWLEDGE,
                    status=ProjectStatus.PENDING,
                    processing_config=meta.get("processing_config", {}),
                    project_metadata=meta,
                )
                self.db.add(project)
                self.db.commit()
                self.db.refresh(project)
            clips_count = self._sync_clips_from_filesystem(
                project_id, project_dir, metadata_dir=metadata_dir
            )
            collections_count = self._sync_collections_from_filesystem(
                project_id, project_dir, metadata_dir=metadata_dir
            )
            self._update_project_status_if_completed(project_id, project_dir)
            return {
                "success": True,
                "project_id": project_id,
                "clips_synced": clips_count,
                "collections_synced": collections_count,
            }
        except Exception as exc:
            logger.error("Failed syncing project %s: %s", project_id, exc)
            self.db.rollback()
            return {"success": False, "error": str(exc)}

    def _sync_clips_from_filesystem(
        self,
        project_id: str,
        project_dir: Path,
        metadata_dir: Optional[Path] = None,
    ) -> int:
        try:
            meta_candidates: List[Path] = []
            if metadata_dir is not None:
                meta_candidates.extend(
                    [
                        Path(metadata_dir) / "clips_metadata.json",
                        Path(metadata_dir) / "step4_titles.json",
                    ]
                )
            meta_candidates.extend(
                [
                    project_dir / "output" / "metadata" / "clips_metadata.json",
                    project_dir / "output" / "metadata" / "step4_titles.json",
                    project_dir / "step6_video" / "clips_metadata.json",
                    project_dir / "step3_all_scored.json",
                    project_dir / "step4_title" / "step4_title.json",
                    project_dir / "step4_titles.json",
                    project_dir / "clips_metadata.json",
                    project_dir / "metadata" / "clips_metadata.json",
                    project_dir / "metadata" / "step4_titles.json",
                ]
            )
            clips_data = _read_first_json(meta_candidates, list_key="clips")
            if not isinstance(clips_data, list) or not clips_data:
                return 0
            canon_dir = get_project_directory(project_id)
            clips_dir = canon_dir / "output" / "clips"
            clips_dir.mkdir(parents=True, exist_ok=True)
            global_clips_dir = get_data_directory() / "output" / "clips"
            synced_count = 0
            for clip_data in clips_data:
                try:
                    title = clip_data.get(
                        "generated_title",
                        clip_data.get("title", clip_data.get("outline", "")),
                    )
                    clip_id = clip_data.get("id", str(synced_count + 1))
                    existing_clip = (
                        self.db.query(Clip)
                        .filter(Clip.project_id == project_id, Clip.title == title)
                        .first()
                    )
                    matches = (
                        list(clips_dir.glob(f"{clip_id}_*.mp4"))
                        if not existing_clip
                        else []
                    )
                    fname = (
                        matches[0].name
                        if matches
                        else f"{clip_id}_{_safe_slug(title)}.mp4"
                    )
                    proj_video = clips_dir / fname
                    legacy_video = global_clips_dir / fname
                    if legacy_video.exists() and not proj_video.exists():
                        try:
                            shutil.copy2(legacy_video, proj_video)
                        except Exception as copy_exc:
                            logger.error(
                                "Failed migrating clip video %s -> %s: %s",
                                legacy_video,
                                proj_video,
                                copy_exc,
                            )
                            if not existing_clip:
                                continue
                    if existing_clip:
                        existing_clip.video_path = str(proj_video)
                        if existing_clip.tags is None:
                            existing_clip.tags = []
                        continue
                    start_sec = self._convert_time_to_seconds(
                        clip_data.get("start_time", "00:00:00")
                    )
                    end_sec = self._convert_time_to_seconds(
                        clip_data.get("end_time", "00:00:00")
                    )
                    self.db.add(
                        Clip(
                            project_id=project_id,
                            title=title,
                            description=clip_data.get("recommend_reason", ""),
                            start_time=start_sec,
                            end_time=end_sec,
                            duration=end_sec - start_sec,
                            score=clip_data.get("final_score", 0.0),
                            video_path=str(proj_video),
                            tags=[],
                            clip_metadata=clip_data,
                            status=ClipStatus.COMPLETED,
                        )
                    )
                    synced_count += 1
                except Exception as exc:
                    logger.error("Failed syncing clip: %s", exc)
            self.db.commit()
            return synced_count
        except Exception as exc:
            logger.error("Failed syncing clips: %s", exc)
            return 0

    def _sync_collections_from_filesystem(
        self,
        project_id: str,
        project_dir: Path,
        metadata_dir: Optional[Path] = None,
    ) -> int:
        try:
            col_candidates: List[Path] = []
            if metadata_dir is not None:
                col_candidates.extend(
                    [
                        Path(metadata_dir) / "collections_metadata.json",
                        Path(metadata_dir) / "step5_collections.json",
                    ]
                )
            col_candidates.extend(
                [
                    project_dir / "output" / "metadata" / "collections_metadata.json",
                    project_dir / "output" / "metadata" / "step5_collections.json",
                    project_dir / "step6_video" / "collections_metadata.json",
                    project_dir / "step5_clustering" / "step5_clustering.json",
                    project_dir / "metadata" / "step5_collections.json",
                    project_dir / "collections_metadata.json",
                    project_dir / "metadata" / "collections_metadata.json",
                ]
            )
            collections_data = _read_first_json(col_candidates, list_key="collections")
            if not isinstance(collections_data, list) or not collections_data:
                return 0
            deleted_data = (
                _read_first_json([project_dir / "deleted_collections.json"]) or {}
            )
            raw_deleted = (
                deleted_data.get("deleted_collection_ids")
                if isinstance(deleted_data, dict)
                else None
            )
            deleted_ids = set(raw_deleted) if isinstance(raw_deleted, list) else set()
            canon_dir = get_project_directory(project_id)
            proj_col_dir = canon_dir / "output" / "collections"
            proj_col_dir.mkdir(parents=True, exist_ok=True)
            global_col_dir = get_data_directory() / "output" / "collections"
            local_col_dir = project_dir / "output" / "collections"
            clip_map = {
                str(c.clip_metadata["id"]): c.id
                for c in self.db.query(Clip).filter(Clip.project_id == project_id).all()
                if c.clip_metadata and "id" in c.clip_metadata
            }
            synced_count = 0
            for col_data in collections_data:
                try:
                    cid = col_data.get("id", "")
                    ctitle = col_data.get("collection_title", "")
                    if cid in deleted_ids:
                        continue
                    fnames = [
                        f"{cid}_{ctitle}.mp4",
                        f"{ctitle}.mp4",
                        f"collection_{cid}.mp4",
                    ]
                    video_path = next(
                        (
                            str(proj_col_dir / fn)
                            for fn in fnames
                            if (proj_col_dir / fn).exists()
                        ),
                        None,
                    )
                    if not video_path:
                        for fn in fnames:
                            leg = global_col_dir / fn
                            if leg.exists():
                                dst = proj_col_dir / fn
                                shutil.copy2(leg, dst)
                                video_path = str(dst)
                                break
                    video_path = video_path or str(proj_col_dir / fnames[0])
                    orig_ids = col_data.get("clip_ids", [])
                    uuid_ids = [
                        clip_map[str(oid)] for oid in orig_ids if str(oid) in clip_map
                    ]
                    meta_payload = {
                        "clip_ids": uuid_ids,
                        "original_clip_ids": orig_ids,
                        "collection_type": "ai_recommended",
                        "original_id": cid,
                    }
                    thumb = local_col_dir / f"{cid}_{ctitle}_thumbnail.jpg"
                    collection = (
                        self.db.query(Collection)
                        .filter(
                            Collection.project_id == project_id,
                            Collection.name == ctitle,
                        )
                        .first()
                    )
                    if not collection:
                        collection = Collection(
                            project_id=project_id,
                            name=ctitle,
                            description=col_data.get("collection_summary", ""),
                            video_path=video_path,
                            export_path=video_path,
                            thumbnail_path=str(thumb) if thumb.exists() else None,
                            collection_metadata=meta_payload,
                            status=CollectionStatus.COMPLETED,
                        )
                        self.db.add(collection)
                        self.db.flush()
                    else:
                        prev_meta = collection.collection_metadata or {}
                        prev_ids = prev_meta.get("clip_ids")
                        effective_ids = (
                            list(prev_ids)
                            if isinstance(prev_ids, list)
                            and len(prev_ids) == len(uuid_ids)
                            and set(prev_ids) == set(uuid_ids)
                            else uuid_ids
                        )
                        collection.collection_metadata = {
                            **prev_meta,
                            **meta_payload,
                            "clip_ids": effective_ids,
                        }
                        uuid_ids = effective_ids
                        collection.video_path = collection.export_path = video_path
                    if uuid_ids:
                        self.db.execute(
                            clip_collection.delete().where(
                                clip_collection.c.collection_id == collection.id,
                                ~clip_collection.c.clip_id.in_(uuid_ids),
                            )
                        )
                    else:
                        self.db.execute(
                            clip_collection.delete().where(
                                clip_collection.c.collection_id == collection.id
                            )
                        )
                    for i, clip_uuid in enumerate(uuid_ids):
                        if self.db.query(Clip).filter(Clip.id == clip_uuid).first():
                            exists = self.db.execute(
                                clip_collection.select().where(
                                    clip_collection.c.clip_id == clip_uuid,
                                    clip_collection.c.collection_id == collection.id,
                                )
                            ).first()
                            if not exists:
                                self.db.execute(
                                    clip_collection.insert().values(
                                        clip_id=clip_uuid,
                                        collection_id=collection.id,
                                        order_index=i,
                                    )
                                )
                            else:
                                self.db.execute(
                                    clip_collection.update()
                                    .where(
                                        clip_collection.c.clip_id == clip_uuid,
                                        clip_collection.c.collection_id
                                        == collection.id,
                                    )
                                    .values(order_index=i)
                                )
                    synced_count += 1
                except Exception as exc:
                    logger.error("Failed syncing collection: %s", exc)
            self.db.commit()
            return synced_count
        except Exception as exc:
            logger.error("Failed syncing collections: %s", exc)
            return 0

    def _parse_time(self, time_str: str) -> float:
        try:
            parts = str(time_str).replace(",", ".").split(":")
            return (
                int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
                if len(parts) == 3
                else 0.0
            )
        except Exception:
            return 0.0

    def _convert_time_to_seconds(self, time_str: str) -> int:
        return int(self._parse_time(time_str))

    def _update_project_status_if_completed(
        self, project_id: str, project_dir: Path
    ) -> None:
        step6_file = project_dir / "output" / "step6_video_output.json"
        if not step6_file.exists():
            return
        try:
            project = self.db.query(Project).filter(Project.id == project_id).first()
            if project and project.status != ProjectStatus.COMPLETED:
                out = _read_first_json([step6_file]) or {}
                project.status = ProjectStatus.COMPLETED
                if isinstance(out, dict) and out:
                    clips_gen = out.get("clips_generated")
                    if clips_gen is None:
                        clips_gen = out.get("clips_count")
                    if clips_gen is None:
                        clip_paths = out.get("clip_paths")
                        clips_gen = (
                            len(clip_paths) if isinstance(clip_paths, list) else 0
                        )
                    cols_gen = out.get("collections_generated")
                    if cols_gen is None:
                        cols_gen = out.get("collections_count")
                    if cols_gen is None:
                        col_paths = out.get("collection_paths")
                        cols_gen = len(col_paths) if isinstance(col_paths, list) else 0
                    project.total_clips = clips_gen
                    project.total_collections = cols_gen
                project.completed_at = datetime.now()
                self.db.commit()
        except Exception as exc:
            logger.error("Failed updating project completion status: %s", exc)
