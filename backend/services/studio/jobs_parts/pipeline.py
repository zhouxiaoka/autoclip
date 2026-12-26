"""Studio project inspection, replay preparation, plan confirmation, and production orchestration."""

import logging
import uuid
from copy import deepcopy

from backend.core import llm_usage, project_cancellation
from backend.core.failure_codes import UserFacingError, user_visible_error
from backend.core.sentry_setup import studio_error_code, studio_failure_context
from backend.pipeline.failures import (
    AttributedPipelineFailure as ContentPipelineFailure,
)
from backend.services.studio import attempts
from backend.services.studio.features import resolve_features
from backend.services.studio.intelligence import VisionRequestError
from backend.services.studio.jobs_parts._facade import jobs_facade
from backend.services.studio.jobs_parts.state import _tracked
from backend.services.studio.models import Draft, Preferences, Scene

logger = logging.getLogger("backend.services.studio.jobs")


def inspect_project(project_id, options, url=None, browser=None, *, producer=None, features=None, retry=None):
    """Only ingest and screen. Expensive production requires an explicit confirmation.

    ``retry`` ({'parent_attempt_id', 'key'}) is set only by the retry command (``retry_analysis``)."""
    _j = jobs_facade()
    from backend.services.studio import readiness
    if not (isinstance(retry, dict) and retry.get('has_saved_drafts')):
        readiness.ensure_analysis_usable()
    # Reserve and dispatch together so another request cannot observe an
    # accepted task before submission succeeds. Preserve existing exports/plan.
    with _j.store.lock:
        previous = _j.store.recover(project_id)
        parent = None
        if retry is not None:
            again = attempts.by_key(previous, retry.get('key'))
            if again:  # the same click again: same receipt, nothing dispatched twice
                return again.get('run_id')
            # Raw attempt-lineage retries without a UI scope must preserve strict serial
            # open-attempt rejection (`RetryRejected`) before inspecting running state.
            if not retry.get('scope') and not retry.get('fresh'):
                parent = _j._retry_parent(previous, retry.get('parent_attempt_id'))
        if (previous.get('analysis') or {}).get('status') == 'running':
            if retry is not None:
                if not retry.get('fresh'):
                    # Idempotent retry while active: return the running run_id (HTTP 200, never 422).
                    existing_run_id = (previous.get('analysis') or {}).get('run_id')
                    if existing_run_id:
                        return existing_run_id
                # Explicit fresh retry supersedes the active run cleanly instead of raising 422/409.
                _j.cancel_project(project_id)
                previous = _j.store.recover(project_id)
            else:
                raise UserFacingError('当前任务正在运行，请稍后再试')
        if retry and retry.get('scope') == 'project':
            analysis = previous.get('analysis') or {}
            generation = previous.get('generation') or {}
            plan = previous.get('plan') or {}
            active_gen = (
                analysis.get('status') != 'failed'
                and generation.get('status') in ('screening', 'production', 'rendering', 'running', 'queued')
            )
            if active_gen:
                if not retry.get('fresh'):
                    existing_run_id = analysis.get('run_id') or generation.get('run_id')
                    if existing_run_id:
                        return existing_run_id
                _j.cancel_project(project_id)
                previous = _j.store.recover(project_id)
                analysis = previous.get('analysis') or {}
                generation = previous.get('generation') or {}
                plan = previous.get('plan') or {}
            elif (
                not retry.get('fresh')
                and (analysis or generation)
                and analysis.get('status') != 'failed'
                and generation.get('status') not in ('failed', 'partial')
            ):
                raise _j.store.ConflictError('只有失败或部分完成的制作可以重试')
            if parent is None:
                parent = _j._retry_parent(previous, retry.get('parent_attempt_id'))
            if (not options.auto_start and not generation.get('auto_start')
                    and analysis.get('phase') == 'production' and plan.get('confirmed_at')
                    and plan.get('selected_goals') and plan.get('confirmed_preferences')
                    and plan.get('confirmed_analysis') in ('subtitle', 'visual')):
                restore_source = (url, browser, options) if url else None
                if not restore_source:
                    _j._check_production_route(project_id, plan['confirmed_analysis'], plan['selected_goals'])
                return _j._dispatch_confirmed_plan(project_id, deepcopy(previous), previous, retry, parent, restore_source)
        elif retry is not None and parent is None:
            parent = _j._retry_parent(previous, retry.get('parent_attempt_id'))
        state = deepcopy(previous)
        state.setdefault('schema_version', 2)
        from backend.services.output_captions import (
            load_settings as load_output_captions,
        )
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
            **({'landscape_template': options.landscape_template} if getattr(options, 'landscape_template', None) else {}),
            **({'recommended_template': options.recommended_template} if getattr(options, 'recommended_template', None) else {}),
            **({'accepted_recommendation': options.html_template == options.recommended_template} if getattr(options, 'recommended_template', None) and getattr(options, 'html_template', None) else {}),
            **({'max_clips': int(options.max_clips)} if getattr(options, 'max_clips', None) is not None else {}),
            **style,
            'features': resolve_features(features),
            **({'producer': producer} if producer else {}),
            'status': 'screening',
            'created_at': _j.store.now(),
        }
        state.setdefault('output_variants', [])
        if getattr(options, 'replay_source', None) == 'obs':
            state['material_origin'] = 'obs'
        from backend.services.studio.failure_identity import (
            SCREENING_KEY,
            carry_phase,
            frozen,
            phase_identity,
        )
        screening = phase_identity('screening')
        preparing_media = bool(url or getattr(options, 'replay_source', None) in ('twitch_archive', 'obs'))
        state['analysis'] = {**screening, **({SCREENING_KEY: frozen(screening)} if screening else {}), 'status':'running', 'phase':'screening', 'run_id':uuid.uuid4().hex, 'message':'准备素材' if preparing_media else '快速判断适合的制作类型', 'instance':_j.store.INSTANCE, 'created_at':_j.store.now(), **({'fresh': True} if (retry or {}).get('fresh') else {})}
        state['generation'].update(_j.store.attempt_identity(state['analysis']), **carry_phase(state['analysis']), **({SCREENING_KEY: frozen(screening)} if screening else {}))
        # #419: automatic output is one generation attempt from this run; a manual retry opens the production
        # attempt now (bound at confirmation) so its retry_of survives the screening step.
        if options.auto_start or retry is not None:
            receipt = attempts.open_attempt(
                state, 'generation' if options.auto_start else 'production', trigger='retry' if retry is not None else 'initial',
                parent=parent if retry is not None else None, run_id=state['analysis']['run_id'] if options.auto_start else None,
                key=(retry or {}).get('key'), now=_j.store.now())
            if options.auto_start:
                state['generation']['attempt_id'] = receipt['attempt_id']
                if (retry or {}).get('fresh'):
                    try:
                        from backend.core.path_utils import get_project_directory
                        from backend.services.studio import pipeline_resume
                        root = get_project_directory(project_id)
                        video = None
                        try:
                            video = _j.source(project_id)
                        except Exception as exc:
                            logger.debug('pipeline cache clear source lookup skipped (%s)', type(exc).__name__)
                            video = None
                        pipeline_resume.clear_pipeline_cache(root / 'metadata', raw_dir=root / 'raw')
                        from backend.services.studio import production_checkpoint
                        production_checkpoint.clear_production_checkpoint(project_id)
                    except Exception as exc:  # noqa: BLE001
                        logger.debug('pipeline cache/checkpoint clear skipped (%s)', type(exc).__name__)
        _j.store.write(project_id, state)
        try:
            from backend.core.llm_telemetry import emit_asr_readiness_checked
            emit_asr_readiness_checked(has_subtitle=_j._project_has_subtitle(project_id))
        except Exception:
            logger.debug('asr_readiness_checked was skipped', exc_info=True)
        if options.auto_start:
            _j._prepare_speaker_framing(options.platforms)
        try:
            _j.executor.submit(_j._inspect, project_id, options, url, browser, _io_receipt=('analysis', state['analysis']['run_id'], 'screening'))
        except Exception as error:
            _j.store.remember_submission_rejection(project_id, ('analysis', state['analysis']['run_id'], 'screening'), error_code=studio_error_code(error))
            logger.warning('Studio screening dispatch failed: %s', type(error).__name__)
            _j.capture_studio_exception(error, 'dispatch')
            message = '导入任务未能启动，请重试；原素材与已有成片已保留'
            if not previous.get('analysis'):
                previous['analysis'] = {'status':'failed', 'phase':'screening', 'error':message}
            # This unaccepted reservation must not enter terminal history before rollback.
            _j.store.write(project_id, previous, restore=True)  # rollback is not a transition
            raise UserFacingError(message) from None

        return state['analysis']['run_id']


