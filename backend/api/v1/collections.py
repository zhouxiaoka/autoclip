"""Collections API routes."""

from datetime import datetime
import logging
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import update
from sqlalchemy.orm import Session

from ...core.database import get_db
from ...core.path_utils import get_project_directory
from ...core.shared_config import PROMPT_FILES
from ...models.clip import Clip
from ...models.collection import Collection
from ...repositories.clip_repository import ClipRepository
from ...repositories.collection_repository import CollectionRepository
from ...schemas.base import PaginationParams
from ...schemas.collection import (
    CollectionCreate,
    CollectionFilter,
    CollectionListResponse,
    CollectionResponse,
    CollectionUpdate,
)
from ...services.collection_service import CollectionService
from ...utils.llm_client import LLMClient
from ...utils.video_processor import VideoProcessor

logger = logging.getLogger(__name__)
router = APIRouter()


def get_collection_service(db: Session = Depends(get_db)) -> CollectionService:
    return CollectionService(db)


def _to_collection_response(
    col, *, clip_ids: Optional[list] = None, full_content=None
) -> CollectionResponse:
    status_obj = getattr(col, "status", None)
    meta = getattr(col, "collection_metadata", {}) or {}
    created = getattr(col, "created_at", None)
    updated = getattr(col, "updated_at", None)
    data = {
        "id": str(getattr(col, "id", "")),
        "project_id": str(getattr(col, "project_id", "")),
        "name": str(getattr(col, "name", "")),
        "description": str(col.description)
        if getattr(col, "description", None)
        else None,
        "theme": getattr(col, "theme", None),
        "status": status_obj.value if hasattr(status_obj, "value") else "created",
        "tags": getattr(col, "tags", []) or [],
        "metadata": meta,
        "video_path": getattr(col, "export_path", None),
        "thumbnail_path": getattr(col, "thumbnail_path", None),
        "created_at": created if isinstance(created, (type(None), datetime)) else None,
        "updated_at": updated if isinstance(updated, (type(None), datetime)) else None,
        "total_clips": getattr(col, "clips_count", 0) or 0,
        "clip_ids": clip_ids if clip_ids is not None else meta.get("clip_ids", []),
    }
    if full_content:
        data["full_content"] = full_content
    return CollectionResponse(**data)


def _find_clip_video(db: Session, clips_dir: Path, cid: str) -> Optional[Path]:
    clip = db.query(Clip).filter(Clip.id == cid).first()
    if clip and getattr(clip, "video_path", None) and Path(clip.video_path).exists():
        return Path(clip.video_path)
    for pat in (f"{cid}_*.mp4", f"clip_{cid}.mp4", f"{cid}.mp4"):
        matches = list(clips_dir.glob(pat))
        if matches:
            return matches[0]
    return None


@router.post("/", response_model=CollectionResponse)
async def create_collection(
    collection_data: CollectionCreate,
    collection_service: CollectionService = Depends(get_collection_service),
):
    try:
        col = collection_service.create_collection(collection_data)
        try:
            cids = list(
                getattr(collection_data, "clip_ids", None)
                or (getattr(col, "collection_metadata", {}) or {}).get("clip_ids", [])
            )
            if not getattr(col, "thumbnail_path", None) and cids:
                pdir = get_project_directory(str(getattr(col, "project_id", "")))
                vpath = next(
                    (
                        p
                        for cid in cids
                        if (
                            p := _find_clip_video(
                                collection_service.db, pdir / "output" / "clips", cid
                            )
                        )
                    ),
                    None,
                )
                if vpath and vpath.exists():
                    cdir = pdir / "output" / "collections"
                    cdir.mkdir(parents=True, exist_ok=True)
                    safe = VideoProcessor.sanitize_filename(
                        getattr(col, "name", None) or f"collection_{col.id}"
                    )
                    tpath = cdir / f"{col.id}_{safe}_thumbnail.jpg"
                    if (
                        VideoProcessor.extract_thumbnail(vpath, tpath, time_offset=2)
                        and tpath.exists()
                    ):
                        col.thumbnail_path = str(tpath)
                        collection_service.db.commit()
        except Exception as err:
            logger.warning("创建合集后自动生成缩略图失败: %s", err)
        return _to_collection_response(col)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/", response_model=CollectionListResponse)
