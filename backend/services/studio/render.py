"""Render immutable draft snapshots using the existing ffmpeg layout/subtitle code."""
from backend.core.failure_codes import UserFacingError
import errno
import logging
import os
import math
import shutil
import subprocess
import tempfile
from pathlib import Path
from backend.services.publish_export import ExportRequest, _build_filter, _load_srt_entries, _probe, resolve_cjk_font, slice_srt, subtitle_line_limit
from backend.services.studio.intelligence import text_json, validate_scenes
from backend.services.studio.models import Draft, Scene
from backend.services.studio.titles import template_filters
from backend.services.studio import title_art
from backend.services.studio import audio
from backend.services.studio.store import directory
from backend.services.studio.templates import registry as template_registry
from backend.services import render_limits
from backend.utils.ffmpeg_utils import get_ffmpeg_path
from backend.core import project_cancellation

logger = logging.getLogger(__name__)
_SUBTITLE_TRANSLATION_PROMPT = (
    '将 title 和 cues 翻译成指定语言。cues 是带编号 n 的字幕，按编号逐条翻译，'
    '不要合并、拆分或增删条目，不添加事实。'
    '只返回 {"title":"...","cues":[{"n":1,"text":"..."}]}。'
)


def _mask_captions(graph, band):
    """Blur the burned caption band of the source before any layout uses it.

    Every layout reads the source as `[0:v]`; each use gets the masked copy instead. With no
    graph at all, returns a graph whose output label replaces the plain `0:v:0` map.
    """
    top, bottom = (min(max(float(v), 0.0), 1.0) for v in band)
    height = max(0.02, bottom - top)
    uses = graph.count('[0:v]') if graph else 0
    labels = ''.join(f'[masked{k}]' for k in range(max(1, uses)))
    prefix = (f"[0:v]split=2[maskbase][maskband];[maskband]crop=iw:ih*{height:.4f}:0:ih*{top:.4f},gblur=sigma=40:steps=2[maskblur];"
              f"[maskbase][maskblur]overlay=0:main_h*{top:.4f},split={max(1, uses)}{labels}")
    if not uses:  # no video graph (maybe audio only): the masked copy is mapped directly
        return prefix + (';' + graph if graph else ''), '[masked0]'
    parts = graph.split('[0:v]')
    rebuilt = parts[0] + ''.join(f'[masked{k}]' + part for k, part in enumerate(parts[1:]))
    return prefix + ';' + rebuilt, None


def _needs_translation(language, hook, entries):
    """Skip the model call when the hook and captions are already in the target language."""
    from backend.services.studio.models import SUPPORTED_LANGUAGES
    from backend.services.studio.packaging import (
        ARABIC_SCRIPT, CJK, CYRILLIC, DEVANAGARI, HANGUL, KANA, LATIN, THAI,
        foreign_for, source_language,
    )
    if language not in SUPPORTED_LANGUAGES:
        return True
    if entries and source_language([e.get('text', '') for e in entries]) != language:
        return True
    if hook:
        if language == 'en' and foreign_for('en', hook):
            return True
        if language == 'zh' and not CJK.search(hook):
            return True
        if language == 'ja' and not (CJK.search(hook) or KANA.search(hook)):
            return True
        if language in ('fa', 'ar'):
            arabic_count = len(ARABIC_SCRIPT.findall(hook))
            if not arabic_count or len(LATIN.findall(hook)) >= arabic_count:
                return True
        if language in ('ru', 'uk'):
            cyr_count = len(CYRILLIC.findall(hook))
            if not cyr_count or len(LATIN.findall(hook)) >= cyr_count:
                return True
        if language == 'ko':
            ko_count = len(HANGUL.findall(hook))
            if not ko_count or len(LATIN.findall(hook)) >= ko_count:
                return True
        if language == 'hi':
            hi_count = len(DEVANAGARI.findall(hook))
            if not hi_count or len(LATIN.findall(hook)) >= hi_count:
                return True
        if language == 'th':
            th_count = len(THAI.findall(hook))
            if not th_count or len(LATIN.findall(hook)) >= th_count:
                return True
    return False


def _cue_number(value, fallback):
    if type(value) is int:
        return value
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return fallback


def _parse_translated_cues(translated, count):
    """Map cue number to text. A list of strings is numbered by position."""
    if not isinstance(translated, dict):
        return None, {}, 0
    title = translated.get('title')
    title = title if isinstance(title, str) and title.strip() and len(title) <= 500 else None
    raw = translated.get('cues')
    if not isinstance(raw, list):
        raw = translated.get('subtitles')
    if not isinstance(raw, list):
        return title, {}, 0
    aligned = {}
    returned = 0
    for index, item in enumerate(raw, start=1):
        if isinstance(item, str):
            number, text = index, item
        elif isinstance(item, dict):
            number = _cue_number(item.get('n', item.get('id', item.get('index'))), index)
            text = item.get('text')
        else:
            continue
        if not isinstance(text, str):
            continue
        returned += 1
        if text.strip() and 1 <= number <= count and number not in aligned:
            aligned[number] = text
    return title, aligned, returned


def _apply_cue_translation(hook, entries, title, aligned):
    if title is not None:
        hook = title
    for index, entry in enumerate(entries, start=1):
        text = aligned.get(index)
        if isinstance(text, str):
            entry['text'] = text
    return hook


def _translate_hook_and_cues(language, hook, entries, warnings):
    """Translate by cue number. One retry within a bounded budget, then source text fills any gap."""
    from backend.core.job_budget import JobDurationExceeded, budget_expired, clip_step_budget

    payload = [{'n': index, 'text': entry.get('text', '')} for index, entry in enumerate(entries, start=1)]
    source_count = len(entries)
    best = None
    try:
        with clip_step_budget(300):
            for _ in range(2):
                title, aligned, returned = _parse_translated_cues(text_json(
                    _SUBTITLE_TRANSLATION_PROMPT, {'language': language, 'title': hook, 'cues': payload},
                ), source_count)
                if len(aligned) == source_count and returned == source_count:
                    return _apply_cue_translation(hook, entries, title, aligned)
                if best is None or len(aligned) >= len(best[1]):
                    best = (title, aligned, returned)
    except (project_cancellation.ProjectDeleted, project_cancellation.JobStopped, project_cancellation.ServiceRestarted):
        raise
    except JobDurationExceeded:
        if budget_expired():
            raise
        logger.warning('subtitle translation step budget exceeded, keeping source captions')
        if best is None:
            warnings.append('部分字幕未能翻译，已保留原文')
            return hook
    except Exception as error:  # noqa: BLE001 - keep rendering with source captions on transient LLM failure
        logger.warning('subtitle translation failed, keeping source captions: %s', type(error).__name__)
        if best is None:
            warnings.append('部分字幕未能翻译，已保留原文')
            return hook
    title, aligned, returned = best
    missing = source_count - len(aligned)
    logger.warning(
        'subtitle translation mismatch source_count=%s returned_count=%s missing_count=%s',
        source_count, returned, missing,
    )
    if missing > 0:
        warnings.append('部分字幕未能翻译，已保留原文')
    return _apply_cue_translation(hook, entries, title, aligned)


