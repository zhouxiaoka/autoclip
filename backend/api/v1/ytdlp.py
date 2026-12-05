"""yt-dlp independent hot-update API endpoints (Wave 1 1-9)."""
from fastapi import APIRouter

from backend.services import ytdlp_runtime

router = APIRouter()


@router.get("/status")
async def get_ytdlp_status():
    return ytdlp_runtime.get_status()


@router.post("/update")
async def start_ytdlp_update():
    return ytdlp_runtime.start_update()


@router.post("/cancel")
async def cancel_ytdlp_update():
    return {"cancelled": ytdlp_runtime.cancel_update()}


@router.post("/reset")
async def reset_ytdlp_runtime():
    return ytdlp_runtime.reset_to_bundled()
