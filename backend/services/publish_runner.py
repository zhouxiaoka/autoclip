"""Unified PublishJobRunner with bounded ThreadPoolExecutor & startup interrupted-job recovery.

Replaces scattered per-provider daemon thread spawning with a single bounded pool
(`max_workers=3`) and provides durable batch-schedule execution that survives page navigation.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
import logging
from pathlib import Path
import threading
from typing import Any, Callable
import uuid

from backend.core.path_utils import get_data_directory

logger = logging.getLogger(__name__)

MAX_PUBLISH_WORKERS = 3
INTERRUPTED_STATUS = "interrupted"
INTERRUPTED_MESSAGE = "发布任务因应用重启而中断，可在发布日历详情抽屉中一键重试。"


class PublishJobRunner:
    """Bounded worker pool + disk-backed batch-schedule runner for all publish channels."""

    def __init__(self, *, max_workers: int = MAX_PUBLISH_WORKERS) -> None:
        self._lock = threading.Lock()
        self._max_workers = max(1, int(max_workers))
        self._executor: ThreadPoolExecutor | None = None
        self._active_ids: set[str] = set()

    def _pool(self) -> ThreadPoolExecutor:
        with self._lock:
            if self._executor is None:
                self._executor = ThreadPoolExecutor(
                    max_workers=self._max_workers,
                    thread_name_prefix="publish-runner",
                )
            return self._executor

    def submit(self, job_id: str, fn: Callable[[], None]) -> None:
        """Run `fn` inside the bounded publish executor and track live job IDs."""
        with self._lock:
            self._active_ids.add(job_id)

        def _wrapped() -> None:
            try:
                fn()
            finally:
                with self._lock:
                    self._active_ids.discard(job_id)

        self._pool().submit(_wrapped)

    def is_active(self, job_id: str) -> bool:
        with self._lock:
            return job_id in self._active_ids

    def jobs_dir(self, subdir: str = "publish_jobs") -> Path:
        directory = get_data_directory() / subdir
        directory.mkdir(parents=True, exist_ok=True)
        return directory

    def reconcile_interrupted_jobs(self, subdirs: tuple[str, ...] = ("publish_jobs", "bilibili_jobs")) -> list[str]:
        """Mark stale disk-persisted queued/running publish jobs as `interrupted` at startup."""
        marked: list[str] = []
        for subdir in subdirs:
            directory = self.jobs_dir(subdir)
            for path in directory.glob("*.json"):
                try:
                    data = json.loads(path.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    continue
                if not isinstance(data, dict):
                    continue
                job_id = str(data.get("job_id") or "").strip()
                if not job_id or self.is_active(job_id):
                    continue
                if data.get("status") in {"queued", "running"}:
                    data["status"] = INTERRUPTED_STATUS
                    data["error"] = data.get("error") or INTERRUPTED_MESSAGE
                    data["retryable"] = True
                    try:
                        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
                        marked.append(job_id)
                    except OSError:
                        continue
        if marked:
            logger.info("PublishJobRunner marked %d interrupted job(s) on startup", len(marked))
        return marked

    def start_batch_schedule(
        self,
        items: list[dict[str, Any]],
        dispatcher: Callable[[dict[str, Any]], dict[str, Any]],
    ) -> dict[str, Any]:
        """Persist and sequentially execute a multi-clip batch-schedule queue in the background."""
        batch_id = f"batch_{uuid.uuid4().hex[:12]}"
        path = self.jobs_dir("publish_jobs") / f"{batch_id}.json"
        state: dict[str, Any] = {
            "job_id": batch_id,
            "kind": "batch_schedule",
            "status": "queued",
            "total": len(items),
            "completed": 0,
            "failed": 0,
            "results": [],
        }
        path.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")

        def _run_batch() -> None:
            state["status"] = "running"
            path.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
            for item in items:
                try:
                    res = dispatcher(item)
                    state["results"].append({"ok": True, "item": item, "result": res})
                    state["completed"] += 1
                except Exception as exc:  # noqa: BLE001
                    state["results"].append({"ok": False, "item": item, "error": str(exc)[:300]})
                    state["failed"] += 1
                try:
                    path.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
                except OSError:
                    pass
            if state["failed"] == 0:
                state["status"] = "completed"
            elif state["completed"] > 0:
                state["status"] = "partial"
            else:
                state["status"] = "failed"
            try:
                path.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
            except OSError:
                pass

        self.submit(batch_id, _run_batch)
        return {"ok": True, "batch_id": batch_id, "status": "queued", "total": len(items)}

    def get_batch_status(self, batch_id: str) -> dict[str, Any] | None:
        path = self.jobs_dir("publish_jobs") / f"{batch_id}.json"
        if not path.is_file():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return data if isinstance(data, dict) else None


_default_runner = PublishJobRunner()


def get_publish_runner() -> PublishJobRunner:
    return _default_runner
