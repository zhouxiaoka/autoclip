"""Single-kernel in-process video pipeline runner with bounded FIFO executor."""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import inspect
import logging
import threading
from typing import Any, Dict, Optional
import uuid

from backend.core.database import session_scope
from backend.core.project_cancellation import ProjectDeleted, bind, checkpoint
from backend.models.project import Project, ProjectStatus
from backend.models.task import Task, TaskStatus, TaskType

logger = logging.getLogger(__name__)

_active_pipeline_projects: set[str] = set()
_active_pipeline_lock = threading.Lock()
_PIPELINE_EXECUTOR = ThreadPoolExecutor(
    max_workers=1, thread_name_prefix="autoclip-pipeline"
)


def process_video_pipeline(
    project_id: str,
    input_video_path: str,
    input_srt_path: Optional[str] = None,
    clips_only: bool = False,
    platform_min_sec: Optional[float] = None,
    platform_min_label: str = "",
    resume: bool = True,
    fresh: bool = False,
    *,
    task_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Execute the shared content pipeline synchronously in the current worker thread."""
    run_task_id = task_id or str(uuid.uuid4())
    with _active_pipeline_lock:
        if project_id in _active_pipeline_projects:
            logger.warning(
                "项目 %s 已有流水线在运行，跳过重复任务 %s", project_id, run_task_id
            )
            return {
                "success": False,
                "skipped": True,
                "project_id": project_id,
                "task_id": run_task_id,
                "message": "已有流水线在运行，已跳过重复任务",
            }
        _active_pipeline_projects.add(project_id)

    task_row_id: Any = None
    try:
        with session_scope() as db:
            task = Task(
                name="视频处理流水线",
                description=f"处理项目 {project_id} 的完整视频流水线",
                task_type=TaskType.VIDEO_PROCESSING,
                project_id=project_id,
                celery_task_id=run_task_id,
                status=TaskStatus.RUNNING,
                progress=0,
                current_step="初始化",
                total_steps=6,
            )
            db.add(task)
            db.commit()
            task_row_id = task.id

        from backend.services.simple_pipeline_adapter import (
            create_simple_pipeline_adapter,
        )

        pipeline_adapter = create_simple_pipeline_adapter(
            str(project_id), str(task_row_id)
        )

        with bind(project_id):
            call: Dict[str, Any] = {
                "clips_only": clips_only,
                "resume": resume,
                "fresh": fresh,
            }
            if platform_min_sec:
                call["platform_min_sec"] = platform_min_sec
                call["platform_min_label"] = platform_min_label
            try:
                params = inspect.signature(
                    pipeline_adapter.process_project_sync
                ).parameters
                filtered = (
                    call
                    if any(
                        p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()
                    )
                    else {k: v for k, v in call.items() if k in params}
                )
            except (TypeError, ValueError):
                filtered = {"clips_only": clips_only}
            result = asyncio.run(
                pipeline_adapter.process_project_sync(
                    input_video_path, input_srt_path, **filtered
                )
            )
            checkpoint(project_id)

        with session_scope() as db:
            task = db.query(Task).filter(Task.id == task_row_id).first()
            project = db.query(Project).filter(Project.id == project_id).first()
            if result.get("status") == "failed":
                error_msg = result.get("error") or result.get("message") or "处理失败"
                if task:
                    task.status = TaskStatus.FAILED
                    task.error_message = error_msg
                    if result.get("stage"):
                        task.current_step = f"失败于 {result['stage']}"
                    task.result_data = result
                if project and not clips_only:
                    project.status = ProjectStatus.FAILED
                    project.updated_at = datetime.utcnow()
                db.commit()
                return {
                    "success": False,
                    "project_id": project_id,
                    "task_id": run_task_id,
                    "error": error_msg,
                    "result": result,
                }

            if task:
                task.status = TaskStatus.COMPLETED
                task.progress = 100
                task.current_step = "处理完成"
                task.result_data = result
            if project and not clips_only:
                project.status = ProjectStatus.COMPLETED
                project.completed_at = datetime.utcnow()
                project.updated_at = datetime.utcnow()
            db.commit()
            return {
                "success": True,
                "project_id": project_id,
                "task_id": run_task_id,
                "result": result,
                "message": "视频处理流水线完成",
            }

    except ProjectDeleted:
        logger.info("项目已删除，流水线已停止: %s", project_id)
        raise
    except Exception as exc:
        error_msg = f"视频流水线处理失败: {exc}"
        logger.error(error_msg)
        try:
            with session_scope() as db:
                task = (
                    db.query(Task).filter(Task.id == task_row_id).first()
                    if task_row_id is not None
                    else db.query(Task)
                    .filter(Task.celery_task_id == run_task_id)
                    .first()
                )
                if task:
                    task.status = TaskStatus.FAILED
                    task.error_message = error_msg
                    project = db.query(Project).filter(Project.id == project_id).first()
                    if project and not clips_only:
                        project.status = ProjectStatus.FAILED
                        project.updated_at = datetime.utcnow()
                    db.commit()
        except Exception as db_error:
            logger.error("更新任务状态失败: %s", db_error)
        raise
    finally:
        with _active_pipeline_lock:
            _active_pipeline_projects.discard(project_id)


def submit_video_pipeline_task(
    project_id: str,
    input_video_path: str,
    input_srt_path: Optional[str] = None,
    **kwargs: Any,
) -> Dict[str, Any]:
    """Queue a full video pipeline run onto the bounded single-kernel FIFO executor."""
    run_task_id = str(uuid.uuid4())

    def _run() -> None:
        try:
            process_video_pipeline(
                project_id=project_id,
                input_video_path=input_video_path,
                input_srt_path=input_srt_path,
                task_id=run_task_id,
                **kwargs,
            )
        except Exception:
            logger.exception("后台流水线任务执行异常: project=%s", project_id)

    try:
        _PIPELINE_EXECUTOR.submit(_run)
        return {
            "success": True,
            "task_id": run_task_id,
            "celery_task_id": run_task_id,
            "project_id": project_id,
            "message": "视频处理任务已提交到单内核队列",
        }
    except Exception as exc:
        logger.error("提交流水线任务失败: %s", exc)
        return {
            "success": False,
            "error": str(exc),
            "project_id": project_id,
        }


def submit_import_task(
    project_id: str,
    video_path: str,
    srt_file_path: Optional[str] = None,
) -> str:
    """Queue a local import preflight + pipeline launch onto the bounded FIFO executor."""
    from backend.pipeline.import_errors import process_import_task

    run_task_id = str(uuid.uuid4())

    def _run() -> None:
        try:
            process_import_task(
                project_id=project_id,
                video_path=video_path,
                srt_file_path=srt_file_path,
                task_id=run_task_id,
            )
        except Exception:
            logger.exception("后台导入任务执行异常: project=%s", project_id)

    _PIPELINE_EXECUTOR.submit(_run)
    return run_task_id
