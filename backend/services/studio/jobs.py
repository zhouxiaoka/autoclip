import html
import json
import logging
import re
import shutil
from time import monotonic, sleep
from backend.core.failure_codes import UserFacingError, sentence, user_visible_error
from backend.core.sentry_setup import capture_studio_exception, studio_error_code, studio_failure_context
from copy import deepcopy
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from backend.core import llm_usage, project_cancellation
from backend.services.studio import attempts, audio, intelligence, store
from backend.services.studio.features import flag_enabled, resolve_features
from backend.services.studio.models import Draft, Preferences, Scene
from backend.services.studio.project_completion import sync_project_completion
from backend.services.studio.intelligence import analyze, make_drafts, VisionRequestError
from backend.services.studio.render import render_draft
from backend.services.studio.templates import registry as template_registry

logger = logging.getLogger(__name__)
executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix='studio')


def _generation_route(plan):
    route = (plan or {}).get('recommended_analysis') or (plan or {}).get('confirmed_analysis')
    return {'route': route} if route in ('subtitle', 'visual') else {}


def _carried_progress(previous):
    """Keep the project bar when production hands off to rendering.

    The content pipeline stops around the highlight band. Rendering continues,
    so the results page still has a stage and a percent. The ease clock starts
    now; elapsed time on the card uses the generation start, not this clock.
    """
    import time
    out = {'progress_stage': 'EXPORT', 'progress_approximate': True, 'progress_since': int(time.time())}
    carried = previous.get('progress_percent') if isinstance(previous, dict) else None
    if isinstance(carried, (int, float)) and not isinstance(carried, bool):
        out['progress_percent'] = max(0, min(95, int(carried)))
    return out
# Local encodes are CPU-bound: run one at a time on its own worker so screening and
# analysis of other imports never wait behind a render queue.
render_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix='studio-render')


def source(project_id):
    from backend.services.publish_export import find_source_video
    return find_source_video(project_id)


def _project_has_subtitle(project_id):
    try:
        video = source(project_id)
        if video is not None and (video.parent / 'input.srt').is_file():
            return True
    except Exception:  # noqa: BLE001 - missing source is just "no subtitle yet"
        pass
    try:
        root = store.directory(project_id)
        return (root / 'input.srt').is_file()
    except Exception:  # noqa: BLE001
        return False

def export(project_id, draft, *, brand_outro=False, _variant_identity=None, html_template=None, html_fallback=None, safe_area='xiaohongshu', requested_template=None):
    from backend.services.output_branding import load_settings
    brand_outro = bool(brand_outro and load_settings().enabled)
    from backend.services.studio.template_choice import recorded_style
    style = recorded_style(html_template, requested_template)
    job = {'job_id': uuid.uuid4().hex, 'status': 'queued', 'percent': 0, 'draft_id': draft.id, 'title': draft.title, 'revision': draft.revision, 'brand_outro': brand_outro, 'created_at': store.now(), 'instance': store.INSTANCE, 'snapshot': draft.model_dump(), **style}
    if template_registry.is_html_template(html_template) and template_registry.is_html_template(style['template']):
        job['html_template'] = html_template
        job['html_safe_area'] = safe_area
    elif html_fallback in ('rank', 'aspect_mismatch'):
        job['html_fallback'] = html_fallback
        if html_fallback == 'aspect_mismatch':
            job['template'] = 'classic'
        if template_registry.is_html_template(requested_template):
            job['requested_template'] = requested_template
    if _variant_identity is not None:
        job['variant_links'] = [list(_variant_identity)]
    def same_render(candidate):
        if candidate.get('status') not in ('queued', 'running') or candidate.get('draft_id') != draft.id:
            return False
        if candidate.get('brand_outro', False) != brand_outro:
            return False
        for key in ('html_template', 'html_fallback', 'html_safe_area'):
            if candidate.get(key) != job.get(key):
                return False
        previous_request = candidate.get('requested_template') or candidate.get('html_template') or 'classic'
        if previous_request != job['requested_template']:
            return False
        # Read older snapshots with the same optional-field defaults as the incoming draft.
        try:
            return Draft.model_validate(candidate.get('snapshot')) == draft
        except ValueError:
            return False

    def add(data):
        active = next((candidate for candidate in data['jobs'] if same_render(candidate)), None)
        if active:
            if _variant_identity is not None and list(_variant_identity) not in active.get('variant_links', []):
                active.setdefault('variant_links', []).append(list(_variant_identity))
            return active
        data['jobs'].insert(0, job)
        return job
    # Keep deduplication and dispatch atomic: another request must not receive
    # a queued job before we know the executor accepted it.
    with store.lock:
        added = store.change(project_id, add)
        if added['job_id'] == job['job_id']:
            try:
                render_kwargs = {'brand_outro': brand_outro}
                if job.get('html_template'):
                    render_kwargs['html_template'] = job['html_template']
                    render_kwargs['safe_area'] = job.get('html_safe_area') or 'xiaohongshu'
                elif job.get('html_fallback'):
                    render_kwargs['html_fallback'] = job['html_fallback']
                    if job.get('requested_template'):
                        render_kwargs['requested_template'] = job['requested_template']
                render_executor.submit(
                    _render, project_id, draft, job['job_id'],
                    _io_receipt=('render', job['job_id']), **render_kwargs,
                )
            except Exception as error:
                logger.warning('Studio export dispatch failed: %s', type(error).__name__)
                capture_studio_exception(error, 'dispatch')
                store.mark_worker_error_reported()
                store.remember_submission_rejection(project_id, ('render', job['job_id']), error_code=studio_error_code(error))
                message = '导出任务未能启动，请重试；已有成片已保留'
                code = studio_error_code(error)
                def failed(data):
                    next(j for j in data['jobs'] if j['job_id'] == job['job_id']).update(status='failed', error=message, error_code=code)
                store.change(project_id, failed)
                raise UserFacingError(message) from None
        return {k: v for k, v in added.items() if k not in ('instance', 'snapshot', 'variant_links')}


def _freeze_phase_identity(project_id):
    """a run phase's worker starts from the identity its start record froze, so snapshots
    and Sentry taken before the first model request name that connection (not today's settings)."""
    try:
        data = json.loads((store.directory(project_id) / 'metadata' / 'studio.json').read_text(encoding='utf-8'))
        from backend.core.llm_emit import freeze_phase_identity
        freeze_phase_identity((data.get('analysis') if isinstance(data, dict) else None) or {})
    except Exception:  # noqa: BLE001 - attribution only
        logger.debug('phase identity was not frozen', exc_info=True)


_BUDGETED_STAGES = frozenset(('production', 'render'))
_cancelled_projects: set[str] = set()


def _is_cancelled_record(record) -> bool:
    if not isinstance(record, dict):
        return False
    status = record.get('status')
    if status == 'cancelled':
        return True
    if status == 'failed':
        return bool(record.get('cancelled')) or record.get('error_code') == 'cancelled'
    return False


def _is_cancelled_render_job(project_id: str, job_id: str) -> bool:
    """Return True if a queued render job was already cancelled before worker admission (#838)."""
    try:
        data = store.read(project_id)
    except Exception:  # noqa: BLE001 - missing/unreadable project handled inside worker
        return False
    for job in (data.get('jobs') or []):
        if isinstance(job, dict) and job.get('job_id') == job_id:
            return job.get('status') == 'cancelled'
    return False


def _is_stale_or_cancelled_production_task(project_id: str, identity, fn_name: str, args: tuple) -> bool:
    """Return True if a queued production/screening task was cancelled or superseded before worker admission (#838)."""
    try:
        data = store.read(project_id)
    except Exception:  # noqa: BLE001 - missing/unreadable project handled inside worker
        return False
    if not isinstance(data, dict):
        return False
    if isinstance(identity, (tuple, list)) and len(identity) >= 3 and identity[0] == 'preparation':
        variant_id, prep_run_id = identity[1], identity[2]
        variant = next(
            (item for item in (data.get('output_variants') or []) if isinstance(item, dict) and item.get('id') == variant_id),
            None,
        )
        if variant is None or variant.get('status') != 'preparing':
            return True
        if prep_run_id and variant.get('preparation_run_id') != prep_run_id:
            return True
        return False
    if isinstance(identity, (tuple, list)) and len(identity) >= 3 and identity[0] == 'analysis' and identity[2] in ('production', 'screening'):
        run_id = identity[1]
        analysis = data.get('analysis') if isinstance(data.get('analysis'), dict) else {}
        generation = data.get('generation') if isinstance(data.get('generation'), dict) else {}
        if run_id and analysis.get('run_id') not in (None, run_id):
            return True
        if _is_cancelled_record(analysis) or _is_cancelled_record(generation):
            return True
        if analysis and analysis.get('status') not in ('running', 'queued'):
            return True
        if fn_name == '_auto_generate' and generation and generation.get('status') not in ('production', 'screening', 'running', 'queued'):
            return True
        return False
    if fn_name == '_produce_on_demand' and args and isinstance(args[0], str):
        variant_id = args[0]
        variant = next(
            (item for item in (data.get('output_variants') or []) if isinstance(item, dict) and item.get('id') == variant_id),
            None,
        )
        if variant is not None and variant.get('status') == 'cancelled':
            return True
    if fn_name in ('_auto_generate', '_produce_selected', '_inspect'):
        analysis = data.get('analysis') if isinstance(data.get('analysis'), dict) else {}
        generation = data.get('generation') if isinstance(data.get('generation'), dict) else {}
        if _is_cancelled_record(analysis) or _is_cancelled_record(generation):
            return True
    return False


def _tracked(stage):
    """Record model token usage of a studio job (first argument: project id) under `stage`.

    Production and render each take the clip-job wall clock for the whole tracked
    call. Boundaries, burned captions, post copy, packaging and render model calls
    then share that cap. A nested content-pipeline bind does not clear it.
    """
    def wrap(fn):
        from contextlib import nullcontext
        from functools import wraps

        @wraps(fn)
        def run(project_id, *args, **kwargs):
            identity = kwargs.pop('_io_receipt', None)
            from backend.core.project_cancellation import JobStopped, ProjectDeleted, bind, is_stopped
            if project_id in _cancelled_projects or is_stopped(project_id):
                if stage == 'render':
                    admitted_job_id = (
                        identity[1]
                        if isinstance(identity, (tuple, list)) and len(identity) >= 2 and identity[0] == 'render'
                        else (args[1] if len(args) >= 2 and isinstance(args[1], str) else kwargs.get('job_id'))
                    )
                    if admitted_job_id and _is_cancelled_render_job(project_id, admitted_job_id):
                        return None
                elif stage in ('production', 'screening'):
                    if _is_stale_or_cancelled_production_task(project_id, identity, fn.__name__, args):
                        return None
            from backend.core import llm_telemetry
            from backend.core.desktop_env_guard import keep_awake
            from backend.core.job_budget import bound_clip_job
            budget = bound_clip_job() if stage in _BUDGETED_STAGES else nullcontext()
            wake_guard = keep_awake() if stage in _BUDGETED_STAGES or stage in ('download', 'render', 'subtitle') else nullcontext()
            # Map tracked studio stages onto heartbeat buckets (1.5.9 A1-C).
            hb_stage = {
                'screening': 'screening', 'download': 'download', 'subtitle': 'subtitle',
                'production': 'analyze', 'analyze': 'analyze', 'render': 'render',
                'visual_analysis': 'analyze', 'ai_cover': 'analyze',
            }.get(stage, 'idle')
            try:
                from backend.services.studio import run_heartbeat
                run_heartbeat.set_stage(hb_stage)
            except Exception:  # noqa: BLE001
                pass
            try:
                with budget, wake_guard, bind(project_id), store.worker_read_scope(project_id, identity), llm_usage.tracking(project_id), llm_usage.stage(stage), llm_telemetry.track_run():
                    if identity and identity[0] == 'analysis':
                        _freeze_phase_identity(project_id)
                    try:
                        return fn(project_id, *args, **kwargs)
                    except (ProjectDeleted, JobStopped):
                        return None  # deleted or user-stopped: nothing further to record
                    except PermissionError as error:
                        if store.read_error_needs_report(error):
                            phase = {'visual_analysis': 'analysis', 'ai_cover': 'production'}.get(stage, stage)
                            capture_studio_exception(error, phase)
                        raise
            finally:
                try:
                    from backend.services.studio import run_heartbeat
                    run_heartbeat.set_stage('idle')
                except Exception:  # noqa: BLE001
                    pass
        return run
    return wrap


def _build_plain_fallback_draft(draft: Draft) -> Draft:
    """Strip optional overlays/templates/packaging/subtitles for one clean last-resort clip render."""
    return draft.model_copy(update={
        'title_style': 'plain',
        'title_template_version': 1,
        'title_motion': False,
        'subtitles': False,
        'html_template': None,
        'creator_pack': None,
        'packaging': None,
        'caption_mask': None,
        'audio_tracks': None,
    })


def _has_render_complexity(draft: Draft, render_kwargs: dict) -> bool:
    if not isinstance(draft, Draft):
        return False
    return bool(
        render_kwargs.get('html_template')
        or render_kwargs.get('brand_outro')
        or draft.html_template
        or draft.packaging is not None
        or draft.creator_pack is not None
        or draft.caption_mask is not None
        or draft.audio_tracks
        or draft.subtitles
        or draft.title_style != 'plain'
        or draft.title_template_version != 1
    )


def _is_plain_fallback_eligible(error: BaseException, draft: Draft, render_kwargs: dict) -> bool:
    """Allow one degraded plain render retry when a complex clip fails for non-cancellation/non-disk reasons."""
    from backend.core import project_cancellation
    from backend.core.job_budget import JobDurationExceeded, budget_expired
    if isinstance(
        error,
        (
            project_cancellation.JobStopped,
            project_cancellation.ProjectDeleted,
            project_cancellation.ServiceRestarted,
            JobDurationExceeded,
            FileNotFoundError,
        ),
    ):
        return False
    if budget_expired():
        return False
    if studio_error_code(error) in {'disk', 'cancelled', 'missing_resource', 'server_restarted'}:
        return False
    return _has_render_complexity(draft, render_kwargs)


def _is_transient_render_error(error: BaseException) -> bool:
    """Transient file-lock / I/O / subprocess timeout errors eligible for one bounded render retry."""
    from backend.core import project_cancellation
    from backend.core.failure_codes import UserFacingError
    from backend.core.job_budget import JobDurationExceeded, budget_expired
    if isinstance(
        error,
        (
            project_cancellation.JobStopped,
            project_cancellation.ProjectDeleted,
            project_cancellation.ServiceRestarted,
            JobDurationExceeded,
            UserFacingError,
            FileNotFoundError,
        ),
    ):
        return False
    if budget_expired():
        return False
    if isinstance(error, (PermissionError, TimeoutError)):
        return True
    if getattr(error, 'winerror', None) in {5, 32, 33}:
        return True
    return studio_error_code(error) in {'file_locked', 'timeout'}


def _sanitize_render_error_detail(error: BaseException) -> str:
    """Return a path-free, bounded diagnostic summary for local render logs (#824)."""
    import re
    import subprocess

    raw = ''
    if isinstance(error, subprocess.CalledProcessError):
        stderr = error.stderr
        if isinstance(stderr, bytes):
            raw = stderr.decode('utf-8', errors='replace')
        elif isinstance(stderr, str):
            raw = stderr
    if not raw:
        raw = str(error)
    if not raw:
        return ''
    # Strip Windows drive paths, UNC paths, POSIX multi-segment paths, and common API tokens.
    cleaned = re.sub(r'[A-Za-z]:\\[^\s:\'"<>|]+', '<path>', raw)
    cleaned = re.sub(r'\\\\[^\s:\'"<>|]+', '<path>', cleaned)
    cleaned = re.sub(r'(?:/[^\s:\'"<>|/]+){2,}', '<path>', cleaned)
    cleaned = re.sub(r'(?i)\b(?:bearer\s+\S+|sk-[A-Za-z0-9_-]{8,})\b', '<redacted>', cleaned)
    cleaned = ' '.join(cleaned.split())
    return cleaned[-280:] if len(cleaned) > 280 else cleaned


@_tracked('render')
def _render(project_id, draft, job_id, *, brand_outro=False, html_template=None, html_fallback=None, safe_area='xiaohongshu', requested_template=None):
    from backend.core import project_cancellation
    from backend.core.job_budget import suspend_clip_job_budget
    started = monotonic()
    render_saved = False
    result = None
    qa_scheduled = False

    def update(**values):
        def mutate(data):
            job = next(j for j in data['jobs'] if j['job_id'] == job_id)
            incoming = values.get('status')
            current = job.get('status')
            # A cancel must not be overwritten by the render starting or finishing, and a
            # finished video must not be marked cancelled afterwards.
            if current == 'cancelled' and incoming == 'running':
                raise project_cancellation.JobStopped(project_id)
            if current == 'cancelled' and incoming == 'completed':
                return
            if current == 'completed' and incoming == 'cancelled':
                return
            job.update(values)
        store.change(project_id, mutate)

    def report_progress(p):
        try:
            update(percent=p)
        except (project_cancellation.JobStopped, project_cancellation.ProjectDeleted, FileNotFoundError):
            raise
        except (OSError, TimeoutError, store.LockTimeout) as err:
            logger.warning('Studio render progress write skipped (%s)', type(err).__name__)

    def _schedule_qa():
        """Enqueue shadow checks only after the export is already completed."""
        nonlocal qa_scheduled
        if qa_scheduled or not render_saved:
            return
        qa_scheduled = True
        try:
            from backend.services.studio.qa.schedule import schedule_after_render
        except Exception as error:
            logger.warning('QA import failed: %s', type(error).__name__)
            return
        try:
            schedule_after_render(project_id, draft, job_id, result)
        except Exception as error:
            logger.warning('QA schedule failed: %s', type(error).__name__)

    try:
        update(status='running', percent=5)
        features = None
        try:
            features = (store.read(project_id).get('generation') or {}).get('features')
        except Exception:
            features = None
        with llm_usage.timed('render'):
            render_kwargs = {'brand_outro': brand_outro}
            if html_template:
                render_kwargs.update(html_template=html_template, features=features, safe_area=safe_area)
            elif html_fallback:
                render_kwargs.update(html_fallback=html_fallback, features=features)
                if template_registry.is_html_template(requested_template):
                    render_kwargs['requested_template'] = requested_template
            try:
                result = render_draft(
                    project_id, source(project_id), draft, job_id, report_progress,
                    **render_kwargs,
                )
            except Exception as first_error:
                if _is_transient_render_error(first_error):
                    logger.warning('Studio render transient failure (%s); retrying once', type(first_error).__name__)
                    import time
                    time.sleep(0.5)
                    project_cancellation.checkpoint(project_id)
                    try:
                        result = render_draft(
                            project_id, source(project_id), draft, job_id, report_progress,
                            **render_kwargs,
                        )
                    except Exception as second_error:
                        if not _is_plain_fallback_eligible(second_error, draft, render_kwargs):
                            raise
                        logger.warning(
                            'Studio render still failed after transient retry (%s); retrying plain safe clip',
                            type(second_error).__name__,
                        )
                        project_cancellation.checkpoint(project_id)
                        plain_draft = _build_plain_fallback_draft(draft)
                        result = render_draft(
                            project_id, source(project_id), plain_draft, job_id, report_progress,
                            brand_outro=False,
                        )
                        if isinstance(result, dict):
                            warnings = list(result.get('warnings') or [])
                            note = '部分特效或包装渲染失败，已自动降级为纯净成片导出'
                            if note not in warnings:
                                warnings.append(note)
                            result = {**result, 'warnings': warnings, 'degraded_plain_render': True}
                elif _is_plain_fallback_eligible(first_error, draft, render_kwargs):
                    logger.warning(
                        'Studio clip render failed (%s); retrying once with plain safe clip fallback',
                        type(first_error).__name__,
                    )
                    project_cancellation.checkpoint(project_id)
                    plain_draft = _build_plain_fallback_draft(draft)
                    result = render_draft(
                        project_id, source(project_id), plain_draft, job_id, report_progress,
                        brand_outro=False,
                    )
                    if isinstance(result, dict):
                        warnings = list(result.get('warnings') or [])
                        note = '部分特效或包装渲染失败，已自动降级为纯净成片导出'
                        if note not in warnings:
                            warnings.append(note)
                        result = {**result, 'warnings': warnings, 'degraded_plain_render': True}
                else:
                    raise
        elapsed = round((monotonic() - started) * 1000)
        if getattr(draft, 'aspect', None) == 'portrait':
            try:
                from backend.services import labs_settings
                if labs_settings.is_automotion_enabled():
                    from backend.services.studio.automotion.studio_bridge import apply_automotion_post_packaging
                    out_mp4 = store.directory(project_id) / 'output' / 'studio' / f'{job_id}.mp4'
                    if out_mp4.is_file():
                        srt_candidate = None
                        try:
                            src_video = source(project_id)
                            if src_video is not None and (src_video.parent / 'input.srt').is_file():
                                srt_candidate = src_video.parent / 'input.srt'
                        except Exception:
                            srt_candidate = None
                        am_work_dir = store.directory(project_id) / 'output' / 'studio' / f'.automotion_{job_id}'
                        _, am_meta = apply_automotion_post_packaging(
                            out_mp4,
                            srt_candidate,
                            title=str(getattr(draft, 'title', '') or ''),
                            language=str(getattr(draft, 'language', '') or ''),
                            work_dir=am_work_dir,
                            burn_captions=bool(getattr(draft, 'subtitles', True)),
                        )
                        if isinstance(result, dict):
                            result = {**result, **am_meta}

                        def _record_am_flags(data):
                            for section_key in ('generation', 'analysis'):
                                sec = data.get(section_key)
                                if isinstance(sec, dict):
                                    sec['automotion_enabled'] = bool(am_meta.get('automotion_enabled', True))
                                    if am_meta.get('automotion_fallback'):
                                        sec['automotion_fallback'] = True
                                    elif 'automotion_fallback' not in sec:
                                        sec['automotion_fallback'] = False

                        store.change(project_id, _record_am_flags)
            except Exception as am_err:  # noqa: BLE001 - silent fail-safe, never fail _render
                logger.warning('AutoMotion post-packaging hook failed (%s); preserving clean render', type(am_err).__name__)
                try:
                    def _record_am_fallback(data):
                        for section_key in ('generation', 'analysis'):
                            sec = data.get(section_key)
                            if isinstance(sec, dict):
                                sec['automotion_enabled'] = True
                                sec['automotion_fallback'] = True

                    store.change(project_id, _record_am_fallback)
                except Exception:  # noqa: BLE001
                    pass
        if isinstance(result, dict) and result.get('template_render'):
            from backend.services.studio.template_telemetry import host_facts, render_event
            # duration_ms on the event is the overlay's own time. The job record keeps the whole render.
            result = {**result, 'template_render': render_event({**host_facts(), **result['template_render']})}
        preview_metadata = {}
        if isinstance(result, dict) and 'preview_timeline' in result:
            result = dict(result)
            preview_metadata['preview_timeline'] = result.pop('preview_timeline')
        update(status='completed', percent=100, result=result, cover_pending=True, duration_ms=elapsed, **preview_metadata)
        render_saved = True
        try:
            _design_covers(project_id, draft, job_id)
        finally:
            # The video is already saved. Clearing this flag must not die on the cap.
            with suspend_clip_job_budget():
                update(cover_pending=False)
        _sync_variant_status(project_id, job_id, 'completed')
        _schedule_qa()
    except project_cancellation.JobStopped:
        if render_saved:
            with suspend_clip_job_budget():
                _sync_variant_status(project_id, job_id, 'completed')
            return
        with project_cancellation.record_stop():
            try:
                update(status='cancelled', error_code='cancelled', duration_ms=round((monotonic() - started) * 1000))
                _sync_variant_status(project_id, job_id, 'cancelled')
            except (FileNotFoundError, project_cancellation.ProjectDeleted):
                pass
        return
    except Exception as error:
        detail = _sanitize_render_error_detail(error)
        if detail:
            logger.warning('Studio render failed (%s): %s', type(error).__name__, detail)
        else:
            logger.warning('Studio render failed: %s', type(error).__name__)
        capture_studio_exception(error, 'render')
        store.mark_worker_error_reported()
        if render_saved:
            # Optional cover/index work cannot revoke an already committed video.
            with suspend_clip_job_budget():
                _sync_variant_status(project_id, job_id, 'completed')
            _schedule_qa()
            return
        try:
            message = user_visible_error(error)
            with suspend_clip_job_budget():
                update(status='failed', error=message, error_code=studio_error_code(error), duration_ms=round((monotonic() - started) * 1000))
                _sync_variant_status(project_id, job_id, 'failed', message)
        except FileNotFoundError:
            pass
    finally:
        if render_saved:
            store.mark_render_finished(project_id, job_id)

