"""Studio variant selection, long-video coverage, auto-generation, on-demand production, and retries."""

import logging
import uuid

from backend.core import llm_usage, project_cancellation
from backend.core.failure_codes import UserFacingError, sentence
from backend.core.sentry_setup import studio_error_code, studio_failure_context
from backend.services.studio import attempts
from backend.services.studio.features import flag_enabled
from backend.services.studio.jobs_parts._facade import jobs_facade
from backend.services.studio.jobs_parts.state import _tracked
from backend.services.studio.models import Draft
from backend.services.studio.templates import registry as template_registry

logger = logging.getLogger("backend.services.studio.jobs")


SCORE_KEY = '_auto_score'


AUTO_RENDER_LIMIT = 10  # clips rendered automatically per import; the rest wait for a click


LONG_ONLY_KEY = '_long_only'


LONG_SKIP_REASON = '素材没有足够完整的长内容'


def _known_source_duration(video):
    """Probed seconds, or None when the container duration cannot be read."""
    _j = jobs_facade()
    try:
        raw = _j.intelligence._probe(video).get('duration')
        return float(raw) if raw else None
    except Exception:
        logger.warning('source duration probe failed', exc_info=True)
        return None


def _platforms_are_long(platforms):
    from backend.services.platform_strategy import platform_strategy
    return bool(platforms) and all(platform_strategy(item).duration_policy == 'long' for item in platforms)


def _record_long_skips(platforms, drafts, skipped):
    """One visible skip per long platform that still has no usable draft."""
    _j = jobs_facade()
    from backend.services.platform_strategy import platform_strategy
    for strategy_id in platforms:
        strategy = platform_strategy(strategy_id)
        if strategy.duration_policy != 'long':
            continue
        if any(_draft_usable(draft, strategy) for draft in drafts):
            continue
        if any(item.get('strategy_id') == strategy_id for item in skipped):
            continue
        skipped.append({'strategy_id': strategy_id, 'reason': _j.LONG_SKIP_REASON})


def _draft_usable(draft, strategy):
    """A span grown only to satisfy a long platform is not offered to the short ones."""
    _j = jobs_facade()
    if draft.get(_j.LONG_ONLY_KEY) and strategy.duration_policy != 'long':
        return False
    return _j._eligible_for_platform(draft, strategy)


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
    _j = jobs_facade()
    count = len(pieces)
    for width in range(1, count + 1):
        best = None
        for index in range(count - width + 1):
            run = pieces[index:index + width]
            start, end = run[0]['start'], run[-1]['end']
            floor = pieces[index - 1]['end'] if index else 0.0
            ceiling = pieces[index + width]['start'] if index + width < count else source_duration
            fitted = _j._grow_span(start, end, min_sec, min(floor, start), max(ceiling, end))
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
    _j = jobs_facade()
    if not drafts or source_duration is None or source_duration < min_sec:
        return drafts
    if any(not draft.get(_j.LONG_ONLY_KEY) and _draft_duration(draft) >= min_sec for draft in drafts):
        return drafts
    pieces = []
    for index, draft in enumerate(drafts):
        if draft.get(_j.LONG_ONLY_KEY):
            continue
        try:
            score = float(draft.get(_j.SCORE_KEY) or 0)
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
    chosen = _j._pick_long_run(pieces, float(source_duration), min_sec)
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
        _j.SCORE_KEY: piece['score'],
        _j.LONG_ONLY_KEY: True,
    }]


def _draft_duration(draft):
    return sum(scene['end'] - scene['start'] for scene in draft.get('scenes') or [])


def _eligible_for_platform(draft, strategy):
    _j = jobs_facade()
    duration = _j._draft_duration(draft)
    return strategy.duration_policy != 'long' or duration >= (strategy.min_recommended_duration_sec or 0)


def _score(clip):
    try:
        return float(clip.get('final_score'))
    except (TypeError, ValueError):
        return 0.0


def _explicit_max_clips(generation) -> int | None:
    if not isinstance(generation, dict):
        return None
    raw = generation.get('max_clips')
    if raw is None or isinstance(raw, bool):
        return None
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return None
    return value if value >= 1 else None


def _render_limit(features, generation=None):
    """Automatic cap for one import. Explicit generation['max_clips'] wins; else legacy default."""
    _j = jobs_facade()
    explicit = _explicit_max_clips(generation)
    if explicit is not None:
        return explicit
    return 3 if flag_enabled(features, 'render_top_first') else _j.AUTO_RENDER_LIMIT


