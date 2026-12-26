"""Close Studio runs that a previous process left unfinished (RC156 Win QA #13).

Studio workers run in this process's thread pools. When the app is killed during
screening, the content (LLM) pipeline or a render, nothing ever finishes that run:
the generation stayed in production and the project index showed processing (or
completed, before #8) with no reason. At startup every such project is read with
recovery, which persists a failed terminal with the catalog sentence for
service_restarted, and the project index is synced so the home card shows
failed and a way back in.
"""
import json
import logging
import os
import re
import threading

logger = logging.getLogger(__name__)

MAX_AUTO_RESUME_ATTEMPTS = 1
MAX_AUTO_RESUME_PROJECTS = 2
# Intentional user quits are never auto-resumed; app updates ARE auto-resumed cleanly.
_AUTO_RESUME_SKIP_REASONS = frozenset({'user_quit'})
NON_CRASH_RESTART_REASONS = frozenset({'user_quit', 'update'})
_KEY_SAFE_RE = re.compile(r'[^A-Za-z0-9_.:-]+')


def is_non_crash_restart(reason: str | None) -> bool:
    """True when a restart was triggered by an explicit user quit or app update rather than a crash."""
    return str(reason or '').strip().lower() in NON_CRASH_RESTART_REASONS


def reconcile_interrupted_projects(session_factory=None) -> list[str]:
    from backend.models.project import Project, ProjectStatus
    from backend.services.studio import store
    from backend.services.studio.project_completion import sync_project_completion
    if session_factory is None:
        from backend.core.database import SessionLocal as session_factory
    recovered = []
    crash_instances: dict[str, dict] = {}
    with session_factory() as db:
        rows = [(str(row.id), row.status) for row in db.query(Project).all() if (row.processing_config or {}).get('smart_import')]
    for project_id, status in rows:
        try:
            path = store.directory(project_id) / 'metadata' / 'studio.json'
            if not path.is_file():
                continue
            data = json.loads(path.read_text(encoding='utf-8'))
            if not isinstance(data, dict) or not store.interrupted_run(data):
                continue
            # Capture the dead instance id before recover() drops it from analysis.
            prior_analysis = data.get('analysis') if isinstance(data.get('analysis'), dict) else {}
            dead_instance = prior_analysis.get('instance')
            data = store.recover(project_id, defer_auto_resume_terminal=True)  # explicit repair: persists the failed terminal
            generation = data.get('generation') or {}
            if generation.get('auto_start'):
                sync_project_completion(project_id)
            elif status == ProjectStatus.PROCESSING and (data.get('analysis') or {}).get('status') == 'failed':
                _fail_manual(session_factory, project_id, data['analysis'])
            recovered.append(project_id)
            # N4: manual / stale-analysis recoveries may stamp restart_reason on analysis only.
            # store.recover also reports; capture_crash_recovery dedupes per instance.
            analysis_out = data.get('analysis') if isinstance(data.get('analysis'), dict) else {}
            reason = generation.get('restart_reason') or analysis_out.get('restart_reason')
            if reason == 'crash' and isinstance(dead_instance, str) and len(dead_instance) == 32:
                crash_instances.setdefault(dead_instance, {
                    'restart_reason': 'crash',
                    'shutdown_kind': generation.get('shutdown_kind') or analysis_out.get('shutdown_kind'),
                    'crash_exit': generation.get('crash_exit') or analysis_out.get('crash_exit') or 'unknown',
                    'crash_stage': generation.get('crash_stage') or analysis_out.get('crash_stage') or 'unknown',
                    'crash_uptime_bucket': generation.get('crash_uptime_bucket') or analysis_out.get('crash_uptime_bucket') or 'unknown',
                    'crash_rss_bucket': generation.get('crash_rss_bucket') or analysis_out.get('crash_rss_bucket') or 'unknown',
                    'crash_disk_bucket': generation.get('crash_disk_bucket') or analysis_out.get('crash_disk_bucket') or 'unknown',
                    'crash_has_fault': bool(generation.get('crash_has_fault') if 'crash_has_fault' in generation else analysis_out.get('crash_has_fault')),
                })
        except Exception as error:  # noqa: BLE001 - one bad project must not block startup
            logger.warning('Studio restart recovery skipped a project: %s', type(error).__name__)
    if recovered:
        logger.info('Studio restart recovery closed %d interrupted run(s): %s', len(recovered), ', '.join(recovered))
    if crash_instances:
        try:
            from backend.core.sentry_setup import capture_crash_recovery
            for instance, fields in crash_instances.items():
                capture_crash_recovery(instance, fields)
        except Exception:  # noqa: BLE001 - monitoring must not block startup
            logger.warning('Studio crash recovery sentry report failed')
    # /#202: bound the shutdown-record dir once per start, after recovery released what it
    # could, in the background (never on the quit path, never blocking startup).
    from backend.services.studio.shutdown_marker import prune_in_background
    prune_in_background()
    return recovered