def _translate_unedited_packaging_cues(draft: Draft, warnings: list[str]) -> Draft:
    """Translate untouched source-language cues in editor-scaffolded packaging while keeping user edits."""
    pack = draft.packaging
    if not (pack and pack.captions_enabled and pack.cues and pack.audience_language != pack.source_language):
        return draft
    target = pack.audience_language
    from backend.services.studio.models import SUPPORTED_LANGUAGES
    if target not in SUPPORTED_LANGUAGES:
        return draft
    unedited_indices = [
        idx for idx, cue in enumerate(pack.cues)
        if cue.original and cue.text == cue.original and _needs_translation(target, '', [{'text': cue.text}])
    ]
    if not unedited_indices:
        return draft
    pending = [{'text': pack.cues[idx].text} for idx in unedited_indices]
    _translate_hook_and_cues(target, '', pending, warnings)
    updated_cues = list(pack.cues)
    for pos, idx in enumerate(unedited_indices):
        translated = str(pending[pos].get('text') or '').strip()
        if translated:
            updated_cues[idx] = updated_cues[idx].model_copy(update={'text': translated[:600]})
    return draft.model_copy(update={'packaging': pack.model_copy(update={'cues': updated_cues})})


def recover_empty_packaging(project_id, draft: Draft, warnings: list[str]) -> Draft:
    pack = draft.packaging
    if not (draft.subtitles and pack and pack.captions_enabled and pack.fallback and not pack.cues and not pack.burned_captions):
        return draft
    # Previously saved fallbacks have no cues. Re-rendering them must recover the source
    # track too; changing only new packaging would leave upgraded projects captionless.
    from backend.services.studio.packaging import draft_lines, source_cues
    from backend.services.studio.models import Packaging
    lines = draft_lines(_load_srt_entries(project_id), [scene.model_dump() for scene in draft.scenes])
    cues = source_cues(lines, pack.audience_language)
    warnings.append('包装未能完整生成，已使用原字幕' if cues else '包装未能完整生成，字幕暂不可用')
    return draft.model_copy(update={'packaging': Packaging.model_validate({**pack.model_dump(), 'cues': cues})})


def _restore_source_captions(project_id, draft: Draft) -> Draft:
    pack = draft.packaging
    if not (pack and pack.source_cue_line_limit and pack.captions_enabled):
        return draft
    from backend.pipeline.quality import to_seconds
    from backend.services.studio.caption_layout import source_captions_with_edits

    rows = (
        (to_seconds(row['start_time']), to_seconds(row['end_time']), row.get('text') or '')
        for row in _load_srt_entries(project_id)
    )
    rows_in_clip = (row for row in rows if any(row[0] < scene.end and row[1] > scene.start for scene in draft.scenes))
    edits_in_clip = [cue for cue in pack.cues if any(cue.start < scene.end and cue.end > scene.start for scene in draft.scenes)]
    cues = source_captions_with_edits(rows_in_clip, pack.source_cue_line_limit, edits_in_clip)
    return draft.model_copy(update={'packaging': pack.model_copy(update={'cues': cues})})


def _stack_simultaneous_source_captions(draft: Draft) -> Draft:
    pack = draft.packaging
    if not (pack and pack.source_cue_line_limit):
        return draft
    grouped = {}
    for cue in pack.cues:
        grouped.setdefault((cue.start, cue.end), []).append(cue)
    if len(grouped) == len(pack.cues):
        return draft
    # The burn-in renderer uses one fixed position. Combine simultaneous lines on that
    # position while the saved editor cues and NLE tracks keep their separate identities.
    cues = []
    for rows in grouped.values():
        cue = rows[0]
        if len(rows) > 1:
            cue = cue.model_copy(update={
                'text': '\n'.join(row.text for row in rows),
                'original': '\n'.join(row.original for row in rows if row.original),
            })
        cues.append(cue)
    return draft.model_copy(update={'packaging': pack.model_copy(update={'cues': cues})})


def _output_offsets(draft: Draft) -> list[float]:
    from backend.services.studio.packaging_render import timeline
    return [row[2] for row in timeline(draft.scenes)]


def _template_report(job, encoder: str) -> dict | None:
    if job is None:
        return None
    return {
        'template': job.template,
        'requested_template': job.requested_template,
        'encoder': encoder,
        'downgraded': job.downgraded,
        'downgrade_reason': job.downgrade_reason,
        'failure_reason': job.failure_reason,
        'outcome': job.outcome,
        'duration_ms': job.duration_ms,
    }


def _decoded_extent(progress_output) -> tuple:
    """(seconds, frames) from ``ffmpeg -progress pipe:1``; end time = last pts + one frame."""
    text = progress_output.decode('utf-8', 'ignore') if isinstance(progress_output, bytes) else str(progress_output or '')
    out_us, frames = None, 0
    for line in text.splitlines():
        key, _, value = line.partition('=')
        try:
            if key == 'out_time_us' and value.strip().lstrip('-').isdigit():
                out_us = int(value)
            elif key == 'frame':
                frames = int(value)
        except ValueError:
            continue
    return (None if out_us is None else max(0, out_us) / 1_000_000), frames


def _tolerance(fps) -> float:
    return max(0.5, 2 / fps if fps and fps > 0 else 0.5)


def _decoded_video_seconds(path, fps, expected) -> float:
    """Fully decode every default stream (video AND audio, ) and return the decoded video
    duration (frames / fps), measured separately from the audio-inclusive progress clock.
    Any decoder error (including a corrupt audio tail) rejects the output. A timeout stays a
    typed TimeoutExpired (error_code=timeout)."""
    try:
        decoded = project_cancellation.run(
            [get_ffmpeg_path(), '-v', 'error', '-xerror', '-nostats', '-progress', 'pipe:1',
             '-i', str(path), '-fps_mode', 'passthrough', '-enc_time_base:v', 'demux', '-f', 'null', '-'],
            check=True, capture_output=True, timeout=max(120, (expected or 0) * 2))
    except (subprocess.CalledProcessError, OSError):
        raise UserFacingError('渲染输出无效，请重新导出', code='frame_extract_failed') from None
    if (decoded.stderr or b'').strip():
        raise UserFacingError('渲染输出无效，请重新导出', code='frame_extract_failed')
    _seconds, frames = _decoded_extent(decoded.stdout)
    if frames <= 0:
        raise UserFacingError('渲染输出无效，请重新导出', code='frame_extract_failed')
    return frames / (fps if fps and fps > 0 else 30)


def _replace_output(src: Path, dst: Path) -> None:
    """Retry atomic output promotion briefly when Windows Defender/Explorer locks a fresh mp4."""
    from backend.services.output_branding import replace_file_with_retry
    replace_file_with_retry(src, dst)


def _source_duration_for_render(video: Path, info: dict) -> float:
    duration = float(info.get('duration') or 0)
    if duration > 0:
        return duration
    try:
        from backend.services.studio import preflight
        probed = preflight.probe_from_info(video, info)
        if probed.duration is not None and probed.duration > 0:
            return float(probed.duration)
    except Exception:  # noqa: BLE001
        pass
    return duration


def clamp_scenes_to_video_stream(scenes: list[Scene], info: dict) -> list[Scene]:
    """Clamp scenes to the video stream end when audio/container outruns video frames."""
    try:
        video_dur = float(info.get('video_duration') or 0)
    except (TypeError, ValueError):
        return scenes
    if not (math.isfinite(video_dur) and video_dur > 0):
        return scenes
    if all(scene.end <= video_dur for scene in scenes):
        return scenes
    clamped = []
    for scene in scenes:
        if scene.end <= video_dur:
            clamped.append(scene)
        elif scene.start < video_dur - 0.1:
            clamped.append(scene.model_copy(update={'end': round(video_dur, 3)}))
    return clamped or scenes