def _queue_best_first(variants):
    """Render the highest score first. The score is not stored on the variant."""
    _j = jobs_facade()
    def key(item):
        try:
            score = float(item[_j.SCORE_KEY]) if _j.SCORE_KEY in item else None
        except (TypeError, ValueError):
            score = None
        return (item.get('status') == 'on_demand', score is None, -(score or 0))
    variants.sort(key=key)
    for item in variants:
        item.pop(_j.SCORE_KEY, None)
    return variants


def _automatic_drafts(base_drafts, limit=None, *, explicit_cap: bool = False):
    """Ids of the drafts rendered without asking: the highest-scored `limit`.

    When `explicit_cap=True` (caller explicitly set `max_clips`), enforce a strict hard cap
    across both scored and unscored drafts (scored desc first, then unscored in original order).
    When `explicit_cap=False` (legacy default), unscored visual highlights continue to render.
    """
    _j = jobs_facade()
    cap = _j.AUTO_RENDER_LIMIT if limit is None else max(0, int(limit))
    if explicit_cap:
        scored = sorted(
            [draft for draft in base_drafts if _j.SCORE_KEY in draft],
            key=lambda draft: draft[_j.SCORE_KEY],
            reverse=True,
        )
        unscored = [draft for draft in base_drafts if _j.SCORE_KEY not in draft]
        return {draft['id'] for draft in [*scored, *unscored][:cap]}
    scored = [draft for draft in base_drafts if _j.SCORE_KEY in draft]
    if len(scored) <= cap:
        return {draft['id'] for draft in base_drafts}
    top = sorted(scored, key=lambda draft: draft[_j.SCORE_KEY], reverse=True)[:cap]
    return {draft['id'] for draft in top} | {draft['id'] for draft in base_drafts if _j.SCORE_KEY not in draft}


def _select_automatic_by_platform(base_drafts, platforms, *, limit, explicit_cap: bool = False):
    """Select automatic draft IDs per platform AFTER platform eligibility filtering.

    Preserves multi-platform eligibility (e.g. a rare long clip for `youtube_long` is never
    starved by abundant short clips). Under an explicit `max_clips` budget, selects at most
    `limit` independent clips overall while maximizing coverage across requested platforms.
    """
    _j = jobs_facade()
    from backend.services.platform_strategy import platform_strategy

    eligible_by_platform = {
        strategy_id: [base for base in base_drafts if _j._draft_usable(base, platform_strategy(strategy_id))]
        for strategy_id in platforms
    }
    if not explicit_cap:
        return {
            strategy_id: _j._automatic_drafts(eligible_by_platform[strategy_id], limit)
            for strategy_id in platforms
        }

    cap = max(0, int(limit))
    if cap == 0 or not platforms:
        return {strategy_id: set() for strategy_id in platforms}

    eligible_ids_by_platform = {
        pid: {d['id'] for d in drafts}
        for pid, drafts in eligible_by_platform.items()
    }
    candidate_order = {d['id']: idx for idx, d in enumerate(base_drafts)}
    by_id = {d['id']: d for d in base_drafts}
    all_eligible_ids = [
        d['id'] for d in base_drafts
        if any(d['id'] in eligible_ids_by_platform[pid] for pid in platforms)
    ]

    def _rank_key(draft_id: str):
        d = by_id[draft_id]
        has_score = _j.SCORE_KEY in d
        score = float(d[_j.SCORE_KEY]) if has_score else 0.0
        return (0 if has_score else 1, -score, candidate_order[draft_id])

    selected: list[str] = []
    selected_set: set[str] = set()
    uncovered = {pid for pid in platforms if eligible_ids_by_platform[pid]}

    # Pass 1: maximize platform coverage (rarest platform first so long-form is never starved)
    while uncovered and len(selected) < cap:
        rarest = min(uncovered, key=lambda pid: (len(eligible_ids_by_platform[pid]), platforms.index(pid)))
        pool = [cid for cid in all_eligible_ids if cid not in selected_set and cid in eligible_ids_by_platform[rarest]]
        if not pool:
            uncovered.discard(rarest)
            continue
        best = min(
            pool,
            key=lambda cid: (
                -sum(1 for pid in uncovered if cid in eligible_ids_by_platform[pid]),
                *_rank_key(cid),
            ),
        )
        selected.append(best)
        selected_set.add(best)
        uncovered -= {pid for pid in list(uncovered) if best in eligible_ids_by_platform[pid]}

    # Pass 2: fill remaining budget with highest-ranked remaining eligible clips
    if len(selected) < cap:
        remaining = sorted((cid for cid in all_eligible_ids if cid not in selected_set), key=_rank_key)
        for cid in remaining[: cap - len(selected)]:
            selected.append(cid)
            selected_set.add(cid)

    return {
        pid: {cid for cid in eligible_ids_by_platform[pid] if cid in selected_set}
        for pid in platforms
    }


