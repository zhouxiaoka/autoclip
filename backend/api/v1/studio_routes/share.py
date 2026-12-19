"""Creator Wrapped stats and pure-local SVG QR share routes (v1.8.0)."""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from backend.core.database import get_db
from backend.core.failure_codes import UserFacingError
from backend.services.studio.creator_wrapped import (
    ALLOWED_PERIODS,
    build_creator_wrapped,
    generate_template_qr_svg,
)

router = APIRouter()


class TrialClipRequest(BaseModel):
    template_id: str = Field(default="editorial", max_length=64)
    platform: str = Field(default="xiaohongshu", max_length=32)
    language: str = Field(default="zh", max_length=16)
    aspect: Literal["portrait", "landscape", "original"] = "portrait"


@router.get("/creator-wrapped")
def get_creator_wrapped(
    period: str = Query(default="year"),
    db: Session = Depends(get_db),
):
    """Return read-only local Creator Wrapped stats with zero PII or file paths."""
    if period not in ALLOWED_PERIODS:
        raise HTTPException(422, f"period must be one of: {', '.join(ALLOWED_PERIODS)}")
    return build_creator_wrapped(db, period=period)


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


@router.post("/trial-clip")
def create_trial_clip(
    body: TrialClipRequest = TrialClipRequest(),
    db: Session = Depends(get_db),
):
    """Render a zero-key 15s demo clip locally with the user's selected style."""
    from backend.services.studio.trial_clip import start_trial_clip

    try:
        return start_trial_clip(
            db,
            template_id=body.template_id,
            platform=body.platform,
            language=body.language,
            aspect=body.aspect,
        )
    except UserFacingError as error:
        code = getattr(error, "code", None)
        status = 507 if code == "disk" else 504 if code == "timeout" else 422
        raise HTTPException(status, {"detail": str(error), "error_code": code or "validation"}) from None