def mark_project(project_id, status, **config):
    from backend.core.database import SessionLocal
    from backend.models.project import Project, ProjectStatus
    with SessionLocal() as db:
        p = db.query(Project).filter(Project.id == project_id).first()
        if p:
            p.status = ProjectStatus(status)
            p.processing_config = {**(p.processing_config or {}), **config}
            if status == 'completed':
                from datetime import datetime, timezone
                p.completed_at = datetime.now(timezone.utc)
            db.commit()


def _mark_stopped_project_if_processing(project_id: str) -> None:
    """Move a still-processing project to failed after manual stop without clobbering completed projects."""
    from backend.core.database import SessionLocal
    from backend.models.project import Project, ProjectStatus
    with SessionLocal() as db:
        p = db.query(Project).filter(Project.id == project_id).first()
        if p and p.status in (ProjectStatus.PROCESSING, ProjectStatus.PENDING):
            p.status = ProjectStatus.FAILED
            db.commit()


def cancel_project(project_id: str) -> dict:
    """Stop active analysis/generation/render work for a project without deleting finished exports (#838)."""
    from backend.core import project_cancellation

    _cancelled_projects.add(project_id)
    project_cancellation.stop(project_id)
    stopped = False
    with project_cancellation.record_stop():
        def mutate(data):
            nonlocal stopped
            analysis = data.get('analysis')
            if isinstance(analysis, dict) and analysis.get('status') in ('running', 'queued'):
                analysis['status'] = 'failed'
                analysis['error'] = '已手动停止处理，可随时重试。'
                analysis['error_code'] = 'cancelled'
                analysis['cancelled'] = True
                stopped = True
            generation = data.get('generation')
            if isinstance(generation, dict) and generation.get('status') in ('screening', 'production', 'rendering', 'running', 'queued'):
                generation['status'] = 'failed'
                generation['error'] = '已手动停止处理，可随时重试。'
                generation['error_code'] = 'cancelled'
                generation['cancelled'] = True
                stopped = True
            completed_job_ids = {
                job.get('job_id')
                for job in (data.get('jobs') or [])
                if isinstance(job, dict) and job.get('status') == 'completed' and job.get('job_id')
            }
            for job in data.get('jobs') or []:
                if isinstance(job, dict) and job.get('status') in ('queued', 'running', 'preparing'):
                    job['status'] = 'cancelled'
                    job['error_code'] = 'cancelled'
                    stopped = True
            for variant in data.get('output_variants') or []:
                if isinstance(variant, dict) and variant.get('status') in ('queued', 'running', 'preparing'):
                    if variant.get('render_job_id') in completed_job_ids:
                        variant['status'] = 'completed'
                        continue
                    if variant.get('status') == 'preparing':
                        variant['needs_prepare'] = True
                    variant['status'] = 'cancelled'
                    stopped = True
        try:
            store.change(project_id, mutate)
        except FileNotFoundError:
            pass
    try:
        _mark_stopped_project_if_processing(project_id)
    except Exception:  # noqa: BLE001 - best-effort DB sync after stop
        logger.warning('Failed to sync stopped project status for %s', project_id)
    return {'cancelled': True, 'stopped_active': stopped}

# yt-dlp 在后处理里跑 ffmpeg 合并时不再回调下载进度。百分比停在封顶的 99，
# 界面会一直像卡在「下载中」。这里改阶段文案，不把合并伪装成下载条还在往前走。
MERGE_MESSAGE = '正在合并音视频'
# pp_key() 去掉 FFmpeg 前缀后的名字；别名留给直接用类名的钩子。字幕转换不在此列。
_MERGE_POSTPROCESSORS = frozenset({
    'Merger', 'FFmpegMerger',
    'VideoRemuxer', 'FFmpegVideoRemuxer',
    'VideoConvertor', 'FFmpegVideoConvertor',
})


def download_progress_hook(project_id, min_interval=1.0):
    """把 yt-dlp 的下载百分比写进 analysis.percent，合并开始后改成阶段文案。

    以前整段下载只显示「准备素材」，几分钟不动，用户以为卡死。音视频分两个文件下载时
    百分比会回落，只写单调递增的值；最多每秒写一次，并且封顶 99（下完还要合并）。
    合并/封装的 postprocessor 一开始就把文案换成「正在合并音视频」并清掉百分比，
    避免界面停在 99。不写一条假的合并进度。
    """
    state = {'at': 0.0, 'percent': -1, 'merging': False}

    def mark_merging():
        if state['merging']:
            return
        state['merging'] = True
        try:
            def mutate(data):
                analysis = data.get('analysis')
                if not analysis:
                    return
                analysis['message'] = MERGE_MESSAGE
                analysis.pop('percent', None)
            store.change(project_id, mutate)
        except FileNotFoundError:
            pass

    def hook(d):
        postprocessor = d.get('postprocessor')
        if postprocessor:
            if d.get('status') == 'started' and postprocessor in _MERGE_POSTPROCESSORS:
                mark_merging()
            return
        if state['merging'] or d.get('status') != 'downloading':
            return
        total = d.get('total_bytes') or d.get('total_bytes_estimate')
        if not total:
            return
        percent = min(99, int((d.get('downloaded_bytes') or 0) * 100 / total))
        now = monotonic()
        if percent <= state['percent'] or now - state['at'] < min_interval:
            return
        state.update(at=now, percent=percent)
        try:
            store.change(project_id, lambda data: data['analysis'].update(percent=percent) if data.get('analysis') else None)
        except FileNotFoundError:
            pass
    return hook

def _classify_landed_source(video, options=None):
    """Classify no-audio / unreadable as soon as the file is on disk.

    ``recommend()`` still chooses the route. A definite source failure here is the
    screening result, instead of a later thumbnail or probe error recorded as unexpected.
    """
    from backend.pipeline import media_precheck
    from backend.services.studio import preflight
    path = Path(video)
    # A sharing lock is file_locked. Swallowing it inside probe() would look like
    # an unreadable file, and the retry would then report the real source code.
    try:
        with path.open('rb') as handle:
            handle.read(1)
    except PermissionError:
        raise
    except OSError as error:
        if getattr(error, 'winerror', None) in (32, 33):
            raise
    probed = media_precheck.probe(path)
    subtitle = path.parent / 'input.srt'
    goal = getattr(options, 'goal', None) or 'auto'
    inputs = preflight.ResolvedInputs(path, subtitle if subtitle.is_file() else None, entry='studio', goal=goal)
    material = preflight.probe_from_info(path, {'duration': probed.get('duration'), 'audio': probed.get('audio')})
    failure = preflight.preflight(inputs, probe=material).source_failure
    if failure is not None:
        raise failure


_NON_SPEECH_SUBTITLE_KEYS = frozenset({'danmaku', 'live_chat'})
_CHINESE_SUBTITLE_SCRIPTS = {
    'hans': 'hans', 'cn': 'hans', 'sg': 'hans',
    'hant': 'hant', 'tw': 'hant', 'hk': 'hant', 'mo': 'hant',
}


def _chinese_subtitle_script(code):
    language, _, suffix = code.partition('-')
    if language == 'zh':
        return _CHINESE_SUBTITLE_SCRIPTS.get(suffix.split('-', 1)[0])
    return None


def _chinese_subtitle_code(language, tracks, script, *, auto=False):
    codes = {code.lower(): code for code in tracks}
    exact = codes.get(language) or (codes.get(f'{language}-orig') if auto else None)
    if exact:
        return exact
    for tag, code in codes.items():
        if _chinese_subtitle_script(tag) == script:
            return code
    # An automatic track tagged only as Chinese can still be useful when script is absent.
    return (codes.get('zh-orig') or codes.get('zh')) if auto else None


def _platform_subtitle_code(info):
    """Language-matched manual subtitle code from yt-dlp info (not auto-captions or danmaku)."""
    language = str((info or {}).get('language') or '').strip().lower()
    manual = {
        c: tracks
        for c, tracks in ((info or {}).get('subtitles') or {}).items()
        if str(c).lower() not in _NON_SPEECH_SUBTITLE_KEYS
    }
    script = _chinese_subtitle_script(language)
    if script:
        return _chinese_subtitle_code(language, manual, script)
    return next(
        (c for c in manual if language and (c.lower() == language or c.lower().split('-')[0] == language)),
        None,
    )


def _platform_auto_subtitle_code(info):
    """Language-matched automatic caption track from yt-dlp info (2-10 fallback when manual subtitles are absent)."""
    language = str((info or {}).get('language') or '').strip().lower()
    auto = {
        c: tracks
        for c, tracks in ((info or {}).get('automatic_captions') or {}).items()
        if str(c).lower() not in _NON_SPEECH_SUBTITLE_KEYS
    }
    if not auto:
        return None
    script = _chinese_subtitle_script(language)
    if script:
        return _chinese_subtitle_code(language, auto, script, auto=True)
    if language:
        lang_base = language.split('-')[0]
        for pred in (
            lambda c: c.lower() == language,
            lambda c: c.lower() == f'{language}-orig',
            lambda c: c.lower().split('-')[0] == language,
            lambda c: bool(lang_base) and c.lower() == f'{lang_base}-orig',
            lambda c: bool(lang_base) and c.lower().split('-')[0] == lang_base,
        ):
            match = next((c for c in auto if pred(c)), None)
            if match:
                return match
        return None
    # When yt-dlp omits top-level `language`, only accept an explicit spoken-language `*-orig` track.
    return next((c for c in auto if c.lower().endswith('-orig')), None)


_SRT_TIMING_RE = re.compile(
    r'^\s*(\d{2}:\d{2}:\d{2}[,\.]\d{3})\s*-->\s*(\d{2}:\d{2}:\d{2}[,\.]\d{3})'
)
_INLINE_CAPTION_TAG_RE = re.compile(r'<[^>]+>|\{\\[^}]+\}')


def _srt_ts_to_seconds(ts: str) -> float:
    norm = ts.replace(',', '.')
    h, m, s = norm.split(':')
    return int(h) * 3600 + int(m) * 60 + float(s)


def _clean_auto_caption_srt(raw_text: str) -> str:
    """Normalize and deduplicate rolling platform automatic captions into clean SRT cues."""
    text = (raw_text or '').lstrip('\ufeff').replace('\r\n', '\n').replace('\r', '\n')
    blocks = re.split(r'\n{2,}', text.strip())
    kept: list[list[str]] = []  # [start, end, text, last_line]

    for block in blocks:
        lines = [line.strip() for line in block.split('\n') if line.strip()]
        if not lines:
            continue
        timing_idx = next((i for i, line in enumerate(lines) if _SRT_TIMING_RE.match(line)), None)
        if timing_idx is None:
            continue
        match = _SRT_TIMING_RE.match(lines[timing_idx])
        if not match:
            continue
        start = match.group(1).replace('.', ',')
        end = match.group(2).replace('.', ',')
        body_lines: list[str] = []
        for raw_line in lines[timing_idx + 1:]:
            cleaned = _INLINE_CAPTION_TAG_RE.sub('', html.unescape(raw_line))
            cleaned = re.sub(r'\s+', ' ', cleaned).strip()
            if cleaned and (not body_lines or cleaned.lower() != body_lines[-1].lower()):
                body_lines.append(cleaned)
        if not body_lines:
            continue

        if kept:
            prev_text = kept[-1][2]
            prev_last = kept[-1][3]
            # Strip rolling overlap lines carried over from the previous cue.
            while len(body_lines) > 1 and body_lines[0].lower() in (prev_text.lower(), prev_last.lower()):
                body_lines.pop(0)

        joined = ' '.join(body_lines).strip()
        if not joined:
            continue

        if kept:
            prev_text = kept[-1][2]
            prev_lower = prev_text.lower()
            joined_lower = joined.lower()
            if joined_lower == prev_lower:
                kept[-1][1] = end
                continue
            # Drop ultra-short rolling transition frames whose text is already covered by the previous cue.
            dur = _srt_ts_to_seconds(end) - _srt_ts_to_seconds(start)
            if dur <= 0.08 and joined_lower in prev_lower:
                continue
            # Single-line cumulative growth: keep only the newly appended suffix.
            if joined_lower.startswith(prev_lower) and len(joined) > len(prev_text):
                suffix = joined[len(prev_text):].lstrip(' ,;:-')
                if suffix:
                    joined = suffix
                    body_lines = [suffix]
                else:
                    kept[-1][1] = end
                    continue

        kept.append([start, end, joined, body_lines[-1]])

    if not kept:
        return ''
    out = []
    for idx, (start, end, cue_text, _last_line) in enumerate(kept, 1):
        out.append(f'{idx}\n{start} --> {end}\n{cue_text}\n')
    return '\n'.join(out) + '\n'


def _info_has_audio(info) -> bool | None:
    """True/False when formats declare audio; None when unknown (treat as present)."""
    formats = (info or {}).get('formats') or []
    root = (info or {}).get('acodec')
    if root not in (None, 'none') and root:
        return True
    if not formats:
        return None
    has_audio = any(f.get('acodec') not in (None, 'none') for f in formats)
    has_video = any(f.get('vcodec') not in (None, 'none') for f in formats)
    if has_audio:
        return True
    if has_video:
        return False
    return None


def _info_max_height(info) -> int:
    formats = (info or {}).get('formats') or []
    return max((f.get('height') or 0 for f in formats if f.get('vcodec') not in (None, 'none')), default=0)


def _info_thumbnail(info) -> str:
    thumb = str((info or {}).get('thumbnail') or '')
    if thumb.startswith('http'):
        return thumb[:500]
    for item in (info or {}).get('thumbnails') or []:
        url = str((item or {}).get('url') or '')
        if url.startswith('http'):
            return url[:500]
    return ''


# Info probe must finish soon after the API's 10s wait_for; download keeps 30s.
INSPECT_SOCKET_TIMEOUT = 8


def inspect_url(url, browser=None):
    """yt-dlp info-only probe before download (F4). Returns metadata for the import preview card."""
    from backend.utils.ffmpeg_utils import get_ffmpeg_path, ytdlp_js_runtimes
    from backend.utils.download_recovery import extract_info_with_recovery
    options = {
        'skip_download': True,
        'quiet': True,
        'noplaylist': True,
        'ffmpeg_location': get_ffmpeg_path(),
        'writesubtitles': False,
        'writeautomaticsub': False,
        **ytdlp_js_runtimes(),
        # Bound the worker so asyncio.wait_for(10) does not leave yt-dlp running for 30s+.
        'socket_timeout': INSPECT_SOCKET_TIMEOUT,
        'retries': 0,
        'extractor_retries': 0,
        'fragment_retries': 0,
    }
    if browser:
        options['cookiesfrombrowser'] = (browser,)
    info = extract_info_with_recovery(url, options)
    code = _platform_subtitle_code(info)
    auto_code = None if code else _platform_auto_subtitle_code(info)
    duration = info.get('duration')
    try:
        duration = float(duration) if duration is not None else None
    except (TypeError, ValueError):
        duration = None
    return {
        'title': str(info.get('title') or '')[:200],
        'duration': duration,
        'has_manual_subtitle': bool(code),
        'has_auto_subtitle': bool(auto_code),
        'language': str(info.get('language') or '')[:32] or None,
        'max_height': _info_max_height(info) or None,
        'thumbnail': _info_thumbnail(info) or None,
        'has_audio': _info_has_audio(info),
    }



def download(project_id, url, browser, import_options=None):
    from backend.core.desktop_env_guard import check_heavy_job_disk_space
    from backend.utils.ffmpeg_utils import get_ffmpeg_path, ytdlp_js_runtimes
    folder = store.directory(project_id) / 'raw'
    folder.mkdir(exist_ok=True)
    check_heavy_job_disk_space((folder,))
    progress = download_progress_hook(project_id)
    options = {'format': 'bestvideo[height<=1080]+bestaudio/best[height<=1080]', 'outtmpl': str(folder / 'input.%(ext)s'), 'merge_output_format': 'mp4', 'noplaylist': True, 'quiet': True, 'ffmpeg_location': get_ffmpeg_path(), 'socket_timeout': 30, 'progress_hooks': [progress], 'postprocessor_hooks': [progress], **ytdlp_js_runtimes()}
    if browser:
        options['cookiesfrombrowser'] = (browser,)
    from backend.utils.download_recovery import download_with_recovery
    download_with_recovery(url, {**options, 'writeinfojson': True})
    # Public listing text only: packaging checks nameplate names against it instead of guessing.
    info_path = folder / 'input.info.json'
    try:
        info = json.loads(info_path.read_text(encoding='utf-8')) if info_path.exists() else {}
    except (OSError, ValueError):
        info = {}
    finally:
        info_path.unlink(missing_ok=True)
    meta = {key: str(info.get(field) or '')[:300] for key, field in (('title', 'title'), ('channel', 'channel'))}
    height = _ensure_source_resolution(url, options, info, folder)
    if height:
        meta['source_height'] = height
    sub_kind = _fetch_platform_subtitles(url, options, info, folder)
    if sub_kind:
        meta['subtitle_source'] = 'platform_auto' if sub_kind == 'auto' else 'platform'
    store.change(project_id, lambda data: data.update(source_meta=meta))
    from backend.core.database import SessionLocal
    from backend.models.project import Project
    from backend.utils.thumbnail_generator import generate_project_thumbnail
    video = source(project_id)
    _classify_landed_source(video, import_options)
    with SessionLocal() as db:
        p = db.query(Project).filter(Project.id == project_id).first()
        if not p:
            raise FileNotFoundError('项目已删除')
        # A thumbnail miss must not fail screening. ensure_project_thumbnail is the
        # same rule for local uploads; this call used to be bare.
        try:
            thumbnail = generate_project_thumbnail(project_id, video)
        except Exception:  # noqa: BLE001 - a thumbnail miss must not fail screening
            logger.warning('Project thumbnail generation failed', exc_info=True)
            thumbnail = None
        p.video_path = str(video)
        p.thumbnail = thumbnail
        db.commit()


MIN_SOURCE_HEIGHT = 720
# Clients tried when YouTube serves only low-resolution formats to the default one
# (its SABR streaming experiment drops the URLs of every format above 360p for some sessions).
RETRY_CLIENTS = (['web_safari'], ['web_embedded'], ['tv'])


def _video_height(path):
    from backend.services.publish_export import _probe
    try:
        return int(_probe(path).get('height') or 0)
    except Exception:  # noqa: BLE001
        return 0


def _ensure_source_resolution(url, options, info, folder):
    """Re-download with another YouTube client when the file is far below what the video offers.

    A 360p source cropped to 1080×1920 is unusable; the listing usually still offers 1080p.
    Returns the final source height (0 when unknown).
    """
    try:
        current = source_path = next(p for p in folder.glob('input.*') if p.suffix.lower() in ('.mp4', '.mkv', '.webm', '.mov'))
    except StopIteration:
        return 0
    height = _video_height(current)
    offered = max((f.get('height') or 0 for f in info.get('formats') or [] if f.get('vcodec') not in (None, 'none')), default=0)
    want = min(MIN_SOURCE_HEIGHT, offered or MIN_SOURCE_HEIGHT)
    youtube = 'youtube.com' in url or 'youtu.be' in url
    if not youtube or not height or height >= want:
        return height
    from backend.utils.download_recovery import download_with_recovery
    retry = folder / 'retry'
    for client in RETRY_CLIENTS:
        shutil.rmtree(retry, ignore_errors=True)
        retry.mkdir()
        try:
            download_with_recovery(url, {**{k: v for k, v in options.items() if k != 'progress_hooks'},
                                         'outtmpl': str(retry / 'input.%(ext)s'), 'extractor_args': {'youtube': {'player_client': client}}})
            candidate = next(retry.glob('input.*'))
        except Exception as error:  # noqa: BLE001 - keep the file we have
            logger.warning('Re-download with %s failed: %s', client[0], type(error).__name__)
            continue
        better = _video_height(candidate)
        if better > height:
            source_path.unlink(missing_ok=True)
            source_path = folder / candidate.name
            candidate.replace(source_path)
            height = better
        if height >= want:
            break
    shutil.rmtree(retry, ignore_errors=True)
    if height < want:
        logger.warning('Source stays at %sp although %sp is offered', height, offered)
    return height


MIN_PLATFORM_CUES = 20


def _fetch_platform_subtitles(url, options, info, folder):
    """Fetch platform subtitles in the video's language instead of local speech recognition.

    Prefers creator-uploaded manual subtitles first. When manual subtitles are unavailable or too
    short, falls back to matching-language platform automatic captions (2-10) after cleaning and
    deduplicating rolling lines. Returns 'manual', 'auto', or False. Any problem keeps ASR.
    """
    target = folder / 'input.srt'
    if target.exists():
        return False

    def _record_origin(origin: str) -> None:
        # P1 #6: platform captions must survive 「从头重做」.
        try:
            from backend.services.studio import pipeline_resume
            video = next((p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in {
                '.mp4', '.mkv', '.webm', '.mov', '.m4v',
            } and p.name.startswith('input')), None)
            pipeline_resume.record_srt_origin(folder.parent / 'metadata', origin, video=video)
        except Exception:  # noqa: BLE001
            logger.debug('record platform srt_origin skipped', exc_info=True)

    base_opts = {key: value for key, value in options.items() if key not in ('format', 'merge_output_format', 'progress_hooks')}

    def _try_fetch(code: str, *, auto: bool) -> bool:
        prefix = 'platform_auto' if auto else 'platform'
        try:
            from backend.utils.download_recovery import download_with_recovery
            download_with_recovery(url, {
                **base_opts,
                'skip_download': True,
                'writesubtitles': not auto,
                'writeautomaticsub': auto,
                'subtitleslangs': [code],
                'subtitlesformat': 'srt/best',
                'postprocessors': [{'key': 'FFmpegSubtitlesConvertor', 'format': 'srt'}],
                'outtmpl': str(folder / f'{prefix}.%(ext)s'),
            })
            fetched = folder / f'{prefix}.{code}.srt'
            if not fetched.exists():
                return False
            raw = fetched.read_text(encoding='utf-8', errors='ignore')
            if auto:
                cleaned = _clean_auto_caption_srt(raw)
                if cleaned.count('-->') < MIN_PLATFORM_CUES:
                    return False
                target.write_text(cleaned, encoding='utf-8')
                fetched.unlink(missing_ok=True)
                _record_origin('platform_auto')
                return True
            if raw.count('-->') < MIN_PLATFORM_CUES:
                return False
            fetched.replace(target)
            _record_origin('platform')
            return True
        except Exception as error:  # noqa: BLE001 - speech recognition still works
            logger.warning('Platform %s subtitles unavailable: %s', 'auto' if auto else 'manual', type(error).__name__)
            return False
        finally:
            for leftover in folder.glob(f'{prefix}.*'):
                leftover.unlink(missing_ok=True)

    manual_code = _platform_subtitle_code(info)
    if manual_code and _try_fetch(manual_code, auto=False):
        return 'manual'
    auto_code = _platform_auto_subtitle_code(info)
    if auto_code and _try_fetch(auto_code, auto=True):
        return 'auto'
    return False


