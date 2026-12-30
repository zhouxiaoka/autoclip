"""Studio speaker framing, layout, audience titles, posts, cover design, AI covers, and packaging."""

import logging
import uuid

from backend.core import llm_usage, project_cancellation
from backend.core.sentry_setup import studio_error_code
from backend.services.studio.jobs_parts._facade import jobs_facade
from backend.services.studio.jobs_parts.state import _tracked
from backend.services.studio.models import Draft

logger = logging.getLogger("backend.services.studio.jobs")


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
    _j = jobs_facade()
    from backend.core.job_budget import ensure_clip_job_budget, pause_clip_job_budget
    ensure_clip_job_budget()
    # Detector installation, frame decoding and face tracking are local work, just like
    # Whisper and encoding. Preserve the remaining request budget even on fallback.
    with pause_clip_job_budget():
        return _j._local_speaker_framing(value, video, window=window, wait_sec=wait_sec, scans=scans, cues=cues)


def _local_speaker_framing(value, video, *, window, wait_sec, scans, cues):
    _j = jobs_facade()
    from backend.services.studio import framing
    deadline = _j.monotonic() + wait_sec
    while not framing.is_installed() and framing.get_status().get('status') == 'installing' and _j.monotonic() < deadline:
        _j.sleep(2)
    if not framing.is_installed():
        return None, 'full_frame_pending'
    from backend.services.publish_export import _probe
    info = _probe(video)
    if not info.get('width') or not info.get('height'):
        return None, 'full_frame'
    from backend.services.studio.models import sanitize_draft_dict

    draft = Draft.model_validate(sanitize_draft_dict({**value, 'aspect': 'portrait', 'layout': 'crop'}))
    # Detection does not depend on the window: one pass serves the interview and podcast crops.
    key = tuple((scene.start, scene.end) for scene in draft.scenes)
    if scans is None or key not in scans:
        from backend.core.project_cancellation import (
            JobStopped,
            ProjectDeleted,
            ServiceRestarted,
        )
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
    has_manual = any(scene.get('framing_source') == 'manual' for scene in result['scenes'])
    has_demo_slide = any(scene.get('has_demo_slide') for scene in result['scenes'])
    if not any(scene.get('faces') for scene in result['scenes']) and not has_manual and not has_demo_slide:
        return None, 'full_frame'
    scenes = []
    for scene in value['scenes']:
        tr = tracks[scene['id']]
        is_manual = (
            tr.get('framing_source') == 'manual'
            or scene.get('framing_source') == 'manual'
            or (bool(scene.get('framing_adjusted')) and (scene.get('crop_x') is not None or bool(scene.get('crop_track'))))
        )
        scenes.append({
            **scene,
            'crop_x': tr['crop_x'],
            'crop_track': tr['crop_track'],
            'framing_source': 'manual' if is_manual else 'auto',
            'framing_adjusted': True if is_manual else False,
            'shot_states': tr.get('shot_states') if tr.get('shot_states') is not None else (scene.get('shot_states') or []),
        })
    return scenes, 'speaker'


INTERVIEW_WINDOW = (1080, 810)  # 4:3 speaker window of the interview template


