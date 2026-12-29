"""Stop a project's background work when the project is deleted (RC156 Win QA #12).

Deleting a project is the only way to abort a Studio generation in the UI. Before this
module the delete returned 200 while rendering, cover design and state writes carried on
and re-created files in the deleted project's directory.

- `cancel(project_id)` marks the project (process-wide) and kills the ffmpeg children that
  were started through `run()` for it.
- Workers `bind(project_id)` for their whole run (studio jobs, the content pipeline). Every
  `checkpoint()` - step boundaries, before model calls, before state writes, around ffmpeg -
  raises `ProjectDeleted` once the project is cancelled.
- `ProjectDeleted` is a FileNotFoundError: existing "the project is gone, nothing to record"
  handlers already treat it that way, and it is never reported to Sentry.
- When a bound worker stops, `bind` removes whatever the cancelled job wrote after the delete.
"""
from __future__ import annotations

import contextvars
import json
import logging
import os
import shutil
import signal
import subprocess
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Optional

from backend.core.failure_codes import sentence

logger = logging.getLogger(__name__)

_lock = threading.Lock()
_shutting_down = False
_cancelled: set[str] = set()
_stopped: set[str] = set()
_processes: dict[str, set[subprocess.Popen]] = {}
_leaders: set[int] = set()
_temporary: dict[str, set[Path]] = {}
_binds: dict[str, int] = {}
_round_ignored: dict[str, int] = {}
_stop_epoch: dict[str, int] = {}
_current: contextvars.ContextVar[Optional[str]] = contextvars.ContextVar('autoclip_project', default=None)
_bound_epoch: contextvars.ContextVar[Optional[int]] = contextvars.ContextVar('autoclip_stop_epoch', default=None)
_bound_marker_seq: contextvars.ContextVar[Optional[int]] = contextvars.ContextVar('autoclip_marker_seq', default=None)
_recording_stop: contextvars.ContextVar[bool] = contextvars.ContextVar('autoclip_recording_stop', default=False)
MESSAGE = '项目已删除，已停止生成'
STOP_MESSAGE = '任务已取消'
_CREATE_NEW_PROCESS_GROUP = 0x00000200
_CREATE_NO_WINDOW = 0x08000000


class ProjectDeleted(FileNotFoundError):
    """The project was deleted while this worker was running; stop without recording anything."""

    def __init__(self, project_id: str = ''):
        super().__init__(MESSAGE)
        self.project_id = project_id


class JobStopped(Exception):
    """The user cancelled this generation. Finished videos stay on disk."""

    def __init__(self, project_id: str = ''):
        super().__init__(STOP_MESSAGE)
        self.project_id = project_id


class ServiceRestarted(RuntimeError):
    """The desktop shell exited; no new work or completed receipts may be committed."""

    def __init__(self):
        super().__init__(sentence('service_restarted'))


def begin_shutdown() -> None:
    # Serialize with Popen registration: once this returns the shutdown tree
    # snapshot includes every child, and no render can start another one.
    global _shutting_down
    with _lock:
        _shutting_down = True
    # no shutdown marker here; this runs on a clean quit and on parent loss alike.
    # The shell's shutdown-intent call writes ``clean``; parent_watch writes ``parent_lost``.


def shutting_down() -> bool:
    return _shutting_down


def cancel(project_id: str) -> None:
    with _lock:
        _cancelled.add(project_id)
        running = list(_processes.get(project_id, ()))
    for proc in running:
        _kill(proc)


def restore(project_id: str) -> None:
    """Undo `cancel` when the delete itself failed and the project still exists."""
    with _lock:
        _cancelled.discard(project_id)


def stop(project_id: str) -> None:
    """Stop this project's render. Kills the ffmpeg process group and temporary files.

    Finished videos are left in place. Deleting the project still goes through `cancel`.
    The on-disk marker is what a render in another process sees at its next checkpoint.
    """
    write_stop_marker(project_id)
    with _lock:
        _stopped.add(project_id)
        _stop_epoch[project_id] = _stop_epoch.get(project_id, 0) + 1
        running = list(_processes.get(project_id, ()))
    for proc in running:
        _kill(proc)
    clean_temporary(project_id)


