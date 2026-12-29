"""Expose a completed immutable Studio export to the shared publishing workflow."""
import math
import re
from functools import lru_cache
from pathlib import Path

from backend.core.failure_codes import UserFacingError
from backend.pipeline.quality import to_srt_time
from backend.services.studio import store

PREFIX = 'studio-'

def export_post(job):
    return job.get('post') or {'title': job['title'], 'description': (job.get('snapshot') or {}).get('hook') or '', 'tags': []}


def export_cover_file(project_id, job):
    result = job.get('result') or {}
    slot = 'douyin' if (result.get('height') or 0) > (result.get('width') or 0) else 'bilibili'
    from backend.services.cover_brief import stored_path
    root = store.directory(project_id) / 'output' / 'covers' / (PREFIX + job['job_id'])
    return stored_path(root / (slot + '.json'), root / (slot + '.jpg'))


@lru_cache(maxsize=64)
def _probe_legacy_source(path: Path, size: int, modified_ns: int) -> dict:
    from backend.services.publish_export import _probe
    info = _probe(path)
    if not info:
        raise LookupError('Source video could not be probed')
    return info


def _legacy_source_info(project_id):
    from backend.services.studio import jobs

    try:
        path = jobs.source(project_id)
        stat = path.stat()
        return _probe_legacy_source(path, stat.st_size, stat.st_mtime_ns)
    except (OSError, ValueError, LookupError):
        return {}


def _legacy_preview_timeline(project_id, job, source_info=None):
    from backend.services.studio.models import Scene
    from backend.services.studio.packaging_render import timeline
    from backend.services.studio.render import clamp_scenes_to_video_stream

    snapshot = job.get('snapshot') or {}
    try:
        scenes = [
            Scene(id=f'preview-{index}', start=scene['start'], end=scene['end'])
            for index, scene in enumerate(snapshot.get('scenes') or [])
        ]
    except (KeyError, TypeError, ValueError):
        return []
    if not scenes:
        return []
    info = source_info() if source_info else _legacy_source_info(project_id)
    return timeline(clamp_scenes_to_video_stream(scenes, info))


def public_jobs(project_id, jobs):
    # Reuse a failed probe for this workspace response only. A later refresh can retry.
    @lru_cache(maxsize=1)
    def source_info():
        return _legacy_source_info(project_id)

    return [public_job(project_id, job, source_info=source_info) for job in jobs]


def public_job(project_id, job, *, source_info=None):
    public = {k: v for k, v in job.items() if k not in ('instance', 'snapshot')}
    if job.get('status') == 'completed' and re.fullmatch(r'[a-f0-9]{32}', job['job_id']):
        public['post'] = export_post(job)
        result = job.get('result') or {}
        spans = job.get('preview_timeline') or result.get('preview_timeline') or _legacy_preview_timeline(project_id, job, source_info)
        if spans:
            public['preview_timeline'] = spans
        if 'preview_timeline' in result:
            public['result'] = {key: value for key, value in result.items() if key != 'preview_timeline'}
        try:
            public['cover_revision'] = str(export_cover_file(project_id, job).stat().st_mtime_ns)
        except FileNotFoundError:
            pass
    return public


def completed_job(state, job_id):
    if not re.fullmatch(r'[a-f0-9]{32}', job_id):
        raise FileNotFoundError('无效的成片引用')
    job = next((j for j in state['jobs'] if j['job_id'] == job_id), None)
    if not job or job.get('status') != 'completed':
        raise FileNotFoundError('成片尚未完成或不存在，请先导出')
    return job


def save_export_post(project_id, job_id, post):
    def save(state):
        job = completed_job(state, job_id)
        if not post.title.strip():
            raise ValueError('标题不能为空')
        job['post'] = post.model_dump()
        return job['post']
    return store.change(project_id, save)