def _project_strategy(project_id, strategy_id):
    """Visual template is a preference; platform language, dimensions and limits stay intact."""
    _j = jobs_facade()
    from dataclasses import replace

    from backend.services.platform_strategy import platform_strategy
    strategy = platform_strategy(strategy_id)
    style = (_j.store.read(project_id).get('generation') or {}).get('portrait_style', 'auto')
    if style == 'interview' and strategy.aspect == 'portrait':
        return replace(strategy, template='interview_zh', layout='window')
    template = {'podcast': 'podcast_en'}.get(style)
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
    _j = jobs_facade()
    strategy = _j._project_strategy(project_id, strategy_id)
    if strategy.aspect != 'portrait':
        return value, None
    uses_window = strategy.template == 'interview_zh' and getattr(strategy, 'layout', None) == 'window'
    fallback_layout = 'window' if uses_window else 'blur'
    explicit_layout = None
    try:
        explicit_layout = (_j.store.read(project_id).get('generation') or {}).get('portrait_layout')
    except Exception as exc:  # noqa: BLE001 - unit tests without persisted project state
        logger.debug('portrait_layout store read skipped (%s)', type(exc).__name__)
        explicit_layout = None
    if burned and _j._caption_mask(project_id, strategy_id, requested_language=value.get('language')):
        burned = False  # the band is blurred out, so cropping cannot cut captions anyone reads
    if burned:
        plain = [{**scene, 'crop_x': None, 'crop_track': None, 'framing_source': None, 'framing_adjusted': False} for scene in value['scenes']]
        return {**value, 'scenes': plain, 'layout': fallback_layout}, 'full_frame_captions'
    if explicit_layout == 'blur':
        plain = [{**scene, 'crop_x': None, 'crop_track': None, 'framing_source': None, 'framing_adjusted': False} for scene in value['scenes']]
        return {**value, 'scenes': plain, 'layout': 'blur'}, 'full_frame'
    window = None if portrait_crop else (_j.INTERVIEW_WINDOW if uses_window else None)
    key = (tuple((scene['start'], scene['end']) for scene in value['scenes']), window)
    if 'cues' not in cache:
        cache['cues'] = _j._framing_cues(project_id)
    if key not in cache:
        try:
            cache[key] = _j._speaker_framing(value, video, window=window, scans=cache.setdefault('scans', {}), cues=cache['cues'])
        except (project_cancellation.JobStopped, project_cancellation.ProjectDeleted, project_cancellation.ServiceRestarted):
            raise
        except Exception as error:  # noqa: BLE001 - fall back to the full frame rather than fail output
            logger.warning('Speaker framing failed: %s', type(error).__name__)
            _j.capture_studio_exception(error, 'auto_frame')
            cache[key] = (None, 'full_frame')
    scenes, framing = cache[key]
    if scenes is None:
        # Drop tracks inherited from another platform's framing: they were computed for a different window.
        plain = [{**scene, 'crop_x': None, 'crop_track': None, 'framing_source': None, 'framing_adjusted': False} for scene in value['scenes']]
        layout = fallback_layout
        if explicit_layout in ('crop', 'blur'):
            layout = explicit_layout
        elif not uses_window and layout == 'blur':
            # #796: an already-vertical source (height > width) should not get blurred top/bottom
            # bars when no face track is available; keep 'crop' to fill 9:16 cleanly.
            try:
                from backend.services.publish_export import _probe
                info = _probe(video) or {}
                sw, sh = int(info.get('width') or 0), int(info.get('height') or 0)
                if sw > 0 and sh > 0 and sh > sw:
                    layout = 'crop'
            except Exception as exc:  # noqa: BLE001
                logger.debug('portrait source aspect probe skipped (%s)', type(exc).__name__)
        return {**value, 'scenes': plain, 'layout': layout}, framing
    layout = 'crop' if portrait_crop or not uses_window else 'window'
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


