"""Crash/restart recovery and generation/attempt settlement for Studio store."""
import logging

from backend.services.studio.failure_identity import (
    carry_screening,
)
from backend.services.studio.failure_identity import (
    frozen as attempt_identity,
)
from backend.services.studio.store_parts.locking import _serialized
from backend.services.studio.store_parts.receipts import variant_identity

logger = logging.getLogger('backend.services.studio.store')


def _store():
    from backend.services.studio import store

    return store


def producer_alive(generation):
    """A CLI / MCP producer process (quick_output_runner) that is still running owns the run."""
    s = _store()
    producer = generation.get('producer') if isinstance(generation, dict) else None
    if not isinstance(producer, dict) or not isinstance(producer.get('pid'), int):
        return False
    if producer.get('pid') == s.os.getpid():
        return False  # this process: INSTANCE decides
    try:
        import psutil
        created = psutil.Process(producer['pid']).create_time()
    except Exception as error:  # noqa: BLE001 - NoSuchProcess / AccessDenied / missing psutil
        return type(error).__name__ == 'AccessDenied'  # inaccessible is not proof it stopped
    return abs(created - float(producer.get('created_at') or 0)) <= .01


def _stale_analysis(analysis):
    # Every running analysis records its owning process; one without an owner is not
    # provably abandoned and keeps the previous in-memory-only handling below.
    return (isinstance(analysis, dict) and analysis.get('status') == 'running'
            and bool(analysis.get('instance')) and analysis.get('instance') != _store().INSTANCE)


def interrupted_run(data):
    """True when a previous process left this project mid-run. recover() persists that terminal; read() does not."""
    s = _store()
    generation = data.get('generation') if isinstance(data, dict) else None
    analysis = data.get('analysis') if isinstance(data, dict) else None
    if producer_alive(generation):
        return False
    if _stale_analysis(analysis):
        return True
    # Long-video kill (RC156 #13 case 3 / c3-long): analysis may already look failed
    # (previous in-memory recovery) while generation is still in production and the
    # project index stays processing forever across restarts.
    if (isinstance(generation, dict) and generation.get('status') in ('screening', 'production')
            and generation.get('auto_start')
            and not (isinstance(analysis, dict) and analysis.get('status') == 'running'
                     and analysis.get('instance') == s.INSTANCE)):
        return True
    # A finished screening/production always replaces the running analysis, so only a
    # render whose last variant settled without settling the generation is left here.
    if not isinstance(generation, dict) or generation.get('status') != 'rendering' or not generation.get('auto_start'):
        return False
    if isinstance(analysis, dict) and analysis.get('status') == 'running' and analysis.get('instance') == s.INSTANCE:
        return False  # owned by this process: still running
    variants = [row for row in data.get('output_variants') or [] if isinstance(row, dict) and row.get('status') != 'on_demand']
    return bool(variants) and all(row.get('status') in ('completed', 'failed') for row in variants)


def _report_crash_recovery(instance, data):
    """1.5.9 N4: every recover path (startup reconcile, home-list heal, API) reports one Sentry per crash instance.

    Fingerprint / once-per-instance semantics live in ``capture_crash_recovery``. Call before
    ``release`` so ``.fault`` frames are still on disk.
    """
    if not isinstance(instance, str) or len(instance) != 32:
        return
    generation = data.get('generation') if isinstance(data.get('generation'), dict) else {}
    analysis = data.get('analysis') if isinstance(data.get('analysis'), dict) else {}
    reason = generation.get('restart_reason') or analysis.get('restart_reason')
    if reason != 'crash':
        return
    fields = {
        'restart_reason': 'crash',
        'shutdown_kind': generation.get('shutdown_kind') or analysis.get('shutdown_kind'),
        'crash_exit': generation.get('crash_exit') or analysis.get('crash_exit') or 'unknown',
        'crash_stage': generation.get('crash_stage') or analysis.get('crash_stage') or 'unknown',
        'crash_uptime_bucket': generation.get('crash_uptime_bucket') or analysis.get('crash_uptime_bucket') or 'unknown',
        'crash_rss_bucket': generation.get('crash_rss_bucket') or analysis.get('crash_rss_bucket') or 'unknown',
        'crash_disk_bucket': generation.get('crash_disk_bucket') or analysis.get('crash_disk_bucket') or 'unknown',
        'crash_has_fault': bool(generation.get('crash_has_fault') if 'crash_has_fault' in generation else analysis.get('crash_has_fault')),
    }
    try:
        from backend.core.sentry_setup import capture_crash_recovery
        capture_crash_recovery(instance, fields)
    except Exception:  # noqa: BLE001 - monitoring must not block recovery
        logger.warning('Studio crash recovery sentry report failed')


