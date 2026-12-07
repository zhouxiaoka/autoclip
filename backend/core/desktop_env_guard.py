"""Desktop environment & media pre-clean self-healing utilities (v1.7.0 Axe 6).

Provides:
  1. Reference-counted, thread-safe OS wake lock (`keep_awake`):
     - macOS: `caffeinate -i -w <pid>`
     - Windows: `SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)`
  2. Short ASCII hex temp directory (`short_ascii_workdir`) & safe media staging
     for paths containing non-ASCII characters or exceeding 180 chars (Windows MAX_PATH).
  3. Heavy-job disk space pre-check (`check_heavy_job_disk_space`, default 2 GiB).
  4. Fault-tolerant 16 kHz mono PCM FFmpeg extraction (`ffmpeg_asr_extract_args`)
     and VFR / 10-bit HEVC / corrupt-stream detection & safe normalization.
"""
from __future__ import annotations

import contextlib
import ctypes
import errno
import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

logger = logging.getLogger(__name__)

# Windows SetThreadExecutionState flags
ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001

DEFAULT_MIN_FREE_DISK_BYTES = 2 * 1024 * 1024 * 1024  # 2 GiB
MAX_SAFE_PATH_LEN = 180

_wake_lock = threading.Lock()
_wake_refcount = 0
_caffeinate_proc: subprocess.Popen | None = None


def _acquire_os_wake_lock() -> None:
    global _caffeinate_proc
    if sys.platform == 'darwin':
        caffeinate = shutil.which('caffeinate')
        if not caffeinate:
            return
        try:
            _caffeinate_proc = subprocess.Popen(
                [caffeinate, '-i', '-w', str(os.getpid())],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError as exc:
            logger.debug('caffeinate wake lock unavailable: %s', exc)
            _caffeinate_proc = None
    elif sys.platform == 'win32':
        try:
            ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)  # type: ignore[attr-defined]
        except Exception as exc:  # noqa: BLE001
            logger.debug('Windows wake lock unavailable: %s', exc)


def _release_os_wake_lock() -> None:
    global _caffeinate_proc
    if sys.platform == 'darwin':
        proc = _caffeinate_proc
        _caffeinate_proc = None
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=1.0)
            except Exception:  # noqa: BLE001
                try:
                    proc.kill()
                except Exception:  # noqa: BLE001
                    pass
    elif sys.platform == 'win32':
        try:
            ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS)  # type: ignore[attr-defined]
        except Exception as exc:  # noqa: BLE001
            logger.debug('Windows wake lock release failed: %s', exc)


@contextlib.contextmanager
def keep_awake() -> Iterator[None]:
    """Reference-counted OS sleep inhibitor for long-running desktop studio/ASR/render jobs."""
    global _wake_refcount
    with _wake_lock:
        if _wake_refcount == 0:
            _acquire_os_wake_lock()
        _wake_refcount += 1
    try:
        yield
    finally:
        with _wake_lock:
            _wake_refcount = max(0, _wake_refcount - 1)
            if _wake_refcount == 0:
                _release_os_wake_lock()


def active_wake_lock_count() -> int:
    with _wake_lock:
        return _wake_refcount


def needs_short_ascii_path(path: Path | str) -> bool:
    """True when path has non-ASCII chars or exceeds MAX_SAFE_PATH_LEN (Windows FFmpeg/Whisper risk)."""
    raw = str(path)
    if len(raw) > MAX_SAFE_PATH_LEN:
        return True
    return any(ord(ch) > 127 for ch in raw)


def _short_tmp_base() -> Path:
    """Pick the shortest ASCII-safe temp root available."""
    try:
        from backend.core.path_utils import get_data_directory
        candidate = get_data_directory() / '_tmp'
        if not needs_short_ascii_path(candidate):
            candidate.mkdir(parents=True, exist_ok=True)
            return candidate
    except Exception:  # noqa: BLE001
        pass
    sys_tmp = Path(tempfile.gettempdir()) / 'ac_tmp'
    sys_tmp.mkdir(parents=True, exist_ok=True)
    return sys_tmp


@contextlib.contextmanager
def short_ascii_workdir(prefix: str = 'ac') -> Iterator[Path]:
    """Create a short `<root>/<prefix>_<8hex>` directory and clean it up reliably on exit."""
    base = _short_tmp_base()
    workdir = base / f'{prefix}_{uuid.uuid4().hex[:8]}'
    workdir.mkdir(parents=True, exist_ok=True)
    try:
        yield workdir
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def stage_safe_media_input(source_path: Path | str, workdir: Path) -> Path:
    """Return an ASCII-safe short path for `source_path` when needed (hardlink -> symlink -> copy)."""
    src = Path(source_path)
    if not needs_short_ascii_path(src) or not src.is_file():
        return src
    suffix = src.suffix if (src.suffix and all(ord(c) < 128 for c in src.suffix) and len(src.suffix) <= 10) else '.mp4'
    staged = workdir / f'in{suffix}'
    try:
        os.link(src, staged)
        return staged
    except OSError:
        pass
    try:
        staged.symlink_to(src.resolve())
        return staged
    except OSError:
        pass
    shutil.copy2(src, staged)
    return staged


def _existing_ancestor(path: Path) -> Path:
    cur = path.resolve()
    while not cur.exists() and cur != cur.parent:
        cur = cur.parent
    return cur