def ensure_project_thumbnail(project_id):
    """Local uploads need the same thumbnail initialization as URL imports."""
    from backend.core.database import SessionLocal
    from backend.models.project import Project
    from backend.utils.thumbnail_generator import generate_project_thumbnail
    try:
        with SessionLocal() as db:
            project = db.get(Project, project_id)
            if project is None or project.thumbnail:
                return
        thumbnail = generate_project_thumbnail(project_id, source(project_id))
        if thumbnail:
            with SessionLocal() as db:
                project = db.get(Project, project_id)
                if project is not None and not project.thumbnail:
                    project.thumbnail = thumbnail
                    db.commit()
    except Exception:
        logger.warning('Project thumbnail generation failed', exc_info=True)



from backend.core.failure_attribution import AttributedError  # noqa: E402
from backend.pipeline.failures import AttributedPipelineFailure as ContentPipelineFailure  # noqa: E402


class ContentRunError(AttributedError, RuntimeError):
    """an uncoded content pipeline failure rebuilt across apply.get, with its snapshot."""


def run_content(project_id, video, platform_min_sec=None, platform_min_label='', *, resume=True, fresh=False):
    """Run the existing content pipeline in this worker, without a second broker queue.

    `platform_min_sec` is forwarded only when a long-form platform was requested, so callers
    that mock the two-argument form keep working for every other platform.
    `resume`/`fresh` control checkpoint reuse (``pipeline_stamp.json`` + step artifacts).
    """
    from backend.pipeline.runner import process_video_pipeline
    srt = video.parent / 'input.srt'
    # Prefer flags stored on the open analysis (retry command), then explicit kwargs.
    if not fresh:
        try:
            from backend.services.studio import store
            analysis = (store.read(project_id) or {}).get('analysis') or {}
            fresh = bool(analysis.get('fresh'))
        except Exception:  # noqa: BLE001
            pass
    kwargs = {
        'project_id': project_id, 'input_video_path': str(video),
        'input_srt_path': str(srt) if srt.exists() else None,
        'clips_only': True,  # studio renders from the source: no clustering, no per-clip re-encode
        'resume': resume,
        'fresh': fresh,
    }
    if platform_min_sec:
        kwargs['platform_min_sec'] = platform_min_sec
        kwargs['platform_min_label'] = platform_min_label
    from backend.core.job_budget import bind_clip_job, unbind_clip_job
    token = bind_clip_job()
    try:
        result = process_video_pipeline(**kwargs)
    finally:
        unbind_clip_job(token)
    if not result or not result.get('success'):
        message = (result or {}).get('error') or '内容切片未完成，请检查语音与文字模型设置后重试'
        failure = (result or {}).get('result') or {}
        # The original exception does not survive apply().get(): the adapter records the provider
        # HTTP status in the result dict and it is carried back here (RC156 Win QA #1).
        # The original exception does not survive apply().get(): the adapter built the one attribution
        # snapshot while the chain existed and it rides in the dict; it is restored here whole.
        from backend.core.failure_attribution import attributed, restore_attribution
        from backend.core.job_budget import JobDurationExceeded
        status = failure.get('http_status')
        code = failure.get('error_code') or ''
        if code == 'job_budget':
            error = JobDurationExceeded()
        elif code or failure.get('stage'):
            error = ContentPipelineFailure(failure.get('stage', ''), message, code=code,
                                           upstream_error_type=failure.get('upstream_error_type') or '')
        else:
            error = ContentRunError(message)
        attributed(error, restore_attribution(failure.get('attribution')), http_status=status)
        if failure.get('upstream_error_type'):
            error.upstream_error_type = failure.get('upstream_error_type')
        raise error

    clips = result.get('result', {}).get('result', {}).get('titled_clips')
    resumed_from = (
        result.get('resumed_from')
        or (result.get('result') or {}).get('resumed_from')
        or (result.get('result') or {}).get('result', {}).get('resumed_from')
        or 'none'
    )
    clip_engine = (
        result.get('clip_engine')
        or (result.get('result') or {}).get('clip_engine')
        or (result.get('result') or {}).get('result', {}).get('clip_engine')
    )
    if clip_engine not in ('v2', 'v1') and isinstance(clips, list) and clips:
        first_clip = clips[0] if isinstance(clips[0], dict) else {}
        clip_engine = 'v2' if isinstance(first_clip.get('editorial_v2'), dict) else 'v1'
    raw_fallback = (
        result.get('fallback_to_v1')
        if 'fallback_to_v1' in result
        else (result.get('result') or {}).get(
            'fallback_to_v1',
            (result.get('result') or {}).get('result', {}).get('fallback_to_v1'),
        )
    )
    fallback_to_v1 = bool(raw_fallback) if raw_fallback is not None else False
    try:
        from backend.services.studio import store
        def _note(data, value=resumed_from, engine=clip_engine, fb=fallback_to_v1):
            for section in ('generation', 'analysis'):
                if isinstance(data.get(section), dict):
                    data[section]['resumed_from'] = value
                    if engine in ('v2', 'v1'):
                        data[section]['clip_engine'] = engine
                        data[section]['fallback_to_v1'] = fb
        store.change(project_id, _note)
    except Exception:  # noqa: BLE001 - telemetry must not fail the pipeline
        pass
    if not clips:
        raise UserFacingError('没有提取到可用内容片段，请检查语音/字幕，或修改方案为精彩高光', code='timeline_empty')

    return clips

def _snapshotted_captions(generation) -> bool:
    """The burn-captions switch frozen when this generation started.

    A project written before the switch has no field and keeps the historical default, on.
    """
    if not isinstance(generation, dict) or 'output_captions' not in generation:
        return True
    return bool(generation['output_captions'])


def _apply_strategy(draft, strategy_id, *, burned_subtitles=False, layout=None, output_captions=True,
                    source_lang=None, burned_language=None, framing=None):
    """Materialize platform packaging defaults without reinterpreting content.

    When the source already has subtitles in the picture, do not stack a second track, and
    keep the full frame on vertical outputs so cropping cannot cut the original lines.
    `layout` overrides the strategy default once framing has decided crop vs full frame.
    """
    from backend.services.platform_strategy import platform_strategy
    strategy = platform_strategy(strategy_id)
    value = dict(draft)
    layout = layout or (strategy.layout if strategy.layout != 'none' else value.get('layout', 'fit'))
    if value.get('caption_mask'):
        burned_subtitles = False  # blurred out: our own captions and framing apply
    if burned_subtitles and strategy.aspect == 'portrait' and layout == 'crop':
        layout = 'blur'
    value.update(
        aspect=strategy.aspect,
        layout=layout,
        subtitle_style=strategy.subtitle_style,
        title_style=strategy.title_style,
        title_motion=strategy.title_motion,
    )
    if strategy.template == 'landscape' and strategy_id != 'original' and value.get('language', 'source') == 'source':
        # No template packaging here: the legacy captions and hook are translated at render time
        # (skipped when already in this language), so English YouTube never burns Chinese text
        # while Japanese footage keeps Japanese captions unless burned English captions exist.
        from backend.services.studio.packaging import effective_audience_language
        value['language'] = effective_audience_language(
            strategy.audience_language,
            source_lang or 'other',
            burned_language=burned_language,
        )
    if framing is not None:
        value['preserve_full_frame'] = framing in ('full_frame', 'full_frame_pending', 'full_frame_captions')
    if burned_subtitles:
        value['subtitles'] = False
    if not output_captions:
        # The per-draft editor still flips these flags back on for one clip. Cues stay,
        # so turning captions back on burns the lines that were already written.
        value['subtitles'] = False
        packaging = value.get('packaging')
        if packaging is not None:
            current = packaging.model_dump() if hasattr(packaging, 'model_dump') else dict(packaging)
            value['packaging'] = {**current, 'captions_enabled': False}
    # The template version follows the new title style: a draft derived for one platform (comic, v6)
    # must not carry a version the next platform's style rejects (card only supports v1).
    version = value.get('title_template_version', 1)
    if value['title_style'] == 'editorial':
        value['title_template_version'] = max(2, version if version in (2, 3, 6) else 2)
    elif value['title_style'] == 'comic':
        value['title_template_version'] = 6
    elif value['title_style'] in ('plain', 'impact', 'card'):
        value['title_template_version'] = 1
    elif value['title_style'] in ('pixel', 'frosted') and version not in (3, 6):
        value['title_template_version'] = 6
    elif version in (4, 5):
        value['title_template_version'] = 6
    return Draft.model_validate(value)


def _complete_thought_bounds(project_id, clips, *, refine_indices=None):
    """Clip bounds that start and end on complete sentences, and complete thoughts when a text model is set up."""
    from backend.core.job_budget import JobDurationExceeded, budget_expired, clip_job_active, clip_step_budget
    from backend.services.studio import boundaries
    try:
        from backend.services.publish_export import _load_srt_entries
        rows = boundaries.rows_from_entries(_load_srt_entries(project_id))
    except Exception:  # noqa: BLE001 - no subtitles: keep the pipeline's bounds
        return clips
    call = None
    try:
        from backend.utils.llm_client import LLMClient
        if LLMClient().llm_manager.get_current_provider_info().get('available'):
            call = intelligence.text_json
    except Exception:  # noqa: BLE001
        call = None
    with llm_usage.stage('boundaries'), llm_usage.timed('boundaries'):
        import subprocess
        silences = None
        try:
            src = source(project_id)
            if audio.has_audio(src):
                silences = boundaries.audio_silences(src)
        except (OSError, subprocess.SubprocessError, ValueError):
            # Optional silence snapping must never abort production if ffprobe/ffmpeg
            # hits a transient Windows OSError (PYTHON-FASTAPI-8K).
            logger.warning('audio silence probe unavailable for project %s; continuing without silence snap', project_id)
        try:
            refine_kwargs = {'refine_indices': refine_indices} if refine_indices is not None else {}
            if clip_job_active():
                with clip_step_budget(120, reserve_seconds=60):
                    return boundaries.refine_clips(rows, clips, call, silences, **refine_kwargs)
            return boundaries.refine_clips(rows, clips, call, silences, **refine_kwargs)
        except JobDurationExceeded:
            if budget_expired():
                raise
            logger.warning('Boundary refinement step budget exhausted for project %s; keeping sentence bounds', project_id)
            return [boundaries.sentence_bounds(rows, s, e, silences) for s, e in clips]


MAX_DRAFT_OVERLAP = 0.5  # share of the shorter clip two content drafts may have in common


def _overlap_share(a, b):
    shared = min(a[1], b[1]) - max(a[0], b[0])
    shorter = min(a[1] - a[0], b[1] - b[0])
    return shared / shorter if shared > 0 and shorter > 0 else 0.0


def _distinct_ranges(picked, bounds):
    """(clip, start, end) without near-duplicate drafts (RC156 Win QA #7).

    Boundary polishing may push two clips onto the same span. Higher-scored clips keep their
    polished range; a lower-scored one falls back to its original pipeline range, and is
    dropped only when that still mostly repeats a kept clip. Original order is preserved.
    """
    order = sorted(range(len(picked)), key=lambda i: _score(picked[i][0]), reverse=True)
    kept = {}
    for i in order:
        clip, original_start, original_end = picked[i]
        for candidate in (tuple(bounds[i]), (original_start, original_end)):
            if all(_overlap_share(candidate, other) <= MAX_DRAFT_OVERLAP for other in kept.values()):
                kept[i] = candidate
                break
        else:
            logger.info('Dropped a content clip that repeats a higher-scored clip')
    return [(picked[i][0], *kept[i]) for i in sorted(kept)]


_SUBTITLE_VISUAL_FALLBACK_CODES = frozenset({
    'transcription_empty',
    'subtitle_setup',
    'whisper_not_installed',
    'whisper_install_failed',
    'whisper_model_missing',
    'whisper_model_failed',
})
_SUBTITLE_STAGE_TRANSIENT_CODES = frozenset({'provider_error', 'timeout', 'connection', 'rate_limited'})
SUBTITLE_VISUAL_FALLBACK_MESSAGE = '字幕识别暂不可用，已自动切换为画面分析继续制作。'


def _can_fallback_subtitle_to_visual(error: BaseException, plan: dict, video: Path, *, allow_content_goal: bool = False) -> bool:
    """True when a subtitle/ASR failure can cleanly route to multimodal visual analysis instead of failing."""
    from backend.services.studio.planning import VISUAL_MAX_SOURCE_SEC
    code = getattr(error, 'code', None)
    stage = str(getattr(error, 'stage', '') or '').upper()
    eligible_code = (
        code in _SUBTITLE_VISUAL_FALLBACK_CODES
        or (stage == 'SUBTITLE' and code in _SUBTITLE_STAGE_TRANSIENT_CODES)
    )
    if not eligible_code:
        return False
    analysis_mode = (plan.get('analysis_preferences') or {}).get('analysis_mode') or 'auto'
    if analysis_mode == 'subtitle':
        return False
    requested_goal = (plan.get('overrides') or {}).get('goal') or 'auto'
    if not allow_content_goal and requested_goal == 'content' and code == 'transcription_empty':
        return False
    source_duration = float(intelligence._probe(video).get('duration') or 0)
    if not (0 < source_duration <= VISUAL_MAX_SOURCE_SEC):
        return False
    if not intelligence.source_frame_analysis_allowed():
        return False
    try:
        return bool(intelligence.ready())
    except Exception:  # noqa: BLE001
        return False


def _drafts_from_content_clips(
    project_id,
    clips,
    prefs,
    source_duration,
    window=None,
    *,
    origin='auto-content',
    include_score=True,
):
    from backend.utils.text_processor import TextProcessor
    picked = []
    for clip in clips or []:
        if not isinstance(clip, dict):
            continue
        try:
            start = float(clip.get('start_time_seconds')) if clip.get('start_time_seconds') is not None else TextProcessor.time_to_seconds(clip['start_time'])
            end = float(clip.get('end_time_seconds')) if clip.get('end_time_seconds') is not None else TextProcessor.time_to_seconds(clip['end_time'])
        except (KeyError, TypeError, ValueError):
            continue
        picked.append((clip, start, end))
    if not picked:
        return []
    clip_spans = [(s, e) for _, s, e in picked]
    v2_verified_indices = {
        i for i, (clip, _s, _e) in enumerate(picked)
        if isinstance(clip.get('editorial_v2'), dict) and clip['editorial_v2'].get('verified') is True
    }
    if len(v2_verified_indices) == len(picked):
        bounds = list(clip_spans)
    else:
        non_v2 = [i for i in range(len(picked)) if i not in v2_verified_indices]
        if len(non_v2) > AUTO_RENDER_LIMIT:
            top_order = sorted(non_v2, key=lambda i: _score(picked[i][0]), reverse=True)
            refine_set = set(top_order[:AUTO_RENDER_LIMIT])
        elif v2_verified_indices:
            refine_set = set(non_v2)
        else:
            refine_set = None
        if refine_set is None:
            bounds = _complete_thought_bounds(project_id, clip_spans)
        else:
            refined = _complete_thought_bounds(project_id, clip_spans, refine_indices=refine_set)
            bounds = [
                clip_spans[i] if i in v2_verified_indices else refined[i]
                for i in range(len(picked))
            ]
    win_start = win_end = None
    if isinstance(window, dict) and window.get('end') is not None:
        try:
            win_start = float(window.get('start', 0) or 0)
            win_end = float(window['end'])
            if win_end <= win_start:
                win_start = win_end = None
        except (TypeError, ValueError):
            win_start = win_end = None
    drafts = []
    for clip, start, end in _distinct_ranges(picked, bounds):
        # Transcript timestamps can run past the final video frame. Keep valid content
        # from that clip, and never let one invalid range discard the whole batch.
        if source_duration > 0:
            end = min(end, source_duration)
        # T2: drop clips that fall entirely outside the requested source_window.
        if win_start is not None and win_end is not None:
            if end <= win_start or start >= win_end:
                continue
            start = max(start, win_start)
            end = min(end, win_end)
            if end <= start:
                continue
        try:
            scene = Scene(
                id=uuid.uuid4().hex,
                label=str(clip.get('generated_title') or clip.get('outline') or '内容片段')[:120],
                start=start,
                end=end,
                evidence=str(clip.get('recommend_reason') or clip.get('recommendation_reason') or '')[:1000],
            )
            if source_duration > 0:
                intelligence.validate_scenes([scene], source_duration)
        except (KeyError, TypeError, ValueError):
            continue
        fallback_origin = (
            'local_quick_cut'
            if clip.get('fallback_origin') == 'local_quick_cut' or clip.get('score_source') == 'local_fallback'
            else None
        )
        row = Draft(
            id=uuid.uuid4().hex, title=scene.label, scenes=[scene], origin=origin,
            fallback_origin=fallback_origin,
            language=prefs.language, aspect=prefs.aspect, layout='crop' if prefs.aspect == 'portrait' else 'fit',
            subtitles=True,
        ).model_dump()
        if include_score:
            row[SCORE_KEY] = _score(clip)
        drafts.append(row)
    return drafts


def _can_fallback_visual_to_subtitle(error, video, plan) -> bool:
    """True when a production visual failure can safely degrade to the subtitle analysis route.

    Never masks cancellation, job budget exhaustion, auth/quota/bad-endpoint errors, or silent
    videos lacking an SRT. Also requires either an existing input.srt or ready transcription.
    """
    from backend.core.failure_attribution import ModelResponseInvalid
    from backend.core.job_budget import JobDurationExceeded
    from backend.core.project_cancellation import JobStopped, ProjectDeleted, ServiceRestarted
    from backend.core.upstream_errors import UpstreamErrorType, classify_exception
    from backend.services.studio import readiness

    if isinstance(error, (JobStopped, ProjectDeleted, ServiceRestarted, JobDurationExceeded)):
        return False
    # Only degrade on visual model / frame / response failures — keep bare ValueError("没有找到可用镜头")
    # so silent-source / explicit-visual diagnostics stay intact.
    if not isinstance(error, (VisionRequestError, ModelResponseInvalid, intelligence.FrameExtractError, TimeoutError)):
        return False
    direct_code = str(getattr(error, 'code', None) or getattr(error, 'error_code', None) or '').strip().lower()
    upstream_code = str(getattr(error, 'upstream_error_type', None) or '').strip().lower()
    code = (studio_error_code(error) or '').strip().lower()
    non_fallback_codes = {
        'authentication', 'invalid_key', 'forbidden', 'insufficient_quota',
        'bad_endpoint', 'cancelled', 'service_restarted',
    }
    if code in non_fallback_codes or direct_code in non_fallback_codes or upstream_code in non_fallback_codes:
        return False
    analysis_mode = str(((plan or {}).get('analysis_preferences') or {}).get('analysis_mode') or '').strip().lower()
    if analysis_mode == 'visual' and (upstream_code == 'provider_model_mismatch' or direct_code == 'invalid_input'):
        return False
    classified = classify_exception(error)
    if classified.error_type in {
        UpstreamErrorType.INVALID_KEY,
        UpstreamErrorType.PERMISSION_DENIED,
        UpstreamErrorType.INSUFFICIENT_QUOTA,
        UpstreamErrorType.BAD_ENDPOINT,
    }:
        return False

    has_srt = (Path(video).parent / 'input.srt').is_file()
    if has_srt:
        return True
    try:
        probed = intelligence._probe(video) or {}
    except Exception:  # noqa: BLE001
        probed = {}
    if not probed.get('audio'):
        return False
    try:
        asr = readiness.transcription_check() or {}
        return bool(asr.get('ok'))
    except Exception:  # noqa: BLE001
        return False