def _record_restart_shutdown_kind(data, instance):
    """/ a render settled because of a restart records how the previous process ended."""
    s = _store()
    generation = data.get('generation') if isinstance(data.get('generation'), dict) else None
    if not generation or generation.get('status') == 'rendering':
        return
    variants = [v for v in data.get('output_variants') or [] if isinstance(v, dict)]
    if generation.get('error_code') == s.RESTART_CODE or any(v.get('error_code') == s.RESTART_CODE for v in variants):
        from backend.services.studio.shutdown_marker import (
            crash_fields,
            restart_reason,
            shutdown_kind,
        )
        if instance:
            kind = shutdown_kind(instance)
            generation['shutdown_kind'] = kind
            if isinstance(data.get('analysis'), dict):
                data['analysis']['shutdown_kind'] = kind
        generation['restart_reason'] = restart_reason(instance)
        fields = crash_fields(instance)
        if fields:
            generation.update(fields)
            if isinstance(data.get('analysis'), dict):
                data['analysis'].update(fields)


def _recover_interrupted_run(data):
    """Close a screening/production/rendering run whose worker died with the previous process.

    Before RC156 #13 only the analysis flag flipped (in memory, never persisted), so the
    generation stayed in production and the project index showed processing (or completed)
    with no reason forever.
    """
    if not interrupted_run(data):
        return False
    s = _store()
    analysis = data.get('analysis') if isinstance(data.get('analysis'), dict) else None
    from backend.services.studio.shutdown_marker import (
        crash_fields,
        restart_reason,
        shutdown_kind,
    )
    instance = (analysis or {}).get('instance')
    kind = shutdown_kind(instance)
    reason = restart_reason(instance)
    crash = crash_fields(instance)
    generation = data.get('generation') if isinstance(data.get('generation'), dict) else None
    variants = [row for row in data.get('output_variants') or [] if isinstance(row, dict) and row.get('status') != 'on_demand']
    if generation and generation.get('status') == 'rendering' and variants:
        if _stale_analysis(analysis):
            for variant in variants:
                # Created but never handed to a render worker before the process ended.
                if variant.get('status') == 'queued' and not variant.get('render_job_id'):
                    variant.update(status='failed', error=s.RESTART_MESSAGE, error_code=s.RESTART_CODE)
        s.settle_generation(data)
        if generation.get('status') != 'rendering':
            _record_restart_shutdown_kind(data, (analysis or {}).get('instance'))
            return True
    if generation and generation.get('status') in ('screening', 'production', 'rendering') and not (generation['status'] == 'rendering' and variants):
        owned = isinstance(analysis, dict) and analysis.get('status') == 'running' and analysis.get('instance') == s.INSTANCE
        if owned:
            return False
        stage = generation['status']
        identity = attempt_identity(analysis, generation)
        generation.update(status='failed', error=s.RESTART_MESSAGE, error_code=s.RESTART_CODE, failure_stage=stage, finished_at=s.now(), shutdown_kind=kind, restart_reason=reason, **crash, **identity)
        data['analysis'] = {'status': 'failed', 'phase': stage, 'run_id': (analysis or {}).get('run_id'),
                            'error': s.RESTART_MESSAGE, 'error_code': s.RESTART_CODE, 'outcome': 'failed', 'created_at': s.now(),
                            'failure_stage': stage, 'shutdown_kind': kind, **crash, **identity, **carry_screening(analysis, generation)}
        return True
    if analysis and _stale_analysis(analysis):
        # Manual (confirmation) flows and visual analysis persist the same catalog sentence.
        for key in ('message', 'percent', 'instance'):
            analysis.pop(key, None)
        phase = analysis.get('phase')
        stage = phase if phase in ('screening', 'production') else 'render' if phase == 'rendering' else 'other'
        analysis.update(status='failed', error=s.RESTART_MESSAGE, error_code=s.RESTART_CODE, failure_stage=stage, shutdown_kind=kind, restart_reason=reason, **crash)
        return True
    return False