def _draft_has_speech_subtitles(value, cache) -> bool:
    """True when the project's SRT cues cover this draft's scenes (non-silent speech clip)."""
    from backend.services.studio import packaging
    entries = (cache or {}).get('entries') or []
    if entries:
        lines = packaging.draft_lines(entries, value.get('scenes') or [])
        if any(str(line.get('text') or '').strip() for line in lines):
            return True
    pkg = value.get('packaging')
    cues = pkg.get('cues') if isinstance(pkg, dict) else getattr(pkg, 'cues', None)
    return bool(
        cues
        and any(
            str((c.get('text') if isinstance(c, dict) else getattr(c, 'text', '')) or '').strip()
            for c in cues
        )
    )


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
    _j = jobs_facade()
    from threading import Lock

    from backend.core.job_budget import (
        JobDurationExceeded,
        clip_step_budget,
        ensure_clip_job_budget,
    )
    from backend.core.project_cancellation import (
        JobStopped,
        ProjectDeleted,
        ServiceRestarted,
    )
    from backend.pipeline.concurrency import map_chunks
    from backend.services.studio import packaging, post_copy
    _j._packaging_inputs(project_id, cache)
    clips = {}
    for strategy_id, value in items:
        clips.setdefault(_j._content_key(value), (value, []))[1].append(strategy_id)
    completed = {}
    completed_lock = Lock()

    def one(entry):
        key, (value, platforms) = entry
        lines = [line['text'] for line in packaging.draft_lines(cache['entries'], value['scenes'])]
        title = ((value.get('packaging') or {}).get('title_lines') and ''.join(value['packaging']['title_lines'])) or value.get('title', '')
        posts = post_copy.build_posts(
            title,
            lines,
            platforms,
            source=cache.get('names', ''),
            burned_language=cache.get('burned_language'),
            requested_language=value.get('language'),
            ui_locale=cache.get('ui_locale'),
        )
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
    _j = jobs_facade()
    from backend.services.obs.billing import is_obs
    if is_obs(project_id):
        return
    from backend.services.studio import publish_kit
    state = _j.store.read(project_id)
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
            publish_kit.design_cover(project_id, _j.source(project_id), draft.model_dump() if hasattr(draft, 'model_dump') else draft,
                                     job_id, variant['strategy_id'], (variant.get('post') or {}).get('title', ''), variant_id=variant['id'])
            designed.append(variant['id'])
        except Exception as error:  # Use the exported video if the original frame is unavailable.
            _j.store.raise_owned_read_error(error)
            try:
                publish_kit.redesign_local_cover(project_id, job_id, variant['strategy_id'],variant_id=variant['id'])
                designed.append(variant['id'])
            except Exception as fallback_error:
                _j.store.raise_owned_read_error(fallback_error)
                logger.warning('Cover design failed: %s / %s', type(error).__name__, type(fallback_error).__name__)
    if designed:
        def mark(data):
            for item in data.get('output_variants', []):
                if item['id'] in designed and item.get('render_job_id') == job_id and item.get('cover') != 'ai':
                    item['cover'] = 'design'
        _j.store.change(project_id, mark)
    for variant in targets:
        try:
            _j.request_ai_cover(project_id, variant['id'], job_id)
        except Exception as error:  # Optional AI cover config/dispatch errors must never fail a completed render.
            from backend.core import project_cancellation
            if isinstance(error, (project_cancellation.ProjectDeleted, project_cancellation.JobStopped)):
                raise
            _j.store.raise_owned_read_error(error)
            logger.warning('Optional AI cover request skipped after render: %s', type(error).__name__)


def request_ai_cover(
    project_id, variant_id, render_job_id=None, *, allow_local=False, options=None, title=None, allow_reference_once=False
):
    """Share one tracked AI task between automatic covers and requests from the output card."""
    _j = jobs_facade()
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
            "instance": _j.store.INSTANCE,
        }
        variant["cover_job"]["reuse"] = bool(render_job_id and not allow_local)
        variant["cover_job"]["allow_reference_once"] = bool(allow_reference_once)
        variant["cover_job"]["design_request"] = signature
        # Legacy records may have no rendered output yet. They have no cover slot to reserve.
        if variant.get("render_job_id") and variant.get("strategy_id"):
            slot = publish_kit.cd_meta_path(project_id, variant["render_job_id"], variant["strategy_id"], variant_id)
            variant["cover_job"]["design_token"] = cb.begin(slot)
        return variant["cover_job"]

    with _j.store.lock:
        claimed = _j.store.change(project_id, claim)
        if not claimed:
            return None
        if claimed["job_id"] == job_id:
            try:
                mode = "ai" if use_model else "local"
                _j.cover_executor.submit(
                    _j._ai_cover_job,
                    project_id,
                    variant_id,
                    job_id,
                    mode=mode,
                    _io_receipt=("cover", variant_id, job_id),
                )
            except Exception as error:  # noqa: BLE001 - preserve the ready video and designed cover
                _j.store.remember_submission_rejection(
                    project_id, ("cover", variant_id, job_id), error_code=studio_error_code(error)
                )
                logger.warning("AI cover dispatch failed: %s", type(error).__name__)
                _j._update_cover_job(
                    project_id, variant_id, job_id, status="failed", error="AI 封面任务未能启动，请重试"
                )
        return _j.ai_cover_status(project_id, variant_id)


