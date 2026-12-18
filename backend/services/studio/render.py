"""Render immutable draft snapshots using the existing ffmpeg layout/subtitle code.

Facade module: core implementation is split by responsibility into
``backend/services/studio/render_parts/``.
"""
from __future__ import annotations

import errno
import logging
import math
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from backend.core import project_cancellation
from backend.core.failure_codes import UserFacingError
from backend.services import render_limits
from backend.services.publish_export import (
    ExportRequest,
    _build_filter,
    _load_srt_entries,
    _probe,
    resolve_cjk_font,
    slice_srt,
    subtitle_line_limit,
)
from backend.services.studio import audio, title_art
from backend.services.studio.intelligence import text_json, validate_scenes
from backend.services.studio.models import Draft, Scene
from backend.services.studio.render_parts.encoder import _encode_draft
from backend.services.studio.render_parts.packaging_prep import (
    _apply_cue_translation,
    _cue_number,
    _mask_captions,
    _needs_translation,
    _parse_translated_cues,
    _restore_source_captions,
    _stack_simultaneous_source_captions,
    _translate_hook_and_cues,
    _translate_unedited_packaging_cues,
    recover_empty_packaging,
)
from backend.services.studio.render_parts.preflight_and_probe import (
    _canvas_matches_frame,
    _check_render_disk_space,
    _clamp_scenes_to_video_stream,
    _decoded_extent,
    _decoded_video_seconds,
    _existing_ancestor,
    _html_picture_filter,
    _output_offsets,
    _project_motion_prefs,
    _replace_output,
    _resolve_project_camera_path,
    _source_duration_for_render,
    _stderr_indicates_disk_full,
    _template_report,
    _tolerance,
    clamp_scenes_to_video_stream,
)
from backend.services.studio.store import directory
from backend.services.studio.templates import registry as template_registry
from backend.services.studio.titles import template_filters
from backend.utils.ffmpeg_utils import get_ffmpeg_path

logger = logging.getLogger(__name__)
_SUBTITLE_TRANSLATION_PROMPT = (
    '将 title 和 cues 翻译成指定语言。cues 是带编号 n 的字幕，按编号逐条翻译，'
    '不要合并、拆分或增删条目，不添加事实。'
    '只返回 {"title":"...","cues":[{"n":1,"text":"..."}]}。'
)
_VALID_MOTION_SKINS = ('kinetic_frameless', 'warm_paper_collage', 'swiss_editorial')
_MIN_RENDER_DISK_BYTES = 256 * 1024 * 1024
_MAX_RENDER_DISK_BYTES = 1024 * 1024 * 1024
_RENDER_BYTES_PER_SEC = 2 * 1024 * 1024
_DISK_FULL_TOKENS = (
    'no space left on device',
    'not enough space on the disk',
    'disk full',
    'enospc',
)


def render_draft(
    project_id,
    video,
    draft: Draft,
    job_id,
    progress,
    *,
    brand_outro=False,
    html_template=None,
    html_fallback=None,
    features=None,
    safe_area='xiaohongshu',
    requested_template=None,
):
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
    if isinstance(features, dict) and features.get('qa_gate_blocking') == 'block' and draft.subtitles and keep_audio:
        if packaged or draft.language != 'source':
            raise UserFacingError(
                'Strict caption QA requires source-language, unmodified subtitles; review other exports manually.',
                code='subtitle_setup',
            )
        from backend.services.studio.qa.caption_coverage import require_caption_coverage
        from backend.core.job_budget import pause_clip_job_budget
        with pause_clip_job_budget():
            require_caption_coverage(Path(video), draft.scenes, entries)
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


__all__ = [
    'Draft',
    'ExportRequest',
    'Scene',
    '_DISK_FULL_TOKENS',
    '_MAX_RENDER_DISK_BYTES',
    '_MIN_RENDER_DISK_BYTES',
    '_RENDER_BYTES_PER_SEC',
    '_SUBTITLE_TRANSLATION_PROMPT',
    '_VALID_MOTION_SKINS',
    '_apply_cue_translation',
    '_build_filter',
    '_canvas_matches_frame',
    '_check_render_disk_space',
    '_clamp_scenes_to_video_stream',
    '_cue_number',
    '_decoded_extent',
    '_decoded_video_seconds',
    '_encode_draft',
    '_existing_ancestor',
    '_html_picture_filter',
    '_load_srt_entries',
    '_mask_captions',
    '_needs_translation',
    '_output_offsets',
    '_parse_translated_cues',
    '_probe',
    '_project_motion_prefs',
    '_replace_output',
    '_resolve_project_camera_path',
    '_restore_source_captions',
    '_source_duration_for_render',
    '_stack_simultaneous_source_captions',
    '_stderr_indicates_disk_full',
    '_template_report',
    '_tolerance',
    '_translate_hook_and_cues',
    '_translate_unedited_packaging_cues',
    'audio',
    'clamp_scenes_to_video_stream',
    'directory',
    'errno',
    'get_ffmpeg_path',
    'logger',
    'math',
    'os',
    'project_cancellation',
    'recover_empty_packaging',
    'render_draft',
    'render_limits',
    'resolve_cjk_font',
    'shutil',
    'slice_srt',
    'subprocess',
    'subtitle_line_limit',
    'tempfile',
    'template_filters',
    'template_registry',
    'text_json',
    'title_art',
    'validate_scenes',
]
