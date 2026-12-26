"""Studio intake, readiness, URL inspection, preferences, and project import routes."""

import asyncio
import errno
import json
import logging
import threading
import uuid
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    UploadFile,
)
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from backend.core.database import get_db
from backend.services.platform_strategy import list_platform_strategies
from backend.services.studio import analysis_preferences, vision_settings
from backend.services.studio.import_receipts import idempotent_import
from backend.services.studio.models import ImportOptions, Language

router = APIRouter()
logger = logging.getLogger(__name__)

_ALLOWED_URL_DOMAINS = ("youtube.com", "youtu.be", "bilibili.com", "b23.tv")


def _resolve_or_install_import_template(html_template: str) -> str:
    """Resolve an import html_template: allow installed styles, auto-install known remote catalog styles,
    gracefully degrade to 'editorial' when offline/download fails, and reject forged/unknown slugs with 422."""
    from backend.services.studio.templates import catalog, registry as template_registry
    from backend.services.studio.templates.spec import is_valid_template_slug

    if template_registry.is_valid_style(html_template):
        return html_template
    if not is_valid_template_slug(html_template):
        raise HTTPException(422, f"不支持的剪辑风格: {html_template}")
    remote_entry = catalog.get_remote_entry(html_template)
    if remote_entry is None:
        raise HTTPException(422, f"不支持的剪辑风格: {html_template}")
    try:
        catalog.install_remote_template(html_template)
        if template_registry.is_valid_style(html_template):
            return html_template
    except Exception as exc:
        logger.warning(
            "On-demand install of remote template %s failed during import (%s); falling back to editorial",
            html_template,
            type(exc).__name__,
        )
        return "editorial"
    logger.warning(
        "Remote template %s remained unavailable after install; falling back to editorial",
        html_template,
    )
    return "editorial"


def _studio():
    from backend.api.v1 import studio

    return studio


def _is_disk_full_oserror(exc: OSError) -> bool:
    return (
        getattr(exc, "errno", None) in {errno.ENOSPC, errno.EDQUOT, errno.EROFS}
        or getattr(exc, "winerror", None) in {112, 39}
    )


def _disk_full_http_error(message: str | None = None) -> HTTPException:
    return HTTPException(
        status_code=507,
        detail={
            "code": "disk_full",
            "message": message or "磁盘空间不足，请清理硬盘空间后重试。",
        },
    )


async def stage_upload(video: UploadFile, first_chunk: bytes, ext: str) -> Path:
    """Write the upload outside any project so a refused import leaves no project behind."""
    s = _studio()
    staging = s.store.get_projects_directory().parent / "import-staging"
    try:
        staging.mkdir(parents=True, exist_ok=True)
        from backend.core.desktop_env_guard import check_heavy_job_disk_space

        check_heavy_job_disk_space((staging,), source_size_bytes=getattr(video, "size", None) or None)
    except OSError as exc:
        if _is_disk_full_oserror(exc):
            raise _disk_full_http_error(str(exc.strerror or exc)) from None
        raise
    path = staging / (uuid.uuid4().hex + ext)
    try:
        with path.open("wb") as target:
            target.write(first_chunk)
            while chunk := await video.read(1024 * 1024):
                target.write(chunk)
    except OSError as exc:
        path.unlink(missing_ok=True)
        if _is_disk_full_oserror(exc):
            raise _disk_full_http_error() from None
        raise
    except BaseException:  # includes client disconnect / cancellation mid-upload
        path.unlink(missing_ok=True)
        raise
    return path


async def _stage_for_gate(
    video,
    first_chunk,
    ext,
    *,
    subtitle_bytes: bytes | None,
    route: str = "studio",
    goal: str | None = "auto",
    analysis_route: Literal["subtitle", "visual"] | None = None,
):
    """Stage the upload outside any project and run the one preflight on it, in the threadpool.
    Any refusal or failure removes the staged file, so a refused import leaves no project, state or file."""
    staged = await stage_upload(video, first_chunk, ext)
    return await _gate_staged(staged, subtitle_bytes, route, goal, analysis_route=analysis_route)


