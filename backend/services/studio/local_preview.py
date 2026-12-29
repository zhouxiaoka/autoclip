"""Zero-key 30-second local style preview renderer for the user's own video (Scheme A).

Completely skips LLM calls ($0.00 server cost, zero API key required):
- Pre-flight >= 2 GB disk guard.
- Probes user video dimensions/rotation & duration; trims 0 -> min(duration, 5..30s).
- Smart aspect preservation: ``aspect='auto'`` keeps landscape footage ``original``
  (never blindly cropping a 16:9 two-speaker shot into half a face).
- Honest 3-tier subtitles: provided SRT -> already-installed local ASR (never triggers
  a 1 GB download) -> clean subtitle-free render (``subtitle_mode='none'``).
- Dispatches real local Studio FFmpeg + HTML Template render via ``jobs.export(...)``.
"""
from __future__ import annotations

import json
import logging
import re
import subprocess
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from sqlalchemy.orm import Session

from backend.core.desktop_env_guard import check_heavy_job_disk_space
from backend.core.failure_codes import UserFacingError
from backend.core.path_utils import get_data_directory, get_project_directory
from backend.models.project import Project, ProjectStatus, ProjectType
from backend.services.studio import jobs, store
from backend.services.studio.models import Draft, Packaging, PackagingCue, Scene
from backend.services.studio.templates import catalog, registry
from backend.services.studio.templates.spec import is_valid_template_slug

logger = logging.getLogger(__name__)

ALLOWED_VIDEO_EXTS = frozenset({'.mp4', '.mov', '.mkv', '.webm', '.m4v'})
_ALLOWED_PLATFORMS = frozenset({'xiaohongshu', 'douyin', 'bilibili', 'youtube_shorts', 'tiktok', 'reels'})
_TRIM_TIMEOUT_SEC = 90
_PROBE_TIMEOUT_SEC = 15

_SRT_TIME_RE = re.compile(
    r'(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})\s*-->\s*(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})'
)


def clean_video_title(filename: str | None, *, is_zh: bool = True) -> str:
    """Turn an uploaded filename into a clean display title (no extension/underscores)."""
    stem = Path(filename or '').stem
    cleaned = re.sub(r'[_\-]+', ' ', stem)
    cleaned = re.sub(r'\s+', ' ', cleaned).strip()
    if not cleaned:
        return '我的风格样片' if is_zh else 'My Style Preview'
    return cleaned[:60]


def clamp_preview_duration(max_duration_sec: float | int | None) -> float:
    try:
        val = float(max_duration_sec if max_duration_sec is not None else 30.0)
    except (TypeError, ValueError):
        val = 30.0
    return max(5.0, min(30.0, val))