async def get_collections(
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    project_id: Optional[str] = Query(None),
    collection_service: CollectionService = Depends(get_collection_service),
):
    try:
        filters = CollectionFilter(project_id=project_id) if project_id else None
        return collection_service.get_collections_paginated(
            PaginationParams(page=page, size=size), filters
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/{collection_id}", response_model=CollectionResponse)
async def get_collection(
    collection_id: str,
    include_content: bool = Query(False),
    collection_service: CollectionService = Depends(get_collection_service),
):
    col = collection_service.get(collection_id)
    if not col:
        raise HTTPException(status_code=404, detail="Collection not found")
    full = (
        CollectionRepository(collection_service.db).get_collection_content(
            collection_id
        )
        if include_content
        else None
    )
    return _to_collection_response(col, full_content=full)


@router.put("/{collection_id}", response_model=CollectionResponse)
async def update_collection(
    collection_id: str,
    collection_data: CollectionUpdate,
    collection_service: CollectionService = Depends(get_collection_service),
):
    try:
        col = collection_service.update_collection(collection_id, collection_data)
        if not col:
            raise HTTPException(status_code=404, detail="Collection not found")
        return _to_collection_response(col)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.delete("/{collection_id}")
async def delete_collection(
    collection_id: str,
    collection_service: CollectionService = Depends(get_collection_service),
):
    if not collection_service.delete_collection_with_filesystem_update(collection_id):
        raise HTTPException(status_code=404, detail="Collection not found")
    return {"message": "Collection deleted successfully"}


@router.patch("/{collection_id}/reorder", response_model=CollectionResponse)
async def reorder_collection_clips(
    collection_id: str,
    clip_ids: List[str],
    collection_service: CollectionService = Depends(get_collection_service),
):
    col = collection_service.get(collection_id)
    if not col:
        raise HTTPException(status_code=404, detail="Collection not found")
    meta = dict(getattr(col, "collection_metadata", {}) or {}, clip_ids=clip_ids)
    collection_service.db.execute(
        update(Collection)
        .where(Collection.id == collection_id)
        .values(collection_metadata=meta)
    )
    collection_service.db.commit()
    updated = collection_service.get(collection_id)
    if not updated:
        raise HTTPException(status_code=404, detail="Collection not found")
    return _to_collection_response(updated, clip_ids=clip_ids)


@router.post("/{collection_id}/generate-title", response_model=dict)
async def generate_collection_title(
    collection_id: str,
    collection_service: CollectionService = Depends(get_collection_service),
):
    try:
        col = collection_service.get(collection_id)
        if not col:
            raise HTTPException(status_code=404, detail="合集不存在")
        meta = getattr(col, "collection_metadata", {}) or {}
        clip_ids = meta.get("clip_ids", [])
        if not meta or not clip_ids:
            raise HTTPException(status_code=404, detail="合集中没有切片")
        repo = ClipRepository(collection_service.db)
        clips_data = [
            {
                "id": cid,
                "title": (getattr(c, "clip_metadata", {}) or {}).get("outline", "")
                or getattr(c, "title", ""),
                "content": (getattr(c, "clip_metadata", {}) or {}).get("content", []),
                "recommend_reason": (getattr(c, "clip_metadata", {}) or {}).get(
                    "recommend_reason", ""
                ),
            }
            for cid in clip_ids
            if (c := repo.get_by_id(cid))
        ]
        if not clips_data:
            raise HTTPException(status_code=404, detail="无法获取切片内容")
        llm = LLMClient()
        with open(PROMPT_FILES["collection_title"], "r", encoding="utf-8") as handle:
            prompt = handle.read()
        raw = llm.call_with_retry(
            prompt,
            {
                "collection_id": collection_id,
                "collection_title": col.name,
                "collection_description": col.description or "",
                "clips": clips_data,
                "total_duration_minutes": meta.get("total_duration_minutes", 0),
                "target_audience": meta.get("target_audience", ""),
                "key_themes": meta.get("key_themes", []),
            },
        )
        res = llm.parse_json_response(raw) if raw else None
        if not isinstance(res, dict) or "generated_title" not in res:
            raise HTTPException(status_code=500, detail="LLM返回格式错误")
        return {
            "collection_id": collection_id,
            "generated_title": res["generated_title"],
            "success": True,
        }
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"生成合集标题失败: {exc}")


@router.put("/{collection_id}/title", response_model=dict)
async def update_collection_title(
    collection_id: str,
    title_data: dict,
    collection_service: CollectionService = Depends(get_collection_service),
):
    new_title = title_data.get("title")
    if not new_title:
        raise HTTPException(status_code=400, detail="标题不能为空")
    col = collection_service.get(collection_id)
    if not col:
        raise HTTPException(status_code=404, detail="合集不存在")
    col.name = new_title
    collection_service.db.commit()
    return {"collection_id": collection_id, "title": new_title, "success": True}