def _content_drafts(project_id, plan, video, platforms=()):
    """Create drafts once from the selected content route, before platform derivation."""
    try:
        from backend.services.studio.features import auto_edit_v1_enabled
        state = store.read(project_id) or {}
        gen = state.get('generation') or {}
        features = gen.get('features') or {}
        workflow_mode = gen.get('workflow_mode')
        if not workflow_mode:
            from backend.core.database import SessionLocal
            from backend.models.project import Project
            with SessionLocal() as db:
                proj = db.query(Project).filter(Project.id == project_id).first()
                workflow_mode = ((getattr(proj, 'processing_config', None) or {}).get('smart_import') or {}).get('workflow_mode')
        if workflow_mode == 'auto_edit' and auto_edit_v1_enabled(features):
            from backend.services.studio import auto_edit
            if not _project_has_subtitle(project_id):
                try:
                    from backend.utils.speech_recognizer import generate_subtitle_for_video
                    generate_subtitle_for_video(video, output_path=video.parent / 'input.srt')
                except Exception as asr_exc:  # noqa: BLE001 — keep Auto Edit resilient if ASR unavailable
                    logger.warning('Auto Edit transcription skipped on %s: %s', project_id, asr_exc)
            prefs = Preferences.model_validate(plan['preferences'])
            source_duration = float(plan.get('source_duration') or intelligence._probe(video).get('duration') or 0)
            return auto_edit.build_auto_edit_draft(
                project_id,
                video,
                prefs,
                source_duration=source_duration,
                title=str(plan.get('title') or ''),
                window=(plan.get('overrides') or {}).get('source_window'),
            )
    except Exception as exc:  # noqa: BLE001 — fail-safe back to classic clip route
        logger.warning('Auto Edit v1 branch degraded to classic clip route on %s: %s', project_id, exc)
    route = plan.get('recommended_analysis', 'subtitle')
    prefs = Preferences.model_validate(plan['preferences'])
    if route == 'subtitle' or prefs.goal == 'content':
        from backend.services.platform_strategy import long_form_minimum
        from backend.services.studio.planning import VISUAL_MAX_SOURCE_SEC
        min_sec, label = long_form_minimum(platforms)
        # Pass the minimum only when a long platform asked for it. A two-argument mock
        # still matches every short-platform import.
        if not min_sec and prefs.goal == 'highlight' and (plan.get('local_evidence') or {}).get('commentary'):
            from backend.pipeline.failures import PipelineFailure
            from backend.services.studio.game_highlights import subtitle_drafts
            selection = []
            can_frame_review = (
                (plan.get('analysis_preferences') or {}).get('analysis_mode') == 'auto'
                and not plan.get('degrade_reason')
                and (plan.get('source_duration') or 0) <= VISUAL_MAX_SOURCE_SEC
            )
            try:
                drafts = subtitle_drafts(video, prefs, plan['source_duration'], (plan.get('overrides') or {}).get('instruction', ''),
                                         auto_frame_review=can_frame_review,
                                         selection_log=selection)
                return (drafts, [], {'selection': selection}) if selection else drafts
            except PipelineFailure as error:
                if not _can_fallback_subtitle_to_visual(error, plan, video):
                    raise
                logger.info(
                    'Gameplay commentary subtitle failure (%s) on %s; falling back to visual highlight analysis',
                    error.code, project_id,
                )
                route = 'visual'
                prefs = prefs.model_copy(update={'goal': 'highlight'})
        if route == 'subtitle' or prefs.goal == 'content':
          try:
            clips = run_content(project_id, video, min_sec, label) if min_sec else run_content(project_id, video)
          except ContentPipelineFailure as error:
            if not _can_fallback_subtitle_to_visual(error, plan, video):
                raise
            logger.info(
                'Subtitle route failure (%s) on %s; falling back to visual highlight analysis',
                error.code, project_id,
            )
            route = 'visual'
            prefs = prefs.model_copy(update={'goal': 'highlight'})
          else:
            source_duration = float(intelligence._probe(video).get('duration') or 0)
            drafts = _drafts_from_content_clips(
                project_id,
                clips,
                prefs,
                source_duration,
                window=(plan.get('overrides') or {}).get('source_window'),
                origin='auto-content',
                include_score=True,
            )
            if not drafts:
                raise UserFacingError('没有提取到可渲染的内容片段，请检查字幕或重新导入', code='timeline_empty')
            return drafts
    if route != 'visual':
        raise UserFacingError('没有可用的自动分析路径，请检查模型设置后重试', code='llm_not_configured')
    if not intelligence.ready():
        raise UserFacingError('请先在设置中配置视觉理解模型', code='llm_not_configured')
    try:
        window = (plan.get('overrides') or {}).get('source_window')
        analyze_kwargs = {'window': window} if isinstance(window, dict) and window.get('end') is not None else {}
        if plan.get('content_type') == 'gameplay' and prefs.goal == 'highlight':
            events, coverage = analyze(video, prefs, gameplay=True, **analyze_kwargs)
        else:
            events, coverage = analyze(video, prefs, **analyze_kwargs)
        drafts = make_drafts(events, prefs, plan.get('overrides', {}).get('instruction', ''), source_duration=intelligence._probe(video).get('duration'))
        if isinstance(window, dict) and window.get('end') is not None:
            try:
                win_start = float(window.get('start', 0) or 0)
                win_end = float(window['end'])
            except (TypeError, ValueError):
                win_start = win_end = None
            if win_start is not None and win_end is not None and win_end > win_start:
                filtered = []
                for draft in drafts:
                    scenes = []
                    for scene in draft.get('scenes') or []:
                        try:
                            s = float(scene.get('start', 0))
                            e = float(scene.get('end', 0))
                        except (TypeError, ValueError):
                            continue
                        if e <= win_start or s >= win_end:
                            continue
                        scene = {**scene, 'start': max(s, win_start), 'end': min(e, win_end)}
                        if scene['end'] > scene['start']:
                            scenes.append(scene)
                    if scenes:
                        filtered.append({**draft, 'scenes': scenes})
                drafts = filtered
    except Exception as error:
        if _can_fallback_visual_to_subtitle(error, video, plan):
            logger.warning(
                'Visual analysis failed on %s (%s); automatically falling back to subtitle route',
                project_id,
                type(error).__name__,
            )
            from backend.services.platform_strategy import long_form_minimum
            min_sec, label = long_form_minimum(platforms)
            clips = run_content(project_id, video, min_sec, label) if min_sec else run_content(project_id, video)
            source_duration = float(intelligence._probe(video).get('duration') or 0)
            fallback_drafts = _drafts_from_content_clips(
                project_id,
                clips,
                prefs,
                source_duration,
                window=(plan.get('overrides') or {}).get('source_window'),
                origin='auto-content',
                include_score=True,
            )
            if fallback_drafts:
                plan['degrade_reason'] = 'visual_production_subtitle_fallback'
                return fallback_drafts
        if isinstance(error, ValueError):
            # A silent source that the visual route could not cut (RC156 Win QA #19): explain the missing
            # sound and point to an SRT instead of a bare 「没有找到可用镜头」. Model/network errors
            # (VisionRequestError) keep their own message.
            from backend.pipeline import media_precheck
            silent = media_precheck.silent_visual_failure(video, srt_available=(Path(video).parent / 'input.srt').is_file())
            if silent is not None:
                raise silent from error
        raise
    return drafts, [event.model_dump() for event in events], coverage


def _source_has_burned_subtitles(project_id, video=None):
    """Detect once per project and cache on the generation; detection failure means 'no'."""
    cached = (store.read(project_id).get('generation') or {}).get('source_has_burned_subtitles')
    if cached is not None:
        return bool(cached)
    try:
        from backend.services.publish_export import _probe
        from backend.services.studio.burned_subtitles import detect
        video = video or source(project_id)
        found, band = detect(video, float(_probe(video).get('duration') or 0))
    except Exception as error:  # noqa: BLE001 - never block output on a heuristic
        logger.warning('Burned subtitle detection failed: %s', type(error).__name__)
        found, band = False, None
    language = _burned_caption_language(video, found, (store.read(project_id).get('source_meta') or {}).get('title', ''))
    if language == 'none':
        found, language = False, None  # the vision model saw no captions: the pixel heuristic was fooled by scene text

    def remember(data):
        if data.get('generation') is not None:
            data['generation']['source_has_burned_subtitles'] = found
            if language:
                data['generation']['burned_caption_language'] = language
            if found and band:
                data['generation']['burned_caption_band'] = list(band)
    store.change(project_id, remember)
    return found


def _caption_mask(project_id, strategy_id, *, requested_language=None):
    """The burned caption band to blur out of this version, or None.

    An English platform must not show the source's Chinese (or other non-English) captions
    unless the user explicitly requested a non-English output language: the band is blurred
    and the version is framed and captioned like a caption-free source.
    """
    from backend.services.platform_strategy import platform_strategy
    generation = store.read(project_id).get('generation') or {}
    band, language = generation.get('burned_caption_band'), generation.get('burned_caption_language')
    if not (generation.get('source_has_burned_subtitles') and band and language and language != 'en'):
        return None
    target_audience = (
        requested_language
        if requested_language in ('zh', 'en', 'ja', 'fa')
        else platform_strategy(strategy_id).audience_language
    )
    return list(band) if target_audience == 'en' else None


BURNED_LANGUAGE_PROMPT = (
    '这几张图是同一个视频画面的底部区域。判断画面上有没有烧录的对白字幕（随说话变化的字幕条），以及它是哪种语言。'
    '台标、角标、logo、产品名、幻灯片或屏幕上的文字都不算字幕。'
    '只返回 JSON：{"language":"zh|en|ja|fa|ko|other|none"}（none 表示没有对白字幕）。'
)


def _burned_caption_language(video, found, title=''):
    """Language of the captions burned into the picture.

    The speech language is not enough: foreign interviews often carry English captions. The vision
    model reads them when one is set up; otherwise captions are taken to be written for the
    video's own audience, i.e. in the language of its title. None means unknown (packaging then
    assumes the speech language).
    """
    if not found:
        return None
    from backend.services.studio.packaging import source_language
    guess = source_language([title]) if title else None
    guess = guess if guess in ('zh', 'en', 'ja', 'fa') else None
    if not intelligence.source_frame_analysis_allowed():
        return guess
    import base64
    import subprocess
    import tempfile
    from backend.utils.ffmpeg_utils import get_ffmpeg_path
    try:
        from backend.services.publish_export import _probe
        duration = float(_probe(video).get('duration') or 0)
        with tempfile.TemporaryDirectory(prefix='ac-captions-') as folder:
            frames = []
            for index, at in enumerate((duration * 0.3, duration * 0.5, duration * 0.7)):
                path = Path(folder) / f'{index}.jpg'
                subprocess.run([get_ffmpeg_path(), '-v', 'error', '-ss', f'{at:.2f}', '-i', str(video), '-frames:v', '1',
                                '-vf', 'crop=iw:ih*0.35:0:ih*0.65,scale=960:-2', '-y', str(path)], check=True, capture_output=True, timeout=30)
                frames.append({'type': 'image_url', 'image_url': {'url': 'data:image/jpeg;base64,' + base64.b64encode(path.read_bytes()).decode()}})
            from backend.services.studio.vision_settings import effective
            with llm_usage.stage('burned_captions'):
                answer = intelligence.vision_call([{'type': 'text', 'text': BURNED_LANGUAGE_PROMPT}, *frames], {**effective(), 'quick_screening': True})
        language = str((answer or {}).get('language') or '').lower()
        return language if language in ('zh', 'en', 'ja', 'fa', 'ko', 'other', 'none') else guess
    except Exception as error:  # noqa: BLE001 - fall back to the title's language
        logger.warning('Burned caption language unknown: %s', type(error).__name__)
        return guess


def _prepare_speaker_framing(platforms):
    """Start the on-demand face-detection install as soon as a vertical output is requested."""
    from backend.services.platform_strategy import platform_strategy
    if not any(platform_strategy(p).aspect == 'portrait' for p in platforms):
        return
    try:
        from backend.services.studio import framing
        framing.start_install()
    except Exception as error:  # noqa: BLE001 - framing is an enhancement, never a blocker
        logger.warning('Framing install could not start: %s', type(error).__name__)


def _speaker_framing(value, video, *, window=None, wait_sec=120, scans=None, cues=None):
    """Speaker-following crop tracks for a vertical draft (or the given output window).

    Returns (scenes, framing): `speaker` when faces drive the crop, `full_frame` when the clip has
    nobody to follow, `full_frame_pending` when the detector is not available yet.
    """
    from backend.core.job_budget import ensure_clip_job_budget, pause_clip_job_budget
    ensure_clip_job_budget()
    # Detector installation, frame decoding and face tracking are local work, just like
    # Whisper and encoding. Preserve the remaining request budget even on fallback.
    with pause_clip_job_budget():
        return _local_speaker_framing(value, video, window=window, wait_sec=wait_sec, scans=scans, cues=cues)


def _local_speaker_framing(value, video, *, window, wait_sec, scans, cues):
    from backend.services.studio import framing
    deadline = monotonic() + wait_sec
    while not framing.is_installed() and framing.get_status().get('status') == 'installing' and monotonic() < deadline:
        sleep(2)
    if not framing.is_installed():
        return None, 'full_frame_pending'
    from backend.services.publish_export import _probe
    info = _probe(video)
    if not info.get('width') or not info.get('height'):
        return None, 'full_frame'
    draft = Draft.model_validate({**value, 'aspect': 'portrait', 'layout': 'crop'})
    # Detection does not depend on the window: one pass serves the interview and podcast crops.
    key = tuple((scene.start, scene.end) for scene in draft.scenes)
    if scans is None or key not in scans:
        from backend.core.project_cancellation import JobStopped, ProjectDeleted, ServiceRestarted
        try:
            detected = framing.scan_speakers(video, draft.scenes)
        except (JobStopped, ProjectDeleted, ServiceRestarted):
            raise
        except Exception as error:  # noqa: BLE001 - Wave 2 2-6: framing crash/timeout degrades to full frame
            logger.warning('Local speaker framing failed; falling back to full frame: %s', type(error).__name__)
            return None, 'full_frame'
        if scans is None:
            scans = {}
        scans[key] = detected
    result = framing.auto_frame(video, draft, int(info['width']), int(info['height']), window=window, scans=scans[key], cues=cues)
    tracks = {scene['id']: scene for scene in result['scenes']}
    if not any(scene.get('faces') for scene in result['scenes']):
        return None, 'full_frame'
    scenes = [{**scene, 'crop_x': tracks[scene['id']]['crop_x'], 'crop_track': tracks[scene['id']]['crop_track'],
               'framing_source': 'auto', 'framing_adjusted': False} for scene in value['scenes']]
    return scenes, 'speaker'


INTERVIEW_WINDOW = (1080, 810)  # 4:3 speaker window of the interview template


def _project_strategy(project_id, strategy_id):
    """Visual template is a preference; platform language, dimensions and limits stay intact."""
    from dataclasses import replace
    from backend.services.platform_strategy import platform_strategy
    strategy = platform_strategy(strategy_id)
    style = (store.read(project_id).get('generation') or {}).get('portrait_style', 'auto')
    template = {'interview': 'interview_zh', 'podcast': 'podcast_en'}.get(style)
    return replace(strategy, template=template) if template and strategy.aspect == 'portrait' else strategy


def _framing_cues(project_id):
    """Speaker cues for the crop. A missing project is no transcript, and it must not create one."""
    try:
        from backend.core.path_utils import get_projects_directory
        project_dir = get_projects_directory() / str(project_id)
        if not project_dir.is_dir():
            return []
        from backend.services.publish_export import _load_srt_entries
        from backend.services.studio import framing
        return framing.cues_from_entries(_load_srt_entries(project_id))
    except Exception as error:  # noqa: BLE001 - framing still follows the frontal face without a transcript
        logger.warning('Framing cues unavailable: %s', type(error).__name__)
        return []


def _apply_framing(project_id, value, strategy_id, video, burned, cache, portrait_crop=False):
    """Pick true vertical speaker framing when it is safe; otherwise keep the full frame on a backdrop.

    Burned-in captions would be cut by a 9:16 window, so those sources always keep the full frame.
    Tracks depend only on the scenes, so one detection pass is shared by every vertical platform.
    The interview template frames a 4:3 window instead; without a track it shows the whole frame.
    HTML portrait templates cover the full 9:16 frame, so `portrait_crop` frames that window even
    when the platform's classic template is the 4:3 interview. Burned-caption and no-face fallbacks
    stay on the classic layout.
    """
    strategy = _project_strategy(project_id, strategy_id)
    if strategy.aspect != 'portrait':
        return value, None
    interview = strategy.template == 'interview_zh'
    fallback_layout = 'window' if interview else 'blur'
    if burned and _caption_mask(project_id, strategy_id, requested_language=value.get('language')):
        burned = False  # the band is blurred out, so cropping cannot cut captions anyone reads
    if burned:
        plain = [{**scene, 'crop_x': None, 'crop_track': None, 'framing_source': None, 'framing_adjusted': False} for scene in value['scenes']]
        return {**value, 'scenes': plain, 'layout': fallback_layout}, 'full_frame_captions'
    window = None if portrait_crop else (INTERVIEW_WINDOW if interview else None)
    key = (tuple((scene['start'], scene['end']) for scene in value['scenes']), window)
    if 'cues' not in cache:
        cache['cues'] = _framing_cues(project_id)
    if key not in cache:
        try:
            cache[key] = _speaker_framing(value, video, window=window, scans=cache.setdefault('scans', {}), cues=cache['cues'])
        except (project_cancellation.JobStopped, project_cancellation.ProjectDeleted, project_cancellation.ServiceRestarted):
            raise
        except Exception as error:  # noqa: BLE001 - fall back to the full frame rather than fail output
            logger.warning('Speaker framing failed: %s', type(error).__name__)
            capture_studio_exception(error, 'auto_frame')
            cache[key] = (None, 'full_frame')
    scenes, framing = cache[key]
    if scenes is None:
        # Drop tracks inherited from another platform's framing: they were computed for a different window.
        plain = [{**scene, 'crop_x': None, 'crop_track': None, 'framing_source': None, 'framing_adjusted': False} for scene in value['scenes']]
        layout = fallback_layout
        explicit_layout = None
        try:
            explicit_layout = (store.read(project_id).get('generation') or {}).get('portrait_layout')
        except Exception:  # noqa: BLE001 - unit tests without persisted project state
            explicit_layout = None
        if explicit_layout in ('crop', 'blur'):
            layout = explicit_layout
        elif not interview and layout == 'blur':
            # #796: an already-vertical source (height > width) should not get blurred top/bottom
            # bars when no face track is available; keep 'crop' to fill 9:16 cleanly.
            try:
                from backend.services.publish_export import _probe
                info = _probe(video) or {}
                sw, sh = int(info.get('width') or 0), int(info.get('height') or 0)
                if sw > 0 and sh > 0 and sh > sw:
                    layout = 'crop'
            except Exception:  # noqa: BLE001
                pass
        return {**value, 'scenes': plain, 'layout': layout}, framing
    layout = 'crop' if portrait_crop or not interview else 'window'
    return {**value, 'scenes': scenes, 'layout': layout}, framing


def _variant_picture_layout(value, framing, use_html):
    if not framing:
        return None
    if not use_html or framing == 'full_frame_captions':
        return value.get('layout')
    if framing in ('full_frame', 'full_frame_pending') and value.get('layout') != 'crop':
        # Without a track, keep the speaker or slides in the frame while still painting the template.
        return 'blur'
    return 'crop'


def _draft_source_language(value, cache) -> str:
    """Detect the clip's spoken/subtitle language from cached SRT rows (falling back to draft text)."""
    from backend.services.studio import packaging
    entries = (cache or {}).get('entries') or []
    lines = packaging.draft_lines(entries, value.get('scenes') or []) if entries else []
    if lines:
        return packaging.source_language([line['text'] for line in lines])
    return packaging.source_language([str(value.get('title') or ''), str(value.get('hook') or '')])


def _audience_title(value, strategy_id, post, *, source_lang=None, burned_language=None):
    """The version's title in its audience's language: clip titles are written in Chinese."""
    from backend.services.platform_strategy import platform_strategy
    from backend.services.studio.packaging import CJK, effective_audience_language
    pkg_audience = (value.get('packaging') or {}).get('audience_language')
    audience = pkg_audience or effective_audience_language(
        platform_strategy(strategy_id).audience_language,
        source_lang or 'other',
        burned_language=burned_language,
        requested_language=value.get('language'),
    )
    if audience != 'en' or not CJK.search(value.get('title') or ''):
        return value
    from backend.services.studio.packaging import foreign_for
    lines = (value.get('packaging') or {}).get('title_lines') or []
    english = ' '.join(lines) if lines and not any(foreign_for('en', line) for line in lines) else (post or {}).get('title', '')
    if not english or foreign_for('en', english):
        # No English title came back: an English caption line beats the Chinese clip title.
        cues = (value.get('packaging') or {}).get('cues') or []
        english = next((cue['text'] for cue in cues if cue.get('text') and not foreign_for('en', cue['text'])), '') or 'Untitled clip'
    return {**value, 'title': english[:120]}


def _content_key(value):
    return tuple((scene['start'], scene['end']) for scene in value['scenes'])


def _posts_for(project_id, items, cache):
    """{(content key, strategy id): post copy}: one model call per clip covering all its platforms, side by side."""
    from backend.pipeline.concurrency import map_chunks
    from backend.core.job_budget import JobDurationExceeded, clip_step_budget, ensure_clip_job_budget
    from backend.core.project_cancellation import JobStopped, ProjectDeleted, ServiceRestarted
    from threading import Lock
    from backend.services.studio import packaging, post_copy
    _packaging_inputs(project_id, cache)
    clips = {}
    for strategy_id, value in items:
        clips.setdefault(_content_key(value), (value, []))[1].append(strategy_id)
    completed = {}
    completed_lock = Lock()

    def one(entry):
        key, (value, platforms) = entry
        lines = [line['text'] for line in packaging.draft_lines(cache['entries'], value['scenes'])]
        title = ((value.get('packaging') or {}).get('title_lines') and ''.join(value['packaging']['title_lines'])) or value.get('title', '')
        posts = post_copy.build_posts(title, lines, platforms, source=cache.get('names', ''),
                                      burned_language=cache.get('burned_language'),
                                      requested_language=value.get('language'))
        if (cache.get('gameplay') and 'original' in posts
                and value.get('origin') in ('subtitle-highlight', 'visual-highlight')):
            # The original-format publish card shares the reviewed clip title.
            # Platform adaptations keep their own language and length contracts.
            posts['original']['title'] = post_copy.fallback(value['title'], 'original')['title']
        with completed_lock:
            completed[key] = posts

    try:
        # Publishing descriptions are optional. A small model can keep streaming
        # them indefinitely; do not spend the entire generation budget before
        # any of the already prepared videos can enter rendering.
        with clip_step_budget(post_copy.POST_COPY_BUDGET_SEC, reserve_seconds=30), llm_usage.stage('post_copy'):
            map_chunks(one, clips.items(), stop_on_error=True)
    except JobDurationExceeded:
        ensure_clip_job_budget()  # parent expiration remains a real job failure
        logger.warning('Post copy step timed out; keeping completed copy and rendering prepared clips')
    except (JobStopped, ProjectDeleted, ServiceRestarted):
        raise
    except Exception as error:  # noqa: BLE001 - copy is never a blocker
        logger.warning('Post copy failed: %s', type(error).__name__)
    return {(key, platform): post for key, by_platform in completed.items() for platform, post in by_platform.items()}


def _design_covers(project_id, draft, job_id):
    """Design the cover of every variant this render belongs to; never fails the render."""
    from backend.services.obs.billing import is_obs
    if is_obs(project_id):
        return
    from backend.services.studio import publish_kit
    state = store.read(project_id)
    targets = [item for item in state.get('output_variants', []) if item.get('render_job_id') == job_id]
    if not targets:
        # Standalone editor exports have no platform variant or publish kit.
        from backend.services import cover
        job = next((j for j in state.get('jobs', []) if j['job_id'] == job_id), {})
        result = job.get('result') or {}
        if not job or job.get('variant_links'):
            return
        platform = 'douyin' if result.get('height', 0) > result.get('width', 0) else 'bilibili'
        try:
            clip = publish_kit.clip_id(job_id)
            if not cover.get_cover(project_id, clip, platform):
                cover.generate_cover(project_id=project_id, clip_id=clip, platform=platform)
        except Exception as error:  # The saved video is usable and its cover can be retried.
            logger.warning('Export cover failed: %s', type(error).__name__)
        return
    designed = []
    for variant in targets:
        try:
            publish_kit.design_cover(project_id, source(project_id), draft.model_dump() if hasattr(draft, 'model_dump') else draft,
                                     job_id, variant['strategy_id'], (variant.get('post') or {}).get('title', ''), variant_id=variant['id'])
            designed.append(variant['id'])
        except Exception as error:  # Use the exported video if the original frame is unavailable.
            store.raise_owned_read_error(error)
            try:
                publish_kit.redesign_local_cover(project_id, job_id, variant['strategy_id'],variant_id=variant['id'])
                designed.append(variant['id'])
            except Exception as fallback_error:
                store.raise_owned_read_error(fallback_error)
                logger.warning('Cover design failed: %s / %s', type(error).__name__, type(fallback_error).__name__)
    if designed:
        def mark(data):
            for item in data.get('output_variants', []):
                if item['id'] in designed and item.get('render_job_id') == job_id and item.get('cover') != 'ai':
                    item['cover'] = 'design'
        store.change(project_id, mark)
    for variant in targets:
        try:
            request_ai_cover(project_id, variant['id'], job_id)
        except Exception as error:  # Optional AI cover config/dispatch errors must never fail a completed render.
            from backend.core import project_cancellation
            if isinstance(error, (project_cancellation.ProjectDeleted, project_cancellation.JobStopped)):
                raise
            store.raise_owned_read_error(error)
            logger.warning('Optional AI cover request skipped after render: %s', type(error).__name__)


