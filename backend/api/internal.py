"""local-only endpoints the desktop shell calls; never part of the public /api/v1 surface."""
from __future__ import annotations

from fastapi import APIRouter, Header, HTTPException, Request
from pydantic import BaseModel

from backend.api.internal_auth import authorized as _authorized
from backend.api.internal_auth import loopback as _loopback
from backend.core.launch_token import TOKEN_ENV  # noqa: F401 - re-exported for tests

router = APIRouter()


class ShutdownIntent(BaseModel):
    kind: str


@router.post('/internal/shutdown-intent')
def shutdown_intent(body: ShutdownIntent, request: Request, x_autoclip_local_token: str | None = Header(default=None)):
    """Write the clean-quit marker, then return. Does NOT begin a shutdown: the shell kills us after 200."""
    if not _loopback(request) or not _authorized(x_autoclip_local_token):
        raise HTTPException(status_code=403, detail='forbidden')  # never echo or log the token
    from backend.services.studio.shutdown_marker import INTENT_KINDS, mark
    if body.kind not in INTENT_KINDS:
        raise HTTPException(status_code=422, detail='invalid kind')
    if not mark(body.kind):
        raise HTTPException(status_code=500, detail='marker not written')
    return {'ok': True}


# Import after the shared authorization helpers exist so the two internal routers
# can be composed without a circular-import half-initialized module.
from backend.api.internal_imports import router as internal_imports_router  # noqa: E402

router.include_router(internal_imports_router)
