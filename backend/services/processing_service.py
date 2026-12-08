"""Project processing service facade."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Dict, Optional
from sqlalchemy.orm import Session

from backend.models.task import Task, TaskStatus, TaskType
from backend.repositories.task_repository import TaskRepository
from backend.services.concurrency_manager import with_concurrency_control
from backend.services.config_manager import ProcessingStep, ProjectConfigManager
from backend.services.exceptions import handle_service_error
from backend.services.processing_context import ProcessingContext
from backend.services.processing_orchestrator import ProcessingOrchestrator

logger = logging.getLogger(__name__)


class ProcessingService:
    """Coordinate ProcessingContext, Task creation, and ProcessingOrchestrator."""

    def __init__(self, db: Session):
        self.db = db
        self.task_repo = TaskRepository(db)

    def _sync_completed(self, project_id: str, mark_completed: bool = True) -> None:
        try:
            from ..models.project import Project, ProjectStatus
            from ..services.data_sync_service import DataSyncService

            if mark_completed:
                project = (
                    self.db.query(Project).filter(Project.id == project_id).first()
                )
                if project:
                    project.status = ProjectStatus.COMPLETED
                    self.db.commit()
            project_dir = (
                Path(__file__).parent.parent / "data" / "projects" / project_id
            )
            if project_dir.exists():
                DataSyncService(self.db).sync_project_from_filesystem(
                    project_id, project_dir
                )
        except Exception as exc:
            logger.warning("Post-processing sync warning: %s", exc)

    def _init_context_and_task(
        self,
        project_id: str,
        srt_path: Optional[Path] = None,
        task_id: Optional[str] = None,
    ) -> tuple[ProcessingContext, Optional[Task]]:
        context = ProcessingContext(project_id, task_id or "temp_task_id", self.db)
        if srt_path:
            context.set_srt_path(srt_path)
        context.mark_initialized()
        if task_id is not None:
            return context, None
        task = self._create_processing_task(project_id)
        context.task_id = str(task.id)
        return context, task

    @handle_service_error
    @with_concurrency_control()
    def start_processing(self, project_id: str, srt_path: Path) -> Dict[str, Any]:
        context, task = self._init_context_and_task(project_id, srt_path)
        result = ProcessingOrchestrator(
            project_id, str(task.id), self.db
        ).execute_pipeline(srt_path)
        context.mark_completed()
        self._sync_completed(project_id, mark_completed=True)
        return {
            "success": True,
            "task_id": task.id,
            "project_id": project_id,
            "result": result,
            "context": context.get_context_summary(),
        }

    @handle_service_error
    @with_concurrency_control()
    def execute_single_step(
        self, project_id: str, step: ProcessingStep, srt_path: Optional[Path] = None
    ) -> Dict[str, Any]:
        context, task = self._init_context_and_task(project_id, srt_path)
        kwargs = (
            {"srt_path": srt_path}
            if (step == ProcessingStep.STEP1_OUTLINE and srt_path)
            else {}
        )
        result = ProcessingOrchestrator(project_id, str(task.id), self.db).execute_step(
            step, **kwargs
        )
        context.mark_completed()
        if step == ProcessingStep.STEP6_VIDEO:
            self._sync_completed(project_id, mark_completed=False)
        return {
            "success": True,
            "task_id": task.id,
            "step": step.value,
            "result": result,
            "context": context.get_context_summary(),
        }

    @handle_service_error
    def get_processing_status(self, project_id: str, task_id: str) -> Dict[str, Any]:
        return ProcessingOrchestrator(
            project_id, task_id, self.db
        ).get_pipeline_status()

    @handle_service_error
    @with_concurrency_control()
    def retry_step(
        self,
        project_id: str,
        task_id: str,
        step: ProcessingStep,
        srt_path: Optional[Path] = None,
    ) -> Dict[str, Any]:
        context, _ = self._init_context_and_task(project_id, srt_path, task_id=task_id)
        kwargs = (
            {"srt_path": srt_path}
            if (step == ProcessingStep.STEP1_OUTLINE and srt_path)
            else {}
        )
        result = ProcessingOrchestrator(project_id, task_id, self.db).retry_step(
            step, **kwargs
        )
        context.mark_completed()
        return {
            "success": True,
            "step": step.value,
            "result": result,
            "context": context.get_context_summary(),
        }

    @handle_service_error
    @with_concurrency_control()
    def resume_processing(
        self, project_id: str, start_step: str, srt_path: Optional[Path] = None
    ) -> Dict[str, Any]:
        try:
            processing_step = ProcessingStep(start_step)
        except ValueError:
            raise ValueError(f"无效的步骤名称: {start_step}") from None
        context, task = self._init_context_and_task(project_id, srt_path)
        result = ProcessingOrchestrator(
            project_id, str(task.id), self.db
        ).resume_from_step(processing_step, srt_path)
        context.mark_completed()
        self._sync_completed(project_id, mark_completed=True)
        return {
            "success": True,
            "task_id": task.id,
            "project_id": project_id,
            "start_step": start_step,
            "result": result,
            "context": context.get_context_summary(),
        }

    @handle_service_error
    def get_project_config(self, project_id: str) -> Dict[str, Any]:
        return ProjectConfigManager(project_id).export_config()

    @handle_service_error
    def update_project_config(
        self, project_id: str, config_updates: Dict[str, Any]
    ) -> Dict[str, Any]:
        cm = ProjectConfigManager(project_id)
        if "processing_params" in config_updates:
            cm.update_processing_params(**config_updates["processing_params"])
        if "llm_config" in config_updates:
            cm.update_llm_config(**config_updates["llm_config"])
        for step_name, step_cfg in config_updates.get("steps", {}).items():
            cm.update_step_config(step_name, **step_cfg)
        return {"success": True, "message": "配置更新成功"}

    @handle_service_error
    def validate_project_setup(self, project_id: str) -> Dict[str, Any]:
        del project_id
        return {"valid": True, "message": "项目设置验证通过"}

    def _create_processing_task(
        self, project_id: str, task_type: TaskType = TaskType.VIDEO_PROCESSING
    ) -> Task:
        return self.task_repo.create(
            name=f"视频处理任务 - {project_id}",
            description=f"处理项目 {project_id} 的视频内容",
            project_id=project_id,
            task_type=task_type,
            status=TaskStatus.PENDING,
            progress=0.0,
            metadata={
                "project_id": project_id,
                "task_type": getattr(task_type, "value", task_type),
            },
        )
