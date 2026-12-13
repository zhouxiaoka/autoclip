"""Studio content pipeline execution, subtitle/visual fallback gates, strategy, and burned-caption detection."""

import logging
import uuid
from pathlib import Path

from backend.core import llm_usage
from backend.core.failure_attribution import AttributedError
from backend.core.failure_codes import UserFacingError
from backend.core.sentry_setup import studio_error_code
from backend.pipeline.failures import (
    AttributedPipelineFailure as ContentPipelineFailure,
)
from backend.services.studio.intelligence import VisionRequestError
from backend.services.studio.jobs_parts._facade import jobs_facade
from backend.services.studio.models import Draft, Preferences, Scene

logger = logging.getLogger("backend.services.studio.jobs")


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
        except Exception as exc:  # noqa: BLE001
            logger.debug('analysis fresh-flag read skipped (%s)', type(exc).__name__)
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
    except Exception as exc:  # noqa: BLE001 - telemetry must not fail the pipeline
        logger.debug('clip engine telemetry note skipped (%s)', type(exc).__name__)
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
                    source_lang=None, burned_language=None, framing=None, aspect_override=None):
    """Materialize platform packaging defaults without reinterpreting content.

    When the source already has subtitles in the picture, do not stack a second track, and
    keep the full frame on vertical outputs so cropping cannot cut the original lines.
    `layout` overrides the strategy default once framing has decided crop vs full frame.
    When the user explicitly specifies `aspect_override` (`portrait` / `landscape` / `original`),
    that choice takes precedence over `strategy.aspect` (GitHub #1005).
    """
    from backend.services.platform_strategy import platform_strategy
    strategy = platform_strategy(strategy_id)
    value = dict(draft)
    explicit_aspect = aspect_override if aspect_override in ('portrait', 'landscape', 'original') else None
    effective_aspect = explicit_aspect or strategy.aspect
    if explicit_aspect in ('landscape', 'original') and layout is None:
        layout = 'fit'
    else:
        layout = layout or (strategy.layout if strategy.layout != 'none' else value.get('layout', 'fit'))
    if value.get('caption_mask'):
        burned_subtitles = False  # blurred out: our own captions and framing apply
    if burned_subtitles and effective_aspect == 'portrait' and layout == 'crop':
        layout = 'blur'
    value.update(
        aspect=effective_aspect,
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
    elif value['title_style'] in ('pixel', 'frosted') and version not in (3, 6) or version in (4, 5):
        value['title_template_version'] = 6
    return Draft.model_validate(value)


def _complete_thought_bounds(project_id, clips, *, refine_indices=None):
    """Clip bounds that start and end on complete sentences, and complete thoughts when a text model is set up."""
    _j = jobs_facade()
    from backend.core.job_budget import (
        JobDurationExceeded,
        budget_expired,
        clip_job_active,
        clip_step_budget,
    )
    from backend.services.studio import boundaries
    try:
        from backend.services.publish_export import _load_srt_entries
        rows = boundaries.rows_from_entries(_load_srt_entries(project_id))
    except Exception as exc:  # noqa: BLE001 - no subtitles: keep the pipeline's bounds
        logger.debug('boundary subtitle load skipped (%s)', type(exc).__name__)
        return clips
    call = None
    try:
        from backend.utils.llm_client import LLMClient
        if LLMClient().llm_manager.get_current_provider_info().get('available'):
            call = _j.intelligence.text_json
    except Exception as exc:  # noqa: BLE001
        logger.debug('boundary LLM availability check failed (%s)', type(exc).__name__)
        call = None
    with llm_usage.stage('boundaries'), llm_usage.timed('boundaries'):
        import subprocess
        silences = None
        try:
            src = _j.source(project_id)
            if _j.audio.has_audio(src):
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
    _j = jobs_facade()
    order = sorted(range(len(picked)), key=lambda i: _j._score(picked[i][0]), reverse=True)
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

_RESCUABLE_SUBTITLE_ANALYZE_CODES = frozenset({
    'provider_error',
    'rate_limited',
    'timeout',
    'connection',
    'invalid_response',
    'upstream_unavailable',
})

_NON_RESCUABLE_SUBTITLE_ANALYZE_CODES = frozenset({
    'authentication',
    'auth_failed',
    'invalid_key',
    'forbidden',
    'permission_denied',
    'insufficient_quota',
    'quota_exceeded',
    'billing_required',
    'insufficient_balance',
    'bad_endpoint',
    'model_not_found',
    'llm_not_configured',
    'cancelled',
    'service_restarted',
    'job_budget',
})


def _should_rescue_subtitle_analyze_with_local_quick_cut(error: BaseException) -> bool:
    """W5-1: True when a subtitle-route ANALYZE failure is a transient/upstream LLM fault
    that can cleanly salvage deterministic local_quick_cut drafts from an existing input.srt,
    while preserving auth (401/403), billing/quota (402), config, cancellation, and budget contracts."""
    if not isinstance(error, ContentPipelineFailure):
        return False
    stage = str(getattr(error, 'stage', '') or '').strip().upper()
    if stage and stage not in ('ANALYZE', 'HIGHLIGHT', 'PRODUCTION'):
        return False
    direct_code = str(getattr(error, 'code', None) or getattr(error, 'error_code', None) or '').strip().lower()
    upstream_code = str(getattr(error, 'upstream_error_type', None) or '').strip().lower()
    http_status = getattr(error, 'http_status', None)
    if http_status is None:
        attr = getattr(error, 'attribution', None)
        if isinstance(attr, dict):
            http_status = attr.get('http_status')
        elif attr is not None:
            http_status = getattr(attr, 'http_status', None)
    if http_status in (401, 402, 403):
        return False
    if direct_code in _NON_RESCUABLE_SUBTITLE_ANALYZE_CODES or upstream_code in _NON_RESCUABLE_SUBTITLE_ANALYZE_CODES:
        return False
    try:
        from backend.core.upstream_errors import UpstreamErrorType, classify_exception
        classified = classify_exception(error)
        if classified.error_type in {
            UpstreamErrorType.INVALID_KEY,
            UpstreamErrorType.PERMISSION_DENIED,
            UpstreamErrorType.INSUFFICIENT_QUOTA,
            UpstreamErrorType.BAD_ENDPOINT,
        }:
            return False
    except Exception:  # noqa: BLE001
        pass
    return direct_code in _RESCUABLE_SUBTITLE_ANALYZE_CODES or http_status in (429, 500, 502, 503, 504)


def _filter_srt_rows_to_window(rows: list[dict], window: dict | None) -> list[dict]:
    """Filter parsed SRT rows to the user's selected source_window before local slicing."""
    if not rows or not isinstance(window, dict) or window.get('end') is None:
        return rows
    try:
        win_start = float(window.get('start', 0) or 0)
        win_end = float(window['end'])
    except (TypeError, ValueError):
        return rows
    if win_end <= win_start:
        return rows
    from backend.pipeline.quality import to_seconds
    filtered: list[dict] = []
    for row in rows:
        try:
            s = to_seconds(row.get('start_time', 0))
            e = to_seconds(row.get('end_time', 0))
        except Exception:  # noqa: BLE001
            continue
        if e <= win_start or s >= win_end:
            continue
        filtered.append(row)
    return filtered


def _salvage_srt_local_quick_cut_drafts(
    project_id: str,
    video,
    prefs,
    plan: dict,
    source_duration: float,
    *,
    reason: str = 'empty_drafts',
) -> list[dict]:
    """Build deterministic local_quick_cut drafts from input.srt (window-aware),
    falling back to duration-based visual local_quick_cut when SRT is absent or slices empty."""
    _j = jobs_facade()
    window = (plan.get('overrides') or {}).get('source_window')
    srt_candidate = Path(video).parent / 'input.srt'
    drafts: list[dict] = []
    if srt_candidate.is_file():
        try:
            from backend.pipeline import local_fallback_slicer
            from backend.utils.text_processor import TextProcessor
            rows = _filter_srt_rows_to_window(TextProcessor.parse_srt(srt_candidate), window)
            if rows:
                fallback_clips = local_fallback_slicer.slice_locally(rows, video_path=Path(video))
                if fallback_clips:
                    drafts = _j._drafts_from_content_clips(
                        project_id,
                        fallback_clips,
                        prefs,
                        source_duration,
                        window=window,
                        origin='auto-content',
                        include_score=True,
                    )
        except Exception as fb_exc:  # noqa: BLE001
            from backend.core.job_budget import JobDurationExceeded
            from backend.core.project_cancellation import JobStopped, ProjectDeleted, ServiceRestarted
            if isinstance(fb_exc, (JobDurationExceeded, JobStopped, ProjectDeleted, ServiceRestarted)):
                raise
            logger.debug('local_quick_cut SRT rescue skipped on %s (%s): %s', project_id, reason, fb_exc)

    if not drafts and source_duration >= 6.0:
        drafts = _build_visual_local_quick_cut_drafts(project_id, video, prefs, plan)

    if drafts:
        logger.warning(
            'Subtitle route salvaged %d local_quick_cut draft(s) on %s (reason=%s)',
            len(drafts),
            project_id,
            reason,
        )
    return drafts


SUBTITLE_VISUAL_FALLBACK_MESSAGE = '字幕识别暂不可用，已自动切换为画面分析继续制作。'


def _can_fallback_subtitle_to_visual(error: BaseException, plan: dict, video: Path, *, allow_content_goal: bool = False) -> bool:
    """True when a subtitle/ASR failure can cleanly route to multimodal visual analysis instead of failing."""
    _j = jobs_facade()
    from backend.services.studio.planning import VISUAL_MAX_SOURCE_SEC
    code = getattr(error, 'code', None)
    stage = str(getattr(error, 'stage', '') or '').upper()
    eligible_code = (
        code in _j._SUBTITLE_VISUAL_FALLBACK_CODES
        or (stage == 'SUBTITLE' and code in _j._SUBTITLE_STAGE_TRANSIENT_CODES)
    )
    if not eligible_code:
        return False
    analysis_mode = (plan.get('analysis_preferences') or {}).get('analysis_mode') or 'auto'
    if analysis_mode == 'subtitle':
        return False
    source_duration = float(_j.intelligence._probe(video).get('duration') or 0)
    if not (0 < source_duration <= VISUAL_MAX_SOURCE_SEC):
        return False
    if not _j.intelligence.source_frame_analysis_allowed():
        return False
    try:
        return bool(_j.intelligence.ready())
    except Exception as exc:  # noqa: BLE001
        logger.debug('intelligence readiness probe failed (%s)', type(exc).__name__)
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
    _j = jobs_facade()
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
        if len(non_v2) > _j.AUTO_RENDER_LIMIT:
            top_order = sorted(non_v2, key=lambda i: _j._score(picked[i][0]), reverse=True)
            refine_set = set(top_order[:_j.AUTO_RENDER_LIMIT])
        elif v2_verified_indices:
            refine_set = set(non_v2)
        else:
            refine_set = None
        if refine_set is None:
            bounds = _j._complete_thought_bounds(project_id, clip_spans)
        else:
            refined = _j._complete_thought_bounds(project_id, clip_spans, refine_indices=refine_set)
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
    for clip, start, end in _j._distinct_ranges(picked, bounds):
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
                _j.intelligence.validate_scenes([scene], source_duration)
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
            subtitle_mode=prefs.subtitle_mode,
        ).model_dump()
        if include_score:
            row[_j.SCORE_KEY] = _j._score(clip)
        drafts.append(row)
    return drafts