def _clamp_scenes_to_video_stream(draft: Draft, info: dict) -> Draft:
    scenes = clamp_scenes_to_video_stream(draft.scenes, info)
    return draft if scenes is draft.scenes else draft.model_copy(update={'scenes': scenes})


_VALID_MOTION_SKINS = ('kinetic_frameless', 'warm_paper_collage', 'swiss_editorial')


def _project_motion_prefs(project_id: str) -> tuple[str, str]:
    """Read (workflow_mode, motion_skin) from Studio store generation snapshot, falling back to SQLite Project config."""
    workflow_mode = 'clip'
    motion_skin = 'kinetic_frameless'
    try:
        from backend.services.studio import store as _studio_store

        state = _studio_store.read(project_id) or {}
        gen = state.get('generation') or {}
        raw_mode = gen.get('workflow_mode')
        raw_skin = gen.get('motion_skin')
        if raw_mode in ('clip', 'auto_edit'):
            workflow_mode = raw_mode
        if raw_skin in _VALID_MOTION_SKINS:
            motion_skin = raw_skin
            return workflow_mode, motion_skin
    except Exception:
        pass
    try:
        from backend.core.database import SessionLocal
        from backend.models.project import Project

        with SessionLocal() as db:
            proj = db.query(Project).filter(Project.id == project_id).first()
            smart = ((getattr(proj, 'processing_config', None) or {}).get('smart_import') or {})
            raw_mode = smart.get('workflow_mode')
            raw_skin = smart.get('motion_skin')
            if raw_mode in ('clip', 'auto_edit'):
                workflow_mode = raw_mode
            if raw_skin in _VALID_MOTION_SKINS:
                motion_skin = raw_skin
    except Exception:
        pass
    return workflow_mode, motion_skin


def render_draft(project_id, video, draft: Draft, job_id, progress, *, brand_outro=False, html_template=None, html_fallback=None, features=None, safe_area='xiaohongshu', requested_template=None):
    info = _probe(video)
    draft = _clamp_scenes_to_video_stream(draft, info)
    validate_scenes(draft.scenes, _source_duration_for_render(Path(video), info))
    source_w, source_h = info.get('width'), info.get('height')
    # FFmpeg auto-rotates before applying the layout filter.
    if info.get('rotation', 0) % 180 == 90:
        source_w, source_h = source_h, source_w
    w, h = {'portrait': (1080, 1920), 'landscape': (1920, 1080)}.get(draft.aspect, (source_w, source_h))
    if not w or not h:
        raise UserFacingError('无法读取原视频尺寸', code='source_unreadable')
    w, h = int(w) // 2 * 2, int(h) // 2 * 2
    warnings = []
    draft = recover_empty_packaging(project_id, draft, warnings)
    draft = _restore_source_captions(project_id, draft)
    draft = _translate_unedited_packaging_cues(draft, warnings)
    draft = _stack_simultaneous_source_captions(draft)
    keep_audio = draft.original_audio and audio.has_audio(video)
    if draft.original_audio and not keep_audio:
        warnings.append('原素材没有音轨，本次导出无声')
    packaged = draft.packaging is not None
    # Template packaging carries its own captions and title; the legacy subtitle/title path stays off.
    entries = _load_srt_entries(project_id) if draft.subtitles and not packaged else []
    # Only transmit the subtitle rows used by this draft, never unrelated transcript text.
    from backend.pipeline.quality import to_seconds
    entries = [e.copy() for e in entries if any(to_seconds(e['start_time']) < s.end and to_seconds(e['end_time']) > s.start for s in draft.scenes)]
    hook = '' if packaged else draft.hook
    if draft.language != 'source' and (hook or entries) and _needs_translation(draft.language, hook, entries):
        hook = _translate_hook_and_cues(draft.language, hook, entries, warnings)
    font = resolve_cjk_font()
    if hook and draft.title_style not in title_art.STYLES and not font:
        raise UserFacingError('缺少中文字体，无法烧录开头文字，请安装 Noto Sans CJK')
    if draft.subtitles and not entries and not packaged:
        warnings.append('原素材没有可用字幕，本次未烧录字幕')
    # Fail a spent model budget before starting encode; ffmpeg/HTML capture are local work.
    project_cancellation.checkpoint(project_id)
    from backend.core.job_budget import pause_clip_job_budget
    with pause_clip_job_budget():
        return _encode_draft(
            project_id, video, draft, job_id, progress, info, w, h, warnings, keep_audio,
            entries, hook, font, brand_outro=brand_outro, html_template=html_template,
            html_fallback=html_fallback, features=features, safe_area=safe_area,
            requested_template=requested_template,
        )


def _canvas_matches_frame(spec, width: int, height: int) -> bool:
    """Whether an HTML template's declared canvas aspects cover the rendered (width, height)."""
    aspects = set(getattr(getattr(spec, 'canvas', None), 'aspects', ()) or ())
    if not aspects:
        return True
    if height > width:
        return 'portrait' in aspects
    if width > height:
        return 'landscape' in aspects
    return 'square' in aspects


_MIN_RENDER_DISK_BYTES = 256 * 1024 * 1024
_MAX_RENDER_DISK_BYTES = 1024 * 1024 * 1024
_RENDER_BYTES_PER_SEC = 2 * 1024 * 1024
_DISK_FULL_TOKENS = (
    'no space left on device',
    'not enough space on the disk',
    'disk full',
    'enospc',
)


def _stderr_indicates_disk_full(stderr: str | None) -> bool:
    low = (stderr or '').lower()
    return any(tok in low for tok in _DISK_FULL_TOKENS)


def _existing_ancestor(path: Path) -> Path:
    cur = Path(path)
    while not cur.exists() and cur.parent != cur:
        cur = cur.parent
    return cur


