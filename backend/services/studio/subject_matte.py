"""Local ONNX portrait segmentation matte generator for 3-layer depth compositing.

Runs OpenCV Zoo's PP-HumanSeg ONNX model (~5.9 MB, Apache-2.0) directly via
``cv2.dnn`` — zero extra Python packages beyond ``opencv-python-headless``
(already used by ``framing.py``). Decodes the exact framed scene picture via
FFmpeg at a compact working resolution (270x480), applies temporal EMA smoothing
and gentle spatial feathering to prevent edge flicker, and encodes a grayscale
alpha matte movie that FFmpeg merges via ``alphamerge`` so giant typography can
pass cleanly behind the speaker's head and shoulders.
"""
from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from backend.utils.ffmpeg_utils import get_ffmpeg_path

logger = logging.getLogger(__name__)

MODEL = Path(__file__).resolve().parents[2] / 'assets' / 'models' / 'human_segmentation_pphumanseg_2023mar.onnx'
_WORKER_SCRIPT = Path(__file__).with_name('subject_matte_worker.py')


_WIN_NO_WINDOW = int(getattr(subprocess, 'CREATE_NO_WINDOW', 0x08000000))


def _is_windows() -> bool:
    return os.name == 'nt'


def _run_worker_subprocess(cmd: list[str], *, timeout: float, env: dict[str, str]):
    from backend.core import project_cancellation
    extra: dict[str, Any] = {}
    if _is_windows():
        extra['creationflags'] = _WIN_NO_WINDOW
    if project_cancellation._current.get():
        return project_cancellation.run(cmd, capture_output=True, timeout=timeout, check=False, env=env, **extra)
    return subprocess.run(cmd, capture_output=True, timeout=timeout, check=False, env=env, **extra)


def _load_cv2(*, auto_install: bool = False, wait_sec: float = 90.0) -> Any | None:
    """Load cv2 via ``framing.load_cv2()`` so packaged ``framing-runtime`` is on sys.path.

    When ``auto_install`` is True and the runtime is not yet installed, starts the
    on-demand framing runtime install (outside clip job request budget) and waits up
    to ``wait_sec`` seconds for it to finish.
    """
    from backend.services.studio import framing

    cv2 = framing.load_cv2()
    if cv2 is not None or not auto_install:
        return cv2
    try:
        from backend.core.job_budget import pause_clip_job_budget
    except Exception:
        pause_clip_job_budget = None

    def _install_and_wait():
        try:
            framing.start_install()
        except Exception as exc:  # noqa: BLE001 - optional enhancement
            logger.warning('Framing runtime install for subject matte could not start: %s', exc)
            return None
        deadline = time.monotonic() + max(0.0, wait_sec)
        while time.monotonic() < deadline:
            loaded = framing.load_cv2()
            if loaded is not None:
                return loaded
            if framing.get_status().get('status') != 'installing':
                break
            time.sleep(2.0)
        return framing.load_cv2()

    if pause_clip_job_budget is not None:
        with pause_clip_job_budget():
            return _install_and_wait()
    return _install_and_wait()


def available() -> bool:
    """Return True when the bundled PP-HumanSeg ONNX model and cv2/numpy are ready."""
    if not MODEL.is_file():
        return False
    return _load_cv2(auto_install=False) is not None


def ensure_ready(*, wait_sec: float = 90.0) -> bool:
    """Ensure the bundled ONNX model and framing-runtime cv2/numpy are ready."""
    if not MODEL.is_file():
        return False
    return _load_cv2(auto_install=True, wait_sec=wait_sec) is not None


def _safe_unlink(path: Path) -> None:
    """Best-effort cleanup with short retry for Windows handle release; never masks fallback/cancel."""
    import time
    for attempt in range(4):
        try:
            path.unlink(missing_ok=True)
            return
        except OSError as exc:
            if attempt == 3:
                logger.debug('Could not remove partial matte %s after retries: %s', path, exc)
                return
            time.sleep(0.08 * (attempt + 1))


def generate_scene_matte(
    video: Path,
    *,
    start: float,
    duration: float,
    picture_filter: str,
    picture_label: str,
    fps: int = 30,
    dest: Path,
    work_w: int = 270,
    work_h: int = 480,
) -> Path | None:
    """Generate a temporally smoothed grayscale matte video aligned to ``picture_filter``.

    Executes OpenCV ONNX inference inside a short-lived isolated subprocess so a native
    crash or OOM never terminates the main backend, and returns ``None`` on failure so
    the caller degrades gracefully to standard 2-layer compositing.
    """
    from backend.core.project_cancellation import JobStopped, ProjectDeleted, ServiceRestarted
    from backend.services.studio import framing

    if duration <= 0 or not MODEL.is_file():
        return None
    if _load_cv2(auto_install=True) is None:
        return None

    timeout_sec = min(180.0, max(45.0, float(duration) * 3.0 + 30.0))
    cfg = {
        'framing_runtime_dir': str(framing.get_install_dir()),
        'ffmpeg': get_ffmpeg_path(),
        'onnx_path': str(MODEL),
        'video': str(video),
        'dest': str(dest),
        'start': float(start),
        'duration': float(duration),
        'picture_filter': picture_filter,
        'picture_label': picture_label,
        'fps': int(fps),
        'work_w': int(work_w),
        'work_h': int(work_h),
        'timeout_sec': float(timeout_sec),
    }
    env = {
        **os.environ,
        'PYTHONUTF8': '1',
        'PYTHONIOENCODING': 'utf-8',
        'PYTHONFAULTHANDLER': '1',
        'OPENCV_LOG_LEVEL': 'ERROR',
    }
    try:
        with tempfile.TemporaryDirectory(prefix='ac-matte-worker-', ignore_cleanup_errors=True) as tmp_dir:
            cfg_path = Path(tmp_dir) / 'config.json'
            cfg_path.write_text(json.dumps(cfg, ensure_ascii=False), encoding='utf-8')
            cmd = [sys.executable, str(_WORKER_SCRIPT), '--config', str(cfg_path)]
            completed = _run_worker_subprocess(cmd, timeout=timeout_sec, env=env)
        if completed.returncode != 0 or not dest.is_file() or dest.stat().st_size == 0:
            logger.warning(
                'Subject matte worker failed (exit=%s); falling back to 2-layer composite',
                completed.returncode,
            )
            _safe_unlink(dest)
            return None
        return dest
    except (JobStopped, ProjectDeleted, ServiceRestarted):
        _safe_unlink(dest)
        raise
    except subprocess.TimeoutExpired:
        logger.warning('Subject matte worker timed out after %.0fs; falling back to 2-layer composite', timeout_sec)
        _safe_unlink(dest)
        return None
    except Exception as exc:  # noqa: BLE001 - graceful downgrade to 2-layer compositing
        logger.warning('Subject matte generation failed; falling back to 2-layer composite: %s', type(exc).__name__)
        _safe_unlink(dest)
        return None
