"""Content-free worker receipts, render link bindings, and I/O failure patches."""
import uuid
from contextlib import contextmanager

from backend.core.failure_attribution import (
    build_attribution,
    is_failed_terminal,
    write_attribution,
)
from backend.core.file_lock import (
    LOCK_TIMEOUT_CODE,
    LOCK_TIMEOUT_MESSAGE,
    LockTimeout,
)


def _store():
    from backend.services.studio import store

    return store


def _append_receipt(path, receipt):
    # every append, read and clear of _read_failures holds _receipt_mutex.
    s = _store()
    with s._receipt_mutex:
        s._read_failures.setdefault(path, []).append(receipt)


def _receipts(path):
    s = _store()
    with s._receipt_mutex:
        return list(s._read_failures.get(path, []))


def _drop_receipts(path, handled):
    """drop only the receipts this read handled; one appended meanwhile stays."""
    s = _store()
    ids = {id(receipt) for receipt in handled}
    with s._receipt_mutex:
        left = [receipt for receipt in s._read_failures.get(path, []) if id(receipt) not in ids]
        if left:
            s._read_failures[path] = left
        else:
            s._read_failures.pop(path, None)


@contextmanager
def worker_read_scope(project_id, identity):
    """Only accepted workers can leave a content-free read-failure receipt."""
    if identity is None:
        yield
        return
    s = _store()
    path = s.directory(project_id) / 'metadata' / 'studio.json'
    receipt = {'identity': identity, 'pending': {}, 'denied': False}
    token = s._worker.set((path, receipt))
    try:
        try:
            yield
        except PermissionError as error:
            if error is not receipt.get('read_error'):
                raise
        except LockTimeout:
            # the worker could not even write its failure. Leave a receipt WITHOUT the store
            # lock (it is what timed out); the next read fails the job instead of leaving it queued.
            s._append_receipt(path, {'identity': identity, 'pending': {},
                                     'message': LOCK_TIMEOUT_MESSAGE, 'error_code': LOCK_TIMEOUT_CODE})
            raise
    finally:
        s._worker.reset(token)
        if receipt['denied'] or receipt.get('cover_finished_instance'):
            with s.project_lock(project_id):
                receipt.pop('read_error', None)
                s._append_receipt(path, receipt)


def mark_render_finished(project_id, job_id):
    # An accepted render has left its optional cover step. If that terminal
    # write was denied, its own receipt releases the fence when reading recovers.
    s = _store()
    scope = s._worker.get()
    if scope and scope[0] == s.directory(project_id) / 'metadata' / 'studio.json' and scope[1]['identity'] == ('render', job_id):
        scope[1]['cover_finished_instance'] = s.INSTANCE


def _apply_finished_covers(path, data):
    changed = False
    for receipt in _receipts(path):
        identity = receipt['identity']
        instance = receipt.get('cover_finished_instance')
        if identity[0] != 'render' or not instance:
            continue
        job = next((row for row in data['jobs'] if row['job_id'] == identity[1]), None)
        if job and job.get('status') == 'completed' and job.get('instance') == instance and job.get('cover_pending'):
            job['cover_pending'] = False
            changed = True
    return changed


def owned_read_error(error):
    scope = _store()._worker.get()
    return bool(scope and error is scope[1].get('read_error'))


def mark_worker_error_reported():
    scope = _store()._worker.get()
    if scope:
        scope[1]['reported'] = True


def read_error_needs_report(error):
    scope = _store()._worker.get()
    return owned_read_error(error) and not scope[1].get('reported')


def raise_owned_read_error(error):
    scope = _store()._worker.get()
    if scope and error is scope[1].get('read_error'):
        raise error


def analysis_handoff_rejected(project_id, run_id):
    s = _store()
    scope = s._worker.get()
    if scope and scope[0] == s.directory(project_id) / 'metadata' / 'studio.json':
        receipt = scope[1]
        if receipt['identity'] == ('analysis', run_id, 'screening'):
            receipt['identity'] = ('analysis', run_id, 'production')