def _build_budget_rescue_outputs(project_id, plan, video, generation, platforms, branding):
    """Build zero-LLM renderable drafts/variants from saved checkpoint or local fallback on job_budget."""
    _j = jobs_facade()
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
    limit = _j._render_limit(generation.get('features'), generation)
    explicit_aspect = ((plan or {}).get('overrides') or {}).get('aspect')
    if explicit_aspect not in ('portrait', 'landscape', 'original'):
        explicit_aspect = None
    for idx, raw_base in enumerate(base_drafts):
        base = {key: item for key, item in raw_base.items() if key not in (_j.SCORE_KEY, _j.LONG_ONLY_KEY)}
        for strategy_id in target_platforms:
            strategy = platform_strategy(strategy_id)
            value, trimmed = _j._fit_platform_limit(project_id, {**base, 'id': uuid.uuid4().hex, 'revision': 1}, strategy)
            draft = _j._apply_strategy(
                value, strategy_id, burned_subtitles=False, layout=None,
                output_captions=_j._snapshotted_captions(generation),
                aspect_override=explicit_aspect,
            )
            derived_drafts.append(draft.model_dump())
            variants.append({
                'id': uuid.uuid4().hex, 'draft_id': draft.id, 'draft_revision': draft.revision,
                'strategy_id': strategy_id, 'strategy_version': 1, 'branding': branding,
                'status': 'queued' if idx < limit else 'on_demand', 'created_at': _j.store.now(),
                **({'trimmed_to_sec': trimmed} if trimmed else {}),
            })
    return derived_drafts, variants, events, coverage, rescue_source


@_tracked('production')
def _auto_generate(project_id, plan):
    """Produce and render platform variants after the cheap screening pass."""
    _j = jobs_facade()
    from backend.core.job_budget import suspend_clip_job_budget
    started = _j.monotonic()
    state = _j.store.read(project_id)
    generation = state.get('generation') or {}
    attempt_id = generation.get('attempt_id')
    run_id = (state.get('analysis') or {}).get('run_id')
    platforms = generation.get('requested_platforms') or []
    branding = generation.get('branding') or {'outro_enabled': True, 'outro_version': 'v1'}
    skipped = []
    video = None
    try:
        video = _j.source(project_id)
        rescue_source = None
        try:
            derived_drafts, variants, events, coverage = _j._initial_derive(project_id, plan, video, generation, platforms, branding, skipped)
        except Exception as derive_error:
            if not _j._is_job_budget_error(derive_error):
                raise
            with suspend_clip_job_budget():
                derived_drafts, variants, events, coverage, rescue_source = _j._build_budget_rescue_outputs(
                    project_id, plan, video, generation, platforms, branding
                )
            if not variants:
                raise
            logger.warning(
                'Studio production hit job_budget for %s; rescued %d variant(s) via %s',
                project_id, len(variants), rescue_source,
            )

        def persist(data):
            if _j._is_cancelled_record(data.get('analysis')) or _j._is_cancelled_record(data.get('generation')):
                raise project_cancellation.JobStopped(project_id)
            if not _j._still_this_run(data, attempt_id, run_id):
                raise _j.store.ConflictError('这次制作已结束')
            data['drafts'].extend({**draft, 'updated_at': _j.store.now()} for draft in derived_drafts)
            if events:
                data['events'] = events
            if coverage and 'selection' in coverage:
                data['generation']['game_selection'] = coverage
            if rescue_source:
                data['generation']['budget_rescued'] = True
                data['generation']['budget_rescue_source'] = rescue_source
            if not variants:
                if derived_drafts or events:
                    _j.store.settle_attempt(
                        data,
                        kind='partial',
                        error='只找到适合作为素材的短高光，已保存在下方片段列表中，可继续剪辑。',
                        error_code='validation',
                        failure_stage='production',
                        route=_j._generation_route(data.get('plan')),
                        skipped=skipped,
                        duration_ms=round((_j.monotonic() - started) * 1000),
                        guard=lambda d: _j._still_this_run(d, attempt_id, run_id),
                    )
                return
            attempts.own_outputs(data, variants)  # produced by this run's attempt and its plan
            data['output_variants'].extend(variants)
            data['generation'].update(status='rendering', skipped=skipped, started_at=data['generation'].get('started_at') or _j.store.now(), **_j._generation_route(data.get('plan')))
            from backend.services.studio.failure_identity import (
                carry_phase,
                carry_screening,
            )
            data['analysis'] = {**_j.store.attempt_identity(data.get('analysis'), data.get('generation')), **carry_phase(data.get('analysis'), data.get('generation')), **carry_screening(data.get('analysis'), data.get('generation')), **_j._carried_progress(data.get('analysis')), 'status': 'running', 'phase': 'rendering', 'run_id': (data.get('analysis') or {}).get('run_id'), 'message': _j.GENERATING_OUTPUTS_MESSAGE, 'instance': _j.store.INSTANCE, 'created_at': _j.store.now()}
        if rescue_source:
            with suspend_clip_job_budget():
                _j.store.change(project_id, persist)
        else:
            _j.store.change(project_id, persist)
        if not variants:
            if derived_drafts or events:
                _j.mark_project(project_id, 'completed')
                return
            raise UserFacingError('只找到适合作为素材的短高光，已保存在下方片段列表中，可继续剪辑。')
        if rescue_source:
            with suspend_clip_job_budget():
                _j._dispatch_pending_variants(project_id)
        else:
            _j._dispatch_pending_variants(project_id)
    except project_cancellation.JobStopped:
        return
    except Exception as error:
        logger.warning('automatic generation failed (%s)', type(error).__name__)
        with suspend_clip_job_budget():
            _j._fail_generation(project_id, error, started, skipped, attempt_id, run_id)


