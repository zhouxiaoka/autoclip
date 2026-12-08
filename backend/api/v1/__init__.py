"""API v1 router registry."""
from fastapi import APIRouter

from .bilibili import router as bilibili_router
from .clips import router as clips_router
from .collections import router as collections_router
from .diagnostics import router as diagnostics_router
from .example_project import router as example_project_router
from .files import router as files_router
from .health import router as health_router
from .pipeline_control import router as pipeline_control_router
from .processing import router as processing_router
from .projects import router as projects_router
from .publish import router as publish_router
from .settings import router as settings_router
from .simple_progress import router as simple_progress_router
from .speech_recognition import router as speech_recognition_router
from .studio import router as studio_router
from .tasks import router as tasks_router
from .youtube import router as youtube_router
from .ytdlp import router as ytdlp_router

api_router = APIRouter()
api_router.include_router(health_router, prefix="/health", tags=["health"])
api_router.include_router(projects_router, prefix="/projects", tags=["projects"])
api_router.include_router(clips_router, prefix="/clips", tags=["clips"])
api_router.include_router(collections_router, prefix="/collections", tags=["collections"])
api_router.include_router(tasks_router, prefix="/tasks", tags=["tasks"])
api_router.include_router(processing_router, tags=["processing"])
api_router.include_router(files_router, tags=["files"])
api_router.include_router(bilibili_router, prefix="/bilibili", tags=["bilibili"])
api_router.include_router(youtube_router, prefix="/youtube", tags=["youtube"])
api_router.include_router(speech_recognition_router, tags=["speech-recognition"])
api_router.include_router(pipeline_control_router, prefix="/pipeline", tags=["pipeline"])
api_router.include_router(simple_progress_router, tags=["simple-progress"])
api_router.include_router(settings_router, tags=["settings"])
api_router.include_router(publish_router, tags=["publish"])
api_router.include_router(studio_router, prefix="/studio", tags=["studio"])
api_router.include_router(example_project_router, tags=["example-project"])
api_router.include_router(diagnostics_router, tags=["diagnostics"])
api_router.include_router(ytdlp_router, prefix="/ytdlp", tags=["ytdlp"])

__all__ = ["api_router"]