@_serialized
def recover(project_id: str, *, defer_auto_resume_terminal: bool = False):
    s = _store()
    path = s.directory(project_id) / 'metadata' / 'studio.json'
    data = s.read(project_id)
    if not path.exists() or producer_alive(data.get('generation')):
        return data  # a live CLI / MCP producer owns its run
    interrupted = set()
    prior_analysis = data.get('analysis') if isinstance(data.get('analysis'), dict) else None
    dead_instance = prior_analysis.get('instance') if _stale_analysis(prior_analysis) else None
    cover_finished = s._apply_finished_covers(path, data)
    for job in data['jobs']:
        if job['status'] == 'completed' and job.get('cover_pending') and job.get('instance') != s.INSTANCE:
            job['cover_pending'] = False
            cover_finished = True
        if job['status'] in ('queued', 'running') and job.get('instance') != s.INSTANCE:
            job.update(status='failed', error=s.RESTART_MESSAGE, error_code=s.RESTART_CODE)
            interrupted.add(job.get('job_id'))
    linked = s._apply_saved_render_links(data)
    abandoned_claim = False
    settle = linked
    for variant in data['output_variants']:
        cover_job = variant.get('cover_job') or {}
        if cover_job.get('status') in ('queued', 'running') and cover_job.get('instance') != s.INSTANCE:
            cover_job.update(status='failed', error=s.RESTART_MESSAGE)
            settle = True
        am_beta = variant.get('automotion_beta')
        if isinstance(am_beta, dict) and am_beta.get('status') == 'running' and am_beta.get('instance') != s.INSTANCE:
            am_beta.update(
                status='fallback',
                stage='',
                active_version='original',
                reason='service_restarted',
                updated_at=s.now(),
            )
            am_beta.pop('instance', None)
            am_beta.pop('_run_token', None)
            settle = True
        if variant.get('status') == 'queued' and not variant.get('render_job_id') and variant.get('render_dispatch_claimed') and variant.get('render_dispatch_instance') != s.INSTANCE:
            variant.update(status='failed', error=s.RESTART_MESSAGE, error_code=s.RESTART_CODE)
            variant.pop('render_dispatch_claimed', None)
            variant.pop('render_dispatch_instance', None)
            abandoned_claim = True
            settle = True
        elif variant.get('status') == 'preparing' and variant.get('instance') != s.INSTANCE:
            variant.update(status='failed', error=s.RESTART_MESSAGE, error_code=s.RESTART_CODE, needs_prepare=True)
            settle = True
        elif variant.get('status') in ('queued', 'running') and variant.get('render_job_id') in interrupted:
            variant.update(status='failed', error=s.RESTART_MESSAGE, error_code=s.RESTART_CODE)
            settle = True
    cleared_am_pending = False
    gen = data.get('generation')
    if (
        isinstance(gen, dict)
        and (gen.get('automotion_auto_pending') or gen.get('automotion_auto_pending_ids'))
        and gen.get('automotion_auto_instance') != s.INSTANCE
    ):
        gen['automotion_auto_pending'] = False
        gen['automotion_auto_pending_ids'] = []
        gen.pop('automotion_auto_instance', None)
        cleared_am_pending = True
    if settle and data.get('generation'):
        s.settle_generation(data)
        _record_restart_shutdown_kind(data, dead_instance)
    patched = s._apply_io_failure(path, data) or linked or abandoned_claim or cover_finished or settle or cleared_am_pending or bool(interrupted)
    handled = s._receipts(path)
    patched = s._apply_read_receipts(path, data, handled) or patched
    patched = _recover_interrupted_run(data) or patched
    analysis = data.get('analysis')
    if isinstance(analysis, dict) and analysis.get('status') == 'running' and not analysis.get('instance'):
        stage = analysis.get('phase') if analysis.get('phase') in ('screening', 'production') else 'other'
        analysis.update(status='failed', error=s.RESTART_MESSAGE, error_code=s.RESTART_CODE, failure_stage=stage, shutdown_kind='unknown')
    if patched:
        if defer_auto_resume_terminal:
            data['_defer_auto_resume_terminal'] = True
        try:
            s.write(project_id, data)
        except OSError:
            logger.warning('Studio terminal receipt persistence deferred')
        else:
            s._drop_receipts(path, handled)
            s._pending_links.pop(path, None)
            if dead_instance:
                s._defer_crash_recovery(dead_instance, data)
        finally:
            data.pop('_defer_auto_resume_terminal', None)
    else:
        s._drop_receipts(path, handled)
        s._pending_links.pop(path, None)
    return data