def is_stopped(project_id: Optional[str]) -> bool:
    """True only for the worker currently bound to this project.

    `stop()` keeps the id so that worker can exit. MCP can cancel a desktop job
    without entering `bind`; the leftover record must not fail a later edit,
    export, or publish in this process.
    """
    if not project_id or _current.get() != project_id:
        return False
    bound_ep = _bound_epoch.get()
    if bound_ep is not None:
        return _stop_epoch.get(project_id, 0) > bound_ep
    return project_id in _stopped


def has_running(project_id: str) -> bool:
    with _lock:
        return bool(_processes.get(project_id))


def note_temporary(path: Path, project_id: Optional[str] = None) -> None:
    project_id = project_id or _current.get()
    if not project_id:
        return
    with _lock:
        _temporary.setdefault(project_id, set()).add(Path(path))


def clean_temporary(project_id: str) -> None:
    """Remove scratch files for a cancelled render. A finished `.mp4` stays."""
    with _lock:
        noted = list(_temporary.pop(project_id, ()))
    extras: list[Path] = []
    studio = project_directory(project_id) / 'output' / 'studio'
    if studio.is_dir():
        extras.extend(studio.glob('*.part.mp4'))
    for path in [*noted, *extras]:
        if _finished_video(path):
            continue
        try:
            if path.is_dir():
                shutil.rmtree(path)
            else:
                path.unlink(missing_ok=True)
        except OSError as error:
            logger.warning('Could not remove temporary render file: %s', type(error).__name__)


def is_cancelled(project_id: Optional[str]) -> bool:
    return bool(project_id) and project_id in _cancelled


def current() -> Optional[str]:
    return _current.get()


def current_cancelled() -> bool:
    return is_cancelled(_current.get())


@contextmanager
def record_stop():
    """Let the worker write `cancelled` after a stop without raising again."""
    token = _recording_stop.set(True)
    try:
        yield
    finally:
        _recording_stop.reset(token)


def checkpoint(project_id: Optional[str] = None) -> None:
    if _shutting_down:
        raise ServiceRestarted()
    project_id = project_id or _current.get()
    if is_cancelled(project_id):
        raise ProjectDeleted(project_id or '')
    if _recording_stop.get():
        return
    if is_stopped(project_id) or _marker_requests_stop(project_id):
        raise JobStopped(project_id or '')
    # A clip job that has already used its wall-clock budget stops here, including
    # between pipeline steps. Cancellation still wins: a deleted project raises above.
    from backend.core.job_budget import ensure_clip_job_budget
    ensure_clip_job_budget()


def project_directory(project_id: str) -> Path:
    # Never get_project_directory(): it creates the directory it returns.
    from backend.core.path_utils import get_data_directory
    return get_data_directory() / 'projects' / project_id


def _marker_path(project_id: str) -> Path:
    return project_directory(project_id) / 'metadata' / 'cancel.marker'


def _seq_path(project_id: str) -> Path:
    """High-water seq. Survives deletion of the marker so the next cancel still increments."""
    return project_directory(project_id) / 'metadata' / 'cancel.seq'


def _marker_seq(project_id: Optional[str]) -> int:
    if not project_id:
        return 0
    try:
        data = json.loads(_marker_path(project_id).read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError, TypeError):
        return 0
    seq = data.get('seq') if isinstance(data, dict) else None
    if isinstance(seq, bool) or not isinstance(seq, int) or seq <= 0:
        return 0
    return seq


def _stored_high(project_id: str) -> int:
    try:
        value = int(_seq_path(project_id).read_text(encoding='utf-8').strip())
    except (OSError, ValueError):
        return 0
    if value <= 0:
        return 0
    return value


def _high_water(project_id: str) -> int:
    return max(_marker_seq(project_id), _stored_high(project_id))


