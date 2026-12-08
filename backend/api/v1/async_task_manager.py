"""Async download task manager and shared link-import project helpers."""

import asyncio
import base64
from datetime import datetime
import logging
from pathlib import Path
import shutil
import traceback
from typing import Any, Callable, Dict, Optional
import uuid

from pydantic import BaseModel

logger = logging.getLogger(__name__)


class LinkDownloadRequest(BaseModel):
    url: str
    project_name: str
    video_category: Optional[str] = "default"
    browser: Optional[str] = None


class LinkDownloadTask(BaseModel):
    id: str
    url: str
    project_name: str
    video_category: str
    status: str
    progress: float
    error_message: Optional[str] = None
    project_id: Optional[str] = None
    created_at: str
    updated_at: str


class AsyncTaskManager:
    def __init__(self):
        self.running_tasks: Dict[str, asyncio.Task] = {}
        self.task_results: Dict[str, Any] = {}

    async def create_safe_task(
        self, task_id: str, coro: Callable, *args, **kwargs
    ) -> asyncio.Task:
        async def safe_wrapper():
            try:
                result = await coro(*args, **kwargs)
                self.task_results[task_id] = {
                    "status": "completed",
                    "result": result,
                    "completed_at": datetime.now().isoformat(),
                }
                return result
            except Exception as exc:
                info = {
                    "status": "failed",
                    "error": str(exc),
                    "error_type": type(exc).__name__,
                    "traceback": traceback.format_exc(),
                    "failed_at": datetime.now().isoformat(),
                }
                self.task_results[task_id] = info
                logger.error("任务失败: %s, 错误: %s", task_id, exc)
                return info

        task = asyncio.create_task(safe_wrapper())
        self.running_tasks[task_id] = task
        task.add_done_callback(lambda _t: self.running_tasks.pop(task_id, None))
        return task

    def get_task_status(self, task_id: str) -> Optional[Dict[str, Any]]:
        if task_id in self.running_tasks:
            return {"status": "running", "task_id": task_id, "created_at": "unknown"}
        return self.task_results.get(task_id)



task_manager = AsyncTaskManager()


def fetch_thumbnail_data_uri(thumbnail_url: str) -> Optional[str]:
    if not thumbnail_url:
        return None
    try:
        import requests

        resp = requests.get(thumbnail_url, timeout=10)
        if resp.status_code == 200:
            return f"data:image/jpeg;base64,{base64.b64encode(resp.content).decode('utf-8')}"
    except Exception as exc:
        logger.warning("处理缩略图失败: %s", exc)
    return None


def save_project_download_progress(
    project_id: str, progress: float, message: str
) -> None:
    try:
        from ...core.database import SessionLocal
        from ...schemas.project import ProjectStatus
        from ...services.download_progress import save_processing_config
        from ...services.project_service import ProjectService

        db = SessionLocal()
        try:
            project = ProjectService(db).get(project_id)
            if project:
                save_processing_config(
                    project,
                    {"download_progress": progress, "download_message": message},
                )
                if progress >= 100.0:
                    project.status = ProjectStatus.PENDING
                db.commit()
        finally:
            db.close()
    except Exception as exc:
        logger.error("更新项目下载进度失败: %s", exc)


