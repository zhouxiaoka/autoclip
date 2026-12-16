"""Bundled example project: a finished, link-imported project users can open before configuring anything.

The bundled "source" is the three selected passages of the original interview stitched back to back
(see backend/assets/example/manifest.json), with subtitles rebased to that timeline. That keeps the
download small while every downstream step — editor, re-cut, render, cover, publish — runs on real
files. Clip files are cut from the stitched source on creation. Creating it is idempotent and needs
no model key.
"""
from __future__ import annotations

import base64
import errno
import json
import shutil
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy.orm import Session

from backend.core.failure_codes import UserFacingError
from backend.core.path_utils import get_project_directory
from backend.models.clip import Clip, ClipStatus
from backend.models.project import Project, ProjectStatus, ProjectType

ASSETS = Path(__file__).resolve().parents[1] / 'assets' / 'example'
MANIFEST = ASSETS / 'manifest.json'
EXAMPLE_FLAG = 'example'


def _copy_file(src: Path, dst: Path) -> None:
    """Copy bundled sample asset with Windows sharing-lock retry and clear disk-full error."""
    delays = (0.05, 0.1, 0.2, 0.4)
    for attempt in range(len(delays) + 1):
        try:
            shutil.copyfile(src, dst)
            return
        except PermissionError as error:
            if getattr(error, 'winerror', None) not in (5, 32, 33) or attempt == len(delays):
                raise
            time.sleep(delays[attempt])
        except OSError as error:
            if getattr(error, 'errno', None) == errno.ENOSPC or getattr(error, 'winerror', None) == 112:
                raise UserFacingError('磁盘空间不足，无法创建示例项目，请清理磁盘空间后重试') from None
            raise


def load_manifest() -> dict:
    return json.loads(MANIFEST.read_text(encoding='utf-8'))


def available() -> bool:
    if not MANIFEST.exists():
        return False
    meta = load_manifest()['project']
    return (ASSETS / meta['source']).exists() and (ASSETS / meta['subtitles']).exists()


def find_existing(db: Session) -> Project | None:
    # JSON columns differ across SQLite/Postgres; a small scan of completed projects is enough here.
    for project in db.query(Project).filter(Project.status == ProjectStatus.COMPLETED).all():
        if (project.processing_config or {}).get(EXAMPLE_FLAG):
            return project
    return None


def _seconds(timestamp: str) -> float:
    hours, minutes, rest = timestamp.split(':')
    return int(hours) * 3600 + int(minutes) * 60 + float(rest.replace(',', '.'))


def _safe_title(title: str) -> str:
    safe = ''.join(c for c in title if c.isalnum() or c in (' ', '-', '_')).rstrip()
    return safe.replace(' ', '_')


def _cover_data_url(name: str | None) -> str | None:
    if not name or not (ASSETS / name).exists():
        return None
    return 'data:image/jpeg;base64,' + base64.b64encode((ASSETS / name).read_bytes()).decode('ascii')


_CUT_CLIP_TIMEOUT_SEC = 240


def cut_clip(source: Path, start: float, end: float, target: Path) -> None:
    """Stream-copy one passage. Passage boundaries are keyframes (each was a separate file before stitching)."""
    from backend.core.failure_codes import UserFacingError
    from backend.utils.ffmpeg_utils import get_ffmpeg_path

    base_cmd = [
        get_ffmpeg_path(), '-nostdin', '-v', 'error', '-y',
        '-ss', f'{start:.3f}', '-to', f'{end:.3f}', '-i', str(source),
        '-c', 'copy', '-avoid_negative_ts', 'make_zero',
    ]
    attempts = (
        [*base_cmd, '-movflags', '+faststart', str(target)],
        # Windows AV/Defender cold starts can stall on the second-pass +faststart rewrite;
        # retry once as a single-pass stream copy before giving up cleanly.
        [*base_cmd, str(target)],
    )
    for idx, command in enumerate(attempts):
        try:
            subprocess.run(
                command,
                check=True,
                capture_output=True,
                stdin=subprocess.DEVNULL,
                timeout=_CUT_CLIP_TIMEOUT_SEC,
            )
            return
        except subprocess.TimeoutExpired:
            try:
                target.unlink(missing_ok=True)
            except OSError:
                pass
            if idx + 1 >= len(attempts):
                raise UserFacingError('示例项目视频裁剪超时，请稍后重试', code='timeout') from None