async def _gate_staged(
    staged,
    subtitle_bytes: bytes | None,
    route,
    goal,
    *,
    analysis_route: Literal["subtitle", "visual"] | None = None,
):
    from backend.api.v1 import transcription_gate
    from backend.services.studio import preflight

    try:
        subtitle = staged.with_suffix(".srt") if subtitle_bytes is not None else None
        if subtitle is not None:
            try:
                subtitle.write_bytes(subtitle_bytes)  # Preflight validates the same bytes later persisted in the project.
            except OSError as exc:
                if _is_disk_full_oserror(exc):
                    raise _disk_full_http_error() from None
                raise
        try:
            await transcription_gate.run(
                preflight.ResolvedInputs(staged, subtitle, entry=route, goal=goal, route=analysis_route)
            )
        finally:
            if subtitle is not None:
                subtitle.unlink(missing_ok=True)
    except BaseException:
        staged.unlink(missing_ok=True)
        raise
    return staged


@router.get("/title-presets/{style}/thumbnail")
def title_preset_thumbnail(
    style: Literal["comic", "neon", "arena", "editorial", "pixel", "frosted"],
    v: int = Query(1, ge=1, le=6),
):
    from backend.services.studio.title_art import thumbnail

    return Response(
        _studio().call(thumbnail, style, v),
        media_type="image/png",
        headers={"Cache-Control": "public, max-age=86400"},
    )


@router.get("/readiness")
def import_readiness(request: Request):
    from backend.core import hardware_profile
    from backend.services.studio import readiness

    return {
        **readiness.report(),
        "batch_import_receipts": True,
        "persistent_batch_import": True,
        "hardware": hardware_profile.detect(),
    }


class InspectUrlBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    url: str = Field(min_length=8, max_length=2000)
    browser: Literal["chrome", "edge", "firefox", "safari"] | None = None
    analysis_mode: Literal["auto", "subtitle", "visual"] | None = None


# Same-URL inspect shares one threadpool job so rapid paste does not stack workers.
_INSPECT_INFLIGHT: dict[str, asyncio.Task] = {}
_INSPECT_MAP_LOCK = threading.Lock()
INSPECT_WAIT_SEC = 10


def inspect_flight_key(url: str, browser: str | None = None) -> str:
    """Normalize URL + browser for the in-flight map (strip; host lower-cased)."""
    raw = (url or "").strip()
    parsed = urlparse(raw)
    host = (parsed.hostname or "").lower()
    if host:
        netloc = host
        if parsed.port:
            netloc = f"{host}:{parsed.port}"
        # Keep userinfo out (rejected by the handler anyway).
        path = parsed.path or ""
        query = f"?{parsed.query}" if parsed.query else ""
        fragment = f"#{parsed.fragment}" if parsed.fragment else ""
        raw = f"{parsed.scheme.lower()}://{netloc}{path}{query}{fragment}"
    return f'{raw}|{browser or ""}'


def clear_inspect_inflight() -> None:
    """Test helper: drop in-flight map entries."""
    with _INSPECT_MAP_LOCK:
        _INSPECT_INFLIGHT.clear()


async def await_inspect_url(url: str, browser: str | None = None, *, timeout: float = INSPECT_WAIT_SEC):
    """Run jobs.inspect_url once per in-flight key; waiters share the same Task.

    wait_for uses shield so one client's timeout does not cancel the shared
    worker (followers can still receive the result). The worker itself is
    bounded by inspect socket_timeout.
    """
    s = _studio()
    key = inspect_flight_key(url, browser)
    with _INSPECT_MAP_LOCK:
        task = _INSPECT_INFLIGHT.get(key)
        if task is None or task.done():
            task = asyncio.create_task(
                run_in_threadpool(s.jobs.inspect_url, url.strip(), browser),
            )
            _INSPECT_INFLIGHT[key] = task

            def _clear(done: asyncio.Future, k: str = key) -> None:
                with _INSPECT_MAP_LOCK:
                    cur = _INSPECT_INFLIGHT.get(k)
                    if cur is done:
                        _INSPECT_INFLIGHT.pop(k, None)

            task.add_done_callback(_clear)
    return await asyncio.wait_for(asyncio.shield(task), timeout=timeout)