# Cap background cover work to 1 worker so PIL/OpenCV jobs do not spike RAM alongside renders on 8GB machines.
cover_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix='studio-cover')


def request_ai_cover(
    project_id, variant_id, render_job_id=None, *, allow_local=False, options=None, title=None, allow_reference_once=False
):
    """Share one tracked AI task between automatic covers and requests from the output card."""
    from backend.services import cover

    cfg = cover.load_config()
    from backend.services import cover_brief as cb
    from backend.services.studio import publish_kit

    explicit = render_job_id is None and not allow_local
    if explicit and options is None:
        options = cb.Options(mode="editorial_edit")
    mode = options.mode if options else getattr(cfg, "design_mode", "crop_grade_text_only")
    can_send = cfg.allow_send_frame or bool(allow_reference_once)
    use_model = mode == "editorial_edit" and cfg.enabled and cfg.configured and can_send
    if not (use_model or allow_local):
        logger.info(
            "AI cover skipped: project=%s variant=%s mode=%s enabled=%s configured=%s allow_send_frame=%s allow_reference_once=%s model=%s",
            project_id, variant_id, mode, cfg.enabled, cfg.configured, cfg.allow_send_frame, bool(allow_reference_once), getattr(cfg, "model", ""),
        )
        return None
    job_id = uuid.uuid4().hex

    def claim(data):
        variant = next((item for item in data["output_variants"] if item["id"] == variant_id), None)
        if variant is None:
            raise FileNotFoundError("成片版本不存在")
        if render_job_id and variant.get("render_job_id") != render_job_id:
            return None
        active = variant.get("cover_job")
        signature = [title, options.model_dump() if options else None, bool(allow_reference_once)]
        if (
            active
            and active.get("design_request") == signature
            and active.get("render_job_id", variant.get("render_job_id")) == variant.get("render_job_id")
            and active["status"] in ("queued", "running")
        ):
            return active
        variant["cover_job"] = {
            "job_id": job_id,
            "render_job_id": variant.get("render_job_id"),
            "status": "queued",
            "instance": store.INSTANCE,
        }
        variant["cover_job"]["reuse"] = bool(render_job_id and not allow_local)
        variant["cover_job"]["allow_reference_once"] = bool(allow_reference_once)
        variant["cover_job"]["design_request"] = signature
        # Legacy records may have no rendered output yet. They have no cover slot to reserve.
        if variant.get("render_job_id") and variant.get("strategy_id"):
            slot = publish_kit.cd_meta_path(project_id, variant["render_job_id"], variant["strategy_id"], variant_id)
            variant["cover_job"]["design_token"] = cb.begin(slot)
        return variant["cover_job"]

    with store.lock:
        claimed = store.change(project_id, claim)
        if not claimed:
            return None
        if claimed["job_id"] == job_id:
            try:
                mode = "ai" if use_model else "local"
                cover_executor.submit(
                    _ai_cover_job,
                    project_id,
                    variant_id,
                    job_id,
                    mode=mode,
                    _io_receipt=("cover", variant_id, job_id),
                )
            except Exception as error:  # noqa: BLE001 - preserve the ready video and designed cover
                store.remember_submission_rejection(
                    project_id, ("cover", variant_id, job_id), error_code=studio_error_code(error)
                )
                logger.warning("AI cover dispatch failed: %s", type(error).__name__)
                _update_cover_job(
                    project_id, variant_id, job_id, status="failed", error="AI 封面任务未能启动，请重试"
                )
        return ai_cover_status(project_id, variant_id)


def ai_cover_status(project_id, variant_id):
    variant = next((item for item in store.read(project_id)['output_variants'] if item['id'] == variant_id), None)
    if variant is None or not variant.get('cover_job'):
        raise FileNotFoundError('封面任务不存在')
    return {
        key: value
        for key, value in variant['cover_job'].items()
        if key not in ('instance', 'design_request', 'design_token', 'reuse', 'allow_reference_once')
    }


def _update_cover_job(project_id, variant_id, job_id, *, cover_kind='ai', **values):
    def update(data):
        variant = next(item for item in data['output_variants'] if item['id'] == variant_id)
        job = variant.get('cover_job') or {}
        if job.get('job_id') == job_id:
            job.update(values)
            if values.get('status') == 'completed' and job.get('render_job_id', variant.get('render_job_id')) == variant.get('render_job_id'):
                variant['cover'] = cover_kind
    store.change(project_id, update)


@_tracked('ai_cover')
def _ai_cover_job(project_id, variant_id, job_id, *, mode="ai"):
    from backend.services.studio import publish_kit

    made = False
    cover_kind = "ai"
    try:
        _update_cover_job(project_id, variant_id, job_id, status="running")
        variant = next(
            item for item in store.read(project_id).get("output_variants", []) if item["id"] == variant_id
        )
        task = variant.get("cover_job") or {}
        if task.get("job_id") != job_id:
            return
        render_id = task.get("render_job_id", variant.get("render_job_id"))
        strategy_id = variant.get("strategy_id")
        if not render_id or not strategy_id or render_id != variant.get("render_job_id"):
            _update_cover_job(project_id, variant_id, job_id, status="failed", error="成片版本缺少可用的渲染记录")
            return
        args = (project_id, render_id, strategy_id)
        from backend.services import cover_brief as cb

        design_request = task.get("design_request") or (None, None)
        title, values = design_request[0], design_request[1]
        params = dict(
            title=title,
            variant_id=variant_id,
            reuse=task.get("reuse", False),
            options=cb.Options.model_validate(values) if values else None,
            request_token=task.get("design_token"),
            allow_reference_once=bool(task.get("allow_reference_once")),
        )
        if mode == "ai":
            with llm_usage.tracking(project_id), llm_usage.timed("ai_cover"):
                result = publish_kit.ai_cover(*args, **params)
                made = bool(result)
                cover_kind = "design" if result in ("local_design", "source_frame") else "ai"
        else:
            with llm_usage.tracking(project_id):
                publish_kit.redesign_local_cover(*args, **params)
            cover_kind, made = "design", True
    except Exception as error:  # noqa: BLE001 - the designed cover stays
        store.raise_owned_read_error(error)
        logger.warning("AI cover job failed: %s", type(error).__name__)
        made = False
    _update_cover_job(
        project_id,
        variant_id,
        job_id,
        cover_kind=cover_kind,
        **({"status": "completed"} if made else {"status": "failed", "error": "AI 封面未生成，已保留原封面"}),
    )


def update_post(project_id, variant_id, post):
    """Save the user's edited copy for one variant (limits re-applied)."""
    from backend.services.studio import post_copy
    from backend.services.studio.models import PostCopy
    state = store.read(project_id)
    variant = next((item for item in state.get('output_variants', []) if item['id'] == variant_id), None)
    if not variant:
        raise FileNotFoundError('成片版本不存在')
    rules = post_copy.RULES.get(variant['strategy_id'], post_copy.RULES['original'])
    clean = PostCopy(title=post_copy._fit(post_copy._clean(post.title), rules.title_max) or variant.get('post', {}).get('title', ''),
                     description=post_copy._fit(post_copy._clean(post.description), rules.description_max),
                     tags=post_copy._tags(post.tags, rules)).model_dump()
    store.change(project_id, lambda data: next(item for item in data['output_variants'] if item['id'] == variant_id).update(post=clean))
    return clean


def _packaging_inputs(project_id, cache):
    """Subtitle rows and listing names shared by every packaging call of one batch."""
    if 'entries' not in cache:
        from backend.services.publish_export import _load_srt_entries
        try:
            cache['entries'] = _load_srt_entries(project_id)
        except Exception:  # noqa: BLE001 - no subtitles: packaging falls back to the title only
            cache['entries'] = []
        state = store.read(project_id)
        meta = state.get('source_meta') or {}
        cache['names'] = f"{meta.get('title', '')} {meta.get('channel', '')}"
        cache['burned_language'] = (state.get('generation') or {}).get('burned_caption_language')
        cache['gameplay'] = (state.get('plan') or {}).get('content_type') == 'gameplay'


def _prefetch_packaging(project_id, items, burned, cache):
    """Run the packaging model calls of a batch side by side (one per distinct content and template).

    Keep completed packages when the optional phase expires; remaining drafts use
    deterministic fallback captions so model formatting cannot block rendering.
    """
    from backend.pipeline.concurrency import map_chunks
    from backend.core.job_budget import JobDurationExceeded, clip_step_budget, ensure_clip_job_budget
    from backend.services.studio import packaging
    _packaging_inputs(project_id, cache)  # load shared inputs once, before the threads
    first = {}
    for strategy_id, value in items:
        strategy = _project_strategy(project_id, strategy_id)
        key = (
            tuple((scene['start'], scene['end']) for scene in value['scenes']),
            strategy.template,
            strategy.audience_language,
            value.get('language') or 'source',
        )
        first.setdefault(key, (strategy_id, value))
    def one(item):
        ensure_clip_job_budget()
        return _apply_packaging(project_id, item[1], item[0], burned, cache)

    try:
        with clip_step_budget(packaging.PACKAGING_BUDGET_SEC, reserve_seconds=30):
            map_chunks(one, first.values(), stop_on_error=True)
    except JobDurationExceeded:
        ensure_clip_job_budget()  # expiration of the whole job is still terminal
        logger.warning('Packaging step timed out; keeping completed packages and available source captions')
        for strategy_id, value in first.values():
            _apply_packaging(project_id, value, strategy_id, burned, cache, allow_model=False)


def _apply_packaging(project_id, value, strategy_id, burned, cache, *, allow_model=True):
    """Attach template packaging (title, captions, nameplates, tags) for vertical templates.

    One model call per scene set and template; every vertical platform of the same audience
    reuses it. Only the subtitle rows this draft uses are sent.
    """
    strategy = _project_strategy(project_id, strategy_id)
    mask = _caption_mask(project_id, strategy_id, requested_language=value.get('language')) if burned else None
    value = {**{key: item for key, item in value.items() if key != 'caption_mask'}, **({'caption_mask': mask} if mask else {})}
    if mask:
        burned = False
    if strategy.template not in ('interview_zh', 'podcast_en'):
        return {key: item for key, item in value.items() if key != 'packaging'}  # never inherit another template's packaging
    from backend.services.studio import packaging
    _packaging_inputs(project_id, cache)
    key = (
        tuple((scene['start'], scene['end']) for scene in value['scenes']),
        strategy.template,
        strategy.audience_language,
        value.get('language') or 'source',
    )
    if key not in cache:
        lines = packaging.draft_lines(cache['entries'], value['scenes'])
        used = cache.setdefault('palettes', [])
        with llm_usage.stage('packaging'):
            cache[key] = packaging.build_packaging(value, lines, strategy, burned=burned, burned_language=cache.get('burned_language'),
                                                   known_names=cache['names'],
                                                   avoid_palettes=tuple(used[-2:]), **({} if allow_model else {'allow_model': False}))
        if cache[key].get('palette'):
            used.append(cache[key]['palette'])
    return {**value, 'packaging': cache[key]}


def _fit_platform_limit(project_id, value, strategy):
    """Trim a draft to the platform's hard length limit at the last subtitle sentence end.

    Only strategies with a real platform cap (YouTube Shorts) set `max_duration_sec`; every
    other platform keeps the complete moment. Returns (draft, trimmed_to_seconds_or_None).
    """
    limit = strategy.max_duration_sec
    scenes = value.get('scenes', [])
    if not limit or sum(s['end'] - s['start'] for s in scenes) <= limit:
        return value, None
    try:
        from backend.services.publish_export import _load_srt_entries, to_seconds
        ends = sorted(to_seconds(e['end_time']) for e in _load_srt_entries(project_id) if e.get('end_time'))
    except Exception:  # noqa: BLE001 - no subtitles: fall back to an exact cut
        ends = []
    remaining, kept = float(limit), []
    for scene in scenes:
        length = scene['end'] - scene['start']
        if length <= remaining:
            kept.append(scene)
            remaining -= length
            if remaining <= 0:
                break
            continue
        target = scene['start'] + remaining
        boundary = [end for end in ends if scene['start'] + 1 < end <= target]
        kept.append({**scene, 'end': max(boundary) if boundary else target})
        break
    return {**value, 'scenes': kept}, limit


def _still_this_run(data, attempt_id, run_id) -> bool:
    """A late failure may write only the run that still owns the generation. A newer attempt is left alone."""
    analysis = data.get('analysis') or {}
    if run_id and analysis.get('run_id') not in (None, run_id):
        return False
    generation = data.get('generation') or {}
    if attempt_id is not None and generation.get('attempt_id') != attempt_id:
        return False
    if _is_cancelled_record(analysis) or _is_cancelled_record(generation):
        return False
    open_now = attempts.current(data)
    if attempt_id is not None and open_now and open_now.get('attempt_id') != attempt_id:
        return False
    return True


def _build_budget_rescue_outputs(project_id, plan, video, generation, platforms, branding):
    """Build zero-LLM renderable drafts/variants from saved checkpoint or local fallback on job_budget."""
    from backend.services.platform_strategy import platform_strategy
    from backend.services.studio import production_checkpoint

    base_drafts, events, coverage, rescue_source = production_checkpoint.build_budget_rescue_drafts(
        project_id, video, plan
    )
    if not base_drafts:
        return [], [], [], None, None
    target_platforms = list(platforms or ['douyin'])
    derived_drafts = []
    variants = []
    limit = _render_limit(generation.get('features'))
    for idx, raw_base in enumerate(base_drafts):
        base = {key: item for key, item in raw_base.items() if key not in (SCORE_KEY, LONG_ONLY_KEY)}
        for strategy_id in target_platforms:
            strategy = platform_strategy(strategy_id)
            value, trimmed = _fit_platform_limit(project_id, {**base, 'id': uuid.uuid4().hex, 'revision': 1}, strategy)
            draft = _apply_strategy(
                value, strategy_id, burned_subtitles=False, layout=None,
                output_captions=_snapshotted_captions(generation),
            )
            derived_drafts.append(draft.model_dump())
            variants.append({
                'id': uuid.uuid4().hex, 'draft_id': draft.id, 'draft_revision': draft.revision,
                'strategy_id': strategy_id, 'strategy_version': 1, 'branding': branding,
                'status': 'queued' if idx < limit else 'on_demand', 'created_at': store.now(),
                **({'trimmed_to_sec': trimmed} if trimmed else {}),
            })
    return derived_drafts, variants, events, coverage, rescue_source


def _is_job_budget_error(error: BaseException) -> bool:
    from backend.core.job_budget import JobDurationExceeded
    if isinstance(error, JobDurationExceeded):
        return True
    if getattr(error, 'code', None) == 'job_budget':
        return True
    try:
        return studio_error_code(error) == 'job_budget'
    except Exception:  # noqa: BLE001
        return False


@_tracked('production')
def _auto_generate(project_id, plan):
    """Produce and render platform variants after the cheap screening pass."""
    from backend.core import project_cancellation
    from backend.core.job_budget import suspend_clip_job_budget
    started = monotonic()
    state = store.read(project_id)
    generation = state.get('generation') or {}
    attempt_id = generation.get('attempt_id')
    run_id = (state.get('analysis') or {}).get('run_id')
    platforms = generation.get('requested_platforms') or []
    branding = generation.get('branding') or {'outro_enabled': True, 'outro_version': 'v1'}
    skipped = []
    video = None
    try:
        video = source(project_id)
        rescue_source = None
        try:
            derived_drafts, variants, events, coverage = _initial_derive(project_id, plan, video, generation, platforms, branding, skipped)
        except Exception as derive_error:
            if not _is_job_budget_error(derive_error):
                raise
            with suspend_clip_job_budget():
                derived_drafts, variants, events, coverage, rescue_source = _build_budget_rescue_outputs(
                    project_id, plan, video, generation, platforms, branding
                )
            if not variants:
                raise
            logger.warning(
                'Studio production hit job_budget for %s; rescued %d variant(s) via %s',
                project_id, len(variants), rescue_source,
            )

        def persist(data):
            if _is_cancelled_record(data.get('analysis')) or _is_cancelled_record(data.get('generation')):
                raise project_cancellation.JobStopped(project_id)
            if not _still_this_run(data, attempt_id, run_id):
                raise store.ConflictError('这次制作已结束')
            data['drafts'].extend({**draft, 'updated_at': store.now()} for draft in derived_drafts)
            if events:
                data['events'] = events
            if coverage and 'selection' in coverage:
                data['generation']['game_selection'] = coverage
            if rescue_source:
                data['generation']['budget_rescued'] = True
                data['generation']['budget_rescue_source'] = rescue_source
            if not variants:
                if derived_drafts or events:
                    store.settle_attempt(
                        data,
                        kind='partial',
                        error='只找到适合作为素材的短高光，已保存在下方片段列表中，可继续剪辑。',
                        error_code='validation',
                        failure_stage='production',
                        route=_generation_route(data.get('plan')),
                        skipped=skipped,
                        duration_ms=round((monotonic() - started) * 1000),
                        guard=lambda d: _still_this_run(d, attempt_id, run_id),
                    )
                return
            attempts.own_outputs(data, variants)  # produced by this run's attempt and its plan
            data['output_variants'].extend(variants)
            data['generation'].update(status='rendering', skipped=skipped, started_at=data['generation'].get('started_at') or store.now(), **_generation_route(data.get('plan')))
            from backend.services.studio.failure_identity import carry_phase, carry_screening
            data['analysis'] = {**store.attempt_identity(data.get('analysis'), data.get('generation')), **carry_phase(data.get('analysis'), data.get('generation')), **carry_screening(data.get('analysis'), data.get('generation')), **_carried_progress(data.get('analysis')), 'status': 'running', 'phase': 'rendering', 'run_id': (data.get('analysis') or {}).get('run_id'), 'message': '正在生成可发布成片', 'instance': store.INSTANCE, 'created_at': store.now()}
        if rescue_source:
            with suspend_clip_job_budget():
                store.change(project_id, persist)
        else:
            store.change(project_id, persist)
        if not variants:
            if derived_drafts or events:
                mark_project(project_id, 'completed')
                return
            raise UserFacingError('只找到适合作为素材的短高光，已保存在下方片段列表中，可继续剪辑。')
        if rescue_source:
            with suspend_clip_job_budget():
                _dispatch_pending_variants(project_id)
        else:
            _dispatch_pending_variants(project_id)
    except project_cancellation.JobStopped:
        return
    except Exception as error:
        with suspend_clip_job_budget():
            _fail_generation(project_id, error, started, skipped, attempt_id, run_id)


def _fail_generation(project_id, error, started, skipped, attempt_id=None, run_id=None):
    """The failure branch of a generation run: attribution snapshot, run_id kept, duration_ms, mark_project.
    A round that took over the generation since is left alone."""
    store.raise_owned_read_error(error)
    capture_studio_exception(error, 'production')
    code = studio_error_code(error)
    context = studio_failure_context(error, 'production')
    try:
        from backend.services.studio.readiness import maybe_mark_quota_from_failure
        maybe_mark_quota_from_failure(error)
    except Exception:  # noqa: BLE001
        pass
    error_text = user_visible_error(error)
    def fail(data):
        return store.settle_attempt(data, kind='fail', error=error_text, error_code=code, skipped=skipped, context=context, duration_ms=round((monotonic() - started) * 1000), guard=lambda d: _still_this_run(d, attempt_id, run_id))
    if store.change(project_id, fail):
        mark_project(project_id, 'failed')


def _initial_derive(project_id, plan, video, generation, platforms, branding, skipped):
    """The first generation's derive step: content drafts -> platform variants (unchanged loop)."""
    from backend.services.platform_strategy import long_form_minimum, platform_strategy
    min_sec, _label = long_form_minimum(platforms)
    duration = _known_source_duration(video) if min_sec else None
    # A source that cannot hold the long-form minimum never reaches the model when that
    # platform is the whole job. Mixed selections still analyze, then skip only the long version.
    if min_sec and duration is not None and duration < min_sec and _platforms_are_long(platforms):
        _record_long_skips(platforms, (), skipped)
        raise UserFacingError(sentence('no_complete_version'), code='no_complete_version')
    from backend.core.job_budget import touch_clip_job_progress
    from backend.services.studio import production_checkpoint
    cached_production = (
        None if generation.get('fresh_retry')
        else production_checkpoint.load_production_checkpoint(project_id, video, plan)
    )
    if cached_production is not None:
        base_drafts, events, coverage = cached_production
        logger.info('Reused production checkpoint for %s (%d drafts)', project_id, len(base_drafts))
    else:
        produced = _content_drafts(project_id, plan, video, platforms)
        if isinstance(produced, tuple):
            base_drafts, events, coverage = produced
        else:
            base_drafts, events, coverage = produced, [], None
        if base_drafts:
            production_checkpoint.save_production_checkpoint(
                project_id, video, plan, base_drafts=base_drafts, events=events, coverage=coverage
            )
            touch_clip_job_progress()
    if (plan.get('content_type') == 'gameplay' and (plan.get('preferences') or {}).get('goal') == 'highlight'
            and base_drafts and all(d.get('origin') in ('visual-highlight', 'subtitle-highlight')
                                    and len(d['scenes']) == 1 for d in base_drafts)):
        from backend.services.studio.game_edits import assemble_game_edits
        base_drafts, reviewed = assemble_game_edits(base_drafts, video, plan)
        if not events:
            events = reviewed
        if not base_drafts:
            return [], [], events, coverage
    if min_sec and duration is not None:
        base_drafts = _ensure_long_coverage(base_drafts, duration, min_sec)
    variants = []
    derived_drafts = []
    burned = _source_has_burned_subtitles(project_id, video)
    framing_cache = {}
    packaging_cache = {}
    # Platform eligibility must precede the score limit: otherwise ten short clips
    # can exclude the only valid YouTube long clip and leave nothing to render.
    limit = _render_limit(generation.get('features'))
    scores = {draft['id']: draft[SCORE_KEY] for draft in base_drafts if SCORE_KEY in draft}
    automatic = {
        strategy_id: _automatic_drafts([base for base in base_drafts
            if _draft_usable(base, platform_strategy(strategy_id))], limit)
        for strategy_id in platforms
    }
    _record_long_skips(platforms, base_drafts, skipped)
    from backend.services.studio.template_choice import selected_template
    chosen = selected_template(generation)
    planned = []
    for base in base_drafts:
        source_id = base['id']
        long_only = bool(base.get(LONG_ONLY_KEY))
        base = {key: item for key, item in base.items() if key not in (SCORE_KEY, LONG_ONLY_KEY)}
        for strategy_id in platforms:
            strategy = platform_strategy(strategy_id)
            if long_only and strategy.duration_policy != 'long':
                continue
            if not _eligible_for_platform(base, strategy):
                continue
            value, trimmed = _fit_platform_limit(project_id, {**base, 'id': uuid.uuid4().hex, 'revision': 1}, strategy)
            now = source_id in automatic[strategy_id]
            use_html = bool(chosen) and strategy.aspect == 'portrait'
            framed = None  # on-demand versions are framed and packaged when the user asks (produce_variant)
            if now:
                with llm_usage.timed('framing'):
                    value, framed = _apply_framing(
                        project_id, value, strategy_id, video, burned, framing_cache, use_html,
                    )
            planned.append((strategy_id, value, trimmed, framed, now, use_html, source_id))
    with llm_usage.timed('packaging'):
        _prefetch_packaging(project_id, [(strategy_id, value) for strategy_id, value, _, _, now, _, _source in planned if now], burned, packaging_cache)
    with llm_usage.timed('post_copy'):
        posts = _posts_for(project_id, [(strategy_id, value) for strategy_id, value, _, _, now, _, _source in planned if now], packaging_cache)
    for strategy_id, value, trimmed, framed, now, use_html, source_id in planned:
        src_lang = _draft_source_language(value, packaging_cache)
        burned_lang = packaging_cache.get('burned_language')
        if now:
            value = _apply_packaging(project_id, value, strategy_id, burned, packaging_cache)
            value = _audience_title(
                value, strategy_id, posts.get((_content_key(value), strategy_id)),
                source_lang=src_lang, burned_language=burned_lang,
            )
        layout = _variant_picture_layout(value, framed, use_html)
        draft = _apply_strategy(
            value, strategy_id, burned_subtitles=burned, layout=layout,
            output_captions=_snapshotted_captions(generation),
            source_lang=src_lang, burned_language=burned_lang, framing=framed,
        )
        if use_html and chosen:
            draft = draft.model_copy(update={'html_template': chosen})
        derived_drafts.append(draft.model_dump())
        variants.append({
            'id': uuid.uuid4().hex, 'draft_id': draft.id, 'draft_revision': draft.revision,
            'strategy_id': strategy_id, 'strategy_version': 1, 'branding': branding,
            'status': 'queued' if now else 'on_demand', 'created_at': store.now(),
            **({SCORE_KEY: scores[source_id]} if source_id in scores else {}),
            **({'trimmed_to_sec': trimmed} if trimmed else {}),
            **({'framing': framed} if framed else {}),
            **({'post': posts[_content_key(value), strategy_id]} if (_content_key(value), strategy_id) in posts else {}),
            **({'html_template': chosen} if use_html else {}),
        })
    _queue_best_first(variants)
    if not variants:
        raise UserFacingError(sentence('no_complete_version'), code='no_complete_version')
    return derived_drafts, variants, events, coverage