def _pending_twitch_replay(project_id):
    """Return pending Twitch replay download config when raw media has not landed yet."""
    _j = jobs_facade()
    try:
        _j.source(project_id)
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
    _j = jobs_facade()
    from backend.core import project_cancellation
    from backend.core.database import SessionLocal
    from backend.models.project import Project
    from backend.services import twitch_replay_media
    from backend.utils.thumbnail_generator import generate_project_thumbnail

    folder = _j.store.directory(project_id) / 'raw'
    folder.mkdir(parents=True, exist_ok=True)
    progress = _j.download_progress_hook(project_id)
    _j.store.change(project_id, lambda data: data['analysis'].update(message='正在下载 Twitch 回放'))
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
    _j._classify_landed_source(video, import_options)
    with SessionLocal() as db:
        p = db.query(Project).filter(Project.id == project_id).first()
        if not p:
            raise FileNotFoundError('项目已删除')
        try:
            thumbnail = generate_project_thumbnail(project_id, video)
        except Exception:
            logger.warning('Project thumbnail generation failed', exc_info=True)
            thumbnail = None
        p.video_path = str(video)
        p.thumbnail = thumbnail
        db.commit()


def _pending_obs_replay(project_id):
    """Return pending manual OBS replay config when raw media has not been staged yet."""
    _j = jobs_facade()
    try:
        _j.source(project_id)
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
    _j = jobs_facade()
    from backend.core import project_cancellation
    from backend.services.obs import worker as obs_worker

    _j.store.change(project_id, lambda data: data['analysis'].update(message='正在准备 OBS 录像'))
    obs_worker.prepare_manual_recording(
        project_id,
        obs_replay,
        checkpoint=lambda: project_cancellation.checkpoint(project_id),
    )