@router.post("/inspect-url")
async def inspect_url(body: InspectUrlBody):
    """F4: info-only probe before download. 10 s timeout; cookie/private failures reuse download recovery."""
    from backend.core.failure_codes import user_visible_error
    from backend.pipeline.failures import PipelineFailure
    from backend.services.studio import planning

    parsed = urlparse(body.url.strip())
    host = (parsed.hostname or "").lower()
    if (
        parsed.scheme != "https"
        or parsed.username
        or parsed.password
        or not any(host == d or host.endswith("." + d) for d in _ALLOWED_URL_DOMAINS)
    ):
        raise HTTPException(422, "仅支持 HTTPS 的 B 站或 YouTube 视频链接")
    mode = body.analysis_mode
    if mode is None:
        mode = planning.preferred_analysis_mode() or "auto"
    try:
        meta = await _studio().await_inspect_url(body.url.strip(), body.browser)
    except TimeoutError:
        raise HTTPException(504, "读取视频信息超时，请稍后重试") from None
    except PipelineFailure as error:
        raise HTTPException(
            422,
            {"error_code": error.code or "source_blocked", "message": error.user_message()},
        ) from None
    except Exception as error:  # noqa: BLE001 - map yt-dlp/network errors to user-visible 422
        coded = getattr(error, "error_code", None) or getattr(error, "code", None)
        message = user_visible_error(error)
        if coded:
            raise HTTPException(422, {"error_code": coded, "message": message}) from None
        raise HTTPException(422, message or "无法读取视频信息") from None
    route = planning.preview_route(
        meta.get("duration"),
        bool(meta.get("has_manual_subtitle") or meta.get("has_auto_subtitle")),
        meta.get("has_audio"),
        mode,
    )
    return {**meta, **route}


@router.get("/capabilities")
def capabilities():
    from backend.core.failure_codes import UserFacingError
    from backend.services.studio.languages import SUPPORTED_LANGUAGES, output_languages_catalog

    s = _studio()
    try:
        visual_analysis = bool(s.intelligence.ready())
        visual_model = s.intelligence.visual_config()[2]
    except (ValueError, UserFacingError):
        visual_analysis = False
        visual_model = ""
    return {
        "visual_analysis": visual_analysis,
        "visual_model": visual_model,
        "languages": ["source", *SUPPORTED_LANGUAGES],
        "output_languages": output_languages_catalog(),
    }


@router.get("/platform-strategies")
def platform_strategies():
    """Public output targets for the quick-generation entry point."""
    return {"strategies": list_platform_strategies()}


@router.get("/analysis-preferences")
def get_analysis_preferences():
    return _studio().call(analysis_preferences.load)


@router.put("/analysis-preferences")
def save_analysis_preferences(body: analysis_preferences.AnalysisPreferences):
    return _studio().call(analysis_preferences.save, body)


@router.get("/vision-settings")
def get_vision_settings():
    return vision_settings.public()


@router.put("/vision-settings")
def save_vision_settings(body: vision_settings.VisionSettingsInput):
    return _studio().call(vision_settings.save, body)


@router.post("/vision-settings/test")
def test_vision_settings(body: vision_settings.VisionSettingsInput):
    try:
        return vision_settings.test(body)
    except Exception as error:  # noqa: BLE001 - convert provider errors to HTTP 502
        _studio().capture_studio_exception(error, "vision_test", analysis_mode="visual")
        raise HTTPException(502, "视觉连接测试失败，请检查接口地址、密钥和模型是否支持图片输入") from None


def _build_import_options(
    *,
    source_window_start: float | None,
    source_window_end: float | None,
    **kwargs,
) -> ImportOptions:
    """Validate form-assembled ImportOptions and turn schema errors into HTTP 422."""
    try:
        source_window = None
        if source_window_end is not None:
            source_window = {
                "start": float(source_window_start or 0),
                "end": float(source_window_end),
            }
        return ImportOptions(**kwargs, source_window=source_window)
    except (ValidationError, ValueError) as exc:
        if isinstance(exc, ValidationError):
            first = (exc.errors() or [{}])[0]
            msg = str(first.get("msg") or "").strip()
            loc = ".".join(str(part) for part in (first.get("loc") or ()) if part != "__root__")
            detail = f"导入参数无效（{loc}）：{msg}" if (loc and msg) else (msg or "导入参数无效")
        else:
            detail = str(exc) or "导入参数无效"
        raise HTTPException(422, detail) from None


async def _read_subtitle_upload(subtitle: UploadFile | None) -> bytes | None:
    """Normalize an optional attachment while leaving invalid-SRT fallback intact."""
    if subtitle is None:
        return None
    try:
        if Path(subtitle.filename or "").suffix.lower() != ".srt":
            raise HTTPException(422, "字幕文件仅支持 SRT")
        subtitle_bytes = await subtitle.read(2 * 1024 * 1024 + 1)
        if not subtitle_bytes or len(subtitle_bytes) > 2 * 1024 * 1024:
            raise HTTPException(422, "字幕文件为空或超过 2 MB")
        from backend.services.studio.subtitle_codec import (
            SubtitleTooLarge,
            SubtitleValidationError,
            normalize_subtitle_bytes,
        )

        try:
            return normalize_subtitle_bytes(subtitle_bytes)
        except SubtitleTooLarge as error:
            # The encoded upload fit, but its canonical persisted UTF-8 does
            # not. Reject it instead of routing a supplied subtitle to ASR.
            raise HTTPException(422, "字幕文件超过 2 MB") from error
        except SubtitleValidationError:
            # Keep the established fallback: preflight treats an unusable
            # explicit subtitle as absent and applies the normal ASR gate.
            return subtitle_bytes
    finally:
        await subtitle.close()


