"""Token-guarded desktop path registration for in-place local imports."""
from __future__ import annotations

import sqlite3
from pathlib import Path

from fastapi import APIRouter, Header, HTTPException, Request
from pydantic import BaseModel, Field

from backend.api.internal_auth import authorized as _authorized
from backend.api.internal_auth import loopback as _loopback
from backend.services.studio import import_queue, source_resolver

router = APIRouter()


class LinkedImportItem(BaseModel):
    item_id: str = Field(pattern=r"^[a-z0-9_-]{1,128}$")
    video_path: str = Field(min_length=1, max_length=32767)
    subtitle_path: str | None = Field(default=None, max_length=32767)
    defer_ready: bool = False


class LinkImportSourcesRequest(BaseModel):
    items: list[LinkedImportItem] = Field(min_length=1, max_length=64)


@router.post("/internal/import/link-sources")
def link_import_sources(
    body: LinkImportSourcesRequest,
    request: Request,
    x_autoclip_local_token: str | None = Header(default=None),
):
    if not _loopback(request) or not _authorized(x_autoclip_local_token):
        raise HTTPException(status_code=403, detail="forbidden")
    linked = []
    for raw in body.items:
        try:
            subtitle_bytes = None
            if raw.subtitle_path:
                video = source_resolver.canonical_media_file(raw.video_path)
                subtitle = Path(
                    source_resolver.strip_windows_verbatim_prefix(
                        Path(raw.subtitle_path).resolve(strict=True)
                    )
                )
                if subtitle.suffix.lower() != ".srt" or subtitle.parent != video.parent or not subtitle.is_file():
                    raise source_resolver.SourceReferenceError("subtitle does not belong to the source directory")
                subtitle_bytes = source_resolver.read_subtitle_bytes(subtitle)
            item = import_queue.link_source(
                raw.item_id,
                raw.video_path,
                subtitle_bytes,
                defer_ready=raw.defer_ready,
            )
            linked.append(import_queue.public_item(item))
        except import_queue.QueueError as error:
            raise HTTPException(status_code=error.status, detail={"code": error.code, "message": str(error)}) from error
        except source_resolver.SourceReferenceError as error:
            raise HTTPException(status_code=422, detail={"code": error.code, "message": str(error)}) from error
        except OSError as error:
            raise HTTPException(
                status_code=422,
                detail={"code": "source_unreadable", "message": "source file is missing or unreadable"},
            ) from error
        except (sqlite3.Error, ValueError) as error:
            raise HTTPException(
                status_code=503,
                detail={"code": "queue_unavailable", "message": "import queue is unavailable"},
            ) from error
    return {"items": linked}


__all__ = ["router"]
