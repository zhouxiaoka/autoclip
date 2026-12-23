"""Studio draft export dispatch, render fallback, error sanitization, and ffmpeg render worker."""

import logging
import re
import uuid

from backend.core import llm_usage, project_cancellation
from backend.core.failure_codes import UserFacingError, user_visible_error
from backend.core.sentry_setup import studio_error_code
from backend.services.studio.jobs_parts._facade import jobs_facade
from backend.services.studio.jobs_parts.state import _tracked
from backend.services.studio.models import Draft
from backend.services.studio.templates import registry as template_registry

logger = logging.getLogger("backend.services.studio.jobs")


def export(project_id, draft, *, brand_outro=False, _variant_identity=None, html_template=None, html_fallback=None, safe_area='xiaohongshu', requested_template=None, clean_source=False):
    _j = jobs_facade()
    from backend.services.output_branding import load_settings
    brand_outro = False if clean_source else bool(brand_outro and load_settings().enabled)
    from backend.services.studio.template_choice import recorded_style
    style = recorded_style(None if clean_source else html_template, None if clean_source else requested_template)
    job = {'job_id': uuid.uuid4().hex, 'status': 'queued', 'percent': 0, 'draft_id': draft.id, 'title': draft.title, 'revision': draft.revision, 'brand_outro': brand_outro, 'clean_source': bool(clean_source), 'created_at': _j.store.now(), 'instance': _j.store.INSTANCE, 'snapshot': draft.model_dump(), **style}
    if not clean_source and template_registry.is_html_template(html_template) and template_registry.is_html_template(style['template']):
        job['html_template'] = html_template
        job['html_safe_area'] = safe_area
    elif not clean_source and html_fallback in ('rank', 'aspect_mismatch'):
        job['html_fallback'] = html_fallback
        if html_fallback == 'aspect_mismatch':
            job['template'] = 'classic'
        if template_registry.is_html_template(requested_template):
            job['requested_template'] = requested_template
    if _variant_identity is not None:
        job['variant_links'] = [list(_variant_identity)]
    def _completed_output_reusable(candidate) -> bool:
        if candidate.get('status') != 'completed':
            return False
        raw_out = candidate.get('output_path') or candidate.get('file_path') or ''
        if not raw_out:
            return False
        try:
            from pathlib import Path as _Path
            out_path = _Path(raw_out)
            return out_path.is_file() and out_path.stat().st_size >= 1024
        except OSError:
            return False

    def same_render(candidate):
        status = candidate.get('status')
        if status not in ('queued', 'running') and not _completed_output_reusable(candidate):
            return False
        if candidate.get('draft_id') != draft.id:
            return False
        if candidate.get('brand_outro', False) != brand_outro:
            return False
        if bool(candidate.get('clean_source', False)) != bool(clean_source):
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
    with _j.store.lock:
        added = _j.store.change(project_id, add)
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
                _j.render_executor.submit(
                    _j._render, project_id, draft, job['job_id'],
                    _io_receipt=('render', job['job_id']), **render_kwargs,
                )
            except Exception as error:
                logger.warning('Studio export dispatch failed: %s', type(error).__name__)
                _j.capture_studio_exception(error, 'dispatch')
                _j.store.mark_worker_error_reported()
                _j.store.remember_submission_rejection(project_id, ('render', job['job_id']), error_code=studio_error_code(error))
                message = '导出任务未能启动，请重试；已有成片已保留'
                code = studio_error_code(error)
                def failed(data):
                    next(j for j in data['jobs'] if j['job_id'] == job['job_id']).update(status='failed', error=message, error_code=code)
                _j.store.change(project_id, failed)
                raise UserFacingError(message) from None
        return {k: v for k, v in added.items() if k not in ('instance', 'snapshot', 'variant_links')}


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
    _j = jobs_facade()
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
    if isinstance(error, UserFacingError) and error.code == 'validation' and draft.remix_limit_seconds:
        return False  # Dropping subtitles or branding cannot fix a quote selection over budget.
    return _j._has_render_complexity(draft, render_kwargs)