@router.post("/import")
@idempotent_import
async def import_visual(
    request: Request,
    goal: Literal["auto", "content", "highlight", "promo"] = Form("auto"),
    language: Language = Form("source"),
    aspect: Literal["original", "portrait", "landscape"] | None = Form(None),
    duration: int | None = Form(None, ge=10, le=120),
    instruction: str = Form("", max_length=1000),
    platforms: list[str] = Form(["douyin"]),
    auto_start: bool = Form(False),
    portrait_style: Literal["auto", "interview", "podcast"] = Form("auto"),
    html_template: str | None = Form(None),
    landscape_template: str | None = Form(None),
    recommended_template: str | None = Form(None),
    workflow_mode: Literal["clip", "auto_edit"] = Form("clip"),
    motion_skin: Literal["kinetic_frameless", "warm_paper_collage", "swiss_editorial"] = Form("kinetic_frameless"),
    brand_outro_enabled: bool = Form(True),
    skip_transcription: bool = Form(False),
    auto_motion_mode: str | None = Form(None),
    subtitle: UploadFile | None = File(None),
    name: str = Form("智能剪辑", max_length=200),
    url: str | None = Form(None),
    browser: Literal["chrome", "edge", "firefox", "safari"] | None = Form(None),
    video: UploadFile | None = File(None),
    replay_source: Literal["obs", "youtube_file", "twitch_file", "kick_file", "discord_file", "other_file"] | None = Form(None),
    channel_replay_id: uuid.UUID | None = Form(None),
    twitch_video_id: str | None = Form(None, pattern=r"^[0-9]{1,20}$"),
    obs_capture_id: str | None = Form(None, max_length=64),
    source_window_start: float | None = Form(None, ge=0),
    source_window_end: float | None = Form(None, gt=0),
    start_sec: float | None = Form(None, ge=0),
    end_sec: float | None = Form(None, gt=0),
    max_clips: int | None = Form(None, ge=1, le=20),
    features: str = Form(""),
    import_operation_id: str | None = Form(None, max_length=128, pattern=r"^[A-Za-z0-9_-]+$"),
    db: Session = Depends(get_db),
):
    eff_window_start = source_window_start if source_window_start is not None else start_sec
    eff_window_end = source_window_end if source_window_end is not None else end_sec
    s = _studio()
    if obs_capture_id:
        if (
            getattr(request.app.state, "mode", None) != "desktop"
            or replay_source != "obs"
            or goal != "auto"
            or video is not None
            or url is not None
            or channel_replay_id is not None
            or twitch_video_id is not None
        ):
            raise HTTPException(422, "invalid_replay_source")
    if channel_replay_id and (
        getattr(request.app.state, "mode", None) != "desktop" or replay_source not in ("youtube_file", "twitch_file")
    ):
        raise HTTPException(422, "invalid_replay_source")
    if twitch_video_id:
        from backend.services import replay_channels as channels
        from backend.services import twitch_replay_media

        if not (
            twitch_replay_media.enabled()
            and channel_replay_id
            and replay_source == "twitch_file"
            and video is None
            and url is None
        ):
            raise HTTPException(422, "invalid_replay_source")
    if replay_source and (not (video or twitch_video_id or obs_capture_id) or goal != "auto"):
        raise HTTPException(422, "invalid_replay_source")
    if replay_source == "obs" and not obs_capture_id:
        raise HTTPException(422, "invalid_replay_source")
    if not twitch_video_id and not obs_capture_id and bool(url) == bool(video):
        raise HTTPException(422, "请提供一个视频链接或文件")
    from backend.services.studio.templates import registry as template_registry
    from backend.services.studio.templates.spec import is_valid_template_slug

    if html_template is not None and not template_registry.is_valid_style(html_template):
        html_template = await asyncio.to_thread(_resolve_or_install_import_template, html_template)
    if landscape_template is not None and not template_registry.is_valid_style(landscape_template):
        landscape_template = await asyncio.to_thread(_resolve_or_install_import_template, landscape_template)
    if (
        recommended_template is not None
        and recommended_template != "classic"
        and not is_valid_template_slug(recommended_template)
    ):
        raise HTTPException(422, f"不支持的推荐风格: {recommended_template}")
    from backend.services.studio import readiness

    s.call(readiness.ensure_analysis_usable)
    try:
        from backend.core.desktop_env_guard import check_heavy_job_disk_space

        src_size = getattr(video, "size", None) if video is not None else None
        check_heavy_job_disk_space((s.store.get_projects_directory(),), source_size_bytes=src_size or None)
    except OSError as exc:
        if _is_disk_full_oserror(exc):
            raise _disk_full_http_error(str(exc.strerror or exc)) from None
        raise
    s.call(readiness.ensure_disk_space_usable)
    if obs_capture_id:
        prefs = _build_import_options(
            source_window_start=eff_window_start,
            source_window_end=eff_window_end,
            max_clips=max_clips,
            goal=goal,
            replay_source="obs",
            language=language,
            aspect=aspect,
            duration=duration,
            instruction=instruction,
            platforms=platforms,
            auto_start=auto_start,
            portrait_style=portrait_style,
            html_template=html_template,
            landscape_template=landscape_template,
            recommended_template=recommended_template,
            workflow_mode=workflow_mode,
            motion_skin=motion_skin,
            branding={"outro_enabled": brand_outro_enabled},
            auto_motion_mode=auto_motion_mode,
        )
        snapshot = None
        if features and len(features) <= 4000:
            try:
                parsed = json.loads(features)
            except json.JSONDecodeError:
                parsed = None
            if isinstance(parsed, dict):
                snapshot = parsed
        from backend.services.obs import worker as obs_worker

        pid, created = await run_in_threadpool(obs_worker.claim_manual_for_home, obs_capture_id, prefs, name.strip())
        if not created:
            return {"project_id": pid, "analysis_run_id": None}
        try:
            run_id = s.call(s.jobs.inspect_project, pid, prefs, None, None, features=snapshot)
        except Exception:
            obs_worker.mark(obs_capture_id, "dispatching", "uncertain")
            raise
        return {"project_id": pid, "analysis_run_id": run_id}
    if url:
        url = url.strip()
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()
        if (
            parsed.scheme != "https"
            or parsed.username
            or parsed.password
            or not any(host == d or host.endswith("." + d) for d in _ALLOWED_URL_DOMAINS)
        ):
            raise HTTPException(422, "仅支持 HTTPS 的 B 站或 YouTube 视频链接")
    ext = Path(video.filename or "").suffix.lower() if video else ".mp4"
    if ext not in s.ALLOWED_VIDEO_EXTENSIONS:
        raise HTTPException(422, "不支持的视频格式")
    first_chunk = await video.read(1024 * 1024) if video else None
    if video and not first_chunk:
        await video.close()
        raise HTTPException(422, "视频文件为空，请重新选择")
    subtitle_bytes = await _read_subtitle_upload(subtitle)
    staged = None
    twitch_source = None
    if twitch_video_id:
        twitch_source = await run_in_threadpool(
            channels.twitch_selected_source,
            db,
            twitch_video_id,
            str(channel_replay_id),
        )
        if twitch_source.get("project_id"):
            return {"project_id": twitch_source["project_id"], "analysis_run_id": None}
        # Validate duration metadata before claiming the archive; download runs asynchronously in Studio worker.
        try:
            twitch_replay_media.duration_seconds(twitch_source.get("duration"))
        except ValueError:
            raise HTTPException(422, "replay_download_failed") from None
        db.rollback()  # Release the read transaction before BEGIN IMMEDIATE claim.
        db.close()  # Return QueuePool connection before long video staging/ffprobe I/O.
    if video:
        # 1.5.7: block before creating a project when local Whisper is required but missing.
        # Visual-first escape hatch (skip_transcription=True) explicitly routes through visual analysis.
        db.close()  # Never hold a pooled DB connection while streaming/probing upload bytes (PYTHON-FASTAPI-DK).
        try:
            staged = await _stage_for_gate(
                video,
                first_chunk,
                ext,
                subtitle_bytes=subtitle_bytes,
                goal=goal,
                analysis_route="visual" if skip_transcription else None,
            )
        except HTTPException:
            await video.close()
            raise
    try:
        prefs = _build_import_options(
            source_window_start=eff_window_start,
            source_window_end=eff_window_end,
            max_clips=max_clips,
            goal=goal,
            replay_source="twitch_archive" if twitch_video_id else replay_source,
            language=language,
            aspect=aspect,
            duration=duration,
            instruction=instruction,
            skip_transcription=skip_transcription,
            auto_motion_mode=auto_motion_mode,
            platforms=platforms,
            auto_start=auto_start,
            portrait_style=portrait_style,
            html_template=html_template,
            landscape_template=landscape_template,
            recommended_template=recommended_template,
            workflow_mode=workflow_mode,
            motion_skin=motion_skin,
            branding={"outro_enabled": brand_outro_enabled},
        )
        from backend.services.studio.models import import_project_data

        data = import_project_data(name.strip() or "智能剪辑", prefs, url=url, browser=browser)
        if prefs.replay_source:
            data.settings["import_source"] = prefs.replay_source
        if twitch_video_id and twitch_source:
            data.settings["twitch_replay"] = {
                "video_id": twitch_video_id,
                "archive_id": str(channel_replay_id),
                "duration": twitch_source.get("duration"),
            }
        if channel_replay_id:
            from backend.services.replay_channels import claim

            project, created = claim(db, replay_source.removesuffix("_file"), str(channel_replay_id), data)
            if not created:
                if staged is not None:
                    staged.unlink(missing_ok=True)
                if video:
                    await video.close()
                return {"project_id": str(project.id), "analysis_run_id": None}
        else:
            if isinstance(import_operation_id, str):
                from backend.services.studio.import_receipts import operation_project_id

                project = s.ProjectService(db).create_project(data, project_id=operation_project_id(import_operation_id))
            else:
                project = s.ProjectService(db).create_project(data)
    except BaseException:
        if staged is not None:
            staged.unlink(missing_ok=True)
        if video:
            await video.close()
        raise
    pid = str(project.id)
    if not channel_replay_id:
        # Project row is already committed by create_project(); release the QueuePool connection
        # before streaming potentially multi-GB video uploads to disk (PYTHON-FASTAPI-DK/DH/DD).
        db.close()
    source_saved = False
    try:
        # mkdir inside the try: a failure here still runs the staging cleanup below.
        raw = s.store.directory(pid) / "raw"
        raw.mkdir(parents=True, exist_ok=True)
        if subtitle_bytes is not None:
            from backend.services.studio.source_resolver import atomic_write_bytes

            atomic_write_bytes(raw / "input.srt", subtitle_bytes)
            if not video:
                # Upload carried an SRT but no local video yet (URL / async Twitch path); still stamp origin.
                from backend.services.studio import pipeline_resume

                pipeline_resume.record_srt_origin(s.store.directory(pid) / "metadata", "attached")
        if video:
            path = raw / ("input" + ext)
            if staged is not None:
                s.shutil.move(str(staged), str(path))
            else:
                with path.open("wb") as target:
                    target.write(first_chunk)
                    while chunk := await video.read(1024 * 1024):
                        target.write(chunk)
            if channel_replay_id:
                project.video_path = str(path)
                db.commit()
            else:
                from backend.models.project import Project

                persisted = db.get(Project, pid)
                if persisted is not None:
                    persisted.video_path = str(path)
                    db.commit()
            db.close()
            source_saved = True
            if subtitle_bytes is not None:
                # P1 #6: user-attached SRT must survive 「从头重做」.
                from backend.services.studio import pipeline_resume

                pipeline_resume.record_srt_origin(
                    s.store.directory(pid) / "metadata",
                    "attached",
                    video=path,
                )
        elif twitch_video_id:
            db.commit()
            db.close()
            source_saved = True
        else:
            db.close()
        snapshot = None
        if features and len(features) <= 4000:
            try:
                parsed = json.loads(features)
            except json.JSONDecodeError:
                parsed = None
            if isinstance(parsed, dict):
                snapshot = parsed
        run_id = s.call(s.jobs.inspect_project, pid, prefs, url, browser, features=snapshot)
    except Exception:
        if channel_replay_id and not source_saved:
            # The archive remains selectable if staging fails before a usable source exists.
            db.rollback()
            s.shutil.rmtree(s.store.directory(pid), ignore_errors=True)
        else:
            from backend.models.project import Project

            persisted = db.get(Project, pid)
            if persisted is not None:
                persisted.status = "failed"
                db.commit()
        raise
    finally:
        if staged is not None:
            staged.unlink(missing_ok=True)  # no-op once moved into the project
        if video:
            await video.close()
    return {"project_id": pid, "analysis_run_id": run_id}