@contextmanager
def _marker_exclusive(project_id: str):
    """Cross-process lock for the cancel marker. Does not create a missing project."""
    folder = project_directory(project_id)
    if not folder.is_dir():
        yield
        return
    meta = folder / 'metadata'
    try:
        meta.mkdir(exist_ok=True)
        handle = open(meta / 'cancel.lock', 'a+b')
    except OSError:
        yield
        return
    locked = False
    try:
        if os.name == 'nt':
            import msvcrt
            handle.seek(0, os.SEEK_END)
            if handle.tell() == 0:
                handle.write(b'\0')
                handle.flush()
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        locked = True
        yield
    finally:
        if locked:
            try:
                if os.name == 'nt':
                    import msvcrt
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
        handle.close()


def _write_high(project_id: str, seq: int) -> None:
    if seq <= 0:
        return
    _seq_path(project_id).write_text(str(seq), encoding='utf-8')


def write_stop_marker(project_id: str) -> None:
    """Tell every process working on this project to stop at its next checkpoint."""
    folder = project_directory(project_id)
    if not folder.is_dir():
        return
    try:
        with _marker_exclusive(project_id):
            if not folder.is_dir():
                return
            nxt = _high_water(project_id) + 1
            meta = folder / 'metadata'
            meta.mkdir(exist_ok=True)
            _marker_path(project_id).write_text(json.dumps({'seq': nxt}), encoding='utf-8')
            _write_high(project_id, nxt)
    except OSError as error:
        logger.warning('Could not record the cancel marker: %s', type(error).__name__)


def _retire_marker(project_id: str, expected: int) -> None:
    """Drop a marker this round already observed. A newer seq is a live cancel and stays."""
    if expected <= 0 or not project_directory(project_id).is_dir():
        return
    try:
        with _marker_exclusive(project_id):
            if _marker_seq(project_id) != expected:
                return
            _marker_path(project_id).unlink(missing_ok=True)
            _write_high(project_id, max(expected, _stored_high(project_id)))
    except OSError as error:
        logger.warning('Could not remove the cancel marker: %s', type(error).__name__)


def _marker_requests_stop(project_id: Optional[str]) -> bool:
    """A marker stops only the worker bound to this project.

    `store.write` / `store.change` checkpoint on the desktop and in other MCP
    processes that never entered `bind`. A leftover marker must not fail those.
    """
    if not project_id or _current.get() != project_id:
        return False
    seq = _marker_seq(project_id)
    if seq <= 0:
        return False
    ignored = _round_ignored.get(project_id)
    bound_seq = _bound_marker_seq.get()
    threshold = max(ignored or 0, bound_seq or 0) if (ignored is not None or bound_seq is not None) else None
    if threshold is None:
        return True
    return seq > threshold


def remove_files(project_id: str, attempts: int = 5) -> bool:
    """Remove the project directory; retry briefly for files a just-killed child still held."""
    folder = project_directory(project_id)
    for attempt in range(attempts):
        if not folder.exists():
            return True
        try:
            shutil.rmtree(folder)
        except FileNotFoundError:
            pass
        except OSError as error:
            if attempt + 1 == attempts:
                logger.warning('Could not remove deleted project files yet: %s', type(error).__name__)
                return False
            time.sleep(0.2 * (attempt + 1))
    return not folder.exists()


def any_worker_bound() -> bool:
    """Process-wide: a generation worker is inside ``bind``. Safe to read from another thread."""
    with _lock:
        return any(depth > 0 for depth in _binds.values())


_idle_listeners: list = []


def add_idle_listener(callback) -> None:
    """Called on the worker thread when the last bound generation finishes."""
    if callback not in _idle_listeners:
        _idle_listeners.append(callback)


def _notify_workers_idle() -> None:
    for callback in list(_idle_listeners):
        try:
            callback()
        except Exception:
            logger.info("generation idle listener failed")


