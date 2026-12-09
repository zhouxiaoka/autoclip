"""Process and per-project locking plus lock-release deferral hooks for Studio store."""
import logging
import re
import threading
from collections import OrderedDict
from functools import wraps
from pathlib import Path
from time import monotonic

from backend.core.failure_codes import UserFacingError
from backend.core.file_lock import (
    LOCK_TIMEOUT_CODE,
    LockTimeout,
    ProcessLock,
)
from backend.core.file_lock import (
    release as _release_file_lock,
)

logger = logging.getLogger('backend.services.studio.store')


def _store():
    from backend.services.studio import store

    return store


def _lock_path():
    # Outside projects/: project listings must never see it.
    return Path(_store().get_projects_directory()).parent / '.studio-store.lock'


_barrier_cond = threading.Condition(threading.Lock())
_active_project_ops = 0
_thread_project_ops: dict[int, int] = {}
_global_waiters = 0
_global_owner: int | None = None


def _release_project_admission(tid: int) -> None:
    global _active_project_ops
    with _barrier_cond:
        _active_project_ops = max(0, _active_project_ops - 1)
        remaining = _thread_project_ops.get(tid, 0) - 1
        if remaining > 0:
            _thread_project_ops[tid] = remaining
        else:
            _thread_project_ops.pop(tid, None)
        if _active_project_ops == 0:
            _barrier_cond.notify_all()


class _GlobalStoreLock(ProcessLock):
    """Exclusive global index/barrier lock (used by reference_index / shutdown_marker / legacy transactions).

    Per-project operations acquire ``project_lock(project_id)`` in shared mode so different
    projects run in parallel, while ``store.lock`` acts as an exclusive in-process RW barrier:
    it waits for all admitted per-project locks to finish, blocks new per-project admissions
    while held or waiting, and preserves ``store.lock`` -> ``project_lock`` re-entrancy for
    the owning thread.
    """

    def acquire(self, blocking: bool = True, timeout: float = -1) -> bool:
        global _global_waiters, _global_owner
        if self._is_owned():
            return super().acquire(blocking=blocking, timeout=timeout)
        explicit = blocking and timeout >= 0
        budget = (timeout if explicit else self.timeout) if blocking else 0.0
        deadline = monotonic() + max(0.0, budget)
        tid = threading.get_ident()
        with _barrier_cond:
            if not blocking:
                if _global_owner is not None or _active_project_ops > 0:
                    return False
                _global_owner = tid
            else:
                _global_waiters += 1
                try:
                    while _global_owner is not None or _active_project_ops > 0:
                        remaining = deadline - monotonic()
                        if remaining <= 0:
                            if explicit:
                                return False
                            logger.warning('Global store lock waited for active operations timeout (%s)', LOCK_TIMEOUT_CODE)
                            raise LockTimeout()
                        _barrier_cond.wait(remaining)
                    _global_owner = tid
                finally:
                    _global_waiters -= 1
                    if _global_owner is None and _global_waiters == 0:
                        _barrier_cond.notify_all()
        got = False
        try:
            if not blocking:
                got = super().acquire(blocking=False)
            else:
                remaining = max(0.0, deadline - monotonic())
                got = super().acquire(blocking=True, timeout=remaining)
                if not got and not explicit:
                    logger.warning('Global store lock not acquired in time (%s)', LOCK_TIMEOUT_CODE)
                    raise LockTimeout()
        finally:
            if not got:
                with _barrier_cond:
                    if _global_owner == tid:
                        _global_owner = None
                        _barrier_cond.notify_all()
        return got

    def release(self) -> None:
        global _global_owner
        self._depth -= 1
        finished = self._depth == 0
        if finished and self._handle is not None:
            handle, self._handle = self._handle, None
            _release_file_lock(handle)
        hook = self.after_release if finished else None
        self._thread.release()
        if finished:
            with _barrier_cond:
                if _global_owner == threading.get_ident():
                    _global_owner = None
                _barrier_cond.notify_all()
        if hook is not None:
            try:
                hook()
            except Exception:
                logger.warning('Lock release hook failed')


