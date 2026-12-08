"""File upload and media streaming API routes."""
import logging
from pathlib import Path
import shutil
import tempfile
from typing import List
import uuid

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from ...core.database import get_db
from ...models.clip import Clip
from ...models.collection import Collection
from ...models.project import Project
from ...repositories.clip_repository import ClipRepository
from ...repositories.collection_repository import CollectionRepository
from ...services.storage_service import StorageService

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/files", tags=["文件管理"])


def _require_project(db: Session, project_id: str) -> Project:
    proj = db.query(Project).filter(Project.id == project_id).first()
    if not proj:
        raise HTTPException(status_code=404, detail="项目不存在")
    return proj


def _require_video_path(raw_path: str | None, label: str) -> Path:
    if not raw_path or not Path(raw_path).exists():
        raise HTTPException(status_code=404, detail=f"{label}文件不存在")
    return Path(raw_path)


@router.post("/upload")
async def upload_files(files: List[UploadFile] = File(...), project_id: str = Query(...), db: Session = Depends(get_db)):
    try:
        project = _require_project(db, project_id)
        storage = StorageService(project_id)
        uploaded = []
        for up in files:
            ext = Path(up.filename).suffix if up.filename else ""
            safe_name = f"{uuid.uuid4()}{ext}"
            low = (up.filename or "").lower()
            ftype = "subtitle" if low.endswith((".srt", ".vtt")) else ("video" if low.endswith((".mp4", ".avi", ".mov", ".mkv")) else "raw")
            tmp_path = Path(tempfile.gettempdir()) / safe_name
            with open(tmp_path, "wb") as buf:
                shutil.copyfileobj(up.file, buf)
            saved = storage.save_file(tmp_path, safe_name, ftype)
            tmp_path.unlink(missing_ok=True)
            if ftype == "video":
                project.video_path = saved
            elif ftype == "subtitle":
                project.subtitle_path = saved
            uploaded.append({"original_name": up.filename, "saved_path": saved, "file_type": ftype, "file_size": up.size})
        db.commit()
        return {"success": True, "project_id": project_id, "uploaded_files": uploaded, "message": f"成功上传 {len(uploaded)} 个文件"}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"文件上传失败: {exc}")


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
    path = _require_video_path(col.export_path, "合集")
    return FileResponse(path=str(path), filename=f"collection_{collection_id}.mp4", media_type="video/mp4", content_disposition_type="inline", headers={"Accept-Ranges": "bytes", "Cache-Control": "no-cache"})


@router.delete("/projects/{project_id}/cleanup")
async def cleanup_project_files(project_id: str, keep_days: int = Query(30), db: Session = Depends(get_db)):
    _require_project(db, project_id)
    StorageService(project_id).cleanup_old_files(project_id, keep_days)
    return {"success": True, "project_id": project_id, "keep_days": keep_days, "message": f"项目 {project_id} 旧文件清理完成"}
