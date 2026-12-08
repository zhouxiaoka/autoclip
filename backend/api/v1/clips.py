"""Read-only Clips listing route kept for legacy direct publish bookmarks."""

from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from ...core.database import get_db
from ...models.clip import Clip
from ...schemas.base import PaginationResponse
from ...schemas.clip import ClipListResponse, ClipResponse, ClipStatus

router = APIRouter()


def _to_clip_response(clip: Clip) -> ClipResponse:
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


@router.get("/", response_model=ClipListResponse)
def get_clips(
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    project_id: Optional[str] = Query(None),
    status: Optional[ClipStatus] = Query(None),
    db: Session = Depends(get_db),
):
    try:
        query = db.query(Clip)
        if project_id:
            query = query.filter(Clip.project_id == project_id)
        if status is not None:
            query = query.filter(Clip.status == status.value)
        total = query.count()
        rows = (
            query.order_by(Clip.start_time.asc(), Clip.created_at.asc())
            .offset((page - 1) * size)
            .limit(size)
            .all()
        )
        pages = (total + size - 1) // size if size else 0
        return ClipListResponse(
            items=[_to_clip_response(c) for c in rows],
            pagination=PaginationResponse(
                page=page,
                size=size,
                total=total,
                pages=pages,
                has_next=page < pages,
                has_prev=page > 1,
            ),
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))