class _ProjectProcessLock(ProcessLock):
    """Per-project re-entrant ProcessLock coordinated with the in-process ``store.lock`` RW barrier."""

    def __init__(self, path_fn):
        super().__init__(path_fn)
        self._override_timeout = None
        self._admitted_tid: int | None = None

    @property
    def timeout(self):
        return self._override_timeout if self._override_timeout is not None else lock.timeout

    @timeout.setter
    def timeout(self, value):
        self._override_timeout = value

    def acquire(self, blocking: bool = True, timeout: float = -1) -> bool:
        global _active_project_ops
        if self._is_owned():
            return super().acquire(blocking=blocking, timeout=timeout)
        explicit = blocking and timeout >= 0
        budget = (timeout if explicit else self.timeout) if blocking else 0.0
        deadline = monotonic() + max(0.0, budget)
        tid = threading.get_ident()
        admitted = False
        with _barrier_cond:
            if _global_owner == tid:
                # Same thread already holds store.lock -> allow re-entrant store.lock -> project_lock.
                admitted = False
            elif _thread_project_ops.get(tid, 0) > 0:
                # Same thread already holds another project lock -> avoid self-deadlock on waiting global writer.
                _active_project_ops += 1
                _thread_project_ops[tid] += 1
                admitted = True
            else:
                while _global_owner is not None or _global_waiters > 0:
                    if not blocking:
                        return False
                    remaining = deadline - monotonic()
                    if remaining <= 0:
                        if explicit:
                            return False
                        logger.warning('Project lock waited for global store lock timeout (%s)', LOCK_TIMEOUT_CODE)
                        raise LockTimeout()
                    _barrier_cond.wait(remaining)
                _active_project_ops += 1
                _thread_project_ops[tid] = 1
                admitted = True
        got = False
        try:
            if not blocking:
                got = super().acquire(blocking=False)
            else:
                remaining = max(0.0, deadline - monotonic())
                got = super().acquire(blocking=True, timeout=remaining)
                if not got and not explicit:
                    logger.warning('Project lock not acquired in time (%s)', LOCK_TIMEOUT_CODE)
                    raise LockTimeout()
        finally:
            if not got and admitted:
                _release_project_admission(tid)
        if got and admitted:
            self._admitted_tid = tid
        return got

    def release(self) -> None:
        self._depth -= 1
        finished = self._depth == 0
        if finished and self._handle is not None:
            handle, self._handle = self._handle, None
            _release_file_lock(handle)
        hook = self.after_release if finished else None
        admitted_tid = self._admitted_tid if finished else None
        if finished:
            self._admitted_tid = None
        self._thread.release()
        if admitted_tid is not None:
            _release_project_admission(admitted_tid)
        if hook is not None:
            try:
                hook()
            except Exception:
                logger.warning('Lock release hook failed')


# Lightweight index/barrier lock for reference_index() and legacy store-wide transactions.
lock = _GlobalStoreLock(_lock_path)
_project_locks_guard = threading.Lock()
_project_locks: OrderedDict[tuple[str, str], _ProjectProcessLock] = OrderedDict()
_MAX_PROJECT_LOCKS = 512
_deferred_terminals = threading.local()
_deferred_crash_recoveries = threading.local()


def _sanitize_project_id(project_id: str) -> str:
    if not isinstance(project_id, str) or not re.fullmatch(r'[a-zA-Z0-9_-]{1,100}', project_id):
        raise UserFacingError('无效项目 ID')
    return project_id


def _project_lock_path(project_id: str) -> Path:
    safe = _sanitize_project_id(project_id)
    # Outside projects/: project listings and orphan cleanup must never see lock files,
    # and deleting projects/<id> on Windows must never collide with an open lock handle.
    return Path(_store().get_projects_directory()).parent / '.studio-locks' / f'{safe}.lock'


def project_lock(project_id: str) -> ProcessLock:
    """Return the per-project re-entrant ProcessLock for ``project_id``."""
    safe = _sanitize_project_id(project_id)
    root_key = str(Path(_store().get_projects_directory()).resolve())
    key = (root_key, safe)
    with _project_locks_guard:
        plock = _project_locks.get(key)
        if plock is not None:
            _project_locks.move_to_end(key)
            return plock
        plock = _ProjectProcessLock(lambda _pid=safe: _project_lock_path(_pid))
        plock.after_release = _after_project_lock_release
        _project_locks[key] = plock
        if len(_project_locks) > _MAX_PROJECT_LOCKS:
            for old_key, old_lock in list(_project_locks.items()):
                if len(_project_locks) <= _MAX_PROJECT_LOCKS:
                    break
                if old_key != key and old_lock._depth == 0 and not old_lock._is_owned() and old_lock._admitted_tid is None:
                    _project_locks.pop(old_key, None)
        return plock


def _serialized(fn):
    @wraps(fn)
    def run(*args, **kwargs):
        project_id = args[0] if args else kwargs['project_id']
        with _store().project_lock(project_id):
            return fn(*args, **kwargs)
    return run


def _defer_crash_recovery(dead_instance, data):
    queued = getattr(_deferred_crash_recoveries, 'items', None)
    if queued is None:
        _deferred_crash_recoveries.items = queued = []
    queued.append((dead_instance, data))


def _deliver_deferred_crash_recoveries():
    pending = getattr(_deferred_crash_recoveries, 'items', None)
    if not pending:
        return
    _deferred_crash_recoveries.items = None
    s = _store()
    for dead_instance, recovered_data in pending:
        s._report_crash_recovery(dead_instance, recovered_data)
        from backend.services.studio.shutdown_marker import release

        release(dead_instance)


def _defer_terminals(pending):
    """Queue success-rate payloads while the store lock is held. The outermost release sends them."""
    if not pending:
        return
    queued = getattr(_deferred_terminals, 'events', None)
    if queued is None:
        _deferred_terminals.events = queued = []
    queued.extend(pending)


def _deliver_deferred_terminals():
    pending = getattr(_deferred_terminals, 'events', None)
    if not pending:
        return
    _deferred_terminals.events = None
    _post_deferred_terminals(pending)


def _post_deferred_terminals(pending):
    from backend.services.studio.terminal_outbox import accept

    accept(pending)


def _after_store_release():
    if lock._is_owned():
        return
    _deliver_deferred_terminals()
    try:
        from backend.services.diagnostics.observe import deliver_pending

        deliver_pending()
    except Exception:
        logger.warning('diagnostics delivery failed')


def _after_project_lock_release():
    # Release dead shutdown markers AFTER the per-project lock drops so lock order
    # stays strictly store.lock -> project_lock (never project_lock -> store.lock).
    _deliver_deferred_crash_recoveries()
    _after_store_release()


lock.after_release = _after_store_release
