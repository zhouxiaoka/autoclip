"""Unified Publish Records, Sync, Retry, Cancel & Batch-Schedule REST endpoints."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.core.database import get_db
from backend.models.project import Project
from backend.services import publish_records as svc
from backend.services.publish_capabilities import PublishValidationError
from backend.services.publish_runner import get_publish_runner

router = APIRouter(prefix="/publish", tags=["publish"])


class SyncRecordsBody(BaseModel):
    project_id: str | None = None
    record_ids: list[str] | None = None


class RetryRecordBody(BaseModel):
    platforms: list[str] | None = Field(None, description="可选：仅重试指定失败平台；不填则自动重试所有失败平台")
    project_id: str | None = None


class BatchScheduleItem(BaseModel):
    project_id: str
    clip_id: str
    output_variant_id: str | None = None
    channel: str = Field("upload_post", description="upload_post / zernio / bilibili")
    platforms: list[str]
    visibility: str = Field("private", description="private / public")
    scheduled_date: str | None = None
    timezone: str | None = None
    title: str | None = None
    description: str | None = None
    preset: str | None = None
    user: str | None = None
    aspect: str | None = None
    tiktok_consent: bool = False
    tid: int | None = None
    extra: dict[str, Any] = Field(default_factory=dict)


class BatchScheduleBody(BaseModel):
    items: list[BatchScheduleItem] = Field(..., min_length=1)


def _to_http_error(exc: Exception) -> HTTPException:
    if isinstance(exc, PublishValidationError):
        return HTTPException(status_code=exc.status_code, detail=exc.to_detail())
    status = getattr(exc, "status_code", None)
    return HTTPException(status_code=status if isinstance(status, int) and 400 <= status < 600 else 400, detail=str(exc))


@router.get("/records")
async def list_publish_records(
    project_id: str | None = Query(None),
    platform: str | None = Query(None),
    status: str | None = Query(None),
    date_from: str | None = Query(None, alias="from"),
    date_to: str | None = Query(None, alias="to"),
    db: Session = Depends(get_db),
):
    project_names: dict[str, str] = {}
    try:
        rows = db.query(Project.id, Project.name).all()
        project_names = {str(pid): str(name or "") for pid, name in rows}
    except Exception:  # noqa: BLE001
        project_names = {}
    records = svc.list_global_records(
        project_id=project_id,
        platform=platform,
        status=status,
        date_from=date_from,
        date_to=date_to,
        project_names=project_names,
    )
    return {"records": records, "total": len(records)}


@router.post("/records/sync")
async def sync_publish_records(body: SyncRecordsBody | None = None):
    payload = body or SyncRecordsBody()
    try:
        return svc.sync_records(project_id=payload.project_id, record_ids=payload.record_ids)
    except Exception as exc:  # noqa: BLE001
        raise _to_http_error(exc)


@router.post("/records/{record_id}/retry")
async def retry_publish_record(record_id: str, body: RetryRecordBody | None = None):
    payload = body or RetryRecordBody()
    try:
        return svc.retry_record(record_id, platforms=payload.platforms, project_id=payload.project_id)
    except Exception as exc:  # noqa: BLE001
        raise _to_http_error(exc)


@router.delete("/records/{record_id}")
async def cancel_publish_record(record_id: str, project_id: str | None = Query(None)):
    try:
        return svc.cancel_unified_record(record_id, project_id=project_id)
    except Exception as exc:  # noqa: BLE001
        raise _to_http_error(exc)


@router.post("/batch-schedule")
async def create_batch_schedule(body: BatchScheduleBody):
    try:
        return svc.batch_schedule_items([item.model_dump() for item in body.items])
    except Exception as exc:  # noqa: BLE001
        raise _to_http_error(exc)


@router.get("/batch-schedule/{batch_id}")
async def get_batch_schedule_status(batch_id: str):
    data = get_publish_runner().get_batch_status(batch_id)
    if data is None:
        raise HTTPException(status_code=404, detail="批量排期任务不存在")
    return data
