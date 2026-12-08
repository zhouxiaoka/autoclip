"""Celery task queue submission service."""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional
from sqlalchemy.orm import Session

from ..models.task import TaskStatus, TaskType
from ..repositories.task_repository import TaskRepository
from ..tasks.processing import process_single_step, process_video_pipeline
from ..tasks.video import extract_video_clips, generate_video_collections


class TaskQueueService:
    """Create DB task records and dispatch Celery jobs."""

    def __init__(self, db: Session):
        self.db = db
        self.task_repo = TaskRepository(db)

    def _submit(
        self,
        project_id: str,
        name: str,
        desc: str,
        priority: int,
        fn: Callable,
        args: tuple = (),
        kwargs: Optional[dict] = None,
        extra: Optional[dict] = None,
    ) -> Dict[str, Any]:
        task = self.task_repo.create(
            project_id=project_id,
            name=name,
            description=desc,
            task_type=TaskType.VIDEO_PROCESSING,
            status=TaskStatus.PENDING,
            priority=priority,
        )
        celery_task = fn.delay(*args, **(kwargs or {}))
        task.celery_task_id = celery_task.id
        self.db.commit()
        return {
            "success": True,
            "task_id": task.id,
            "celery_task_id": celery_task.id,
            "status": "PENDING",
            **(extra or {}),
        }

    def submit_video_processing_task(
        self,
        project_id: str,
        input_video_path: str,
        input_srt_path: Optional[str] = None,
    ) -> Dict[str, Any]:
        return self._submit(
            project_id,
            "视频流水线处理",
            f"处理项目 {project_id} 的视频流水线",
            1,
            process_video_pipeline,
            kwargs={
                "project_id": project_id,
                "input_video_path": input_video_path,
                "input_srt_path": input_srt_path,
            },
            extra={"message": "视频处理任务已提交"},
        )

    def submit_single_step_task(
        self, project_id: str, step_name: str, config: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        return self._submit(
            project_id,
            f"步骤处理: {step_name}",
            f"处理项目 {project_id} 的步骤 {step_name}",
            2,
            process_single_step,
            args=(project_id, step_name, config or {}),
            extra={"step": step_name, "message": f"步骤 {step_name} 处理任务已提交"},
        )

    def submit_video_clips_task(
        self, project_id: str, clip_data: List[Dict[str, Any]]
    ) -> Dict[str, Any]:
        return self._submit(
            project_id,
            "视频片段提取",
            f"提取项目 {project_id} 的视频片段",
            2,
            extract_video_clips,
            args=(project_id, clip_data),
            extra={
                "clip_count": len(clip_data),
                "message": f"视频片段提取任务已提交，共 {len(clip_data)} 个片段",
            },
        )

    def submit_collection_generation_task(
        self, project_id: str, collection_data: List[Dict[str, Any]]
    ) -> Dict[str, Any]:
        return self._submit(
            project_id,
            "视频合集生成",
            f"生成项目 {project_id} 的视频合集",
            2,
            generate_video_collections,
            args=(project_id, collection_data),
            extra={
                "collection_count": len(collection_data),
                "message": f"视频合集生成任务已提交，共 {len(collection_data)} 个合集",
            },
        )
