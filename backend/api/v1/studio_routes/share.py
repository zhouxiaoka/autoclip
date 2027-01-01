"""Creator Wrapped stats and pure-local SVG QR share routes (v1.8.0)."""

import asyncio
from pathlib import Path
import shutil
import tempfile
import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import Response
from sqlalchemy.orm import Session

from backend.core.database import get_db
from backend.core.failure_codes import UserFacingError
from backend.services.studio.creator_wrapped import (
    ALLOWED_PERIODS,
    build_creator_wrapped,
    generate_template_qr_svg,
)

router = APIRouter()


@router.get("/creator-wrapped")
def get_creator_wrapped(
    period: str = Query(default="year"),
    timezone: str | None = Query(default=None),
    db: Session = Depends(get_db),
):
    """Return read-only local Creator Wrapped stats with zero PII or file paths."""
    if period not in ALLOWED_PERIODS:
        raise HTTPException(422, f"period must be one of: {', '.join(ALLOWED_PERIODS)}")
    return build_creator_wrapped(db, period=period, timezone_name=timezone)


@router.get("/share/qr")
def get_share_qr_svg(
    template_id: str = Query(...),
    ref: str = Query(default="clip_card"),
):
    """Generate a local monochromatic SVG QR linking to autoclip.tv/templates/<id>/?ref=<ref>."""
    try:
        svg_bytes = generate_template_qr_svg(template_id, ref=ref)
    except ValueError as error:
        raise HTTPException(422, str(error)) from None
    return Response(
        content=svg_bytes,
        media_type="image/svg+xml",
        headers={"Cache-Control": "public, max-age=86400"},
    )


@router.post("/local-preview")
async def create_local_preview(
    file: UploadFile = File(...),
    subtitle_file: UploadFile | None = File(default=None),
    template_id: str = Form(default="editorial"),
    platform: str = Form(default="xiaohongshu"),
    aspect: str = Form(default="auto"),
    language: str = Form(default="zh"),
    max_duration_sec: float = Form(default=30.0),
    db: Session = Depends(get_db),
):
    """Render a zero-key <=30s local style preview of the user's own video."""
    from backend.services.studio.local_preview import ALLOWED_VIDEO_EXTS, start_local_preview

    orig_name = file.filename or "video.mp4"
    ext = Path(orig_name).suffix.lower() or ".mp4"
    if ext not in ALLOWED_VIDEO_EXTS:
        await file.close()
        if subtitle_file is not None:
            await subtitle_file.close()
        raise HTTPException(422, {"detail": "仅支持 MP4/MOV/MKV/WEBM 本地视频", "error_code": "validation"})

    tmp_dir = Path(tempfile.mkdtemp(prefix=f"ac_local_preview_{uuid.uuid4().hex[:8]}_"))
    tmp_video = tmp_dir / f"upload{ext}"
    sub_text: str | None = None
    try:
        def _save_upload() -> None:
            with tmp_video.open("wb") as out:
                shutil.copyfileobj(file.file, out, length=1024 * 1024)

        await asyncio.to_thread(_save_upload)
        await file.close()

        if subtitle_file is not None:
            raw_sub = await subtitle_file.read(2 * 1024 * 1024)
            await subtitle_file.close()
            if raw_sub:
                sub_text = raw_sub.decode("utf-8", errors="replace")

        return await asyncio.to_thread(
            start_local_preview,
            db,
            video_path=tmp_video,
            original_filename=orig_name,
            subtitle_text=sub_text,
            template_id=template_id,
            platform=platform,
            aspect=aspect,
            language=language,
            max_duration_sec=max_duration_sec,
        )
    except UserFacingError as error:
        code = getattr(error, "code", None)
        status = 507 if code == "disk" else 504 if code == "timeout" else 422
        raise HTTPException(status, {"detail": str(error), "error_code": code or "validation"}) from None
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