def _can_fallback_visual_to_subtitle(error, video, plan) -> bool:
    """True when a production visual failure can safely degrade to the subtitle analysis route.

    Never masks cancellation, job budget exhaustion, auth/quota/bad-endpoint errors, or silent
    videos lacking an SRT. Also requires either an existing input.srt or ready transcription.
    """
    _j = jobs_facade()
    from backend.core.failure_attribution import ModelResponseInvalid
    from backend.core.job_budget import JobDurationExceeded
    from backend.core.project_cancellation import (
        JobStopped,
        ProjectDeleted,
        ServiceRestarted,
    )
    from backend.core.upstream_errors import UpstreamErrorType, classify_exception
    from backend.services.studio import readiness

    if isinstance(error, (JobStopped, ProjectDeleted, ServiceRestarted, JobDurationExceeded)):
        return False
    # Degrade on visual model / frame / response / truncation / rate-limit / 400 image-unsupported
    # failures, while keeping valid empty visual results (`timeline_empty`) and bare
    # ValueError("没有找到可用镜头") intact so silent-source diagnostics still propagate.
    import json
    from backend.pipeline.failures import PipelineFailure
    _fallback_user_error_codes = {
        'vision_unsupported',
        'rate_limited',
        'model_timeout',
        'timeout',
        'upstream_error',
        'provider_error',
        'model_unavailable',
    }
    direct_err_code = str(getattr(error, 'code', None) or getattr(error, 'error_code', None) or '').strip().lower()
    is_eligible_user_error = isinstance(error, UserFacingError) and direct_err_code in _fallback_user_error_codes
    is_json_parse_value_error = isinstance(error, json.JSONDecodeError) or (
        isinstance(error, ValueError)
        and any(tok in str(error).lower() for tok in ('json', 'empty', 'response', 'parse'))
    )
    if not (
        isinstance(
            error,
            (
                VisionRequestError,
                ModelResponseInvalid,
                _j.intelligence.FrameExtractError,
                TimeoutError,
                PipelineFailure,
            ),
        )
        or is_eligible_user_error
        or is_json_parse_value_error
    ):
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
        probed = _j.intelligence._probe(video) or {}
    except Exception as exc:  # noqa: BLE001
        logger.debug('audio stream probe failed (%s)', type(exc).__name__)
        probed = {}
    if not probed.get('audio'):
        return False
    try:
        asr = readiness.transcription_check() or {}
        return bool(asr.get('ok'))
    except Exception as exc:  # noqa: BLE001
        logger.debug('transcription readiness check failed (%s)', type(exc).__name__)
        return False