def _fail_manual(session_factory, project_id, analysis):
    from backend.models.project import Project, ProjectStatus
    with session_factory() as db:
        project = db.get(Project, project_id)
        if project is None or project.status != ProjectStatus.PROCESSING:
            return
        project.status = ProjectStatus.FAILED
        project.project_metadata = {**(project.project_metadata or {}), 'last_error': analysis.get('error'),
                                    'last_error_code': analysis.get('error_code')}
        db.commit()


def _auto_resume_key(token: str, attempt_no: int) -> str:
    safe = _KEY_SAFE_RE.sub('-', str(token or 'run')).strip('-') or 'run'
    return f'auto-resume-{safe[:72]}-{attempt_no}'[:100]


def _rollback_auto_resume(project_id: str, flow_key: str, prior_record: dict | None) -> None:
    """Decrement a pre-reserved auto_resume count when dispatch fails or accepts no work."""
    from backend.services.studio import store

    def _undo(data):
        existing = data.get('auto_resume') if isinstance(data.get('auto_resume'), dict) else None
        if not existing or existing.get('flow_id') != flow_key:
            return False
        new_count = int(existing.get('count') or 0) - 1
        if new_count <= 0:
            if prior_record is not None and prior_record.get('flow_id') != flow_key:
                data['auto_resume'] = dict(prior_record)
            else:
                data.pop('auto_resume', None)
        else:
            data['auto_resume'] = {**existing, 'count': new_count}
        return True

    try:
        store.change(project_id, _undo)
    except Exception:  # noqa: BLE001 - rollback failure must not obscure dispatch error
        logger.warning('Studio auto-resume rollback failed for %s', project_id)


def _align_auto_resume_flow(project_id: str, flow_key: str, idempotency_key: str) -> None:
    """Align persisted auto_resume.flow_id with the created attempt receipt when a fresh flow was opened."""
    from backend.services.studio import attempts, store

    try:
        current_state = store.read(project_id)
        receipt = attempts.by_key(current_state, idempotency_key) or attempts.current(current_state)
        resolved_flow = receipt.get('flow_id') if isinstance(receipt, dict) else None
        if not resolved_flow or resolved_flow == flow_key:
            return

        def _sync(data):
            existing = data.get('auto_resume') if isinstance(data.get('auto_resume'), dict) else None
            if existing and existing.get('flow_id') == flow_key:
                data['auto_resume'] = {**existing, 'flow_id': resolved_flow}

        store.change(project_id, _sync)
    except Exception:  # noqa: BLE001 - best-effort flow alignment after dispatch
        logger.warning('Studio auto-resume flow alignment skipped for %s', project_id)


