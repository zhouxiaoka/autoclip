"""Celery video processing tasks."""
import asyncio
from datetime import datetime
import inspect
import logging
import threading as _threading
from typing import Any, Dict, Optional

from backend.core.celery_app import celery_app
from backend.core.database import SessionLocal, session_scope
from backend.core.project_cancellation import ProjectDeleted, bind, checkpoint
from backend.models.project import Project, ProjectStatus
from backend.models.task import Task, TaskStatus, TaskType
from backend.services.processing_service import ProcessingService

logger = logging.getLogger(__name__)
_active_pipeline_projects: set = set()
_active_pipeline_lock = _threading.Lock()

_STEP_METHODS = {
    "outline": "generate_outline",
    "timeline": "extract_timeline",
    "titles": "generate_titles",
    "clips": "extract_clips",
    "collections": "generate_collections",
}


@celery_app.task(bind=True, name="backend.tasks.processing.process_video_pipeline")
def process_video_pipeline(
    self,
    project_id: str,
    input_video_path: str,
    input_srt_path: Optional[str] = None,
    clips_only: bool = False,
    platform_min_sec: Optional[float] = None,
    platform_min_label: str = "",
    resume: bool = True,
    fresh: bool = False,
) -> Dict[str, Any]:
    task_id = self.request.id
    with _active_pipeline_lock:
        if project_id in _active_pipeline_projects:
            logger.warning("项目 %s 已有流水线在运行，跳过重复任务 %s", project_id, task_id)
            return {
                "success": False,
                "skipped": True,
                "project_id": project_id,
                "task_id": task_id,
                "message": "已有流水线在运行，已跳过重复任务",
            }
        _active_pipeline_projects.add(project_id)

    try:
        with session_scope() as db:
            task = Task(
                name="视频处理流水线",
                description=f"处理项目 {project_id} 的完整视频流水线",
                task_type=TaskType.VIDEO_PROCESSING,
                project_id=project_id,
                celery_task_id=task_id,
                status=TaskStatus.RUNNING,
                progress=0,
                current_step="初始化",
                total_steps=6,
            )
            db.add(task)
            db.commit()
            task_row_id = task.id

        from backend.services.simple_pipeline_adapter import create_simple_pipeline_adapter
        pipeline_adapter = create_simple_pipeline_adapter(str(project_id), str(task_row_id))

        with bind(project_id):
            call: Dict[str, Any] = {"clips_only": clips_only, "resume": resume, "fresh": fresh}
            if platform_min_sec:
                call["platform_min_sec"] = platform_min_sec
                call["platform_min_label"] = platform_min_label
            try:
                params = inspect.signature(pipeline_adapter.process_project_sync).parameters
                filtered = call if any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()) else {k: v for k, v in call.items() if k in params}
            except (TypeError, ValueError):
                filtered = {"clips_only": clips_only}
            result = asyncio.run(pipeline_adapter.process_project_sync(input_video_path, input_srt_path, **filtered))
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
                return {"success": False, "project_id": project_id, "task_id": task_id, "error": error_msg, "result": result}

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
            return {"success": True, "project_id": project_id, "task_id": task_id, "result": result, "message": "视频处理流水线完成"}

    except ProjectDeleted:
        logger.info("项目已删除，流水线已停止: %s", project_id)
        raise
    except Exception as exc:
        error_msg = f"视频流水线处理失败: {exc}"
        logger.error(error_msg)
        try:
            with session_scope() as db:
                task = db.query(Task).filter(Task.celery_task_id == task_id).first()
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


@celery_app.task(bind=True, name="backend.tasks.processing.process_single_step")
def process_single_step(self, project_id: str, step: str, config: Dict[str, Any]) -> Dict[str, Any]:
    method_name = _STEP_METHODS.get(step)
    if not method_name:
        raise Exception(f"未知的步骤类型: {step}")
    db = SessionLocal()
    try:
        result = getattr(ProcessingService(db), method_name)(project_id, config)
        if not result.get("success"):
            raise Exception(f"步骤 {step} 处理失败: {result.get('error')}")
        return result
    finally:
        db.close()


@celery_app.task(bind=True, name="backend.tasks.processing.retry_processing_step")
def retry_processing_step(self, project_id: str, step: str, config: Dict[str, Any], original_task_id: str) -> Dict[str, Any]:
    return process_single_step.apply_async(args=[project_id, step, config], task_id=self.request.id).get()