def _initial_derive(project_id, plan, video, generation, platforms, branding, skipped):
    """The first generation's derive step: content drafts -> platform variants (unchanged loop)."""
    _j = jobs_facade()
    from backend.services.platform_strategy import long_form_minimum, platform_strategy
    min_sec, _label = long_form_minimum(platforms)
    duration = _j._known_source_duration(video) if min_sec else None
    # A source that cannot hold the long-form minimum never reaches the model when that
    # platform is the whole job. Mixed selections still analyze, then skip only the long version.
    if min_sec and duration is not None and duration < min_sec and _j._platforms_are_long(platforms):
        _j._record_long_skips(platforms, (), skipped)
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
        produced = _j._content_drafts(project_id, plan, video, platforms)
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
        base_drafts = _j._ensure_long_coverage(base_drafts, duration, min_sec)
    variants = []
    derived_drafts = []
    burned = _j._source_has_burned_subtitles(project_id, video)
    framing_cache = {}
    packaging_cache = {}
    # Platform eligibility must precede the score limit: otherwise ten short clips
    # can exclude the only valid YouTube long clip and leave nothing to render.
    limit = _j._render_limit(generation.get('features'), generation)
    explicit_cap = _explicit_max_clips(generation) is not None
    scores = {draft['id']: draft[_j.SCORE_KEY] for draft in base_drafts if _j.SCORE_KEY in draft}
    automatic = _select_automatic_by_platform(
        base_drafts,
        platforms,
        limit=limit,
        explicit_cap=explicit_cap,
    )
    _j._record_long_skips(platforms, base_drafts, skipped)
    from backend.services.studio.template_choice import selected_template_for_aspect
    planned = []
    for base in base_drafts:
        source_id = base['id']
        long_only = bool(base.get(_j.LONG_ONLY_KEY))
        base = {key: item for key, item in base.items() if key not in (_j.SCORE_KEY, _j.LONG_ONLY_KEY)}
        for strategy_id in platforms:
            strategy = platform_strategy(strategy_id)
            if long_only and strategy.duration_policy != 'long':
                continue
            if not _j._eligible_for_platform(base, strategy):
                continue
            value, trimmed = _j._fit_platform_limit(project_id, {**base, 'id': uuid.uuid4().hex, 'revision': 1}, strategy)
            now = source_id in automatic[strategy_id]
            explicit_aspect = ((plan or {}).get('overrides') or {}).get('aspect')
            if explicit_aspect not in ('portrait', 'landscape', 'original'):
                explicit_aspect = None
            effective_aspect = explicit_aspect or strategy.aspect
            chosen = selected_template_for_aspect(generation, effective_aspect)
            use_html = bool(chosen) and template_registry.template_supports_aspect(chosen, effective_aspect)
            framed = None  # on-demand versions are framed and packaged when the user asks (produce_variant)
            if now and effective_aspect == 'portrait':
                with llm_usage.timed('framing'):
                    value, framed = _j._apply_framing(
                        project_id, value, strategy_id, video, burned, framing_cache, use_html,
                    )
            planned.append((strategy_id, value, trimmed, framed, now, use_html, chosen, source_id))
    with llm_usage.timed('packaging'):
        _j._prefetch_packaging(project_id, [(strategy_id, value) for strategy_id, value, _, _, now, _, _, _source in planned if now], burned, packaging_cache)
    with llm_usage.timed('post_copy'):
        posts = _j._posts_for(project_id, [(strategy_id, value) for strategy_id, value, _, _, now, _, _, _source in planned if now], packaging_cache)
    explicit_aspect = ((plan or {}).get('overrides') or {}).get('aspect')
    if explicit_aspect not in ('portrait', 'landscape', 'original'):
        explicit_aspect = None
    for strategy_id, value, trimmed, framed, now, use_html, chosen, source_id in planned:
        src_lang = _j._draft_source_language(value, packaging_cache)
        burned_lang = packaging_cache.get('burned_language')
        if now:
            value = _j._apply_packaging(project_id, value, strategy_id, burned, packaging_cache)
            value = _j._audience_title(
                value, strategy_id, posts.get((_j._content_key(value), strategy_id)),
                source_lang=src_lang, burned_language=burned_lang,
            )
        layout = 'fit' if explicit_aspect in ('landscape', 'original') else _j._variant_picture_layout(value, framed, use_html)
        draft = _j._apply_strategy(
            value, strategy_id, burned_subtitles=burned, layout=layout,
            output_captions=_j._snapshotted_captions(generation),
            source_lang=src_lang, burned_language=burned_lang, framing=framed,
            aspect_override=explicit_aspect,
            has_speech_subtitles=_j._draft_has_speech_subtitles(value, packaging_cache),
        )
        if use_html and chosen:
            draft = draft.model_copy(update={'html_template': chosen})
        elif explicit_aspect in ('landscape', 'original'):
            draft = draft.model_copy(update={'html_template': None})
        derived_drafts.append(draft.model_dump())
        from backend.services.studio.languages import normalize_language, post_copy_key

        resolved_lang = normalize_language(draft.language)
        variant_post = posts.get((_j._content_key(value), strategy_id))
        variants.append({
            'id': uuid.uuid4().hex, 'draft_id': draft.id, 'draft_revision': draft.revision,
            'strategy_id': strategy_id, 'strategy_version': 1, 'branding': branding,
            'status': 'queued' if now else 'on_demand', 'created_at': _j.store.now(),
            **({_j.SCORE_KEY: scores[source_id]} if source_id in scores else {}),
            **({'trimmed_to_sec': trimmed} if trimmed else {}),
            **({'framing': framed} if framed else {}),
            **({'language': resolved_lang} if resolved_lang else {}),
            **({'post': variant_post} if variant_post is not None else {}),
            **(
                {'posts_by_language': {post_copy_key(strategy_id, resolved_lang): variant_post}}
                if (variant_post is not None and resolved_lang)
                else {}
            ),
            **({'html_template': chosen} if use_html else {}),
        })
    _j._queue_best_first(variants)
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
    _j = jobs_facade()
    try:
        from backend.core.quota_precheck import (
            QuotaExhausted,
            check_for_analysis_settings,
        )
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
                _j.store.change(project_id, _stamp_quota)
            except Exception as exc:  # noqa: BLE001
                logger.debug('quota precheck stamp skipped (%s)', type(exc).__name__)
        _j.executor.submit(_j._auto_generate, project_id, plan, _io_receipt=('analysis', run_id, 'production'))
    except Exception as error:
        logger.warning('automatic generation dispatch failed (%s)', type(error).__name__)
        _j.store.analysis_handoff_rejected(project_id, run_id)
        _j.store.remember_submission_rejection(project_id, ('analysis', run_id, 'production'), error_code=studio_error_code(error))
        _j.capture_studio_exception(error, 'dispatch')
        from backend.core.failure_codes import sentence as _sentence
        code = studio_error_code(error)
        context = studio_failure_context(error, 'dispatch')
        if type(error).__name__ == 'QuotaExhausted':
            message = _sentence('insufficient_quota')
        else:
            message = '自动制作任务未能启动，请重试；原素材已保留'
        def fail_automatic(data):
            return _j.store.settle_attempt(
                data, kind='fail', error=message, error_code=code, failure_stage='dispatch',
                route=_j._generation_route(plan), run_id=run_id, carry=False, identify=False,
                guard=lambda d: _j._still_this_run(d, attempt_id, run_id),
                context={k: context[k] for k in (
                    'upstream_error_type', 'quota_precheck', 'billable_calls_before_failure',
                ) if k in context},
            )
        if _j.store.change(project_id, fail_automatic):
            _j.mark_project(project_id, 'failed')