def create(db: Session) -> Project:
    """Create the example project once; return the existing one on later calls."""
    existing = find_existing(db)
    if existing:
        return existing
    if not available():
        raise FileNotFoundError('示例项目资源缺失')
    manifest = load_manifest()
    meta = manifest['project']
    now = datetime.now(timezone.utc)  # completed_at is stored in UTC like every other timestamp

    project = Project(
        name=meta['name'],
        description=meta.get('description'),
        status=ProjectStatus.COMPLETED,
        project_type=ProjectType.DEFAULT,
        video_duration=meta.get('video_duration'),
        thumbnail=_cover_data_url(meta.get('cover')),
        processing_config={
            EXAMPLE_FLAG: True,
            'example_version': manifest.get('version', 1),
            'analysis_mode': meta.get('analysis_mode', 'subtitle'),
            'video_category': meta.get('video_category', 'default'),
        },
        project_metadata={'source_url': meta['source_url'], 'input_origin': 'link', EXAMPLE_FLAG: True},
        completed_at=now,
    )
    db.add(project)
    db.flush()

    root = get_project_directory(project.id)
    raw = root / 'raw'
    clips_dir = root / 'output' / 'clips'
    for folder in (raw, clips_dir, root / 'metadata'):
        folder.mkdir(parents=True, exist_ok=True)
    source = raw / 'input.mp4'
    _copy_file(ASSETS / meta['source'], source)
    _copy_file(ASSETS / meta['subtitles'], raw / 'input.srt')
    if meta.get('cover') and (ASSETS / meta['cover']).exists():
        _copy_file(ASSETS / meta['cover'], raw / 'input_cover.jpg')
    project.video_path = str(source)
    project.subtitle_path = str(raw / 'input.srt')
    try:
        from backend.services.diagnostics.source import record_input_origin
        record_input_origin(str(project.id), 'link', source_url=meta.get('source_url'))
    except Exception:  # noqa: BLE001 - the sample project still installs if the note cannot be written
        pass

    records = []
    for entry in manifest['clips']:
        start, end = _seconds(entry['start_time']), _seconds(entry['end_time'])
        clip = Clip(
            project_id=project.id,
            title=entry['title'],
            description=entry.get('recommend_reason', ''),
            start_time=int(start),
            end_time=int(end),
            duration=int(end) - int(start),
            score=entry.get('final_score'),
            tags=[],
            status=ClipStatus.COMPLETED,
        )
        db.add(clip)
        db.flush()
        target = clips_dir / f"{clip.id}_{_safe_title(entry['title'])}.mp4"
        cut_clip(source, start, end, target)
        clip.video_path = str(target)
        # The export path looks clips up in clips_metadata.json by the database id.
        record = {
            'id': clip.id,
            'outline': entry.get('outline', ''),
            'content': entry.get('content', []),
            'recommend_reason': entry.get('recommend_reason', ''),
            'generated_title': entry['title'],
            'title': entry['title'],
            'start_time': entry['start_time'],
            'end_time': entry['end_time'],
            'original_start_time': entry.get('original_start_time'),
            'original_end_time': entry.get('original_end_time'),
            'final_score': entry.get('final_score'),
            'video_path': str(target),
            EXAMPLE_FLAG: True,
        }
        clip.clip_metadata = record
        records.append(record)

    (root / 'metadata' / 'clips_metadata.json').write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding='utf-8')
    (root / 'project.json').write_text(json.dumps({
        'project_name': meta['name'], 'description': meta.get('description'), 'created_at': now.isoformat(),
        'source': {'url': meta['source_url'], 'video': str(source), 'srt': str(raw / 'input.srt'), 'via': 'example'},
        'video_category': meta.get('video_category', 'default'), EXAMPLE_FLAG: True,
    }, ensure_ascii=False, indent=2), encoding='utf-8')
    db.commit()
    db.refresh(project)
    return project