def auto_resume_interrupted_projects(
    project_ids: list[str],
    *,
    session_factory=None,
    max_projects: int = MAX_AUTO_RESUME_PROJECTS,
) -> list[str]:
    """Safely auto-resume at most ``MAX_AUTO_RESUME_ATTEMPTS`` time(s) after an unexpected restart.

    Guardrails:
    - Never resumes explicit user quits (``restart_reason == 'user_quit'``).
    - Never resumes manual-confirmation projects (``auto_start`` must be True).
    - Never auto-re-downloads remote URLs (local source must already exist on disk).
    - Persists a flow-scoped ``auto_resume`` counter before dispatch so a deterministic
      crash can never trigger an infinite restart loop.
    - Prefers zero-LLM-cost ``retry_failed_variants`` when interrupted during rendering;
      otherwise re-queues with ``fresh=False`` so saved SRT / LLM checkpoints are reused.
    """
    if not project_ids or max_projects <= 0 or os.getenv('AUTOCLIP_DISABLE_AUTO_RESUME') == '1':
        if project_ids:
            _flush_unresumed_terminals(project_ids)
        return []
    from backend.models.project import Project
    from backend.services.studio import attempts, jobs, preflight, readiness, store
    from backend.services.studio.models import ImportOptions
    from backend.services.studio.project_completion import sync_project_completion

    if session_factory is None:
        from backend.core.database import SessionLocal as session_factory

    configs: dict[str, dict] = {}
    with session_factory() as db:
        for row in db.query(Project).filter(Project.id.in_(list(project_ids))).all():
            cfg = row.processing_config or {}
            if isinstance(cfg, dict) and isinstance(cfg.get('smart_import'), dict):
                # A durable queue item has its own single-lane coordinator. Letting
                # this bounded startup pass dispatch it as well can run two projects
                # from the same queue at once.
                if isinstance(cfg.get('batch_import_queue'), dict):
                    continue
                configs[str(row.id)] = cfg

    candidates: list[tuple[str, str, dict, dict]] = []
    for project_id in project_ids:
        cfg = configs.get(project_id)
        if not cfg:
            continue
        try:
            state = store.read(project_id)
        except Exception:  # noqa: BLE001
            continue
        generation = state.get('generation') if isinstance(state.get('generation'), dict) else {}
        analysis = state.get('analysis') if isinstance(state.get('analysis'), dict) else {}
        if analysis.get('status') == 'running':
            continue
        if not generation.get('auto_start'):
            continue
        if generation.get('error_code') != store.RESTART_CODE:
            continue
        if generation.get('restart_reason') in _AUTO_RESUME_SKIP_REASONS:
            continue
        if generation.get('crash_exit') == 'watchdog_timeout':
            continue
        recency = str(
            generation.get('started_at')
            or generation.get('created_at')
            or generation.get('finished_at')
            or ''
        )
        candidates.append((recency, project_id, cfg, state))

    candidates.sort(key=lambda item: item[0], reverse=True)
    resumed: list[str] = []

    for _finished_at, project_id, cfg, state in candidates:
        if len(resumed) >= max_projects:
            break
        try:
            generation = state.get('generation') if isinstance(state.get('generation'), dict) else {}
            analysis = state.get('analysis') if isinstance(state.get('analysis'), dict) else {}
            parent = next(
                (a for a in reversed(attempts.receipts(state)) if a.get('state') in attempts.RETRYABLE_PARENT),
                None,
            )
            parent_id = parent.get('attempt_id') if isinstance(parent, dict) else None
            flow_key = (
                (parent.get('flow_id') if isinstance(parent, dict) else None)
                or analysis.get('run_id')
                or project_id
            )
            prior = state.get('auto_resume') if isinstance(state.get('auto_resume'), dict) else {}
            prior_count = int(prior.get('count') or 0) if prior.get('flow_id') == flow_key else 0
            if prior_count >= MAX_AUTO_RESUME_ATTEMPTS:
                continue
            try:
                video = jobs.source(project_id)
            except FileNotFoundError:
                continue

            next_count = prior_count + 1
            idempotency_key = _auto_resume_key(parent_id or flow_key, next_count)

            def _reserve_auto_resume(data, *, _flow=flow_key):
                existing = data.get('auto_resume') if isinstance(data.get('auto_resume'), dict) else None
                prior_record = dict(existing) if existing is not None else None
                current_count = (
                    int(existing.get('count') or 0)
                    if existing and existing.get('flow_id') == _flow
                    else 0
                )
                if current_count >= MAX_AUTO_RESUME_ATTEMPTS:
                    return None
                data['auto_resume'] = {
                    'flow_id': _flow,
                    'count': current_count + 1,
                    'auto_resumed': True,
                    'last_at': store.now(),
                }
                return (prior_record, current_count + 1)

            if jobs.resumable_failed_variants(state):
                reserved = store.change(project_id, _reserve_auto_resume)
                if reserved is None:
                    continue
                prior_record, _reserved_count = reserved
                retry = {
                    'parent_attempt_id': parent_id,
                    'key': idempotency_key,
                    'fresh': False,
                    'scope': 'failed_variants',
                    'auto_resumed': True,
                }
                try:
                    dispatched = jobs.retry_failed_variants(project_id, retry=retry)
                except Exception:
                    _rollback_auto_resume(project_id, flow_key, prior_record)
                    raise
                if dispatched is None:
                    _rollback_auto_resume(project_id, flow_key, prior_record)
                    continue
                _align_auto_resume_flow(project_id, flow_key, idempotency_key)
                sync_project_completion(project_id)
                resumed.append(project_id)
                continue

            has_saved_drafts = bool(state.get('drafts')) or bool(
                (store.directory(project_id) / 'metadata' / 'production_checkpoint.json').is_file()
            )
            resumable_phases = (
                'production', 'screening', 'subtitle', 'analyze',
                'render', 'preparing', 'packaging', 'ready',
            )
            if analysis.get('phase') in resumable_phases or has_saved_drafts:
                prefs = ImportOptions.model_validate(cfg['smart_import'])
                if not has_saved_drafts:
                    readiness.ensure_analysis_usable()
                from backend.services.studio import source_resolver

                subtitle = source_resolver.resolve_subtitle(project_id, video)
                preflight.check(
                    preflight.ResolvedInputs(video, subtitle, entry='studio', goal=prefs.goal)
                )
                reserved = store.change(project_id, _reserve_auto_resume)
                if reserved is None:
                    continue
                prior_record, _reserved_count = reserved
                retry = {
                    'parent_attempt_id': parent_id,
                    'key': idempotency_key,
                    'fresh': False,
                    'scope': 'project',
                    'has_saved_drafts': has_saved_drafts,
                    'auto_resumed': True,
                }
                try:
                    dispatched = jobs.inspect_project(
                        project_id,
                        prefs,
                        url=None,
                        browser=cfg.get('creative_browser'),
                        retry=retry,
                    )
                except Exception:
                    _rollback_auto_resume(project_id, flow_key, prior_record)
                    raise
                if dispatched is None:
                    _rollback_auto_resume(project_id, flow_key, prior_record)
                    continue
                _align_auto_resume_flow(project_id, flow_key, idempotency_key)
                resumed.append(project_id)
        except Exception as error:  # noqa: BLE001 - auto-resume must never block startup
            logger.warning('Studio auto-resume skipped %s: %s', project_id, type(error).__name__)

    unresumed = [pid for pid in project_ids if pid not in resumed]
    if unresumed:
        _flush_unresumed_terminals(unresumed)
    if resumed:
        logger.info(
            'Studio auto-resume requeued %d interrupted project(s) (auto_resumed=true): %s',
            len(resumed),
            ', '.join(resumed),
        )
    return resumed