def _dispatch_pending_variants(project_id):
    """Queue a render for every automatic variant that does not have one yet.

    There is no per-project cap on how many variants get produced: the source decides the
    count, and `render_executor` encodes them one at a time. Re-running is safe because
    `export` deduplicates identical draft snapshots and attached variants are skipped.
    """
    _j = jobs_facade()
    state = _j.store.read(project_id)
    pending = [item for item in state.get('output_variants', []) if item.get('status') == 'queued' and not item.get('render_job_id')]
    drafts = {draft['id']: draft for draft in state.get('drafts', [])}
    for variant in pending:
        expected = _j.store.change(project_id, lambda data: _j.store.claim_render(data, _j.store.variant_identity(variant)))
        if expected is None:
            continue
        raw = drafts.get(variant['draft_id'])
        if not raw:
            _j.store.change(project_id, lambda data: _j.store.settle_attempt(data, kind='reject', variant_id=expected[0], expected=expected, error='来源草稿不存在', error_code='missing_resource'))
            continue
        try:
            from backend.services.studio.models import sanitize_draft_dict

            job = _j.export(
                project_id, Draft.model_validate(sanitize_draft_dict(raw)),
                brand_outro=bool((variant.get('branding') or {}).get('outro_enabled', True)),
                _variant_identity=expected, **_j.template_export_kwargs(variant),
            )
        except Exception as error:
            _j.store.raise_owned_read_error(error)
            _j.capture_studio_exception(error, 'dispatch')
            code = studio_error_code(error)
            _j.store.change(project_id, lambda data: _j.store.settle_attempt(data, kind='reject', variant_id=expected[0], expected=expected, error='这条成片任务未能启动，请重试；已有成片已保留', error_code=code))
            continue
        _j.store.remember_render_link(project_id, expected, job['job_id'])
        _j.store.change(project_id, lambda data, expected=expected, job_id=job['job_id']: _j.store.bind_render(data, expected, job_id))
    # Failed dispatch prerequisites or a backup-only batch have no render callback to
    # settle them. Queued/running/preparing variants still keep generation open.
    _j.store.change(project_id, lambda data: _j._finish_generation(data) if data.get('generation') and data.get('output_variants') else None)
    _j.sync_project_completion(project_id)


