"""File upload and media streaming API routes."""
import logging
import os
from pathlib import Path
import tempfile
from typing import List
import uuid

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from ...core import path_utils
from ...core.database import get_db
from ...models.clip import Clip
from ...models.collection import Collection
from ...models.project import Project
from ...repositories.clip_repository import ClipRepository
from ...repositories.collection_repository import CollectionRepository
from ...services.storage_service import StorageService

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/files", tags=["文件管理"])

_ALLOWED_SUBTITLE_EXTENSIONS = {".srt", ".vtt"}
_ALLOWED_VIDEO_EXTENSIONS = {".mp4", ".avi", ".mov", ".mkv", ".webm", ".m4v"}
_ALLOWED_UPLOAD_EXTENSIONS = _ALLOWED_SUBTITLE_EXTENSIONS | _ALLOWED_VIDEO_EXTENSIONS
_DEFAULT_MAX_UPLOAD_BYTES = 10 * 1024 * 1024 * 1024  # 10 GiB
_UPLOAD_CHUNK_BYTES = 1024 * 1024  # 1 MiB


def _max_upload_bytes() -> int:
    raw = os.getenv("AUTOCLIP_MAX_UPLOAD_BYTES", "").strip()
    if raw:
        try:
            parsed = int(raw)
            if parsed > 0:
                return parsed
        except ValueError:
            logger.warning("Ignoring invalid AUTOCLIP_MAX_UPLOAD_BYTES=%r", raw)
    return _DEFAULT_MAX_UPLOAD_BYTES


def _copy_upload_with_limit(src, dst, max_bytes: int) -> int:
    total = 0
    while True:
        chunk = src.read(_UPLOAD_CHUNK_BYTES)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise HTTPException(status_code=413, detail="上传文件超过大小限制")
        dst.write(chunk)
    return total


def _require_project(db: Session, project_id: str) -> Project:
    proj = db.query(Project).filter(Project.id == project_id).first()
    if not proj:
        raise HTTPException(status_code=404, detail="项目不存在")
    return proj


def _allowed_media_roots() -> tuple[Path, ...]:
    roots: list[Path] = []
    for getter in (
        path_utils.get_data_directory,
        path_utils.get_projects_directory,
        path_utils.get_output_directory,
    ):
        try:
            resolved = getter().resolve()
        except OSError:
            continue
        if resolved not in roots:
            roots.append(resolved)
    return tuple(roots)


def _is_within_allowed_roots(candidate: Path, roots: tuple[Path, ...]) -> bool:
    for root in roots:
        try:
            if candidate.is_relative_to(root):
                return True
        except ValueError:
            continue
    return False


def _require_video_path(raw_path: str | None, label: str) -> Path:
    if not raw_path:
        raise HTTPException(status_code=404, detail=f"{label}文件不存在")
    try:
        resolved = Path(raw_path).expanduser().resolve(strict=False)
    except (OSError, ValueError):
        raise HTTPException(status_code=403, detail=f"{label}文件路径无效")
    if not _is_within_allowed_roots(resolved, _allowed_media_roots()):
        raise HTTPException(status_code=403, detail=f"{label}文件路径不在允许的数据目录内")
    if not resolved.exists() or not resolved.is_file():
        raise HTTPException(status_code=404, detail=f"{label}文件不存在")
    return resolved


@router.post("/upload")
def upload_files(files: List[UploadFile] = File(...), project_id: str = Query(...), db: Session = Depends(get_db)):
    try:
        project = _require_project(db, project_id)
        storage = StorageService(project_id)
        max_bytes = _max_upload_bytes()
        uploaded = []
        for up in files:
            ext = Path(up.filename or "").suffix.lower()
            if ext not in _ALLOWED_UPLOAD_EXTENSIONS:
                raise HTTPException(status_code=400, detail="不支持的文件类型")
            safe_name = f"{uuid.uuid4()}{ext}"
            ftype = "subtitle" if ext in _ALLOWED_SUBTITLE_EXTENSIONS else "video"
            tmp_path = Path(tempfile.gettempdir()) / safe_name
            try:
                with open(tmp_path, "wb") as buf:
                    written = _copy_upload_with_limit(up.file, buf, max_bytes)
                saved = storage.save_file(tmp_path, safe_name, "raw")
            finally:
                tmp_path.unlink(missing_ok=True)
            if ftype == "video":
                project.video_path = saved
            elif ftype == "subtitle":
                project.subtitle_path = saved
            uploaded.append({"original_name": up.filename, "saved_path": saved, "file_type": ftype, "file_size": written})
        db.commit()
        return {"success": True, "project_id": project_id, "uploaded_files": uploaded, "message": f"成功上传 {len(uploaded)} 个文件"}
    except HTTPException:
        raise
    except Exception:
        logger.exception("文件上传失败: project_id=%s", project_id)
        raise HTTPException(status_code=500, detail="文件上传失败")


