"""Zero-key 15-second real demo clip renderer (v1.8.0 Growth Feature).

Reuses the bundled ``backend/assets/example/source.mp4`` and first 7 cues of
``source.srt`` (0.0s -> 15.67s) with zero LLM calls ($0.00 server cost) and
0 KB extra installer size, rendering a real MP4 via the local Studio engine
(FFmpeg + HTML Template) using whichever style the user selected on Home.
"""
from __future__ import annotations

import logging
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
from backend.services.studio.models import Draft, Packaging, PackagingCue, PackagingMark, Scene
from backend.services.studio.templates import catalog, registry
from backend.services.studio.templates.spec import is_valid_template_slug

logger = logging.getLogger(__name__)

ASSETS_DIR = Path(__file__).resolve().parents[2] / 'assets' / 'example'
EXAMPLE_VIDEO = ASSETS_DIR / 'source.mp4'
EXAMPLE_SRT = ASSETS_DIR / 'source.srt'

TRIAL_START_SEC = 0.0
TRIAL_END_SEC = 15.67
TRIAL_CUT_TIMEOUT_SEC = 60

_ALLOWED_PLATFORMS = frozenset({'xiaohongshu', 'douyin', 'bilibili', 'youtube_shorts', 'tiktok', 'reels'})

# Exact first 7 cues of backend/assets/example/source.srt (00:00:00,000 -> 00:00:15,670)
# paired with curated Chinese translations so zero LLM tokens are spent.
_TRIAL_CUES: tuple[tuple[str, str, str, str], ...] = (
    ('00:00:00,000', '00:00:02,550', 'You said we did not have our best last', '你说过去这 12 个月并不是我们最好的一年'),
    ('00:00:02,560', '00:00:04,550', '12 months ever, which is mostly my', '这很大程度上是我的责任'),
    ('00:00:04,560', '00:00:06,630', 'fault, but we are about to have our best', '但我们即将迎来史上最好的'),
    ('00:00:06,640', '00:00:09,110', '12 months. What did you mean by that?', '12 个月，你这话是什么意思？'),
    ('00:00:09,120', '00:00:11,270', 'Best 12 months yet.', '史上最好的 12 个月。'),
    ('00:00:11,280', '00:00:14,550', 'I think we clearly had some missteps as', '我认为我们作为一家公司确实走过一些弯路'),
    ('00:00:14,560', '00:00:15,670', 'a company, which will happen periodically.', '这在所难免，但好戏才刚开始。'),
)


def _format_srt(*, bilingual: bool) -> str:
    blocks: list[str] = []
    for idx, (start, end, en, zh) in enumerate(_TRIAL_CUES, start=1):
        text = f'{zh}\n{en}' if bilingual else en
        blocks.append(f'{idx}\n{start} --> {end}\n{text}\n')
    return '\n'.join(blocks)


def _trim_example_video(source: Path, target: Path) -> None:
    """Trim bundled Sam Altman sample to 0.0 -> 15.67s locally via FFmpeg."""
    from backend.utils.ffmpeg_utils import get_ffmpeg_path

    target.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg = get_ffmpeg_path()
    fast_cmd = [
        ffmpeg, '-nostdin', '-v', 'error', '-y',
        '-ss', f'{TRIAL_START_SEC:.3f}', '-to', f'{TRIAL_END_SEC:.3f}',
        '-i', str(source),
        '-c', 'copy', '-avoid_negative_ts', 'make_zero',
        '-movflags', '+faststart', str(target),
    ]
    fallback_cmd = [
        ffmpeg, '-nostdin', '-v', 'error', '-y',
        '-ss', f'{TRIAL_START_SEC:.3f}', '-to', f'{TRIAL_END_SEC:.3f}',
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
                timeout=TRIAL_CUT_TIMEOUT_SEC,
            )
            if target.is_file() and target.stat().st_size > 1024:
                return
        except subprocess.TimeoutExpired:
            target.unlink(missing_ok=True)
            if idx == 1:
                raise UserFacingError('试剪片段准备超时，请稍后重试', code='timeout') from None
        except (subprocess.CalledProcessError, OSError):
            target.unlink(missing_ok=True)
            if idx == 1:
                raise UserFacingError('试剪示例视频准备失败，请稍后重试', code='frame_extract_failed') from None


def resolve_trial_template(template_id: str | None) -> tuple[str, str, bool]:
    """Resolve user-selected template (installing from catalog if remote), falling back to ``editorial``."""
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
                'Trial clip remote template %s unavailable (%s); falling back to editorial',
                requested, type(exc).__name__,
            )
    return 'editorial', requested, requested != 'editorial'


