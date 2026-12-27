"""Studio job state, lifecycle tracking, cancellation, and progress helpers."""

import json
import logging
from datetime import UTC

from backend.core import llm_usage, project_cancellation
from backend.core.failure_codes import user_visible_error
from backend.core.sentry_setup import studio_error_code, studio_failure_context
from backend.services.studio import attempts
from backend.services.studio.jobs_parts._facade import jobs_facade

logger = logging.getLogger("backend.services.studio.jobs")


_BUDGETED_STAGES = frozenset(('production', 'render'))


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


def source(project_id):
    from backend.services.publish_export import find_source_video
    return find_source_video(project_id)


def _project_has_subtitle(project_id):
    _j = jobs_facade()
    try:
        video = _j.source(project_id)
        if video is not None and (video.parent / 'input.srt').is_file():
            return True
    except Exception as exc:  # noqa: BLE001 - missing source is just "no subtitle yet"
        logger.debug('source subtitle probe failed (%s)', type(exc).__name__)
    try:
        root = _j.store.directory(project_id)
        return (root / 'input.srt').is_file()
    except Exception as exc:  # noqa: BLE001
        logger.debug('project root subtitle probe failed (%s)', type(exc).__name__)
        return False


def _freeze_phase_identity(project_id):
    """a run phase's worker starts from the identity its start record froze, so snapshots
    and Sentry taken before the first model request name that connection (not today's settings)."""
    _j = jobs_facade()
    try:
        data = json.loads((_j.store.directory(project_id) / 'metadata' / 'studio.json').read_text(encoding='utf-8'))
        from backend.core.llm_emit import freeze_phase_identity
        freeze_phase_identity((data.get('analysis') if isinstance(data, dict) else None) or {})
    except Exception:
        logger.debug('phase identity was not frozen', exc_info=True)


def _is_cancelled_record(record) -> bool:
    if not isinstance(record, dict):
        return False
    status = record.get('status')
    if status == 'cancelled':
        return True
    if status == 'failed':
        return bool(record.get('cancelled')) or record.get('error_code') == 'cancelled'
    return False


_CANCELLED_RENDER_JOBS: set[str] = set()


def _is_cancelled_render_job(project_id: str, job_id: str) -> bool:
    """Return True if a queued render job was already cancelled before worker admission (#838)."""
    _j = jobs_facade()
    try:
        data = _j.store.read(project_id)
    except Exception as exc:  # noqa: BLE001 - missing/unreadable project handled inside worker
        logger.debug('cancelled render check could not read store (%s)', type(exc).__name__)
        return False
    for job in (data.get('jobs') or []):
        if isinstance(job, dict) and job.get('job_id') == job_id:
            return job.get('status') == 'cancelled'
    return False


def _is_stale_or_cancelled_production_task(project_id: str, identity, fn_name: str, args: tuple) -> bool:
    """Return True if a queued production/screening task was cancelled or superseded before worker admission (#838)."""
    _j = jobs_facade()
    try:
        data = _j.store.read(project_id)
    except Exception as exc:  # noqa: BLE001 - missing/unreadable project handled inside worker
        logger.debug('stale production check could not read store (%s)', type(exc).__name__)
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
    if isinstance(identity, (tuple, list)) and len(identity) >= 2 and identity[0] == 'rescreen':
        run_id = identity[1]
        analysis = data.get('analysis') if isinstance(data.get('analysis'), dict) else {}
        if run_id and analysis.get('run_id') not in (None, run_id):
            return True
        if _j._is_cancelled_record(analysis):
            return True
        if analysis and analysis.get('status') not in ('running', 'queued'):
            return True
        return False
    if isinstance(identity, (tuple, list)) and len(identity) >= 3 and identity[0] == 'analysis' and identity[2] in ('production', 'screening'):
        run_id = identity[1]
        analysis = data.get('analysis') if isinstance(data.get('analysis'), dict) else {}
        generation = data.get('generation') if isinstance(data.get('generation'), dict) else {}
        if run_id and analysis.get('run_id') not in (None, run_id):
            return True
        if _j._is_cancelled_record(analysis) or _j._is_cancelled_record(generation):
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
        if _j._is_cancelled_record(analysis) or _j._is_cancelled_record(generation):
            return True
    return False