def variant_identity(variant):
    return tuple(variant.get(key) for key in
                 ('id', 'draft_id', 'draft_revision', 'preparation_run_id', 'render_attempt_id'))


def claim_render(data, expected):
    s = _store()
    variant = next((row for row in data['output_variants'] if row['id'] == expected[0]), None)
    if not variant or variant_identity(variant) != expected or variant.get('status') != 'queued' or variant.get('render_job_id') or variant.get('render_dispatch_claimed'):
        return None
    variant.setdefault('render_attempt_id', uuid.uuid4().hex)
    variant['render_dispatch_claimed'] = True
    variant['render_dispatch_instance'] = s.INSTANCE
    return variant_identity(variant)


def _reflect_render(variant, job):
    s = _store()
    if variant.get('status') not in ('preparing', 'queued', 'running') or job.get('status') not in ('completed', 'failed'):
        return False
    if job['status'] == 'completed' and job.get('cover_pending') and job.get('instance') == s.INSTANCE:
        return False
    variant['status'] = job['status']
    if job['status'] == 'failed':
        variant.update(error=job.get('error', s.IO_FAILURE_MESSAGE), error_code=job.get('error_code', 'unexpected'))
    else:
        variant.pop('error', None)
        variant.pop('error_code', None)
    return True


def bind_render(data, expected, job_id):
    """Bind only this accepted attempt and reflect a worker that finished first."""
    variant = next((row for row in data['output_variants'] if row['id'] == expected[0]), None)
    job = next((row for row in data['jobs'] if row['job_id'] == job_id), None)
    if not variant or not job or variant_identity(variant) != expected:
        return False
    if variant.get('render_job_id') not in (None, job_id):
        return False
    if variant.get('status') not in ('queued', 'running', 'preparing'):
        return False
    changed = variant.get('render_job_id') != job_id
    variant['render_job_id'] = job_id
    variant.pop('render_dispatch_claimed', None)
    variant.pop('render_dispatch_instance', None)
    return _reflect_render(variant, job) or changed


def _apply_saved_render_links(data):
    changed = False
    for job in data['jobs']:
        links = job.get('variant_links', [])
        if not isinstance(links, list):
            continue
        for expected in links:
            if not isinstance(expected, (list, tuple)) or len(expected) != 5:
                continue
            changed = bind_render(data, tuple(expected), job['job_id']) or changed
    return changed


def remember_render_link(project_id, expected, job_id):
    # export has really accepted this job; a later read/bind denial must not lose
    # its link or let an old dispatcher bind over a newer retry.
    s = _store()
    with s.project_lock(project_id):
        path = s.directory(project_id) / 'metadata' / 'studio.json'
        s._pending_links.setdefault(path, {})[expected] = job_id


def has_pending_receipts(project_id):
    s = _store()
    path = s.directory(project_id) / 'metadata' / 'studio.json'
    return bool(_receipts(path) or s._pending_links.get(path) or s._io_failures.get(path))


def _observe_worker_write(path, previous, data):
    scope = _store()._worker.get()
    if not scope or scope[0] != path:
        return
    receipt = scope[1]
    identity = receipt['identity']
    old_ids = {row['id'] for row in previous.get('output_variants', [])}
    for row in data['output_variants']:
        if row.get('status') != 'queued' or row.get('render_job_id'):
            continue
        own_preparation = identity[0] == 'preparation' and row['id'] == identity[1] and row.get('preparation_run_id') == identity[2]
        own_analysis = identity[0] == 'analysis' and (data.get('analysis') or {}).get('run_id') == identity[1]
        if own_preparation or (own_analysis and (row['id'] not in old_ids or row['id'] in receipt['pending'])):
            receipt['pending'][row['id']] = variant_identity(row)