def append_platform_variants(project_id, platforms, branding):
    """1.5.7 does not append platforms. Refuse before any read of the workspace that could open an attempt,
    freeze input, or schedule work. The route and this function are the only entry points; both stop here.
    Follow-up: 1.5.9."""
    del project_id, platforms, branding
    raise attempts.AppendRejected('这一版还不能追加平台，请新建一个项目', 'append_platform_unavailable')


def _submit_production(project_id, run_id, plan, *, attempt_id=None):
    """Hand a generation run to the worker. A refused hand-off fails THIS run at the dispatch stage.
    The same guard as _fail_generation: a newer attempt that took over the generation is not rewritten."""
    try:
        from backend.core.quota_precheck import QuotaExhausted, check_for_analysis_settings
        quota, _extras = check_for_analysis_settings()
        if quota == 'exhausted':
            from backend.services.studio.readiness import mark_analysis_quota_exhausted
            mark_analysis_quota_exhausted()
            raise QuotaExhausted(quota_precheck='exhausted')
        # N2: persist ok/skipped/unavailable onto the open generation for terminal passthrough.
        if quota in ('ok', 'skipped', 'unavailable'):
            def _stamp_quota(data, q=quota):
                gen = data.get('generation') if isinstance(data.get('generation'), dict) else None
                if isinstance(gen, dict):
                    gen['quota_precheck'] = q
                return data
            try:
                store.change(project_id, _stamp_quota)
            except Exception:  # noqa: BLE001
                pass
        executor.submit(_auto_generate, project_id, plan, _io_receipt=('analysis', run_id, 'production'))
    except Exception as error:
        store.analysis_handoff_rejected(project_id, run_id)
        store.remember_submission_rejection(project_id, ('analysis', run_id, 'production'), error_code=studio_error_code(error))
        capture_studio_exception(error, 'dispatch')
        from backend.core.failure_codes import sentence as _sentence
        code = studio_error_code(error)
        context = studio_failure_context(error, 'dispatch')
        if type(error).__name__ == 'QuotaExhausted':
            message = _sentence('insufficient_quota')
        else:
            message = '自动制作任务未能启动，请重试；原素材已保留'
        def fail_automatic(data):
            return store.settle_attempt(
                data, kind='fail', error=message, error_code=code, failure_stage='dispatch',
                route=_generation_route(plan), run_id=run_id, carry=False, identify=False,
                guard=lambda d: _still_this_run(d, attempt_id, run_id),
                context={k: context[k] for k in (
                    'upstream_error_type', 'quota_precheck', 'billable_calls_before_failure',
                ) if k in context},
            )
        if store.change(project_id, fail_automatic):
            mark_project(project_id, 'failed')


def export_variant(variants, draft_id: str, *, variant_id: str | None = None, revision: int | None = None, aspect: str | None = None):
    """The output row whose template this draft export should keep.

    Several platform rows can share one draft. A named id wins. Otherwise one
    row, the row at this revision, or the row whose strategy matches the draft
    aspect. Differing templates without an id are not guessed from list order.
    """
    matched = [item for item in variants or [] if isinstance(item, dict) and item.get('draft_id') == draft_id]
    if variant_id:
        named = next((item for item in matched if item.get('id') == variant_id), None)
        if named is not None:
            return named
    if len(matched) <= 1:
        return matched[0] if matched else None
    pool = [item for item in matched if revision is not None and item.get('draft_revision') == revision] or matched
    if len(pool) == 1:
        return pool[0]
    if aspect and aspect != 'original':
        from backend.services.platform_strategy import PLATFORM_STRATEGIES
        sided = []
        for item in pool:
            spec = PLATFORM_STRATEGIES.get(str(item.get('strategy_id') or ''))
            if spec is not None and spec.aspect == aspect:
                sided.append(item)
        if len(sided) == 1:
            return sided[0]
        if sided:
            pool = sided
    styles = {template_export_kwargs(item).get('html_template') for item in pool}
    if len(styles) <= 1:
        return pool[0]
    return None


def template_export_kwargs(variant) -> dict:
    """Template arguments recorded on an automatic variant.

    Production and editor re-export both pass this dict into `export`. Without it, a
    magazine or street clip is rendered with the classic interview title.
    """
    if not isinstance(variant, dict):
        return {}
    from backend.services.studio.overlay_fill import SAFE_AREAS
    if variant.get('html_template'):
        strategy = variant.get('strategy_id')
        return {
            'html_template': variant['html_template'],
            'safe_area': strategy if strategy in SAFE_AREAS else 'xiaohongshu',
        }
    if variant.get('html_fallback'):
        kwargs = {'html_fallback': variant['html_fallback']}
        if template_registry.is_html_template(variant.get('requested_template')):
            kwargs['requested_template'] = variant['requested_template']
        return kwargs
    return {}


def _dispatch_pending_variants(project_id):
    """Queue a render for every automatic variant that does not have one yet.

    There is no per-project cap on how many variants get produced: the source decides the
    count, and `render_executor` encodes them one at a time. Re-running is safe because
    `export` deduplicates identical draft snapshots and attached variants are skipped.
    """
    state = store.read(project_id)
    pending = [item for item in state.get('output_variants', []) if item.get('status') == 'queued' and not item.get('render_job_id')]
    drafts = {draft['id']: draft for draft in state.get('drafts', [])}
    for variant in pending:
        expected = store.change(project_id, lambda data: store.claim_render(data, store.variant_identity(variant)))
        if expected is None:
            continue
        raw = drafts.get(variant['draft_id'])
        if not raw:
            store.change(project_id, lambda data: store.settle_attempt(data, kind='reject', variant_id=expected[0], expected=expected, error='来源草稿不存在', error_code='missing_resource'))
            continue
        try:
            job = export(
                project_id, Draft.model_validate(raw),
                brand_outro=bool(variant['branding'].get('outro_enabled', True)),
                _variant_identity=expected, **template_export_kwargs(variant),
            )
        except Exception as error:
            store.raise_owned_read_error(error)
            capture_studio_exception(error, 'dispatch')
            code = studio_error_code(error)
            store.change(project_id, lambda data: store.settle_attempt(data, kind='reject', variant_id=expected[0], expected=expected, error='这条成片任务未能启动，请重试；已有成片已保留', error_code=code))
            continue
        store.remember_render_link(project_id, expected, job['job_id'])
        store.change(project_id, lambda data, expected=expected, job_id=job['job_id']: store.bind_render(data, expected, job_id))
    # Failed dispatch prerequisites or a backup-only batch have no render callback to
    # settle them. Queued/running/preparing variants still keep generation open.
    store.change(project_id, lambda data: _finish_generation(data) if data.get('generation') and data.get('output_variants') else None)
    sync_project_completion(project_id)


SCORE_KEY = '_auto_score'
AUTO_RENDER_LIMIT = 10  # clips rendered automatically per import; the rest wait for a click


LONG_ONLY_KEY = '_long_only'
LONG_SKIP_REASON = '素材没有足够完整的长内容'


def _known_source_duration(video):
    """Probed seconds, or None when the container duration cannot be read."""
    try:
        raw = intelligence._probe(video).get('duration')
        return float(raw) if raw else None
    except Exception:
        logger.warning('source duration probe failed', exc_info=True)
        return None


def _platforms_are_long(platforms):
    from backend.services.platform_strategy import platform_strategy
    return bool(platforms) and all(platform_strategy(item).duration_policy == 'long' for item in platforms)


def _record_long_skips(platforms, drafts, skipped):
    """One visible skip per long platform that still has no usable draft."""
    from backend.services.platform_strategy import platform_strategy
    for strategy_id in platforms:
        strategy = platform_strategy(strategy_id)
        if strategy.duration_policy != 'long':
            continue
        if any(_draft_usable(draft, strategy) for draft in drafts):
            continue
        if any(item.get('strategy_id') == strategy_id for item in skipped):
            continue
        skipped.append({'strategy_id': strategy_id, 'reason': LONG_SKIP_REASON})


def _draft_usable(draft, strategy):
    """A span grown only to satisfy a long platform is not offered to the short ones."""
    if draft.get(LONG_ONLY_KEY) and strategy.duration_policy != 'long':
        return False
    return _eligible_for_platform(draft, strategy)


def _grow_span(start, end, min_sec, floor, ceiling):
    """Grow [start, end] to min_sec inside [floor, ceiling], extending the end first."""
    floor, ceiling = float(floor), float(ceiling)
    start = min(max(float(start), floor), ceiling)
    end = min(max(float(end), start), ceiling)
    if ceiling - floor < min_sec:
        return None
    if end - start >= min_sec:
        return start, end
    need = min_sec - (end - start)
    after = ceiling - end
    if after > 0:
        take = min(need, after)
        end += take
        need -= take
    if need > 1e-6:
        before = start - floor
        start -= min(need, max(0.0, before))
    if end - start + 1e-3 < min_sec:
        return None
    if end - start < min_sec:
        end = min(ceiling, start + min_sec)
        if end - start < min_sec:
            start = max(floor, end - min_sec)
        if start < floor or end - start + 1e-3 < min_sec:
            return None
    return start, end


def _pick_long_run(pieces, source_duration, min_sec):
    """Narrowest run of time-adjacent pieces that can reach min_sec inside the source."""
    count = len(pieces)
    for width in range(1, count + 1):
        best = None
        for index in range(0, count - width + 1):
            run = pieces[index:index + width]
            start, end = run[0]['start'], run[-1]['end']
            floor = pieces[index - 1]['end'] if index else 0.0
            ceiling = pieces[index + width]['start'] if index + width < count else source_duration
            fitted = _grow_span(start, end, min_sec, min(floor, start), max(ceiling, end))
            if fitted is None:
                continue
            score = max(item['score'] for item in run)
            if best is None or score > best[0]:
                best = (score, fitted[0], fitted[1], max(run, key=lambda item: item['score']))
        if best is not None:
            return best[1], best[2], best[3]
    return None


def _ensure_long_coverage(drafts, source_duration, min_sec):
    """Append one >= min_sec draft when the source can hold it and none of the picks already do.

    Short drafts stay, so other platforms keep them. The added draft is marked long-only.
    Growth stays inside [0, source_duration]: a short source is left unchanged.
    """
    if not drafts or source_duration is None or source_duration < min_sec:
        return drafts
    if any(not draft.get(LONG_ONLY_KEY) and _draft_duration(draft) >= min_sec for draft in drafts):
        return drafts
    pieces = []
    for index, draft in enumerate(drafts):
        if draft.get(LONG_ONLY_KEY):
            continue
        try:
            score = float(draft.get(SCORE_KEY) or 0)
        except (TypeError, ValueError):
            score = 0.0
        for scene in draft.get('scenes') or []:
            start, end = float(scene.get('start') or 0), float(scene.get('end') or 0)
            end = min(end, float(source_duration))
            start = max(0.0, min(start, end))
            if end - start <= 0:
                continue
            pieces.append({
                'start': start, 'end': end, 'score': score, 'index': index,
                'title': scene.get('label') or draft.get('title') or '内容片段',
                'evidence': scene.get('evidence') or '',
            })
    pieces.sort(key=lambda item: (item['start'], item['end']))
    chosen = _pick_long_run(pieces, float(source_duration), min_sec)
    if chosen is None:
        return drafts
    start, end, piece = chosen
    template = drafts[piece['index']]
    scene = {
        'id': uuid.uuid4().hex,
        'label': str(piece['title'])[:120],
        'start': start,
        'end': end,
        'evidence': str(piece['evidence'])[:1000],
    }
    logger.info('extended a long-form span to %.0fs within a %.0fs source', end - start, source_duration)
    return [*drafts, {
        **template,
        'id': uuid.uuid4().hex,
        'title': scene['label'],
        'scenes': [scene],
        SCORE_KEY: piece['score'],
        LONG_ONLY_KEY: True,
    }]


def _draft_duration(draft):
    return sum(scene['end'] - scene['start'] for scene in draft.get('scenes') or [])


def _eligible_for_platform(draft, strategy):
    duration = _draft_duration(draft)
    return strategy.duration_policy != 'long' or duration >= (strategy.min_recommended_duration_sec or 0)


def _score(clip):
    try:
        return float(clip.get('final_score'))
    except (TypeError, ValueError):
        return 0.0


def _render_limit(features):
    """Automatic cap for one import. The default stays at AUTO_RENDER_LIMIT."""
    return 3 if flag_enabled(features, 'render_top_first') else AUTO_RENDER_LIMIT


def _queue_best_first(variants):
    """Render the highest score first. The score is not stored on the variant."""
    def key(item):
        try:
            score = float(item[SCORE_KEY]) if SCORE_KEY in item else None
        except (TypeError, ValueError):
            score = None
        return (item.get('status') == 'on_demand', score is None, -(score or 0))
    variants.sort(key=key)
    for item in variants:
        item.pop(SCORE_KEY, None)
    return variants


def _automatic_drafts(base_drafts, limit=None):
    """Ids of the drafts rendered without asking: the highest-scored `limit`.

    A two-hour talk yields 30+ clips; rendering all of them up front cost most of the run, while
    people publish a handful. Drafts without a score (visual highlights, at most a few) all render.
    The default cap stays AUTO_RENDER_LIMIT so older callers keep the top ten.
    """
    cap = AUTO_RENDER_LIMIT if limit is None else limit
    scored = [draft for draft in base_drafts if SCORE_KEY in draft]
    if len(scored) <= cap:
        return {draft['id'] for draft in base_drafts}
    top = sorted(scored, key=lambda draft: draft[SCORE_KEY], reverse=True)[:cap]
    return {draft['id'] for draft in top} | {draft['id'] for draft in base_drafts if SCORE_KEY not in draft}


def produce_variant(project_id, variant_id):
    """Frame, package and render one on-demand variant."""
    def start(data):
        item = next((value for value in data.get('output_variants', []) if value['id'] == variant_id), None)
        if not item:
            raise FileNotFoundError('成片版本不存在')
        if item.get('status') != 'on_demand':
            raise UserFacingError('这条成片已经在生成或已完成')
        if not any(draft['id'] == item['draft_id'] for draft in data.get('drafts', [])):
            raise FileNotFoundError('来源草稿不存在')
        return _start_preparing(data, item)
    # One locked change checks and claims: a double click must not prepare (and pay for) it twice.
    attempt_id = store.change(project_id, start)
    _submit_on_demand(project_id, variant_id, attempt_id)
    return next(item for item in store.read(project_id)['output_variants'] if item['id'] == variant_id)


def _start_preparing(data, item):
    # 'preparing' is invisible to _dispatch_pending_variants: rendering the stored draft now would
    # ship it without speaker framing, packaging or captions.
    item.update(status='preparing', instance=store.INSTANCE, preparation_run_id=uuid.uuid4().hex)
    for key in ('error', 'error_code', 'needs_prepare', 'render_job_id', 'render_attempt_id', 'render_dispatch_claimed', 'render_dispatch_instance'):
        item.pop(key, None)
    data['generation'].update(status='rendering')
    return item['preparation_run_id']


def _submit_on_demand(project_id, variant_id, attempt_id):
    try:
        executor.submit(_produce_on_demand, project_id, variant_id, _io_receipt=('preparation', variant_id, attempt_id))
    except Exception as error:
        store.remember_submission_rejection(project_id, ('preparation', variant_id, attempt_id), error_code=studio_error_code(error))
        capture_studio_exception(error, 'dispatch')
        message = '这条成片任务未能启动，请重试；已有成片已保留'
        code = studio_error_code(error)
        def failed(data):
            target = next(item for item in data['output_variants'] if item['id'] == variant_id)
            target.update(status='failed', error=message, error_code=code, needs_prepare=True)
            target.pop('instance', None)
            _finish_generation(data)
        store.change(project_id, failed)
        sync_project_completion(project_id)
        raise UserFacingError(message) from None


@_tracked('production')
def _produce_on_demand(project_id, variant_id):
    from backend.core import project_cancellation
    from backend.core.job_budget import JobDurationExceeded, suspend_clip_job_budget
    preparation_run_id = None
    try:
        state = store.read(project_id)
        variant = next(item for item in state['output_variants'] if item['id'] == variant_id)
        preparation_run_id = variant.get('preparation_run_id')
        if variant.get('status') == 'cancelled':
            return
        raw = next(item for item in state['drafts'] if item['id'] == variant['draft_id'])
        video = source(project_id)
        burned = _source_has_burned_subtitles(project_id, video)
        strategy_id = variant['strategy_id']
        from backend.services.platform_strategy import platform_strategy
        from backend.services.studio.template_choice import selected_template
        generation = state.get('generation') or {}
        chosen = variant.get('html_template') or selected_template(generation)
        portrait_crop = template_registry.is_html_template(chosen) and platform_strategy(strategy_id).aspect == 'portrait'
        value, framed = _apply_framing(project_id, raw, strategy_id, video, burned, {}, portrait_crop)
        packaging_cache = {}
        _prefetch_packaging(project_id, [(strategy_id, value)], burned, packaging_cache)
        value = _apply_packaging(project_id, value, strategy_id, burned, packaging_cache)
        posts = _posts_for(project_id, [(strategy_id, value)], packaging_cache)
        src_lang = _draft_source_language(value, packaging_cache)
        burned_lang = packaging_cache.get('burned_language')
        value = _audience_title(
            value, strategy_id, posts.get((_content_key(value), strategy_id)),
            source_lang=src_lang, burned_language=burned_lang,
        )
        if portrait_crop:
            value = {**value, 'html_template': chosen}
        draft = _apply_strategy(
            value, strategy_id, burned_subtitles=burned, layout=_variant_picture_layout(value, framed, portrait_crop),
            output_captions=_snapshotted_captions(generation),
            source_lang=src_lang, burned_language=burned_lang, framing=framed,
        ).model_dump()

        def ready(data):
            target = next((item for item in data.get('output_variants', []) if item['id'] == variant_id), None)
            if not target or target.get('status') == 'cancelled':
                return False
            if preparation_run_id and target.get('preparation_run_id') != preparation_run_id:
                return False
            for index, item in enumerate(data['drafts']):
                if item['id'] == draft['id']:
                    data['drafts'][index] = {**draft, 'updated_at': store.now()}
            if framed:
                target['framing'] = framed
            if portrait_crop:
                target['html_template'] = chosen
            if (_content_key(value), strategy_id) in posts:
                target['post'] = posts[_content_key(value), strategy_id]
            target['status'] = 'queued'  # ready: only now may a dispatcher render it
            target.pop('instance', None)
            return True
        if store.change(project_id, ready):
            _dispatch_pending_variants(project_id)
    except project_cancellation.JobStopped:
        with project_cancellation.record_stop():
            def cancelled(data):
                target = next((item for item in data.get('output_variants', []) if item['id'] == variant_id), None)
                if not target:
                    return
                if preparation_run_id and target.get('preparation_run_id') != preparation_run_id:
                    return
                if target.get('status') == 'preparing':
                    target.update(status='cancelled', needs_prepare=True)
                    target.pop('instance', None)
            try:
                store.change(project_id, cancelled)
            except (FileNotFoundError, project_cancellation.ProjectDeleted):
                pass
        return
    except Exception as error:
        with suspend_clip_job_budget():
            store.raise_owned_read_error(error)  # noqa: BLE001 - the variant shows the failure and can be retried
            logger.warning('On-demand variant failed: %s', type(error).__name__)
            capture_studio_exception(error, 'production')
            code = studio_error_code(error)
            message = str(error) if isinstance(error, JobDurationExceeded) else '这条成片准备失败，请重试'

            def failed(data):
                target = next((item for item in data.get('output_variants', []) if item['id'] == variant_id), None)
                if not target or target.get('status') == 'cancelled':
                    return False
                if preparation_run_id and target.get('preparation_run_id') != preparation_run_id:
                    return False
                target.update(status='failed', error=message, error_code=code, needs_prepare=True)
                target.pop('instance', None)
                _finish_generation(data)
                return True
            try:
                if store.change(project_id, failed):
                    sync_project_completion(project_id)
            except Exception:  # noqa: BLE001 - never lose the failure silently inside the executor
                logger.exception('Could not record the on-demand failure')


def _retry_parent(data, parent_attempt_id):
    """The retry command's checks (one place): parent is a failed/partial v4 attempt with no newer attempt;
    without an explicit parent the latest settled attempt is used when it failed/partial."""
    if not parent_attempt_id:
        settled = [a for a in attempts.receipts(data) if a.get('state') in attempts.TERMINAL]
        latest = max(settled, key=lambda a: a.get('sequence', 0), default=None)
        parent_attempt_id = latest['attempt_id'] if latest and latest['state'] in attempts.RETRYABLE_PARENT else None
    if attempts.current(data) and not attempts.unbound(attempts.current(data)):
        raise attempts.RetryRejected('上一次重试还没结束，请稍后再试')
    return attempts.check_parent(data, parent_attempt_id)