def _check_render_disk_space(project_id: str, duration_sec: float) -> None:
    """Fail fast with ENOSPC before FFmpeg/HTML capture if output or temp drive is critically low (Wave 1 1-8)."""
    required = min(
        _MAX_RENDER_DISK_BYTES,
        max(_MIN_RENDER_DISK_BYTES, int(max(0.0, float(duration_sec or 0.0)) * _RENDER_BYTES_PER_SEC)),
    )
    checked: set[Path] = set()
    for candidate in (directory(project_id), Path(tempfile.gettempdir())):
        target = _existing_ancestor(candidate)
        if target in checked:
            continue
        checked.add(target)
        try:
            free_bytes = int(shutil.disk_usage(target).free)
        except OSError:
            continue
        if free_bytes < required:
            free_mb = max(0, free_bytes // (1024 * 1024))
            req_mb = max(1, required // (1024 * 1024))
            logger.warning(
                'Pre-render disk space guard triggered: path=%s free_mb=%d required_mb=%d',
                target, free_mb, req_mb,
            )
            raise OSError(
                errno.ENOSPC,
                f'磁盘可用空间不足（剩余约 {free_mb} MB，至少需要 {req_mb} MB），请清理磁盘空间后重试。',
            )


def _resolve_project_camera_path(project_id: str, raw_cam_path: object) -> Path | None:
    """Validate that a creator_pack camera_path stays strictly inside the project's data directory.

    Rejects path traversal (``..``), symlinks (at any component inside the project directory),
    and arbitrary local files outside ``directory(project_id)`` before passing to ``ffmpeg -i``.
    """
    if not isinstance(raw_cam_path, str):
        return None
    cleaned = raw_cam_path.strip()
    if not cleaned or '\x00' in cleaned:
        return None
    raw_dir = directory(project_id)
    try:
        project_root = raw_dir.resolve(strict=True)
    except OSError:
        return None
    raw_path = Path(cleaned)
    if '..' in raw_path.parts:
        logger.warning('Rejected creator_pack camera_path with parent traversal for project %s', project_id)
        return None
    if raw_path.is_absolute():
        rel: Path | None = None
        for base in (project_root, raw_dir):
            try:
                rel = raw_path.relative_to(base)
                break
            except ValueError:
                continue
        if rel is None:
            logger.warning('Rejected creator_pack camera_path outside project directory for project %s', project_id)
            return None
    else:
        rel = raw_path
    if not rel.parts:
        return None
    cur = project_root
    for part in rel.parts:
        cur = cur / part
        if cur.is_symlink():
            logger.warning('Rejected creator_pack camera_path symlink for project %s', project_id)
            return None
    try:
        resolved = cur.resolve(strict=True)
    except OSError:
        return None
    if resolved == project_root or not resolved.is_relative_to(project_root):
        logger.warning('Rejected creator_pack camera_path escaping project directory for project %s', project_id)
        return None
    if not resolved.is_file():
        return None
    return resolved


def _html_picture_filter(draft, scene, w, h, overlay_spec, info, index):
    from backend.services.studio import packaging_render

    locked = overlay_spec.base.picture_layout if overlay_spec else 'auto'
    burned_captions = draft.packaging and draft.packaging.burned_captions
    if locked == 'crop' and (draft.preserve_full_frame or burned_captions):
        locked = 'auto'
    picture_draft = draft if locked in ('auto', draft.layout) else draft.model_copy(update={'layout': locked})
    if overlay_spec and overlay_spec.base.step_window and picture_draft.layout == 'crop':
        return packaging_render.street_picture(
            picture_draft, scene, int(info.get('width') or 0), int(info.get('height') or 0), index=index,
        )
    return packaging_render.picture_only(picture_draft, scene, w, h)


def _encode_draft(
    project_id, video, draft, job_id, progress, info, w, h, warnings, keep_audio,
    entries, hook, font, *, brand_outro, html_template, html_fallback, features, safe_area,
    requested_template,
):
    """ffmpeg / HTML overlay wall clock. Paused from the clip-job model budget (P1 #8)."""
    from backend.services import video_encoder
    _check_render_disk_space(project_id, sum(audio.scene_duration(scene) for scene in draft.scenes))
    target_fps = video_encoder.resolve_target_fps(info.get('fps'))
    packaged = draft.packaging is not None
    overlay_path = None
    back_overlay_path = None
    overlay_grade = ''
    overlay_spec = None
    overlay_root = None
    overlay_job = None
    effective_cp_overrides = draft.creator_pack
    if template_registry.is_html_template(html_template):
        from backend.services.studio import packaging_html
        from backend.services.studio.templates.registry import TemplateRegistryError, get_loaded
        try:
            loaded_overlay = get_loaded(html_template)
            overlay_spec = loaded_overlay.spec
            overlay_root = loaded_overlay.root
            if packaging_html.templates_requested(features) and not _canvas_matches_frame(overlay_spec, w, h):
                overlay_spec = None
                overlay_job = packaging_html.OverlayJob(
                    None, 'classic', False, 'aspect_mismatch', 'none', 'skipped',
                    requested_template=html_template,
                )
            else:
                overlay_grade = overlay_spec.base.grade or ''
                overlay_packaging = draft.packaging
                if overlay_packaging is None:
                    # Standalone drafts already translated these rows for the editor's language.
                    # Feed those same timed captions to HTML. Keep the classic fallback intact.
                    from backend.services.studio.packaging import draft_lines
                    overlay_packaging = {
                        'captions_enabled': draft.subtitles, 'audience_language': draft.language,
                        'cues': draft_lines(entries, [scene.model_dump() for scene in draft.scenes]),
                    }
                effective_cp_overrides = draft.creator_pack
                if isinstance(effective_cp_overrides, dict) and effective_cp_overrides.get('camera_mode') == 'separate':
                    safe_cam = _resolve_project_camera_path(project_id, effective_cp_overrides.get('camera_path'))
                    if safe_cam is not None:
                        effective_cp_overrides = {**effective_cp_overrides, 'camera_path': str(safe_cam)}
                    else:
                        effective_cp_overrides = {**effective_cp_overrides, 'camera_mode': 'none', 'camera_path': ''}
                if overlay_spec and overlay_spec.base.creator_pack is not None:
                    from backend.services.studio import creator_pack as cp_mod
                    cp_spec = overlay_spec.base.creator_pack
                    pack = cp_mod.load_pack(overlay_root or template_registry.resolve_dir(html_template))
                    clip_start = min((s.start for s in draft.scenes), default=0.0)
                    clip_end = max((s.end for s in draft.scenes), default=0.0)
                    effective_cp_overrides = cp_mod.resolve_auto_camera_overrides(
                        draft.creator_pack,
                        video,
                        layout_id=cp_spec.default_layout,
                        start=clip_start,
                        end=clip_end if clip_end > clip_start else None,
                        pack=pack,
                    )
                overlay_job = packaging_html.prepare_overlay(
                    project_id, html_template, overlay_packaging,
                    sum(audio.scene_duration(scene) for scene in draft.scenes),
                    features=features, safe_area=safe_area, scenes=draft.scenes,
                    creator_pack_overrides=effective_cp_overrides,
                    strip_caption_punctuation=draft.strip_caption_punctuation,
                )
                if (
                    overlay_job
                    and overlay_job.path
                    and overlay_spec
                    and overlay_spec.base.subject_layer
                    and overlay_spec.overlay.back_entry
                ):
                    from backend.services.studio import subject_matte
                    if subject_matte.ensure_ready():
                        back_job = packaging_html.prepare_overlay(
                            project_id, html_template, overlay_packaging,
                            sum(audio.scene_duration(scene) for scene in draft.scenes),
                            features=features, safe_area=safe_area, scenes=draft.scenes,
                            creator_pack_overrides=effective_cp_overrides,
                            strip_caption_punctuation=draft.strip_caption_punctuation,
                            entry=overlay_spec.overlay.back_entry,
                        )
                        if back_job and back_job.path:
                            back_overlay_path = back_job.path
        except (project_cancellation.ProjectDeleted, project_cancellation.JobStopped):
            raise
        except Exception as error:  # noqa: BLE001 - overlay capture/fill failure always degrades to classic
            from backend.core.job_budget import JobDurationExceeded
            if isinstance(error, JobDurationExceeded):
                raise
            packaging_html.report_overlay_failure(error)
            overlay_job = packaging_html.OverlayJob(None, 'classic', True, 'capture', 'capture', 'downgraded', requested_template=html_template)
        overlay_path = overlay_job.path if overlay_job else None
    elif html_fallback in ('rank', 'aspect_mismatch'):
        from backend.services.studio import packaging_html
        requested = requested_template if template_registry.is_html_template(requested_template) else 'classic'
        if html_fallback == 'aspect_mismatch' and not packaging_html.templates_requested(features):
            overlay_job = packaging_html.OverlayJob(None, 'classic', False, 'flag_off', 'none', 'completed', requested_template=requested)
        else:
            overlay_job = packaging_html.OverlayJob(None, 'classic', False, html_fallback, 'none', 'skipped', requested_template=requested)
    out_dir = directory(project_id) / 'output' / 'studio'
    if not directory(project_id).is_dir():
        raise project_cancellation.ProjectDeleted(project_id)
    out_dir.mkdir(parents=True, exist_ok=True)
    output = out_dir / f'{job_id}.mp4'
    partial = out_dir / f'{job_id}.part.mp4'
    ready = out_dir / f'{job_id}.ready.part.mp4'
    try:
        with tempfile.TemporaryDirectory(prefix='ac-studio-render-', ignore_cleanup_errors=True) as temp:
            folder = Path(temp)
            offsets = _output_offsets(draft)
            clip_total = (offsets[-1] + audio.scene_duration(draft.scenes[-1])) if draft.scenes else 0.0
            overlay_retried = False
            word_timing_loaded = False
            project_word_timing = None
            from backend.services.studio.packaging_html import HtmlRetry
            while True:
                parts = []
                try:
                    for i, scene in enumerate(draft.scenes):
                        duration = audio.scene_duration(scene)
                        srt = folder / f'{i}.srt'
                        body = slice_srt(
                            entries, scene.start, scene.end, subtitle_line_limit(w, h, draft.subtitle_style),
                            strip_caption_punctuation=draft.strip_caption_punctuation,
                        )
                        if body:
                            srt.write_text(body, encoding='utf-8')
                        title = folder / 'title.txt'
                        if hook and i == 0:
                            import textwrap
                            title.write_text('\n'.join(textwrap.wrap(hook, width=14)), encoding='utf-8')
                        spec = {'layout': draft.layout, 'w': w, 'h': h}
                        req = ExportRequest(project_id, draft.id, layout=draft.layout)
                        scene_overlay = overlay_path
                        scene_back_overlay = back_overlay_path if scene_overlay else None
                        scene_matte = None
                        camera_video = None
                        if scene_overlay:
                            from backend.services.studio import packaging_html, packaging_render
                            pack = None
                            if overlay_spec and overlay_spec.base.creator_pack is not None:
                                from backend.services.studio import creator_pack as cp_mod
                                from backend.services.studio.templates.registry import TemplateRegistryError
                                ov = effective_cp_overrides if isinstance(effective_cp_overrides, dict) else {}
                                cp_spec = overlay_spec.base.creator_pack
                                try:
                                    pack_root = overlay_root if (overlay_root and overlay_root.is_dir()) else template_registry.resolve_dir(html_template)
                                    pack = cp_mod.load_pack(pack_root)
                                except (TemplateRegistryError, OSError):
                                    pack = None
                            if pack is not None:
                                cam_mode = str(ov.get('camera_mode') or 'none')
                                raw_cam_path = ov.get('camera_path')
                                if cam_mode == 'separate':
                                    cand_cam = _resolve_project_camera_path(project_id, raw_cam_path)
                                    if cand_cam is not None:
                                        camera_video = cand_cam
                                    else:
                                        cam_mode = 'none'
                                plan = cp_mod.resolve_render_plan(
                                    theme_id=str(ov.get('theme') or cp_spec.theme),
                                    layout_id=str(ov.get('layout') or cp_spec.default_layout),
                                    duration_frames=max(1, int(round(clip_total * 30))),
                                    events=ov.get('events'),
                                    camera_mode=cam_mode,
                                    camera_roi=ov.get('camera_roi'),
                                    camera_enabled=bool(ov.get('camera', True)),
                                    events_enabled=bool(ov.get('events_enabled', True)),
                                    reduced_motion=bool(ov.get('reduced_motion', False)),
                                    strength=float(ov.get('strength', 1.0)),
                                    pack=pack,
                                )
                                picture, label = cp_mod.build_base_video_graph(
                                    plan, int(info.get('width') or 0), int(info.get('height') or 0),
                                    scene_start=scene.start, scene_end=scene.end, scene_offset=offsets[i],
                                    fps=target_fps,
                                    camera_input_index=2 if camera_video is not None else None,
                                )
                            else:
                                picture, label = _html_picture_filter(draft, scene, w, h, overlay_spec, info, i)
                            # Optional 3-layer local ONNX subject matte (behind-subject depth typography).
                            if overlay_spec and overlay_spec.base.subject_layer:
                                from backend.services.studio import subject_matte
                                matte_pic = picture
                                if draft.layout == 'crop':
                                    from backend.services.studio.framing import layout_filter
                                    matte_pic = matte_pic.replace(
                                        f'[0:v]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}[base]',
                                        layout_filter(scene, draft.crop_x, w, h),
                                    )
                                scene_matte = subject_matte.generate_scene_matte(
                                    video, start=scene.start, duration=duration,
                                    picture_filter=matte_pic, picture_label=label,
                                    fps=30, dest=folder / f'{i}_matte.mp4',
                                )
                                if scene_matte is None:
                                    # Graceful degradation: without matte, do not double-draw back overlay over face.
                                    scene_back_overlay = None
                            next_in = 2 + int(camera_video is not None)
                            back_idx = None
                            if scene_back_overlay is not None:
                                back_idx = next_in
                                next_in += 1
                            matte_idx = None
                            if scene_matte is not None:
                                matte_idx = next_in
                                next_in += 1
                            # Street and editorial paint captions in the template safe zone.
                            # The cover owns the title; this overlay does not burn a headline.
                            tail, label = packaging_html.composite_tail(
                                label, 1, w, h, overlay_grade,
                                template=html_template or '', offset=offsets[i], total=clip_total,
                                back_overlay_index=back_idx, matte_index=matte_idx,
                            )
                            built = (picture + ';' + tail, label)
                        elif packaged:
                            from backend.services.studio import packaging_html as _pkg_html, packaging_render
                            if not word_timing_loaded:
                                project_word_timing = _pkg_html.load_project_word_timing(project_id)
                                word_timing_loaded = True
                            ass_path = folder / f'{i}.ass'
                            ass_path.write_text(
                                packaging_render.scene_ass(
                                    draft.packaging, draft.scenes, i, word_timing=project_word_timing,
                                    layout=draft.layout, width=w, height=h,
                                    strip_caption_punctuation=draft.strip_caption_punctuation,
                                ),
                                encoding='utf-8',
                            )
                            built = packaging_render.scene_video_graph(draft, scene, i, ass_path, w, h)
                        else:
                            built = _build_filter(req, spec, srt if body else None, title if hook and i == 0 and draft.title_style == 'plain' else None, font, draft.subtitle_style)
                        clip_path = folder / f'{i}.mkv'
                        artwork = None
                        backdrop = None
                        if scene_overlay:
                            pass
                        elif hook and i == 0 and draft.title_style in title_art.STYLES:
                            artwork = folder / 'title-art.png'
                            artwork.write_bytes(title_art.png_bytes(hook, draft.title_style, w, h, **title_art.options_for(draft)))
                            if draft.title_style == 'frosted':
                                from backend.services.studio.title_materials import backdrop_png
                                backdrop = folder / 'backdrop.png'
                                backdrop.write_bytes(backdrop_png(hook, draft.title_style, w, h, **title_art.options_for(draft)))
                        cmd = [get_ffmpeg_path(), '-v', 'error', *render_limits.input_args(), '-ss', str(scene.start), '-i', str(video)]
                        if scene_overlay:
                            # Overlay is a sparse-VFR ffv1 movie. -noaccurate_seek keeps the hold
                            # frame active at offsets[i] instead of dropping it and jumping ahead;
                            # composite_tail trims negative pre-offset frames and resets PTS to 0.
                            ov_offset = max(0.0, offsets[i])
                            if ov_offset > 0:
                                cmd += ['-noaccurate_seek', '-ss', f'{ov_offset:.3f}', '-i', str(scene_overlay)]
                            else:
                                cmd += ['-i', str(scene_overlay)]
                            if camera_video is not None:
                                cmd += ['-ss', str(scene.start), '-i', str(camera_video)]
                            if scene_back_overlay is not None:
                                if ov_offset > 0:
                                    cmd += ['-noaccurate_seek', '-ss', f'{ov_offset:.3f}', '-i', str(scene_back_overlay)]
                                else:
                                    cmd += ['-i', str(scene_back_overlay)]
                            if scene_matte is not None:
                                cmd += ['-i', str(scene_matte)]
                        elif artwork:
                            cmd += ['-loop', '1', '-i', str(artwork)]
                        if backdrop:
                            cmd += ['-loop', '1', '-framerate', str(target_fps), '-i', str(backdrop)]
                        silence_input = (
                            1
                            + int(scene_overlay is not None)
                            + int(camera_video is not None)
                            + int(scene_back_overlay is not None)
                            + int(scene_matte is not None)
                            + int(artwork is not None)
                            + int(backdrop is not None)
                        )
                        if keep_audio:
                            cmd += ['-f', 'lavfi', '-i', 'anullsrc=channel_layout=stereo:sample_rate=48000']
                        cmd += ['-t', str(duration)]
                        graph = None
                        if built:
                            graph, last = built
                            graph = graph.replace(':reload=0', ':expansion=none:reload=0').replace(':fontsize=42:', f':fontsize={max(18, round(w * .06))}:').replace(f'[fg]scale={w}:-2[fg2]', f'[fg]scale={w}:{h}:force_original_aspect_ratio=decrease[fg2]')
                            if draft.layout == 'crop':
                                from backend.services.studio.framing import layout_filter
                                graph = graph.replace(f'[0:v]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}[base]', layout_filter(scene, draft.crop_x, w, h))
                            if backdrop:
                                # Keep all three inputs on one clock and use RGB masks:
                                # a gray mask converted to YUV has neutral chroma (128),
                                # which otherwise blends colors outside the card.
                                from backend.services.studio.title_materials import blur_sigma
                                graph += f";[{last}]fps={target_fps},settb=AVTB,setpts=PTS-STARTPTS,format=gbrp,split[sharp][glasssource];[glasssource]gblur=sigma={blur_sigma(w)}[blurred];[2:v]fps={target_fps},settb=AVTB,setpts=PTS-STARTPTS,alphaextract,format=gbrp[glassmask];[sharp][blurred][glassmask]maskedmerge=enable='lt(t,4)'[glassbase]"
                                last = 'glassbase'
                            if artwork:
                                x, y = title_art.overlay_motion(draft.title_style, draft.title_motion, h)
                                graph += f";[1:v]format=rgba[titleart];[{last}][titleart]overlay=x='{x}':y='{y}':enable='lt(t,4)':shortest=1[styled]"
                                last = 'styled'
                            elif hook and i == 0 and not scene_overlay and draft.title_style != 'plain':
                                titles, last = template_filters(hook, draft.title_style, w, h, folder, font, last, scene.end-scene.start)
                                graph += ';' + ';'.join(titles)
                            cmd += ['-map', f'[{last}]']
                        else:
                            cmd += ['-map', '0:v:0']
                        if keep_audio:
                            graph = ';'.join(filter(None, [graph, audio.cut_filters(silence_input, duration)]))
                            cmd += ['-map', '[audioout]', '-c:a', 'pcm_s16le', '-ar', '48000', '-ac', '2']
                        else:
                            cmd += ['-an']
                        if draft.caption_mask:
                            graph, masked_map = _mask_captions(graph, draft.caption_mask)
                            if masked_map:
                                cmd[cmd.index('0:v:0') - 1:cmd.index('0:v:0') + 1] = ['-map', masked_map]
                        if graph:
                            cmd += ['-filter_complex', graph]
                        from backend.services import video_encoder

                        pack_name = draft.packaging.template if draft.packaging is not None else None

                        def build(name, base=cmd, clip_path=clip_path, pack_name=pack_name, visual=html_template, fps=target_fps):
                            # Street vertical and classic interview stay 1080×1920 at ~2 Mbps (scaled above 30fps).
                            # Editorial, news, cinema and podcast keep the shared encoder rate scaled by target_fps.
                            return [*base, *video_encoder.packaging_h264_args(
                                w, h, visual=visual, packaging=pack_name, name=name, fps=fps,
                            ), '-r', str(fps), *render_limits.output_args(), '-y', str(clip_path)]

                        def run(full, length=scene.end - scene.start):
                            full, priority = render_limits.low_priority(full)
                            return project_cancellation.run(full, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=max(180, length * 20), **priority)

                        proc = video_encoder.run_with_fallback(build, run)
                        if proc.returncode and _stderr_indicates_disk_full(proc.stderr):
                            raise OSError(errno.ENOSPC, '磁盘空间不足，无法写入渲染文件')
                        if proc.returncode and scene_overlay:
                            # One classic retry for the whole clip. An encoder miss must not fail the export.
                            from backend.services.studio.packaging_html import OverlayJob
                            overlay_path = None
                            overlay_job = OverlayJob(None, 'classic', True, 'encode', 'encode', 'downgraded', requested_template=html_template or 'classic')
                            raise HtmlRetry()
                        if proc.returncode and not scene_overlay and (packaged or bool(body) or artwork is not None or (hook and i == 0)):
                            bare_req = req if draft.layout in ('crop', 'blur', 'fit', 'keep') else ExportRequest(project_id, draft.id, layout='fit')
                            bare_built = _build_filter(bare_req, spec, None, None, None, draft.subtitle_style)
                            bare_cmd = [get_ffmpeg_path(), '-v', 'error', *render_limits.input_args(), '-ss', str(scene.start), '-i', str(video)]
                            if keep_audio:
                                bare_cmd += ['-f', 'lavfi', '-i', 'anullsrc=channel_layout=stereo:sample_rate=48000']
                            bare_cmd += ['-t', str(duration)]
                            bare_graph = None
                            if bare_built:
                                bare_graph, bare_last = bare_built
                                bare_graph = bare_graph.replace(f'[fg]scale={w}:-2[fg2]', f'[fg]scale={w}:{h}:force_original_aspect_ratio=decrease[fg2]')
                                if draft.layout == 'crop':
                                    from backend.services.studio.framing import layout_filter
                                    bare_graph = bare_graph.replace(f'[0:v]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}[base]', layout_filter(scene, draft.crop_x, w, h))
                                bare_cmd += ['-map', f'[{bare_last}]']
                            else:
                                bare_cmd += ['-map', '0:v:0']
                            if keep_audio:
                                bare_graph = ';'.join(filter(None, [bare_graph, audio.cut_filters(1, duration)]))
                                bare_cmd += ['-map', '[audioout]', '-c:a', 'pcm_s16le', '-ar', '48000', '-ac', '2']
                            else:
                                bare_cmd += ['-an']
                            if bare_graph:
                                bare_cmd += ['-filter_complex', bare_graph]

                            def build_bare(name, base=bare_cmd, clip_path=clip_path, pack_name=pack_name, fps=target_fps):
                                return [*base, *video_encoder.packaging_h264_args(
                                    w, h, visual=None, packaging=pack_name, name=name, fps=fps,
                                ), '-r', str(fps), *render_limits.output_args(), '-y', str(clip_path)]

                            logger.warning('Classic scene %d filter render failed; retrying without subtitle/title overlay', i)
                            fallback_proc = video_encoder.run_with_fallback(build_bare, run)
                            if fallback_proc.returncode == 0:
                                proc = fallback_proc
                                degrade_note = '字幕或标题滤镜渲染失败，已降级为纯净成片'
                                if degrade_note not in warnings:
                                    warnings.append(degrade_note)
                            elif _stderr_indicates_disk_full(fallback_proc.stderr):
                                raise OSError(errno.ENOSPC, '磁盘空间不足，无法写入渲染文件')
                        if proc.returncode and not scene_overlay and draft.layout == 'crop':
                            static_built = _build_filter(req, spec, None, None, None, draft.subtitle_style)
                            if static_built:
                                # Dynamic face-tracking crop expression failed on unusual SAR/dimensions;
                                # fall back to static center crop without overlays.
                                static_graph, static_last = static_built
                                static_graph = static_graph.replace(f'[fg]scale={w}:-2[fg2]', f'[fg]scale={w}:{h}:force_original_aspect_ratio=decrease[fg2]')
                                static_cmd = [get_ffmpeg_path(), '-v', 'error', *render_limits.input_args(), '-ss', str(scene.start), '-i', str(video)]
                                if keep_audio:
                                    static_cmd += ['-f', 'lavfi', '-i', 'anullsrc=channel_layout=stereo:sample_rate=48000']
                                static_cmd += ['-t', str(duration), '-map', f'[{static_last}]']
                                if keep_audio:
                                    static_graph = ';'.join(filter(None, [static_graph, audio.cut_filters(1, duration)]))
                                    static_cmd += ['-map', '[audioout]', '-c:a', 'pcm_s16le', '-ar', '48000', '-ac', '2']
                                else:
                                    static_cmd += ['-an']
                                if draft.caption_mask:
                                    static_graph, _ = _mask_captions(static_graph, draft.caption_mask)
                                static_cmd += ['-filter_complex', static_graph]

                                def build_static(name, base=static_cmd, clip_path=clip_path, pack_name=pack_name, fps=target_fps):
                                    return [*base, *video_encoder.packaging_h264_args(
                                        w, h, visual=None, packaging=pack_name, name=name, fps=fps,
                                    ), '-r', str(fps), *render_limits.output_args(), '-y', str(clip_path)]

                                logger.warning('Classic scene %d crop render failed; retrying with static center crop', i)
                                static_proc = video_encoder.run_with_fallback(build_static, run)
                                if static_proc.returncode == 0:
                                    proc = static_proc
                                    degrade_note = '动态构图渲染失败，已降级为居中构图成片'
                                    if degrade_note not in warnings:
                                        warnings.append(degrade_note)
                                elif _stderr_indicates_disk_full(static_proc.stderr):
                                    raise OSError(errno.ENOSPC, '磁盘空间不足，无法写入渲染文件')
                        if proc.returncode and not scene_overlay:
                            # Level 4 ultimate safe software fallback (PYTHON-FASTAPI-6D):
                            # strip complex filtergraphs, hardware encoders, and anullsrc mixing
                            # so odd dimensions / broken SAR / Windows encoder quirks still export.
                            sw = max(2, w - (w % 2))
                            sh = max(2, h - (h % 2))
                            safe_vf = (
                                f'scale={sw}:{sh}:force_original_aspect_ratio=decrease,'
                                f'pad={sw}:{sh}:(ow-iw)/2:(oh-ih)/2:black,setsar=1,format=yuv420p'
                            )
                            safe_base = [
                                get_ffmpeg_path(), '-v', 'error', *render_limits.input_args(),
                                '-ss', str(scene.start), '-i', str(video),
                                '-t', str(duration),
                                '-vf', safe_vf,
                                '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '23', '-pix_fmt', 'yuv420p',
                                '-r', str(target_fps),
                                *render_limits.output_args(),
                            ]
                            safe_audio_args = (
                                ['-map', '0:v:0', '-map', '0:a:0?', '-c:a', 'pcm_s16le', '-ar', '48000', '-ac', '2']
                                if keep_audio else ['-map', '0:v:0', '-an']
                            )
                            logger.warning('Classic scene %d failed; retrying with ultimate software compatibility fallback', i)
                            safe_proc = run([*safe_base, *safe_audio_args, '-y', str(clip_path)])
                            if safe_proc.returncode and _stderr_indicates_disk_full(safe_proc.stderr):
                                raise OSError(errno.ENOSPC, '磁盘空间不足，无法写入渲染文件')
                            if safe_proc.returncode and keep_audio:
                                logger.warning('Software compatibility fallback with audio failed on scene %d; retrying video-only', i)
                                safe_proc = run([*safe_base, '-map', '0:v:0', '-an', '-y', str(clip_path)])
                                if safe_proc.returncode and _stderr_indicates_disk_full(safe_proc.stderr):
                                    raise OSError(errno.ENOSPC, '磁盘空间不足，无法写入渲染文件')
                            if safe_proc.returncode == 0:
                                proc = safe_proc
                                degrade_note = '复杂渲染失败，已自动降级为兼容模式成片'
                                if degrade_note not in warnings:
                                    warnings.append(degrade_note)
                        if proc.returncode:
                            raise RuntimeError('渲染镜头失败：' + proc.stderr[-600:])
                        parts.append(clip_path)
                        progress(round(10 + (i+1) / len(draft.scenes) * 80))
                    break
                except (project_cancellation.ProjectDeleted, project_cancellation.JobStopped):
                    raise
                except OSError as os_err:
                    if getattr(os_err, 'errno', None) in {errno.ENOSPC, errno.EDQUOT, errno.EROFS} or getattr(os_err, 'winerror', None) in {112, 39}:
                        raise
                    if overlay_path is None or overlay_retried:
                        raise
                    from backend.services.studio.packaging_html import OverlayJob
                    packaging_html.report_overlay_failure(os_err)
                    overlay_path = None
                    overlay_job = OverlayJob(None, 'classic', True, 'capture', 'capture', 'downgraded', requested_template=html_template or 'classic')
                    overlay_retried = True
                except HtmlRetry:
                    if overlay_retried:
                        raise RuntimeError('渲染镜头失败') from None
                    overlay_retried = True
                except Exception as error:
                    # A hang, filter error or encode error on the HTML path becomes classic.
                    # The classic retry, and a deleted project, still fail the export.
                    if overlay_path is None or overlay_retried:
                        raise
                    from backend.services.studio.packaging_html import OverlayJob
                    packaging_html.report_overlay_failure(error)
                    overlay_path = None
                    overlay_job = OverlayJob(None, 'classic', True, 'capture', 'capture', 'downgraded', requested_template=html_template or 'classic')
                    overlay_retried = True
            concat = folder / 'parts.txt'
            durations = [audio.scene_duration(scene) for scene in draft.scenes]
            # One listing for classic and HTML overlay. Surrounding quotes break paths that contain '.
            from backend.services.studio.packaging_html import concat_quote
            concat.write_text(''.join(f"file {concat_quote(part)}\nduration {duration:.9f}\n" for part, duration in zip(parts, durations)), encoding='utf-8')
            # Encode AAC only once. Per-cut AAC packets add encoder delay and can
            # leave mismatched stream layouts when a selected interval is silent.
            plain_audio_filter = 'aresample=48000:async=1:first_pts=0'
            audio_filter = None
            if keep_audio:
                # Preview and QA both expect -14 LUFS / -1 dBTP. Classic mixes measured
                # around -22 LUFS when this pass was HTML-only. A failed measurement
                # keeps the plain resample.
                measured = audio.measure_loudnorm(['-f', 'concat', '-safe', '0', '-i', str(concat)], project_cancellation.run, max(120, sum(durations)))
                audio_filter = audio.loudnorm_filter(measured)

            def _concat_cmd(af: str | None):
                built_cmd = [get_ffmpeg_path(), '-v', 'error', '-f', 'concat', '-safe', '0', '-i', str(concat), '-map', '0:v:0', '-c:v', 'copy']
                if keep_audio and af:
                    built_cmd += ['-map', '0:a:0', '-af', af, '-c:a', 'aac', '-b:a', '160k']
                else:
                    built_cmd += ['-an']
                built_cmd += ['-t', str(sum(durations)), '-movflags', '+faststart', '-y', str(partial)]
                return built_cmd
            concat_timeout = max(180, sum(durations) * 2)
            try:
                project_cancellation.run(_concat_cmd(audio_filter), check=True, capture_output=True, timeout=concat_timeout)
            except subprocess.CalledProcessError:
                if not keep_audio or not audio_filter or audio_filter == plain_audio_filter:
                    raise
                logger.warning('Concat loudnorm failed; retrying concat with plain audio resample')
                try:
                    partial.unlink(missing_ok=True)
                except OSError:
                    pass
                project_cancellation.run(_concat_cmd(plain_audio_filter), check=True, capture_output=True, timeout=concat_timeout)
            from backend.services.output_branding import append_outro
            body_seconds = None
            if brand_outro:
                # the outro must not mask a short main body; validate the body alone
                # (<= tolerance) before it is concatenated with the end card.
                body_probe = _probe(partial)
                body_fps = body_probe.get('fps') or target_fps
                body_seconds = _decoded_video_seconds(partial, body_fps, sum(durations))
                if body_seconds < sum(durations) - _tolerance(body_fps):
                    raise UserFacingError('渲染输出无效，请重新导出', code='frame_extract_failed')
            if features:
                from backend.services.studio.motion_spec_v3 import motion_spec_v3_enabled
                if motion_spec_v3_enabled(features) and draft.aspect == 'portrait':
                    from backend.services.studio import motion_pipeline
                    _workflow_mode, _skin = _project_motion_prefs(project_id)
                    motion_entries = entries
                    if not motion_entries:
                        try:
                            motion_entries = _load_srt_entries(project_id)
                        except Exception:
                            motion_entries = []
                    motion_pipeline.enhance_rendered_clip(
                        draft=draft,
                        entries=motion_entries,
                        rendered_path=partial,
                        features=features,
                        html_template=html_template,
                        preferred_skin=_skin,
                    )
            outro_report = {}
            outro_applied = append_outro(partial, ready, width=w, height=h, enabled=brand_outro, report=outro_report)
            if brand_outro and not outro_applied:
                warnings.append('品牌片尾未能添加，已保留成片')
        if overlay_job is not None and overlay_job.downgraded and template_registry.is_html_template(getattr(overlay_job, 'requested_template', None)):
            from backend.services.packaging_runtime import downgrade_warning
            hint = downgrade_warning(overlay_job.downgrade_reason)
            if hint and hint not in warnings:
                warnings.append(hint)
        validated = _probe(ready)
        duration = validated.get('duration') or 0
        if (not ready.is_file() or ready.stat().st_size == 0 or
                not math.isfinite(duration) or duration <= 0 or
                not validated.get('width') or not validated.get('height')):
            raise UserFacingError('渲染输出无效，请重新导出', code='frame_extract_failed')
        # probe metadata survives a truncated mp4 (faststart moov up front); only a
        # full decode proves every frame is readable before the file replaces the saved video.
        # a clean cut at a packet boundary decodes without errors but short, so the
        # decoded extent must also match the container and the drafted content.
        # a decode timeout stays a typed TimeoutExpired (error_code=timeout).
        fps = validated.get('fps') or target_fps
        tolerance = _tolerance(fps)
        decoded_seconds = _decoded_video_seconds(ready, fps, duration)
        if (decoded_seconds < duration - tolerance
                or decoded_seconds < sum(durations) - tolerance
                or (outro_applied and body_seconds is not None and decoded_seconds <= body_seconds)):
            raise UserFacingError('渲染输出无效，请重新导出', code='frame_extract_failed')
        # with the outro, the total must match body + the outro actually used
        # (|decoded - (body + outro)| <= 0.5 s); container metadata alone can look normal.
        # an applied outro always carries a positive duration; never skip the check.
        outro_seconds = outro_report.get('outro_seconds') if outro_applied else None
        if outro_applied and (not isinstance(outro_seconds, (int, float)) or not math.isfinite(outro_seconds) or outro_seconds <= 0):
            raise UserFacingError('渲染输出无效，请重新导出', code='frame_extract_failed')
        if (outro_applied and body_seconds is not None
                and abs(decoded_seconds - (body_seconds + outro_seconds)) > 0.5):
            raise UserFacingError('渲染输出无效，请重新导出', code='frame_extract_failed')
        project_cancellation.checkpoint(project_id)
        _replace_output(ready, output)
        result = {'title': draft.title, 'duration': duration, 'width': w, 'height': h, 'warnings': warnings, 'outro_applied': outro_applied}
        result['preview_timeline'] = [[scene.start, scene.end, offset] for scene, offset in zip(draft.scenes, offsets)]
        try:
            from backend.services.studio import framing as _framing
            track_path = out_dir / f'{job_id}.framing_track.json'
            src_w = int(info.get('width') or w)
            src_h = int(info.get('height') or h)
            _framing.export_framing_track(draft, src_w, src_h, window=(w, h), fps=10.0, out_path=track_path)
            result['framing_track_path'] = str(track_path)
        except Exception as _track_exc:  # noqa: BLE001
            logger.debug('Framing track sidecar export skipped: %s', _track_exc)
        if overlay_job is not None:
            from backend.services import video_encoder
            result['template_render'] = _template_report(overlay_job, video_encoder.encoder())
            result['template'] = overlay_job.template
            result['requested_template'] = overlay_job.requested_template
        else:
            requested = requested_template if template_registry.is_valid_style(requested_template) else 'classic'
            result['template'] = 'classic'
            result['requested_template'] = requested
        return result
    finally:
        for leftover in (partial, ready):
            try:
                leftover.unlink(missing_ok=True)
            except OSError:
                pass