def settle_generation(data):
    """Settle the generation once every requested (not backup) variant is completed or failed.
    Judged only on this round's outputs (attempts.round_outputs, the same scope as the receipt): the current
    attempt's outputs plus those a variant retry redid. An older round's failure neither taints nor completes
    this round. No attempt record -> the whole workspace. An attempt that stamped nothing is not settled here."""
    s = _store()
    from backend.services.studio import attempts
    scope = attempts.round_outputs(data)
    if scope == []:
        return  # this attempt stamped nothing; do not record it completed from other rounds
    pool = data['output_variants'] if scope is None else scope
    variants = [item for item in pool if item['status'] != 'on_demand']
    if all(item['status'] in ('completed', 'failed', 'cancelled') for item in variants):
        completed = [item for item in variants if item['status'] == 'completed']
        failed_items = [item for item in variants if item['status'] == 'failed']
        cancelled_items = [item for item in variants if item['status'] == 'cancelled']
        outcome = (
            'completed' if completed and len(completed) == len(variants)
            else 'partial' if completed
            else 'cancelled' if cancelled_items and not failed_items
            else 'failed'
        )
        from backend.core.failure_codes import sentry_codes
        jobs = {job['job_id']: job for job in data.get('jobs', [])}
        # one primary cause via failure_attribution (PM rule), no 'multiple' (it entered the denominator).
        from backend.core.failure_attribution import rank_failures
        failures = []
        for item in variants:
            if item['status'] == 'failed':
                job = jobs.get(item.get('render_job_id'), {})
                code = item.get('error_code') or job.get('error_code')
                upstream = item.get('upstream_error_type') or job.get('upstream_error_type')
                failures.append({'error_code': code if isinstance(code, str) and code in sentry_codes() else 'unexpected',
                                 **({'upstream_error_type': upstream} if isinstance(upstream, str) and upstream else {})})
        if not variants:
            failures.append({'error_code': 'validation'})
        ranked = rank_failures(failures)
        code = ranked[0]['error_code'] if ranked else ('cancelled' if outcome == 'cancelled' else None)
        secondary = {}
        if len(ranked) > 1:
            secondary = {'secondary_error_codes': [f['error_code'] for f in ranked[1:]],
                         'secondary_upstream_error_types': [f.get('upstream_error_type') or '' for f in ranked[1:]],
                         'secondary_failure_stages': ['render'] * (len(ranked) - 1)}
        for key in ('upstream_error_type', 'secondary_error_codes', 'secondary_upstream_error_types', 'secondary_failure_stages'):
            data['generation'].pop(key, None)
        if ranked and ranked[0].get('upstream_error_type'):
            data['generation']['upstream_error_type'] = ranked[0]['upstream_error_type']
        data['generation'].update(secondary)
        if code:
            data['generation']['error_code'] = code
            data['generation']['failure_stage'] = 'render'
        else:
            data['generation'].pop('error_code', None)
            data['generation'].pop('failure_stage', None)
        if not variants:
            data['generation']['error'] = '没有自动生成的成片，可选择备选片段继续生成'
        elif code == s.RESTART_CODE:
            # Killed mid-render (RC156 #13 case 4b, #30): the project index needs a reason, also when some
            # videos were already saved (partial), otherwise the project fails with no reason and no code.
            data['generation']['error'] = s.RESTART_MESSAGE
        elif completed:
            data['generation'].pop('error', None)
        elif not data['generation'].get('error'):
            reasons = [item.get('error') or jobs.get(item.get('render_job_id'), {}).get('error') for item in variants]
            reason = next((text for text in reasons if isinstance(text, str) and text), None)
            if reason:
                data['generation']['error'] = reason
        # failures outside this round (an older round's, not redone) - the results page can say
        # "this re-run succeeded, N still to redo" from this number; no separate tally.
        ids = {id(item) for item in variants}
        outside = sum(1 for item in data['output_variants'] if id(item) not in ids and item.get('status') == 'failed')
        data['generation'].update(status=outcome, completed_variant_count=len(completed), finished_at=s.now(), not_redone_failed_count=outside)
        error = data['generation'].get('error') if outcome == 'failed' else None
        identity = attempt_identity(data.get('analysis'), data['generation'])
        from backend.services.studio.failure_identity import carry_phase
        phase_conn = carry_phase(data.get('analysis'), data['generation'])
        data['generation'].update(identity, **phase_conn)
        screening = carry_screening(data.get('analysis'), data['generation'])
        upstream = data['generation'].get('upstream_error_type')
        data['analysis'] = {**identity, **phase_conn, **screening, 'status': 'completed' if completed else 'failed', 'phase': 'rendering', 'run_id': (data.get('analysis') or {}).get('run_id'), 'outcome': outcome, 'created_at': s.now(), **({'error_code': code, 'failure_stage': 'render'} if code else {}), **({'upstream_error_type': upstream} if upstream else {}), **secondary, **({'error': error} if error else {})}