def produce_variant(project_id, variant_id):
    """Frame, package and render one on-demand variant."""
    _j = jobs_facade()
    def start(data):
        item = next((value for value in data.get('output_variants', []) if value['id'] == variant_id), None)
        if not item:
            raise FileNotFoundError('成片版本不存在')
        if item.get('status') != 'on_demand':
            raise UserFacingError('这条成片已经在生成或已完成')
        if not any(draft['id'] == item['draft_id'] for draft in data.get('drafts', [])):
            raise FileNotFoundError('来源草稿不存在')
        return _j._start_preparing(data, item)
    # One locked change checks and claims: a double click must not prepare (and pay for) it twice.
    attempt_id = _j.store.change(project_id, start)
    _j._submit_on_demand(project_id, variant_id, attempt_id)
    return next(item for item in _j.store.read(project_id)['output_variants'] if item['id'] == variant_id)


def _start_preparing(data, item):
    # 'preparing' is invisible to _dispatch_pending_variants: rendering the stored draft now would
    # ship it without speaker framing, packaging or captions.
    _j = jobs_facade()
    item.update(status='preparing', instance=_j.store.INSTANCE, preparation_run_id=uuid.uuid4().hex)
    for key in ('error', 'error_code', 'needs_prepare', 'render_job_id', 'render_attempt_id', 'render_dispatch_claimed', 'render_dispatch_instance'):
        item.pop(key, None)
    data['generation'].update(status='rendering')
    return item['preparation_run_id']