def probe_video_info(video_path: Path) -> tuple[int, int, float]:
    """Return (display_width, display_height, duration_sec) respecting rotation metadata."""
    from backend.utils.ffmpeg_utils import get_ffprobe_path

    ffprobe = get_ffprobe_path()
    try:
        proc = subprocess.run(
            [
                ffprobe, '-v', 'error',
                '-select_streams', 'v:0',
                '-show_entries', 'stream=width,height:stream_tags=rotate:stream_side_data=rotation:format=duration',
                '-of', 'json',
                str(video_path),
            ],
            capture_output=True,
            text=True,
            encoding='utf-8',
            errors='replace',
            stdin=subprocess.DEVNULL,
            timeout=_PROBE_TIMEOUT_SEC,
            check=False,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return 1080, 1920, 30.0
        payload = json.loads(proc.stdout)
    except Exception as exc:
        logger.debug('local_preview ffprobe fallback (%s)', type(exc).__name__)
        return 1080, 1920, 30.0

    width, height = 1080, 1920
    rotation = 0
    streams = payload.get('streams') or []
    if streams and isinstance(streams[0], dict):
        s0 = streams[0]
        if isinstance(s0.get('width'), int) and s0['width'] > 0:
            width = s0['width']
        if isinstance(s0.get('height'), int) and s0['height'] > 0:
            height = s0['height']
        tags = s0.get('tags') or {}
        if isinstance(tags, dict) and tags.get('rotate') is not None:
            try:
                rotation = int(float(tags['rotate']))
            except (TypeError, ValueError):
                rotation = 0
        for sd in s0.get('side_data_list') or []:
            if isinstance(sd, dict) and sd.get('rotation') is not None:
                try:
                    rotation = int(float(sd['rotation']))
                except (TypeError, ValueError):
                    pass
    if abs(rotation) % 180 == 90:
        width, height = height, width

    duration = 30.0
    raw_dur = (payload.get('format') or {}).get('duration') if isinstance(payload.get('format'), dict) else None
    try:
        parsed_dur = float(raw_dur)
        if parsed_dur > 0:
            duration = parsed_dur
    except (TypeError, ValueError):
        pass
    return width, height, duration


def resolve_preview_aspect(
    requested: str | None,
    width: int,
    height: int,
) -> tuple[Literal['portrait', 'landscape', 'original'], Literal['crop', 'fit']]:
    """Smart aspect selection: ``auto`` keeps landscape footage ``original`` so faces are never sliced."""
    norm = (requested or 'auto').strip().lower()
    if norm == 'portrait':
        return 'portrait', 'crop'
    if norm == 'landscape':
        return 'landscape', 'fit'
    if norm == 'original':
        return 'original', 'fit'
    # auto: portrait footage -> portrait; landscape footage -> original (safe framing)
    if width > height:
        return 'original', 'fit'
    return 'portrait', 'crop'


def _trim_video(source: Path, target: Path, duration_sec: float) -> None:
    from backend.utils.ffmpeg_utils import get_ffmpeg_path

    target.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg = get_ffmpeg_path()
    fast_cmd = [
        ffmpeg, '-nostdin', '-v', 'error', '-y',
        '-ss', '0', '-to', f'{duration_sec:.3f}',
        '-i', str(source),
        '-c', 'copy', '-avoid_negative_ts', 'make_zero',
        '-movflags', '+faststart', str(target),
    ]
    fallback_cmd = [
        ffmpeg, '-nostdin', '-v', 'error', '-y',
        '-ss', '0', '-to', f'{duration_sec:.3f}',
        '-i', str(source),
        '-c:v', 'libx264', '-preset', 'ultrafast', '-crf', '22',
        '-c:a', 'aac', '-b:a', '128k',
        '-movflags', '+faststart', str(target),
    ]
    for idx, cmd in enumerate((fast_cmd, fallback_cmd)):
        try:
            subprocess.run(
                cmd,
                check=True,
                capture_output=True,
                stdin=subprocess.DEVNULL,
                timeout=_TRIM_TIMEOUT_SEC,
            )
            if target.is_file() and target.stat().st_size > 1024:
                return
        except subprocess.TimeoutExpired:
            target.unlink(missing_ok=True)
            if idx == 1:
                raise UserFacingError('本地样片截取超时，请换一条较短的视频重试', code='timeout') from None
        except (subprocess.CalledProcessError, OSError):
            target.unlink(missing_ok=True)
            if idx == 1:
                raise UserFacingError('无法读取该视频文件，请确认文件完整后重试', code='frame_extract_failed') from None


def _parse_srt_ts(h: str, m: str, s: str, ms: str) -> float:
    ms_padded = ms.ljust(3, '0')[:3]
    return int(h) * 3600 + int(m) * 60 + int(s) + int(ms_padded) / 1000.0


def _fmt_srt_ts(sec: float) -> str:
    total_ms = max(0, int(round(sec * 1000)))
    h = total_ms // 3_600_000
    rem = total_ms % 3_600_000
    m = rem // 60_000
    rem %= 60_000
    s = rem // 1000
    ms = rem % 1000
    return f'{h:02d}:{m:02d}:{s:02d},{ms:03d}'


def clip_and_align_srt(srt_text: str, max_sec: float) -> tuple[str, list[PackagingCue]]:
    """Keep SRT cues overlapping 0..max_sec, clamped cleanly to [0, max_sec]."""
    blocks = re.split(r'\r?\n\s*\r?\n', (srt_text or '').strip())
    kept_blocks: list[str] = []
    cues: list[PackagingCue] = []
    idx = 0
    for block in blocks:
        lines = [line.strip() for line in block.splitlines() if line.strip()]
        if not lines:
            continue
        time_idx = next((i for i, ln in enumerate(lines) if _SRT_TIME_RE.search(ln)), -1)
        if time_idx < 0:
            continue
        m = _SRT_TIME_RE.search(lines[time_idx])
        if not m:
            continue
        start = _parse_srt_ts(m.group(1), m.group(2), m.group(3), m.group(4))
        end = _parse_srt_ts(m.group(5), m.group(6), m.group(7), m.group(8))
        if start >= max_sec or end <= 0.0:
            continue
        clamped_start = max(0.0, start)
        clamped_end = min(max_sec, end)
        if clamped_end - clamped_start < 0.05:
            continue
        text_lines = lines[time_idx + 1:]
        if not text_lines:
            continue
        joined = ' '.join(text_lines).strip()
        if not joined:
            continue
        idx += 1
        kept_blocks.append(f'{idx}\n{_fmt_srt_ts(clamped_start)} --> {_fmt_srt_ts(clamped_end)}\n' + '\n'.join(text_lines) + '\n')
        cues.append(PackagingCue(start=round(clamped_start, 3), end=round(clamped_end, 3), text=joined[:160]))
    return '\n'.join(kept_blocks), cues


def _local_asr_ready() -> bool:
    """Return True ONLY when a local ASR model (SenseVoice or Whisper) is already installed on disk."""
    try:
        from backend.services.studio import readiness
        if readiness._sensevoice_ready():
            return True
        if readiness._whisper_ready_fallback() is not None:
            return True
    except Exception:
        return False
    return False


def _try_local_asr_for_preview(video_path: Path, srt_out: Path, max_sec: float) -> tuple[str, list[PackagingCue]]:
    """Best-effort local ASR on <=30s clip ONLY if local model is already installed (never downloads)."""
    if not _local_asr_ready():
        return '', []
    try:
        from backend.utils.speech_recognizer import generate_subtitle_for_video
        produced = generate_subtitle_for_video(video_path, output_path=srt_out)
        if produced and Path(produced).is_file():
            raw_text = Path(produced).read_text(encoding='utf-8', errors='replace')
            return clip_and_align_srt(raw_text, max_sec)
    except Exception as exc:
        logger.warning('local_preview optional local ASR skipped (%s)', type(exc).__name__)
    return '', []


def resolve_preview_template(template_id: str | None) -> tuple[str, str, bool]:
    """Resolve any of 353+ styles (installing remote template when online, falling back to editorial)."""
    requested = (template_id or 'editorial').strip().lower() or 'editorial'
    if requested == 'classic':
        return 'classic', 'classic', False
    if registry.is_html_template(requested):
        return requested, requested, False
    if is_valid_template_slug(requested):
        try:
            remote_entry = catalog.get_remote_entry(requested)
            if remote_entry is None:
                try:
                    catalog.sync_catalog(force=False)
                except catalog.TemplateCatalogError:
                    pass
                remote_entry = catalog.get_remote_entry(requested)
            if remote_entry is not None:
                catalog.install_remote_template(requested)
                if registry.is_html_template(requested):
                    return requested, requested, False
        except Exception as exc:
            logger.warning(
                'Local preview remote template %s unavailable (%s); falling back to editorial',
                requested, type(exc).__name__,
            )
    return 'editorial', requested, requested != 'editorial'


def start_local_preview(
    db: Session,
    *,
    video_path: Path,
    original_filename: str | None = None,
    subtitle_text: str | None = None,
    template_id: str = 'editorial',
    platform: str = 'xiaohongshu',
    aspect: str = 'auto',
    language: str = 'zh',
    max_duration_sec: float = 30.0,
) -> dict[str, Any]:
    """Create a zero-key local preview project for the user's own video and dispatch real Studio render."""
    if not video_path.is_file() or video_path.stat().st_size == 0:
        raise UserFacingError('请上传有效的本地视频文件', code='validation')

    # Pre-flight >= 2 GB disk guard before creating project/output files.
    check_heavy_job_disk_space((get_data_directory(),))

    resolved_template, requested_template, fallback_used = resolve_preview_template(template_id)
    safe_platform = platform if platform in _ALLOWED_PLATFORMS else 'youtube_shorts'
    norm_lang = (language or 'source').strip().lower()
    is_zh = norm_lang.startswith('zh') or (
        norm_lang == 'source' and safe_platform in {'xiaohongshu', 'douyin', 'bilibili', 'wechat_channels', 'kuaishou'}
    )
    resolved_draft_language = 'source' if norm_lang == 'source' else ('zh' if is_zh else 'en')
    clamped_max = clamp_preview_duration(max_duration_sec)

    width, height, source_dur = probe_video_info(video_path)
    clip_dur = max(1.0, min(source_dur, clamped_max))
    resolved_aspect, resolved_layout = resolve_preview_aspect(aspect, width, height)

    project_id = f'preview-{uuid.uuid4().hex[:10]}'
    title = clean_video_title(original_filename or video_path.name, is_zh=is_zh)
    now_utc = datetime.now(timezone.utc)

    project_dir = get_project_directory(project_id)
    raw_dir = project_dir / 'raw'
    raw_dir.mkdir(parents=True, exist_ok=True)
    input_video = raw_dir / 'input.mp4'
    _trim_video(video_path, input_video, clip_dur)

    # 3-tier honest subtitle strategy (never fabricate fake subtitles)
    subtitle_mode: Literal['provided', 'local_asr', 'none'] = 'none'
    cues: list[PackagingCue] = []
    srt_path = raw_dir / 'input.srt'

    if subtitle_text and subtitle_text.strip():
        aligned_srt, parsed_cues = clip_and_align_srt(subtitle_text, clip_dur)
        if aligned_srt and parsed_cues:
            srt_path.write_text(aligned_srt, encoding='utf-8')
            cues = parsed_cues
            subtitle_mode = 'provided'
    if subtitle_mode == 'none':
        asr_srt, asr_cues = _try_local_asr_for_preview(input_video, srt_path, clip_dur)
        if asr_srt and asr_cues:
            srt_path.write_text(asr_srt, encoding='utf-8')
            cues = asr_cues
            subtitle_mode = 'local_asr'

    has_subtitles = subtitle_mode != 'none'

    project = Project(
        id=project_id,
        name=title,
        description='Zero-key local style preview rendered with AutoClip Studio',
        project_type=ProjectType.DEFAULT,
        status=ProjectStatus.COMPLETED,
        video_path=str(input_video),
        video_duration=int(round(clip_dur)),
        completed_at=now_utc,
        processing_config={
            'local_preview': True,
            'skip_provider_telemetry': True,
            'smart_import': True,
            'html_template': resolved_template,
            'requested_template': requested_template,
            'subtitle_mode': subtitle_mode,
            'creative': {
                'goal': 'content',
                'aspect': resolved_aspect,
                'language': resolved_draft_language,
            },
        },
    )
    db.add(project)
    db.commit()

    draft_id = 'preview-draft-1'
    packaging = Packaging(
        version=2,
        template='editorial' if resolved_template == 'classic' else resolved_template,
        audience_language='zh' if is_zh else 'en',
        source_language='zh' if is_zh else 'en',
        title_lines=[title[:28]],
        kicker='AutoClip',
        cues=cues,
        captions_enabled=has_subtitles,
    )
    draft = Draft(
        id=draft_id,
        title=title,
        hook='',
        scenes=[
            Scene(
                id='s1',
                label=title,
                start=0.0,
                end=round(clip_dur, 3),
                evidence=title,
            )
        ],
        language=resolved_draft_language,
        aspect=resolved_aspect,
        layout=resolved_layout,
        subtitles=has_subtitles,
        subtitle_mode='single',
        html_template=None if resolved_template == 'classic' else resolved_template,
        packaging=packaging,
        updated_at=store.now(),
        origin='local_preview',
    )

    def _init_workspace(data: dict) -> None:
        data['drafts'] = [draft.model_dump()]
        data['generation'] = {
            'status': 'completed',
            'template': resolved_template,
            'requested_template': requested_template,
            'html_template': resolved_template,
            'recommended_template': resolved_template,
            'local_preview': True,
            'skip_provider_telemetry': True,
            'subtitle_mode': subtitle_mode,
        }

    store.change(project_id, _init_workspace)

    job = jobs.export(
        project_id,
        draft,
        brand_outro=False,
        html_template=None if resolved_template == 'classic' else resolved_template,
        requested_template=requested_template,
        safe_area=safe_platform,
    )
    return {
        'project_id': project_id,
        'job_id': job['job_id'],
        'template_id': resolved_template,
        'requested_template': requested_template,
        'status': job.get('status', 'queued'),
        'fallback_used': fallback_used,
        'duration_sec': round(clip_dur, 2),
        'subtitle_mode': subtitle_mode,
        'aspect': resolved_aspect,
        'title': title,
    }