@router.get("/clips/{clip_id}/content")
async def get_clip_content(clip_id: str, db: Session = Depends(get_db)):
    clip = db.query(Clip).filter(Clip.id == clip_id).first()
    if not clip:
        raise HTTPException(status_code=404, detail="切片不存在")
    content = ClipRepository(db).get_clip_content(clip_id)
    if not content:
        raise HTTPException(status_code=404, detail="切片内容不存在")
    return {"clip_id": clip_id, "content": content, "metadata": {"title": clip.title, "duration": clip.duration, "score": clip.score, "video_path": clip.video_path}}


@router.get("/collections/{collection_id}/content")
async def get_collection_content(collection_id: str, db: Session = Depends(get_db)):
    col = db.query(Collection).filter(Collection.id == collection_id).first()
    if not col:
        raise HTTPException(status_code=404, detail="合集不存在")
    content = CollectionRepository(db).get_collection_content(collection_id)
    if not content:
        raise HTTPException(status_code=404, detail="合集内容不存在")
    return {"collection_id": collection_id, "content": content, "metadata": {"name": col.name, "description": col.description, "clips_count": col.clips_count, "export_path": col.export_path}}


@router.get("/clips/{clip_id}/download")
async def download_clip_file(clip_id: str, db: Session = Depends(get_db)):
    clip = db.query(Clip).filter(Clip.id == clip_id).first()
    if not clip:
        raise HTTPException(status_code=404, detail="切片不存在")
    path = _require_video_path(clip.video_path, "切片")
    return FileResponse(path=str(path), filename=f"clip_{clip_id}.mp4", media_type="video/mp4")


@router.get("/projects/{project_id}/clips/{clip_id}")
async def get_project_clip_video(project_id: str, clip_id: str, db: Session = Depends(get_db)):
    _require_project(db, project_id)
    clip = db.query(Clip).filter(Clip.id == clip_id).first()
    if not clip:
        raise HTTPException(status_code=404, detail="切片不存在")
    if clip.project_id != project_id:
        raise HTTPException(status_code=403, detail="切片不属于该项目")
    path = _require_video_path(clip.video_path, "切片")
    return FileResponse(path=str(path), filename=f"clip_{clip_id}.mp4", media_type="video/mp4", content_disposition_type="inline", headers={"Accept-Ranges": "bytes", "Cache-Control": "no-cache"})


@router.get("/collections/{collection_id}/download")
async def download_collection_file(collection_id: str, db: Session = Depends(get_db)):
    col = db.query(Collection).filter(Collection.id == collection_id).first()
    if not col:
        raise HTTPException(status_code=404, detail="合集不存在")
    path = _require_video_path(col.export_path, "合集")
    return FileResponse(path=str(path), filename=f"collection_{collection_id}.mp4", media_type="video/mp4")


@router.get("/projects/{project_id}/collections/{collection_id}")
async def get_project_collection_video(project_id: str, collection_id: str, db: Session = Depends(get_db)):
    _require_project(db, project_id)
    col = db.query(Collection).filter(Collection.id == collection_id).first()
    if not col:
        raise HTTPException(status_code=404, detail="合集不存在")
    if col.project_id != project_id:
        raise HTTPException(status_code=403, detail="合集不属于该项目")
    path = _require_video_path(col.export_path, "合集")
    return FileResponse(path=str(path), filename=f"collection_{collection_id}.mp4", media_type="video/mp4", content_disposition_type="inline", headers={"Accept-Ranges": "bytes", "Cache-Control": "no-cache"})


@router.delete("/projects/{project_id}/cleanup")
def cleanup_project_files(project_id: str, keep_days: int = Query(30, ge=1), db: Session = Depends(get_db)):
    _require_project(db, project_id)
    StorageService(project_id).cleanup_old_files(project_id, keep_days)
    return {"success": True, "project_id": project_id, "keep_days": keep_days, "message": f"项目 {project_id} 旧文件清理完成"}
