"""Build streamable editor previews while keeping the source on its original clock."""
from backend.core.failure_codes import UserFacingError, messages
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import shutil
import struct
import subprocess
from pathlib import Path
import threading
import uuid

from backend.core import project_cancellation
from backend.core.sentry_setup import capture_studio_exception
from backend.services.studio import jobs, store
from backend.services.studio.source_health import (
    is_disk_full_error,
    probe_has_video_stream,
    source_file_missing_or_empty,
    stderr_indicates_unreadable_source,
    unreadable_source_error,
)
from backend.utils.ffmpeg_utils import get_ffmpeg_path, get_ffprobe_path

_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix='source-preview')
_lock = threading.RLock()
_states = {}
_PREVIEW_FORMAT = 'square-pixel-v1'
_MOV_EXTENSIONS = {'.mp4', '.m4v', '.mov'}
_AUTO_PREVIEW_BYTES = 128 * 1024 * 1024
_AUTO_COPY_TIMEOUT = 30
_DISK_RESERVE_BYTES = 32 * 1024 * 1024


def _paths(project_id):
    source = jobs.source(project_id)
    stat = source.stat()
    identity = f'{_PREVIEW_FORMAT}:{source.resolve()}:{stat.st_size}:{stat.st_mtime_ns}'
    token = hashlib.sha256(identity.encode()).hexdigest()[:24]
    output = store.directory(project_id) / 'output' / 'preview' / f'{token}.mp4'
    return source, output, token


def _needs_preview(source):
    # A late MP4 index makes the browser seek to the end before the first frame.
    # Read just the box headers, even for long local recordings.
    if source.suffix.lower() not in _MOV_EXTENSIONS:
        return False
    try:
        with source.open('rb') as handle:
            if handle.seek(0, 2) < _AUTO_PREVIEW_BYTES:
                return False
            handle.seek(0)
            seen_media = False
            for _ in range(32):
                offset = handle.tell()
                size, kind = struct.unpack('>I4s', handle.read(8))
                if kind == b'moov':
                    return seen_media
                if kind == b'mdat':
                    seen_media = True
                if size == 1:
                    size, = struct.unpack('>Q', handle.read(8))
                    if size < 16:
                        break
                elif size < 8:
                    break
                handle.seek(offset + size)
    except (OSError, struct.error):
        pass
    return False


def _can_remux(source, free_bytes):
    if source.suffix.lower() not in _MOV_EXTENSIONS:
        return False
    from backend.services import render_limits
    try:
        if free_bytes < source.stat().st_size + _DISK_RESERVE_BYTES:
            return False
        cmd, priority = render_limits.low_priority([
            get_ffprobe_path(), '-v', 'error', '-show_entries',
            'stream=codec_type,codec_name,pix_fmt,width,height,sample_aspect_ratio:stream_disposition=attached_pic',
            '-of', 'json', str(source),
        ])
        result = project_cancellation.run(cmd, capture_output=True, check=True, timeout=8, **priority)
        streams = json.loads(result.stdout)['streams']
        video = next(s for s in streams if s.get('codec_type') == 'video')
        audio = next((s for s in streams if s.get('codec_type') == 'audio'), {})
        return (
            video.get('codec_name') == 'h264'
            and video.get('pix_fmt') in ('yuv420p', 'yuvj420p')
            and video.get('sample_aspect_ratio') in (None, '1:1', 'N/A')
            and not video.get('disposition', {}).get('attached_pic')
            and 0 < video.get('width', 0) * video.get('height', 0) <= 1920 * 1080
            and audio.get('codec_name') in (None, 'aac')
        )
    except (OSError, subprocess.SubprocessError, StopIteration, KeyError, TypeError, ValueError):
        return False


def status(project_id):
    source, output, token = _paths(project_id)
    with _lock:
        if output.is_file() and output.stat().st_size:
            return {'status': 'completed', 'version': token}
        current = _states.get(token)
        # A deleted cache must be regeneratable in the same backend process.
        if current and current['status'] != 'completed':
            return dict(current)
    return {'status': 'idle', 'recommended': _needs_preview(source)}


def start(project_id, *, automatic=False):
    with _lock:
        source, output, token = _paths(project_id)
        current = status(project_id)
        if current['status'] in ('queued', 'running', 'completed'):
            return current
        if any(s['status'] in ('queued', 'running') for s in _states.values()):
            if automatic:
                return {'status': 'idle'}
            raise UserFacingError('已有兼容预览正在生成，请稍后重试')
        while len(_states) >= 64:
            del _states[next(iter(_states))]
        _states[token] = {'status': 'queued', 'project_id': project_id}
        try:
            _executor.submit(_convert, project_id, source, output, token, automatic)
        except Exception:
            _states.pop(token, None)
            raise UserFacingError('兼容预览未能启动，请重试') from None
        return dict(_states[token])