def _submit_on_demand(project_id, variant_id, attempt_id):
    _j = jobs_facade()
    try:
        _j.executor.submit(_j._produce_on_demand, project_id, variant_id, _io_receipt=('preparation', variant_id, attempt_id))
    except Exception as error:
        _j.store.remember_submission_rejection(project_id, ('preparation', variant_id, attempt_id), error_code=studio_error_code(error))
        _j.capture_studio_exception(error, 'dispatch')
        message = '这条成片任务未能启动，请重试；已有成片已保留'
        code = studio_error_code(error)
        def failed(data):
            target = next(item for item in data['output_variants'] if item['id'] == variant_id)
            target.update(status='failed', error=message, error_code=code, needs_prepare=True)
            target.pop('instance', None)
            _j._finish_generation(data)
        _j.store.change(project_id, failed)
        _j.sync_project_completion(project_id)
        raise UserFacingError(message) from None


@_tracked('production')
def _produce_on_demand(project_id, variant_id):
    _j = jobs_facade()
    from backend.core.job_budget import JobDurationExceeded, suspend_clip_job_budget
    preparation_run_id = None
    try:
        state = _j.store.read(project_id)
        variant = next(item for item in state['output_variants'] if item['id'] == variant_id)
        preparation_run_id = variant.get('preparation_run_id')
        if variant.get('status') == 'cancelled':
            return
        raw = next(item for item in state['drafts'] if item['id'] == variant['draft_id'])
        video = _j.source(project_id)
        burned = _j._source_has_burned_subtitles(project_id, video)
        strategy_id = variant['strategy_id']
        from backend.services.platform_strategy import platform_strategy
        from backend.services.studio.template_choice import selected_template_for_aspect
        generation = state.get('generation') or {}
        saved_aspect = raw.get('aspect') if raw.get('aspect') in ('portrait', 'landscape', 'original') else None
        plan_aspect = ((state.get('plan') or {}).get('overrides') or {}).get('aspect')
        explicit_aspect = saved_aspect or (plan_aspect if plan_aspect in ('portrait', 'landscape', 'original') else None)
        effective_aspect = explicit_aspect or platform_strategy(strategy_id).aspect
        chosen = variant.get('html_template') or selected_template_for_aspect(generation, effective_aspect)
        use_html = bool(chosen) and template_registry.template_supports_aspect(chosen, effective_aspect)
        portrait_crop = use_html and effective_aspect == 'portrait'
        if effective_aspect == 'portrait':
            value, framed = _j._apply_framing(project_id, raw, strategy_id, video, burned, {}, portrait_crop)
        else:
            value, framed = raw, None
        packaging_cache = {}
        _j._prefetch_packaging(project_id, [(strategy_id, value)], burned, packaging_cache)
        value = _j._apply_packaging(project_id, value, strategy_id, burned, packaging_cache)
        posts = _j._posts_for(project_id, [(strategy_id, value)], packaging_cache)
        src_lang = _j._draft_source_language(value, packaging_cache)
        burned_lang = packaging_cache.get('burned_language')
        value = _j._audience_title(
            value, strategy_id, posts.get((_j._content_key(value), strategy_id)),
            source_lang=src_lang, burned_language=burned_lang,
        )
        if use_html:
            value = {**value, 'html_template': chosen}
        elif explicit_aspect in ('landscape', 'original'):
            value = {**value, 'html_template': None}
        layout = 'fit' if explicit_aspect in ('landscape', 'original') else _j._variant_picture_layout(value, framed, portrait_crop)
        draft = _j._apply_strategy(
            value, strategy_id, burned_subtitles=burned, layout=layout,
            output_captions=_j._snapshotted_captions(generation),
            source_lang=src_lang, burned_language=burned_lang, framing=framed,
            aspect_override=explicit_aspect,
            has_speech_subtitles=_j._draft_has_speech_subtitles(value, packaging_cache),
        ).model_dump()

        def ready(data):
            target = next((item for item in data.get('output_variants', []) if item['id'] == variant_id), None)
            if not target or target.get('status') == 'cancelled':
                return False
            if preparation_run_id and target.get('preparation_run_id') != preparation_run_id:
                return False
            for index, item in enumerate(data['drafts']):
                if item['id'] == draft['id']:
                    data['drafts'][index] = {**draft, 'updated_at': _j.store.now()}
            if framed:
                target['framing'] = framed
            if use_html and chosen:
                target['html_template'] = chosen
            if (_j._content_key(value), strategy_id) in posts:
                target['post'] = posts[_j._content_key(value), strategy_id]
            target['status'] = 'queued'  # ready: only now may a dispatcher render it
            target.pop('instance', None)
            return True
        if _j.store.change(project_id, ready):
            _j._dispatch_pending_variants(project_id)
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
                _j.store.change(project_id, cancelled)
            except (FileNotFoundError, project_cancellation.ProjectDeleted):
                pass
        return
    except Exception as error:
        with suspend_clip_job_budget():
            _j.store.raise_owned_read_error(error)
            logger.warning('On-demand variant failed: %s', type(error).__name__)
            _j.capture_studio_exception(error, 'production')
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
                _j._finish_generation(data)
                return True
            try:
                if _j.store.change(project_id, failed):
                    _j.sync_project_completion(project_id)
            except Exception:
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
    _j = jobs_facade()
    open_now = attempts.current(data)
    if open_now and open_now['kind'] == 'generation' and open_now.get('trigger') == 'variant_retry':
        receipt = attempts.check_join(data, open_now, (retry or {}).get('parent_attempt_id'), (retry or {}).get('key'))
    else:
        parent = _j._retry_parent(data, (retry or {}).get('parent_attempt_id'))
        receipt = attempts.open_attempt(data, 'generation', trigger='variant_retry', parent=parent,
                                        run_id=uuid.uuid4().hex, key=(retry or {}).get('key'), now=_j.store.now())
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
    _j = jobs_facade()
    state = _j.store.recover(project_id)
    if retry is not None:
        again = attempts.by_key(state, retry.get('key'))
        if again:
            return again.get('run_id'), [item for item in state.get('output_variants', []) if item.get('redone_by_attempt') == again.get('attempt_id')]
    candidates = _j.resumable_failed_variants(state)
    if not candidates:
        raise UserFacingError('没有可继续渲染的未完成版本')
    candidate_ids = [item['id'] for item in candidates]

    def update(data):
        draft_ids = {d.get('id') for d in (data.get('drafts') or []) if isinstance(d, dict) and d.get('id')}
        targets = [item for item in data.get('output_variants', []) if item.get('id') in candidate_ids and item.get('status') in ('failed', 'cancelled') and item.get('draft_id') in draft_ids]
        if not targets:
            raise UserFacingError('没有可继续渲染的未完成版本')
        receipt = _j._variant_attempt(data, retry, targets[0])
        for extra in targets[1:]:
            attempts.inherit_plan(receipt, data, extra)
            extra['redone_by_attempt'] = receipt['attempt_id']
        to_prepare = []
        has_queued = False
        for item in targets:
            if item.get('needs_prepare'):
                prep_id = _j._start_preparing(data, item)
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
            **_j.store.attempt_identity(data.get('analysis'), data.get('generation')),
            **_j._carried_progress(data.get('analysis')),
            'status': 'running',
            'phase': 'rendering',
            'run_id': receipt['run_id'],
            'message': '正在继续渲染未完成的成片',
            'instance': _j.store.INSTANCE,
            'created_at': _j.store.now(),
        }
        return receipt['run_id'], to_prepare, has_queued

    run_id, to_prepare, has_queued = _j.store.change(project_id, update)
    for variant_id, prep_id in to_prepare:
        _j._submit_on_demand(project_id, variant_id, prep_id)
    if has_queued:
        _j._dispatch_pending_variants(project_id)
    latest = _j.store.read(project_id)
    return run_id, [item for item in latest.get('output_variants', []) if item.get('id') in candidate_ids]