def _is_transient_render_error(error: BaseException) -> bool:
    """Transient file-lock / I/O / subprocess timeout errors eligible for one bounded render retry."""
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


def _clip_aligned_subtitle(source_srt, draft: Draft, destination):
    """Map source-timeline cues onto the concatenated, frame-aligned scene timeline."""
    import pysrt

    try:
        from backend.services.studio.subtitle_codec import (
            SUBTITLE_GENERATED_MAX_BYTES,
            read_subtitle,
        )

        inspection = read_subtitle(source_srt, max_bytes=SUBTITLE_GENERATED_MAX_BYTES)
        subtitles = pysrt.from_string(inspection.canonical_bytes.decode("utf-8"))
    except Exception:
        return None
    from backend.services.studio.audio import scene_duration
    from backend.services.studio.packaging_render import timeline
    from backend.services.studio.caption_layout import strip_non_speech_tags

    scenes = timeline(draft.scenes)
    if not scenes or (scenes[-1][2] + scenes[-1][1] - scenes[-1][0]) <= 0:
        return None
    rows = []
    for subtitle in subtitles:
        cue_start = subtitle.start.ordinal / 1000
        cue_end = subtitle.end.ordinal / 1000
        for scene, (scene_start, scene_end, offset) in zip(draft.scenes, scenes):
            start = max(cue_start, scene_start)
            # ``timeline`` advances by the frame-rounded scene duration while
            # retaining the unrounded source end. Clamp mapped cue ends to the
            # same boundary so the next scene starts exactly where this ends.
            end = min(cue_end, scene_end, scene_start + scene_duration(scene))
            if end - start < 0.04:
                continue
            text = strip_non_speech_tags(subtitle.text)
            if not text:
                continue
            rows.append(
                pysrt.SubRipItem(
                    index=0,
                    start=pysrt.SubRipTime(milliseconds=round((offset + start - scene_start) * 1000)),
                    end=pysrt.SubRipTime(milliseconds=round((offset + end - scene_start) * 1000)),
                    text=text,
                )
            )
    if not rows:
        return None
    rows.sort(key=lambda item: (item.start.ordinal, item.end.ordinal))
    for index, row in enumerate(rows, start=1):
        row.index = index
    destination.parent.mkdir(parents=True, exist_ok=True)
    pysrt.SubRipFile(items=rows).save(str(destination), encoding="utf-8")
    return destination


def _clip_first_usable_subtitle(source_candidates, draft: Draft, destination):
    """Clip the first existing source subtitle that maps to usable cues."""
    for candidate in source_candidates:
        if not candidate.is_file():
            continue
        clipped = _clip_aligned_subtitle(candidate, draft, destination)
        if clipped is not None:
            return clipped
    return None