def _tracked(stage):
    """Record model token usage of a studio job (first argument: project id) under `stage`.

    Production and render each take the clip-job wall clock for the whole tracked
    call. Boundaries, burned captions, post copy, packaging and render model calls
    then share that cap. A nested content-pipeline bind does not clear it.
    """
    _j = jobs_facade()
    def wrap(fn):
        from contextlib import nullcontext
        from functools import wraps

        @wraps(fn)
        def run(project_id, *args, **kwargs):
            identity = kwargs.pop('_io_receipt', None)
            from backend.core.project_cancellation import (
                JobStopped,
                ProjectDeleted,
                bind,
                is_stopped,
            )
            if stage in ('production', 'screening'):
                if _j._is_stale_or_cancelled_production_task(project_id, identity, fn.__name__, args):
                    return None
            if stage == 'render':
                admitted_job_id = (
                    identity[1]
                    if isinstance(identity, (tuple, list)) and len(identity) >= 2 and identity[0] == 'render'
                    else (args[1] if len(args) >= 2 and isinstance(args[1], str) else kwargs.get('job_id'))
                )
                if admitted_job_id and admitted_job_id in _CANCELLED_RENDER_JOBS:
                    return None
                if is_stopped(project_id) and admitted_job_id and _j._is_cancelled_render_job(project_id, admitted_job_id):
                    return None
            from backend.core import llm_telemetry
            from backend.core.desktop_env_guard import keep_awake
            from backend.core.job_budget import bound_clip_job
            from backend.core.run_context import bind_run_context
            budget = bound_clip_job() if stage in _j._BUDGETED_STAGES else nullcontext()
            wake_guard = keep_awake() if stage in _j._BUDGETED_STAGES or stage in ('download', 'render', 'subtitle') else nullcontext()
            tracked_job_id = (
                identity[1]
                if isinstance(identity, (tuple, list)) and len(identity) >= 2 and identity[0] == 'render'
                else kwargs.get('job_id')
            )
            tracked_attempt_id = kwargs.get('attempt_id')
            if not tracked_attempt_id and isinstance(identity, (tuple, list)) and identity and identity[0] == 'analysis':
                try:
                    gen = (_j.store.read(project_id) or {}).get('generation') or {}
                    tracked_attempt_id = gen.get('attempt_id')
                except Exception as exc:  # noqa: BLE001
                    logger.debug('attempt_id lookup skipped (%s)', type(exc).__name__)
            # Map tracked studio stages onto heartbeat buckets (1.5.9 A1-C).
            hb_stage = {
                'screening': 'screening', 'download': 'download', 'subtitle': 'subtitle',
                'production': 'analyze', 'analyze': 'analyze', 'render': 'render',
                'visual_analysis': 'analyze', 'ai_cover': 'analyze',
            }.get(stage, 'idle')
            try:
                from backend.services.studio import run_heartbeat
                run_heartbeat.set_stage(hb_stage, project_id=project_id)
            except Exception as exc:  # noqa: BLE001
                logger.debug('run_heartbeat set_stage failed (%s)', type(exc).__name__)
            try:
                with (
                    bind_run_context(
                        project_id=project_id,
                        job_id=tracked_job_id,
                        attempt_id=tracked_attempt_id,
                        stage=stage,
                    ),
                    budget,
                    wake_guard,
                    bind(project_id),
                    _j.store.worker_read_scope(project_id, identity),
                    llm_usage.tracking(project_id),
                    llm_usage.stage(stage),
                    llm_telemetry.track_run(),
                ):
                    if stage in ('production', 'screening'):
                        if _j._is_stale_or_cancelled_production_task(project_id, identity, fn.__name__, args):
                            return None
                    if identity and identity[0] == 'analysis':
                        _j._freeze_phase_identity(project_id)
                    try:
                        return fn(project_id, *args, **kwargs)
                    except (ProjectDeleted, JobStopped):
                        return None  # deleted or user-stopped: nothing further to record
                    except PermissionError as error:
                        if _j.store.read_error_needs_report(error):
                            phase = {'visual_analysis': 'analysis', 'ai_cover': 'production'}.get(stage, stage)
                            _j.capture_studio_exception(error, phase)
                        raise
            finally:
                try:
                    from backend.services.studio import run_heartbeat
                    run_heartbeat.set_stage('idle', project_id=project_id)
                except Exception as exc:  # noqa: BLE001
                    logger.debug('run_heartbeat clear stage failed (%s)', type(exc).__name__)
        return run
    return wrap


