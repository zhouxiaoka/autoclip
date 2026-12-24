"""Pre-render checks, stream probing/clamping, disk guard, camera path validation, and picture layout helpers."""
from __future__ import annotations

import errno
import json
import math
import subprocess
from pathlib import Path

from backend.core.failure_codes import UserFacingError
from backend.services.studio.models import Draft, Scene
from backend.utils.ffmpeg_utils import get_ffprobe_path


def _r():
    from backend.services.studio import render as m
    return m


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


def check_remix_duration(body: Path, limit: int) -> None:
    """Check the muxed body. The display probe rounds seconds and omits audio."""
    try:
        probe = _r().project_cancellation.run(
            [get_ffprobe_path(), '-v', 'error', '-show_entries',
             'stream=codec_type,start_time,duration:format=duration', '-of', 'json', str(body)],
            check=True, capture_output=True, timeout=20,
        )
        data = json.loads(probe.stdout)
        streams = [s for s in data['streams'] if s['codec_type'] in ('video', 'audio')]
        durations = [float(data['format']['duration'])]
        for stream in streams:
            start = float(stream.get('start_time', 0))
            duration = float(stream['duration'])
            durations.extend((duration, duration + max(start, 0)))
        if not any(s['codec_type'] == 'video' for s in streams) or not all(
            math.isfinite(d) and d > 0 for d in durations
        ):
            raise ValueError
    except (OSError, subprocess.CalledProcessError, KeyError, TypeError, ValueError):
        raise UserFacingError('无法核对成片时长，请重新导出', code='frame_extract_failed') from None
    if max(durations) > limit:
        raise UserFacingError(
            f'原话重剪的成片超过 {limit} 秒，请减少选句或放宽时长限制后重试', code='validation',
        )


def _decoded_video_seconds(path, fps, expected) -> float:
    """Fully decode every default stream (video AND audio, ) and return the decoded video
    duration (frames / fps), measured separately from the audio-inclusive progress clock.
    Any decoder error (including a corrupt audio tail) rejects the output. A timeout stays a
    typed TimeoutExpired (error_code=timeout)."""
    r = _r()
    try:
        decoded = r.project_cancellation.run(
            [r.get_ffmpeg_path(), '-v', 'error', '-xerror', '-nostats', '-progress', 'pipe:1',
             '-i', str(path), '-fps_mode', 'passthrough', '-enc_time_base:v', 'demux', '-f', 'null', '-'],
            check=True, capture_output=True, timeout=max(120, (expected or 0) * 2))
    except (subprocess.CalledProcessError, OSError):
        raise UserFacingError('渲染输出无效，请重新导出', code='frame_extract_failed') from None
    if (decoded.stderr or b'').strip():
        raise UserFacingError('渲染输出无效，请重新导出', code='frame_extract_failed')
    _seconds, frames = r._decoded_extent(decoded.stdout)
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
    r = _r()
    scenes = r.clamp_scenes_to_video_stream(draft.scenes, info)
    return draft if scenes is draft.scenes else draft.model_copy(update={'scenes': scenes})


def _project_motion_prefs(project_id: str) -> tuple[str, str]:
    """Read (workflow_mode, motion_skin) from Studio store generation snapshot, falling back to SQLite Project config."""
    r = _r()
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
        if raw_skin in r._VALID_MOTION_SKINS:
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
            if raw_skin in r._VALID_MOTION_SKINS:
                motion_skin = raw_skin
    except Exception:
        pass
    return workflow_mode, motion_skin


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


def _stderr_indicates_disk_full(stderr: str | None) -> bool:
    r = _r()
    low = (stderr or '').lower()
    return any(tok in low for tok in r._DISK_FULL_TOKENS)


def _existing_ancestor(path: Path) -> Path:
    cur = Path(path)
    while not cur.exists() and cur.parent != cur:
        cur = cur.parent
    return cur


def _check_render_disk_space(project_id: str, duration_sec: float) -> None:
    """Fail fast with ENOSPC before FFmpeg/HTML capture if output or temp drive is critically low (Wave 1 1-8)."""
    r = _r()
    required = min(
        r._MAX_RENDER_DISK_BYTES,
        max(r._MIN_RENDER_DISK_BYTES, int(max(0.0, float(duration_sec or 0.0)) * r._RENDER_BYTES_PER_SEC)),
    )
    checked: set[Path] = set()
    for candidate in (r.directory(project_id), Path(r.tempfile.gettempdir())):
        target = r._existing_ancestor(candidate)
        if target in checked:
            continue
        checked.add(target)
        try:
            free_bytes = int(r.shutil.disk_usage(target).free)
        except OSError:
            continue
        if free_bytes < required:
            free_mb = max(0, free_bytes // (1024 * 1024))
            req_mb = max(1, required // (1024 * 1024))
            r.logger.warning(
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
    r = _r()
    if not isinstance(raw_cam_path, str):
        return None
    cleaned = raw_cam_path.strip()
    if not cleaned or '\x00' in cleaned:
        return None
    raw_dir = r.directory(project_id)
    try:
        project_root = raw_dir.resolve(strict=True)
    except OSError:
        return None
    raw_path = Path(cleaned)
    if '..' in raw_path.parts:
        r.logger.warning('Rejected creator_pack camera_path with parent traversal for project %s', project_id)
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
            r.logger.warning('Rejected creator_pack camera_path outside project directory for project %s', project_id)
            return None
    else:
        rel = raw_path
    if not rel.parts:
        return None
    cur = project_root
    for part in rel.parts:
        cur = cur / part
        if cur.is_symlink():
            r.logger.warning('Rejected creator_pack camera_path symlink for project %s', project_id)
            return None
    try:
        resolved = cur.resolve(strict=True)
    except OSError:
        return None
    if resolved == project_root or not resolved.is_relative_to(project_root):
        r.logger.warning('Rejected creator_pack camera_path escaping project directory for project %s', project_id)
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
    return packaging_render.picture_only(
        picture_draft,
        scene,
        w,
        h,
        src_w=int(info.get('width') or 0) or None,
        src_h=int(info.get('height') or 0) or None,
    )