def _flush_unresumed_terminals(project_ids: list[str]) -> None:
    """Emit deferred seq=1 service_restarted terminals for projects that were not auto-resumed."""
    from backend.services.studio import attempts, store, terminal_outbox

    for pid in project_ids:
        try:
            events_to_send: list[dict] = []

            def _collect(data, _out=events_to_send):
                _out.extend(attempts.flush_deferred_auto_resume_terminals(data))

            store.change(pid, _collect)
            if events_to_send:
                terminal_outbox.record_events(events_to_send)
        except Exception:  # noqa: BLE001 - best-effort telemetry flush
            logger.debug('Deferred auto-resume terminal flush skipped for %s', pid)


def auto_resume_in_background(
    project_ids: list[str],
    *,
    session_factory=None,
    max_projects: int = MAX_AUTO_RESUME_PROJECTS,
) -> threading.Thread | None:
    """Run ``auto_resume_interrupted_projects`` off the startup path so ``/health`` stays instant."""
    if not project_ids or max_projects <= 0 or os.getenv('AUTOCLIP_DISABLE_AUTO_RESUME') == '1':
        return None

    def _run():
        try:
            auto_resume_interrupted_projects(
                list(project_ids),
                session_factory=session_factory,
                max_projects=max_projects,
            )
        except Exception:  # noqa: BLE001 - auto-resume must never crash background thread
            logger.exception('Studio auto-resume background pass failed')

    thread = threading.Thread(target=_run, name='studio-auto-resume', daemon=True)
    thread.start()
    return thread
