"""Studio durable batch import queue routes."""

import hashlib
import os
import sqlite3
import uuid
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, File, HTTPException, UploadFile
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from backend.services.studio import import_queue
from backend.services.studio.models import ImportOptions

router = APIRouter()


def _studio():
    from backend.api.v1 import studio

    return studio


class DurableQueueItemInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(min_length=1, max_length=128, pattern=r"^[a-z0-9_-]+$")
    name: str = Field(min_length=1, max_length=255)
    extension: str = Field(min_length=2, max_length=10)
    size: int | None = Field(default=None, gt=0)
    duration: float | None = Field(default=None, ge=0)
    source_window: Literal["review", "first", "full"] = "review"


class DurableQueueBatchInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    batch_key: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")
    name: str = Field(min_length=1, max_length=200)
    options: ImportOptions
    features: dict[str, object] = Field(default_factory=dict)
    items: list[DurableQueueItemInput] = Field(min_length=1)
    start_immediately: bool = False


class DurableQueuePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_window: Literal["review", "first", "full"] | None = None
    name: str | None = Field(default=None, min_length=1, max_length=255)


class DurableQueueControl(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["start", "pause", "recover"]


def _queue_call(fn, *args, **kwargs):
    s = _studio()
    try:
        return fn(*args, **kwargs)
    except import_queue.QueueConflict as error:
        raise HTTPException(409, {"code": error.code, "message": str(error)}) from None
    except import_queue.QueueInvalid as error:
        raise HTTPException(422, {"code": error.code, "message": str(error)}) from None
    except import_queue.QueueCorrupt as error:
        raise HTTPException(503, {"code": error.code, "message": str(error)}) from None
    except import_queue.QueueUnavailable as error:
        raise HTTPException(503, {"code": error.code, "message": str(error)}) from None
    except (OSError, sqlite3.Error) as error:
        s.logger.warning("Studio import queue I/O failed (%s)", type(error).__name__)
        raise HTTPException(
            503,
            {
                "code": "queue_io_failed",
                "message": "批量队列无法读写；已有文件已保留",
            },
        ) from None


@router.get("/import-queue")
def get_import_queue():
    return _queue_call(import_queue.read_queue)


@router.post("/import-queue/batches")
def create_import_queue_batch(body: DurableQueueBatchInput):
    if body.start_immediately:
        _queue_call(import_queue.ensure_coordinator)
    options = body.options.model_copy(update={"auto_start": True, "source_window": None})
    return _queue_call(
        import_queue.create_batch,
        batch_key=body.batch_key,
        name=body.name,
        options=options.model_dump(),
        features=body.features,
        items=[item.model_dump() for item in body.items],
        start_immediately=body.start_immediately,
    )


@router.put("/import-queue/items/{item_id}/source")
async def upload_import_queue_source(
    item_id: str,
    video: UploadFile = File(...),
    subtitle: UploadFile | None = File(None),
):
    s = _studio()
    try:
        item = _queue_call(import_queue.get_item, item_id)
        extension = Path(video.filename or "").suffix.lower()
        if extension != item["extension"] or extension not in s.ALLOWED_VIDEO_EXTENSIONS:
            raise HTTPException(422, "视频格式与队列条目不一致")
        subtitle_bytes = None
        if subtitle is not None:
            if Path(subtitle.filename or "").suffix.lower() != ".srt":
                raise HTTPException(422, "字幕文件仅支持 SRT")
            declared_subtitle_size = getattr(subtitle, "size", None)
            if isinstance(declared_subtitle_size, int) and declared_subtitle_size > s.QUEUE_SUBTITLE_MAX_BYTES:
                raise HTTPException(422, "字幕文件为空或超过 2 MB")
            subtitle_bytes = await subtitle.read(s.QUEUE_SUBTITLE_MAX_BYTES + 1)
            if not subtitle_bytes or len(subtitle_bytes) > s.QUEUE_SUBTITLE_MAX_BYTES:
                raise HTTPException(422, "字幕文件为空或超过 2 MB")
        directory = import_queue.item_directory(item_id)
        directory.mkdir(parents=True, exist_ok=True)
        disk = await run_in_threadpool(s.shutil.disk_usage, directory)
        actual_size = getattr(video, "size", None)
        expected_size = item.get("expected_size")
        known_size = max(
            int(actual_size) if isinstance(actual_size, int) and actual_size > 0 else 0,
            int(expected_size) if isinstance(expected_size, int) and expected_size > 0 else 0,
        )
        disk_reserve = 2 * 1024**3
        reserve = known_size + disk_reserve
        if disk.free < reserve:
            raise HTTPException(
                507,
                {
                    "code": "queue_disk_low",
                    "message": "磁盘空间不足，无法安全保存这份队列素材",
                },
            )
        available_for_upload = max(0, disk.free - disk_reserve)
        temporary = directory / f".upload-{uuid.uuid4().hex}{extension}"
        digest = hashlib.sha256()
        size = 0
        try:
            async with s.aiofiles.open(temporary, "wb") as target:
                while chunk := await video.read(1024 * 1024):
                    if size + len(chunk) > available_for_upload:
                        raise HTTPException(
                            507,
                            {
                                "code": "queue_disk_low",
                                "message": "磁盘空间不足，无法安全保存这份队列素材",
                            },
                        )
                    size += len(chunk)
                    digest.update(chunk)
                    await target.write(chunk)
                await target.flush()
                descriptor = await run_in_threadpool(target.fileno)
                await run_in_threadpool(os.fsync, descriptor)
            if not size:
                raise HTTPException(422, "视频文件为空，请重新选择")
            disk_after = await run_in_threadpool(s.shutil.disk_usage, directory)
            if disk_after.free < disk_reserve:
                raise HTTPException(
                    507,
                    {
                        "code": "queue_disk_low",
                        "message": "磁盘空间不足，无法安全保存这份队列素材",
                    },
                )
            queued = _queue_call(
                import_queue.commit_source,
                item_id,
                temporary,
                extension,
                size,
                digest.hexdigest(),
                subtitle_bytes,
                expected_batch_id=item["batch_id"],
            )
            return {"item": import_queue.public_item(queued)}
        finally:
            temporary.unlink(missing_ok=True)
    finally:
        await video.close()
        if subtitle is not None:
            await subtitle.close()


@router.patch("/import-queue/items/{item_id}")
def patch_import_queue_item(item_id: str, body: DurableQueuePatch):
    item = _queue_call(
        import_queue.patch_item,
        item_id,
        source_window=body.source_window,
        name=body.name,
    )
    return {"item": import_queue.public_item(item)}


@router.put("/import-queue/items/{item_id}/subtitle")
async def upload_import_queue_subtitle(
    item_id: str,
    subtitle: UploadFile = File(...),
):
    s = _studio()
    try:
        if Path(subtitle.filename or "").suffix.lower() != ".srt":
            raise HTTPException(422, "字幕文件仅支持 SRT")
        item = _queue_call(import_queue.get_item, item_id)
        payload = await subtitle.read(s.QUEUE_SUBTITLE_MAX_BYTES + 1)
        if not payload or len(payload) > s.QUEUE_SUBTITLE_MAX_BYTES:
            raise HTTPException(422, "字幕文件为空或超过 2 MB")
        queued = _queue_call(
            import_queue.commit_subtitle,
            item_id,
            payload,
            expected_batch_id=item["batch_id"],
        )
        return {"item": import_queue.public_item(queued)}
    finally:
        await subtitle.close()


@router.post("/import-queue/control")
def control_import_queue(body: DurableQueueControl):
    return _queue_call(import_queue.control, body.action, ensure_worker=True)


@router.post("/import-queue/items/{item_id}/retry")
def retry_import_queue_item(item_id: str):
    item = _queue_call(import_queue.retry_item, item_id)
    return {"item": import_queue.public_item(item)}


@router.delete("/import-queue/items/{item_id}")
def delete_import_queue_item(item_id: str):
    _queue_call(import_queue.delete_item, item_id)
    return {"deleted": item_id}


@router.delete("/import-queue/terminal")
def clear_import_queue_terminal():
    return {"deleted": _queue_call(import_queue.clear_terminal)}