def mark_project(project_id, status, **config):
    from backend.core.database import SessionLocal
    from backend.models.project import Project, ProjectStatus
    with SessionLocal() as db:
        p = db.query(Project).filter(Project.id == project_id).first()
        if p:
            p.status = ProjectStatus(status)
            p.processing_config = {**(p.processing_config or {}), **config}
            if status == 'completed':
                from datetime import datetime
                p.completed_at = datetime.now(UTC)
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
    _j = jobs_facade()

    _j._cancelled_projects.add(project_id)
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
            if isinstance(generation, dict):
                if generation.get('automotion_auto_pending') or generation.get('automotion_auto_pending_ids'):
                    generation['automotion_auto_pending'] = False
                    generation['automotion_auto_pending_ids'] = []
                    stopped = True
                if generation.get('status') in ('screening', 'production', 'rendering', 'running', 'queued'):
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
                    if job.get('job_id'):
                        _CANCELLED_RENDER_JOBS.add(str(job['job_id']))
                    stopped = True
            for variant in data.get('output_variants') or []:
                if isinstance(variant, dict) and variant.get('status') in ('queued', 'running', 'preparing'):
                    if variant.get('render_job_id') in completed_job_ids:
                        variant['status'] = 'completed'
                        continue
                    if variant.get('status') == 'preparing':
                        variant['needs_prepare'] = True
                    if variant.get('render_job_id'):
                        _CANCELLED_RENDER_JOBS.add(str(variant['render_job_id']))
                    variant['status'] = 'cancelled'
                    stopped = True
        try:
            _j.store.change(project_id, mutate)
        except FileNotFoundError:
            pass
    try:
        _j._mark_stopped_project_if_processing(project_id)
    except Exception:  # noqa: BLE001 - best-effort DB sync after stop
        logger.warning('Failed to sync stopped project status for %s', project_id)
    return {'cancelled': True, 'stopped_active': stopped}


def _still_this_run(data, attempt_id, run_id) -> bool:
    """A late failure may write only the run that still owns the generation. A newer attempt is left alone."""
    _j = jobs_facade()
    analysis = data.get('analysis') or {}
    if run_id and analysis.get('run_id') not in (None, run_id):
        return False
    generation = data.get('generation') or {}
    if attempt_id is not None and generation.get('attempt_id') != attempt_id:
        return False
    if _j._is_cancelled_record(analysis) or _j._is_cancelled_record(generation):
        return False
    open_now = attempts.current(data)
    if attempt_id is not None and open_now and open_now.get('attempt_id') != attempt_id:
        return False
    return True


def _is_job_budget_error(error: BaseException) -> bool:
    from backend.core.job_budget import JobDurationExceeded
    if isinstance(error, JobDurationExceeded):
        return True
    if getattr(error, 'code', None) == 'job_budget':
        return True
    try:
        return studio_error_code(error) == 'job_budget'
    except Exception as exc:  # noqa: BLE001
        logger.debug('job_budget error classification failed (%s)', type(exc).__name__)
        return False


def _fail_generation(project_id, error, started, skipped, attempt_id=None, run_id=None):
    """The failure branch of a generation run: attribution snapshot, run_id kept, duration_ms, mark_project.
    A round that took over the generation since is left alone."""
    _j = jobs_facade()
    _j.store.raise_owned_read_error(error)
    _j.capture_studio_exception(error, 'production')
    code = studio_error_code(error)
    context = studio_failure_context(error, 'production')
    try:
        from backend.services.studio.readiness import maybe_mark_quota_from_failure
        maybe_mark_quota_from_failure(error)
    except Exception as exc:  # noqa: BLE001
        logger.debug('quota failure marker update failed (%s)', type(exc).__name__)
    error_text = user_visible_error(error)
    def fail(data):
        return _j.store.settle_attempt(data, kind='fail', error=error_text, error_code=code, skipped=skipped, context=context, duration_ms=round((_j.monotonic() - started) * 1000), guard=lambda d: _still_this_run(d, attempt_id, run_id))
    if _j.store.change(project_id, fail):
        _j.mark_project(project_id, 'failed')


