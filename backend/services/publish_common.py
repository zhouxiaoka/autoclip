"""Shared secret config persistence and background job store for platform publishers."""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
import threading
from typing import Any, Callable
import uuid

logger = logging.getLogger(__name__)

INTERRUPTED_JOB_ERROR = "发布进程已中断，请再发一次。"


def publisher_user_agent() -> str:
    version = os.getenv("AUTOCLIP_APP_VERSION", "dev")
    return f"autoclip/{version} (+https://github.com/zhouxiaoka/autoclip)"


def read_secret_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError) as exc:
        logger.warning("Failed reading %s: %s", path, exc)
        return {}


def write_secret_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def clear_secret_json(path: Path) -> None:
    if path.exists():
        path.unlink()


class PublishJobStore:
    """In-memory + disk-backed publish job state with process-restart detection."""

    def __init__(
        self,
        subdir: str = "publish_jobs",
        file_prefix: str = "",
        provider: str | None = None,
    ):
        self.subdir = subdir
        self.file_prefix = file_prefix
        self.provider = provider
        self.jobs: dict[str, dict[str, Any]] = {}
        self.lock = threading.Lock()

    def jobs_dir(self) -> Path:
        from backend.core.path_utils import get_data_directory

        directory = get_data_directory() / self.subdir
        directory.mkdir(parents=True, exist_ok=True)
        return directory

    def _job_path(self, job_id: str) -> Path:
        return self.jobs_dir() / f"{self.file_prefix}{job_id}.json"

    def remember(
        self, job: dict[str, Any], *, suppress_disk_error: bool = False
    ) -> None:
        stored = dict(job)
        with self.lock:
            self.jobs[stored["job_id"]] = stored
            try:
                self._job_path(stored["job_id"]).write_text(
                    json.dumps(stored, ensure_ascii=False), encoding="utf-8"
                )
            except OSError:
                if not suppress_disk_error:
                    raise

    def read(self, job_id: str) -> dict[str, Any] | None:
        with self.lock:
            cached = self.jobs.get(job_id)
            if cached is not None:
                return dict(cached)
        path = self._job_path(job_id)
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return data if isinstance(data, dict) else None

    def is_alive(self, job_id: str) -> bool:
        with self.lock:
            return job_id in self.jobs

    def start(
        self,
        req: Any,
        runner: Callable[[str, Any], None],
        remember_fn: Callable[..., None],
        thread_prefix: str,
    ) -> dict[str, Any]:
        job_id = str(uuid.uuid4())
        payload: dict[str, Any] = {
            "job_id": job_id,
            "status": "queued",
            "project_id": req.project_id,
            "clip_id": req.clip_id,
        }
        if self.provider:
            payload["provider"] = self.provider
        remember_fn(payload)
        threading.Thread(
            target=runner,
            args=(job_id, req),
            daemon=True,
            name=f"{thread_prefix}-{job_id[:8]}",
        ).start()
        return {"ok": True, "job_id": job_id, "status": "queued"}

    def get_with_restart_guard(
        self,
        job_id: str,
        read_fn: Callable[[str], dict[str, Any] | None],
        remember_fn: Callable[..., None],
        *,
        require_provider: bool = False,
        suppress_disk_error: bool = False,
    ) -> tuple[dict[str, Any] | None, bool]:
        job = read_fn(job_id)
        if not job or (
            require_provider and self.provider and job.get("provider") != self.provider
        ):
            return None, False
        if not self.is_alive(job_id) and job.get("status") in {"queued", "running"}:
            job["status"] = "failed"
            job["error"] = INTERRUPTED_JOB_ERROR
            if suppress_disk_error:
                remember_fn(job, suppress_disk_error=True)
            else:
                remember_fn(job)
            return job, True
        return job, False
