"""Shared unreadable-source and disk-full detection helpers for Studio pipelines."""
from __future__ import annotations

import errno
import json
import subprocess
from pathlib import Path

from backend.core.failure_codes import UserFacingError

UNREADABLE_SOURCE_MESSAGE = '视频文件已损坏、缺失或不包含可用视频画面，请更换或重新导出素材后重试'
DISK_FULL_RENDER_MESSAGE = '磁盘空间不足，无法写入渲染文件，请清理空间后重试'
DISK_FULL_STATE_MESSAGE = '磁盘空间不足，无法保存项目状态，请清理空间后重试'

UNREADABLE_SOURCE_TOKENS = (
    'invalid data found',
    'moov atom not found',
    'no such file or directory',
    'does not contain any stream',
    'end of file',
    'could not find codec parameters',
    'matches no streams',
    'error opening input',
    'invalid argument',
)

DISK_FULL_TOKENS = (
    'no space left on device',
    'not enough space',
    'disk full',
    'enospc',
    'quota exceeded',
    'insufficient disk space',
)


def _decode_stderr(stderr: str | bytes | None) -> str:
    if isinstance(stderr, bytes):
        return stderr.decode('utf-8', 'replace')
    return str(stderr or '')


def stderr_indicates_unreadable_source(stderr: str | bytes | None) -> bool:
    low = _decode_stderr(stderr).lower()
    if not low:
        return False
    return any(tok in low for tok in UNREADABLE_SOURCE_TOKENS)


def stderr_indicates_disk_full(stderr: str | bytes | None) -> bool:
    low = _decode_stderr(stderr).lower()
    if not low:
        return False
    return any(tok in low for tok in DISK_FULL_TOKENS)


def is_disk_full_error(exc: BaseException) -> bool:
    if isinstance(exc, OSError):
        if getattr(exc, 'errno', None) in {errno.ENOSPC, errno.EDQUOT, errno.EROFS}:
            return True
        if getattr(exc, 'winerror', None) in {112, 39}:
            return True
    if stderr_indicates_disk_full(getattr(exc, 'stderr', None)):
        return True
    if stderr_indicates_disk_full(str(exc)):
        return True
    return False


def source_file_missing_or_empty(source: Path | str | None) -> bool:
    if not source:
        return True
    try:
        path = Path(source)
        return not path.is_file() or path.stat().st_size <= 0
    except OSError:
        return True


def probe_has_video_stream(
    source: Path | str | None,
    *,
    ffprobe_path: str | None = None,
    run_fn=None,
) -> bool:
    """Return True if ``source`` exists, is non-empty, and has a valid ``v:0`` stream."""
    if source_file_missing_or_empty(source):
        return False
    if ffprobe_path is None:
        from backend.utils.ffmpeg_utils import get_ffprobe_path
        ffprobe_path = get_ffprobe_path()
    runner = run_fn or subprocess.run
    try:
        proc = runner(
            [
                ffprobe_path, '-v', 'error', '-select_streams', 'v:0',
                '-show_entries', 'stream=codec_type', '-of', 'json', str(source),
            ],
            capture_output=True,
            timeout=15,
        )
    except subprocess.TimeoutExpired:
        # Conservatively treat slow-disk timeout as not definitively corrupt.
        return True
    except (OSError, subprocess.SubprocessError):
        return False
    if getattr(proc, 'returncode', 1) != 0:
        return False
    try:
        raw = proc.stdout.decode('utf-8', 'replace') if isinstance(proc.stdout, bytes) else (proc.stdout or '')
        info = json.loads(raw)
    except (ValueError, TypeError):
        return False
    streams = info.get('streams') if isinstance(info, dict) else None
    return isinstance(streams, list) and len(streams) > 0


def unreadable_source_error(message: str = UNREADABLE_SOURCE_MESSAGE) -> UserFacingError:
    return UserFacingError(message, code='source_unreadable')


def disk_full_error(message: str = DISK_FULL_RENDER_MESSAGE) -> UserFacingError:
    return UserFacingError(message, code='disk')