def active_variant_job_id(project_id: str, data: dict, variant: dict) -> str:
    """Return the active MP4 job_id for a variant: enhanced when active & valid on disk, else render_job_id."""
    base_job_id = str(variant.get('render_job_id') or '').strip()
    am = variant.get('automotion_beta')
    if (
        isinstance(am, dict)
        and am.get('status') == 'enhanced'
        and am.get('active_version') == 'enhanced'
    ):
        enh_id = str(am.get('enhanced_job_id') or '').strip()
        if enh_id and re.fullmatch(r'[a-f0-9]{32}', enh_id):
            enh_job = next(
                (j for j in (data.get('jobs') or []) if isinstance(j, dict) and j.get('job_id') == enh_id),
                None,
            )
            if enh_job and enh_job.get('status') == 'completed':
                enh_mp4 = store.directory(project_id) / 'output' / 'studio' / f'{enh_id}.mp4'
                if enh_mp4.is_file() and enh_mp4.stat().st_size > 0:
                    return enh_id
    return base_job_id


def output_variant_meta(project_id: str, variant_id: str):
    """Resolve a completed automatic output variant (using active enhanced MP4 when selected) without re-exporting."""
    data = store.read(project_id)
    variant = next((item for item in data.get('output_variants', []) if item.get('id') == variant_id), None)
    if not variant or variant.get('status') != 'completed' or not variant.get('render_job_id'):
        raise FileNotFoundError('成片版本尚未完成或不存在')
    render_job_id = variant['render_job_id']
    active_job_id = active_variant_job_id(project_id, data, variant)
    job = completed_job(data, active_job_id)
    snapshot = job.get('snapshot') if isinstance(job.get('snapshot'), dict) else {}
    if not snapshot and active_job_id != render_job_id:
        orig_job = next((j for j in data.get('jobs', []) if j.get('job_id') == render_job_id), None)
        snapshot = orig_job.get('snapshot') if isinstance(orig_job, dict) and isinstance(orig_job.get('snapshot'), dict) else {}
    pkg_audience = (snapshot.get('packaging') or {}).get('audience_language') if isinstance(snapshot.get('packaging'), dict) else None
    if not pkg_audience:
        from backend.services.platform_strategy import platform_strategy
        from backend.services.studio.packaging import effective_audience_language, source_language
        src_lang = source_language([str(snapshot.get('title') or ''), str(snapshot.get('hook') or '')])
        burned_lang = (data.get('generation') or {}).get('burned_caption_language') if isinstance(data.get('generation'), dict) else None
        pkg_audience = effective_audience_language(
            platform_strategy(variant['strategy_id']).audience_language,
            src_lang,
            burned_language=burned_lang,
            requested_language=snapshot.get('language'),
        )
    meta = export_meta(project_id, PREFIX + active_job_id)
    return {
        **meta,
        'cover_job_id': render_job_id,
        'output_variant_id': variant_id,
        'strategy_id': variant['strategy_id'],
        'branding': variant.get('branding', {}),
        'audience_language': variant.get('language') or pkg_audience,
        'language': variant.get('language') or pkg_audience,
        'post': variant.get('post') or {},
        'posts_by_language': variant.get('posts_by_language') or {},
    }