def ai_cover_status(project_id, variant_id):
    _j = jobs_facade()
    variant = next((item for item in _j.store.read(project_id)['output_variants'] if item['id'] == variant_id), None)
    if variant is None or not variant.get('cover_job'):
        raise FileNotFoundError('封面任务不存在')
    return {
        key: value
        for key, value in variant['cover_job'].items()
        if key not in ('instance', 'design_request', 'design_token', 'reuse', 'allow_reference_once')
    }


def _update_cover_job(project_id, variant_id, job_id, *, cover_kind='ai', **values):
    _j = jobs_facade()
    def update(data):
        variant = next(item for item in data['output_variants'] if item['id'] == variant_id)
        job = variant.get('cover_job') or {}
        if job.get('job_id') == job_id:
            job.update(values)
            if values.get('status') == 'completed' and job.get('render_job_id', variant.get('render_job_id')) == variant.get('render_job_id'):
                variant['cover'] = cover_kind
    _j.store.change(project_id, update)


@_tracked('ai_cover')
def _ai_cover_job(project_id, variant_id, job_id, *, mode="ai"):
    _j = jobs_facade()
    from backend.services.studio import publish_kit

    made = False
    cover_kind = "ai"
    try:
        _j._update_cover_job(project_id, variant_id, job_id, status="running")
        variant = next(
            item for item in _j.store.read(project_id).get("output_variants", []) if item["id"] == variant_id
        )
        task = variant.get("cover_job") or {}
        if task.get("job_id") != job_id:
            return
        render_id = task.get("render_job_id", variant.get("render_job_id"))
        strategy_id = variant.get("strategy_id")
        if not render_id or not strategy_id or render_id != variant.get("render_job_id"):
            _j._update_cover_job(project_id, variant_id, job_id, status="failed", error="成片版本缺少可用的渲染记录")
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
        _j.store.raise_owned_read_error(error)
        logger.warning("AI cover job failed: %s", type(error).__name__)
        made = False
    _j._update_cover_job(
        project_id,
        variant_id,
        job_id,
        cover_kind=cover_kind,
        **({"status": "completed"} if made else {"status": "failed", "error": "AI 封面未生成，已保留原封面"}),
    )


def update_post(project_id, variant_id, post):
    """Save the user's edited copy for one variant (limits re-applied)."""
    _j = jobs_facade()
    from backend.services.studio import post_copy
    from backend.services.studio.models import PostCopy
    state = _j.store.read(project_id)
    variant = next((item for item in state.get('output_variants', []) if item['id'] == variant_id), None)
    if not variant:
        raise FileNotFoundError('成片版本不存在')
    rules = post_copy.RULES.get(variant['strategy_id'], post_copy.RULES['original'])
    clean = PostCopy(title=post_copy._fit(post_copy._clean(post.title), rules.title_max) or variant.get('post', {}).get('title', ''),
                     description=post_copy._fit(post_copy._clean(post.description), rules.description_max),
                     tags=post_copy._tags(post.tags, rules)).model_dump()
    _j.store.change(project_id, lambda data: next(item for item in data['output_variants'] if item['id'] == variant_id).update(post=clean))
    return clean


def _packaging_inputs(project_id, cache):
    """Subtitle rows and listing names shared by every packaging call of one batch."""
    _j = jobs_facade()
    if 'entries' not in cache:
        from backend.services.publish_export import _load_srt_entries
        try:
            cache['entries'] = _load_srt_entries(project_id)
        except Exception as exc:  # noqa: BLE001 - no subtitles: packaging falls back to the title only
            logger.debug('packaging subtitle load skipped (%s)', type(exc).__name__)
            cache['entries'] = []
        state = _j.store.read(project_id)
        meta = state.get('source_meta') or {}
        cache['names'] = f"{meta.get('title', '')} {meta.get('channel', '')}"
        cache['burned_language'] = (state.get('generation') or {}).get('burned_caption_language')
        cache['ui_locale'] = (
            (state.get('plan') or {}).get('overrides', {}).get('ui_locale')
            or (state.get('generation') or {}).get('ui_locale')
        )
        cache['gameplay'] = (state.get('plan') or {}).get('content_type') == 'gameplay'