@_tracked('screening')
def _inspect(project_id, options, url, browser):
    _j = jobs_facade()
    started = _j.monotonic()
    try:
        from backend.core.desktop_env_guard import check_heavy_job_disk_space
        from backend.services.studio.planning import recommend
        _j.mark_project(project_id, 'processing', awaiting_confirmation=False)
        project_dir = _j.store.directory(project_id)
        source_size_bytes: int | None = None
        if not url:
            try:
                src_path = _j.source(project_id)
                if src_path.is_file():
                    source_size_bytes = src_path.stat().st_size
            except Exception:
                source_size_bytes = None
        if source_size_bytes is not None:
            check_heavy_job_disk_space((project_dir,), source_size_bytes=source_size_bytes)
        else:
            check_heavy_job_disk_space((project_dir,))
        if url:
            with llm_usage.timed('download'):
                _j.download(project_id, url, browser, options)
        elif (twitch_replay := _j._pending_twitch_replay(project_id)):
            with llm_usage.timed('download'):
                _j._download_twitch_replay(project_id, twitch_replay, options)
        elif (obs_replay := _j._pending_obs_replay(project_id)):
            with llm_usage.timed('download'):
                _j._prepare_obs_replay(project_id, obs_replay)
        _j.store.change(project_id, lambda data:(data['analysis'].pop('percent', None), data['analysis'].update(message='快速判断适合的制作类型')))
        from backend.services.studio import source_resolver

        video = _j.source(project_id)
        subtitle = source_resolver.resolve_subtitle(project_id, video)
        plan = recommend(video, options, srt_path=subtitle)
        try:
            _j.ensure_project_thumbnail(project_id)
        except Exception:
            logger.warning('ensure_project_thumbnail failed', exc_info=True)
        plan['id'] = uuid.uuid4().hex
        if options.auto_start:
            from backend.services.studio.failure_identity import (
                SCREENING_KEY,
                phase_identity,
                screening_identity,
            )
            production_identity = phase_identity('production', plan)
            def start_automatic(data):
                run_id = (data.get('analysis') or {}).get('run_id')  # observers match the run across phases
                screening = screening_identity(data.get('analysis'))
                data.update(plan=plan, analysis={**production_identity, **({SCREENING_KEY: screening} if screening else {}), 'status': 'running', 'phase': 'production', 'run_id': run_id, 'message': _j.PRODUCTION_MESSAGE, 'instance': _j.store.INSTANCE, 'created_at': _j.store.now()})
                receipt = attempts.current(data)
                if receipt and receipt.get('attempt_id') == (data.get('generation') or {}).get('attempt_id'):
                    attempts.bind_plan(receipt, plan)  # this attempt's own plan
                from backend.services.studio.failure_identity import carry_phase
                data['generation'].update(status='production', started_at=_j.store.now(), **_j._generation_route(plan), **_j.store.attempt_identity(data.get('analysis')), **carry_phase(data.get('analysis')))
                return run_id
            run_id = _j.store.change(project_id, start_automatic)
            _j.mark_project(project_id, 'processing', creative=plan['preferences'], awaiting_confirmation=False, import_staging=False)
            attempt_id = (_j.store.read(project_id).get('generation') or {}).get('attempt_id')
            _j._submit_production(project_id, run_id, plan, attempt_id=attempt_id)
            return
        def awaiting_confirmation(data):
            from backend.services.studio.failure_identity import (
                SCREENING_KEY,
                screening_identity,
            )
            screening = screening_identity(data.get('analysis'))
            layouts = _j._remake_layouts(data)
            if layouts:
                plan['remake_layouts'] = layouts
            data.update(plan=plan, analysis={**screening, **({SCREENING_KEY: screening} if screening else {}), 'status':'awaiting_confirmation', 'created_at':_j.store.now(), 'duration_ms':round((_j.monotonic() - started) * 1000)})
            if data.get('generation'):
                data['generation']['status'] = 'awaiting_confirmation'
        _j.store.change(project_id, awaiting_confirmation)
        _j.mark_project(project_id, 'pending', creative=plan['preferences'], awaiting_confirmation=True)
    except project_cancellation.JobStopped:
        return
    except Exception as error:
        _j.store.raise_owned_read_error(error)
        logger.warning('Studio screening failed: %s', type(error).__name__)
        _j.capture_studio_exception(error, 'screening')
        text = user_visible_error(error)
        failure = {'status':'failed','phase':'screening','error':text, 'error_code':studio_error_code(error), 'duration_ms':round((_j.monotonic() - started) * 1000)}
        if getattr(error, 'probe_detail', None):
            failure['probe_detail'] = error.probe_detail
        context = studio_failure_context(error, 'screening')
        try:
            def fail_screening(data):
                from backend.services.studio.failure_identity import (
                    SCREENING_KEY,
                    screening_identity,
                )
                screening = screening_identity(data.get('analysis'))
                context.update(screening)
                failure.update(context)
                if screening:
                    failure[SCREENING_KEY] = screening
                return _j.store.settle_attempt(data, kind='screen', failure=failure, context=context)
            _j.store.change(project_id, fail_screening)
            _j.mark_project(project_id, 'failed')
        except FileNotFoundError:
            pass


def _check_production_route(project_id, route, goals):
    _j = jobs_facade()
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
        from backend.services.studio import source_resolver

        video = _j.source(project_id)
        subtitle = source_resolver.resolve_subtitle(project_id, video)
        preflight.check(preflight.ResolvedInputs(video, subtitle, entry='studio', route='subtitle'))


def confirm_project(project_id, body):
    _j = jobs_facade()
    from backend.services.studio import readiness
    readiness.ensure_analysis_usable()
    with _j.store.lock:
        state = _j.store.recover(project_id)
        plan = state.get('plan') or {}
        if plan.get('id') != body.plan_id or (state.get('analysis') or {}).get('status') != 'awaiting_confirmation':
            raise _j.store.ConflictError('方案已变化或任务已开始，请刷新后确认')
        route = body.analysis_mode or plan.get('recommended_analysis', 'subtitle')
    # Run external preflight / ffprobe checks outside the global store lock so other projects stay responsive.
    _j._check_production_route(project_id, route, body.goals)
    with _j.store.lock:
        state = _j.store.recover(project_id)
        plan = state.get('plan') or {}
        if plan.get('id') != body.plan_id or (state.get('analysis') or {}).get('status') != 'awaiting_confirmation':
            raise _j.store.ConflictError('方案已变化或任务已开始，请刷新后确认')
        route = body.analysis_mode or plan.get('recommended_analysis', 'subtitle')
        previous = deepcopy(state)
        plan['confirmed_analysis'] = route
        plan['selected_goals'] = body.goals
        plan['confirmed_at'] = _j.store.now()
        # A confirmation override is persisted separately from the AI recommendation.
        confirm_pref_updates = body.model_dump(
            exclude={'plan_id', 'goals', 'analysis_mode', 'target_languages', 'ui_locale'},
            exclude_none=True,
        )
        overrides = plan.setdefault('overrides', {})
        target_languages = getattr(body, 'target_languages', None)
        if target_languages:
            overrides['target_languages'] = list(target_languages)
        ui_locale = getattr(body, 'ui_locale', None)
        if ui_locale:
            overrides['ui_locale'] = ui_locale
        base_prefs = {k: v for k, v in (plan.get('preferences') or {}).items() if k in Preferences.model_fields}
        plan['confirmed_preferences'] = {**base_prefs, 'goal': body.goals[0], **confirm_pref_updates}
        # Null explicitly restores automatic matching; omitted fields retain
        # import overrides for older clients. Match each output independently.
        aspect = body.aspect if 'aspect' in body.model_fields_set else plan.get('overrides', {}).get('aspect')
        plan['goal_preferences'] = {
            goal: {**plan['confirmed_preferences'], 'goal':goal,
                   'aspect':aspect or ('portrait' if goal == 'promo' else plan.get('aspect', 'original'))}
            for goal in body.goals
        }
        plan['confirmed_preferences'] = plan['goal_preferences'][body.goals[0]].copy()
        return _j._dispatch_confirmed_plan(project_id, state, previous)