def ready_file(project_id):
    _, output, _ = _paths(project_id)
    if not output.is_file() or not output.stat().st_size:
        raise FileNotFoundError('兼容预览尚未生成')
    return output


def _convert(project_id: str, source: Path, output: Path, token: str, automatic: bool = False):
    temporary = output.with_name(f'{output.stem}.{uuid.uuid4().hex}.tmp.mp4')
    with _lock:
        _states[token] = {'status': 'running', 'project_id': project_id}
    try:
        with project_cancellation.bind(project_id):
            project_cancellation.checkpoint(project_id)
            if source_file_missing_or_empty(source):
                raise unreadable_source_error()
            output.parent.mkdir(parents=True, exist_ok=True)
            free_bytes = shutil.disk_usage(output.parent).free
            if free_bytes < _DISK_RESERVE_BYTES:
                with _lock:
                    _states[token] = (
                        {'status': 'cancelled'} if automatic else
                        {'status': 'failed', 'error': messages()['disk']}
                    )
                return
            from backend.services import render_limits
            base_cmd = [
                get_ffmpeg_path(), '-nostdin', '-v', 'error', *render_limits.input_args(), '-i', str(source),
                '-map', '0:v:0', '-map', '0:a:0?', '-sn', '-dn',
            ]
            muxer = ['-movflags', '+faststart', '-y', str(temporary)]
            copied = False
            if _can_remux(source, free_bytes):
                cmd, priority = render_limits.low_priority([
                    *base_cmd, '-c', 'copy', '-max_interleave_delta', '500000', *muxer,
                ])
                try:
                    timeout = _AUTO_COPY_TIMEOUT if automatic else 180
                    project_cancellation.run(cmd, capture_output=True, check=True, timeout=timeout, **priority)
                    copied = temporary.is_file() and temporary.stat().st_size > 0
                except (OSError, subprocess.SubprocessError):
                    pass  # A damaged/unsupported stream still gets the compatibility transcode.
            if automatic and not copied:
                with _lock:
                    _states[token] = {'status': 'cancelled'}
                return
            if not copied:
                cmd, priority = render_limits.low_priority([
                    *base_cmd,
                    # Fit display dimensions before setting square pixels. H.264 needs even sizes.
                    '-vf', "scale=w='max(2,trunc(min(min(iw*sar,1280),720*dar)/2)*2)'"
                           ":h='max(2,trunc(min(min(ih,720),1280/dar)/2)*2)',setsar=1",
                    '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '25', '-pix_fmt', 'yuv420p',
                    *render_limits.output_args(), '-c:a', 'aac', '-b:a', '128k', *muxer,
                ])
                project_cancellation.run(cmd, capture_output=True, check=True, timeout=900, progress_path=temporary, **priority)
            project_cancellation.checkpoint(project_id)
            if not temporary.is_file() or not temporary.stat().st_size:
                raise ValueError('empty preview')
            if not source.exists() or not output.parent.exists():
                raise FileNotFoundError('source removed')
            temporary.replace(output)
            with _lock:
                _states[token] = {'status': 'completed', 'version': token}
    except project_cancellation.ProjectDeleted:
        with _lock:
            _states.pop(token, None)
    except project_cancellation.JobStopped:
        with _lock:
            _states[token] = {'status': 'cancelled'}
    except Exception as error:
        if isinstance(error, UserFacingError):
            classified = error
        elif is_disk_full_error(error):
            classified = UserFacingError(messages()['disk'], code='disk')
        elif (
            isinstance(error, FileNotFoundError)
            or source_file_missing_or_empty(source)
            or stderr_indicates_unreadable_source(getattr(error, 'stderr', None))
            or (isinstance(error, subprocess.CalledProcessError) and not probe_has_video_stream(source))
        ):
            classified = unreadable_source_error()
        else:
            classified = error
        capture_studio_exception(classified, 'render')
        with _lock:
            _states[token] = {
                'status': 'failed',
                'error': str(classified) if isinstance(classified, UserFacingError) else '兼容预览生成失败，请检查视频文件后重试',
            }
    finally:
        temporary.unlink(missing_ok=True)