def _variant_attempt(data, retry, variant):
    """「重试这条」 is a new aggregate generation attempt; a second one while it is open joins it (serial)."""
    open_now = attempts.current(data)
    if open_now and open_now['kind'] == 'generation' and open_now.get('trigger') == 'variant_retry':
        receipt = attempts.check_join(data, open_now, (retry or {}).get('parent_attempt_id'), (retry or {}).get('key'))
    else:
        parent = _retry_parent(data, (retry or {}).get('parent_attempt_id'))
        receipt = attempts.open_attempt(data, 'generation', trigger='variant_retry', parent=parent,
                                        run_id=uuid.uuid4().hex, key=(retry or {}).get('key'), now=store.now())
    # the plan and outputs come from the attempt that produced THIS variant, not the retry parent
    attempts.inherit_plan(receipt, data, variant)
    variant['redone_by_attempt'] = receipt['attempt_id']  # this round is judged on what it redid
    data['generation']['attempt_id'] = receipt['attempt_id']
    return receipt


def resumable_failed_variants(state) -> list[dict]:
    """Return failed variants eligible for render-only resume (preserving completed outputs and skipping LLM)."""
    if not isinstance(state, dict):
        return []
    generation = state.get('generation') or {}
    analysis = state.get('analysis') or {}
    if not generation.get('auto_start'):
        return []
    if generation.get('status') not in ('failed', 'partial'):
        return []
    if analysis.get('status') == 'running':
        return []
    variants = [item for item in (state.get('output_variants') or []) if isinstance(item, dict)]
    if not variants:
        return []
    if any(item.get('status') in ('queued', 'running', 'preparing') for item in variants):
        return []
    render_interrupted = (
        generation.get('status') == 'partial'
        or analysis.get('phase') == 'rendering'
        or any(item.get('status') == 'completed' for item in variants)
    )
    if not render_interrupted:
        return []
    draft_ids = {d.get('id') for d in (state.get('drafts') or []) if isinstance(d, dict) and d.get('id')}
    failed = [item for item in variants if item.get('status') in ('failed', 'cancelled') and item.get('draft_id') in draft_ids]
    return failed


def retry_failed_variants(project_id, retry=None):
    """Resume all failed output variants in one aggregate generation attempt without re-running LLM or completed renders."""
    state = store.recover(project_id)
    if retry is not None:
        again = attempts.by_key(state, retry.get('key'))
        if again:
            return again.get('run_id'), [item for item in state.get('output_variants', []) if item.get('redone_by_attempt') == again.get('attempt_id')]
    candidates = resumable_failed_variants(state)
    if not candidates:
        raise UserFacingError('没有可继续渲染的未完成版本')
    candidate_ids = [item['id'] for item in candidates]

    def update(data):
        draft_ids = {d.get('id') for d in (data.get('drafts') or []) if isinstance(d, dict) and d.get('id')}
        targets = [item for item in data.get('output_variants', []) if item.get('id') in candidate_ids and item.get('status') in ('failed', 'cancelled') and item.get('draft_id') in draft_ids]
        if not targets:
            raise UserFacingError('没有可继续渲染的未完成版本')
        receipt = _variant_attempt(data, retry, targets[0])
        for extra in targets[1:]:
            attempts.inherit_plan(receipt, data, extra)
            extra['redone_by_attempt'] = receipt['attempt_id']
        to_prepare = []
        has_queued = False
        for item in targets:
            if item.get('needs_prepare'):
                prep_id = _start_preparing(data, item)
                to_prepare.append((item['id'], prep_id))
            else:
                item.update(status='queued', render_attempt_id=uuid.uuid4().hex)
                item.pop('render_dispatch_claimed', None)
                item.pop('render_dispatch_instance', None)
                item.pop('render_job_id', None)
                item.pop('error', None)
                item.pop('error_code', None)
                has_queued = True
        data['generation'].update(status='rendering', attempt_id=receipt['attempt_id'])
        data['analysis'] = {
            **store.attempt_identity(data.get('analysis'), data.get('generation')),
            **_carried_progress(data.get('analysis')),
            'status': 'running',
            'phase': 'rendering',
            'run_id': receipt['run_id'],
            'message': '正在继续渲染未完成的成片',
            'instance': store.INSTANCE,
            'created_at': store.now(),
        }
        return receipt['run_id'], to_prepare, has_queued

    run_id, to_prepare, has_queued = store.change(project_id, update)
    for variant_id, prep_id in to_prepare:
        _submit_on_demand(project_id, variant_id, prep_id)
    if has_queued:
        _dispatch_pending_variants(project_id)
    latest = store.read(project_id)
    return run_id, [item for item in latest.get('output_variants', []) if item.get('id') in candidate_ids]


def retry_variant(project_id, variant_id, retry=None):
    state = store.read(project_id)
    if retry is not None and attempts.by_key(state, retry.get('key')):
        return next(item for item in state['output_variants'] if item['id'] == variant_id)
    variant = next((item for item in state.get('output_variants', []) if item['id'] == variant_id), None)
    if not variant:
        raise FileNotFoundError('成片版本不存在')
    if variant.get('status') not in ('failed', 'cancelled'):
        raise UserFacingError('只有失败的成片版本可以重试')
    raw = next((item for item in state.get('drafts', []) if item['id'] == variant['draft_id']), None)
    if not raw:
        raise FileNotFoundError('来源草稿不存在')
    if variant.get('needs_prepare'):
        def prepare(data):
            item = next(value for value in data['output_variants'] if value['id'] == variant_id)
            if item.get('status') not in ('failed', 'cancelled'):
                raise UserFacingError('只有失败的成片版本可以重试')
            receipt = _variant_attempt(data, retry, item)
            data['analysis'] = {**store.attempt_identity(data.get('analysis'), data.get('generation')), **_carried_progress(data.get('analysis')), 'status': 'running', 'phase': 'rendering', 'run_id': receipt['run_id'], 'message': '正在重试成片版本', 'instance': store.INSTANCE, 'created_at': store.now()}
            return _start_preparing(data, item)
        attempt_id = store.change(project_id, prepare)
        _submit_on_demand(project_id, variant_id, attempt_id)
        return next(item for item in store.read(project_id)['output_variants'] if item['id'] == variant_id)
    def update(data):
        item = next(value for value in data['output_variants'] if value['id'] == variant_id)
        if item.get('status') not in ('failed', 'cancelled'):
            raise UserFacingError('只有失败的成片版本可以重试')
        item.update(status='queued', render_attempt_id=uuid.uuid4().hex)
        item.pop('render_dispatch_claimed', None)
        item.pop('render_dispatch_instance', None)
        item.pop('render_job_id', None)
        item.pop('error', None)
        item.pop('error_code', None)
        data['generation'].update(status='rendering')
        receipt = _variant_attempt(data, retry, item)
        data['analysis'] = {**store.attempt_identity(data.get('analysis'), data.get('generation')), **_carried_progress(data.get('analysis')), 'status': 'running', 'phase': 'rendering', 'run_id': receipt['run_id'], 'message': '正在重试成片版本', 'instance': store.INSTANCE, 'created_at': store.now()}
    store.change(project_id, update)
    _dispatch_pending_variants(project_id)
    return next(item for item in store.read(project_id)['output_variants'] if item['id'] == variant_id)


def _sync_variant_status(project_id, job_id, status, error=None):
    def update(data):
        changed = False
        if status in ('completed', 'failed'):
            for job in data.get('jobs', []):
                if job.get('job_id') == job_id and not job.get('finished_at'):
                    job['finished_at'] = store.now()
        for variant in data.get('output_variants', []):
            if variant.get('render_job_id') == job_id:
                current = variant.get('status')
                if current == 'cancelled' and status == 'completed':
                    continue
                if current == 'completed' and status == 'cancelled':
                    continue
                variant.update(status=status)
                if error:
                    variant['error'] = error
                changed = True
        if changed:
            _finish_generation(data)
    store.change(project_id, update)
    sync_project_completion(project_id)


def _finish_generation(data):
    store.settle_attempt(data, kind='finish')


def inspect_project(project_id, options, url=None, browser=None, *, producer=None, features=None, retry=None):
    """Only ingest and screen. Expensive production requires an explicit confirmation.

    ``retry`` ({'parent_attempt_id', 'key'}) is set only by the retry command (``retry_analysis``)."""
    from backend.services.studio import readiness
    readiness.ensure_analysis_usable()
    # Reserve and dispatch together so another request cannot observe an
    # accepted task before submission succeeds. Preserve existing exports/plan.
    with store.lock:
        previous = store.recover(project_id)
        if retry is not None:
            again = attempts.by_key(previous, retry.get('key'))
            if again:  # the same click again: same receipt, nothing dispatched twice
                return again.get('run_id')
            parent = _retry_parent(previous, retry.get('parent_attempt_id'))
        if (previous.get('analysis') or {}).get('status') == 'running':
            raise UserFacingError('当前任务正在运行，请稍后再试')
        if retry and retry.get('scope') == 'project':
            analysis = previous.get('analysis') or {}
            generation = previous.get('generation') or {}
            plan = previous.get('plan') or {}
            if (analysis or generation) and analysis.get('status') != 'failed' and generation.get('status') not in ('failed', 'partial'):
                raise store.ConflictError('只有失败或部分完成的制作可以重试')
            if (not options.auto_start and not generation.get('auto_start')
                    and analysis.get('phase') == 'production' and plan.get('confirmed_at')
                    and plan.get('selected_goals') and plan.get('confirmed_preferences')
                    and plan.get('confirmed_analysis') in ('subtitle', 'visual')):
                restore_source = (url, browser, options) if url else None
                if not restore_source:
                    _check_production_route(project_id, plan['confirmed_analysis'], plan['selected_goals'])
                return _dispatch_confirmed_plan(project_id, deepcopy(previous), previous, retry, parent, restore_source)
        state = deepcopy(previous)
        state.setdefault('schema_version', 2)
        from backend.services.output_captions import load_settings as load_output_captions
        from backend.services.studio.template_choice import style_for_request
        style = style_for_request(getattr(options, 'html_template', None), features)
        state['generation'] = {
            'requested_platforms': list(options.platforms),
            'branding': options.branding.model_dump(),
            'output_captions': load_output_captions().enabled,
            'auto_start': options.auto_start,
            'portrait_style': options.portrait_style,
            **({'portrait_layout': options.portrait_layout} if getattr(options, 'portrait_layout', 'auto') != 'auto' else {}),
            **({'workflow_mode': options.workflow_mode} if getattr(options, 'workflow_mode', 'clip') not in (None, '', 'clip') else {}),
            **({'motion_skin': options.motion_skin} if getattr(options, 'motion_skin', 'kinetic_frameless') not in (None, '', 'kinetic_frameless') else {}),
            **({'html_template': options.html_template} if getattr(options, 'html_template', None) else {}),
            **({'recommended_template': options.recommended_template} if getattr(options, 'recommended_template', None) else {}),
            **({'accepted_recommendation': options.html_template == options.recommended_template} if getattr(options, 'recommended_template', None) and getattr(options, 'html_template', None) else {}),
            **style,
            'features': resolve_features(features),
            **({'producer': producer} if producer else {}),
            'status': 'screening',
            'created_at': store.now(),
        }
        state.setdefault('output_variants', [])
        if getattr(options, 'replay_source', None) == 'obs':
            state['material_origin'] = 'obs'
        from backend.services.studio.failure_identity import SCREENING_KEY, carry_phase, frozen, phase_identity
        screening = phase_identity('screening')
        preparing_media = bool(url or getattr(options, 'replay_source', None) in ('twitch_archive', 'obs'))
        state['analysis'] = {**screening, **({SCREENING_KEY: frozen(screening)} if screening else {}), 'status':'running', 'phase':'screening', 'run_id':uuid.uuid4().hex, 'message':'准备素材' if preparing_media else '快速判断适合的制作类型', 'instance':store.INSTANCE, 'created_at':store.now(), **({'fresh': True} if (retry or {}).get('fresh') else {})}
        state['generation'].update(store.attempt_identity(state['analysis']), **carry_phase(state['analysis']), **({SCREENING_KEY: frozen(screening)} if screening else {}))
        # #419: automatic output is one generation attempt from this run; a manual retry opens the production
        # attempt now (bound at confirmation) so its retry_of survives the screening step.
        if options.auto_start or retry is not None:
            receipt = attempts.open_attempt(
                state, 'generation' if options.auto_start else 'production', trigger='retry' if retry is not None else 'initial',
                parent=parent if retry is not None else None, run_id=state['analysis']['run_id'] if options.auto_start else None,
                key=(retry or {}).get('key'), now=store.now())
            if options.auto_start:
                state['generation']['attempt_id'] = receipt['attempt_id']
                if (retry or {}).get('fresh'):
                    try:
                        from backend.core.path_utils import get_project_directory
                        from backend.services.studio import pipeline_resume
                        root = get_project_directory(project_id)
                        video = None
                        try:
                            video = source(project_id)
                        except Exception:
                            video = None
                        pipeline_resume.clear_pipeline_cache(root / 'metadata', raw_dir=(video.parent if video is not None else root / 'raw'))
                        from backend.services.studio import production_checkpoint
                        production_checkpoint.clear_production_checkpoint(project_id)
                    except Exception:  # noqa: BLE001
                        pass
        store.write(project_id, state)
        try:
            from backend.core.llm_telemetry import emit_asr_readiness_checked
            emit_asr_readiness_checked(has_subtitle=_project_has_subtitle(project_id))
        except Exception:  # noqa: BLE001
            logger.debug('asr_readiness_checked was skipped', exc_info=True)
        if options.auto_start:
            _prepare_speaker_framing(options.platforms)
        try:
            executor.submit(_inspect, project_id, options, url, browser, _io_receipt=('analysis', state['analysis']['run_id'], 'screening'))
        except Exception as error:
            store.remember_submission_rejection(project_id, ('analysis', state['analysis']['run_id'], 'screening'), error_code=studio_error_code(error))
            logger.warning('Studio screening dispatch failed: %s', type(error).__name__)
            capture_studio_exception(error, 'dispatch')
            message = '导入任务未能启动，请重试；原素材与已有成片已保留'
            if not previous.get('analysis'):
                previous['analysis'] = {'status':'failed', 'phase':'screening', 'error':message}
            # This unaccepted reservation must not enter terminal history before rollback.
            store.write(project_id, previous, restore=True)  # rollback is not a transition
            raise UserFacingError(message) from None

        return state['analysis']['run_id']


def _pending_twitch_replay(project_id):
    """Return pending Twitch replay download config when raw media has not landed yet."""
    try:
        source(project_id)
        return None
    except FileNotFoundError:
        pass
    from backend.core.database import SessionLocal
    from backend.models.project import Project
    with SessionLocal() as db:
        project = db.query(Project).filter(Project.id == project_id).first()
        cfg = (project.processing_config or {}) if project else {}
        replay = cfg.get('twitch_replay')
        return replay if isinstance(replay, dict) and replay.get('video_id') else None


def _download_twitch_replay(project_id, twitch_replay, import_options=None):
    """Download and verify a selected Twitch VOD asynchronously with live progress and cancellation."""
    from backend.core import project_cancellation
    from backend.core.database import SessionLocal
    from backend.models.project import Project
    from backend.services import twitch_replay_media
    from backend.utils.thumbnail_generator import generate_project_thumbnail

    folder = store.directory(project_id) / 'raw'
    folder.mkdir(parents=True, exist_ok=True)
    progress = download_progress_hook(project_id)
    store.change(project_id, lambda data: data['analysis'].update(message='正在下载 Twitch 回放'))
    try:
        video = twitch_replay_media.download_for_project(
            twitch_replay['video_id'],
            twitch_replay.get('duration'),
            folder,
            progress_hook=progress,
            checkpoint=lambda: project_cancellation.checkpoint(project_id),
        )
    except (project_cancellation.ProjectDeleted, project_cancellation.JobStopped):
        raise
    except Exception:
        raise UserFacingError('暂时无法下载所选 Twitch 回放。请稍后重试，或从 Twitch 后台下载录像后手动导入。') from None
    _classify_landed_source(video, import_options)
    with SessionLocal() as db:
        p = db.query(Project).filter(Project.id == project_id).first()
        if not p:
            raise FileNotFoundError('项目已删除')
        try:
            thumbnail = generate_project_thumbnail(project_id, video)
        except Exception:  # noqa: BLE001
            logger.warning('Project thumbnail generation failed', exc_info=True)
            thumbnail = None
        p.video_path = str(video)
        p.thumbnail = thumbnail
        db.commit()


def _pending_obs_replay(project_id):
    """Return pending manual OBS replay config when raw media has not been staged yet."""
    try:
        source(project_id)
        return None
    except FileNotFoundError:
        pass
    from backend.core.database import SessionLocal
    from backend.models.project import Project
    with SessionLocal() as db:
        project = db.query(Project).filter(Project.id == project_id).first()
        cfg = (project.processing_config or {}) if project else {}
        replay = cfg.get('obs_manual_replay')
        return replay if isinstance(replay, dict) and replay.get('capture_id') else None


def _prepare_obs_replay(project_id, obs_replay):
    """Stage, verify, and privacy-trim a manually selected OBS replay asynchronously."""
    from backend.core import project_cancellation
    from backend.services.obs import worker as obs_worker

    store.change(project_id, lambda data: data['analysis'].update(message='正在准备 OBS 录像'))
    obs_worker.prepare_manual_recording(
        project_id,
        obs_replay,
        checkpoint=lambda: project_cancellation.checkpoint(project_id),
    )


@_tracked('screening')
def _inspect(project_id, options, url, browser):
    started = monotonic()
    try:
        from backend.services.studio.planning import recommend
        mark_project(project_id, 'processing', awaiting_confirmation=False)
        if url:
            with llm_usage.timed('download'):
                download(project_id, url, browser, options)
        elif (twitch_replay := _pending_twitch_replay(project_id)):
            with llm_usage.timed('download'):
                _download_twitch_replay(project_id, twitch_replay, options)
        elif (obs_replay := _pending_obs_replay(project_id)):
            with llm_usage.timed('download'):
                _prepare_obs_replay(project_id, obs_replay)
        store.change(project_id, lambda data:(data['analysis'].pop('percent', None), data['analysis'].update(message='快速判断适合的制作类型')))
        plan = recommend(source(project_id), options)
        try:
            ensure_project_thumbnail(project_id)
        except Exception:  # noqa: BLE001 - thumbnail miss must not fail screening (A2-3)
            logger.warning('ensure_project_thumbnail failed', exc_info=True)
        plan['id'] = uuid.uuid4().hex
        if options.auto_start:
            from backend.services.studio.failure_identity import SCREENING_KEY, phase_identity, screening_identity
            production_identity = phase_identity('production', plan)
            def start_automatic(data):
                run_id = (data.get('analysis') or {}).get('run_id')  # observers match the run across phases
                screening = screening_identity(data.get('analysis'))
                data.update(plan=plan, analysis={**production_identity, **({SCREENING_KEY: screening} if screening else {}), 'status': 'running', 'phase': 'production', 'run_id': run_id, 'message': '正在制作可发布成片', 'instance': store.INSTANCE, 'created_at': store.now()})
                receipt = attempts.current(data)
                if receipt and receipt.get('attempt_id') == (data.get('generation') or {}).get('attempt_id'):
                    attempts.bind_plan(receipt, plan)  # this attempt's own plan
                from backend.services.studio.failure_identity import carry_phase
                data['generation'].update(status='production', started_at=store.now(), **_generation_route(plan), **store.attempt_identity(data.get('analysis')), **carry_phase(data.get('analysis')))
                return run_id
            run_id = store.change(project_id, start_automatic)
            mark_project(project_id, 'processing', creative=plan['preferences'], awaiting_confirmation=False, import_staging=False)
            attempt_id = (store.read(project_id).get('generation') or {}).get('attempt_id')
            _submit_production(project_id, run_id, plan, attempt_id=attempt_id)
            return
        def awaiting_confirmation(data):
            from backend.services.studio.failure_identity import SCREENING_KEY, screening_identity
            screening = screening_identity(data.get('analysis'))
            layouts = _remake_layouts(data)
            if layouts:
                plan['remake_layouts'] = layouts
            data.update(plan=plan, analysis={**screening, **({SCREENING_KEY: screening} if screening else {}), 'status':'awaiting_confirmation', 'created_at':store.now(), 'duration_ms':round((monotonic() - started) * 1000)})
            if data.get('generation'):
                data['generation']['status'] = 'awaiting_confirmation'
        store.change(project_id, awaiting_confirmation)
        mark_project(project_id, 'pending', creative=plan['preferences'], awaiting_confirmation=True)
    except project_cancellation.JobStopped:
        return
    except Exception as error:
        store.raise_owned_read_error(error)
        logger.warning('Studio screening failed: %s', type(error).__name__)
        capture_studio_exception(error, 'screening')
        text = user_visible_error(error)
        failure = {'status':'failed','phase':'screening','error':text, 'error_code':studio_error_code(error), 'duration_ms':round((monotonic() - started) * 1000)}
        if getattr(error, 'probe_detail', None):
            failure['probe_detail'] = error.probe_detail
        context = studio_failure_context(error, 'screening')
        try:
            def fail_screening(data):
                from backend.services.studio.failure_identity import SCREENING_KEY, screening_identity
                screening = screening_identity(data.get('analysis'))
                context.update(screening)
                failure.update(context)
                if screening:
                    failure[SCREENING_KEY] = screening
                return store.settle_attempt(data, kind='screen', failure=failure, context=context)
            store.change(project_id, fail_screening)
            mark_project(project_id, 'failed')
        except FileNotFoundError:
            pass


def _check_production_route(project_id, route, goals):
    if route == 'visual' and goals == ['content']:
        raise UserFacingError('内容切片当前使用字幕分析，请选择字幕模式后确认')
    if route == 'visual':
        from backend.services.studio import intelligence
        if not intelligence.ready():
            raise UserFacingError('视觉模型不可用，请配置后重新确认；原素材已保留')
    if route == 'subtitle' or 'content' in goals:
        # Too short / no audio and no SRT: refuse before production spends any model call (RC156 #10/#11).
        # The one preflight on the confirmed subtitle route (#418 rewrite): source first, then the install
        # prompt (coded 422, waiting codes kept as is), before production spends any model call.
        from backend.services.studio import preflight
        video = source(project_id)
        preflight.check(preflight.ResolvedInputs(video, video.parent / 'input.srt', entry='studio', route='subtitle'))


