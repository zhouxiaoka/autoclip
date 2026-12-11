"""Durable, single-lane queue for local Studio video imports.

The browser's File objects cannot survive a WebView restart. This ledger owns the
queue metadata and an app-managed copy of each source, then hands one project at a
time to the existing Studio pipeline. It deliberately uses a separate SQLite file
and data directory so upgrading a queue cannot alter the project database.

Facade module: core implementation is split by responsibility into
``backend/services/studio/import_queue_parts/``.
"""
from __future__ import annotations

import logging
import os
import re
import shutil
import sqlite3
import threading
import time

from backend.core.file_lock import ProcessLock
from backend.core.path_utils import get_data_directory
from backend.services.studio.import_queue_parts.batches import (
    _batch_features,
    _batch_options,
    _mark_item_and_pause,
    _set_paused,
    _update_item,
    clear_terminal,
    commit_source,
    commit_subtitle,
    control,
    create_batch,
    delete_item,
    ensure_coordinator,
    get_batch,
    get_item,
    patch_item,
    public_item,
    read_queue,
    retry_item,
)
from backend.services.studio.import_queue_parts.storage import (
    _create_fresh_ledger,
    _create_schema,
    _initialize_marker,
    _json,
    _now,
    _owned_child,
    _read_marker_bytes,
    _transaction,
    connect,
    initialized_marker,
    item_directory,
    ledger_path,
    queue_root,
)
from backend.services.studio.import_queue_parts.worker import (
    _claim_next,
    _coordinator_alive,
    _dispatch,
    _ensure_project,
    _generation_state,
    _instance_claim_lock_path,
    _is_instance_alive,
    _local_claims_active,
    _pid_is_alive,
    _preferences,
    _probe_claim_lock_held,
    _project_exists,
    _project_id,
    _raw_video,
    _reconcile_startup_locked,
    _run_claimed,
    _wait_for_project,
    _worker_loop,
    cleanup_orphans,
    process_one,
    reconcile_startup,
    start_background,
    stop_background,
    wake,
)

logger = logging.getLogger(__name__)

APPLICATION_ID = 1094928730
SCHEMA_VERSION = 1
_INITIALIZED = b"STUDIO_IMPORT_QUEUE_V1\n"
_VIDEO_EXTENSIONS = frozenset(
    {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v", ".flv", ".ts", ".mts", ".m2ts", ".mpg", ".mpeg", ".wmv"}
)
_ITEM_ID_PATTERN = re.compile(r"^[a-z0-9_-]{1,128}$")
_TERMINAL = frozenset({"completed", "partial", "failed", "cancelled"})
_PROJECT_TERMINAL = frozenset({"completed", "partial", "failed", "cancelled"})
_UPLOADABLE = frozenset({"needs_source", "blocked", "failed"})
_EDITABLE = frozenset({"needs_source", "uploading", "ready", "blocked", "failed"})
_MARKER_RETRY_DELAYS = (0.02, 0.05, 0.1, 0.2)
_INSTANCE_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,128}$")

_INIT_LOCK = ProcessLock(lambda: get_data_directory() / ".studio-import-queue-init.lock", timeout=20)
_QUEUE_PROCESS_LOCK = ProcessLock(lambda: get_data_directory() / ".studio-import-queue.lock", timeout=20)
_LOCAL_CLAIMS_LOCK = threading.Lock()
_ACTIVE_LOCAL_CLAIMS = 0
_STOP = threading.Event()
_WAKE = threading.Event()
_WORKER_LOCK = threading.Lock()
_WORKER: threading.Thread | None = None


class QueueError(RuntimeError):
    """Base error with an HTTP-safe category."""

    code = "queue_error"
    status = 409


class QueueConflict(QueueError):
    code = "queue_conflict"


class QueueInvalid(QueueError):
    code = "queue_invalid"
    status = 422


class QueueCorrupt(QueueError):
    code = "queue_corrupt"
    status = 503


class QueueUnavailable(QueueError):
    code = "queue_unavailable"
    status = 503


class _QueueStopped(RuntimeError):
    pass


__all__ = [
    "APPLICATION_ID",
    "QueueConflict",
    "QueueCorrupt",
    "QueueError",
    "QueueInvalid",
    "QueueUnavailable",
    "SCHEMA_VERSION",
    "_ACTIVE_LOCAL_CLAIMS",
    "_EDITABLE",
    "_INITIALIZED",
    "_INIT_LOCK",
    "_INSTANCE_ID_PATTERN",
    "_ITEM_ID_PATTERN",
    "_LOCAL_CLAIMS_LOCK",
    "_MARKER_RETRY_DELAYS",
    "_PROJECT_TERMINAL",
    "_QUEUE_PROCESS_LOCK",
    "_QueueStopped",
    "_STOP",
    "_TERMINAL",
    "_UPLOADABLE",
    "_VIDEO_EXTENSIONS",
    "_WAKE",
    "_WORKER",
    "_WORKER_LOCK",
    "_batch_features",
    "_batch_options",
    "_claim_next",
    "_coordinator_alive",
    "_create_fresh_ledger",
    "_create_schema",
    "_dispatch",
    "_ensure_project",
    "_generation_state",
    "_initialize_marker",
    "_instance_claim_lock_path",
    "_is_instance_alive",
    "_json",
    "_local_claims_active",
    "_mark_item_and_pause",
    "_now",
    "_owned_child",
    "_pid_is_alive",
    "_preferences",
    "_probe_claim_lock_held",
    "_project_exists",
    "_project_id",
    "_raw_video",
    "_read_marker_bytes",
    "_reconcile_startup_locked",
    "_run_claimed",
    "_set_paused",
    "_transaction",
    "_update_item",
    "_wait_for_project",
    "_worker_loop",
    "cleanup_orphans",
    "clear_terminal",
    "commit_source",
    "commit_subtitle",
    "connect",
    "control",
    "create_batch",
    "delete_item",
    "ensure_coordinator",
    "get_batch",
    "get_data_directory",
    "get_item",
    "initialized_marker",
    "item_directory",
    "ledger_path",
    "logger",
    "os",
    "patch_item",
    "process_one",
    "public_item",
    "queue_root",
    "read_queue",
    "reconcile_startup",
    "retry_item",
    "shutil",
    "sqlite3",
    "start_background",
    "stop_background",
    "threading",
    "time",
    "wake",
]