def _validate_goal_preferences(plan, goal):
    """Validate goal preferences while stripping non-Preferences keys from legacy v1.7.2 plans."""
    raw = plan.get('goal_preferences', {}).get(goal) or {**plan['confirmed_preferences'], 'goal': goal}
    allowed = Preferences.model_fields
    return Preferences.model_validate({k: v for k, v in raw.items() if k in allowed})


def _dispatch_confirmed_plan(project_id, state, previous, retry=None, parent=None, restore_source=None):
    _j = jobs_facade()
    plan = state['plan']
    from backend.services.studio.failure_identity import phase_identity
    state['analysis'] = {**phase_identity('production', plan, plan['selected_goals']), 'status':'running', 'phase':'production', 'run_id':uuid.uuid4().hex, 'message':'开始制作所选内容', 'instance':_j.store.INSTANCE, 'created_at':_j.store.now()}
    if isinstance(state.get('generation'), dict) and not state['generation'].get('auto_start') and state['generation'].get('status') == 'awaiting_confirmation':
        state['generation']['status'] = 'production'
    # #419: the production attempt is the backend's. A retry command left an unbound one: bind it, else open one.
    pending = attempts.current(state)
    if retry:
        pending = attempts.open_attempt(state, 'production', trigger='retry', parent=parent,
                                        run_id=state['analysis']['run_id'], key=retry['key'], now=_j.store.now())
    elif pending and pending['kind'] == 'production' and not pending.get('run_id'):
        attempts.bind_run(pending, state['analysis']['run_id'])
    else:
        pending = attempts.open_attempt(state, 'production', run_id=state['analysis']['run_id'], now=_j.store.now())
    attempts.bind_plan(pending, plan)  # the confirmed plan is this attempt's own
    _j.store.write(project_id, state)
    try:
        kwargs = {'restore_source': restore_source} if restore_source else {}
        _j.executor.submit(_j._produce_selected, project_id, plan, **kwargs, _io_receipt=('analysis', state['analysis']['run_id'], 'production'))
    except Exception as error:
        _j.store.remember_submission_rejection(project_id, ('analysis', state['analysis']['run_id'], 'production'), error_code=studio_error_code(error))
        logger.warning('Studio production dispatch failed: %s', type(error).__name__)
        _j.capture_studio_exception(error, 'dispatch')
        # No worker accepted this confirmation. Preserve the exact plan and
        # staging state so an explicit retry can use the same plan ID.
        _j.store.write(project_id, previous, restore=True)  # rollback is not a transition
        raise UserFacingError('制作任务未能启动，请重试确认；原素材与已有成片已保留') from None

    return state['analysis']['run_id']


def _untracked_subtitle_crop(draft):
    return (draft.get('origin') in ('subtitle-highlight', 'subtitle-content') and draft.get('aspect') == 'portrait'
            and draft.get('layout') == 'crop' and not any(
                scene.get('crop_track') or scene.get('crop_x') is not None for scene in draft.get('scenes', [])))


def _remake_layouts(data):
    """Freeze the prior manual output's composition for each matching type and aspect."""
    _j = jobs_facade()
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
        if not edited and _j._untracked_subtitle_crop(draft):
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
    _j = jobs_facade()
    from backend.services.studio.template_choice import manual_draft_template
    rows = [
        {
            **d,
            'html_template': (
                d['html_template']
                if d.get('html_template') is not None
                else manual_draft_template(data, aspect=d.get('aspect'))
            ),
            'updated_at': _j.store.now(),
        }
        for d in drafts
    ]
    layouts = (data.get('plan') or {}).get('remake_layouts') or {}
    for row in rows:
        layout = layouts.get(f"{row.get('origin')}:{row.get('aspect')}")
        if layout:
            row['layout'] = layout
        elif _j._untracked_subtitle_crop(row) or (row.get('aspect') == 'portrait' and row.get('layout') == 'fit'):
            # Timing from subtitles carries no evidence about where the speaker is on screen,
            # and portrait drafts should fill 9:16 with a blurred backdrop rather than black bars.
            row['layout'] = 'blur'
    attempts.own_drafts(data, rows)  # owned by this confirmation's attempt
    data['drafts'].extend(rows)