async def create_download_project(
    request: LinkDownloadRequest,
    *,
    source_label: str,
    info_key: str,
    info_payload: Dict[str, Any],
    thumbnail_url: str,
    task_cls: type,
    tasks_store: Dict[str, Any],
    task_prefix: str,
    worker_coro: Callable,
) -> Dict[str, str]:
    from ...core.database import SessionLocal
    from ...core.path_utils import get_project_directory
    from ...schemas.project import ProjectCreate, ProjectStatus, ProjectType
    from ...services.project_service import ProjectService

    db = SessionLocal()
    try:
        thumbnail_data = fetch_thumbnail_data_uri(thumbnail_url)
        project = ProjectService(db).create_project(
            ProjectCreate(
                name=request.project_name,
                description=f"从{source_label}下载: {info_payload.get('title', 'Unknown')}",
                project_type=ProjectType(request.video_category or "default"),
                status=ProjectStatus.PENDING,
                source_url=request.url,
                source_file=None,
                settings={
                    "download_status": "downloading",
                    "download_progress": 0.0,
                    info_key: info_payload,
                },
            )
        )
        project_id = str(project.id)
        if thumbnail_data:
            project.thumbnail = thumbnail_data
            db.commit()
        (get_project_directory(project_id) / "raw").mkdir(parents=True, exist_ok=True)
        task_id = str(uuid.uuid4())
        stamp = str(uuid.uuid1().time)
        tasks_store[task_id] = task_cls(
            id=task_id,
            url=request.url,
            project_name=request.project_name,
            video_category=request.video_category or "default",
            status="pending",
            progress=0.0,
            project_id=project_id,
            created_at=stamp,
            updated_at=stamp,
        )
        await task_manager.create_safe_task(
            f"{task_prefix}_{task_id}", worker_coro, task_id, request, project_id
        )
        return {
            "project_id": project_id,
            "task_id": task_id,
            "status": "created",
            "message": "项目已创建，正在下载中...",
        }
    finally:
        db.close()


async def finalize_downloaded_project(
    *,
    project_id: str,
    task_id: str,
    tasks_store: Dict[str, Any],
    source_label: str,
    title_label: str,
    info_key: str,
    info_payload: Dict[str, Any],
    video_path: str,
    subtitle_path: Optional[str],
    subtitle_error: Optional[str],
    progress_cb: Callable,
    swallow_db_error: bool = False,
) -> None:
    from ...core.database import SessionLocal
    from ...core.path_utils import get_project_directory
    from ...schemas.project import ProjectStatus
    from ...services.auto_pipeline_service import auto_pipeline_service
    from ...services.download_progress import save_processing_config
    from ...services.project_service import ProjectService

    saved_project_id = None
    db = SessionLocal()
    try:
        project = ProjectService(db).get(project_id)
        if not project:
            raise RuntimeError(f"项目 {project_id} 不存在")
        project.description = f"从{source_label}下载: {title_label}"
        save_processing_config(
            project,
            {
                info_key: info_payload,
                "subtitle_path": subtitle_path or None,
                "download_status": "completed",
                "download_progress": 100.0,
            },
        )
        raw_dir = get_project_directory(project_id) / "raw"
        raw_dir.mkdir(parents=True, exist_ok=True)
        if video_path and Path(video_path).exists():
            dst_v = raw_dir / "input.mp4"
            shutil.move(str(video_path), str(dst_v))
            project.video_path = str(dst_v)
        if subtitle_path and subtitle_path.strip() and Path(subtitle_path).exists():
            dst_s = raw_dir / "input.srt"
            shutil.move(str(subtitle_path), str(dst_s))
            save_processing_config(project, {"subtitle_path": str(dst_s)})
        db.commit()
        if not (raw_dir / "input.srt").exists():
            err_msg = subtitle_error or "字幕文件不存在且Whisper生成失败"
            project.status = ProjectStatus.FAILED
            save_processing_config(project, {"error_message": err_msg})
            db.commit()
            task = tasks_store[task_id]
            task.status, task.error_message, task.progress, task.project_id = (
                "failed",
                err_msg,
                0.0,
                str(project.id),
            )
            task.updated_at = datetime.now().isoformat()
            await progress_cb(project_id, 0.0, "下载失败：字幕文件不存在")
            return
        await progress_cb(project_id, 100.0, "下载完成，准备开始处理")
        task = tasks_store[task_id]
        task.status, task.progress, task.project_id = (
            "completed",
            100.0,
            str(project.id),
        )
        task.updated_at = datetime.now().isoformat()
        project.status = ProjectStatus.PENDING
        db.commit()
        saved_project_id = str(project.id)
    except Exception as exc:
        logger.error("更新下载项目状态失败: %s", exc)
        if not swallow_db_error:
            raise
    finally:
        db.close()
    if saved_project_id:
        try:
            await auto_pipeline_service.auto_start_pipeline(saved_project_id)
        except Exception as exc:
            logger.error("启动项目 %s 自动化流水线失败: %s", saved_project_id, exc)
