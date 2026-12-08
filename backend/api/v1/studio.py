"""Unified creative workspace. Legacy projects are adapted, never overwritten."""
import asyncio
import hashlib
import logging
import os
import shutil
import sqlite3
import subprocess
import threading
import json
import uuid
import aiofiles
from pathlib import Path
from typing import Optional, Literal
from urllib.parse import urlparse
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, Query, Request
from fastapi.responses import FileResponse, Response
from starlette.background import BackgroundTask
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.concurrency import run_in_threadpool
from sqlalchemy.orm import Session
from backend.api.v1.gate_errors import gate_refusal
from backend.core.database import get_db
from backend.core.failure_codes import UserFacingError, sentence
from backend.core.quota_precheck import QuotaExhausted
from backend.core.sentry_setup import capture_studio_exception
from backend.models.project import Project
from backend.models.clip import Clip
from backend.services.project_service import ProjectService
from backend.services.cover_brief import Options as CoverOptions
from backend.services.platform_strategy import list_platform_strategies
from backend.services.studio import store, jobs, intelligence, import_queue
from backend.services.studio.import_receipts import idempotent_import
from backend.services.studio.models import Draft, CreateDraft, DuplicateDraft, ExportDraftRequest, RewriteRequest, Preferences, Language, Scene, ImportOptions, ConfirmPlan, AppendPlatformsRequest, PostCopy

router = APIRouter()
logger = logging.getLogger(__name__)
QUEUE_SUBTITLE_MAX_BYTES = 2 * 1024 * 1024


def project_or_404(project_id: str, db: Session):
    call(store.directory, project_id)
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise HTTPException(404, '项目不存在')
    return project


def _require_feature(name: str, message: str) -> None:
    from backend.services.studio.features import flag_enabled, resolve_features
    if not flag_enabled(resolve_features(), name):
        raise HTTPException(503, {'code': 'disabled', 'message': message})

from backend.core.failure_attribution import ModelResponseInvalid  

def call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except QuotaExhausted:
        raise HTTPException(422, {'code': 'insufficient_quota', 'message': sentence('insufficient_quota')}) from None
    except store.ConflictError as error:
        if getattr(error, 'error_code', None):  # a coded refusal (frontend errorText maps the code)
            raise HTTPException(error.status, {'error_code': error.error_code, 'message': str(error)}) from None
        raise HTTPException(409, str(error)) from None
    except FileNotFoundError as error:
        raise HTTPException(404, str(error)) from None
    except ValueError as error:
        from backend.services.studio.readiness import TranscriptionNotReady
        from backend.services.studio.preflight import SourceRejected
        if isinstance(error, (TranscriptionNotReady, SourceRejected)):
            raise gate_refusal(error) from None
        raise HTTPException(422, str(error)) from None

def validate_draft(project_id, draft):
    duration = intelligence._probe(jobs.source(project_id)).get('duration', 0)
    intelligence.validate_scenes(draft.scenes, duration)

async def _stage_for_gate(video, first_chunk, ext, *, subtitle_bytes: bytes | None, route: str = 'studio', goal: str | None = 'auto'):
    """Stage the upload outside any project and run the one preflight on it, in the threadpool.
    Any refusal or failure removes the staged file, so a refused import leaves no project, state or file."""
    staged = await stage_upload(video, first_chunk, ext)
    return await _gate_staged(staged, subtitle_bytes, route, goal)


async def _gate_staged(staged, subtitle_bytes: bytes | None, route, goal):
    from backend.services.studio import preflight
    from backend.api.v1 import transcription_gate
    try:
        subtitle = staged.with_suffix('.srt') if subtitle_bytes is not None else None
        if subtitle is not None:
            subtitle.write_bytes(subtitle_bytes)  # Preflight validates the same bytes later persisted in the project.
        try:
            await transcription_gate.run(preflight.ResolvedInputs(staged, subtitle, entry=route, goal=goal))
        finally:
            if subtitle is not None:
                subtitle.unlink(missing_ok=True)
    except BaseException:
        staged.unlink(missing_ok=True)
        raise
    return staged

@router.get('/title-presets/{style}/thumbnail')
def title_preset_thumbnail(style: Literal['comic', 'neon', 'arena', 'editorial', 'pixel', 'frosted'], v: int = Query(1, ge=1, le=6)):
    from backend.services.studio.title_art import thumbnail
    return Response(call(thumbnail, style, v), media_type='image/png', headers={'Cache-Control':'public, max-age=86400'})

@router.get('/readiness')
def import_readiness(request: Request):
    from backend.core import hardware_profile
    from backend.services.studio import readiness
    return {
        **readiness.report(),
        'batch_import_receipts': True,
        'persistent_batch_import': getattr(request.app.state, 'mode', None) == 'desktop',
        'hardware': hardware_profile.detect(),
    }


class InspectUrlBody(BaseModel):
    model_config = ConfigDict(extra='forbid')
    url: str = Field(min_length=8, max_length=2000)
    browser: Optional[Literal['chrome', 'edge', 'firefox', 'safari']] = None
    analysis_mode: Optional[Literal['auto', 'subtitle', 'visual']] = None


class DurableQueueItemInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    id: str = Field(min_length=1, max_length=128, pattern=r'^[a-z0-9_-]+$')
    name: str = Field(min_length=1, max_length=255)
    extension: str = Field(min_length=2, max_length=10)
    size: Optional[int] = Field(default=None, gt=0)
    duration: Optional[float] = Field(default=None, ge=0)
    source_window: Literal['review', 'first', 'full'] = 'review'


class DurableQueueBatchInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    batch_key: str = Field(min_length=1, max_length=128, pattern=r'^[A-Za-z0-9_-]+$')
    name: str = Field(min_length=1, max_length=200)
    options: ImportOptions
    features: dict[str, object] = Field(default_factory=dict)
    items: list[DurableQueueItemInput] = Field(min_length=1)
    start_immediately: bool = False


class DurableQueuePatch(BaseModel):
    model_config = ConfigDict(extra='forbid')
    source_window: Optional[Literal['review', 'first', 'full']] = None
    name: Optional[str] = Field(default=None, min_length=1, max_length=255)


class DurableQueueControl(BaseModel):
    model_config = ConfigDict(extra='forbid')
    action: Literal['start', 'pause', 'recover']


def _require_desktop_queue(request: Request) -> None:
    if getattr(request.app.state, 'mode', None) != 'desktop':
        raise HTTPException(503, {
            'code': 'durable_queue_desktop_only',
            'message': '持久批量队列仅支持桌面本地模式',
        })


def _queue_call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except import_queue.QueueConflict as error:
        raise HTTPException(409, {'code': error.code, 'message': str(error)}) from None
    except import_queue.QueueInvalid as error:
        raise HTTPException(422, {'code': error.code, 'message': str(error)}) from None
    except import_queue.QueueCorrupt as error:
        raise HTTPException(503, {'code': error.code, 'message': str(error)}) from None
    except import_queue.QueueUnavailable as error:
        raise HTTPException(503, {'code': error.code, 'message': str(error)}) from None
    except (OSError, sqlite3.Error) as error:
        logger.warning("Studio import queue I/O failed (%s)", type(error).__name__)
        raise HTTPException(503, {
            'code': 'queue_io_failed',
            'message': '批量队列无法读写；已有文件已保留',
        }) from None


@router.get('/import-queue')
def get_import_queue(request: Request):
    _require_desktop_queue(request)
    return _queue_call(import_queue.read_queue)


@router.post('/import-queue/batches')
def create_import_queue_batch(body: DurableQueueBatchInput, request: Request):
    _require_desktop_queue(request)
    if body.start_immediately:
        _queue_call(import_queue.ensure_coordinator)
    options = body.options.model_copy(update={'auto_start': True, 'source_window': None})
    return _queue_call(
        import_queue.create_batch,
        batch_key=body.batch_key,
        name=body.name,
        options=options.model_dump(),
        features=body.features,
        items=[item.model_dump() for item in body.items],
        start_immediately=body.start_immediately,
    )


@router.put('/import-queue/items/{item_id}/source')
async def upload_import_queue_source(
    item_id: str,
    request: Request,
    video: UploadFile = File(...),
    subtitle: Optional[UploadFile] = File(None),
):
    _require_desktop_queue(request)
    try:
        item = _queue_call(import_queue.get_item, item_id)
        extension = Path(video.filename or '').suffix.lower()
        if extension != item['extension'] or extension not in ('.mp4', '.mov', '.mkv', '.webm', '.avi', '.m4v', '.flv', '.ts', '.mts', '.m2ts', '.mpg', '.mpeg', '.wmv'):
            raise HTTPException(422, '视频格式与队列条目不一致')
        subtitle_bytes = None
        if subtitle is not None:
            if Path(subtitle.filename or '').suffix.lower() != '.srt':
                raise HTTPException(422, '字幕文件仅支持 SRT')
            declared_subtitle_size = getattr(subtitle, 'size', None)
            if isinstance(declared_subtitle_size, int) and declared_subtitle_size > QUEUE_SUBTITLE_MAX_BYTES:
                raise HTTPException(422, '字幕文件为空或超过 2 MB')
            subtitle_bytes = await subtitle.read(QUEUE_SUBTITLE_MAX_BYTES + 1)
            if not subtitle_bytes or len(subtitle_bytes) > QUEUE_SUBTITLE_MAX_BYTES:
                raise HTTPException(422, '字幕文件为空或超过 2 MB')
        directory = import_queue.item_directory(item_id)
        directory.mkdir(parents=True, exist_ok=True)
        disk = await run_in_threadpool(shutil.disk_usage, directory)
        actual_size = getattr(video, 'size', None)
        expected_size = item.get('expected_size')
        known_size = max(
            int(actual_size) if isinstance(actual_size, int) and actual_size > 0 else 0,
            int(expected_size) if isinstance(expected_size, int) and expected_size > 0 else 0,
        )
        disk_reserve = 2 * 1024 ** 3
        reserve = known_size + disk_reserve
        if disk.free < reserve:
            raise HTTPException(507, {
                'code': 'queue_disk_low',
                'message': '磁盘空间不足，无法安全保存这份队列素材',
            })
        available_for_upload = max(0, disk.free - disk_reserve)
        temporary = directory / f'.upload-{uuid.uuid4().hex}{extension}'
        digest = hashlib.sha256()
        size = 0
        try:
            async with aiofiles.open(temporary, 'wb') as target:
                while chunk := await video.read(1024 * 1024):
                    if size + len(chunk) > available_for_upload:
                        raise HTTPException(507, {
                            'code': 'queue_disk_low',
                            'message': '磁盘空间不足，无法安全保存这份队列素材',
                        })
                    size += len(chunk)
                    digest.update(chunk)
                    await target.write(chunk)
                await target.flush()
                descriptor = await run_in_threadpool(target.fileno)
                await run_in_threadpool(os.fsync, descriptor)
            if not size:
                raise HTTPException(422, '视频文件为空，请重新选择')
            disk_after = await run_in_threadpool(shutil.disk_usage, directory)
            if disk_after.free < disk_reserve:
                raise HTTPException(507, {
                    'code': 'queue_disk_low',
                    'message': '磁盘空间不足，无法安全保存这份队列素材',
                })
            queued = _queue_call(
                import_queue.commit_source,
                item_id,
                temporary,
                extension,
                size,
                digest.hexdigest(),
                subtitle_bytes,
                expected_batch_id=item['batch_id'],
            )
            return {'item': import_queue.public_item(queued)}
        finally:
            temporary.unlink(missing_ok=True)
    finally:
        await video.close()
        if subtitle is not None:
            await subtitle.close()