def _prefetch_packaging(project_id, items, burned, cache):
    """Run the packaging model calls of a batch side by side (one per distinct content and template).

    Keep completed packages when the optional phase expires; remaining drafts use
    deterministic fallback captions so model formatting cannot block rendering.
    """
    _j = jobs_facade()
    from backend.core.job_budget import (
        JobDurationExceeded,
        clip_step_budget,
        ensure_clip_job_budget,
    )
    from backend.pipeline.concurrency import map_chunks
    from backend.services.studio import packaging
    _j._packaging_inputs(project_id, cache)  # load shared inputs once, before the threads
    first = {}
    for strategy_id, value in items:
        strategy = _j._project_strategy(project_id, strategy_id)
        key = (
            tuple((scene['start'], scene['end']) for scene in value['scenes']),
            strategy.template,
            strategy.audience_language,
            value.get('language') or 'source',
        )
        first.setdefault(key, (strategy_id, value))
    def one(item):
        ensure_clip_job_budget()
        return _j._apply_packaging(project_id, item[1], item[0], burned, cache)

    try:
        with clip_step_budget(packaging.PACKAGING_BUDGET_SEC, reserve_seconds=30):
            map_chunks(one, first.values(), stop_on_error=True)
    except JobDurationExceeded:
        ensure_clip_job_budget()  # expiration of the whole job is still terminal
        logger.warning('Packaging step timed out; keeping completed packages and available source captions')
        for strategy_id, value in first.values():
            _j._apply_packaging(project_id, value, strategy_id, burned, cache, allow_model=False)


def _apply_packaging(project_id, value, strategy_id, burned, cache, *, allow_model=True):
    """Attach template packaging (title, captions, nameplates, tags) for vertical templates.

    One model call per scene set and template; every vertical platform of the same audience
    reuses it. Only the subtitle rows this draft uses are sent.
    """
    _j = jobs_facade()
    strategy = _j._project_strategy(project_id, strategy_id)
    mask = _j._caption_mask(project_id, strategy_id, requested_language=value.get('language')) if burned else None
    value = {**{key: item for key, item in value.items() if key != 'caption_mask'}, **({'caption_mask': mask} if mask else {})}
    if mask:
        burned = False
    if strategy.template not in ('interview_zh', 'podcast_en'):
        return {key: item for key, item in value.items() if key != 'packaging'}  # never inherit another template's packaging
    from backend.services.studio import packaging
    _j._packaging_inputs(project_id, cache)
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
    """Trim a draft to the platform's hard length limit at the last complete sentence end.

    Uses the unified ``SpeechUnit`` boundary verifier so platform-capped clips (e.g.
    YouTube Shorts) prefer a real sentence boundary instead of a mid-clause SRT row edge,
    degrading explicitly to ``unverified`` when transcript evidence is missing.
    Returns (draft, trimmed_to_seconds_or_None).
    """
    limit = strategy.max_duration_sec
    scenes = value.get('scenes', [])
    if not limit or sum(s['end'] - s['start'] for s in scenes) <= limit:
        return value, None
    rows = []
    try:
        from backend.services.publish_export import _load_srt_entries, to_seconds
        from backend.services.studio import boundaries
        entries = _load_srt_entries(project_id)
        rows = boundaries.rows_from_entries(entries)
        if not rows and entries:
            # Minimal or textless SRT entries still carry valid cue end timestamps.
            rows = sorted(
                (to_seconds(e.get('start_time') or '00:00:00,000'), to_seconds(e['end_time']), '')
                for e in entries if e.get('end_time')
            )
    except Exception as exc:  # noqa: BLE001 - no subtitles: fall back to an exact cut
        logger.debug('subtitle boundary load skipped (%s)', type(exc).__name__)
        rows = []
    from backend.services.studio.speech_unit import verify_clip_boundary
    remaining, kept = float(limit), []
    for scene in scenes:
        length = scene['end'] - scene['start']
        if length <= remaining:
            kept.append(scene)
            remaining -= length
            if remaining <= 0:
                break
            continue
        contract = verify_clip_boundary(
            scene['start'],
            scene['end'],
            rows,
            max_duration=remaining,
        )
        kept.append({**scene, 'end': contract.end})
        break
    return {**value, 'scenes': kept}, limit