def _content_drafts(project_id, plan, video, platforms=()):
    """Create drafts once from the selected content route, before platform derivation."""
    _j = jobs_facade()
    try:
        from backend.services.studio.features import auto_edit_v1_enabled
        state = _j.store.read(project_id) or {}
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
            if not _j._project_has_subtitle(project_id):
                try:
                    from backend.utils.speech_recognizer import (
                        generate_subtitle_for_video,
                    )
                    generate_subtitle_for_video(video, output_path=video.parent / 'input.srt')
                except Exception as asr_exc:  # noqa: BLE001 — keep Auto Edit resilient if ASR unavailable
                    logger.warning('Auto Edit transcription skipped on %s: %s', project_id, asr_exc)
            prefs = Preferences.model_validate(plan['preferences'])
            source_duration = float(plan.get('source_duration') or _j.intelligence._probe(video).get('duration') or 0)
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
                if not _j._can_fallback_subtitle_to_visual(error, plan, video):
                    raise
                logger.info(
                    'Gameplay commentary subtitle failure (%s) on %s; falling back to visual highlight analysis',
                    error.code, project_id,
                )
                route = 'visual'
                prefs = prefs.model_copy(update={'goal': 'highlight'})
        if route == 'subtitle' or prefs.goal == 'content':
          try:
            clips = _j.run_content(project_id, video, min_sec, label) if min_sec else _j.run_content(project_id, video)
          except ContentPipelineFailure as error:
            if _should_rescue_subtitle_analyze_with_local_quick_cut(error):
                source_duration = float(_j.intelligence._probe(video).get('duration') or 0)
                rescued = _salvage_srt_local_quick_cut_drafts(
                    project_id,
                    video,
                    prefs,
                    plan,
                    source_duration,
                    reason=f'analyze_{getattr(error, "code", None) or "provider_error"}',
                )
                if rescued:
                    return rescued
            if not _j._can_fallback_subtitle_to_visual(error, plan, video):
                raise
            logger.info(
                'Subtitle route failure (%s) on %s; falling back to visual highlight analysis',
                error.code, project_id,
            )
            route = 'visual'
            prefs = prefs.model_copy(update={'goal': 'highlight'})
          else:
            source_duration = float(_j.intelligence._probe(video).get('duration') or 0)
            drafts = _j._drafts_from_content_clips(
                project_id,
                clips,
                prefs,
                source_duration,
                window=(plan.get('overrides') or {}).get('source_window'),
                origin='auto-content',
                include_score=True,
            )
            if not drafts:
                # Wave 2 (99% SR): when usable subtitles exist on disk, salvage deterministic
                # local_quick_cut drafts before failing with timeline_empty.
                drafts = _salvage_srt_local_quick_cut_drafts(
                    project_id,
                    video,
                    prefs,
                    plan,
                    source_duration,
                    reason='empty_drafts',
                )
            if not drafts:
                raise UserFacingError('没有提取到可渲染的内容片段，请检查字幕或重新导入', code='timeline_empty')
            return drafts
    if route != 'visual':
        raise UserFacingError('没有可用的自动分析路径，请检查模型设置后重试', code='llm_not_configured')
    if not _j.intelligence.ready():
        raise UserFacingError('请先在设置中配置视觉理解模型', code='llm_not_configured')
    try:
        window = (plan.get('overrides') or {}).get('source_window')
        analyze_kwargs = {'window': window} if isinstance(window, dict) and window.get('end') is not None else {}
        if plan.get('content_type') == 'gameplay' and prefs.goal == 'highlight':
            events, coverage = _j.analyze(video, prefs, gameplay=True, **analyze_kwargs)
        else:
            events, coverage = _j.analyze(video, prefs, **analyze_kwargs)
        drafts = _j.make_drafts(events, prefs, plan.get('overrides', {}).get('instruction', ''), source_duration=_j.intelligence._probe(video).get('duration'))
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
        if not drafts:
            rescued = _build_visual_local_quick_cut_drafts(project_id, video, prefs, plan)
            if rescued:
                plan['degrade_reason'] = 'visual_empty_local_quick_cut_fallback'
                plan['fallback_origin'] = 'local_quick_cut'
                logger.warning(
                    'Visual analysis produced 0 drafts on %s; rescued %d deterministic local_quick_cut draft(s)',
                    project_id,
                    len(rescued),
                )
                return rescued, [event.model_dump() for event in events], {**(coverage or {}), 'rescued': True, 'fallback_origin': 'local_quick_cut'}
    except Exception as error:
        if _j._can_fallback_visual_to_subtitle(error, video, plan):
            logger.warning(
                'Visual analysis failed on %s (%s); automatically falling back to subtitle route',
                project_id,
                type(error).__name__,
            )
            from backend.services.platform_strategy import long_form_minimum
            min_sec, label = long_form_minimum(platforms)
            clips = _j.run_content(project_id, video, min_sec, label) if min_sec else _j.run_content(project_id, video)
            source_duration = float(_j.intelligence._probe(video).get('duration') or 0)
            fallback_drafts = _j._drafts_from_content_clips(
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
        analysis_mode = str(((plan or {}).get('analysis_preferences') or {}).get('analysis_mode') or '').strip().lower()
        if analysis_mode == 'visual' and not isinstance(error, (UserFacingError, VisionRequestError)):
            direct_code = str(getattr(error, 'code', None) or getattr(error, 'error_code', None) or '').strip().lower()
            upstream_code = str(getattr(error, 'upstream_error_type', None) or '').strip().lower()
            if (
                direct_code in ('vision_unsupported', 'invalid_input')
                or upstream_code in ('vision_unsupported', 'provider_model_mismatch')
            ):
                raise UserFacingError(
                    '当前视觉模型不支持图片输入，请在「设置 → 服务商与模型」更换支持画面理解的多模态模型，或提供字幕后改用字幕分析。',
                    code='vision_unsupported',
                ) from error
        if _should_rescue_visual_with_local_quick_cut(error):
            rescued = _build_visual_local_quick_cut_drafts(project_id, video, prefs, plan)
            if rescued:
                plan['degrade_reason'] = 'visual_local_quick_cut_fallback'
                plan['fallback_origin'] = 'local_quick_cut'
                logger.warning(
                    'Visual analysis failed on %s (%s); rescued %d deterministic local_quick_cut draft(s)',
                    project_id,
                    type(error).__name__,
                    len(rescued),
                )
                return rescued, [], {'rescued': True, 'fallback_origin': 'local_quick_cut'}
        raise
    return drafts, [event.model_dump() for event in events], coverage


_NON_RESCUABLE_VISUAL_CODES = frozenset({
    'authentication',
    'insufficient_quota',
    'vision_unsupported',
    'provider_model_mismatch',
    'invalid_input',
    'llm_not_configured',
    'budget_exceeded',
})


_RESCUABLE_VISUAL_CODES = frozenset({
    'invalid_response',
    'upstream_unavailable',
    'provider_error',
    'output_truncated',
    'rate_limited',
    'timeout',
})


def _should_rescue_visual_with_local_quick_cut(error: Exception) -> bool:
    """Rescue transient/malformed/truncated/rate-limited/5xx vision failures with deterministic
    local_quick_cut drafts, while preserving ValueError, auth, quota, cancellation, and vision_unsupported."""
    from backend.core.job_budget import JobDurationExceeded
    from backend.core.project_cancellation import JobStopped, ProjectDeleted, ServiceRestarted
    if isinstance(error, (ValueError, JobDurationExceeded, JobStopped, ProjectDeleted, ServiceRestarted)):
        return False
    direct_code = str(getattr(error, 'code', None) or getattr(error, 'error_code', None) or '').strip().lower()
    upstream_code = str(getattr(error, 'upstream_error_type', None) or '').strip().lower()
    http_status = getattr(error, 'http_status', None)
    if http_status in (401, 402, 403):
        return False
    if direct_code in _NON_RESCUABLE_VISUAL_CODES or upstream_code in _NON_RESCUABLE_VISUAL_CODES:
        return False
    if isinstance(error, TimeoutError):
        return True
    if direct_code in _RESCUABLE_VISUAL_CODES or upstream_code in _RESCUABLE_VISUAL_CODES:
        return True
    return http_status in (429, 500, 502, 503, 504)


def _build_visual_local_quick_cut_drafts(project_id: str, video, prefs, plan: dict) -> list[dict]:
    """Build deterministic highlight drafts from source duration/window when vision model fails."""
    try:
        from backend.services.studio import intelligence as _intel
        info = _intel._probe(video) or {}
        total_dur = float(info.get('duration') or 0.0)
    except Exception:  # noqa: BLE001
        total_dur = 0.0
    if total_dur < 6.0:
        return []
    window = (plan.get('overrides') or {}).get('source_window')
    win_start = 0.0
    win_end = total_dur
    if isinstance(window, dict) and window.get('end') is not None:
        try:
            ws = max(0.0, float(window.get('start', 0.0) or 0.0))
            we = min(total_dur, float(window['end']))
            if we - ws >= 6.0:
                win_start, win_end = ws, we
        except (TypeError, ValueError):
            pass
    span = win_end - win_start
    seg_len = min(45.0, max(15.0, span / 3.0))
    count = 1 if span < 28.0 else min(3, max(2, int(span // seg_len)))
    step = span / count
    base_title = str((plan.get('overrides') or {}).get('title') or Path(video).stem or '精彩片段').strip()[:24]
    drafts: list[dict] = []
    for idx in range(count):
        s = round(win_start + idx * step, 2)
        e = round(min(win_end, s + min(seg_len, step)), 2)
        if e - s < 5.0:
            continue
        drafts.append({
            'id': f'visual_lqc_{idx + 1}',
            'title': f'{base_title} #{idx + 1}' if count > 1 else base_title,
            'aspect': getattr(prefs, 'aspect', 'portrait') or 'portrait',
            'scenes': [{'id': f's{idx + 1}', 'start': s, 'end': e}],
            'origin': 'local_quick_cut',
            'fallback_origin': 'local_quick_cut',
        })
    return drafts


def _source_has_burned_subtitles(project_id, video=None):
    """Detect once per project and cache on the generation; detection failure means 'no'."""
    _j = jobs_facade()
    cached = (_j.store.read(project_id).get('generation') or {}).get('source_has_burned_subtitles')
    if cached is not None:
        return bool(cached)
    try:
        from backend.services.publish_export import _probe
        from backend.services.studio.burned_subtitles import detect
        video = video or _j.source(project_id)
        found, band = detect(video, float(_probe(video).get('duration') or 0))
    except Exception as error:  # noqa: BLE001 - never block output on a heuristic
        logger.warning('Burned subtitle detection failed: %s', type(error).__name__)
        found, band = False, None
    language = _j._burned_caption_language(video, found, (_j.store.read(project_id).get('source_meta') or {}).get('title', ''))
    if language == 'none':
        found, language = False, None  # the vision model saw no captions: the pixel heuristic was fooled by scene text

    def remember(data):
        if data.get('generation') is not None:
            data['generation']['source_has_burned_subtitles'] = found
            if language:
                data['generation']['burned_caption_language'] = language
            if found and band:
                data['generation']['burned_caption_band'] = list(band)
    _j.store.change(project_id, remember)
    return found


def _caption_mask(project_id, strategy_id, *, requested_language=None):
    """The burned caption band to blur out of this version, or None.

    An English platform must not show the source's Chinese (or other non-English) captions
    unless the user explicitly requested a non-English output language: the band is blurred
    and the version is framed and captioned like a caption-free source.
    """
    _j = jobs_facade()
    from backend.services.platform_strategy import platform_strategy
    from backend.services.studio.languages import normalize_language
    generation = _j.store.read(project_id).get('generation') or {}
    band, language = generation.get('burned_caption_band'), generation.get('burned_caption_language')
    if not (generation.get('source_has_burned_subtitles') and band and language and language != 'en'):
        return None
    norm_req = normalize_language(requested_language)
    target_audience = norm_req if norm_req else platform_strategy(strategy_id).audience_language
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
    _j = jobs_facade()
    if not found:
        return None
    from backend.services.studio.languages import normalize_language
    from backend.services.studio.packaging import source_language
    guess = normalize_language(source_language([title])) if title else None
    if not _j.intelligence.source_frame_analysis_allowed():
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
                answer = _j.intelligence.vision_call([{'type': 'text', 'text': _j.BURNED_LANGUAGE_PROMPT}, *frames], {**effective(), 'quick_screening': True})
        raw_lang = str((answer or {}).get('language') or '').strip().lower()
        if raw_lang in ('other', 'none'):
            return raw_lang
        norm_lang = normalize_language(raw_lang)
        return norm_lang if norm_lang else guess
    except Exception as error:  # noqa: BLE001 - fall back to the title's language
        logger.warning('Burned caption language unknown: %s', type(error).__name__)
        return guess