@router.patch('/import-queue/items/{item_id}')
def patch_import_queue_item(item_id: str, body: DurableQueuePatch, request: Request):
    _require_desktop_queue(request)
    item = _queue_call(
        import_queue.patch_item,
        item_id,
        source_window=body.source_window,
        name=body.name,
    )
    return {'item': import_queue.public_item(item)}


@router.put('/import-queue/items/{item_id}/subtitle')
async def upload_import_queue_subtitle(
    item_id: str,
    request: Request,
    subtitle: UploadFile = File(...),
):
    _require_desktop_queue(request)
    try:
        if Path(subtitle.filename or '').suffix.lower() != '.srt':
            raise HTTPException(422, '字幕文件仅支持 SRT')
        item = _queue_call(import_queue.get_item, item_id)
        payload = await subtitle.read(QUEUE_SUBTITLE_MAX_BYTES + 1)
        if not payload or len(payload) > QUEUE_SUBTITLE_MAX_BYTES:
            raise HTTPException(422, '字幕文件为空或超过 2 MB')
        queued = _queue_call(
            import_queue.commit_subtitle,
            item_id,
            payload,
            expected_batch_id=item['batch_id'],
        )
        return {'item': import_queue.public_item(queued)}
    finally:
        await subtitle.close()


@router.post('/import-queue/control')
def control_import_queue(body: DurableQueueControl, request: Request):
    _require_desktop_queue(request)
    return _queue_call(import_queue.control, body.action, ensure_worker=True)


@router.post('/import-queue/items/{item_id}/retry')
def retry_import_queue_item(item_id: str, request: Request):
    _require_desktop_queue(request)
    item = _queue_call(import_queue.retry_item, item_id)
    return {'item': import_queue.public_item(item)}


@router.delete('/import-queue/items/{item_id}')
def delete_import_queue_item(item_id: str, request: Request):
    _require_desktop_queue(request)
    _queue_call(import_queue.delete_item, item_id)
    return {'deleted': item_id}


@router.delete('/import-queue/terminal')
def clear_import_queue_terminal(request: Request):
    _require_desktop_queue(request)
    return {'deleted': _queue_call(import_queue.clear_terminal)}


# Same-URL inspect shares one threadpool job so rapid paste does not stack workers.
_INSPECT_INFLIGHT: dict[str, asyncio.Task] = {}
_INSPECT_MAP_LOCK = threading.Lock()
INSPECT_WAIT_SEC = 10


def inspect_flight_key(url: str, browser: Optional[str] = None) -> str:
    """Normalize URL + browser for the in-flight map (strip; host lower-cased)."""
    raw = (url or '').strip()
    parsed = urlparse(raw)
    host = (parsed.hostname or '').lower()
    if host:
        netloc = host
        if parsed.port:
            netloc = f'{host}:{parsed.port}'
        # Keep userinfo out (rejected by the handler anyway).
        path = parsed.path or ''
        query = f'?{parsed.query}' if parsed.query else ''
        fragment = f'#{parsed.fragment}' if parsed.fragment else ''
        raw = f'{parsed.scheme.lower()}://{netloc}{path}{query}{fragment}'
    return f'{raw}|{browser or ""}'


def clear_inspect_inflight() -> None:
    """Test helper: drop in-flight map entries."""
    with _INSPECT_MAP_LOCK:
        _INSPECT_INFLIGHT.clear()


async def await_inspect_url(url: str, browser: Optional[str] = None, *, timeout: float = INSPECT_WAIT_SEC):
    """Run jobs.inspect_url once per in-flight key; waiters share the same Task.

    wait_for uses shield so one client's timeout does not cancel the shared
    worker (followers can still receive the result). The worker itself is
    bounded by inspect socket_timeout.
    """
    key = inspect_flight_key(url, browser)
    with _INSPECT_MAP_LOCK:
        task = _INSPECT_INFLIGHT.get(key)
        if task is None or task.done():
            task = asyncio.create_task(
                run_in_threadpool(jobs.inspect_url, url.strip(), browser),
            )
            _INSPECT_INFLIGHT[key] = task

            def _clear(done: asyncio.Future, k: str = key) -> None:
                with _INSPECT_MAP_LOCK:
                    cur = _INSPECT_INFLIGHT.get(k)
                    if cur is done:
                        _INSPECT_INFLIGHT.pop(k, None)

            task.add_done_callback(_clear)
    return await asyncio.wait_for(asyncio.shield(task), timeout=timeout)


@router.post('/inspect-url')
async def inspect_url(body: InspectUrlBody):
    """F4: info-only probe before download. 10 s timeout; cookie/private failures reuse download recovery."""
    from backend.core.failure_codes import user_visible_error
    from backend.pipeline.failures import PipelineFailure
    parsed = urlparse(body.url.strip())
    host = (parsed.hostname or '').lower()
    if parsed.scheme != 'https' or parsed.username or parsed.password or not any(
        host == d or host.endswith('.' + d) for d in ('youtube.com', 'youtu.be', 'bilibili.com', 'b23.tv')
    ):
        raise HTTPException(422, '仅支持 HTTPS 的 B 站或 YouTube 视频链接')
    from backend.services.studio import planning
    mode = body.analysis_mode
    if mode is None:
        mode = planning.preferred_analysis_mode() or 'auto'
    try:
        meta = await await_inspect_url(body.url.strip(), body.browser)
    except asyncio.TimeoutError:
        raise HTTPException(504, '读取视频信息超时，请稍后重试') from None
    except PipelineFailure as error:
        raise HTTPException(
            422,
            {'error_code': error.code or 'source_blocked', 'message': error.user_message()},
        ) from None
    except Exception as error:
        coded = getattr(error, 'error_code', None) or getattr(error, 'code', None)
        message = user_visible_error(error)
        if coded:
            raise HTTPException(422, {'error_code': coded, 'message': message}) from None
        raise HTTPException(422, message or '无法读取视频信息') from None
    route = planning.preview_route(
        meta.get('duration'),
        bool(meta.get('has_manual_subtitle') or meta.get('has_auto_subtitle')),
        meta.get('has_audio'),
        mode,
    )
    return {**meta, **route}



@router.get('/capabilities')
def capabilities():
    return {'visual_analysis': intelligence.ready(), 'visual_model': intelligence.visual_config()[2], 'languages': ['source', 'zh', 'en', 'ja', 'fa']}


@router.get('/platform-strategies')
def platform_strategies():
    """Public output targets for the quick-generation entry point."""
    return {'strategies': list_platform_strategies()}


from backend.services.studio import vision_settings, analysis_preferences

@router.get('/analysis-preferences')
def get_analysis_preferences():
    return call(analysis_preferences.load)

@router.put('/analysis-preferences')
def save_analysis_preferences(body: analysis_preferences.AnalysisPreferences):
    return call(analysis_preferences.save, body)


@router.get('/vision-settings')
def get_vision_settings():
    return vision_settings.public()

@router.put('/vision-settings')
def save_vision_settings(body: vision_settings.VisionSettingsInput):
    return call(vision_settings.save, body)

@router.post('/vision-settings/test')
def test_vision_settings(body: vision_settings.VisionSettingsInput):
    try:
        return vision_settings.test(body)
    except Exception as error:
        capture_studio_exception(error, 'vision_test', analysis_mode='visual')
        raise HTTPException(502, '视觉连接测试失败，请检查接口地址、密钥和模型是否支持图片输入') from None

def _build_import_options(
    *,
    source_window_start: Optional[float],
    source_window_end: Optional[float],
    **kwargs,
) -> ImportOptions:
    """Validate form-assembled ImportOptions and turn schema errors into HTTP 422."""
    try:
        source_window = None
        if source_window_end is not None:
            source_window = {
                'start': float(source_window_start or 0),
                'end': float(source_window_end),
            }
        return ImportOptions(**kwargs, source_window=source_window)
    except (ValidationError, ValueError) as exc:
        if isinstance(exc, ValidationError):
            first = (exc.errors() or [{}])[0]
            msg = str(first.get('msg') or '').strip()
            loc = '.'.join(str(part) for part in (first.get('loc') or ()) if part != '__root__')
            detail = f'导入参数无效（{loc}）：{msg}' if (loc and msg) else (msg or '导入参数无效')
        else:
            detail = str(exc) or '导入参数无效'
        raise HTTPException(422, detail) from None


