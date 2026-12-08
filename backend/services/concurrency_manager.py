"""In-process resource locking and task concurrency guard."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
import threading
from typing import Any, Callable, Dict, Optional

from .exceptions import ConcurrentError


@dataclass
class LockInfo:
    resource_id: str
    task_id: str
    acquired_at: datetime
    timeout: timedelta
    is_released: bool = False


class ConcurrencyManager:
    """Thread-safe in-memory lock table with TTL expiration."""

    def __init__(self):
        self._locks: Dict[str, LockInfo] = {}
        self._lock = threading.RLock()

    def _purge_if_expired(self, resource_id: str) -> None:
        info = self._locks.get(resource_id)
        if info and datetime.now() - info.acquired_at > info.timeout:
            info.is_released = True
            del self._locks[resource_id]

    def acquire_lock(
        self, resource_id: str, task_id: str, timeout_seconds: int = 30
    ) -> bool:
        with self._lock:
            self._purge_if_expired(resource_id)
            existing = self._locks.get(resource_id)
            if existing:
                return existing.task_id == task_id
            self._locks[resource_id] = LockInfo(
                resource_id, task_id, datetime.now(), timedelta(seconds=timeout_seconds)
            )
            return True

    def release_lock(self, resource_id: str, task_id: str) -> bool:
        with self._lock:
            info = self._locks.get(resource_id)
            if not info or info.task_id != task_id:
                return False
            info.is_released = True
            del self._locks[resource_id]
            return True

    def is_locked(self, resource_id: str) -> bool:
        with self._lock:
            self._purge_if_expired(resource_id)
            return resource_id in self._locks

    @contextmanager
    def lock_context(self, resource_id: str, task_id: str, timeout_seconds: int = 30):
        if not self.acquire_lock(resource_id, task_id, timeout_seconds):
            raise ConcurrentError(
                f"无法获取锁: {resource_id}",
                resource=resource_id,
                details={"task_id": task_id, "timeout": timeout_seconds},
            )
        try:
            yield
        finally:
            self.release_lock(resource_id, task_id)


class TaskScheduler:
    """Per-project active task guard."""

    def __init__(self, manager: ConcurrencyManager):
        self.concurrency_manager = manager
        self._running_tasks: Dict[str, Dict[str, Any]] = {}
        self._lock = threading.RLock()

    def can_start_task(self, project_id: str, task_id: str) -> bool:
        if self.concurrency_manager.is_locked(f"project_{project_id}"):
            return False
        with self._lock:
            return task_id not in self._running_tasks

    def start_task(
        self, project_id: str, task_id: str, task_info: Dict[str, Any]
    ) -> bool:
        if not self.can_start_task(
            project_id, task_id
        ) or not self.concurrency_manager.acquire_lock(
            f"project_{project_id}", task_id
        ):
            return False
        with self._lock:
            self._running_tasks[task_id] = {
                "project_id": project_id,
                "task_id": task_id,
                "started_at": datetime.now(),
                "task_info": task_info,
            }
        return True

    def finish_task(self, project_id: str, task_id: str) -> None:
        self.concurrency_manager.release_lock(f"project_{project_id}", task_id)
        with self._lock:
            self._running_tasks.pop(task_id, None)


concurrency_manager = ConcurrencyManager()
task_scheduler = TaskScheduler(concurrency_manager)


def with_concurrency_control(resource_id_func: Optional[Callable] = None):
    def decorator(func):
        def wrapper(*args, **kwargs):
            context = next(
                (a for a in args if hasattr(a, "project_id") and hasattr(a, "task_id")),
                None,
            )
            project_id = (
                getattr(context, "project_id", None)
                or kwargs.get("project_id")
                or (str(args[0]) if args else None)
            )
            task_id = (
                getattr(context, "task_id", None)
                or kwargs.get("task_id")
                or (f"temp_task_{project_id}" if project_id else None)
            )
            if not project_id:
                raise ValueError("无法确定project_id和task_id")
            resource_id = (
                resource_id_func(context or project_id)
                if resource_id_func
                else f"project_{project_id}"
            )
            details = {"project_id": project_id, "task_id": task_id}
            if not task_scheduler.can_start_task(project_id, task_id):
                raise ConcurrentError(
                    f"项目 {project_id} 正在被其他任务处理",
                    resource=resource_id,
                    details=details,
                )
            if not task_scheduler.start_task(
                project_id, task_id, {"function": func.__name__}
            ):
                raise ConcurrentError(
                    f"无法启动任务: {task_id}", resource=resource_id, details=details
                )
            try:
                return func(*args, **kwargs)
            finally:
                task_scheduler.finish_task(project_id, task_id)

        return wrapper

    return decorator