def regenerate_variant_post(project_id: str, variant_id: str, request) -> dict:
    """Regenerate publish copy in a chosen language without re-rendering the video."""
    from backend.services.publish_export import _load_srt_entries
    from backend.services.studio import packaging, post_copy
    from backend.services.studio.languages import post_copy_key, resolve_output_language

    data = store.read(project_id)
    variant = next((item for item in data.get('output_variants', []) if item.get('id') == variant_id), None)
    if not variant or not variant.get('render_job_id'):
        raise FileNotFoundError('成片版本尚未完成或不存在')
    job = completed_job(data, variant['render_job_id'])
    snapshot = job.get('snapshot') if isinstance(job.get('snapshot'), dict) else {}
    strategy_id = str(variant.get('strategy_id') or 'original')

    # Gather transcript lines from the exported draft's scenes or packaging cues.
    lines: list[str] = []
    pkg = snapshot.get('packaging') if isinstance(snapshot.get('packaging'), dict) else None
    if pkg and isinstance(pkg.get('cues'), list):
        for cue in pkg['cues']:
            if isinstance(cue, dict):
                txt = str(cue.get('original') or cue.get('text') or '').strip()
                if txt:
                    lines.append(txt)
    if not lines:
        try:
            scenes = snapshot.get('scenes') or []
            entries = _load_srt_entries(project_id)
            lines = [row['text'] for row in packaging.draft_lines(entries, scenes) if row.get('text')]
        except Exception:  # noqa: BLE001
            lines = []
    if not lines:
        fallback_text = str(snapshot.get('hook') or snapshot.get('title') or job.get('title') or '').strip()
        if fallback_text:
            lines = [fallback_text]

    target_langs = request.resolved_target_languages()
    primary_lang = target_langs[0] if target_langs else 'source'
    gen = data.get('generation') if isinstance(data.get('generation'), dict) else {}
    burned_lang = gen.get('burned_caption_language')
    rules = post_copy.RULES.get(strategy_id, post_copy.RULES['original'])
    resolved_lang = resolve_output_language(
        requested_language=primary_lang,
        source_language=packaging.source_language(lines),
        ui_locale=getattr(request, 'ui_locale', None),
        platform_default_language=rules.language,
        burned_language=burned_lang,
    )
    title_hint = str(snapshot.get('title') or job.get('title') or '')
    built = post_copy.build_posts(
        title_hint,
        lines,
        [strategy_id],
        burned_language=burned_lang,
        requested_language=resolved_lang,
        ui_locale=getattr(request, 'ui_locale', None),
    )
    generated = built.get(strategy_id) or post_copy.fallback(title_hint, strategy_id, language=resolved_lang)
    post_payload = {
        'title': generated.get('title', ''),
        'description': generated.get('description', ''),
        'tags': list(generated.get('tags') or []),
        'language': resolved_lang,
    }
    compound_key = post_copy_key(strategy_id, resolved_lang)

    def _save(state):
        target = next((item for item in state.get('output_variants', []) if item.get('id') == variant_id), None)
        if target is None:
            raise FileNotFoundError('成片版本尚未完成或不存在')
        target['post'] = post_payload
        target['language'] = resolved_lang
        by_lang = dict(target.get('posts_by_language') or {})
        by_lang[compound_key] = post_payload
        target['posts_by_language'] = by_lang
        return post_payload

    return store.change(project_id, _save)


def cover_source_frame(project_id, job_id, revision, trace=None, *, context=None, exclude_time=None):
    """Select an original frame inside an exported scene, before captions, padding and overlays."""
    from backend.services.publish_export import find_source_video
    from backend.services.studio import cover_design as cd

    job = completed_job(store.read(project_id), job_id)
    draft = job.get("snapshot") or {}
    scenes = draft.get("scenes") or []
    if not scenes:
        raise FileNotFoundError("成片没有来源片段")
    video = find_source_video(project_id)
    from backend.services.studio.publish_kit import cover_scene

    scene, rows = cover_scene(project_id, scenes, (context or {}).get("title", ""), revision)
    if trace is not None:
        trace.update(asset_id="raw/input", evidence=rows)
    frame, centre, _ = cd.pick_frame(video, scene, rows, draft.get("packaging") or {},
                                      local_revision=revision, trace=trace, context=context, exclude_time=exclude_time)
    return frame, centre if centre is not None else scene.get('crop_x')


def export_meta(project_id: str, source_id: str):
    job_id = source_id.removeprefix(PREFIX)
    if not source_id.startswith(PREFIX):
        raise FileNotFoundError('无效的成片引用')
    job = completed_job(store.read(project_id), job_id)
    path = store.directory(project_id) / 'output' / 'studio' / f'{job_id}.mp4'
    if not path.is_file() or not path.stat().st_size:
        raise FileNotFoundError('成片文件已移除，请重新导出')
    from backend.services.publish_export import _probe
    info = _probe(path)
    duration = float(info.get('duration') or 0)
    if not math.isfinite(duration) or duration <= 0:
        raise UserFacingError('无法读取成片时长')
    return {'id': source_id, 'title': job['title'], 'generated_title': job['title'],
            'start_time': to_srt_time(0), 'end_time': to_srt_time(duration), 'duration_sec': duration, 'source_type': 'studio',
            'studio_job_id': job_id, 'draft_id': job['draft_id'], 'revision': job['revision'],
            'video_path': str(path), 'width': info.get('width'), 'height': info.get('height'),
            'warnings': (job.get('result') or {}).get('warnings') or []}
