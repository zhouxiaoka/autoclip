"""Unified creative workspace router facade. Legacy projects are adapted, never overwritten."""

import logging
import shutil

import aiofiles
from fastapi import APIRouter, HTTPException
from sqlalchemy.orm import Session

from backend.api.v1.gate_errors import gate_refusal
from backend.api.v1.studio_routes import (
    editor_export as _editor_export_routes,
)
from backend.api.v1.studio_routes import (
    import_queue as _import_queue_routes,
)
from backend.api.v1.studio_routes import (
    intake as _intake_routes,
)
from backend.api.v1.studio_routes import (
    share as _share_routes,
)
from backend.api.v1.studio_routes import (
    templates as _template_routes,
)
from backend.api.v1.studio_routes import (
    workspace as _workspace_routes,
)
from backend.api.v1.studio_routes.editor_export import (  # noqa: F401
    ExportNleRequest,
    _variant_template_supports_aspect,
    auto_frame,
    cancel_studio_project,
    create_draft,
    download_nle_archive,
    duplicate,
    event_draft,
    export,
    export_nle,
    framing_install,
    framing_status,
    hook_variants,
    nle_destinations,
    rendered_video,
    rewrite,
    save,
    subtitles,
    trim_silences,
)
from backend.api.v1.studio_routes.import_queue import (  # noqa: F401
    DurableQueueBatchInput,
    DurableQueueControl,
    DurableQueueItemInput,
    DurableQueuePatch,
    _queue_call,
    clear_import_queue_terminal,
    control_import_queue,
    create_import_queue_batch,
    delete_import_queue_item,
    get_import_queue,
    patch_import_queue_item,
    retry_import_queue_item,
    upload_import_queue_source,
    upload_import_queue_subtitle,
)
from backend.api.v1.studio_routes.intake import (  # noqa: F401
    INSPECT_WAIT_SEC,
    InspectUrlBody,
    _build_import_options,
    _gate_staged,
    _stage_for_gate,
    await_inspect_url,
    capabilities,
    clear_inspect_inflight,
    get_analysis_preferences,
    get_vision_settings,
    import_readiness,
    import_visual,
    inspect_flight_key,
    inspect_url,
    platform_strategies,
    save_analysis_preferences,
    save_vision_settings,
    stage_upload,
    test_vision_settings,
    title_preset_thumbnail,
)
from backend.api.v1.studio_routes.share import (  # noqa: F401
    get_creator_wrapped,
    get_share_qr_svg,
)
from backend.api.v1.studio_routes.templates import (  # noqa: F401
    TemplateCloneRefineRequest,
    TemplateCloneSaveRequest,
    TemplateVarsUpdateRequest,
    ensure_template,
    export_template,
    get_template_clone_status,
    import_template_archive,
    install_template,
    list_templates,
    refine_template_clone,
    revert_template_clone,
    save_template_clone,
    start_template_clone,
    sync_templates,
    template_clone_asset,
    template_clone_readiness,
    template_preview_asset,
    template_recommend,
    uninstall_template,
    update_template_vars,
)
from backend.api.v1.studio_routes.workspace import (  # noqa: F401
    CoverRedesignBody,
    EtaReport,
    RescreenRange,
    RescreenRequest,
    RetryCommand,
    _kit_response,
    _variant_job,
    analyze_again,
    rescreen_clips,
    append_platforms,
    candidates,
    confirm_and_start,
    correct_plan,
    draft_thumbnail,
    export_job_kit,
    get_variant_cover_design,
    output_variant_cover,
    output_variant_cover_job,
    output_variant_kit,
    prepare_source_preview,
    produce_output_variant,
    redesign_output_variant_cover,
    regenerate_output_variant_cover,
    report_eta,
    retry_command,
    retry_output_variant,
    source_frame,
    source_preview_status,
    source_preview_video,
    source_video,
    title_preview,
    update_export_post,
    update_output_variant_post,
    workspace,
)
from backend.core.database import get_db
from backend.core.failure_codes import sentence
from backend.core.quota_precheck import QuotaExhausted
from backend.core.sentry_setup import capture_studio_exception
from backend.models.project import Project
from backend.services.project_service import ProjectService
from backend.services.studio import import_queue, intelligence, jobs, store
from backend.services.studio.models import Draft

router = APIRouter()
logger = logging.getLogger(__name__)
QUEUE_SUBTITLE_MAX_BYTES = 2 * 1024 * 1024
ALLOWED_VIDEO_EXTENSIONS = (
    ".mp4",
    ".mov",
    ".mkv",
    ".webm",
    ".avi",
    ".m4v",
    ".flv",
    ".ts",
    ".mts",
    ".m2ts",
    ".mpg",
    ".mpeg",
    ".wmv",
)


def project_or_404(project_id: str, db: Session):
    import sqlite3
    import time
    from sqlalchemy.exc import OperationalError as SAOperationalError
    from backend.core.database import is_transient_sqlite_operational_error

    call(store.directory, project_id)
    project = None
    for attempt in range(3):
        try:
            project = db.query(Project).filter(Project.id == project_id).first()
            break
        except (SAOperationalError, sqlite3.OperationalError) as exc:
            if attempt >= 2 or not is_transient_sqlite_operational_error(exc):
                raise
            try:
                db.rollback()
            except Exception:  # noqa: BLE001
                pass
            time.sleep(0.05)
    if not project:
        raise HTTPException(404, "项目不存在")
    return project


def _require_feature(name: str, message: str) -> None:
    from backend.services.studio.features import flag_enabled, resolve_features

    if not flag_enabled(resolve_features(), name):
        raise HTTPException(503, {"code": "disabled", "message": message})


def call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except QuotaExhausted:
        raise HTTPException(422, {"code": "insufficient_quota", "message": sentence("insufficient_quota")}) from None
    except store.ConflictError as error:
        if getattr(error, "error_code", None):  # a coded refusal (frontend errorText maps the code)
            raise HTTPException(error.status, {"error_code": error.error_code, "message": str(error)}) from None
        raise HTTPException(409, str(error)) from None
    except FileNotFoundError as error:
        raise HTTPException(404, str(error)) from None
    except ValueError as error:
        from backend.services.studio.preflight import SourceRejected
        from backend.services.studio.readiness import TranscriptionNotReady

        if isinstance(error, (TranscriptionNotReady, SourceRejected)):
            raise gate_refusal(error) from None
        raise HTTPException(422, str(error)) from None


def validate_draft(project_id, draft):
    duration = intelligence._probe(jobs.source(project_id)).get("duration", 0)
    intelligence.validate_scenes(draft.scenes, duration)


# Compose domain sub-routers in route-safe order (static paths before `/{project_id}`).
# Extend `router.routes` directly so `router.routes` exposes flat `APIRoute` entries
# (preserving route-order introspection such as `paths.index('/readiness') < paths.index('/{project_id}')`).
for _sub_router in (
    _intake_routes.router,
    _import_queue_routes.router,
    _template_routes.router,
    _share_routes.router,
    _workspace_routes.router,
    _editor_export_routes.router,
):
    router.routes.extend(_sub_router.routes)

__all__ = [
    "ALLOWED_VIDEO_EXTENSIONS",
    "QUEUE_SUBTITLE_MAX_BYTES",
    "Draft",
    "ProjectService",
    "aiofiles",
    "call",
    "capture_studio_exception",
    "get_db",
    "import_queue",
    "intelligence",
    "jobs",
    "logger",
    "project_or_404",
    "router",
    "shutil",
    "store",
    "validate_draft",
]
