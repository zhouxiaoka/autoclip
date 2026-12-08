"""Clips API routes."""

from datetime import datetime
import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from ...core.database import get_db
from ...core.shared_config import PROMPT_FILES
from ...schemas.base import PaginationParams
from ...schemas.clip import (
    ClipCreate,
    ClipFilter,
    ClipListResponse,
    ClipResponse,
    ClipStatus,
    ClipUpdate,
)
from ...services.clip_service import ClipService
from ...utils.llm_client import LLMClient

logger = logging.getLogger(__name__)
router = APIRouter()


def get_clip_service(db: Session = Depends(get_db)) -> ClipService:
    return ClipService(db)


def _to_clip_response(clip) -> ClipResponse:
    status_obj = getattr(clip, "status", "pending")
    status_val = status_obj.value if hasattr(status_obj, "value") else status_obj
    created = getattr(clip, "created_at", None)
    updated = getattr(clip, "updated_at", None)
    return ClipResponse(
        id=str(getattr(clip, "id", "")),
        project_id=str(getattr(clip, "project_id", "")),
        title=str(getattr(clip, "title", "")),
        description=str(clip.description)
        if getattr(clip, "description", None)
        else None,
        start_time=getattr(clip, "start_time", 0),
        end_time=getattr(clip, "end_time", 0),
        duration=int(getattr(clip, "duration", 0)),
        score=getattr(clip, "score", None),
        status=status_val,
        video_path=getattr(clip, "video_path", None),
        tags=getattr(clip, "tags", []) or [],
        clip_metadata=getattr(clip, "clip_metadata", {}) or {},
        created_at=created if isinstance(created, (type(None), datetime)) else None,
        updated_at=updated if isinstance(updated, (type(None), datetime)) else None,
        collection_ids=[],
    )


@router.patch("/{clip_id}/title", response_model=ClipResponse)
async def update_clip_title(
    clip_id: str,
    title_data: dict,
    clip_service: ClipService = Depends(get_clip_service),
):
    try:
        new_title = title_data.get("title", "").strip()
        if not new_title:
            raise HTTPException(status_code=400, detail="标题不能为空")
        if len(new_title) > 200:
            raise HTTPException(status_code=400, detail="标题长度不能超过200个字符")
        clip = clip_service.update_clip(clip_id, ClipUpdate(title=new_title))
        if not clip:
            raise HTTPException(status_code=404, detail="切片不存在")
        return _to_clip_response(clip)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"更新切片标题失败: {exc}")


@router.post("/{clip_id}/generate-title", response_model=dict)
async def generate_clip_title(
    clip_id: str, clip_service: ClipService = Depends(get_clip_service)
):
    try:
        clip = clip_service.get(clip_id)
        if not clip:
            raise HTTPException(status_code=404, detail="切片不存在")
        meta = getattr(clip, "clip_metadata", {}) or {}
        if not meta:
            raise HTTPException(status_code=404, detail="切片元数据不存在")
        llm = LLMClient()
        with open(PROMPT_FILES["title"], "r", encoding="utf-8") as handle:
            prompt = handle.read()
        raw = llm.call_with_retry(
            prompt,
            [
                {
                    "id": clip_id,
                    "title": meta.get("outline", "") or getattr(clip, "title", ""),
                    "content": meta.get("content", []),
                    "recommend_reason": meta.get("recommend_reason", ""),
                }
            ],
        )
        if not raw:
            raise HTTPException(status_code=500, detail="LLM调用失败")
        titles = llm.parse_json_response(raw)
        if not isinstance(titles, dict) or clip_id not in titles:
            raise HTTPException(status_code=500, detail="LLM返回格式错误")
        return {"clip_id": clip_id, "generated_title": titles[clip_id], "success": True}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"生成切片标题失败: {exc}")


@router.post("/", response_model=ClipResponse)
async def create_clip(
    clip_data: ClipCreate, clip_service: ClipService = Depends(get_clip_service)
):
    try:
        return _to_clip_response(clip_service.create_clip(clip_data))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/", response_model=ClipListResponse)
async def get_clips(
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    project_id: Optional[str] = Query(None),
    status: Optional[ClipStatus] = Query(None),
    clip_service: ClipService = Depends(get_clip_service),
):
    try:
        filters = (
            ClipFilter(project_id=project_id, status=status)
            if (project_id or status)
            else None
        )
        return clip_service.get_clips_paginated(
            PaginationParams(page=page, size=size), filters
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/{clip_id}", response_model=ClipResponse)
async def get_clip(clip_id: str, clip_service: ClipService = Depends(get_clip_service)):
    clip = clip_service.get(clip_id)
    if not clip:
        raise HTTPException(status_code=404, detail="Clip not found")
    return clip


@router.put("/{clip_id}", response_model=ClipResponse)
async def update_clip(
    clip_id: str,
    clip_data: ClipUpdate,
    clip_service: ClipService = Depends(get_clip_service),
):
    try:
        clip = clip_service.update_clip(clip_id, clip_data)
        if not clip:
            raise HTTPException(status_code=404, detail="Clip not found")
        return clip
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.delete("/{clip_id}")
async def delete_clip(
    clip_id: str, clip_service: ClipService = Depends(get_clip_service)
):
    if not clip_service.delete(clip_id):
        raise HTTPException(status_code=404, detail="Clip not found")
    return {"message": "Clip deleted successfully"}