def _apply_read_receipts(path, data, receipts=None):
    s = _store()
    changed = _apply_finished_covers(path, data)
    settle = False
    receipt_failed = False  # a render/preparation receipt failed something
    for expected, job_id in s._pending_links.get(path, {}).items():
        linked = bind_render(data, expected, job_id)
        changed = changed or linked
        settle = settle or linked
    for receipt in (_receipts(path) if receipts is None else receipts):
        identity = receipt['identity']
        kind = identity[0]
        message = receipt.get('message', s.IO_FAILURE_MESSAGE)
        code = receipt.get('error_code', 'unexpected')
        if kind == 'render':
            job = next((row for row in data['jobs'] if row['job_id'] == identity[1]), None)
            if job and job.get('status') in ('queued', 'running'):
                job.update(status='failed', error=message, error_code=code)
                changed = True
            if job:
                for row in data['output_variants']:
                    if row.get('render_job_id') == identity[1] and _reflect_render(row, job):
                        changed = settle = receipt_failed = True
        elif kind == 'cover':
            variant = next((row for row in data['output_variants'] if row['id'] == identity[1]), {})
            cover = variant.get('cover_job') or {}
            if cover.get('job_id') == identity[2] and cover.get('status') in ('queued', 'running'):
                cover.update(status='failed', error=message, error_code=code)
                changed = True
        elif kind == 'analysis':
            analysis = data.get('analysis') or {}
            if analysis.get('run_id') == identity[1] and analysis.get('phase') == identity[2] and analysis.get('status') == 'running':
                # A refused submit never entered the phase: the stage is dispatch (the worker did not start).
                stage = 'dispatch' if receipt.get('rejected') else (identity[2] if identity[2] in ('screening', 'production') else 'other')
                analysis.update(status='failed', error=message, error_code=code)
                # the worker never got to write its failure; a receipt is a LOCAL failure, written
                # as the one snapshot (start identity kept, no upstream status).
                write_attribution(analysis, build_attribution(local=True, start_identity=analysis, failure_stage=stage))
                generation = data.get('generation') or {}
                if generation.get('status') in ('screening', 'production'):
                    generation.update(status='failed', error=message, error_code=code, finished_at=s.now())
                    write_attribution(generation, build_attribution(local=True, start_identity=generation, failure_stage=stage))
                changed = True
        elif kind == 'preparation':
            variant = next((row for row in data['output_variants'] if row['id'] == identity[1]), {})
            if variant.get('preparation_run_id') == identity[2] and variant.get('status') == 'preparing':
                variant.update(status='failed', error=message, error_code=code, needs_prepare=True)
                changed = settle = receipt_failed = True
        for expected in receipt['pending'].values():
            variant = next((row for row in data['output_variants'] if row['id'] == expected[0]), {})
            if variant_identity(variant) == expected and variant.get('status') == 'queued' and not variant.get('render_job_id'):
                variant.update(status='failed', error=message, error_code=code)
                changed = settle = receipt_failed = True
    if settle and data.get('generation'):
        generation = data['generation']
        was_failed = is_failed_terminal(generation)
        s.settle_generation(data)
        if receipt_failed and not was_failed and is_failed_terminal(generation):
            # a render/preparation that could not write its failure is a LOCAL failure of the
            # generation too, written as the one snapshot (start identity kept, no upstream status).
            for record in (generation, data.get('analysis')):  # settle wrote both terminals
                if isinstance(record, dict) and is_failed_terminal(record):
                    write_attribution(record, build_attribution(local=True, start_identity={'failure_stage': 'render', **record}))
    return changed


def remember_submission_rejection(project_id, identity, *, error_code='unexpected'):
    """A persisted reservation exists, but submit explicitly accepted no worker."""
    s = _store()
    with s.project_lock(project_id):
        path = s.directory(project_id) / 'metadata' / 'studio.json'
        kind = identity[0]
        message = {'render': '导出任务未能启动，请重试；已有成片已保留',
                   'preparation': '这条成片任务未能启动，请重试；已有成片已保留',
                   'cover': 'AI 封面任务未能启动，请重试'}.get(kind, '分析或制作任务未能启动，请重试；原素材与已有成片已保留')
        s._append_receipt(path, {'identity': identity, 'pending': {}, 'rejected': True, 'message': message, 'error_code': error_code})


def _changed_active_ids(previous, attempted, key, id_key, active):
    latest = {row[id_key]: row for row in attempted.get(key, []) if row.get(id_key)}
    return {row[id_key] for row in previous.get(key, [])
            if row.get(id_key) in latest and row != latest[row[id_key]]
            and (row.get('status') in active or latest[row[id_key]].get('status') in active)}