@_tracked('production')
def _produce_selected(project_id, plan, *, restore_source=None):
    _j = jobs_facade()
    from backend.core.job_budget import suspend_clip_job_budget
    from backend.services.studio import intelligence
    started = _j.monotonic()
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
            _j.store.change(project_id, lambda data:data['analysis'].update(message=message))
        except (OSError, TimeoutError, _j.store.LockTimeout):
            logger.debug('Skipped manual production stage update for %s', project_id)
    try:
        _j.mark_project(project_id, 'processing', awaiting_confirmation=False, import_staging=False, creative=plan['confirmed_preferences'])
        if restore_source:
            with llm_usage.timed('download'):
                _j.download(project_id, *restore_source)
            _j._check_production_route(project_id, plan['confirmed_analysis'], plan['selected_goals'])
        video = _j.source(project_id)
        instruction = plan.get('overrides', {}).get('instruction', '')
        for goal_idx, goal in enumerate(plan['selected_goals']):
            try:
                prefs = _validate_goal_preferences(plan, goal)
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
                    from backend.services.studio import source_resolver

                    call_kwargs = {'auto_frame_review': can_frame_review}
                    import inspect
                    if 'srt_path' in inspect.signature(subtitle_drafts).parameters:
                        call_kwargs['srt_path'] = (
                            source_resolver.resolve_subtitle(project_id, video)
                            or source_resolver.project_subtitle_path(project_id)
                        )
                    drafts = subtitle_drafts(
                        video,
                        prefs,
                        plan['source_duration'],
                        instruction,
                        **call_kwargs,
                    )
                    reviewed_events = []
                    if (plan.get('content_type') == 'gameplay' and drafts
                            and all(d.get('origin') == 'subtitle-highlight' and len(d.get('scenes') or []) == 1 for d in drafts)):
                        from backend.services.studio.game_edits import (
                            assemble_game_edits,
                        )
                        assembled, reviewed_events = assemble_game_edits(
                            drafts,
                            video,
                            {**plan, 'preferences': prefs.model_dump()},
                            source_resolver.resolve_subtitle(project_id, video),
                        )
                        if assembled:
                            drafts = assembled
                    def _store_commentary(data, drafts=drafts, reviewed_events=reviewed_events):
                        if reviewed_events:
                            data['events'] = reviewed_events
                        _j._add_confirmed_drafts(data, drafts)
                    _j.store.change(project_id, _store_commentary)
                    result_count += len(drafts)
                    succeeded_goals.append(goal)
                    continue
                if goal == 'content' or plan.get('confirmed_analysis', 'subtitle') == 'subtitle':
                    if subtitle_error is not None:
                        raise subtitle_error
                    if subtitle_clips is None:
                        try:
                            from backend.services.studio.jobs_parts.content_analysis import (
                                run_content_with_timeline_retry,
                            )
                            subtitle_clips = run_content_with_timeline_retry(project_id, video)
                        except Exception as error:
                            from backend.services.studio.jobs_parts.recovery_policy import (
                                _salvage_srt_local_quick_cut_drafts,
                                _should_rescue_subtitle_analyze_with_local_quick_cut,
                            )
                            if _should_rescue_subtitle_analyze_with_local_quick_cut(error):
                                source_duration = float(intelligence._probe(video).get('duration') or 0)
                                rescued = _salvage_srt_local_quick_cut_drafts(
                                    project_id,
                                    video,
                                    prefs,
                                    plan,
                                    source_duration,
                                    reason=f'production_{getattr(error, "code", None) or "timeline_empty"}',
                                )
                                if rescued:
                                    degrade_reason = plan.get('degrade_reason') or 'subtitle_local_quick_cut_fallback'
                                    plan['degrade_reason'] = degrade_reason

                                    def _save_subtitle_rescue(data, drafts=rescued, reason=degrade_reason):
                                        _add_confirmed_drafts(data, drafts)
                                        if isinstance(data.get('plan'), dict) and not data['plan'].get('degrade_reason'):
                                            data['plan']['degrade_reason'] = reason

                                    _j.store.change(project_id, _save_subtitle_rescue)
                                    _j.mark_project(project_id, 'processing')
                                    result_count += len(rescued)
                                    succeeded_goals.append(goal)
                                    continue
                            subtitle_error = error
                            raise
                    if goal == 'content':
                        drafts = []
                        source_duration = float(intelligence._probe(video).get('duration') or 0)
                        if subtitle_clips:
                            drafts = _j._drafts_from_content_clips(
                                project_id,
                                subtitle_clips,
                                prefs,
                                source_duration,
                                window=(plan.get('overrides') or {}).get('source_window'),
                                origin='subtitle-content',
                                include_score=False,
                            )
                        has_timed_clips = any(
                            isinstance(c, dict) and c.get('start_time') and c.get('end_time')
                            for c in (subtitle_clips or ())
                        )
                        source_window = (plan.get('overrides') or {}).get('source_window')
                        has_explicit_window = isinstance(source_window, dict) and source_window.get('end') is not None
                        if not drafts and has_timed_clips and not has_explicit_window:
                            from backend.services.studio.jobs_parts.recovery_policy import (
                                _salvage_srt_local_quick_cut_drafts,
                            )
                            drafts = _salvage_srt_local_quick_cut_drafts(
                                project_id,
                                video,
                                prefs,
                                plan,
                                source_duration,
                                reason='production_empty_drafts',
                            )
                        if drafts:
                            degrade_reason = plan.get('degrade_reason')

                            def _save_content_drafts(data, drafts=drafts, reason=degrade_reason):
                                _add_confirmed_drafts(data, drafts)
                                if reason and isinstance(data.get('plan'), dict) and not data['plan'].get('degrade_reason'):
                                    data['plan']['degrade_reason'] = reason

                            _j.store.change(project_id, _save_content_drafts)
                        if not drafts and has_timed_clips:
                            raise ContentPipelineFailure('ANALYZE', '没有提取到可用片段，请重试或调整片段范围。', code='timeline_empty')
                    if goal == 'highlight':
                        from backend.services.studio.subtitle_highlights import (
                            make_highlights,
                        )
                        drafts = make_highlights(subtitle_clips, prefs, intelligence._probe(video).get('duration'))
                        if any(isinstance(c, dict) and c.get('fallback_origin') == 'local_quick_cut' for c in (subtitle_clips or ())):
                            for d in drafts:
                                d['fallback_origin'] = 'local_quick_cut'
                        _j.store.change(project_id, lambda data, drafts=drafts: _add_confirmed_drafts(data, drafts))
                    if goal == 'promo':
                        from backend.services.studio.subtitle_promo import make_promos
                        drafts = make_promos(project_id, subtitle_clips, prefs, intelligence._probe(video).get('duration'), instruction)
                        if any(isinstance(c, dict) and c.get('fallback_origin') == 'local_quick_cut' for c in (subtitle_clips or ())):
                            for d in drafts:
                                d['fallback_origin'] = 'local_quick_cut'
                        _j.store.change(project_id, lambda data, drafts=drafts: _add_confirmed_drafts(data, drafts))
                    _j.mark_project(project_id, 'processing')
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
                        from backend.services.studio.subtitle_highlights import (
                            make_highlights,
                        )
                        drafts = make_highlights(subtitle_clips, prefs, source_duration)
                    elif goal == 'promo':
                        from backend.services.studio.subtitle_promo import make_promos
                        drafts = make_promos(project_id, subtitle_clips, prefs, source_duration, instruction)
                    else:
                        drafts = _j._drafts_from_content_clips(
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
                    _j.store.change(project_id, lambda data, drafts=drafts: _add_confirmed_drafts(data, drafts))
                    result_count += len(drafts)
                    succeeded_goals.append(goal)
                    continue
                if events is None:
                    try:
                        if plan.get('content_type') == 'gameplay' and 'highlight' in plan['selected_goals']:
                            events, coverage = _j.analyze(video, prefs, stage, instruction, gameplay=True)
                        else:
                            events, coverage = _j.analyze(video, prefs, stage, instruction) if instruction else _j.analyze(video, prefs, stage)
                    except Exception as error:
                        if _j._can_fallback_visual_to_subtitle(error, video, plan, project_id):
                            logger.warning(
                                'Production visual analysis failed on %s (%s); degrading to subtitle route',
                                project_id,
                                type(error).__name__,
                            )
                            stage('画面分析异常，自动切回字幕分析')
                            if subtitle_clips is None:
                                subtitle_clips = _j.run_content(project_id, video)
                            visual_degraded_to_subtitle = True
                            source_duration = intelligence._probe(video).get('duration')
                            if goal == 'highlight':
                                from backend.services.studio.subtitle_highlights import (
                                    make_highlights,
                                )
                                drafts = make_highlights(subtitle_clips, prefs, source_duration)
                            elif goal == 'promo':
                                from backend.services.studio.subtitle_promo import (
                                    make_promos,
                                )
                                drafts = make_promos(project_id, subtitle_clips, prefs, source_duration, instruction)
                            else:
                                drafts = _j._drafts_from_content_clips(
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
                            plan['degrade_reason'] = plan.get('degrade_reason') or 'visual_production_subtitle_fallback'

                            def _save_visual_sub_fallback(data, drafts=drafts, reason=plan['degrade_reason']):
                                _add_confirmed_drafts(data, drafts)
                                if isinstance(data.get('plan'), dict) and not data['plan'].get('degrade_reason'):
                                    data['plan']['degrade_reason'] = reason

                            _j.store.change(project_id, _save_visual_sub_fallback)
                            result_count += len(drafts)
                            succeeded_goals.append(goal)
                            continue
                        from backend.services.studio.jobs_parts.recovery_policy import (
                            _build_visual_local_quick_cut_drafts,
                            _should_rescue_visual_with_local_quick_cut,
                        )
                        if _should_rescue_visual_with_local_quick_cut(error):
                            rescued = _build_visual_local_quick_cut_drafts(project_id, video, prefs, plan)
                            if rescued:
                                degrade_reason = plan.get('degrade_reason') or 'visual_local_quick_cut_fallback'
                                plan['degrade_reason'] = degrade_reason

                                def _save_visual_lqc(data, drafts=rescued, reason=degrade_reason):
                                    _add_confirmed_drafts(data, drafts)
                                    if isinstance(data.get('plan'), dict) and not data['plan'].get('degrade_reason'):
                                        data['plan']['degrade_reason'] = reason

                                _j.store.change(project_id, _save_visual_lqc)
                                result_count += len(rescued)
                                succeeded_goals.append(goal)
                                continue
                        # Both visual goals share one attempt, including its failure.
                        # A second paid scan requires a new explicit user confirmation.
                        visual_error = error
                        raise
                    _j.store.change(project_id, lambda data:data.update(events=[e.model_dump() for e in events]))
                drafts = _j.make_drafts(events, prefs, instruction, source_duration=intelligence._probe(video).get('duration'))
                if (goal == 'highlight' and plan.get('content_type') == 'gameplay' and drafts
                        and all(d.get('origin') == 'visual-highlight' and len(d.get('scenes') or []) == 1 for d in drafts)):
                    from backend.services.studio.game_edits import assemble_game_edits
                    from backend.services.studio import source_resolver

                    assembled, _ = assemble_game_edits(
                        drafts,
                        video,
                        {**plan, 'preferences': prefs.model_dump()},
                        source_resolver.resolve_subtitle(project_id, video),
                    )
                    if assembled:
                        drafts = assembled
                if _j._project_has_subtitle(project_id):
                    for draft in drafts:
                        draft['subtitles'] = True
                _j.store.change(project_id, lambda data, drafts=drafts: _add_confirmed_drafts(data, drafts))
                result_count += len(drafts)
                succeeded_goals.append(goal)
            except (project_cancellation.JobStopped, project_cancellation.ProjectDeleted, project_cancellation.ServiceRestarted):
                raise
            except Exception as error:
                _j.store.raise_owned_read_error(error)
                if _j._is_job_budget_error(error) and result_count == 0:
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
                        prefs_fallback = _validate_goal_preferences(plan, goal)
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
                            _j._add_confirmed_drafts(data, drafts)
                        with suspend_clip_job_budget():
                            _j.store.change(project_id, _store_rescued)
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
                    _j.capture_studio_exception(error, 'production', analysis_mode=plan.get('confirmed_analysis', 'subtitle'), goal=goal)
                    reported.append(error)
                errors.append(labels[goal] + '：' + user_visible_error(error)[:500])
                if isinstance(error, VisionRequestError):
                    diagnostics.append({'goal':goal, **error.diagnostics()})
        result = {'status':'failed' if errors else 'completed', 'created_at':_j.store.now(),
                  'outcome':'partial' if errors and succeeded_goals else 'failed' if errors else 'completed',
                  'requested_goals':plan['selected_goals'], 'succeeded_goals':succeeded_goals,
                  'failed_goals':failed_goals, 'result_count':result_count,
                  'duration_ms':round((_j.monotonic() - started) * 1000)}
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
                _j.store.change(project_id, lambda data: _j.store.settle_attempt(data, kind='production', analysis=result))
            _j.mark_project(project_id, 'failed' if errors else 'completed', studio_draft_count=len(_j.store.read(project_id)['drafts']))
    except project_cancellation.JobStopped:
        return
    except Exception as error:
        with suspend_clip_job_budget():
            _j.store.raise_owned_read_error(error)
            _j.capture_studio_exception(error, 'production', analysis_mode=plan.get('confirmed_analysis', 'subtitle'))
            failure = {'status':'failed','error':user_visible_error(error), 'error_code':studio_error_code(error),
                'outcome':'partial' if succeeded_goals else 'failed', 'requested_goals':plan['selected_goals'],
                'succeeded_goals':succeeded_goals, 'failed_goals':[g for g in plan['selected_goals'] if g not in succeeded_goals],
                'result_count':result_count, 'duration_ms':round((_j.monotonic() - started) * 1000),
                **studio_failure_context(error, 'production')}
            try:
                _j.store.change(project_id, lambda data: _j.store.settle_attempt(data, kind='production', analysis=failure))
                _j.mark_project(project_id,'failed')
            except FileNotFoundError:
                pass


_ANGLE_HINT_LABELS: dict[str, str] = {
    'sharper_hook': '优先挑选开头前 3 秒更有冲突感、反常识或悬念起手的强钩子段落',
    'golden_quote': '优先挑选金句密度高、情绪张力强、适合直接转发分享的观点段落',
    'practical_takeaway': '优先挑选有具体方法论、干货步骤或案例复盘的实用段落',
    'different_topic': '优先挑选与上一轮完全不同话题维度的新观点或新故事',
    'shorter_punchy': '优先挑选 25–60 秒内节奏更紧凑、直奔结论的高能短段落',
}


def _collect_existing_clip_ranges(state: dict) -> list[tuple[float, float]]:
    """Collect normalized (start, end) ranges per scene from existing drafts so rescreen avoids repeats."""
    ranges: list[tuple[float, float]] = []
    seen: set[tuple[int, int]] = set()
    for draft in state.get('drafts') or []:
        if not isinstance(draft, dict):
            continue
        scenes = [s for s in (draft.get('scenes') or []) if isinstance(s, dict)]
        for scene in scenes:
            try:
                s0 = float(scene.get('start', 0.0) or 0.0)
                e0 = float(scene.get('end', 0.0) or 0.0)
            except (TypeError, ValueError):
                continue
            if e0 > s0 >= 0.0:
                key = (int(round(s0)), int(round(e0)))
                if key not in seen:
                    seen.add(key)
                    ranges.append((round(s0, 2), round(e0, 2)))
    return ranges


def _load_existing_transcript_entries(project_id: str) -> list[dict]:
    """Load persisted SRT entries directly without ever triggering Whisper or video download."""
    from backend.services.publish_export import _load_srt_entries

    try:
        entries = _load_srt_entries(project_id)
    except Exception:  # noqa: BLE001
        return []
    return [row for row in (entries or []) if isinstance(row, dict) and str(row.get('text') or '').strip()]


def rescreen_project(
    project_id: str,
    *,
    exclude_ranges: list[tuple[float, float]] | None = None,
    angle_hint: str = '',
    direction: str = '',
    max_clips: int | None = None,
) -> dict:
    """Fast deduplicated clip re-selection reusing the existing transcript (0 Whisper, 0 download).

    Cancels any superseded active analysis/generation cleanly instead of raising 409/422,
    preserves all previously completed drafts/exports, and dispatches a lightweight editorial_v2
    re-selection pass with `exclude_ranges` + `angle_hint`.
    """
    _j = jobs_facade()
    from backend.services.studio import readiness

    readiness.ensure_analysis_usable()
    video = _j.source(project_id)
    srt_entries = _load_existing_transcript_entries(project_id)
    if not srt_entries:
        raise UserFacingError('请先完成首次字幕转写后再换一批片段', code='transcript_missing')

    with _j.store.lock:
        # Cleanly cancel any superseded active run atomically inside store.lock so
        # concurrent rescreen requests cannot interleave and leak an orphaned discovery run.
        current = _j.store.recover(project_id)
        if (
            (current.get('analysis') or {}).get('status') == 'running'
            or (current.get('generation') or {}).get('status') in ('screening', 'production', 'rendering', 'running', 'queued')
        ):
            _j.cancel_project(project_id)
        previous = _j.store.recover(project_id)
        if exclude_ranges:
            resolved_excludes = [
                (round(float(s), 2), round(float(e), 2))
                for s, e in exclude_ranges
                if float(e) > float(s) >= 0.0
            ]
        else:
            resolved_excludes = _collect_existing_clip_ranges(previous)

        prev_round = int((previous.get('analysis') or {}).get('rescreen_round') or 1)
        rescreen_round = prev_round + 1
        run_id = uuid.uuid4().hex
        state = deepcopy(previous)
        state['analysis'] = {
            **(previous.get('analysis') or {}),
            'status': 'running',
            'phase': 'production',
            'run_id': run_id,
            'message': '正在复用已有字幕，为您换一批新片段',
            'instance': _j.store.INSTANCE,
            'created_at': _j.store.now(),
            'rescreen_round': rescreen_round,
            'reused_transcript': True,
            'excluded_count': len(resolved_excludes),
        }
        state['analysis'].pop('error', None)
        state['analysis'].pop('error_code', None)
        state['analysis'].pop('cancelled', None)
        if isinstance(state.get('generation'), dict):
            state['generation']['status'] = 'production'
            state['generation']['run_id'] = run_id
            state['generation'].pop('error', None)
            state['generation'].pop('cancelled', None)
        _j.store.write(project_id, state)

    hint_parts = [
        _ANGLE_HINT_LABELS.get(str(angle_hint or '').strip(), ''),
        str(direction or '').strip(),
    ]
    combined_hint = '；'.join(p for p in hint_parts if p)

    try:
        _j.executor.submit(
            _j._run_rescreen_clips,
            project_id,
            run_id,
            video,
            srt_entries,
            resolved_excludes,
            combined_hint,
            rescreen_round,
            max_clips,
            _io_receipt=('analysis', run_id, 'production'),
        )
    except Exception as error:  # noqa: BLE001
        logger.warning('Studio rescreen dispatch failed: %s', type(error).__name__)
        with _j.store.lock:
            cur_state = _j.store.read(project_id)
            if (cur_state.get('analysis') or {}).get('run_id') == run_id:
                _j.store.write(project_id, previous, restore=True)
        raise UserFacingError('换一批任务未能启动，请重试；已有片段已保留') from None

    return {
        'ok': True,
        'run_id': run_id,
        'status': 'running',
        'excluded_count': len(resolved_excludes),
        'reused_transcript': True,
        'rescreen_round': rescreen_round,
    }


@_tracked('production')
def _run_rescreen_clips(
    project_id: str,
    run_id: str,
    video,
    srt_entries: list[dict],
    exclude_ranges: list[tuple[float, float]],
    angle_hint: str,
    rescreen_round: int,
    max_clips: int | None = None,
) -> None:
    """Background worker for fast deduplicated clip re-selection (0 Whisper, 0 download)."""
    _j = jobs_facade()
    started = _j.monotonic()
    try:
        project_cancellation.checkpoint(project_id)
        from backend.pipeline.editorial_v2.engine import find_editorial_clips
        from backend.pipeline.quality import to_seconds

        meta_dir = _j.store.directory(project_id) / 'metadata'
        clips = find_editorial_clips(
            srt_entries,
            call=_j.intelligence.text_json,
            video_path=video,
            metadata_dir=meta_dir,
            exclude_ranges=exclude_ranges,
            angle_hint=angle_hint,
        )
        if max_clips and max_clips > 0:
            clips = clips[: int(max_clips)]

        state = _j.store.read(project_id)
        generation = state.get('generation') if isinstance(state.get('generation'), dict) else {}
        plan = state.get('plan') if isinstance(state.get('plan'), dict) else {}
        platforms = list(generation.get('requested_platforms') or ['douyin'])
        primary_platform = platforms[0] if platforms else 'douyin'

        # Resolve target aspect from confirmed plan -> existing drafts -> primary platform.
        resolved_aspect = None
        for pref_box in (
            plan.get('confirmed_preferences') if isinstance(plan.get('confirmed_preferences'), dict) else None,
            plan.get('preferences') if isinstance(plan.get('preferences'), dict) else None,
            plan,
            generation,
        ):
            if isinstance(pref_box, dict):
                cand = str(pref_box.get('aspect') or '').strip()
                if cand in ('portrait', 'landscape', 'original'):
                    resolved_aspect = cand
                    break
        if not resolved_aspect:
            for existing_draft in state.get('drafts') or []:
                if isinstance(existing_draft, dict) and existing_draft.get('aspect') in ('portrait', 'landscape', 'original'):
                    resolved_aspect = existing_draft['aspect']
                    break
        if not resolved_aspect:
            resolved_aspect = 'landscape' if primary_platform in ('youtube', 'bilibili') else 'portrait'

        from backend.services.studio.template_choice import selected_template_for_aspect

        html_template = selected_template_for_aspect(generation, resolved_aspect)

        new_drafts: list[dict] = []
        new_variants: list[dict] = []
        for idx, clip in enumerate(clips):
            try:
                s0 = float(to_seconds(clip['start_time']))
                e0 = float(to_seconds(clip['end_time']))
            except (KeyError, TypeError, ValueError):
                continue
            if e0 <= s0:
                continue
            draft_id = f'rescreen-{rescreen_round}-{uuid.uuid4().hex[:8]}'
            title = str(clip.get('generated_title') or clip.get('outline') or f'新片段 {idx + 1}').strip()[:80]
            score = clip.get('final_score')
            try:
                score_val = float(score) if score is not None else 0.8
            except (TypeError, ValueError):
                score_val = 0.8
            draft_obj = Draft(
                id=draft_id,
                title=title,
                origin='content',
                aspect=resolved_aspect,
                scenes=[Scene(id=f's-{idx + 1}', start=round(s0, 3), end=round(e0, 3), label=title)],
                html_template=html_template,
            ).model_dump()
            draft_obj['score'] = round(score_val, 3)
            draft_obj['rescreen_round'] = rescreen_round
            if clip.get('recommend_reason'):
                draft_obj['reason'] = str(clip['recommend_reason'])[:200]
            new_drafts.append(draft_obj)
            new_variants.append({
                'id': f'var-{uuid.uuid4().hex[:10]}',
                'draft_id': draft_id,
                'strategy_id': primary_platform,
                'status': 'on_demand',
                'score': round(score_val, 3),
                'rescreen_round': rescreen_round,
                **({'html_template': html_template} if html_template else {}),
            })

        def _commit_rescreen(data):
            if (data.get('analysis') or {}).get('run_id') != run_id:
                return
            _j._add_confirmed_drafts(data, new_drafts)
            existing_variants = list(data.get('output_variants') or [])
            data['output_variants'] = [*new_variants, *existing_variants]
            data['analysis'].update(
                status='completed',
                phase='production',
                message=f'已换出 {len(new_drafts)} 条新片段',
                result_count=len(new_drafts),
                duration_ms=round((_j.monotonic() - started) * 1000),
            )
            if isinstance(data.get('generation'), dict):
                data['generation']['status'] = 'completed'

        _j.store.change(project_id, _commit_rescreen)
        _j.mark_project(
            project_id,
            'completed',
            studio_draft_count=len(_j.store.read(project_id).get('drafts') or []),
        )
    except project_cancellation.JobStopped:
        return
    except Exception as error:  # noqa: BLE001
        logger.warning('Studio rescreen failed on %s: %s', project_id, type(error).__name__)
        msg = user_visible_error(error)
        code = studio_error_code(error)
        try:
            def _fail_rescreen(data):
                if (data.get('analysis') or {}).get('run_id') != run_id:
                    return
                data['analysis'].update(
                    status='failed',
                    phase='production',
                    error=msg,
                    error_code=code,
                    duration_ms=round((_j.monotonic() - started) * 1000),
                )
                if isinstance(data.get('generation'), dict) and data['generation'].get('run_id') == run_id:
                    data['generation'].update(
                        status='failed',
                        error=msg,
                        error_code=code,
                    )
            _j.store.change(project_id, _fail_rescreen)
        except FileNotFoundError:
            pass