def check_heavy_job_disk_space(
    paths: tuple[Path, ...] | list[Path],
    *,
    min_free_bytes: int | None = None,
) -> None:
    """Block heavy download/transcription/production before work starts if free disk < 2 GiB."""
    env_override = (os.environ.get('AUTOCLIP_MIN_FREE_DISK_BYTES') or '').strip()
    if min_free_bytes is None:
        if env_override.isdigit():
            min_free_bytes = int(env_override)
        else:
            min_free_bytes = DEFAULT_MIN_FREE_DISK_BYTES
    if min_free_bytes <= 0:
        return
    checked: set[Path] = set()
    for p in paths:
        try:
            target = _existing_ancestor(Path(p))
        except OSError:
            continue
        if target in checked:
            continue
        checked.add(target)
        try:
            free_bytes = int(shutil.disk_usage(target).free)
        except OSError:
            continue
        if free_bytes < min_free_bytes:
            free_mb = max(0, free_bytes // (1024 * 1024))
            req_gb = round(min_free_bytes / (1024 * 1024 * 1024), 1)
            logger.warning(
                'Heavy-job disk space precheck failed: path=%s free_mb=%d required_bytes=%d',
                target,
                free_mb,
                min_free_bytes,
            )
            raise OSError(
                errno.ENOSPC,
                f'磁盘可用空间不足（剩余约 {free_mb} MB，建议至少保留 {req_gb:g} GB），请清理磁盘空间后重试。',
            )


def ffmpeg_asr_extract_args(
    src: Path | str,
    wav_out: Path | str,
    *,
    ffmpeg_bin: str | None = None,
    max_file_bytes: int | None = None,
) -> list[str]:
    """Build fault-tolerant 16 kHz mono PCM FFmpeg extraction command for ASR pre-cleaning."""
    if not ffmpeg_bin:
        from backend.utils.ffmpeg_utils import get_ffmpeg_path
        ffmpeg_bin = get_ffmpeg_path()
    cmd = [
        ffmpeg_bin,
        '-nostdin',
        '-v', 'error',
        '-err_detect', 'ignore_err',
        '-fflags', '+genpts+discardcorrupt',
        '-y',
        '-i', str(src),
        '-vn',
        '-ac', '1',
        '-ar', '16000',
        '-c:a', 'pcm_s16le',
    ]
    if max_file_bytes is not None and max_file_bytes > 0:
        cmd.extend(['-fs', str(int(max_file_bytes))])
    cmd.append(str(wav_out))
    return cmd


@dataclass(frozen=True)
class MediaAnomalies:
    is_vfr: bool = False
    is_10bit: bool = False
    corrupt_timebase: bool = False
    r_fps: float = 0.0
    avg_fps: float = 0.0
    pix_fmt: str = ''

    @property
    def needs_normalization(self) -> bool:
        return self.is_vfr or self.is_10bit or self.corrupt_timebase


def _parse_rate(value: str | None) -> float:
    if not value or value in ('0/0', 'N/A'):
        return 0.0
    if '/' in value:
        num, den = value.split('/', 1)
        try:
            d = float(den)
            return float(num) / d if d > 0 else 0.0
        except ValueError:
            return 0.0
    try:
        return float(value)
    except ValueError:
        return 0.0


def probe_media_anomalies(video_path: Path | str) -> MediaAnomalies:
    """Detect mobile VFR, 10-bit HEVC/HDR, or broken timebases via ffprobe. Fail-open on error."""
    try:
        from backend.utils.ffmpeg_utils import get_ffprobe_path
        proc = subprocess.run(
            [
                get_ffprobe_path(),
                '-v', 'error',
                '-select_streams', 'v:0',
                '-show_entries', 'stream=r_frame_rate,avg_frame_rate,pix_fmt,time_base',
                '-of', 'json',
                str(video_path),
            ],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return MediaAnomalies()
        streams = (json.loads(proc.stdout) or {}).get('streams') or []
        if not streams:
            return MediaAnomalies()
        st = streams[0]
        r_fps = _parse_rate(st.get('r_frame_rate'))
        avg_fps = _parse_rate(st.get('avg_frame_rate'))
        pix_fmt = str(st.get('pix_fmt') or '').lower()
        time_base = str(st.get('time_base') or '').strip()

        is_vfr = (
            r_fps > 0 and avg_fps > 0
            and abs(r_fps - avg_fps) / max(r_fps, avg_fps) > 0.15
            and r_fps <= 240.0
        )
        is_10bit = any(tok in pix_fmt for tok in ('10le', '10be', 'p010', '12le', '12be'))
        corrupt_tb = time_base in ('', '0/0', '0/1', 'N/A')
        return MediaAnomalies(
            is_vfr=is_vfr,
            is_10bit=is_10bit,
            corrupt_timebase=corrupt_tb,
            r_fps=round(r_fps, 3),
            avg_fps=round(avg_fps, 3),
            pix_fmt=pix_fmt,
        )
    except Exception:  # noqa: BLE001
        return MediaAnomalies()


def safe_normalize_video(src: Path | str, dst: Path | str, *, target_fps: int = 30, timeout: float = 300.0) -> Path:
    """Transcode VFR / 10-bit / corrupt-container video into CFR 8-bit yuv420p H.264 + AAC."""
    from backend.utils.ffmpeg_utils import get_ffmpeg_path
    cmd = [
        get_ffmpeg_path(),
        '-nostdin',
        '-v', 'error',
        '-err_detect', 'ignore_err',
        '-fflags', '+genpts+discardcorrupt',
        '-y',
        '-i', str(src),
        '-vf', 'scale=trunc(iw/2)*2:trunc(ih/2)*2,format=yuv420p',
        '-vsync', 'cfr',
        '-r', str(target_fps),
        '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '22', '-pix_fmt', 'yuv420p',
        '-c:a', 'aac', '-ar', '48000', '-ac', '2',
        '-movflags', '+faststart',
        str(dst),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=timeout, check=False)
    if proc.returncode != 0 or not Path(dst).is_file():
        raise RuntimeError(f'媒体规范化失败: {(proc.stderr or "")[-300:]}')
    return Path(dst)