@_tracked('render')
def _render(project_id, draft, job_id, *, brand_outro=False, html_template=None, html_fallback=None, safe_area='xiaohongshu', requested_template=None):
    _j = jobs_facade()
    from backend.core.job_budget import suspend_clip_job_budget
    started = _j.monotonic()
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
        _j.store.change(project_id, mutate)

    def report_progress(p):
        try:
            update(percent=p)
        except (project_cancellation.JobStopped, project_cancellation.ProjectDeleted, FileNotFoundError):
            raise
        except (OSError, TimeoutError, _j.store.LockTimeout) as err:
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
            features = (_j.store.read(project_id).get('generation') or {}).get('features')
        except Exception as exc:
            logger.debug('render features lookup skipped (%s)', type(exc).__name__)
            features = None
        with llm_usage.timed('render'):
            from backend.core.memory_guard import is_memory_constrained
            if is_memory_constrained():
                import gc
                gc.collect()
                logger.info('Low-memory render guard active on %s/%s; reclaimed memory before render', project_id, job_id)
            render_kwargs = {'brand_outro': brand_outro}
            if html_template:
                render_kwargs.update(html_template=html_template, features=features, safe_area=safe_area)
            elif html_fallback:
                render_kwargs.update(html_fallback=html_fallback, features=features)
                if template_registry.is_html_template(requested_template):
                    render_kwargs['requested_template'] = requested_template
            try:
                result = _j.render_draft(
                    project_id, _j.source(project_id), draft, job_id, report_progress,
                    **render_kwargs,
                )
            except Exception as first_error:
                if _j._is_transient_render_error(first_error):
                    logger.warning('Studio render transient failure (%s); retrying once', type(first_error).__name__)
                    import time
                    time.sleep(0.5)
                    project_cancellation.checkpoint(project_id)
                    try:
                        result = _j.render_draft(
                            project_id, _j.source(project_id), draft, job_id, report_progress,
                            **render_kwargs,
                        )
                    except Exception as second_error:
                        if not _j._is_plain_fallback_eligible(second_error, draft, render_kwargs):
                            raise
                        logger.warning(
                            'Studio render still failed after transient retry (%s); retrying plain safe clip',
                            type(second_error).__name__,
                        )
                        project_cancellation.checkpoint(project_id)
                        plain_draft = _j._build_plain_fallback_draft(draft)
                        result = _j.render_draft(
                            project_id, _j.source(project_id), plain_draft, job_id, report_progress,
                            brand_outro=False,
                        )
                        if isinstance(result, dict):
                            warnings = list(result.get('warnings') or [])
                            note = '部分特效或包装渲染失败，已自动降级为纯净成片导出'
                            if note not in warnings:
                                warnings.append(note)
                            result = {**result, 'warnings': warnings, 'degraded_plain_render': True}
                elif _j._is_plain_fallback_eligible(first_error, draft, render_kwargs):
                    logger.warning(
                        'Studio clip render failed (%s); retrying once with plain safe clip fallback',
                        type(first_error).__name__,
                    )
                    project_cancellation.checkpoint(project_id)
                    plain_draft = _j._build_plain_fallback_draft(draft)
                    result = _j.render_draft(
                        project_id, _j.source(project_id), plain_draft, job_id, report_progress,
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
        elapsed = round((_j.monotonic() - started) * 1000)
        try:
            from backend.services import labs_settings
            from backend.services.studio.motion_spec_v3 import motion_spec_v3_enabled
            from backend.services.studio.packaging_plan import PackagingPlanResolver

            _am_enabled = bool(labs_settings.is_automotion_enabled())
            _tpl_policy = None
            if html_template and template_registry.is_html_template(html_template):
                try:
                    _loaded_tpl = template_registry.get_loaded(html_template)
                    if _loaded_tpl is not None:
                        _tpl_policy = getattr(_loaded_tpl.spec, 'motion_policy', None)
                except Exception:
                    _tpl_policy = None
            post_plan = PackagingPlanResolver.from_render_result(
                result,
                html_template=html_template,
                aspect=getattr(draft, 'aspect', None),
                subtitles_enabled=bool(getattr(draft, 'subtitles', True)),
                motion_v3_enabled=bool(features and motion_spec_v3_enabled(features)),
                automotion_enabled=_am_enabled,
                template_motion_policy=_tpl_policy,
            )
            if post_plan.allow_automotion:
                from backend.services.studio.automotion.studio_bridge import (
                    apply_automotion_post_packaging,
                )
                out_mp4 = _j.store.directory(project_id) / 'output' / 'studio' / f'{job_id}.mp4'
                if out_mp4.is_file():
                    srt_candidate = None
                    try:
                        from backend.services.studio import source_resolver

                        # Prefer clip-aligned / LLM-corrected / bilingual SRT over raw ASR input.srt.
                        # Resolve linked project sources without assuming raw/input.* exists.
                        src_video = _j.source(project_id)
                        aligned_candidates = [
                            out_mp4.with_suffix('.bilingual.srt'),
                            out_mp4.with_suffix('.srt'),
                        ]
                        source_candidates = []
                        if src_video is not None:
                            source_candidates.extend([
                                src_video.parent / 'bilingual.srt',
                                src_video.parent / 'polished.srt',
                                src_video.parent / 'translated.srt',
                            ])
                        resolved_subtitle = source_resolver.resolve_subtitle(project_id, src_video)
                        if resolved_subtitle is not None:
                            source_candidates.append(resolved_subtitle)
                        srt_candidate = next((p for p in aligned_candidates if p.is_file()), None)
                        if srt_candidate is None:
                            destination = (
                                _j.store.directory(project_id)
                                / 'output'
                                / 'studio'
                                / f'.automotion_{job_id}'
                                / 'source-clip.srt'
                            )
                            srt_candidate = _clip_first_usable_subtitle(
                                source_candidates, draft, destination
                            )
                    except Exception as exc:
                        logger.debug('automotion subtitle lookup skipped (%s)', type(exc).__name__)
                        srt_candidate = None
                    am_work_dir = _j.store.directory(project_id) / 'output' / 'studio' / f'.automotion_{job_id}'
                    _, am_meta = apply_automotion_post_packaging(
                        out_mp4,
                        srt_candidate,
                        title=str(getattr(draft, 'title', '') or ''),
                        language=str(getattr(draft, 'language', '') or ''),
                        work_dir=am_work_dir,
                        burn_captions=post_plan.burn_automotion_captions,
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

                    _j.store.change(project_id, _record_am_flags)
        except Exception as am_err:  # noqa: BLE001 - silent fail-safe, never fail _render
            logger.warning('AutoMotion post-packaging hook failed (%s); preserving clean render', type(am_err).__name__)
            try:
                def _record_am_fallback(data):
                    for section_key in ('generation', 'analysis'):
                        sec = data.get(section_key)
                        if isinstance(sec, dict):
                            sec['automotion_enabled'] = True
                            sec['automotion_fallback'] = True

                _j.store.change(project_id, _record_am_fallback)
            except Exception as exc:  # noqa: BLE001
                logger.debug('automotion fallback state stamp skipped (%s)', type(exc).__name__)
        if isinstance(result, dict) and result.get('template_render'):
            from backend.services.studio.template_telemetry import (
                host_facts,
                render_event,
            )
            # duration_ms on the event is the overlay's own time. The job record keeps the whole render.
            result = {**result, 'template_render': render_event({**host_facts(), **result['template_render']})}
        preview_metadata = {}
        if isinstance(result, dict) and 'preview_timeline' in result:
            result = dict(result)
            preview_metadata['preview_timeline'] = result.pop('preview_timeline')
        update(status='completed', percent=100, result=result, cover_pending=True, duration_ms=elapsed, **preview_metadata)
        render_saved = True
        try:
            _j._design_covers(project_id, draft, job_id)
        finally:
            # The video is already saved. Clearing this flag must not die on the cap.
            with suspend_clip_job_budget():
                update(cover_pending=False)
        _j._sync_variant_status(project_id, job_id, 'completed')
        _schedule_qa()
    except project_cancellation.JobStopped:
        if render_saved:
            with suspend_clip_job_budget():
                _j._sync_variant_status(project_id, job_id, 'completed')
            return
        with project_cancellation.record_stop():
            try:
                update(status='cancelled', error_code='cancelled', duration_ms=round((_j.monotonic() - started) * 1000))
                _j._sync_variant_status(project_id, job_id, 'cancelled')
            except (FileNotFoundError, project_cancellation.ProjectDeleted):
                pass
        return
    except Exception as error:
        detail = _j._sanitize_render_error_detail(error)
        if detail:
            logger.warning('Studio render failed (%s): %s', type(error).__name__, detail)
        else:
            logger.warning('Studio render failed: %s', type(error).__name__)
        _j.capture_studio_exception(error, 'render')
        _j.store.mark_worker_error_reported()
        if render_saved:
            # Optional cover/index work cannot revoke an already committed video.
            with suspend_clip_job_budget():
                _j._sync_variant_status(project_id, job_id, 'completed')
            _schedule_qa()
            return
        try:
            message = user_visible_error(error)
            with suspend_clip_job_budget():
                update(status='failed', error=message, error_code=studio_error_code(error), duration_ms=round((_j.monotonic() - started) * 1000))
                _j._sync_variant_status(project_id, job_id, 'failed', message)
        except FileNotFoundError:
            pass
    finally:
        if render_saved:
            _j.store.mark_render_finished(project_id, job_id)


def export_variant(variants, draft_id: str, *, variant_id: str | None = None, revision: int | None = None, aspect: str | None = None):
    """The output row whose template this draft export should keep.

    Several platform rows can share one draft. A named id wins. Otherwise one
    row, the row at this revision, or the row whose strategy matches the draft
    aspect. Differing templates without an id are not guessed from list order.
    """
    _j = jobs_facade()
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
    styles = {_j.template_export_kwargs(item).get('html_template') for item in pool}
    if len(styles) <= 1:
        return pool[0]
    return None


def apply_layered_cutaway_hook(
    *,
    live_plate_path,
    output_path,
    intervals,
    clock,
    stage: str = 'packaged',
    caption_owner: str = 'html_template',
    enabled: bool = False,
    caption_pass_fn=None,
    final_output_path=None,
    ffmpeg_bin: str | None = None,
):
    """Pre-caption `layered` live-plate substitution hook for Studio export (`autoclip.motion/0.1`).

    - Strictly distinguishes `stage="layered"` (clean pre-caption plate) from `stage="packaged"`
      (legacy flat MP4, live-only; never relabeled as `layered`).
    - Default OFF (`enabled=False`): zero silent enhancement and zero impact on main render SR.
    - When `caption_pass_fn` is provided, invokes the single `caption_owner` pass exactly once
      on the resulting plate (either substituted cutaway plate or preserved/fallback live plate).
    """
    from pathlib import Path as _Path

    from backend.services.studio.automotion.studio_bridge import (
        CutawayInterval,
        LayeredFrameClock,
        apply_layered_cutaway_before_captions,
        compose_layered_with_single_caption_pass,
    )

    normalized_stage = 'layered' if stage == 'layered' else 'packaged'
    if isinstance(clock, dict):
        clock_obj = LayeredFrameClock(
            fps_num=int(clock['fps_num']),
            fps_den=int(clock['fps_den']),
            frames=int(clock['frames']),
            width=int(clock['width']),
            height=int(clock['height']),
        )
    else:
        clock_obj = clock

    parsed_intervals = []
    for item in intervals or ():
        if isinstance(item, CutawayInterval):
            parsed_intervals.append(item)
        elif isinstance(item, dict):
            parsed_intervals.append(
                CutawayInterval(
                    start_frame=int(item['start']),
                    end_frame=int(item['end']),
                    video_path=_Path(item['video_path']),
                    shot_id=str(item.get('shot') or ''),
                    asset_ref=str(item.get('asset_ref') or ''),
                    action_id=str(item.get('action_id') or ''),
                )
            )

    if caption_pass_fn is not None:
        return compose_layered_with_single_caption_pass(
            live_plate_path=live_plate_path,
            substituted_plate_path=output_path,
            final_output_path=final_output_path or output_path,
            intervals=parsed_intervals,
            clock=clock_obj,
            caption_pass_fn=caption_pass_fn,
            stage=normalized_stage,
            caption_owner=caption_owner,
            enabled=bool(enabled),
            ffmpeg_bin=ffmpeg_bin,
        )
    return apply_layered_cutaway_before_captions(
        live_plate_path=live_plate_path,
        output_path=output_path,
        intervals=parsed_intervals,
        clock=clock_obj,
        stage=normalized_stage,
        caption_owner=caption_owner,
        enabled=bool(enabled),
        ffmpeg_bin=ffmpeg_bin,
    )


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