def settle_attempt(data, kind='finish', previous=None, **kw):
    """The only attempt-terminal writer. A second call does not rewrite a terminal. ``seal`` queues the success-rate event."""
    s = _store()
    from backend.services.studio import attempts
    if kind == 'seal':
        return attempts.note_settled_terminals(data, previous)
    if kw.get('guard') and not kw['guard'](data):
        return False
    generation = data.get('generation') if isinstance(data.get('generation'), dict) else None
    terminal = bool(generation and generation.get('status') in attempts.TERMINAL)
    if kind == 'finish':
        return (not generation or generation.get('status') not in ('completed', 'failed')) and (s.settle_generation(data) or True)
    if kind == 'reject':
        target = next((item for item in data.get('output_variants') or [] if item.get('id') == kw.get('variant_id')), None)
        expected = kw.get('expected')
        if not target or target.get('status') != 'queued' or target.get('render_job_id') or (expected is not None and variant_identity(target) != expected):
            return False
        target.update(status='failed', error=kw.get('error'), error_code=kw.get('error_code'))
        target.pop('render_dispatch_claimed', None)
        target.pop('render_dispatch_instance', None)
        if not terminal:
            s.settle_generation(data)
        return True
    if kind == 'screen':
        analysis = data.get('analysis') if isinstance(data.get('analysis'), dict) else {}
        if analysis.get('status') == 'failed' and (not generation or not generation.get('auto_start') or terminal):
            return False
        data['analysis'] = kw['failure']
        if generation and generation.get('auto_start') and not terminal:
            generation.update(status='failed', error=kw['failure'].get('error'), error_code=kw['failure'].get('error_code'), finished_at=s.now(), **(kw.get('context') or {}))
        return True
    if kind == 'production':
        current = data.get('analysis') if isinstance(data.get('analysis'), dict) else {}
        if current.get('phase') in ('production', 'rendering') and current.get('status') in ('completed', 'failed', 'partial'):
            return False
        data['analysis'] = {**attempt_identity(current, generation), **kw['analysis']}
        if generation and not generation.get('auto_start') and generation.get('status') in ('awaiting_confirmation', 'production', 'screening'):
            analysis_status = kw['analysis'].get('status')
            if analysis_status in ('completed', 'failed', 'partial'):
                generation['status'] = analysis_status
                generation['finished_at'] = s.now()
        return True
    if kind == 'partial':
        if terminal:
            return False
        context = {**(kw.get('context') or {}), **(attempt_identity(data.get('analysis'), generation) if kw.get('identify', True) else {})}
        extra = {**(kw.get('route') or {}), **({} if kw.get('skipped') is None else {'skipped': kw['skipped']}), **({} if not kw.get('failure_stage') else {'failure_stage': kw['failure_stage']})}
        if generation:
            generation.update(status='partial', completed_variant_count=0, error=kw.get('error'), error_code=kw.get('error_code'), finished_at=s.now(), **{**context, **extra})
        screening = carry_screening(data.get('analysis'), generation) if kw.get('carry', True) else {}
        data['analysis'] = {**({} if kw.get('identify', True) else attempt_identity(data.get('analysis'), generation)), 'status': 'completed', 'outcome': 'partial', 'phase': kw.get('phase') or 'production', 'run_id': kw['run_id'] if 'run_id' in kw else (data.get('analysis') or {}).get('run_id'), 'message': kw.get('message') or kw.get('error'), 'error_code': kw.get('error_code'), **({} if kw.get('duration_ms') is None else {'duration_ms': kw['duration_ms']}), **({} if not kw.get('failure_stage') else {'failure_stage': kw['failure_stage']}), **context, **screening}
        return True
    if kind != 'fail' or terminal:
        return False
    context = {**(kw.get('context') or {}), **(attempt_identity(data.get('analysis'), generation) if kw.get('identify', True) else {})}
    extra = {**(kw.get('route') or {}), **({} if kw.get('skipped') is None else {'skipped': kw['skipped']}), **({} if not kw.get('failure_stage') else {'failure_stage': kw['failure_stage']})}
    if generation:
        generation.update(status='failed', error=kw.get('error'), error_code=kw.get('error_code'), finished_at=s.now(), **{**context, **extra})
    screening = carry_screening(data.get('analysis'), generation) if kw.get('carry', True) else {}
    data['analysis'] = {**({} if kw.get('identify', True) else attempt_identity(data.get('analysis'), generation)), 'status': 'failed', 'phase': kw.get('phase') or 'production', 'run_id': kw['run_id'] if 'run_id' in kw else (data.get('analysis') or {}).get('run_id'), 'error': kw.get('error'), 'error_code': kw.get('error_code'), **({} if kw.get('duration_ms') is None else {'duration_ms': kw['duration_ms']}), **({} if not kw.get('failure_stage') else {'failure_stage': kw['failure_stage']}), **context, **screening}
    return True