@contextmanager
def bind(project_id: str):
    """Run a worker for `project_id`: checkpoints see it, and its leftovers go if it was deleted.

    The first bind of a round clears a previous stop and retires that round's marker,
    so the same project can be edited and produced again. A stop that lands after this
    snapshot still wins. When the round ends, that marker is removed too.
    """
    observed = _high_water(project_id)
    live = _marker_seq(project_id)
    with _lock:
        depth = _binds.get(project_id, 0)
        my_epoch = _stop_epoch.get(project_id, 0)
        if depth == 0:
            _round_ignored[project_id] = observed
            _stopped.discard(project_id)
        else:
            live = 0
        _binds[project_id] = depth + 1
    if live:
        _retire_marker(project_id, live)
    my_marker_seq = max(observed, _marker_seq(project_id))
    token = _current.set(project_id)
    epoch_token = _bound_epoch.set(my_epoch)
    marker_token = _bound_marker_seq.set(my_marker_seq)
    try:
        yield
    finally:
        _bound_marker_seq.reset(marker_token)
        _bound_epoch.reset(epoch_token)
        _current.reset(token)
        with _lock:
            depth = _binds.get(project_id, 1) - 1
            if depth <= 0:
                _binds.pop(project_id, None)
                _stopped.discard(project_id)
                finished = _marker_seq(project_id)
            else:
                _binds[project_id] = depth
                finished = 0
            busy = bool(_processes.get(project_id))
            idle = not any(depth > 0 for depth in _binds.values())
        if idle:
            _notify_workers_idle()
        if finished:
            _retire_marker(project_id, finished)
        if is_cancelled(project_id) and not busy:
            remove_files(project_id)


def _finished_video(path: Path) -> bool:
    return path.suffix.lower() == '.mp4' and not path.name.endswith('.part.mp4')