def retry_variant(project_id, variant_id, retry=None):
    _j = jobs_facade()
    state = _j.store.read(project_id)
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
            receipt = _j._variant_attempt(data, retry, item)
            data['analysis'] = {**_j.store.attempt_identity(data.get('analysis'), data.get('generation')), **_j._carried_progress(data.get('analysis')), 'status': 'running', 'phase': 'rendering', 'run_id': receipt['run_id'], 'message': _j.RETRYING_VARIANT_MESSAGE, 'instance': _j.store.INSTANCE, 'created_at': _j.store.now()}
            return _j._start_preparing(data, item)
        attempt_id = _j.store.change(project_id, prepare)
        _j._submit_on_demand(project_id, variant_id, attempt_id)
        return next(item for item in _j.store.read(project_id)['output_variants'] if item['id'] == variant_id)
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
        receipt = _j._variant_attempt(data, retry, item)
        data['analysis'] = {**_j.store.attempt_identity(data.get('analysis'), data.get('generation')), **_j._carried_progress(data.get('analysis')), 'status': 'running', 'phase': 'rendering', 'run_id': receipt['run_id'], 'message': _j.RETRYING_VARIANT_MESSAGE, 'instance': _j.store.INSTANCE, 'created_at': _j.store.now()}
    _j.store.change(project_id, update)
    _j._dispatch_pending_variants(project_id)
    return next(item for item in _j.store.read(project_id)['output_variants'] if item['id'] == variant_id)