def start_trial_clip(
    db: Session,
    *,
    template_id: str = 'editorial',
    platform: str = 'xiaohongshu',
    language: str = 'zh',
    aspect: Literal['portrait', 'landscape', 'original'] = 'portrait',
) -> dict[str, Any]:
    """Create a zero-key 15s trial project and dispatch a real local Studio render job."""
    if not EXAMPLE_VIDEO.is_file():
        raise UserFacingError('当前安装包缺少内置试剪素材', code='missing_resource')

    # Pre-flight >= 2 GB disk guard before creating any files or DB rows.
    check_heavy_job_disk_space((get_data_directory(),))

    resolved_template, requested_template, fallback_used = resolve_trial_template(template_id)
    safe_platform = platform if platform in _ALLOWED_PLATFORMS else 'xiaohongshu'
    is_zh = not (language or 'zh').lower().startswith('en')
    norm_aspect: Literal['portrait', 'landscape', 'original'] = (
        aspect if aspect in ('portrait', 'landscape', 'original') else 'portrait'
    )

    project_id = f'trial-{uuid.uuid4().hex[:10]}'
    title = 'Sam Altman · 史上最好的 12 个月（15s 试剪）' if is_zh else 'Sam Altman · Best 12 Months Yet (15s Demo)'
    now_utc = datetime.now(timezone.utc)

    project_dir = get_project_directory(project_id)
    raw_dir = project_dir / 'raw'
    raw_dir.mkdir(parents=True, exist_ok=True)
    input_video = raw_dir / 'input.mp4'
    _trim_example_video(EXAMPLE_VIDEO, input_video)

    en_srt = _format_srt(bilingual=False)
    bilingual_srt = _format_srt(bilingual=True)
    (raw_dir / 'input.srt').write_text(en_srt, encoding='utf-8')
    (raw_dir / 'bilingual.srt').write_text(bilingual_srt, encoding='utf-8')

    project = Project(
        id=project_id,
        name=title,
        description='Zero-key 15-second trial clip rendered locally with AutoClip Studio',
        project_type=ProjectType.SPEECH,
        status=ProjectStatus.COMPLETED,
        video_path=str(input_video),
        video_duration=int(round(TRIAL_END_SEC)),
        completed_at=now_utc,
        processing_config={
            'trial_clip': True,
            'skip_provider_telemetry': True,
            'smart_import': True,
            'html_template': resolved_template,
            'requested_template': requested_template,
            'creative': {
                'goal': 'content',
                'aspect': norm_aspect,
                'language': 'zh' if is_zh else 'en',
            },
        },
    )
    db.add(project)
    db.commit()

    draft_id = 'trial-draft-1'
    cue_times = (
        (0.0, 2.55),
        (2.56, 4.55),
        (4.56, 6.63),
        (6.64, 9.11),
        (9.12, 11.27),
        (11.28, 14.55),
        (14.56, 15.67),
    )
    packaging_cues = [
        PackagingCue(
            start=start,
            end=end,
            text=zh if is_zh else en,
            source_text=en if is_zh else None,
        )
        for (start, end), (_, _, en, zh) in zip(cue_times, _TRIAL_CUES, strict=True)
    ]
    packaging = Packaging(
        version=2,
        template='editorial' if resolved_template == 'classic' else resolved_template,
        audience_language='zh' if is_zh else 'en',
        source_language='en',
        title_lines=(
            ['史上最好的 12 个月', '走过弯路，好戏才刚开始']
            if is_zh
            else ['Best 12 Months Yet', 'Missteps happen, now we build']
        ),
        kicker='Sam Altman',
        cues=packaging_cues,
        emphasis=[
            PackagingMark(at=5.2, text='史上最好' if is_zh else 'Best 12 months'),
            PackagingMark(at=9.5, text='好戏才刚开始' if is_zh else 'Best yet'),
        ],
    )
    draft = Draft(
        id=draft_id,
        title=title,
        hook='Best 12 months yet.',
        scenes=[
            Scene(
                id='s1',
                label=title,
                start=TRIAL_START_SEC,
                end=TRIAL_END_SEC,
                evidence='Best 12 months yet. I think we clearly had some missteps as a company.',
            )
        ],
        language='zh' if is_zh else 'en',
        aspect=norm_aspect,
        layout='crop' if norm_aspect == 'portrait' else 'fit',
        subtitles=True,
        subtitle_mode='bilingual' if is_zh else 'single',
        html_template=None if resolved_template == 'classic' else resolved_template,
        packaging=packaging,
        updated_at=store.now(),
        origin='trial_clip',
    )

    def _init_workspace(data: dict) -> None:
        data['drafts'] = [draft.model_dump()]
        data['generation'] = {
            'status': 'completed',
            'template': resolved_template,
            'requested_template': requested_template,
            'html_template': resolved_template,
            'recommended_template': resolved_template,
            'trial_clip': True,
            'skip_provider_telemetry': True,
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
        'duration_sec': TRIAL_END_SEC,
        'title': title,
    }