def _promote_editor_variant(data, job, variant_id: str) -> bool:
    """Promote a completed editor re-export onto its target output variant without breaking older outputs.

    Only called once a non-clean-source render reaches `completed`, so failed or cancelled
    re-exports keep the previous finished video intact. Stale AutoMotion state bound to the
    previous `render_job_id` is cleared so cards and Publish preview show the edited clip.
    """
    if not isinstance(job, dict) or job.get('clean_source') or not variant_id:
        return False
    job_id = str(job.get('job_id') or '').strip()
    draft_id = job.get('draft_id')
    if not job_id or not draft_id:
        return False
    job_rev = int(job.get('revision') or 0)
    for variant in data.get('output_variants', []):
        if not isinstance(variant, dict) or variant.get('id') != variant_id:
            continue
        if variant.get('draft_id') != draft_id or variant.get('status') == 'cancelled':
            return False
        current_rev = int(variant.get('draft_revision') or 0)
        if job_rev < current_rev:
            return False
        prev_job_id = variant.get('render_job_id')
        variant['render_job_id'] = job_id
        if job_rev >= 1:
            variant['draft_revision'] = job_rev
        variant['status'] = 'completed'
        variant.pop('error', None)
        if job.get('html_template'):
            variant['html_template'] = job['html_template']
            variant.pop('html_fallback', None)
            variant.pop('requested_template', None)
        else:
            variant.pop('html_template', None)
            if job.get('html_fallback'):
                variant['html_fallback'] = job['html_fallback']
                if job.get('requested_template'):
                    variant['requested_template'] = job['requested_template']
                else:
                    variant.pop('requested_template', None)
            else:
                variant.pop('html_fallback', None)
                variant.pop('requested_template', None)
        if prev_job_id != job_id:
            variant.pop('automotion_beta', None)
        return True
    return False


def _sync_variant_status(project_id, job_id, status, error=None):
    _j = jobs_facade()
    should_schedule_automotion = False

    def update(data):
        nonlocal should_schedule_automotion
        prev_gen_status = (data.get('generation') or {}).get('status') if isinstance(data.get('generation'), dict) else None
        changed = False
        matched_job = None
        for job in data.get('jobs', []):
            if job.get('job_id') == job_id:
                matched_job = job
                if status in ('completed', 'failed') and not job.get('finished_at'):
                    job['finished_at'] = _j.store.now()
                break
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
        if status == 'completed' and isinstance(matched_job, dict) and not matched_job.get('clean_source'):
            for target_vid in matched_job.get('editor_variant_ids') or ():
                _promote_editor_variant(data, matched_job, str(target_vid))
        if changed:
            _j._finish_generation(data)
            new_gen_status = (data.get('generation') or {}).get('status') if isinstance(data.get('generation'), dict) else None
            if new_gen_status in ('completed', 'partial'):
                # Fast zero-DB, zero-subprocess pre-filter: only offload to the background executor
                # when at least one completed variant actually has a rendered MP4 on disk.
                studio_out = _j.store.directory(project_id) / 'output' / 'studio'
                for v in data.get('output_variants') or []:
                    if not isinstance(v, dict) or v.get('status') != 'completed':
                        continue
                    rjid = str(v.get('render_job_id') or '').strip()
                    if not rjid:
                        continue
                    am = v.get('automotion_beta')
                    if isinstance(am, dict) and am.get('status') in ('running', 'enhanced'):
                        continue
                    if (studio_out / f'{rjid}.mp4').is_file():
                        should_schedule_automotion = True
                        break
                if should_schedule_automotion and isinstance(data.get('generation'), dict):
                    data['generation']['automotion_auto_pending'] = True
                    data['generation']['automotion_auto_instance'] = _j.store.INSTANCE
    _j.store.change(project_id, update)
    _j.sync_project_completion(project_id)
    if should_schedule_automotion:
        try:
            # Offload to dedicated single-concurrency executor so render_executor never blocks on preflight/probe_cv2.
            _j.automotion_auto_executor.submit(_j.schedule_progressive_automotion, project_id)
        except Exception as exc:  # noqa: BLE001 - progressive AutoMotion must never affect delivered originals
            logger.debug('Progressive AutoMotion dispatch skipped on %s (%s)', project_id, type(exc).__name__)
            try:
                def _clear_pending(d):
                    g = d.get('generation')
                    if isinstance(g, dict) and g.get('automotion_auto_pending'):
                        g['automotion_auto_pending'] = False
                _j.store.change(project_id, _clear_pending)
            except Exception:  # noqa: BLE001
                pass


def _finish_generation(data):
    _j = jobs_facade()
    _j.store.settle_attempt(data, kind='finish')
