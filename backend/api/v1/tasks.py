"""Task queue management API routes."""

import logging
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from backend.api.v1 import transcription_gate
from backend.core.database import get_db
from backend.pipeline.runner import submit_video_pipeline_task
from backend.schemas.task import TaskCreate, TaskResponse, TaskUpdate
from backend.services.task_service import TaskService

router = APIRouter()
logger = logging.getLogger(__name__)


async def _enqueue_task(task, db: Session, *, gate_first: bool = True) -> dict:
    del db
    cfg = task.task_config or {}
    task_type = str(
        task.task_type.value if hasattr(task.task_type, "value") else task.task_type
    )
    if task_type == "video_processing":
        video_path, srt_path = cfg.get("input_video_path"), cfg.get("input_srt_path")
        if not video_path:
            raise HTTPException(
                status_code=400, detail="任务缺少 input_video_path 配置"
            )
        if gate_first:
            await transcription_gate.for_paths(video_path, srt_path, sibling_srt=False)
        result = submit_video_pipeline_task(
            project_id=task.project_id,
            input_video_path=video_path,
            input_srt_path=srt_path,
        )
        if not result.get("success"):
            status_code = (
                409 if result.get("skipped") else 429 if result.get("busy") else 500
            )
            raise HTTPException(
                status_code=status_code,
                detail=result.get("error") or "任务提交失败",
            )
        return result
    raise HTTPException(status_code=400, detail=f"不支持的任务类型: {task_type}")


@router.get("/", response_model=List[TaskResponse])
async def get_tasks(
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=1000),
    status: Optional[str] = Query(None),
    project_id: Optional[str] = Query(None),
    db: Session = Depends(get_db),
):
    return TaskService(db).get_tasks(
        skip=skip, limit=limit, status=status, project_id=project_id
    )


@router.get("/project/{project_id}", response_model=List[TaskResponse])
async def get_project_tasks(project_id: str, db: Session = Depends(get_db)):
    return TaskService(db).get_tasks_by_project_id(project_id)


@router.get("/{task_id}", response_model=TaskResponse)
async def get_task(task_id: str, db: Session = Depends(get_db)):
    task = TaskService(db).get_task_by_id(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="任务不存在")
    return task


@router.post("/", response_model=TaskResponse)
async def create_task(task_data: TaskCreate, db: Session = Depends(get_db)):
    return TaskService(db).create_task(task_data)


@router.put("/{task_id}", response_model=TaskResponse)
async def update_task(
    task_id: str, task_data: TaskUpdate, db: Session = Depends(get_db)
):
    task = TaskService(db).update_task(task_id, task_data)
    if not task:
        raise HTTPException(status_code=404, detail="任务不存在")
    return task


@router.delete("/{task_id}")
async def delete_task(task_id: str, db: Session = Depends(get_db)):
    if not TaskService(db).delete_task(task_id):
        raise HTTPException(status_code=404, detail="任务不存在")
    return {"message": "任务删除成功"}


@router.post("/{task_id}/submit")
async def submit_task(task_id: str, db: Session = Depends(get_db)):
    task = TaskService(db).get_task_by_id(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="任务不存在")
    result = await _enqueue_task(task, db, gate_first=True)
    return {
        "message": "任务已提交到队列",
        "task_id": task_id,
        "queue_task_id": result.get("queue_task_id") or result.get("task_id"),
        "celery_task_id": result.get("celery_task_id"),
    }


@router.post("/{task_id}/retry")
async def retry_task(task_id: str, db: Session = Depends(get_db)):
    svc = TaskService(db)
    task = svc.get_task_by_id(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="任务不存在")
    cfg = task.task_config or {}
    task_type = str(
        task.task_type.value if hasattr(task.task_type, "value") else task.task_type
    )
    if task_type != "video_processing":
        raise HTTPException(status_code=400, detail=f"不支持的任务类型: {task_type}")
    if not cfg.get("input_video_path"):
        raise HTTPException(status_code=400, detail="任务缺少 input_video_path 配置")
    await transcription_gate.for_paths(
        cfg.get("input_video_path"), cfg.get("input_srt_path"), sibling_srt=False
    )
    svc.update_task(task_id, TaskUpdate(status="pending", progress=0))
    result = await _enqueue_task(task, db, gate_first=False)
    return {
        "message": "任务已重新提交",
        "task_id": task_id,
        "queue_task_id": result.get("queue_task_id") or result.get("task_id"),
        "celery_task_id": result.get("celery_task_id"),
    }


@router.get("/{task_id}/status")
async def get_task_status(task_id: str, db: Session = Depends(get_db)):
    task = TaskService(db).get_task_by_id(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="任务不存在")
    return {
        "task_id": task_id,
        "status": task.status,
        "progress": task.progress,
        "message": task.name,
        "error": task.error_message,
        "updated_at": task.updated_at,
    }