def _spawn_kwargs(kwargs: dict) -> dict:
    """Run the child in its own process group so a cancel reaches ffmpeg and its children."""
    kwargs = dict(kwargs)
    if os.name == 'nt':
        flags = int(kwargs.get('creationflags') or 0)
        flags |= int(getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', _CREATE_NEW_PROCESS_GROUP))
        flags |= int(getattr(subprocess, 'CREATE_NO_WINDOW', _CREATE_NO_WINDOW))
        kwargs['creationflags'] = flags
    else:
        kwargs['start_new_session'] = True
    return kwargs


def _group_owned(pid: int, leader_reaped: bool) -> bool:
    """Whether `killpg` still names the group `run()` started.

    `poll`/`communicate` already reap the leader. The pid can be recycled before
    the `finally` block signals it. A live `getpgid` after the reap belongs to
    someone else. A dead pid is signaled only when group members remain
    (grandchildren whose leader has exited).
    """
    try:
        pgid = os.getpgid(pid)
    except ProcessLookupError:
        if not leader_reaped:
            return False
        try:
            os.killpg(pid, 0)
        except OSError:
            return False
        return True
    except OSError:
        return False
    if pgid != pid or leader_reaped:
        return False
    return True


def _kill(proc: subprocess.Popen) -> None:
    pid = proc.pid
    leader = pid in _leaders
    exited = proc.poll() is not None
    # A dead session leader must still take its grandchildren with it.
    if exited and not leader:
        return
    try:
        if os.name == 'nt':
            if not exited:
                subprocess.run(
                    ['taskkill', '/F', '/T', '/PID', str(pid)],
                    capture_output=True, timeout=5, check=False,
                    creationflags=int(getattr(subprocess, 'CREATE_NO_WINDOW', _CREATE_NO_WINDOW)),
                )
        elif leader:
            if _group_owned(pid, exited):
                os.killpg(pid, signal.SIGKILL)
        elif not exited:
            proc.kill()
    except (OSError, subprocess.TimeoutExpired):
        if not exited:
            try:
                proc.kill()
            except OSError:
                pass
    if proc.poll() is not None:
        return
    try:
        proc.wait(timeout=3)
    except subprocess.TimeoutExpired:
        try:
            proc.kill()
        except OSError:
            pass


def _stop_requested(project_id: Optional[str]) -> bool:
    return is_cancelled(project_id) or is_stopped(project_id) or _marker_requests_stop(project_id)


def _file_size_safe(path: Optional[Path]) -> int:
    if path is None:
        return -1
    try:
        return path.stat().st_size
    except OSError:
        return -1


def _wait_child(
    proc: subprocess.Popen,
    timeout: Optional[float],
    project_id: str,
    *,
    progress_path: Optional[Path] = None,
    stall_timeout: Optional[float] = None,
):
    """Poll the child so a cancel marker written by another process stops this render.

    When ``progress_path`` is supplied (e.g. an ffmpeg output file), a process that is
    actively writing bytes past ``timeout`` is granted bounded heartbeat extensions up to
    ``max(timeout * 3, 3600)`` instead of being killed mid-encode on low-spec hardware.
    """
    now = time.monotonic()
    soft_deadline = None if timeout is None else now + float(timeout)
    stall_window = float(stall_timeout) if stall_timeout is not None else 180.0
    hard_deadline = None if timeout is None else now + max(float(timeout) * 3.0, 3600.0)
    last_size = _file_size_safe(progress_path)
    last_progress = now
    while True:
        now = time.monotonic()
        if progress_path is not None:
            cur_size = _file_size_safe(progress_path)
            if cur_size >= 0 and cur_size != last_size:
                last_size = cur_size
                if cur_size > 0:
                    last_progress = now
        slice_timeout = 0.5
        if soft_deadline is not None:
            if now >= soft_deadline:
                actively_writing = (
                    progress_path is not None
                    and last_size > 0
                    and (now - last_progress) < stall_window
                    and (hard_deadline is None or now < hard_deadline)
                )
                if not actively_writing:
                    raise subprocess.TimeoutExpired(proc.args, timeout)
            else:
                slice_timeout = min(0.5, max(0.05, soft_deadline - now))
        try:
            return proc.communicate(timeout=slice_timeout)
        except subprocess.TimeoutExpired:
            checkpoint(project_id)


def run(
    cmd,
    *,
    check: bool = False,
    timeout: Optional[float] = None,
    capture_output: bool = False,
    progress_path: Optional[Path] = None,
    stall_timeout: Optional[float] = None,
    **kwargs,
):
    """subprocess.run for long children (ffmpeg) of the bound project: deleting the project kills them.

    Unbound callers (branding cache warm-up, etc.) still take ``_lock`` for check+Popen
    so ``begin_shutdown`` cannot slip a child in between the flag read and the spawn.
    """
    project_id = _current.get()
    if capture_output:
        kwargs = dict(kwargs)
        kwargs['stdout'] = subprocess.PIPE
        kwargs['stderr'] = subprocess.PIPE
    if project_id is None:
        with _lock:
            if _shutting_down:
                raise ServiceRestarted()
            proc = subprocess.Popen(cmd, **kwargs)
        with proc:
            try:
                stdout, stderr = proc.communicate(timeout=timeout)
            except subprocess.TimeoutExpired:
                proc.kill()
                stdout, stderr = proc.communicate()
                raise subprocess.TimeoutExpired(proc.args, timeout, output=stdout, stderr=stderr) from None
            except BaseException:
                proc.kill()
                raise
        result = subprocess.CompletedProcess(proc.args, proc.returncode, stdout, stderr)
        if check:
            result.check_returncode()
        return result
    checkpoint(project_id)
    kwargs = _spawn_kwargs(kwargs)
    with _lock:
        checkpoint(project_id)
        proc = subprocess.Popen(cmd, **kwargs)
        _processes.setdefault(project_id, set()).add(proc)
        if os.name != 'nt':
            _leaders.add(proc.pid)
    with proc:
        try:
            if _stop_requested(project_id):
                _kill(proc)  # cancelled between the checkpoint and the registration
            try:
                stdout, stderr = _wait_child(
                    proc,
                    timeout,
                    project_id,
                    progress_path=progress_path,
                    stall_timeout=stall_timeout,
                )
            except subprocess.TimeoutExpired:
                _kill(proc)
                stdout, stderr = proc.communicate()
                raise subprocess.TimeoutExpired(proc.args, timeout, output=stdout, stderr=stderr) from None
            except BaseException:
                _kill(proc)
                raise
        finally:
            if _stop_requested(project_id):
                _kill(proc)  # the leader may already have exited; the group is still in _leaders
            with _lock:
                _leaders.discard(proc.pid)
                running = _processes.get(project_id)
                if running is not None:
                    running.discard(proc)
                    if not running:
                        _processes.pop(project_id, None)
    checkpoint(project_id)  # killed by the delete: stop, do not report an encoder failure
    result = subprocess.CompletedProcess(proc.args, proc.returncode, stdout, stderr)
    if check:
        result.check_returncode()
    return result
