"""Creator Wrapped stats and pure-local SVG QR share routes (v1.8.0)."""

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy.orm import Session

from backend.core.database import get_db
from backend.services.studio.creator_wrapped import (
    ALLOWED_PERIODS,
    build_creator_wrapped,
    generate_template_qr_svg,
)

router = APIRouter()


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