def confirm_project(project_id, body):
    from backend.services.studio import readiness
    readiness.ensure_analysis_usable()
    with store.lock:
        state = store.recover(project_id)
        plan = state.get('plan') or {}
        if plan.get('id') != body.plan_id or (state.get('analysis') or {}).get('status') != 'awaiting_confirmation':
            raise store.ConflictError('方案已变化或任务已开始，请刷新后确认')
        route = body.analysis_mode or plan.get('recommended_analysis', 'subtitle')
    # Run external preflight / ffprobe checks outside the global store lock so other projects stay responsive.
    _check_production_route(project_id, route, body.goals)
    with store.lock:
        state = store.recover(project_id)
        plan = state.get('plan') or {}
        if plan.get('id') != body.plan_id or (state.get('analysis') or {}).get('status') != 'awaiting_confirmation':
            raise store.ConflictError('方案已变化或任务已开始，请刷新后确认')
        route = body.analysis_mode or plan.get('recommended_analysis', 'subtitle')
        previous = deepcopy(state)
        plan['confirmed_analysis'] = route
        plan['selected_goals'] = body.goals
        plan['confirmed_at'] = store.now()
        # A confirmation override is persisted separately from the AI recommendation.
        plan['confirmed_preferences'] = {**plan['preferences'], 'goal':body.goals[0], **body.model_dump(exclude={'plan_id','goals','analysis_mode'}, exclude_none=True)}
        # Null explicitly restores automatic matching; omitted fields retain
        # import overrides for older clients. Match each output independently.
        aspect = body.aspect if 'aspect' in body.model_fields_set else plan.get('overrides', {}).get('aspect')
        plan['goal_preferences'] = {
            goal: {**plan['confirmed_preferences'], 'goal':goal,
                   'aspect':aspect or ('portrait' if goal == 'promo' else plan.get('aspect', 'original'))}
            for goal in body.goals
        }
        plan['confirmed_preferences'] = plan['goal_preferences'][body.goals[0]].copy()
        return _dispatch_confirmed_plan(project_id, state, previous)


def _dispatch_confirmed_plan(project_id, state, previous, retry=None, parent=None, restore_source=None):
    plan = state['plan']
    from backend.services.studio.failure_identity import phase_identity
    state['analysis'] = {**phase_identity('production', plan, plan['selected_goals']), 'status':'running', 'phase':'production', 'run_id':uuid.uuid4().hex, 'message':'开始制作所选内容', 'instance':store.INSTANCE, 'created_at':store.now()}
    if isinstance(state.get('generation'), dict) and not state['generation'].get('auto_start') and state['generation'].get('status') == 'awaiting_confirmation':
        state['generation']['status'] = 'production'
    # #419: the production attempt is the backend's. A retry command left an unbound one: bind it, else open one.
    pending = attempts.current(state)
    if retry:
        pending = attempts.open_attempt(state, 'production', trigger='retry', parent=parent,
                                        run_id=state['analysis']['run_id'], key=retry['key'], now=store.now())
    elif pending and pending['kind'] == 'production' and not pending.get('run_id'):
        attempts.bind_run(pending, state['analysis']['run_id'])
    else:
        pending = attempts.open_attempt(state, 'production', run_id=state['analysis']['run_id'], now=store.now())
    attempts.bind_plan(pending, plan)  # the confirmed plan is this attempt's own
    store.write(project_id, state)
    try:
        kwargs = {'restore_source': restore_source} if restore_source else {}
        executor.submit(_produce_selected, project_id, plan, **kwargs, _io_receipt=('analysis', state['analysis']['run_id'], 'production'))
    except Exception as error:
        store.remember_submission_rejection(project_id, ('analysis', state['analysis']['run_id'], 'production'), error_code=studio_error_code(error))
        logger.warning('Studio production dispatch failed: %s', type(error).__name__)
        capture_studio_exception(error, 'dispatch')
        # No worker accepted this confirmation. Preserve the exact plan and
        # staging state so an explicit retry can use the same plan ID.
        store.write(project_id, previous, restore=True)  # rollback is not a transition
        raise UserFacingError('制作任务未能启动，请重试确认；原素材与已有成片已保留') from None

    return state['analysis']['run_id']


def _untracked_subtitle_crop(draft):
    return (draft.get('origin') in ('subtitle-highlight', 'subtitle-content') and draft.get('aspect') == 'portrait'
            and draft.get('layout') == 'crop' and not any(
                scene.get('crop_track') or scene.get('crop_x') is not None for scene in draft.get('scenes', [])))


def _remake_layouts(data):
    """Freeze the prior manual output's composition for each matching type and aspect."""
    rounds = {draft_id: n for n, receipt in enumerate(data.get('attempts') or [])
              if receipt.get('kind') == 'production' for draft_id in receipt.get('draft_ids') or []}
    choices, priorities = {}, {}
    for draft in data.get('drafts') or []:
        if rounds and draft['id'] not in rounds:
            continue
        layout = draft.get('layout')
        if layout not in ('fit', 'crop', 'blur', 'window'):
            continue
        edited = (draft.get('revision') or 1) > 1
        if not edited and _untracked_subtitle_crop(draft):
            continue
        key = f"{draft.get('origin')}:{draft.get('aspect')}"
        # Older releases may already have produced a later, untouched center crop.
        # Prefer the most recent edited round, then the latest generated round.
        priority = (edited, rounds.get(draft['id'], 0))
        if key not in priorities or priority > priorities[key]:
            priorities[key], choices[key] = priority, set()
        if priority == priorities[key]:
            choices[key].add(layout)
    # Conflicting clip-specific edits cannot establish a project-wide default.
    return {key: next(iter(layouts)) for key, layouts in choices.items() if len(layouts) == 1}


def _add_confirmed_drafts(data, drafts):
    from backend.services.studio.template_choice import manual_draft_template
    choice = manual_draft_template(data)
    rows = [{**d, 'html_template': choice, 'updated_at': store.now()} for d in drafts]
    layouts = (data.get('plan') or {}).get('remake_layouts') or {}
    for row in rows:
        layout = layouts.get(f"{row.get('origin')}:{row.get('aspect')}")
        if layout:
            row['layout'] = layout
        elif _untracked_subtitle_crop(row) or (row.get('aspect') == 'portrait' and row.get('layout') == 'fit'):
            # Timing from subtitles carries no evidence about where the speaker is on screen,
            # and portrait drafts should fill 9:16 with a blurred backdrop rather than black bars.
            row['layout'] = 'blur'
    attempts.own_drafts(data, rows)  # owned by this confirmation's attempt
    data['drafts'].extend(rows)


@_tracked('production')
def _produce_selected(project_id, plan, *, restore_source=None):
    from backend.core.job_budget import suspend_clip_job_budget
    from backend.services.studio import intelligence
    started = monotonic()
    succeeded_goals, failed_goals, reported = [], [], []
    result_count = 0
    labels = {'content':'内容切片','highlight':'精彩高光','promo':'推广成片'}
    errors = []
    error_codes = []
    goal_errors = []
    contexts = []  # 1.5.7: failure_stage / http_status / upstream_error_type per failed goal (no text)
    diagnostics = []
    visual_error = None
    visual_degraded_to_subtitle = False
    events = coverage = None
    subtitle_clips = None
    subtitle_error = None
    budget_rescue_source = None
    def stage(message):
        try:
            store.change(project_id, lambda data:data['analysis'].update(message=message))
        except (OSError, TimeoutError, store.LockTimeout):
            logger.debug('Skipped manual production stage update for %s', project_id)
    try:
        mark_project(project_id, 'processing', awaiting_confirmation=False, import_staging=False, creative=plan['confirmed_preferences'])
        if restore_source:
            with llm_usage.timed('download'):
                download(project_id, *restore_source)
            _check_production_route(project_id, plan['confirmed_analysis'], plan['selected_goals'])
        video = source(project_id)
        instruction = plan.get('overrides', {}).get('instruction', '')
        for goal_idx, goal in enumerate(plan['selected_goals']):
            try:
                prefs = Preferences.model_validate(plan.get('goal_preferences', {}).get(goal) or {**plan['confirmed_preferences'], 'goal':goal})
                stage('制作' + labels[goal])
                if (goal == 'highlight' and plan.get('confirmed_analysis') == 'subtitle'
                        and (plan.get('local_evidence') or {}).get('commentary')):
                    from backend.services.studio.game_highlights import subtitle_drafts
                    from backend.services.studio.planning import VISUAL_MAX_SOURCE_SEC
                    can_frame_review = (
                        (plan.get('analysis_preferences') or {}).get('analysis_mode') == 'auto'
                        and not plan.get('degrade_reason')
                        and (plan.get('source_duration') or 0) <= VISUAL_MAX_SOURCE_SEC
                    )
                    drafts = subtitle_drafts(video, prefs, plan['source_duration'], instruction, auto_frame_review=can_frame_review)
                    reviewed_events = []
                    if (plan.get('content_type') == 'gameplay' and drafts
                            and all(d.get('origin') == 'subtitle-highlight' and len(d.get('scenes') or []) == 1 for d in drafts)):
                        from backend.services.studio.game_edits import assemble_game_edits
                        assembled, reviewed_events = assemble_game_edits(drafts, video, {**plan, 'preferences': prefs.model_dump()})
                        if assembled:
                            drafts = assembled
                    def _store_commentary(data, drafts=drafts, reviewed_events=reviewed_events):
                        if reviewed_events:
                            data['events'] = reviewed_events
                        _add_confirmed_drafts(data, drafts)
                    store.change(project_id, _store_commentary)
                    result_count += len(drafts)
                    succeeded_goals.append(goal)
                    continue
                if goal == 'content' or plan.get('confirmed_analysis', 'subtitle') == 'subtitle':
                    if subtitle_error is not None:
                        raise subtitle_error
                    if subtitle_clips is None:
                        try:
                            subtitle_clips = run_content(project_id, video)
                        except Exception as error:
                            subtitle_error = error
                            raise
                    if goal == 'content':
                        drafts = []
                        if subtitle_clips:
                            source_duration = float(intelligence._probe(video).get('duration') or 0)
                            drafts = _drafts_from_content_clips(
                                project_id,
                                subtitle_clips,
                                prefs,
                                source_duration,
                                window=(plan.get('overrides') or {}).get('source_window'),
                                origin='subtitle-content',
                                include_score=False,
                            )
                            if drafts:
                                store.change(project_id, lambda data, drafts=drafts: _add_confirmed_drafts(data, drafts))
                        has_timed_clips = any(
                            isinstance(c, dict) and c.get('start_time') and c.get('end_time')
                            for c in (subtitle_clips or ())
                        )
                        if not drafts and has_timed_clips:
                            raise ContentPipelineFailure('ANALYZE', '没有提取到可用片段，请重试或调整片段范围。', code='timeline_empty')
                    if goal == 'highlight':
                        from backend.services.studio.subtitle_highlights import make_highlights
                        drafts = make_highlights(subtitle_clips, prefs, intelligence._probe(video).get('duration'))
                        if any(isinstance(c, dict) and c.get('fallback_origin') == 'local_quick_cut' for c in (subtitle_clips or ())):
                            for d in drafts:
                                d['fallback_origin'] = 'local_quick_cut'
                        store.change(project_id, lambda data, drafts=drafts: _add_confirmed_drafts(data, drafts))
                    if goal == 'promo':
                        from backend.services.studio.subtitle_promo import make_promos
                        drafts = make_promos(project_id, subtitle_clips, prefs, intelligence._probe(video).get('duration'), instruction)
                        if any(isinstance(c, dict) and c.get('fallback_origin') == 'local_quick_cut' for c in (subtitle_clips or ())):
                            for d in drafts:
                                d['fallback_origin'] = 'local_quick_cut'
                        store.change(project_id, lambda data, drafts=drafts: _add_confirmed_drafts(data, drafts))
                    mark_project(project_id, 'processing')
                    result_count += len(drafts) if (goal != 'content' or drafts) else len(subtitle_clips)
                    succeeded_goals.append(goal)
                    continue
                if plan.get('confirmed_analysis', 'subtitle') != 'visual':
                    raise UserFacingError('此确认未授权视觉分析；请重新选择处理方式')
                if not intelligence.ready():
                    raise UserFacingError('请先在设置中配置视觉理解模型')
                if visual_error is not None:
                    raise visual_error
                if visual_degraded_to_subtitle:
                    source_duration = intelligence._probe(video).get('duration')
                    if goal == 'highlight':
                        from backend.services.studio.subtitle_highlights import make_highlights
                        drafts = make_highlights(subtitle_clips, prefs, source_duration)
                    elif goal == 'promo':
                        from backend.services.studio.subtitle_promo import make_promos
                        drafts = make_promos(project_id, subtitle_clips, prefs, source_duration, instruction)
                    else:
                        drafts = _drafts_from_content_clips(
                            project_id,
                            subtitle_clips,
                            prefs,
                            float(source_duration or 0),
                            window=(plan.get('overrides') or {}).get('source_window'),
                            origin='subtitle-content',
                            include_score=False,
                        )
                    if any(isinstance(c, dict) and c.get('fallback_origin') == 'local_quick_cut' for c in (subtitle_clips or ())):
                        for d in drafts:
                            d['fallback_origin'] = 'local_quick_cut'
                    store.change(project_id, lambda data, drafts=drafts: _add_confirmed_drafts(data, drafts))
                    result_count += len(drafts)
                    succeeded_goals.append(goal)
                    continue
                if events is None:
                    try:
                        if plan.get('content_type') == 'gameplay' and 'highlight' in plan['selected_goals']:
                            events, coverage = analyze(video, prefs, stage, instruction, gameplay=True)
                        else:
                            events, coverage = analyze(video, prefs, stage, instruction) if instruction else analyze(video, prefs, stage)
                    except Exception as error:
                        if _can_fallback_visual_to_subtitle(error, video, plan):
                            logger.warning(
                                'Production visual analysis failed on %s (%s); degrading to subtitle route',
                                project_id,
                                type(error).__name__,
                            )
                            stage('画面分析异常，自动切回字幕分析')
                            if subtitle_clips is None:
                                subtitle_clips = run_content(project_id, video)
                            visual_degraded_to_subtitle = True
                            source_duration = intelligence._probe(video).get('duration')
                            if goal == 'highlight':
                                from backend.services.studio.subtitle_highlights import make_highlights
                                drafts = make_highlights(subtitle_clips, prefs, source_duration)
                            elif goal == 'promo':
                                from backend.services.studio.subtitle_promo import make_promos
                                drafts = make_promos(project_id, subtitle_clips, prefs, source_duration, instruction)
                            else:
                                drafts = _drafts_from_content_clips(
                                    project_id,
                                    subtitle_clips,
                                    prefs,
                                    float(source_duration or 0),
                                    window=(plan.get('overrides') or {}).get('source_window'),
                                    origin='subtitle-content',
                                    include_score=False,
                                )
                            if any(isinstance(c, dict) and c.get('fallback_origin') == 'local_quick_cut' for c in (subtitle_clips or ())):
                                for d in drafts:
                                    d['fallback_origin'] = 'local_quick_cut'
                            store.change(project_id, lambda data, drafts=drafts: _add_confirmed_drafts(data, drafts))
                            result_count += len(drafts)
                            succeeded_goals.append(goal)
                            continue
                        # Both visual goals share one attempt, including its failure.
                        # A second paid scan requires a new explicit user confirmation.
                        visual_error = error
                        raise
                    store.change(project_id, lambda data:data.update(events=[e.model_dump() for e in events]))
                drafts = make_drafts(events, prefs, instruction, source_duration=intelligence._probe(video).get('duration'))
                if (goal == 'highlight' and plan.get('content_type') == 'gameplay' and drafts
                        and all(d.get('origin') == 'visual-highlight' and len(d.get('scenes') or []) == 1 for d in drafts)):
                    from backend.services.studio.game_edits import assemble_game_edits
                    assembled, _ = assemble_game_edits(drafts, video, {**plan, 'preferences': prefs.model_dump()})
                    if assembled:
                        drafts = assembled
                if (video.parent / 'input.srt').exists():
                    for draft in drafts:
                        draft['subtitles'] = True
                store.change(project_id, lambda data, drafts=drafts: _add_confirmed_drafts(data, drafts))
                result_count += len(drafts)
                succeeded_goals.append(goal)
            except (project_cancellation.JobStopped, project_cancellation.ProjectDeleted, project_cancellation.ServiceRestarted):
                raise
            except Exception as error:
                store.raise_owned_read_error(error)
                if _is_job_budget_error(error) and result_count == 0:
                    from backend.services.studio import production_checkpoint
                    with suspend_clip_job_budget():
                        rescued_drafts, rescued_events, rescued_cov, rescue_src = (
                            production_checkpoint.build_budget_rescue_drafts(project_id, video, plan)
                        )
                    window = (plan.get('overrides') or {}).get('source_window')
                    win_start = win_end = None
                    if isinstance(window, dict) and window.get('end') is not None:
                        try:
                            ws = float(window.get('start', 0) or 0)
                            we = float(window['end'])
                            if we > ws:
                                win_start, win_end = ws, we
                        except (TypeError, ValueError):
                            win_start = win_end = None
                    if rescued_drafts and win_start is not None and win_end is not None:
                        clamped_drafts = []
                        for d in rescued_drafts:
                            kept_scenes = []
                            for sc in (d.get('scenes') or ()):
                                try:
                                    s_val = float(sc['start'])
                                    e_val = float(sc['end'])
                                except (KeyError, TypeError, ValueError):
                                    continue
                                if e_val <= win_start or s_val >= win_end:
                                    continue
                                ns = max(s_val, win_start)
                                ne = min(e_val, win_end)
                                if ne > ns:
                                    kept_scenes.append({**sc, 'start': round(ns, 2), 'end': round(ne, 2)})
                            if kept_scenes:
                                clamped_drafts.append({**d, 'scenes': kept_scenes})
                        rescued_drafts = clamped_drafts
                    if rescued_drafts:
                        prefs_fallback = Preferences.model_validate(
                            plan.get('goal_preferences', {}).get(goal) or {**plan['confirmed_preferences'], 'goal': goal}
                        )
                        normalized_rescued = []
                        for d in rescued_drafts:
                            scenes_valid = []
                            for sc in (d.get('scenes') or ()):
                                try:
                                    scenes_valid.append(Scene(
                                        id=str(sc.get('id') or uuid.uuid4().hex),
                                        label=str(sc.get('label') or d.get('title') or '快速保底片段')[:120],
                                        start=float(sc['start']),
                                        end=float(sc['end']),
                                        evidence=str(sc.get('evidence') or '')[:1000],
                                    ))
                                except (KeyError, TypeError, ValueError):
                                    continue
                            if not scenes_valid:
                                continue
                            normalized_rescued.append(Draft(
                                id=str(d.get('id') or uuid.uuid4().hex),
                                title=str(d.get('title') or scenes_valid[0].label)[:120],
                                hook=str(d.get('hook') or '')[:200],
                                scenes=scenes_valid,
                                origin=str(d.get('origin') or 'local-budget-rescue'),
                                fallback_origin=d.get('fallback_origin'),
                                language=prefs_fallback.language,
                                aspect=prefs_fallback.aspect,
                                layout='blur' if prefs_fallback.aspect == 'portrait' else 'fit',
                                subtitles=bool(d.get('subtitles', True)),
                            ).model_dump())
                        rescued_drafts = normalized_rescued
                    if rescued_drafts:
                        def _store_rescued(data, drafts=rescued_drafts, evs=rescued_events):
                            if evs:
                                data['events'] = evs
                            _add_confirmed_drafts(data, drafts)
                        with suspend_clip_job_budget():
                            store.change(project_id, _store_rescued)
                        if rescued_cov and not coverage:
                            coverage = rescued_cov
                        result_count += len(rescued_drafts)
                        succeeded_goals.append(goal)
                        budget_rescue_source = rescue_src
                        logger.warning(
                            'Manual Studio production hit job_budget for %s; rescued %d draft(s) via %s',
                            project_id, len(rescued_drafts), rescue_src,
                        )
                        for rem_goal in plan['selected_goals'][goal_idx + 1:]:
                            failed_goals.append(rem_goal)
                            error_codes.append(studio_error_code(error))
                            goal_errors.append(error)
                            contexts.append(studio_failure_context(error, 'production'))
                            errors.append(labels[rem_goal] + '：' + user_visible_error(error)[:500])
                        break
                failed_goals.append(goal)
                error_codes.append(studio_error_code(error))
                goal_errors.append(error)
                contexts.append(studio_failure_context(error, 'production'))
                if all(error is not previous_error for previous_error in reported):
                    capture_studio_exception(error, 'production', analysis_mode=plan.get('confirmed_analysis', 'subtitle'), goal=goal)
                    reported.append(error)
                errors.append(labels[goal] + '：' + user_visible_error(error)[:500])
                if isinstance(error, VisionRequestError):
                    diagnostics.append({'goal':goal, **error.diagnostics()})
        result = {'status':'failed' if errors else 'completed', 'created_at':store.now(),
                  'outcome':'partial' if errors and succeeded_goals else 'failed' if errors else 'completed',
                  'requested_goals':plan['selected_goals'], 'succeeded_goals':succeeded_goals,
                  'failed_goals':failed_goals, 'result_count':result_count,
                  'duration_ms':round((monotonic() - started) * 1000)}
        if budget_rescue_source:
            result['budget_rescued'] = True
            result['budget_rescue_source'] = budget_rescue_source
        if coverage:
            result['coverage'] = coverage
        if diagnostics:
            result['diagnostics'] = diagnostics
        held = None
        if errors:
            result['error'] = '；'.join(errors)
            # the primary cause is the first product failure, else the first user one; the rest go along.
            # The snapshot written below is that same cause. A secondary goal's request record must not
            # replace the primary's stage or upstream (and a later success still cannot, #397).
            from backend.core.failure_attribution import rank_failures
            ranked = rank_failures([
                {'error_code': code, **context, '_error': goal_error}
                for code, context, goal_error in zip(error_codes, contexts, goal_errors)
            ])
            primary, *others = ranked
            held = primary.pop('_error', None)
            for other in others:
                other.pop('_error', None)
            result.update(primary)
            if others:
                result['secondary_error_codes'] = [f['error_code'] for f in others]
                result['secondary_upstream_error_types'] = [f.get('upstream_error_type') or '' for f in others]
                # page only (not an event field) - which settings row fixes a secondary user cause.
                result['secondary_failure_stages'] = [f.get('failure_stage') or '' for f in others]
        from backend.core.llm_emit import failure_in_hand
        with suspend_clip_job_budget():
            with failure_in_hand(held):
                store.change(project_id, lambda data: store.settle_attempt(data, kind='production', analysis=result))
            mark_project(project_id, 'failed' if errors else 'completed', studio_draft_count=len(store.read(project_id)['drafts']))
    except project_cancellation.JobStopped:
        return
    except Exception as error:
        with suspend_clip_job_budget():
            store.raise_owned_read_error(error)
            capture_studio_exception(error, 'production', analysis_mode=plan.get('confirmed_analysis', 'subtitle'))
            failure = {'status':'failed','error':user_visible_error(error), 'error_code':studio_error_code(error),
                'outcome':'partial' if succeeded_goals else 'failed', 'requested_goals':plan['selected_goals'],
                'succeeded_goals':succeeded_goals, 'failed_goals':[g for g in plan['selected_goals'] if g not in succeeded_goals],
                'result_count':result_count, 'duration_ms':round((monotonic() - started) * 1000),
                **studio_failure_context(error, 'production')}
            try:
                store.change(project_id, lambda data: store.settle_attempt(data, kind='production', analysis=failure))
                mark_project(project_id,'failed')
            except FileNotFoundError:
                pass