def _remember_io_failure(path, previous, attempted):
    s = _store()
    failed_jobs = _changed_active_ids(previous, attempted, 'jobs', 'job_id', {'queued', 'running'})
    failed_variants = _changed_active_ids(previous, attempted, 'output_variants', 'id', {'queued', 'running', 'preparing'})
    latest_variants = {row['id']: row for row in attempted.get('output_variants', []) if row.get('id')}
    failed_covers = set()
    for variant in previous.get('output_variants', []):
        cover = variant.get('cover_job') or {}
        current = latest_variants.get(variant.get('id'), {}).get('cover_job') or {}
        if variant.get('id') and cover.get('status') in ('queued', 'running') and cover != current:
            failed_covers.add((variant['id'], cover.get('job_id')))
    analysis = previous.get('analysis') or {}
    failed_analysis = analysis.get('status') == 'running' and analysis != (attempted.get('analysis') or {})
    if not (failed_jobs or failed_variants or failed_covers or failed_analysis):
        return  # An unaccepted new operation must not create a phantom job.
    patch = s._io_failures.setdefault(path, {'jobs': set(), 'variants': set(), 'covers': set(), 'at': s.now()})
    patch['jobs'].update(failed_jobs)
    patch['variants'].update(failed_variants)
    patch['covers'].update(failed_covers)
    if failed_analysis:
        patch['analysis_run_id'] = analysis.get('run_id')


def _apply_io_failure(path, data):
    s = _store()
    patch = s._io_failures.get(path)
    if not patch:
        return False
    changed = False
    for job in data['jobs']:
        if job['job_id'] in patch['jobs'] and job.get('status') in ('queued', 'running'):
            job.update(status='failed', error=s.IO_FAILURE_MESSAGE, error_code='unexpected')
            changed = True
    settle = False
    for variant in data['output_variants']:
        cover = variant.get('cover_job') or {}
        if (variant.get('id'), cover.get('job_id')) in patch['covers'] and cover.get('status') in ('queued', 'running'):
            cover.update(status='failed', error=s.IO_FAILURE_MESSAGE, error_code='unexpected')
            changed = True
        linked_job = next((job for job in data['jobs'] if job['job_id'] == variant.get('render_job_id') and (job['job_id'] in patch['jobs'] or variant.get('id') in patch['variants'])), None)
        if linked_job and _reflect_render(variant, linked_job):
            changed = settle = True
        if (variant.get('id') in patch['variants'] or variant.get('render_job_id') in patch['jobs']) and variant.get('status') in ('queued', 'running', 'preparing'):
            preparing = variant.get('status') == 'preparing'
            variant.update(status='failed', error=s.IO_FAILURE_MESSAGE, error_code='unexpected')
            if preparing:
                variant['needs_prepare'] = True
            changed = settle = True
    if settle and data.get('generation'):
        s.settle_generation(data)
        if data['generation']['status'] in ('completed', 'partial', 'failed'):
            data['generation']['finished_at'] = patch['at']
            data['analysis']['created_at'] = patch['at']
            if data['analysis']['status'] == 'failed':
                data['analysis']['error'] = s.IO_FAILURE_MESSAGE
    analysis = data.get('analysis') or {}
    if 'analysis_run_id' in patch and analysis.get('status') == 'running' and analysis.get('run_id') == patch['analysis_run_id']:
        stage = analysis.get('phase') if analysis.get('phase') in ('screening', 'production') else 'render' if analysis.get('phase') == 'rendering' else 'other'
        analysis.update(status='failed', error=s.IO_FAILURE_MESSAGE, error_code='unexpected', failure_stage=stage)
        generation = data.get('generation') or {}
        if generation.get('status') in ('screening', 'production', 'rendering'):
            generation.update(status='failed', error=s.IO_FAILURE_MESSAGE, error_code='unexpected', finished_at=patch['at'], failure_stage=stage)
        changed = True
    return changed