@router.post('/import')
@idempotent_import
async def import_visual(
    request: Request,
    goal: Literal['auto', 'content', 'highlight', 'promo'] = Form('auto'),
    language: Language = Form('source'),
    aspect: Optional[Literal['original', 'portrait', 'landscape']] = Form(None),
    duration: Optional[int] = Form(None, ge=10, le=120),
    instruction: str = Form('', max_length=1000),
    platforms: list[str] = Form(['douyin']),
    auto_start: bool = Form(False),
    portrait_style: Literal['auto', 'interview', 'podcast'] = Form('auto'),
    html_template: Optional[str] = Form(None),
    recommended_template: Optional[str] = Form(None),
    workflow_mode: Literal['clip', 'auto_edit'] = Form('clip'),
    motion_skin: Literal['kinetic_frameless', 'warm_paper_collage', 'swiss_editorial'] = Form('kinetic_frameless'),
    brand_outro_enabled: bool = Form(True),
    subtitle: Optional[UploadFile] = File(None),
    name: str = Form('智能剪辑', max_length=200),
    url: Optional[str] = Form(None),
    browser: Optional[Literal['chrome', 'edge', 'firefox', 'safari']] = Form(None),
    video: Optional[UploadFile] = File(None),
    replay_source: Optional[Literal['obs', 'youtube_file', 'twitch_file', 'kick_file', 'discord_file', 'other_file']] = Form(None),
    channel_replay_id: Optional[uuid.UUID] = Form(None),
    twitch_video_id: Optional[str] = Form(None, pattern=r'^[0-9]{1,20}$'),
    obs_capture_id: Optional[str] = Form(None, max_length=64),
    source_window_start: Optional[float] = Form(None, ge=0),
    source_window_end: Optional[float] = Form(None, gt=0),
    features: str = Form(''),
    import_operation_id: Optional[str] = Form(None, max_length=128, pattern=r'^[A-Za-z0-9_-]+$'),
    db: Session = Depends(get_db),
):
    if obs_capture_id:
        if (
            getattr(request.app.state, 'mode', None) != 'desktop'
            or replay_source != 'obs'
            or goal != 'auto'
            or video is not None
            or url is not None
            or channel_replay_id is not None
            or twitch_video_id is not None
        ):
            raise HTTPException(422, 'invalid_replay_source')
    if channel_replay_id and (getattr(request.app.state, 'mode', None) != 'desktop' or replay_source not in ('youtube_file', 'twitch_file')):
        raise HTTPException(422, 'invalid_replay_source')
    if twitch_video_id:
        from backend.services import replay_channels as channels, twitch_replay_media
        if not (twitch_replay_media.enabled() and channel_replay_id and replay_source == 'twitch_file'
                and video is None and url is None):
            raise HTTPException(422, 'invalid_replay_source')
    if replay_source and (not (video or twitch_video_id or obs_capture_id) or goal != 'auto'):
        raise HTTPException(422, 'invalid_replay_source')
    if replay_source == 'obs' and not obs_capture_id:
        raise HTTPException(422, 'invalid_replay_source')
    if not twitch_video_id and not obs_capture_id and bool(url) == bool(video):
        raise HTTPException(422, '请提供一个视频链接或文件')
    from backend.services.studio.templates import registry as template_registry
    if html_template is not None and not template_registry.is_valid_style(html_template):
        raise HTTPException(422, f'不支持的剪辑风格: {html_template}')
    if recommended_template is not None and not template_registry.is_valid_style(recommended_template):
        raise HTTPException(422, f'不支持的推荐风格: {recommended_template}')
    from backend.services.studio import readiness
    call(readiness.ensure_analysis_usable)
    if obs_capture_id:
        prefs = _build_import_options(
            source_window_start=source_window_start,
            source_window_end=source_window_end,
            goal=goal, replay_source='obs', language=language, aspect=aspect, duration=duration, instruction=instruction,
            platforms=platforms, auto_start=auto_start, portrait_style=portrait_style, html_template=html_template,
            recommended_template=recommended_template,
            workflow_mode=workflow_mode,
            motion_skin=motion_skin,
            branding={'outro_enabled': brand_outro_enabled},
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
            return {'project_id': pid, 'analysis_run_id': None}
        try:
            run_id = call(jobs.inspect_project, pid, prefs, None, None, features=snapshot)
        except Exception:
            obs_worker.mark(obs_capture_id, 'dispatching', 'uncertain')
            raise
        return {'project_id': pid, 'analysis_run_id': run_id}
    if url:
        url = url.strip()
        parsed = urlparse(url)
        host = (parsed.hostname or '').lower()
        if parsed.scheme != 'https' or parsed.username or parsed.password or not any(host == d or host.endswith('.' + d) for d in ('youtube.com', 'youtu.be', 'bilibili.com', 'b23.tv')):
            raise HTTPException(422, '仅支持 HTTPS 的 B 站或 YouTube 视频链接')
    ext = Path(video.filename or '').suffix.lower() if video else '.mp4'
    if ext not in ('.mp4', '.mov', '.mkv', '.webm', '.avi', '.m4v', '.flv', '.ts', '.mts', '.m2ts', '.mpg', '.mpeg', '.wmv'):
        raise HTTPException(422, '不支持的视频格式')
    first_chunk = await video.read(1024 * 1024) if video else None
    if video and not first_chunk:
        await video.close()
        raise HTTPException(422, '视频文件为空，请重新选择')
    subtitle_bytes = None
    if subtitle:
        try:
            if Path(subtitle.filename or '').suffix.lower() != '.srt':
                raise HTTPException(422, '字幕文件仅支持 SRT')
            subtitle_bytes = await subtitle.read(2 * 1024 * 1024 + 1)
            if not subtitle_bytes or len(subtitle_bytes) > 2 * 1024 * 1024:
                raise HTTPException(422, '字幕文件为空或超过 2 MB')
        finally:
            await subtitle.close()
    staged = None
    twitch_source = None
    if twitch_video_id:
        twitch_source = await run_in_threadpool(channels.twitch_selected_source, db, twitch_video_id, str(channel_replay_id))
        if twitch_source.get('project_id'):
            return {'project_id': twitch_source['project_id'], 'analysis_run_id': None}
        # Validate duration metadata before claiming the archive; download runs asynchronously in Studio worker.
        try:
            twitch_replay_media.duration_seconds(twitch_source.get('duration'))
        except ValueError:
            raise HTTPException(422, 'replay_download_failed') from None
        db.rollback()  # Release the read transaction before BEGIN IMMEDIATE claim.
    if video:
        # 1.5.7: block before creating a project when local Whisper is required but missing.
        try:
            staged = await _stage_for_gate(video, first_chunk, ext, subtitle_bytes=subtitle_bytes, goal=goal)
        except HTTPException:
            await video.close()
            raise
    try:
        prefs = _build_import_options(
            source_window_start=source_window_start,
            source_window_end=source_window_end,
            goal=goal, replay_source='twitch_archive' if twitch_video_id else replay_source, language=language, aspect=aspect, duration=duration, instruction=instruction,
            platforms=platforms, auto_start=auto_start, portrait_style=portrait_style, html_template=html_template,
            recommended_template=recommended_template,
            workflow_mode=workflow_mode,
            motion_skin=motion_skin,
            branding={'outro_enabled': brand_outro_enabled},
        )
        from backend.services.studio.models import import_project_data
        data = import_project_data(name.strip() or '智能剪辑', prefs, url=url, browser=browser)
        if prefs.replay_source:
            data.settings['import_source'] = prefs.replay_source
        if twitch_video_id and twitch_source:
            data.settings['twitch_replay'] = {
                'video_id': twitch_video_id,
                'archive_id': str(channel_replay_id),
                'duration': twitch_source.get('duration'),
            }
        if channel_replay_id:
            from backend.services.replay_channels import claim
            project, created = claim(db, replay_source.removesuffix('_file'), str(channel_replay_id), data)
            if not created:
                if staged is not None:
                    staged.unlink(missing_ok=True)
                if video:
                    await video.close()
                return {'project_id': str(project.id), 'analysis_run_id': None}
        else:
            if isinstance(import_operation_id, str):
                from backend.services.studio.import_receipts import operation_project_id
                project = ProjectService(db).create_project(data, project_id=operation_project_id(import_operation_id))
            else:
                project = ProjectService(db).create_project(data)
    except BaseException:
        if staged is not None:
            staged.unlink(missing_ok=True)
        if video:
            await video.close()
        raise
    pid = str(project.id)
    source_saved = False
    try:
        # mkdir inside the try: a failure here still runs the staging cleanup below.
        raw = store.directory(pid) / 'raw'
        raw.mkdir(parents=True, exist_ok=True)
        if subtitle_bytes is not None:
            (raw / 'input.srt').write_bytes(subtitle_bytes)
            if not video:
                # Upload carried an SRT but no local video yet (URL / async Twitch path); still stamp origin.
                from backend.services.studio import pipeline_resume
                pipeline_resume.record_srt_origin(store.directory(pid) / 'metadata', 'attached')
        if video:
            path = raw / ('input' + ext)
            if staged is not None:
                import shutil
                shutil.move(str(staged), str(path))
            else:
                with path.open('wb') as target:
                    target.write(first_chunk)
                    while chunk := await video.read(1024 * 1024):
                        target.write(chunk)
            project.video_path = str(path)
            db.commit()
            source_saved = True
            if subtitle_bytes is not None:
                # P1 #6: user-attached SRT must survive 「从头重做」.
                from backend.services.studio import pipeline_resume
                pipeline_resume.record_srt_origin(
                    store.directory(pid) / 'metadata', 'attached', video=path,
                )
        elif twitch_video_id:
            db.commit()
            source_saved = True
        snapshot = None
        if features and len(features) <= 4000:
            try:
                parsed = json.loads(features)
            except json.JSONDecodeError:
                parsed = None
            if isinstance(parsed, dict):
                snapshot = parsed
        run_id = call(jobs.inspect_project, pid, prefs, url, browser, features=snapshot)
    except Exception:
        if channel_replay_id and not source_saved:
            # The archive remains selectable if staging fails before a usable source exists.
            db.rollback()
            import shutil
            shutil.rmtree(store.directory(pid), ignore_errors=True)
        else:
            project.status = 'failed'
            db.commit()
        raise
    finally:
        if staged is not None:
            staged.unlink(missing_ok=True)  # no-op once moved into the project
        if video:
            await video.close()
    return {'project_id': pid, 'analysis_run_id': run_id}



async def stage_upload(video: UploadFile, first_chunk: bytes, ext: str) -> Path:
    """Write the upload outside any project so a refused import leaves no project behind."""
    staging = store.get_projects_directory().parent / 'import-staging'
    staging.mkdir(parents=True, exist_ok=True)
    path = staging / (uuid.uuid4().hex + ext)
    try:
        with path.open('wb') as target:
            target.write(first_chunk)
            while chunk := await video.read(1024 * 1024):
                target.write(chunk)
    except BaseException:  # includes client disconnect / cancellation mid-upload
        path.unlink(missing_ok=True)
        raise
    return path


@router.post('/template-recommend')
async def template_recommend(
    url: Optional[str] = Form(None),
    header: Optional[UploadFile] = File(None),
):
    """Recommend an editing style from a link or a file header. No download."""
    if url:
        parsed = urlparse(url)
        host = (parsed.hostname or '').lower()
        if parsed.scheme != 'https' or parsed.username or parsed.password or not any(host == domain or host.endswith('.' + domain) for domain in ('youtube.com', 'youtu.be', 'bilibili.com', 'b23.tv')):
            raise HTTPException(422, '仅支持 HTTPS 的 B 站或 YouTube 视频链接')
    blob = None
    if header is not None:
        try:
            blob = await header.read(1024 * 1024)
        finally:
            await header.close()
    if not url and not blob:
        raise HTTPException(422, '请提供一个视频链接或文件')
    from backend.services.studio.template_recommend import recommend_template
    return recommend_template(url=url, header=blob)


@router.get('/templates')
def list_templates(include_remote: bool = True, locale: str | None = None):
    """Return built-in, user-installed, and cached remote packaging templates."""
    from backend.services.studio.templates import catalog
    if include_remote:
        catalog.trigger_background_sync()
    return catalog.list_template_items(include_remote=include_remote, locale=locale)


@router.post('/templates/sync')
def sync_templates(force: bool = True, locale: str | None = None):
    """Refresh remote template catalog metadata from GitHub Releases / configured URL."""
    from backend.services.studio.templates import catalog
    try:
        catalog.sync_catalog(force=force)
    except catalog.TemplateCatalogError as error:
        raise HTTPException(502, str(error)) from None
    return catalog.list_template_items(include_remote=True, locale=locale)


@router.post('/templates/import')
async def import_template_archive(archive: UploadFile = File(...)):
    """Install a local .zip template pack into the user template directory."""
    from backend.services.studio.templates import catalog
    try:
        blob = await archive.read(catalog.MAX_ARCHIVE_BYTES + 1)
    finally:
        await archive.close()
    if not blob:
        raise HTTPException(422, '请上传有效的模板 ZIP 文件')
    try:
        installed = catalog.install_from_archive(blob, source_url='local-upload')
    except catalog.TemplateCatalogError as error:
        raise HTTPException(422, str(error)) from None
    return {'installed': installed.spec.id, 'version': installed.spec.effective_meta().package_version, **catalog.list_template_items(include_remote=True)}


@router.get('/templates/clone/readiness')
def template_clone_readiness():
    """Report whether the configured AI model supports vision frame analysis for style cloning."""
    from backend.services.studio.templates import cloner
    return cloner.vision_readiness()


@router.post('/templates/clone')
async def start_template_clone(
    reference_url: str = Form(default=''),
    prompt_hint: str = Form(default=''),
    depth_mode: str = Form(default='auto'),
    file: UploadFile | None = File(default=None),
    preview_file: UploadFile | None = File(default=None),
):
    """Start an async in-app AI style cloning job from a reference URL, local video, or prompt."""
    from backend.services.studio.templates import cloner
    mode = depth_mode if depth_mode in ('auto', 'on', 'off') else 'auto'
    ref_path = None
    prev_path = None
    if file is not None:
        raw = await file.read(52 * 1024 * 1024)
        await file.close()
        if raw:
            tmp_dir = cloner.clone_jobs_root() / f'_upload_{uuid.uuid4().hex[:8]}'
            tmp_dir.mkdir(parents=True, exist_ok=True)
            ref_path = tmp_dir / 'upload.mp4'
            ref_path.write_bytes(raw)
    if preview_file is not None:
        praw = await preview_file.read(52 * 1024 * 1024)
        await preview_file.close()
        if praw:
            pdir = cloner.clone_jobs_root() / f'_preview_{uuid.uuid4().hex[:8]}'
            pdir.mkdir(parents=True, exist_ok=True)
            prev_path = pdir / 'preview_src.mp4'
            prev_path.write_bytes(praw)
    if not reference_url.strip() and ref_path is None and not prompt_hint.strip():
        raise HTTPException(422, '请粘贴参考视频链接、上传本地视频或输入风格描述')
    try:
        return cloner.start_clone_job(
            reference_url=reference_url.strip(),
            reference_file=ref_path,
            preview_file=prev_path,
            prompt_hint=prompt_hint.strip(),
            depth_mode=mode,  # type: ignore[arg-type]
        )
    except UserFacingError as error:
        raise HTTPException(422, str(error)) from None


@router.get('/templates/clone/{job_id}')
def get_template_clone_status(job_id: str):
    """Poll status, extracted frames, blueprint, and 3s preview URLs for a style clone job."""
    from backend.services.studio.templates import cloner
    try:
        return cloner.get_clone_job(job_id)
    except UserFacingError as error:
        raise HTTPException(404, str(error)) from None


class TemplateCloneRefineRequest(BaseModel):
    variable_overrides: dict | None = None
    instruction: str = ''


@router.post('/templates/clone/{job_id}/refine')
def refine_template_clone(job_id: str, body: TemplateCloneRefineRequest):
    """Apply instant variable overrides or a 1-line natural-language tweak and refresh 3s preview."""
    from backend.services.studio.templates import cloner
    try:
        return cloner.refine_clone_job(
            job_id,
            variable_overrides=body.variable_overrides,
            instruction=body.instruction,
        )
    except UserFacingError as error:
        raise HTTPException(422, str(error)) from None


@router.post('/templates/clone/{job_id}/revert')
def revert_template_clone(job_id: str):
    """Undo the last refinement revision on an active style clone job."""
    from backend.services.studio.templates import cloner
    try:
        return cloner.revert_clone_job(job_id)
    except UserFacingError as error:
        raise HTTPException(422, str(error)) from None


class TemplateCloneSaveRequest(BaseModel):
    name_zh: str | None = None
    name_en: str | None = None


@router.post('/templates/clone/{job_id}/save')
def save_template_clone(job_id: str, body: TemplateCloneSaveRequest):
    """Persist the cloned template into user_templates and return the refreshed catalog."""
    from backend.services.studio.templates import catalog, cloner
    try:
        saved = cloner.save_clone_job(job_id, name_zh=body.name_zh, name_en=body.name_en)
    except UserFacingError as error:
        raise HTTPException(422, str(error)) from None
    return {**saved, **catalog.list_template_items(include_remote=True)}


@router.get('/templates/clone/{job_id}/assets/{rel_path:path}')
def template_clone_asset(job_id: str, rel_path: str):
    """Serve temporary keyframes or 3s preview video for an active clone job."""
    from backend.services.studio.templates import cloner
    try:
        asset = cloner.resolve_clone_asset(job_id, rel_path)
    except UserFacingError:
        raise HTTPException(404, '预览文件不存在') from None
    media_type = {
        '.jpg': 'image/jpeg',
        '.jpeg': 'image/jpeg',
        '.webp': 'image/webp',
        '.mp4': 'video/mp4',
        '.webm': 'video/webm',
    }.get(asset.suffix.lower(), 'application/octet-stream')
    return FileResponse(asset, media_type=media_type)


@router.get('/templates/{template_id}/export')
def export_template(template_id: str):
    """Export an installed template as a shareable .zip package."""
    from fastapi.responses import Response
    from backend.services.studio.templates import cloner
    try:
        filename, payload = cloner.export_template_zip(template_id)
    except UserFacingError as error:
        raise HTTPException(404, str(error)) from None
    return Response(
        content=payload,
        media_type='application/zip',
        headers={'Content-Disposition': f'attachment; filename="{filename}"'},
    )


class TemplateVarsUpdateRequest(BaseModel):
    vars: dict = Field(default_factory=dict)


@router.put('/templates/{template_id}/vars')
def update_template_vars(template_id: str, body: TemplateVarsUpdateRequest):
    """Save per-template brand variable overrides (accent_color, font_scale, depth_enabled, etc.)."""
    from backend.services.studio.templates import registry, user_vars
    loaded = registry.get_loaded(template_id)
    if loaded is None:
        raise HTTPException(404, f'未找到模板: {template_id}')
    merged = user_vars.write_user_vars(loaded.spec, body.vars)
    return {'template_id': template_id, 'vars': merged}


@router.post('/templates/{template_id}/install')
def install_template(template_id: str):
    """Download, verify SHA-256 + security contract, and hot-install a remote template."""
    from backend.services.studio.templates import catalog
    try:
        installed = catalog.install_remote_template(template_id)
    except catalog.TemplateCatalogError as error:
        raise HTTPException(422, str(error)) from None
    return {'installed': installed.spec.id, 'version': installed.spec.effective_meta().package_version, **catalog.list_template_items(include_remote=True)}


@router.delete('/templates/{template_id}')
def uninstall_template(template_id: str):
    """Remove a user-installed template (built-in templates cannot be removed)."""
    from backend.services.studio.templates import catalog
    try:
        catalog.uninstall_template(template_id)
    except catalog.TemplateCatalogError as error:
        raise HTTPException(404, str(error)) from None
    return {'removed': template_id, **catalog.list_template_items(include_remote=True)}


@router.get('/templates/{template_id}/assets/{filename}')
def template_preview_asset(template_id: str, filename: str):
    """Serve local preview poster/video for a built-in or user-installed template."""
    from backend.services.studio.templates import catalog
    asset = catalog.resolve_preview_asset(template_id, filename)
    if asset is None:
        raise HTTPException(404, '模板预览资源不存在')
    media_type = {
        'poster.webp': 'image/webp',
        'preview.mp4': 'video/mp4',
        'preview.webm': 'video/webm',
    }.get(filename, 'application/octet-stream')
    return FileResponse(asset, media_type=media_type)


@router.get('/{project_id}')
def workspace(project_id: str, db: Session = Depends(get_db)):
    project = project_or_404(project_id, db)
    from backend.services.studio import attempts
    from backend.services.studio import pipeline_resume, publishing
    data = attempts.public_workspace(call(store.recover, project_id))
    resume_point = pipeline_resume.resume_point_for_project(project_id)
    config = project.processing_config or {}
    origin = 'obs' if config.get('import_source') == 'obs' else 'sample' if config.get('example') else 'user'
    return {**data, 'resume_point': resume_point, 'material_origin': origin, 'import_source': config.get('import_source'), 'example_version': config.get('example_version'), 'jobs': publishing.public_jobs(project_id, data['jobs'])}

@router.get('/{project_id}/source-preview')
def source_preview_status(project_id: str, db: Session = Depends(get_db)):
    project_or_404(project_id, db)
    from backend.services.studio import preview
    return call(preview.status, project_id)

@router.post('/{project_id}/source-preview')
def prepare_source_preview(project_id: str, automatic: bool = False, db: Session = Depends(get_db)):
    project_or_404(project_id, db)
    from backend.services.studio import preview
    return call(preview.start, project_id, automatic=automatic)

@router.get('/{project_id}/source-preview/video')
def source_preview_video(project_id: str, db: Session = Depends(get_db)):
    project_or_404(project_id, db)
    from backend.services.studio import preview
    return FileResponse(call(preview.ready_file, project_id), media_type='video/mp4')

@router.get('/{project_id}/source')
def source_video(project_id: str, db: Session = Depends(get_db)):
    project_or_404(project_id, db)
    path = call(jobs.source, project_id)
    return FileResponse(path)

@router.get('/{project_id}/frame')
def source_frame(project_id: str, t: float = Query(0.0, ge=0.0), db: Session = Depends(get_db)):
    from backend.services.studio.thumbnails import source_frame_at
    project_or_404(project_id, db)
    data = call(source_frame_at, project_id, t)
    return Response(data, media_type='image/jpeg', headers={'Cache-Control': 'private, max-age=3600'})

@router.get('/{project_id}/drafts/{draft_id}/thumbnail')
def draft_thumbnail(project_id: str, draft_id: str, revision: int = Query(..., ge=1),
                    job_id: Optional[str] = Query(None, pattern=r'^[a-f0-9]{32}$'), db: Session = Depends(get_db)):
    from backend.services.studio.thumbnails import draft_frame
    project_or_404(project_id, db)
    data = call(draft_frame, project_id, draft_id, revision, job_id)
    # Server memory cache is keyed by actual source stats. Revalidate on navigation.
    return Response(data, media_type='image/jpeg', headers={'Cache-Control': 'private, no-cache'})

@router.post('/{project_id}/title-preview')
def title_preview(project_id: str, body: Draft, db: Session = Depends(get_db), layer: Literal['artwork', 'backdrop'] = 'artwork'):
    from backend.services.studio import title_art
    project_or_404(project_id, db)
    info = call(intelligence._probe, call(jobs.source, project_id))
    w,h = {'portrait':(1080,1920),'landscape':(1920,1080)}.get(body.aspect, (info.get('width'),info.get('height')))
    if not w or not h:
        raise HTTPException(422,'无法读取原视频尺寸')
    # Use the same output resolution/font metrics as export; no LLM call or draft mutation.
    w,h = int(w)//2*2, int(h)//2*2
    if layer == 'backdrop':
        from backend.services.studio.title_materials import backdrop_png
        data = call(backdrop_png, body.hook, body.title_style, w, h, **title_art.options_for(body))
    else:
        data = call(title_art.png_bytes, body.hook, body.title_style, w, h, **title_art.options_for(body))
    return Response(data, media_type='image/png', headers={'Cache-Control':'no-store'})

@router.get('/{project_id}/candidates')
def candidates(project_id: str, db: Session = Depends(get_db)):
    """Only offer ranges from this project's actual source video."""
    project_or_404(project_id, db)
    info = call(intelligence._probe, call(jobs.source, project_id))
    duration = info.get('duration', 0)
    rows = []
    skipped = 0
    raw_events = call(store.read, project_id)['events']
    raw_clips = db.query(Clip).filter(Clip.project_id == project_id).order_by(Clip.start_time).all()
    sources = [('visual', e) for e in raw_events]
    sources.extend(('legacy', {'id': str(c.id), 'label': c.title[:120], 'start': c.start_time,
                              'end': c.end_time, 'evidence': (c.recommendation_reason or '')[:1000]}) for c in raw_clips)
    for kind, raw in sources:
        try:
            scene = Scene.model_validate(raw)
            intelligence.validate_scenes([scene], duration)
        except ValueError:
            skipped += 1
            continue
        rows.append({**scene.model_dump(), 'id': f'{kind}-{scene.id}', 'kind': kind})
    return {'duration': duration, 'candidates': rows,
            'warnings': [f'{skipped} 个片段时间无效，已从候选中排除'] if skipped else []}

@router.post('/{project_id}/analyze')
def analyze_again(project_id: str, db: Session = Depends(get_db)):
    project = project_or_404(project_id, db)
    config = project.processing_config or {}
    # Legacy visual projects must enter the same screening/confirmation boundary.
    # A stored creative goal describes output, not permission for a new paid scan.
    prefs = ImportOptions.model_validate(config['smart_import']) if 'smart_import' in config else ImportOptions.model_validate(Preferences.model_validate(config.get('creative', {})).model_dump())
    url = None
    try:
        jobs.source(project_id)
    except FileNotFoundError:
        url = (project.project_metadata or {}).get('source_url')
        if not url:
            raise HTTPException(404, '原素材不存在，请重新导入')
    if not url:
        from backend.services.studio import preflight
        video = jobs.source(project_id)
        call(preflight.check, preflight.ResolvedInputs(video, video.parent / 'input.srt', entry='studio', goal=prefs.goal))
    run_id = call(jobs.inspect_project, project_id, prefs, url, (project.processing_config or {}).get('creative_browser'))
    return {'ok': True, 'analysis_run_id': run_id}

class RetryCommand(BaseModel):
    """The one retry command (#419): the backend validates the parent and creates the attempt."""
    model_config = ConfigDict(extra='forbid')
    scope: Literal['analysis', 'variant', 'project', 'failed_variants']
    variant_id: Optional[str] = Field(default=None, min_length=1, max_length=100)
    parent_attempt_id: Optional[str] = Field(default=None, pattern=r'^t-[a-z0-9-]{10,100}$')
    idempotency_key: str = Field(min_length=8, max_length=100, pattern=r'^[A-Za-z0-9_.:-]+$')
    fresh: bool = False  # 「从头重做」clears pipeline cache before resume


@router.post('/{project_id}/retry')
def retry_command(project_id: str, body: RetryCommand, db: Session = Depends(get_db)):
    """Returns the attempt receipt. Same idempotency_key -> same receipt, dispatched once."""
    from backend.services.studio import attempts
    project = project_or_404(project_id, db)
    retry = {'parent_attempt_id': body.parent_attempt_id, 'key': body.idempotency_key, 'fresh': bool(body.fresh), 'scope': body.scope}
    if body.scope == 'variant':
        if not body.variant_id:
            raise HTTPException(422, '缺少成片版本')
        variant = call(jobs.retry_variant, project_id, body.variant_id, retry)
        receipt = attempts.by_key(call(store.read, project_id), body.idempotency_key) or attempts.current(call(store.read, project_id))
        return {'attempt': attempts.public(receipt) if receipt else None, 'variant': variant}
    if body.scope == 'failed_variants':
        run_id, variants = call(jobs.retry_failed_variants, project_id, retry)
        receipt = attempts.by_key(call(store.read, project_id), body.idempotency_key) or attempts.current(call(store.read, project_id))
        return {'ok': True, 'analysis_run_id': run_id, 'attempt': attempts.public(receipt) if receipt else None, 'variants': variants}
    config = project.processing_config or {}
    prefs = ImportOptions.model_validate(config['smart_import']) if 'smart_import' in config else ImportOptions.model_validate(Preferences.model_validate(config.get('creative', {})).model_dump())
    url = None
    video = None
    try:
        video = jobs.source(project_id)
    except FileNotFoundError:
        url = (project.project_metadata or {}).get('source_url')
        if not url:
            raise HTTPException(404, '原素材不存在，请重新导入')
    if url is None and not body.fresh:
        recovered = call(store.recover, project_id)
        if jobs.resumable_failed_variants(recovered):
            run_id, variants = call(jobs.retry_failed_variants, project_id, retry)
            receipt = attempts.by_key(call(store.read, project_id), body.idempotency_key) or attempts.current(call(store.read, project_id))
            return {'ok': True, 'analysis_run_id': run_id, 'attempt': attempts.public(receipt) if receipt else None, 'variants': variants}
    if url is None:
        recovered = call(store.recover, project_id)
        confirmed_visual = (not prefs.auto_start and (recovered.get('plan') or {}).get('confirmed_analysis') == 'visual')
        if not confirmed_visual and not attempts.by_key(recovered, body.idempotency_key):
            from backend.services.studio import preflight
            video = jobs.source(project_id)
            call(preflight.check, preflight.ResolvedInputs(video, video.parent / 'input.srt', entry='studio', goal=prefs.goal))
    run_id = call(jobs.inspect_project, project_id, prefs, url, config.get('creative_browser'), retry=retry)
    receipt = attempts.by_key(call(store.read, project_id), body.idempotency_key)
    return {'ok': True, 'analysis_run_id': run_id, 'attempt': attempts.public(receipt) if receipt else None}


@router.put('/{project_id}/plan')
def correct_plan(project_id: str, body: ImportOptions, db: Session = Depends(get_db)):
    project = project_or_404(project_id, db)
    # Keep the check, requested preferences and job reservation atomic with other submissions.
    with store.lock:
        if (store.recover(project_id).get('analysis') or {}).get('status') == 'running':
            raise HTTPException(409, '当前分析尚未结束，完成后可修改方案；已有草稿会保留')
        url = None
        try:
            jobs.source(project_id)
        except FileNotFoundError:
            url = (project.project_metadata or {}).get('source_url')
            if not url:
                raise HTTPException(404, '原素材不存在，请重新导入')
        if not url:
            from backend.services.studio import preflight
            video = jobs.source(project_id)
            call(preflight.check, preflight.ResolvedInputs(video, video.parent / 'input.srt', entry='studio', goal=body.goal))
        previous_config = dict(project.processing_config or {})
        saved = previous_config.get('smart_import') or {}
        retained = {}
        if 'html_template' not in body.model_fields_set:
            # Editing another preference must keep the previous template. Explicit null clears it.
            for key in ('html_template', 'recommended_template'):
                if key not in body.model_fields_set and saved.get(key):
                    retained[key] = saved[key]
        if 'replay_source' not in body.model_fields_set and saved.get('replay_source'):
            retained['replay_source'] = saved['replay_source']
        if retained:
            body = ImportOptions.model_validate({**body.model_dump(), **retained})
        project.processing_config = {**previous_config, 'smart_import': body.model_dump()}
        db.commit()
        try:
            run_id = call(jobs.inspect_project, project_id, body, url, previous_config.get('creative_browser'))
        except Exception:
            # A rejected submission must not persist preferences for a plan
            # that was never produced. inspect_project restores the JSON state.
            project.processing_config = previous_config
            db.commit()
            raise
    return {'ok': True, 'analysis_run_id': run_id}

@router.post('/{project_id}/start')
def confirm_and_start(project_id: str, body: ConfirmPlan, db: Session = Depends(get_db)):
    project_or_404(project_id, db)
    run_id = call(jobs.confirm_project, project_id, body)
    return {'ok': True, 'analysis_run_id': run_id}

class EtaReport(BaseModel):
    """First ETA from the desktop progress bar (minutes)."""
    model_config = ConfigDict(extra='forbid')
    eta_initial_min: float = Field(gt=0, le=24 * 60)


@router.put('/{project_id}/eta')
def report_eta(project_id: str, body: EtaReport, db: Session = Depends(get_db)):
    """Persist eta_initial_min onto the open generation so the finished event can carry it."""
    project_or_404(project_id, db)
    minutes = round(float(body.eta_initial_min), 2)
    with store.lock:
        data = call(store.recover, project_id)
        generation = data.get('generation') if isinstance(data.get('generation'), dict) else None
        analysis = data.get('analysis') if isinstance(data.get('analysis'), dict) else None
        running = (generation and generation.get('status') in ('screening', 'production', 'rendering', 'awaiting_confirmation')) \
            or (analysis and analysis.get('status') == 'running')
        if not running or generation is None:
            return {'ok': False, 'reason': 'not_running'}
        if isinstance(generation.get('eta_initial_min'), (int, float)) and not isinstance(generation.get('eta_initial_min'), bool) and generation.get('eta_initial_min') > 0:
            return {'ok': True, 'eta_initial_min': generation['eta_initial_min'], 'kept': True}
        generation['eta_initial_min'] = minutes
        call(store.write, project_id, data)
    return {'ok': True, 'eta_initial_min': minutes, 'kept': False}

@router.post('/{project_id}/platforms')
def append_platforms(project_id: str, body: AppendPlatformsRequest, db: Session = Depends(get_db)):
    project_or_404(project_id, db)
    return call(jobs.append_platform_variants, project_id, body.platforms, body.branding.model_dump())  # 1.5.7: always refused, no attempt


def _variant_job(project_id: str, variant_id: str):
    state = call(store.read, project_id)
    variant = next((item for item in state.get('output_variants', []) if item['id'] == variant_id), None)
    if not variant:
        raise HTTPException(404, '成片版本不存在')
    job = next((j for j in state['jobs'] if j['job_id'] == variant.get('render_job_id')), None)
    if not job or job['status'] != 'completed':
        raise HTTPException(409, '成片尚未生成')
    return variant, job


@router.get('/{project_id}/output-variants/{variant_id}/cover')
def output_variant_cover(project_id: str, variant_id: str, db: Session = Depends(get_db)):
    from backend.services.studio import publish_kit
    project_or_404(project_id, db)
    variant, job = _variant_job(project_id, variant_id)
    path, _ = publish_kit.cover_file(project_id, job['job_id'], variant['strategy_id'],variant_id)
    if path is None:
        raise HTTPException(404, '封面尚未生成')
    return FileResponse(path, media_type='image/jpeg', filename=f"{job['job_id']}-cover.jpg",
                        content_disposition_type='inline', headers={'Cache-Control': 'no-store'})


@router.post('/{project_id}/output-variants/{variant_id}/cover/ai')
def redesign_output_variant_cover(project_id: str, variant_id: str, db: Session = Depends(get_db)):
    from backend.services import cover
    project_or_404(project_id, db)
    _variant_job(project_id, variant_id)
    cfg = cover.load_config()
    if not (cfg.enabled and cfg.configured):
        raise HTTPException(409, '请先在设置里开启 AI 封面并选择图像模型')
    job = call(jobs.request_ai_cover, project_id, variant_id)
    if job is None:
        raise HTTPException(409, '请先检查 AI 封面设置')
    return job


class CoverRedesignBody(BaseModel):
    title: str | None = None
    design: CoverOptions | None = None
    allow_reference_once: bool = False


@router.get('/{project_id}/output-variants/{variant_id}/cover/design')
def get_variant_cover_design(project_id: str, variant_id: str, db: Session = Depends(get_db)):
    from backend.services.studio import publish_kit

    project_or_404(project_id, db)
    variant, job = _variant_job(project_id, variant_id)
    meta = publish_kit._metadata(
        publish_kit.cd_meta_path(project_id, job["job_id"], variant["strategy_id"], variant_id)
    )
    brief = meta.get("brief") or {}
    return dict(
        frame_locked=brief.get("source", {}).get("allow_alternate_frame") is False,
        options=meta.get("options"),
        headline=brief.get("copy", {}).get("exact_text"),
        candidate_times=[c["time"] for c in brief.get("source", {}).get("candidates", [])],
        warning=meta.get("fallback_reason"),
    )


@router.post('/{project_id}/output-variants/{variant_id}/cover/regenerate')
def regenerate_output_variant_cover(
    project_id: str, variant_id: str, body: CoverRedesignBody | None = None, db: Session = Depends(get_db)
):
    project_or_404(project_id, db)
    _, job = _variant_job(project_id, variant_id)
    task = call(
        jobs.request_ai_cover,
        project_id,
        variant_id,
        job["job_id"],
        allow_local=True,
        options=body.design if body else None,
        title=body.title if body else None,
        allow_reference_once=bool(body.allow_reference_once) if body else False,
    )
    if task is None:
        raise HTTPException(409, "成片版本已更新，请刷新重试")
    return task


@router.get('/{project_id}/output-variants/{variant_id}/cover/ai')
def output_variant_cover_job(project_id: str, variant_id: str, db: Session = Depends(get_db)):
    project_or_404(project_id, db)
    _variant_job(project_id, variant_id)
    return call(jobs.ai_cover_status, project_id, variant_id)


@router.put('/{project_id}/output-variants/{variant_id}/post')
def update_output_variant_post(project_id: str, variant_id: str, body: PostCopy, db: Session = Depends(get_db)):
    project_or_404(project_id, db)
    return call(jobs.update_post, project_id, variant_id, body)


@router.put('/{project_id}/jobs/{job_id}/post')
def update_export_post(project_id: str, job_id: str, body: PostCopy, db: Session = Depends(get_db)):
    from backend.services.studio import publishing
    project_or_404(project_id, db)
    return call(publishing.save_export_post, project_id, job_id, body)


@router.get('/{project_id}/jobs/{job_id}/kit')
def export_job_kit(project_id: str, job_id: str, db: Session = Depends(get_db)):
    from backend.services.studio import publishing
    project_or_404(project_id, db)
    job = call(publishing.completed_job, call(store.read, project_id), job_id)
    cover = publishing.export_cover_file(project_id, job)
    return _kit_response(project_id, job, cover if cover.is_file() else None, publishing.export_post(job),
                         'Studio', english=(job.get('snapshot') or {}).get('language') == 'en')


@router.get('/{project_id}/output-variants/{variant_id}/kit')
def output_variant_kit(project_id: str, variant_id: str, db: Session = Depends(get_db)):
    from backend.services.platform_strategy import platform_strategy
    from backend.services.studio import publish_kit
    project_or_404(project_id, db)
    variant, job = _variant_job(project_id, variant_id)
    cover, _ = publish_kit.cover_file(project_id, job['job_id'], variant['strategy_id'],variant_id)
    post = variant.get('post') or {'title': (job.get('result') or {}).get('title', '')}
    strategy = platform_strategy(variant['strategy_id'])
    return _kit_response(project_id, job, cover, post, strategy.label, english=strategy.audience_language == 'en')


def _kit_response(project_id, job, cover, post, label, *, english):
    from urllib.parse import quote
    from backend.services.studio import publish_kit
    video = store.directory(project_id) / 'output' / 'studio' / f"{job['job_id']}.mp4"
    if not video.is_file():
        raise HTTPException(404, '成片文件已移除')
    path, name = publish_kit.kit_file(video, cover, post, label, english=english)
    return FileResponse(path, media_type='application/zip', headers={'Content-Disposition': f"attachment; filename*=UTF-8''{quote(name)}"},
                        background=BackgroundTask(path.unlink, missing_ok=True))


@router.post('/{project_id}/output-variants/{variant_id}/produce')
def produce_output_variant(project_id: str, variant_id: str, db: Session = Depends(get_db)):
    project_or_404(project_id, db)
    return call(jobs.produce_variant, project_id, variant_id)


@router.post('/{project_id}/output-variants/{variant_id}/retry')
def retry_output_variant(project_id: str, variant_id: str, db: Session = Depends(get_db)):
    project_or_404(project_id, db)
    return call(jobs.retry_variant, project_id, variant_id)


@router.post('/{project_id}/drafts')
def create_draft(project_id: str, body: CreateDraft, db: Session = Depends(get_db)):
    project_or_404(project_id, db)
    clips = db.query(Clip).filter(Clip.project_id == project_id, Clip.id.in_(body.clip_ids)).all()
    by_id = {str(c.id): c for c in clips}
    if any(cid not in by_id for cid in body.clip_ids):
        raise HTTPException(404, '所选片段不属于当前项目')
    scenes = [Scene(id=uuid.uuid4().hex, label=by_id[cid].title, start=by_id[cid].start_time, end=by_id[cid].end_time) for cid in body.clip_ids]
    project = project_or_404(project_id, db)
    prefs = (project.processing_config or {}).get('creative', {})
    aspect = prefs.get('aspect') or 'original'
    draft = Draft(
        id=uuid.uuid4().hex, title=body.title, scenes=scenes, origin='legacy',
        language=prefs.get('language', 'source'), aspect=aspect,
        layout='blur' if aspect == 'portrait' else 'fit',
    )
    call(validate_draft, project_id, draft)
    store.directory(project_id).mkdir(parents=True, exist_ok=True)
    import hashlib
    import json
    source_key = hashlib.sha256(json.dumps(body.clip_ids).encode()).hexdigest()
    return call(store.open_legacy_editor, project_id, draft, source_key, reuse_existing=body.reuse_existing)

@router.post('/{project_id}/events/{event_id}/draft')
def event_draft(project_id: str, event_id: str, db: Session = Depends(get_db)):
    project = project_or_404(project_id, db)
    prefs = Preferences.model_validate((project.processing_config or {}).get('creative', {}))
    event = next((e for e in store.read(project_id)['events'] if e['id'] == event_id), None)
    if not event:
        raise HTTPException(404, '片段不存在')
    draft = Draft(id=uuid.uuid4().hex, title=event['label'], scenes=[Scene.model_validate(event)], aspect=prefs.aspect, layout='crop' if prefs.aspect == 'portrait' else 'fit', language=prefs.language, subtitles=False, origin='visual-highlight')
    call(validate_draft, project_id, draft)
    return call(store.save_draft, project_id, draft, create=True)

@router.put('/{project_id}/drafts/{draft_id}')
def save(project_id: str, draft_id: str, body: Draft, db: Session = Depends(get_db)):
    project_or_404(project_id, db)
    if draft_id != body.id:
        raise HTTPException(422, '草稿 ID 不匹配')
    call(validate_draft, project_id, body)
    return call(store.save_draft, project_id, body)

@router.post('/{project_id}/drafts/{draft_id}/duplicate')
def duplicate(project_id: str, draft_id: str, body: DuplicateDraft, db: Session = Depends(get_db)):
    project = project_or_404(project_id, db)
    if draft_id != body.draft.id:
        raise HTTPException(422, '来源草稿 ID 不匹配')
    call(validate_draft, project_id, body.draft)
    result = call(store.duplicate_draft, project_id, body)
    project.processing_config = {**(project.processing_config or {}), 'studio_draft_count': len(store.read(project_id)['drafts'])}
    db.commit()
    return result

@router.post('/{project_id}/rewrite')
def rewrite(project_id: str, body: RewriteRequest, db: Session = Depends(get_db)):
    project_or_404(project_id, db)
    if not any(d['id'] == body.draft.id for d in store.read(project_id)['drafts']):
        raise HTTPException(404, '草稿不存在')
    try:
        result = intelligence.text_json('你是剪辑文案编辑。按用户要求优化 title 和 hook，保持事实；依据仅限原文与镜头证据。不能声称已修改镜头、声音或视频，也不能承诺投放效果。返回 {"title":"...","hook":"..."}。', {'instruction': body.instruction, 'language': body.draft.language, 'title': body.draft.title, 'hook': body.draft.hook, 'scenes': [s.model_dump() for s in body.draft.scenes]})
        # (11:09): the model's own reply failed our checks -> MODEL / invalid_response, no raw text.
        # only the reply's own shape is judged (not a dict, a missing key, a field the schema
        # rejects); a TypeError from our own code is not caught here and stays local/unexpected.
        if not isinstance(result, dict):
            raise ModelResponseInvalid('模型返回的改写文案格式无效，请重试')
        try:
            candidate = Draft.model_validate({**body.draft.model_dump(), 'title': result['title'], 'hook': result['hook']})
        except (KeyError, ValueError):  # pydantic's ValidationError is a ValueError
            raise ModelResponseInvalid('模型返回的改写文案格式无效，请重试') from None
    except Exception as error:
        capture_studio_exception(error, 'rewrite')
        raise HTTPException(502, '生成文案失败，请检查模型设置后重试；原稿未改动') from None
    return candidate

@router.post('/{project_id}/hook-variants')
def hook_variants(project_id: str, body: Draft, db: Session = Depends(get_db)):
    """Generate 3 orthogonal opening hook headlines + grounded highlight lead-in candidates. Pure analysis."""
    _require_feature('studio_hook_studio_v1', '开场实验室暂未开启')
    from backend.pipeline.quality import to_seconds
    from backend.services.publish_export import _load_srt_entries
    from backend.services.studio import hooks

    project_or_404(project_id, db)
    state = store.read(project_id)
    if not any(d['id'] == body.id for d in state.get('drafts', [])):
        raise HTTPException(404, '草稿不存在')

    cues: list[tuple[float, float, str]] = []
    if body.packaging and body.packaging.cues:
        for c in body.packaging.cues:
            txt = (c.text or '').strip()
            if txt and c.end > c.start:
                cues.append((float(c.start), float(c.end), txt))
    else:
        try:
            for entry in _load_srt_entries(project_id):
                start = to_seconds(entry.get('start_time'))
                end = to_seconds(entry.get('end_time'))
                txt = (entry.get('text') or '').strip()
                if txt and end > start:
                    cues.append((start, end, txt))
        except Exception:  # noqa: BLE001 - cues optional when no SRT exists
            cues = []

    variant_match = next(
        (v for v in state.get('output_variants', []) if v.get('draft_id') == body.id),
        None,
    )
    strategy_id = (variant_match or {}).get('strategy_id')
    try:
        return hooks.generate_hook_package(body, cues, strategy_id=strategy_id)
    except QuotaExhausted:
        raise HTTPException(422, {'code': 'insufficient_quota', 'message': sentence('insufficient_quota')}) from None
    except Exception as error:
        capture_studio_exception(error, 'hook_variants')
        raise HTTPException(502, '生成开场方案失败，请检查模型设置后重试') from None


@router.get('/{project_id}/subtitles')
def subtitles(project_id: str, db: Session = Depends(get_db), draft_id: Optional[str] = None,
              width: int = Query(1080, ge=1, le=32768), height: int = Query(1920, ge=1, le=32768),
              style: Literal['clean', 'box', 'bold', 'accent'] = 'clean',
              line_limit: int | None = Query(None, ge=1, le=24)):
    """Preview readable pages on the source clock, including saved translated captions."""
    from backend.pipeline.quality import to_seconds
    from backend.services.publish_export import _load_srt_entries, subtitle_line_limit
    from backend.services.studio.caption_layout import source_caption_pages, source_captions_with_edits
    from backend.services.studio.models import PackagingCue
    project_or_404(project_id, db)
    package = None
    if draft_id:
        draft = next((d for d in store.read(project_id)['drafts'] if d['id'] == draft_id), None)
        package = (draft or {}).get('packaging')
    stored_limit = (package or {}).get('source_cue_line_limit')
    limit = stored_limit or line_limit or subtitle_line_limit(width, height, style)
    if package and package.get('cues') and not stored_limit:
        rows = [(c['start'], c['end'], c['text']) for c in package['cues']]
    else:
        rows = [(to_seconds(e['start_time']), to_seconds(e['end_time']), e.get('text') or '')
                for e in _load_srt_entries(project_id)]
    pages = (
        ((cue.start, cue.end, cue.text, cue.source_page_id) for cue in source_captions_with_edits(
            rows, stored_limit, [PackagingCue.model_validate(c) for c in package['cues']],
        ))
        if stored_limit and package else source_caption_pages(rows, limit)
    )
    return {'cues': [
        {'start': start, 'end': end, 'text': text, **({'source_page_id': page_id} if page_id else {})}
        for start, end, text, page_id in pages
    ], 'line_limit': limit}


@router.get('/framing/status')
def framing_status():
    from backend.services.studio import framing
    return framing.get_status()

@router.post('/framing/install')
def framing_install():
    from backend.services.studio import framing
    return {**framing.start_install(manual=True), **framing.get_status()}

@router.post('/{project_id}/auto-frame')
def auto_frame(project_id: str, body: Draft, db: Session = Depends(get_db)):
    """Centre each scene's crop window on the speaker. Pure analysis: nothing is saved."""
    from backend.services.publish_export import _probe
    from backend.services.studio import framing
    project_or_404(project_id, db)
    if not framing.is_installed():
        raise HTTPException(409, framing.unavailable_reason())
    video = call(jobs.source, project_id)
    info = _probe(video)
    if not info.get('width') or not info.get('height'):
        raise HTTPException(422, '无法读取原视频尺寸')
    try:
        return framing.auto_frame(video, body, int(info['width']), int(info['height']))
    except subprocess.TimeoutExpired as error:
        capture_studio_exception(error, 'auto_frame')
        raise HTTPException(504, '自动取景超时，可手动调整取景位置或缩短片段后再试') from None
    except Exception as error:
        capture_studio_exception(error, 'auto_frame')
        raise HTTPException(502, '自动取景失败，可手动调整取景位置') from None


@router.post('/{project_id}/trim-silences')
def trim_silences(
    project_id: str,
    body: Draft,
    min_silence_sec: float = Query(0.70, ge=0.3, le=3.0),
    keep_pad_sec: float = Query(0.14, ge=0.04, le=0.5),
    db: Session = Depends(get_db),
):
    """Detect and trim long silent pauses in the draft's scenes. Pure analysis: nothing is saved."""
    from backend.pipeline.quality import to_seconds
    from backend.services.publish_export import _load_srt_entries
    from backend.services.studio import silence_trim
    project_or_404(project_id, db)
    video = call(jobs.source, project_id)
    extra_cues: list[tuple[float, float]] = []
    if not (body.packaging and body.packaging.cues):
        try:
            for entry in _load_srt_entries(project_id):
                start = to_seconds(entry.get('start_time'))
                end = to_seconds(entry.get('end_time'))
                if end > start:
                    extra_cues.append((start, end))
        except Exception:  # noqa: BLE001 - speech guard is optional when no SRT exists
            extra_cues = []
    try:
        return silence_trim.trim_draft_silences(
            video,
            body,
            extra_cues=extra_cues,
            min_silence_sec=min_silence_sec,
            keep_pad_sec=keep_pad_sec,
        )
    except Exception as error:
        capture_studio_exception(error, 'trim_silences')
        raise HTTPException(502, '去停顿分析失败，请稍后重试') from None

def _variant_template_supports_aspect(template_kwargs: dict, aspect: str) -> bool:
    """Reject portrait-only HTML templates when the editor explicitly switched the draft to landscape."""
    template = template_kwargs.get('html_template')
    if not template or aspect == 'original':
        return True
    from backend.services.studio.templates import registry as template_registry
    if not template_registry.is_html_template(template):
        return True
    try:
        aspects = set(template_registry.get(template).canvas.aspects or ())
    except Exception:
        return True
    return not aspects or aspect in aspects


@router.post('/{project_id}/cancel')
def cancel_studio_project(project_id: str, db: Session = Depends(get_db)):
    """Stop active analysis/generation/render work for a project without deleting finished exports (#838)."""
    project_or_404(project_id, db)
    return call(jobs.cancel_project, project_id)


@router.post('/{project_id}/drafts/{draft_id}/export')
def export(project_id: str, draft_id: str, body: ExportDraftRequest | None = None, db: Session = Depends(get_db)):
    project_or_404(project_id, db)
    state = store.read(project_id)
    raw = next((d for d in state['drafts'] if d['id'] == draft_id), None)
    if not raw:
        raise HTTPException(404, '草稿不存在')
    if body and body.revision != raw['revision']:
        raise HTTPException(409, '草稿已在另一窗口更新，请重新加载后再导出')
    draft = Draft.model_validate(raw)
    call(validate_draft, project_id, draft)
    variant = jobs.export_variant(
        state.get('output_variants', []), draft_id,
        variant_id=body.variant_id if body else None,
        revision=draft.revision, aspect=draft.aspect,
    )
    if variant:
        template_kwargs = jobs.template_export_kwargs(variant)
        if draft.html_template is not None:
            if draft.html_template == 'classic':
                template_kwargs = {}
            elif template_kwargs.get('html_template') != draft.html_template:
                from backend.services.studio.overlay_fill import SAFE_AREAS
                strategy = variant.get('strategy_id')
                template_kwargs = {
                    'html_template': draft.html_template,
                    'safe_area': strategy if strategy in SAFE_AREAS else 'xiaohongshu',
                }
        if not _variant_template_supports_aspect(template_kwargs, draft.aspect):
            template_kwargs = {
                'html_fallback': 'aspect_mismatch',
                'requested_template': template_kwargs['html_template'],
            }
        return call(jobs.export, project_id, draft, brand_outro=bool(variant.get('branding', {}).get('outro_enabled', True)), **template_kwargs)
    if (draft.html_template
            and not any(item.get('draft_id') == draft_id for item in state.get('output_variants', []))):
        if _variant_template_supports_aspect({'html_template': draft.html_template}, draft.aspect):
            return call(jobs.export, project_id, draft, html_template=draft.html_template)
        from backend.services.studio.templates import registry as template_registry
        if template_registry.is_html_template(draft.html_template):
            return call(
                jobs.export, project_id, draft,
                html_fallback='aspect_mismatch', requested_template=draft.html_template,
            )
    return call(jobs.export, project_id, draft)

class ExportNleRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    format: Literal['premiere_xml', 'fcpxml', 'edl', 'jianying', 'capcut']
    delivery: Literal['zip', 'local_draft'] = 'zip'
    revision: Optional[int] = None


@router.get('/nle/destinations')
def nle_destinations():
    """Detect local desktop NLE draft folders (JianyingPro / CapCut)."""
    _require_feature('studio_nle_export_v1', '剪辑工程导出暂未开启')
    from backend.core.path_utils import is_desktop_mode
    from backend.services.studio import nle_export
    desktop = is_desktop_mode()
    if not desktop:
        return {
            'desktop': False,
            'jianying': {'detected': False, 'path': ''},
            'capcut': {'detected': False, 'path': ''},
        }
    dirs = nle_export.detect_local_nle_draft_dirs()
    return {
        'desktop': True,
        'jianying': dirs.get('jianying', {'detected': False, 'path': ''}),
        'capcut': dirs.get('capcut', {'detected': False, 'path': ''}),
    }


@router.post('/{project_id}/drafts/{draft_id}/export-nle')
def export_nle(project_id: str, draft_id: str, body: ExportNleRequest, db: Session = Depends(get_db)):
    """Export a Studio draft as a native NLE project (Premiere/Resolve/FCP/EDL/Jianying/CapCut)."""
    _require_feature('studio_nle_export_v1', '剪辑工程导出暂未开启')
    from backend.core.path_utils import is_desktop_mode
    from backend.pipeline.quality import to_seconds
    from backend.services.publish_export import _load_srt_entries, _probe
    from backend.services.studio import nle_export

    project_or_404(project_id, db)
    state = store.read(project_id)
    raw = next((d for d in state['drafts'] if d['id'] == draft_id), None)
    if not raw:
        raise HTTPException(404, '草稿不存在')
    if body.revision is not None and body.revision != raw['revision']:
        raise HTTPException(409, '草稿已在另一窗口更新，请重新加载后再导出')

    draft = Draft.model_validate(raw)
    call(validate_draft, project_id, draft)
    video = call(jobs.source, project_id)
    probe_info = _probe(video)

    fallback_cues: list[tuple[float, float, str]] = []
    if not draft.packaging or not draft.packaging.cues or draft.packaging.source_cue_line_limit:
        try:
            for entry in _load_srt_entries(project_id):
                start = to_seconds(entry.get('start_time'))
                end = to_seconds(entry.get('end_time'))
                text = (entry.get('text') or '').strip()
                if end > start and text:
                    fallback_cues.append((start, end, text))
        except Exception:  # noqa: BLE001 - subtitles are optional for NLE export
            fallback_cues = []

    ir = call(nle_export.build_nle_ir, project_id, draft, video, probe_info, fallback_cues)

    if body.delivery == 'local_draft':
        if not is_desktop_mode():
            raise HTTPException(400, '本地草稿直写仅支持桌面版，请改用 ZIP 下载')
        if body.format not in ('jianying', 'capcut'):
            raise HTTPException(422, '仅剪映或 CapCut 草稿支持直接写入本地目录')
        dest = call(nle_export.write_local_jianying_draft, ir, body.format)
        return {
            'delivery': 'local_draft',
            'format': body.format,
            'written_path': str(dest),
            'draft_name': dest.name,
            'scene_count': len(ir.scenes),
            'cue_count': len(ir.cues),
        }

    filename, payload = call(nle_export.package_nle_archive, ir, body.format)
    artifact_id = f'nle-{uuid.uuid4().hex[:16]}'
    nle_dir = store.directory(project_id) / 'output' / 'studio' / 'nle'
    nle_dir.mkdir(parents=True, exist_ok=True)
    zip_path = nle_dir / f'{artifact_id}.zip'
    meta_path = nle_dir / f'{artifact_id}.json'
    zip_path.write_bytes(payload)
    meta_path.write_text(json.dumps({'filename': filename}, ensure_ascii=False), encoding='utf-8')
    return {
        'delivery': 'zip',
        'format': body.format,
        'artifact_id': artifact_id,
        'filename': filename,
        'size_bytes': len(payload),
        'scene_count': len(ir.scenes),
        'cue_count': len(ir.cues),
    }


@router.get('/{project_id}/nle/{artifact_id}')
def download_nle_archive(project_id: str, artifact_id: str, db: Session = Depends(get_db)):
    """Download a previously packaged NLE project archive."""
    _require_feature('studio_nle_export_v1', '剪辑工程导出暂未开启')
    from urllib.parse import quote
    from backend.services.studio import nle_export

    project_or_404(project_id, db)
    safe_id = call(nle_export.validate_artifact_id, artifact_id)
    nle_dir = (store.directory(project_id) / 'output' / 'studio' / 'nle').resolve()
    zip_path = (nle_dir / f'{safe_id}.zip').resolve()
    if zip_path.parent != nle_dir or not zip_path.is_file():
        raise HTTPException(404, '工程文件不存在或已过期')
    filename = f'{safe_id}.zip'
    meta_path = nle_dir / f'{safe_id}.json'
    if meta_path.is_file():
        try:
            meta = json.loads(meta_path.read_text(encoding='utf-8'))
            if isinstance(meta.get('filename'), str) and meta['filename'].strip():
                filename = meta['filename'].strip()
        except Exception:  # noqa: BLE001 - fall back to artifact_id filename
            pass
    return FileResponse(
        zip_path,
        media_type='application/zip',
        headers={'Content-Disposition': f"attachment; filename*=UTF-8''{quote(filename)}"},
    )


@router.get('/{project_id}/exports/{job_id}/video')
def rendered_video(project_id: str, job_id: str, download: bool = False, db: Session = Depends(get_db)):
    project_or_404(project_id, db)
    job = next((j for j in store.read(project_id)['jobs'] if j['job_id'] == job_id), None)
    if not job:
        raise HTTPException(404, '导出不存在')
    if job['status'] != 'completed':
        raise HTTPException(409, '导出尚未完成')
    path = store.directory(project_id) / 'output' / 'studio' / f'{job_id}.mp4'
    if not path.is_file():
        raise HTTPException(404, '导出文件已移除')
    return FileResponse(path, media_type='video/mp4', filename=path.name if download else None)
