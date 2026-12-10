"""Durable, single-lane queue for local Studio video imports.

The browser's File objects cannot survive a WebView restart. This ledger owns the
queue metadata and an app-managed copy of each source, then hands one project at a
time to the existing Studio pipeline. It deliberately uses a separate SQLite file
and data directory so upgrading a queue cannot alter the project database.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import sqlite3
import threading
import time
import uuid
from collections.abc import Iterable
from contextlib import contextmanager, suppress
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from backend.core.file_lock import ProcessLock
from backend.core.path_utils import get_data_directory

logger = logging.getLogger(__name__)

APPLICATION_ID = 1094928730
SCHEMA_VERSION = 1
_INITIALIZED = b"STUDIO_IMPORT_QUEUE_V1\n"
_VIDEO_EXTENSIONS = frozenset(
    {
        ".mp4",
        ".mov",
        ".mkv",
        ".webm",
        ".avi",
        ".m4v",
        ".flv",
        ".ts",
        ".mts",
        ".m2ts",
        ".mpg",
        ".mpeg",
        ".wmv",
        ".3gp",
        ".ogv",
        ".vob",
    }
)
_ITEM_ID_PATTERN = re.compile(r"^[a-z0-9_-]{1,128}$")
_TERMINAL = frozenset({"completed", "partial", "failed", "cancelled"})
_PROJECT_TERMINAL = frozenset({"completed", "partial", "failed", "cancelled"})
_UPLOADABLE = frozenset({"needs_source", "missing_source", "blocked", "failed"})
_EDITABLE = frozenset({"needs_source", "missing_source", "uploading", "ready", "blocked", "failed"})
_SOURCE_LINK_NAME = "source-link.json"
_SOURCE_LINK_SCHEMA = 1
_INIT_LOCK = ProcessLock(lambda: get_data_directory() / ".studio-import-queue-init.lock", timeout=20)
_QUEUE_PROCESS_LOCK = ProcessLock(lambda: get_data_directory() / ".studio-import-queue.lock", timeout=20)
_ITEM_LOCKS: dict[str, ProcessLock] = {}
_ITEM_LOCKS_GUARD = threading.Lock()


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


class _QueueSourceUnavailable(RuntimeError):
    pass


def queue_root() -> Path:
    return get_data_directory() / "studio-import-queue"


def ledger_path() -> Path:
    return get_data_directory() / "studio-import-queue.sqlite3"


def initialized_marker(path: Path) -> Path:
    return path.with_suffix(".initialized")


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _owned_child(root: Path, value: str) -> Path:
    if not isinstance(value, str) or not value or Path(value).name != value or value in {".", ".."}:
        raise QueueCorrupt("queue path is invalid")
    result = (root / value).resolve()
    try:
        result.relative_to(root.resolve())
    except ValueError:
        raise QueueCorrupt("queue path escaped its root") from None
    return result


def item_directory(item_id: str) -> Path:
    if not _ITEM_ID_PATTERN.fullmatch(item_id):
        raise QueueInvalid("queue item id is invalid")
    root = queue_root()
    root.mkdir(parents=True, exist_ok=True)
    return _owned_child(root, item_id)


_MARKER_RETRY_DELAYS = (0.02, 0.05, 0.1, 0.2)


def _read_marker_bytes(marker: Path) -> bytes:
    for delay in (*_MARKER_RETRY_DELAYS, None):
        try:
            return marker.read_bytes()
        except PermissionError:
            if delay is None:
                raise
            time.sleep(delay)
    return b""


def _item_source_link_path(item_id: str) -> Path:
    return item_directory(item_id) / _SOURCE_LINK_NAME


@contextmanager
def _item_lock(item_id: str):
    """Serialize all source/subtitle custody changes for one queue item."""
    if not _ITEM_ID_PATTERN.fullmatch(item_id):
        raise QueueInvalid("queue item id is invalid")
    with _ITEM_LOCKS_GUARD:
        lock = _ITEM_LOCKS.get(item_id)
        if lock is None:
            lock = ProcessLock(
                lambda: get_data_directory() / ".studio-import-item-locks" / f"{item_id}.lock",
                timeout=20,
            )
            _ITEM_LOCKS[item_id] = lock
    with lock:
        yield


def _remove_owned_file(path: Path) -> None:
    """Best-effort cleanup after a durable queue commit."""
    try:
        path.unlink(missing_ok=True)
    except OSError:
        logger.warning("Could not remove stale Studio queue file %s", path.name)


def _read_subtitle_file(path: Path) -> bytes:
    from backend.services.studio import source_resolver

    return source_resolver.read_subtitle_bytes(path)


def _normalize_subtitle_bytes(data: bytes | None) -> bytes | None:
    if data is None:
        return None
    from backend.services.studio.subtitle_codec import (
        SubtitleValidationError,
        normalize_subtitle_bytes,
    )

    try:
        return normalize_subtitle_bytes(data)
    except SubtitleValidationError as error:
        raise QueueInvalid("subtitle_invalid") from error


def _atomic_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(payload, stream, ensure_ascii=False, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _read_item_source_link(item_id: str) -> dict[str, Any] | None:
    path = _item_source_link_path(item_id)
    if not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(payload, dict) or payload.get("schema_version") != _SOURCE_LINK_SCHEMA:
        return None
    return payload


def _initialize_marker(path: Path) -> None:
    marker = initialized_marker(path)
    if marker.is_symlink():
        raise QueueCorrupt("queue initialization marker is invalid")
    if marker.exists():
        if _read_marker_bytes(marker) != _INITIALIZED:
            raise QueueCorrupt("queue initialization marker is invalid")
        return
    temporary = marker.with_name(f".{marker.name}.{uuid.uuid4().hex}.tmp")
    try:
        fd = os.open(
            temporary,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0),
            0o600,
        )
        try:
            os.write(fd, _INITIALIZED)
            os.fsync(fd)
        finally:
            os.close(fd)
        for delay in (*_MARKER_RETRY_DELAYS, None):
            if marker.is_symlink():
                raise QueueCorrupt("queue initialization marker is invalid")
            try:
                os.replace(temporary, marker)
                return
            except (PermissionError, FileExistsError):
                if marker.exists() and not marker.is_symlink():
                    try:
                        if _read_marker_bytes(marker) == _INITIALIZED:
                            return
                    except OSError:
                        pass
                if delay is None:
                    raise
                time.sleep(delay)
    finally:
        with suppress(OSError):
            if temporary.exists():
                temporary.unlink()


def _create_schema(conn: sqlite3.Connection) -> None:
    from backend.core.database import _SQLITE_RETRY_DELAYS, is_transient_sqlite_operational_error

    schema_sql = """
        CREATE TABLE IF NOT EXISTS control (
            singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
            desired_state TEXT NOT NULL CHECK (desired_state IN ('running', 'paused')),
            last_error TEXT NOT NULL DEFAULT '',
            last_instance TEXT,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS batches (
            id TEXT PRIMARY KEY,
            batch_key TEXT NOT NULL UNIQUE,
            name TEXT NOT NULL,
            options TEXT NOT NULL,
            features TEXT NOT NULL,
            payload_hash TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS items (
            id TEXT PRIMARY KEY,
            batch_id TEXT NOT NULL REFERENCES batches(id) ON DELETE CASCADE,
            position INTEGER NOT NULL,
            name TEXT NOT NULL,
            extension TEXT NOT NULL,
            expected_size INTEGER,
            duration REAL,
            source_window TEXT NOT NULL,
            status TEXT NOT NULL,
            issue TEXT NOT NULL DEFAULT '',
            project_id TEXT,
            source_rel TEXT,
            subtitle_rel TEXT,
            source_size INTEGER,
            source_sha256 TEXT,
            claim_instance TEXT,
            recoveries INTEGER NOT NULL DEFAULT 0,
            retry_requested INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(batch_id, position)
        );
        CREATE INDEX IF NOT EXISTS items_status_position ON items(status, position);
        INSERT OR IGNORE INTO control(singleton, desired_state, last_error, last_instance, updated_at)
        VALUES (1, 'paused', '', NULL, datetime('now'));
        """
    for delay in (*_SQLITE_RETRY_DELAYS, None):
        try:
            conn.execute(f"PRAGMA application_id={APPLICATION_ID}")
            conn.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
            conn.executescript(schema_sql)
            return
        except sqlite3.OperationalError as exc:
            if delay is None or not is_transient_sqlite_operational_error(exc):
                raise
            time.sleep(delay)


def connect() -> sqlite3.Connection:
    path = ledger_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_symlink():
        raise QueueCorrupt("queue ledger must not be a symlink")
    marker = initialized_marker(path)
    if marker.exists() and not path.exists():
        raise QueueCorrupt("initialized queue ledger is missing")
    if not path.exists():
        with _INIT_LOCK:
            if marker.exists() and not path.exists():
                raise QueueCorrupt("initialized queue ledger is missing")
            if not path.exists():
                _create_fresh_ledger(path)
    conn = sqlite3.connect(path, timeout=20)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA synchronous=FULL")
        conn.execute("PRAGMA foreign_keys=ON")
        application_id = conn.execute("PRAGMA application_id").fetchone()[0]
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            )
        }
        if application_id != APPLICATION_ID or version != SCHEMA_VERSION:
            raise QueueCorrupt("queue ledger version mismatch")
        elif tables != {"control", "batches", "items"}:
            raise QueueCorrupt("queue ledger structure mismatch")
        elif conn.execute("SELECT COUNT(*) FROM control WHERE singleton=1").fetchone()[0] != 1:
            raise QueueCorrupt("queue control row is missing")
        _initialize_marker(path)
        return conn
    except BaseException:
        conn.close()
        raise


def _create_fresh_ledger(path: Path) -> None:
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.init")
    try:
        fd = os.open(
            temporary,
            os.O_RDWR | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0),
            0o600,
        )
        os.close(fd)
        conn = sqlite3.connect(temporary, timeout=20)
        try:
            conn.execute("PRAGMA synchronous=FULL")
            _create_schema(conn)
            conn.commit()
        finally:
            conn.close()
        with temporary.open("rb+") as handle:
            os.fsync(handle.fileno())
        os.replace(temporary, path)
        if os.name != "nt":
            parent = os.open(path.parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
            try:
                os.fsync(parent)
            finally:
                os.close(parent)
    finally:
        temporary.unlink(missing_ok=True)


@contextmanager
def _transaction():
    conn = connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()


def public_item(row: dict[str, Any]) -> dict[str, Any]:
    link = _read_item_source_link(row["id"]) if not row.get("source_rel") else None
    source_kind = "managed" if row.get("source_rel") else ("linked" if link else "none")
    source_available = bool(
        row.get("source_rel")
        and (item_directory(row["id"]) / row["source_rel"]).is_file()
    )
    if link:
        try:
            from backend.services.studio import source_resolver

            linked_media = source_resolver.canonical_media_file(link.get("path", ""))
            current = source_resolver.fingerprint(linked_media)
            source_available = (
                current["size"] == link.get("size")
                and current["mtime_ns"] == link.get("mtime_ns")
            )
        except Exception:
            source_available = False
    subtitle_origin = (link or {}).get("subtitle_origin") or ("attached" if row.get("subtitle_rel") else "")
    return {
        "id": row["id"],
        "batch_id": row["batch_id"],
        "name": row["name"],
        "status": row["status"],
        "issue": row["issue"] or "",
        "project_id": row["project_id"],
        "duration": row["duration"],
        "source_window": row["source_window"],
        "has_managed_source": bool(row.get("source_rel")),
        "has_source": source_available,
        "source_kind": source_kind,
        "source_available": source_available,
        "has_subtitle": bool(row.get("subtitle_rel")),
        "subtitle_origin": subtitle_origin,
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def read_queue(*, include_terminal: bool = True) -> dict[str, Any]:
    conn = connect()
    try:
        control = dict(conn.execute("SELECT * FROM control WHERE singleton=1").fetchone())
        batches = [dict(row) for row in conn.execute("SELECT * FROM batches ORDER BY created_at,id").fetchall()]
        items = [dict(row) for row in conn.execute("SELECT * FROM items ORDER BY position,created_at").fetchall()]
    finally:
        conn.close()
    by_batch: dict[str, list[dict[str, Any]]] = {}
    for item in items:
        if not include_terminal and item["status"] in _TERMINAL:
            continue
        by_batch.setdefault(item["batch_id"], []).append(public_item(item))
    public_batches = [
        {
            "id": batch["id"],
            "name": batch["name"],
            "options": json.loads(batch["options"]),
            "created_at": batch["created_at"],
            "items": by_batch.get(batch["id"], []),
        }
        for batch in batches
        if by_batch.get(batch["id"])
    ]
    return {
        "desired_state": control["desired_state"],
        "last_error": control["last_error"],
        "updated_at": control["updated_at"],
        "coordinator": "running" if _coordinator_alive() else "unavailable",
        "batches": public_batches,
        "counts": {
            status: sum(1 for item in items if item["status"] == status)
            for status in (
                "needs_source",
                "missing_source",
                "uploading",
                "ready",
                "importing",
                "processing",
                "completed",
                "partial",
                "failed",
                "blocked",
                "unknown",
                "cancelled",
            )
        },
    }


def create_batch(
    *,
    batch_key: str,
    name: str,
    options: dict[str, Any],
    features: dict[str, Any] | None = None,
    items: Iterable[dict[str, Any]],
    start_immediately: bool = False,
) -> dict[str, Any]:
    """Persist all item metadata before any source upload begins.

    Repeating the same ``batch_key`` with the same payload returns the existing
    batch. A changed payload is a conflict rather than an implicit append.
    """
    if not isinstance(batch_key, str) or not batch_key or len(batch_key) > 128:
        raise QueueInvalid("batch_key is invalid")
    if not name or len(name) > 200:
        raise QueueInvalid("batch name is invalid")
    rows: list[dict[str, Any]] = []
    for index, raw in enumerate(items):
        item_id = raw.get("id")
        client_name = str(raw.get("name") or "").strip()
        extension = str(raw.get("extension") or "").lower()
        window = raw.get("source_window") or "review"
        duration = raw.get("duration")
        expected_size = raw.get("size")
        if not isinstance(item_id, str) or not _ITEM_ID_PATTERN.fullmatch(item_id):
            raise QueueInvalid("item id is invalid")
        if not client_name or len(client_name) > 255 or extension not in _VIDEO_EXTENSIONS:
            raise QueueInvalid("item file metadata is invalid")
        if window not in {"review", "first", "full"}:
            raise QueueInvalid("item source window is invalid")
        if duration is not None and (not isinstance(duration, (int, float)) or duration < 0):
            raise QueueInvalid("item duration is invalid")
        if expected_size is not None and (not isinstance(expected_size, int) or expected_size <= 0):
            raise QueueInvalid("item size is invalid")
        rows.append(
            {
                "id": item_id,
                "position": index,
                "name": client_name,
                "extension": extension,
                "expected_size": expected_size,
                "duration": duration,
                "source_window": window,
            }
        )
    if not rows:
        raise QueueInvalid("batch is empty")
    features = features if isinstance(features, dict) else {}
    payload_hash = hashlib.sha256(
        _json({"name": name, "options": options, "features": features, "items": rows}).encode()
    ).hexdigest()
    batch_id = uuid.uuid4().hex
    now = _now()
    with _transaction() as conn:
        existing = conn.execute(
            "SELECT id,payload_hash FROM batches WHERE batch_key=?", (batch_key,)
        ).fetchone()
        if existing:
            if existing["payload_hash"] != payload_hash:
                raise QueueConflict("batch_key was already used with different data")
            batch_id = existing["id"]
        else:
            has_backlog = conn.execute(
                """
                SELECT 1 FROM items
                WHERE status NOT IN ('completed','partial','failed','cancelled')
                LIMIT 1
                """
            ).fetchone() is not None
            conn.execute(
                "INSERT INTO batches(id,batch_key,name,options,features,payload_hash,created_at) VALUES (?,?,?,?,?,?,?)",
                (batch_id, batch_key, name, _json(options), _json(features), payload_hash, now),
            )
            for row in rows:
                conn.execute(
                    """
                    INSERT INTO items(
                        id,batch_id,position,name,extension,expected_size,duration,source_window,
                        status,created_at,updated_at
                    ) VALUES (?,?,?,?,?,?,?,?,?,?,?)
                    """,
                    (
                        row["id"],
                        batch_id,
                        row["position"],
                        row["name"],
                        row["extension"],
                        row["expected_size"],
                        row["duration"],
                        row["source_window"],
                        "needs_source",
                        now,
                        now,
                    ),
                )
            if start_immediately and not has_backlog:
                from backend.services.studio import store

                conn.execute(
                    "UPDATE control SET desired_state='running',last_error='',last_instance=?,updated_at=? WHERE singleton=1",
                    (store.INSTANCE, now),
                )
    if start_immediately:
        wake()
    return get_batch(batch_id)


def get_batch(batch_id: str) -> dict[str, Any]:
    conn = connect()
    try:
        batch = conn.execute("SELECT * FROM batches WHERE id=?", (batch_id,)).fetchone()
        if batch is None:
            raise FileNotFoundError("queue batch not found")
        items = conn.execute(
            "SELECT * FROM items WHERE batch_id=? ORDER BY position,created_at", (batch_id,)
        ).fetchall()
    finally:
        conn.close()
    return {
        "id": batch["id"],
        "name": batch["name"],
        "options": json.loads(batch["options"]),
        "created_at": batch["created_at"],
        "items": [public_item(dict(row)) for row in items],
    }


def get_item(item_id: str) -> dict[str, Any]:
    conn = connect()
    try:
        row = conn.execute("SELECT * FROM items WHERE id=?", (item_id,)).fetchone()
    finally:
        conn.close()
    if row is None:
        raise FileNotFoundError("queue item not found")
    return dict(row)


def _batch_options(item: dict[str, Any]) -> dict[str, Any]:
    conn = connect()
    try:
        row = conn.execute("SELECT options FROM batches WHERE id=?", (item["batch_id"],)).fetchone()
    finally:
        conn.close()
    if row is None:
        raise QueueCorrupt("queue item lost its batch")
    return json.loads(row["options"])


def _batch_features(item: dict[str, Any]) -> dict[str, Any]:
    conn = connect()
    try:
        row = conn.execute("SELECT features FROM batches WHERE id=?", (item["batch_id"],)).fetchone()
    finally:
        conn.close()
    if row is None:
        raise QueueCorrupt("queue item lost its batch")
    value = json.loads(row["features"])
    return value if isinstance(value, dict) else {}


def _item_has_source(item: dict[str, Any]) -> bool:
    if item.get("source_rel"):
        return (item_directory(item["id"]) / item["source_rel"]).is_file()
    link = _read_item_source_link(item["id"])
    if not link:
        return False
    try:
        from backend.services.studio import source_resolver

        media = source_resolver.canonical_media_file(link.get("path", ""))
        current = source_resolver.fingerprint(media)
        return (
            current["size"] == link.get("size")
            and current["mtime_ns"] == link.get("mtime_ns")
        )
    except Exception:
        return False


def _item_source(item: dict[str, Any]) -> tuple[Path | None, Path | None, dict[str, Any] | None]:
    from backend.services.studio import source_resolver

    subtitle = item_directory(item["id"]) / item["subtitle_rel"] if item.get("subtitle_rel") else None
    if subtitle is not None and not subtitle.is_file():
        subtitle = None
    if item.get("source_rel"):
        _remove_owned_file(_item_source_link_path(item["id"]))
        source = item_directory(item["id"]) / item["source_rel"]
        if not source.is_file():
            raise _QueueSourceUnavailable("missing_source")
        return source, subtitle, None
    else:
        link = _read_item_source_link(item["id"])
        if not link:
            return None, subtitle, None
        try:
            source = source_resolver.canonical_media_file(link.get("path", ""))
            current = source_resolver.fingerprint(source)
        except source_resolver.SourceReferenceError as error:
            raise _QueueSourceUnavailable(source_resolver.LinkedSourceMissing.code) from error
        if current["size"] != link.get("size") or current["mtime_ns"] != link.get("mtime_ns"):
            raise _QueueSourceUnavailable("source_changed")
    return source, subtitle, link


def _sibling_subtitle(media: Path) -> Path | None:
    from backend.services.studio import source_resolver

    return source_resolver.sibling_subtitle(media)


def commit_source(
    item_id: str,
    temporary_video: Path,
    extension: str,
    size: int,
    sha256: str,
    subtitle_bytes: bytes | None = None,
    *,
    expected_batch_id: str | None = None,
) -> dict[str, Any]:
    with _item_lock(item_id):
        return _commit_source_locked(
            item_id,
            temporary_video,
            extension,
            size,
            sha256,
            subtitle_bytes,
            expected_batch_id=expected_batch_id,
        )


def _commit_source_locked(
    item_id: str,
    temporary_video: Path,
    extension: str,
    size: int,
    sha256: str,
    subtitle_bytes: bytes | None = None,
    *,
    expected_batch_id: str | None = None,
) -> dict[str, Any]:
    if size <= 0 or not temporary_video.is_file():
        raise QueueInvalid("uploaded video is empty")
    subtitle_bytes = _normalize_subtitle_bytes(subtitle_bytes)
    item = get_item(item_id)
    if item["status"] not in _UPLOADABLE:
        raise QueueConflict("queue item is no longer uploadable")
    expected_batch_id = expected_batch_id or item["batch_id"]
    if item["batch_id"] != expected_batch_id:
        raise QueueConflict("queue item belongs to a different batch")
    directory = item_directory(item_id)
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / f"source-{sha256[:16]}{extension}"
    subtitle_digest = hashlib.sha256(subtitle_bytes).hexdigest()[:16] if subtitle_bytes else ""
    subtitle_target = directory / f"subtitle-{subtitle_digest}.srt"
    subtitle_temp: Path | None = None
    old_source = old_subtitle = None
    created_target = created_subtitle = False
    try:
        if subtitle_bytes is not None:
            if not subtitle_bytes or len(subtitle_bytes) > 2 * 1024 * 1024:
                raise QueueInvalid("subtitle is empty or too large")
            subtitle_temp = directory / f".subtitle-{uuid.uuid4().hex}.part"
            subtitle_temp.write_bytes(subtitle_bytes)
            with subtitle_temp.open("rb+") as handle:
                os.fsync(handle.fileno())
        if target.exists():
            temporary_video.unlink(missing_ok=True)
        else:
            os.replace(temporary_video, target)
            created_target = True
        if subtitle_temp is not None:
            if subtitle_target.exists():
                subtitle_temp.unlink(missing_ok=True)
            else:
                os.replace(subtitle_temp, subtitle_target)
                created_subtitle = True
        try:
            now = _now()
            with _transaction() as conn:
                current = conn.execute("SELECT * FROM items WHERE id=?", (item_id,)).fetchone()
                if (
                    current is None
                    or current["batch_id"] != expected_batch_id
                    or current["status"] not in _UPLOADABLE
                ):
                    raise QueueConflict("queue item changed during upload")
                old_source, old_subtitle = current["source_rel"], current["subtitle_rel"]
                updated = conn.execute(
                    """
                    UPDATE items SET status='ready',issue='',source_rel=?,subtitle_rel=?,
                        source_size=?,source_sha256=?,retry_requested=CASE
                            WHEN project_id IS NULL THEN retry_requested ELSE 1 END,
                        updated_at=?
                    WHERE id=? AND batch_id=? AND status IN ('needs_source','missing_source','blocked','failed')
                    """,
                    (
                        target.name,
                        subtitle_target.name if subtitle_temp is not None else None,
                        size,
                        sha256,
                        now,
                        item_id,
                        expected_batch_id,
                    ),
                ).rowcount
                if updated != 1:
                    raise QueueConflict("queue item changed during upload")
        except BaseException:
            if created_target:
                target.unlink(missing_ok=True)
            if created_subtitle:
                subtitle_target.unlink(missing_ok=True)
            raise
    except BaseException:
        temporary_video.unlink(missing_ok=True)
        if subtitle_temp is not None:
            subtitle_temp.unlink(missing_ok=True)
        raise
    if old_source and old_source != target.name:
        _remove_owned_file(directory / old_source)
    if old_subtitle and old_subtitle != subtitle_target.name:
        _remove_owned_file(directory / old_subtitle)
    _remove_owned_file(_item_source_link_path(item_id))
    wake()
    return get_item(item_id)


def commit_subtitle(
    item_id: str,
    subtitle_bytes: bytes,
    *,
    expected_batch_id: str | None = None,
    origin: str = "attached",
) -> dict[str, Any]:
    with _item_lock(item_id):
        return _commit_subtitle_locked(
            item_id,
            subtitle_bytes,
            expected_batch_id=expected_batch_id,
            origin=origin,
        )


def _commit_subtitle_locked(
    item_id: str,
    subtitle_bytes: bytes,
    *,
    expected_batch_id: str | None = None,
    origin: str = "attached",
) -> dict[str, Any]:
    subtitle_bytes = _normalize_subtitle_bytes(subtitle_bytes)
    assert subtitle_bytes is not None
    item = get_item(item_id)
    expected_batch_id = expected_batch_id or item["batch_id"]
    if item["batch_id"] != expected_batch_id:
        raise QueueConflict("queue item belongs to a different batch")
    if item["status"] not in _EDITABLE:
        raise QueueConflict("queue item is not editable")
    if not _item_has_source(item):
        raise QueueConflict("upload the video before its subtitle")
    if not subtitle_bytes or len(subtitle_bytes) > 2 * 1024 * 1024:
        raise QueueInvalid("subtitle is empty or too large")
    directory = item_directory(item_id)
    digest = hashlib.sha256(subtitle_bytes).hexdigest()[:16]
    temp = directory / f".subtitle-{uuid.uuid4().hex}.part"
    target = directory / f"subtitle-{digest}.srt"
    created = False
    old_subtitle = None
    try:
        temp.write_bytes(subtitle_bytes)
        with temp.open("rb+") as handle:
            os.fsync(handle.fileno())
        if target.exists():
            temp.unlink(missing_ok=True)
        else:
            os.replace(temp, target)
            created = True
        try:
            with _transaction() as conn:
                current = conn.execute("SELECT * FROM items WHERE id=?", (item_id,)).fetchone()
                if (
                    current is None
                    or current["batch_id"] != expected_batch_id
                    or current["status"] not in _EDITABLE
                    or not (current["source_rel"] or _read_item_source_link(item_id))
                ):
                    raise QueueConflict("queue item changed during subtitle upload")
                old_subtitle = current["subtitle_rel"]
                updated = conn.execute(
                    """
                    UPDATE items SET subtitle_rel=?,issue='',
                        status=CASE WHEN status='uploading' THEN 'ready' ELSE status END,
                        retry_requested=CASE
                        WHEN project_id IS NULL THEN retry_requested ELSE 1 END,
                        updated_at=? WHERE id=? AND batch_id=?
                            AND status IN ('needs_source','missing_source','uploading','ready','blocked','failed')
                    """,
                    (target.name, _now(), item_id, expected_batch_id),
                ).rowcount
                if updated != 1:
                    raise QueueConflict("queue item changed during subtitle upload")
        except BaseException:
            if created:
                target.unlink(missing_ok=True)
            raise
    finally:
        temp.unlink(missing_ok=True)
    if old_subtitle and old_subtitle != target.name:
        _remove_owned_file(directory / old_subtitle)
    link = _read_item_source_link(item_id)
    if link is not None:
        link["subtitle_origin"] = origin
        try:
            _atomic_json(_item_source_link_path(item_id), link)
        except OSError:
            logger.warning("Could not update subtitle origin on the linked queue source")
    wake()
    return get_item(item_id)


def link_source(
    item_id: str,
    video_path: str | Path,
    subtitle_bytes: bytes | None = None,
    *,
    subtitle_origin: str = "attached_sibling",
    expected_batch_id: str | None = None,
    defer_ready: bool = False,
) -> dict[str, Any]:
    with _item_lock(item_id):
        return _link_source_locked(
            item_id,
            video_path,
            subtitle_bytes,
            subtitle_origin=subtitle_origin,
            expected_batch_id=expected_batch_id,
            defer_ready=defer_ready,
        )


def _link_source_locked(
    item_id: str,
    video_path: str | Path,
    subtitle_bytes: bytes | None = None,
    *,
    subtitle_origin: str = "attached_sibling",
    expected_batch_id: str | None = None,
    defer_ready: bool = False,
) -> dict[str, Any]:
    """Attach a desktop-local source in place; never copy the video into queue storage."""
    from backend.services.studio import source_resolver

    item = get_item(item_id)
    expected_batch_id = expected_batch_id or item["batch_id"]
    if item["batch_id"] != expected_batch_id:
        raise QueueConflict("queue item belongs to a different batch")
    if item["status"] not in _UPLOADABLE:
        raise QueueConflict("queue item is no longer editable")
    try:
        media = source_resolver.canonical_media_file(video_path)
    except source_resolver.SourceReferenceError as error:
        raise QueueInvalid(error.code) from error
    if subtitle_bytes is None:
        sibling = _sibling_subtitle(media)
        if sibling is not None:
            try:
                subtitle_bytes = _read_subtitle_file(sibling)
            except source_resolver.SourceReferenceError:
                subtitle_bytes = None
    if subtitle_bytes is not None and (not subtitle_bytes or len(subtitle_bytes) > 2 * 1024 * 1024):
        raise QueueInvalid("subtitle is empty or too large")
    subtitle_bytes = _normalize_subtitle_bytes(subtitle_bytes)
    directory = item_directory(item_id)
    directory.mkdir(parents=True, exist_ok=True)
    old_source = old_subtitle = None
    subtitle_target = None
    created_subtitle = False
    if subtitle_bytes is not None:
        digest = hashlib.sha256(subtitle_bytes).hexdigest()[:16]
        subtitle_target = directory / f"subtitle-{digest}.srt"
        if not subtitle_target.exists():
            temporary = directory / f".subtitle-{uuid.uuid4().hex}.part"
            try:
                temporary.write_bytes(subtitle_bytes)
                with temporary.open("rb+") as handle:
                    os.fsync(handle.fileno())
                os.replace(temporary, subtitle_target)
                created_subtitle = True
            finally:
                temporary.unlink(missing_ok=True)
    current = source_resolver.fingerprint(media)
    payload = {
        "schema_version": _SOURCE_LINK_SCHEMA,
        "path": str(media),
        "kind": "linked",
        "subtitle_origin": subtitle_origin if subtitle_target is not None else "",
        **{key: value for key, value in current.items() if key in {"size", "mtime_ns", "name"}},
    }
    link_path = _item_source_link_path(item_id)
    previous_link = link_path.read_bytes() if link_path.is_file() else None
    try:
        _atomic_json(link_path, payload)
        with _transaction() as conn:
            current = conn.execute("SELECT * FROM items WHERE id=?", (item_id,)).fetchone()
            if (
                current is None
                or current["batch_id"] != expected_batch_id
                or current["status"] not in _UPLOADABLE
            ):
                raise QueueConflict("queue item changed while linking the source")
            old_source, old_subtitle = current["source_rel"], current["subtitle_rel"]
            updated = conn.execute(
                """
                UPDATE items SET status=?,issue='',source_rel=NULL,subtitle_rel=?,
                    source_size=?,source_sha256=NULL,retry_requested=CASE
                        WHEN project_id IS NULL THEN retry_requested ELSE 1 END,updated_at=?
                WHERE id=? AND batch_id=?
                    AND status IN ('needs_source','missing_source','blocked','failed')
                """,
                (
                    "uploading" if defer_ready else "ready",
                    subtitle_target.name if subtitle_target is not None else None,
                    int(payload["size"]),
                    _now(),
                    item_id,
                    expected_batch_id,
                ),
            ).rowcount
            if updated != 1:
                raise QueueConflict("queue item changed while linking the source")
    except BaseException:
        if previous_link is None:
            link_path.unlink(missing_ok=True)
        else:
            temporary = link_path.with_name(f".{link_path.name}.{uuid.uuid4().hex}.restore")
            try:
                temporary.write_bytes(previous_link)
                os.replace(temporary, link_path)
            finally:
                temporary.unlink(missing_ok=True)
        if created_subtitle and subtitle_target is not None:
            subtitle_target.unlink(missing_ok=True)
        raise
    if old_source:
        _remove_owned_file(directory / old_source)
    if old_subtitle and old_subtitle != (subtitle_target.name if subtitle_target else None):
        _remove_owned_file(directory / old_subtitle)
    wake()
    return get_item(item_id)


def patch_item(item_id: str, *, source_window: str | None = None, name: str | None = None) -> dict[str, Any]:
    item = get_item(item_id)
    if item["status"] not in _EDITABLE:
        raise QueueConflict("queue item is not editable")
    updates: list[str] = []
    values: list[Any] = []
    if source_window is not None:
        if source_window not in {"review", "first", "full"}:
            raise QueueInvalid("invalid source window")
        updates.append("source_window=?")
        values.append(source_window)
    if name is not None:
        safe_name = name.strip()
        if not safe_name or len(safe_name) > 255:
            raise QueueInvalid("invalid item name")
        updates.append("name=?")
        values.append(safe_name)
    if not updates:
        return item
    updates.append("updated_at=?")
    values.append(_now())
    values.append(item_id)
    with _transaction() as conn:
        updated = conn.execute(
            f"UPDATE items SET {','.join(updates)} "
            "WHERE id=? AND status IN ('needs_source','missing_source','uploading','ready','blocked','failed')",
            values,
        ).rowcount
        if updated != 1:
            raise QueueConflict("queue item changed during the edit")
    wake()
    return get_item(item_id)


def ensure_coordinator() -> None:
    """Restore the queue worker before any API path requests dispatch."""
    if _coordinator_alive():
        return
    try:
        # Runtime recovery must not unlink an upload that an API request is
        # currently writing. Full temporary-file cleanup stays at process startup.
        reconcile_startup(cleanup_uploads=False)
        start_background()
    except QueueError:
        raise
    except Exception as error:
        raise QueueUnavailable("批量队列调度器无法启动；队列文件已保留") from error
    if not _coordinator_alive():
        raise QueueUnavailable("批量队列调度器无法启动；队列文件已保留")


def control(action: str, reason: str = "", *, ensure_worker: bool = False) -> dict[str, Any]:
    if action not in {"start", "pause", "recover"}:
        raise QueueInvalid("invalid queue action")
    if action == "recover":
        ensure_coordinator()
        return read_queue()
    if action == "start" and ensure_worker:
        ensure_coordinator()
    desired = "running" if action == "start" else "paused"
    from backend.services.studio import store

    with _transaction() as conn:
        conn.execute(
            "UPDATE control SET desired_state=?,last_error=?,last_instance=?,updated_at=? WHERE singleton=1",
            (desired, reason[:500], store.INSTANCE if desired == "running" else None, _now()),
        )
    if desired == "running":
        wake()
    return read_queue()


def _set_paused(reason: str) -> None:
    with _transaction() as conn:
        conn.execute(
            "UPDATE control SET desired_state='paused',last_error=?,updated_at=? WHERE singleton=1",
            (reason[:500], _now()),
        )


def _mark_item_and_pause(item_id: str, status: str, issue: str, reason: str) -> None:
    """Commit an item attention state and the queue pause as one transition."""
    with _transaction() as conn:
        conn.execute(
            """
            UPDATE items SET status=?,issue=?,claim_instance=NULL,updated_at=?
            WHERE id=?
            """,
            (status, issue[:1000], _now(), item_id),
        )
        conn.execute(
            "UPDATE control SET desired_state='paused',last_error=?,updated_at=? WHERE singleton=1",
            (reason[:500], _now()),
        )


def _update_item(item_id: str, **changes: Any) -> None:
    allowed = {
        "status",
        "issue",
        "project_id",
        "claim_instance",
        "recoveries",
        "retry_requested",
    }
    unknown = set(changes) - allowed
    if unknown:
        raise ValueError(f"unsupported queue item fields: {sorted(unknown)}")
    if not changes:
        return
    changes["updated_at"] = _now()
    assignments = ",".join(f"{key}=?" for key in changes)
    values = [*changes.values(), item_id]
    with _transaction() as conn:
        conn.execute(f"UPDATE items SET {assignments} WHERE id=?", values)


def _claim_next() -> dict[str, Any] | None:
    conn = connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        state = conn.execute("SELECT desired_state FROM control WHERE singleton=1").fetchone()[0]
        if state != "running":
            conn.rollback()
            return None
        row = conn.execute(
            """
            SELECT i.* FROM items i
            JOIN batches b ON b.id=i.batch_id
            WHERE i.status='ready'
              AND NOT EXISTS (
                  SELECT 1 FROM items active
                  WHERE active.status IN ('importing','processing','unknown')
              )
            ORDER BY b.created_at,i.position
            LIMIT 1
            """
        ).fetchone()
        if row is None:
            conn.rollback()
            return None
        now = _now()
        from backend.services.studio import store

        updated = conn.execute(
            """
            UPDATE items SET status='importing',issue='',claim_instance=?,updated_at=?
            WHERE id=? AND status='ready'
            """,
            (store.INSTANCE, now, row["id"]),
        ).rowcount
        if updated != 1:
            conn.rollback()
            return None
        conn.commit()
        claimed = dict(row)
        claimed.update(status="importing", claim_instance=store.INSTANCE, updated_at=now)
        return claimed
    finally:
        conn.close()


def _project_id(item_id: str) -> str:
    from backend.services.studio.import_receipts import operation_project_id

    return operation_project_id(f"studio-import-queue:{item_id}")


def _project_exists(project_id: str) -> bool:
    from backend.core.database import SessionLocal
    from backend.models.project import Project

    with SessionLocal() as db:
        return db.get(Project, project_id) is not None


def _raw_video(project_id: str) -> Path | None:
    from backend.services.studio import source_resolver

    try:
        return source_resolver.resolve_source(project_id)
    except (FileNotFoundError, ValueError, source_resolver.SourceReferenceError):
        return None


def _preferences(item: dict[str, Any]):
    from backend.services.studio.models import ImportOptions

    options = _batch_options(item)
    options = {**options, "auto_start": True, "source_window": None}
    window = item["source_window"]
    duration = item["duration"]
    if window == "review" and duration is not None and duration <= 1800:
        window = "full"
    if window == "review" and (duration is None or duration > 1800):
        raise QueueInvalid("source window must be chosen for a long or unknown video")
    if window == "first":
        options["source_window"] = {"start": 0, "end": 1800}
    return ImportOptions.model_validate(options)


def _file_sha256(path: Path | None) -> str:
    if path is None or not path.is_file():
        return ""
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _source_key(path: Path) -> str:
    return hashlib.sha256(str(path.resolve(strict=False)).encode("utf-8")).hexdigest()


def _data_relative_path(path: Path | None) -> str:
    if path is None:
        return ""
    try:
        return str(Path(path).resolve(strict=False).relative_to(get_data_directory().resolve(strict=False)))
    except ValueError:
        return ""


def _transition_paths(project_id: str):
    from backend.services.studio import source_resolver

    return (
        source_resolver.source_transition_path(project_id),
        source_resolver.source_transition_backup_dir(project_id),
    )


def _read_transition(project_id: str) -> dict[str, Any] | None:
    marker, _backup = _transition_paths(project_id)
    if not marker.is_file():
        return None
    try:
        value = json.loads(marker.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"phase": "invalid"}
    return value if isinstance(value, dict) else {"phase": "invalid"}


def _transition_matches_committed(project_id: str, record: dict[str, Any]) -> bool:
    from backend.core.database import SessionLocal
    from backend.models.project import Project
    from backend.services.studio import source_resolver, store

    with SessionLocal() as db:
        project = db.get(Project, project_id)
        if project is None:
            return False
        expected_kind = str(record.get("new_source_kind") or "")
        config = dict(project.processing_config or {})
        metadata = dict(project.project_metadata or {})
        if config.get("source_kind") != expected_kind or metadata.get("source_kind") != expected_kind:
            return False
        if expected_kind == "linked":
            try:
                link = source_resolver.read_source_link(project_id)
                current_source = source_resolver.canonical_media_file(link["path"]) if link else None
            except (OSError, ValueError, KeyError, source_resolver.SourceReferenceError):
                current_source = None
        else:
            current_source = Path(project.video_path) if project.video_path else None
        if current_source is None or _source_key(current_source) != record.get("new_source_key"):
            return False
        subtitle = store.directory(project_id) / "raw" / "input.srt"
        return _file_sha256(subtitle) == str(record.get("new_subtitle_sha256") or "")


def _finish_transition(project_id: str) -> None:
    marker, backup = _transition_paths(project_id)
    if backup.exists():
        shutil.rmtree(backup)
    marker.unlink(missing_ok=True)


def _restore_transition_file(target: Path, backup: Path, existed: bool) -> None:
    if existed:
        if not backup.is_file():
            raise OSError(f"missing source transition backup for {target.name}")
        os.replace(backup, target)
    else:
        target.unlink(missing_ok=True)


def _rollback_transition(project_id: str, record: dict[str, Any]) -> None:
    from backend.services.studio import source_resolver, store

    marker, backup = _transition_paths(project_id)
    raw = store.directory(project_id) / "raw"
    metadata = store.directory(project_id) / "metadata"
    _restore_transition_file(
        source_resolver.source_link_path(project_id),
        backup / "source-link.json",
        bool(record.get("old_link_exists")),
    )
    _restore_transition_file(
        raw / "input.srt",
        backup / "input.srt",
        bool(record.get("old_subtitle_exists")),
    )
    _restore_transition_file(
        metadata / "pipeline_stamp.json",
        backup / "pipeline_stamp.json",
        bool(record.get("old_stamp_exists")),
    )
    managed_target = raw / str(record.get("managed_target_name") or "")
    source_rel = str(record.get("source_rel_to_data") or "")
    if source_rel:
        source_path = get_data_directory() / source_rel
        try:
            source_path.resolve(strict=False).relative_to(get_data_directory().resolve(strict=False))
        except ValueError:
            raise OSError("invalid source transition restore path")
        if not source_path.exists() and managed_target.is_file():
            source_path.parent.mkdir(parents=True, exist_ok=True)
            os.replace(managed_target, source_path)
    if record.get("old_managed_exists"):
        managed_backup = backup / "managed-target"
        if managed_backup.is_file():
            managed_target.unlink(missing_ok=True)
            os.replace(managed_backup, managed_target)
        elif not managed_target.is_file():
            raise OSError("missing managed source transition backup")
    elif record.get("managed_target_name"):
        managed_target.unlink(missing_ok=True)
    _finish_transition(project_id)


def _cleanup_committed_transition(project_id: str, record: dict[str, Any]) -> None:
    from backend.core.database import SessionLocal
    from backend.models.project import Project
    from backend.services.studio import pipeline_resume, store

    with SessionLocal() as db:
        project = db.get(Project, project_id)
        if project is None:
            return
        raw = store.directory(project_id) / "raw"
        if str(record.get("new_source_kind") or "") == "linked":
            for candidate in raw.glob("input.*"):
                if candidate.suffix.lower() in _VIDEO_EXTENSIONS:
                    candidate.unlink(missing_ok=True)
        else:
            target = Path(project.video_path) if project.video_path else None
            for candidate in raw.glob("input.*"):
                if candidate != target and candidate.suffix.lower() in _VIDEO_EXTENSIONS:
                    candidate.unlink(missing_ok=True)
        pipeline_resume.clear_pipeline_cache(store.directory(project_id) / "metadata", raw_dir=raw)


def _recover_source_transition(project_id: str) -> None:
    record = _read_transition(project_id)
    if record is None:
        return
    if record.get("phase") == "invalid":
        raise OSError("source transition metadata is invalid")
    if record.get("phase") == "db_committed" or _transition_matches_committed(project_id, record):
        _cleanup_committed_transition(project_id, record)
        _finish_transition(project_id)
        return
    _rollback_transition(project_id, record)


def _begin_source_transition(
    project_id: str,
    *,
    target: Path,
    subtitle_bytes: bytes | None,
    source_kind: str,
    managed_target: Path | None = None,
    source_for_rollback: Path | None = None,
) -> None:
    """Back up the old pair and publish a private, path-free intent record."""
    from backend.services.studio import source_resolver, store

    _recover_source_transition(project_id)
    marker, backup = _transition_paths(project_id)
    if backup.exists() and not marker.exists():
        shutil.rmtree(backup)
    backup.mkdir(parents=True, exist_ok=True)
    raw = store.directory(project_id) / "raw"
    metadata = store.directory(project_id) / "metadata"
    old_link = source_resolver.source_link_path(project_id)
    old_subtitle = raw / "input.srt"
    old_stamp = metadata / "pipeline_stamp.json"
    backup_files = (
        ("source-link.json", old_link),
        ("input.srt", old_subtitle),
        ("pipeline_stamp.json", old_stamp),
    )
    for name, source in backup_files:
        if source.is_file():
            try:
                source_resolver.atomic_write_bytes(backup / name, source.read_bytes())
            except OSError:
                shutil.rmtree(backup, ignore_errors=True)
                raise
    record = {
        "schema_version": 1,
        "phase": "prepared",
        "old_link_exists": old_link.is_file(),
        "old_subtitle_exists": old_subtitle.is_file(),
        "old_stamp_exists": old_stamp.is_file(),
        "new_source_key": _source_key(target),
        "new_subtitle_sha256": hashlib.sha256(subtitle_bytes).hexdigest() if subtitle_bytes is not None else "",
        "new_source_kind": source_kind,
        "managed_target_name": managed_target.name if managed_target is not None else "",
        "old_managed_exists": bool(managed_target and managed_target.is_file()),
        "source_rel_to_data": _data_relative_path(source_for_rollback),
    }
    try:
        source_resolver.atomic_write_json(marker, record)
    except BaseException:
        shutil.rmtree(backup, ignore_errors=True)
        raise
    if managed_target is not None and managed_target.is_file():
        try:
            os.replace(managed_target, backup / "managed-target")
        except BaseException:
            _rollback_transition(project_id, record)
            raise


def _mark_transition_committed(project_id: str) -> None:
    from backend.services.studio import source_resolver

    record = _read_transition(project_id)
    if record is None:
        return
    record["phase"] = "db_committed"
    source_resolver.atomic_write_json(source_resolver.source_transition_path(project_id), record)


def _project_source_busy(project_id: str, project=None) -> bool:
    from backend.services.studio import store

    if project is not None and str(getattr(project.status, "value", project.status)).lower() == "processing":
        return True
    try:
        from backend.pipeline.runner import pipeline_is_active

        if pipeline_is_active(project_id):
            return True
    except ImportError:
        pass
    try:
        state = store.read(project_id)
    except (FileNotFoundError, ValueError, store.ConflictError):
        return False
    analysis = state.get("analysis") if isinstance(state.get("analysis"), dict) else {}
    generation = state.get("generation") if isinstance(state.get("generation"), dict) else {}
    active = {"queued", "running", "screening", "production", "rendering", "processing"}
    return str(analysis.get("status") or "").lower() in active or str(generation.get("status") or "").lower() in active


def _ensure_project(item: dict[str, Any], prefs) -> tuple[str, Path]:
    from backend.services.studio import store

    project_id = _project_id(item["id"])
    with store.project_lock(project_id):
        with _item_lock(item["id"]):
            return _ensure_project_locked(item, prefs)


def _ensure_project_locked(item: dict[str, Any], prefs) -> tuple[str, Path]:
    from backend.core.database import SessionLocal
    from backend.models.project import Project
    from backend.services.project_service import ProjectService
    from backend.services.studio import pipeline_resume, source_resolver, store
    from backend.services.studio.models import import_project_data

    project_id = _project_id(item["id"])
    _recover_source_transition(project_id)
    source, subtitle, link = _item_source(item)
    if source is None:
        try:
            project_link = source_resolver.read_source_link(project_id)
        except source_resolver.SourceReferenceError as error:
            raise _QueueSourceUnavailable("source_unavailable") from error
        if project_link is not None:
            raise _QueueSourceUnavailable("source_unavailable")
        source = _raw_video(project_id)
    if source is None:
        raise _QueueSourceUnavailable("missing_source")
    linked = bool(link)
    if linked:
        source = source_resolver.canonical_media_file(source)
        current = source_resolver.fingerprint(source)
        if (
            current["size"] != link.get("size")
            or current["mtime_ns"] != link.get("mtime_ns")
        ):
            raise _QueueSourceUnavailable("source_changed")
    elif not source.is_file():
        raise _QueueSourceUnavailable("missing_source")

    source_changed = False
    subtitle_changed = bool(subtitle is not None)
    with SessionLocal() as db:
        project = db.get(Project, project_id)
        existing_project = project is not None
        if project is None:
            if store.directory(project_id).exists():
                raise QueueConflict("queue project directory exists without a durable ownership record")
            data = import_project_data(Path(item["name"]).stem[:200] or "智能剪辑", prefs)
            data.settings["batch_import_queue"] = {
                "item_id": item["id"],
                "batch_id": item["batch_id"],
            }
            project = ProjectService(db).create_project(data, project_id=project_id)
        else:
            ownership = (project.processing_config or {}).get("batch_import_queue")
            if (
                not isinstance(ownership, dict)
                or ownership.get("item_id") != item["id"]
                or ownership.get("batch_id") != item["batch_id"]
            ):
                raise QueueConflict("queue project identity belongs to a different operation")
        if existing_project and _project_source_busy(project_id, project):
            raise QueueConflict("queue item is no longer editable while the project is running")

        raw = store.directory(project_id) / "raw"
        raw.mkdir(parents=True, exist_ok=True)
        previous_source = Path(project.video_path) if project.video_path else None
        target = source if linked else raw / f"input{item['extension']}"
        if linked:
            try:
                target.resolve(strict=False).relative_to(raw.resolve(strict=False))
            except ValueError:
                pass
            else:
                raise _QueueSourceUnavailable("source_inside_project")
        link_subtitle_origin = (link or {}).get("subtitle_origin") or None
        subtitle_origin = link_subtitle_origin or "attached"
        project_subtitle = raw / "input.srt"
        if linked:
            previous_link_invalid = False
            try:
                previous_link = source_resolver.read_source_link(project_id)
            except source_resolver.SourceReferenceError:
                previous_link = None
                previous_link_invalid = True
            source_changed = bool(
                previous_link is None
                or previous_link.get("path") != link.get("path")
                or previous_link.get("size") != link.get("size")
                or previous_link.get("mtime_ns") != link.get("mtime_ns")
            )
        else:
            previous_link_invalid = False
            source_changed = source.resolve() != target.resolve()

        desired_subtitle: bytes | None = None
        if subtitle is not None:
            try:
                from backend.services.studio.subtitle_codec import read_subtitle

                desired_subtitle = read_subtitle(subtitle).canonical_bytes
            except ValueError as error:
                raise QueueInvalid("subtitle_invalid") from error
        elif not source_changed and project_subtitle.is_file():
            try:
                from backend.services.studio.subtitle_codec import read_subtitle

                desired_subtitle = read_subtitle(project_subtitle).canonical_bytes
            except ValueError as error:
                raise QueueInvalid("subtitle_invalid") from error

        source_kind = "linked" if linked else "managed"
        _begin_source_transition(
            project_id,
            target=target,
            subtitle_bytes=desired_subtitle,
            source_kind=source_kind,
            managed_target=target if not linked and source_changed else None,
            source_for_rollback=source if not linked and source_changed else None,
        )
        try:
            if linked:
                if source_changed and previous_link_invalid:
                    source_resolver.clear_source_link(project_id)
                project_link = source_resolver.write_source_link(
                    project_id,
                    source,
                    subtitle_origin=link_subtitle_origin,
                    expected_fingerprint=link,
                )
                subtitle_origin = project_link.get("subtitle_origin") or subtitle_origin
            else:
                if source.resolve() != target.resolve():
                    try:
                        os.replace(source, target)
                    except OSError:
                        shutil.move(str(source), str(target))
                source_resolver.clear_source_link(project_id)

            if not target.is_file():
                raise _QueueSourceUnavailable("missing_source")
            if desired_subtitle is not None:
                source_resolver.atomic_write_bytes(project_subtitle, desired_subtitle)
            elif source_changed:
                project_subtitle.unlink(missing_ok=True)

            project.video_path = str(target)
            config = dict(project.processing_config or {})
            config["source_kind"] = source_kind
            project.processing_config = config
            metadata = dict(project.project_metadata or {})
            metadata["source_kind"] = source_kind
            project.project_metadata = metadata
            if project_subtitle.is_file():
                pipeline_resume.record_srt_origin(
                    store.directory(project_id) / "metadata",
                    subtitle_origin,
                    video=target,
                )
            db.commit()
        except BaseException:
            db.rollback()
            try:
                _rollback_transition(project_id, _read_transition(project_id) or {})
            except OSError:
                logger.exception("Could not roll back interrupted source transition")
            raise

        try:
            _mark_transition_committed(project_id)
        except OSError:
            logger.warning("Could not mark source transition committed")
        try:
            if linked:
                for candidate in raw.glob("input.*"):
                    if candidate.suffix.lower() in _VIDEO_EXTENSIONS:
                        candidate.unlink(missing_ok=True)
                if previous_source is not None and previous_source != target:
                    try:
                        previous_source.relative_to(raw)
                    except ValueError:
                        pass
                    else:
                        previous_source.unlink(missing_ok=True)
            else:
                for candidate in raw.glob("input.*"):
                    if candidate != target and candidate.suffix.lower() in _VIDEO_EXTENSIONS:
                        candidate.unlink(missing_ok=True)
            if source_changed:
                pipeline_resume.clear_pipeline_cache(
                    store.directory(project_id) / "metadata",
                    raw_dir=raw,
                )
            _finish_transition(project_id)
        except OSError:
            logger.warning("Source switch committed; deferred cleanup remains pending")

    if not linked:
        try:
            with _transaction() as conn:
                conn.execute(
                    """
                    UPDATE items SET source_rel=NULL,
                        subtitle_rel=CASE WHEN ? THEN NULL ELSE subtitle_rel END,
                        updated_at=? WHERE id=?
                    """,
                    (subtitle_changed or source_changed, _now(), item["id"]),
                )
        except Exception:  # noqa: BLE001 - project custody is already durable
            logger.warning("Could not clear queue custody after project handoff")
    return project_id, target


def _generation_state(project_id: str) -> tuple[str, dict[str, Any], dict[str, Any]] | None:
    from backend.services.studio import store

    try:
        state = store.read(project_id)
    except (FileNotFoundError, ValueError):
        return None
    generation = state.get("generation") if isinstance(state.get("generation"), dict) else {}
    analysis = state.get("analysis") if isinstance(state.get("analysis"), dict) else {}
    status = generation.get("status") or analysis.get("status") or ""
    return str(status), generation, analysis


def _dispatch(
    item: dict[str, Any],
    prefs,
    project_id: str,
    features: dict[str, Any] | None,
    *,
    retry: bool = False,
) -> str | None:
    from backend.services.studio import jobs

    if retry:
        return jobs.inspect_project(
            project_id,
            prefs,
            url=None,
            browser=None,
            retry={
                "key": f"batch-queue-{item['id']}-{int(time.time())}",
                "fresh": False,
                "scope": "project",
            },
            features=features,
        )
    return jobs.inspect_project(project_id, prefs, url=None, browser=None, features=features)


def _wait_for_project(
    item: dict[str, Any],
    prefs,
    project_id: str,
    features: dict[str, Any] | None,
) -> tuple[str, str]:
    """Run one project and return its terminal queue status plus user issue."""
    from backend.services.studio import store

    state = _generation_state(project_id)
    status = state[0] if state else ""
    generation = state[1] if state else {}
    retry_sent = False
    retry_requested = bool(item.get("retry_requested"))
    if status in _PROJECT_TERMINAL:
        if (
            status == "failed"
            and generation.get("error_code") == store.RESTART_CODE
            and generation.get("restart_reason") == "crash"
            and int(item.get("recoveries") or 0) < 1
        ):
            _update_item(item["id"], status="importing", recoveries=1)
            _dispatch(item, prefs, project_id, features, retry=True)
            retry_sent = True
        elif status in {"failed", "partial"} and retry_requested:
            _update_item(item["id"], retry_requested=0)
            _dispatch(item, prefs, project_id, features, retry=True)
            retry_sent = True
        else:
            return status, str(generation.get("error") or "")
    elif status in {"", "queued"}:
        _dispatch(item, prefs, project_id, features, retry=bool(item.get("project_id")))
        retry_sent = True

    while True:
        if _STOP.is_set():
            raise _QueueStopped()
        current = _generation_state(project_id)
        if current and current[0]:
            current_status, current_generation, _analysis = current
            if current_status in _PROJECT_TERMINAL:
                if (
                    not retry_sent
                    and current_status == "failed"
                    and current_generation.get("error_code") == store.RESTART_CODE
                    and current_generation.get("restart_reason") == "crash"
                    and int(item.get("recoveries") or 0) < 1
                ):
                    _update_item(item["id"], status="importing", recoveries=1)
                    item["recoveries"] = 1
                    _dispatch(item, prefs, project_id, features, retry=True)
                    retry_sent = True
                    continue
                return current_status, str(current_generation.get("error") or "")
        elif not _project_exists(project_id):
            # The user deliberately deleted the project. Clear the lane rather
            # than treating an empty workspace as a transient read failure.
            return "cancelled", ""
        _WAKE.wait(2)
        _WAKE.clear()


def _run_claimed(item: dict[str, Any]) -> None:
    from backend.services.studio import preflight, readiness

    project_id = item.get("project_id") or _project_id(item["id"])
    try:
        prefs = _preferences(item)
        features = _batch_features(item)
    except QueueInvalid as error:
        _update_item(item["id"], status="blocked", issue=str(error))
        _set_paused("source_window_required")
        return
    try:
        readiness.ensure_analysis_usable()
    except _QueueStopped:
        return
    except Exception as error:  # noqa: BLE001 - shared configuration failure pauses the lane
        _mark_item_and_pause(item["id"], "blocked", str(error), "readiness_failed")
        return
    try:
        source, subtitle, link = _item_source(item)
        if source is None:
            if _raw_video(project_id) is None:
                raise _QueueSourceUnavailable("missing_source")
            source = _raw_video(project_id)
        if subtitle is None:
            from backend.services.studio import source_resolver

            if item.get("project_id") or _project_exists(project_id):
                project_link = None
                try:
                    project_link = source_resolver.read_source_link(project_id)
                except source_resolver.SourceReferenceError:
                    project_link = None
                same_link = bool(
                    link is not None
                    and project_link is not None
                    and project_link.get("path") == link.get("path")
                    and project_link.get("size") == link.get("size")
                    and project_link.get("mtime_ns") == link.get("mtime_ns")
                )
                if link is None or same_link:
                    subtitle = source_resolver.resolve_subtitle(project_id, source)
        preflight.check(preflight.ResolvedInputs(source, subtitle, entry='studio', goal=prefs.goal))
        project_id, _video = _ensure_project(item, prefs)
        _update_item(item["id"], status="processing", project_id=project_id, issue="")
        status, issue = _wait_for_project(item, prefs, project_id, features)
        _update_item(item["id"], status=status, issue=issue[:1000], project_id=project_id, claim_instance=None)
    except _QueueStopped:
        # The active claim stays in the ledger. Startup recovery will decide
        # whether this was a crash, update, or an intentional quit.
        return
    except _QueueSourceUnavailable as error:
        _update_item(item["id"], status="missing_source", issue=str(error)[:1000], claim_instance=None)
        _set_paused("missing_source")
        return
    except Exception as error:  # noqa: BLE001 - one bad item must not kill the queue worker
        from backend.core.failure_codes import UserFacingError
        from backend.services.studio.preflight import SourceRejected

        known_source_error = isinstance(error, (QueueInvalid, SourceRejected))
        if known_source_error:
            _update_item(item["id"], status="failed", issue=str(error)[:1000], claim_instance=None)
        elif isinstance(error, readiness.TranscriptionNotReady):
            _mark_item_and_pause(item["id"], "blocked", str(error), "readiness_failed")
        elif isinstance(error, UserFacingError):
            _mark_item_and_pause(item["id"], "blocked", str(error), "queue_blocked")
        else:
            detail = str(error) if isinstance(error, QueueConflict) else ""
            logger.warning("Studio import queue item did not complete (%s%s)",
                           type(error).__name__, f": {detail}" if detail else "")
            _mark_item_and_pause(item["id"], "unknown", "queue_result_unknown", "queue_result_unknown")


_LOCAL_CLAIMS_LOCK = threading.Lock()
_ACTIVE_LOCAL_CLAIMS = 0
_INSTANCE_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,128}$")


def _instance_claim_lock_path(instance: str) -> Path | None:
    if not isinstance(instance, str) or not _INSTANCE_ID_PATTERN.fullmatch(instance):
        return None
    return get_data_directory() / ".studio-import-queue-claims" / f"{instance}.lock"


def _probe_claim_lock_held(path: Path) -> bool:
    """Return True if another process currently holds an exclusive OS lock on ``path``."""
    if not path.is_file():
        return False
    from backend.core import file_lock

    handle = None
    try:
        handle = open(path, "r+b")
    except OSError as error:
        return file_lock._is_transient_open_error(error)
    try:
        if file_lock._try_lock(handle):
            file_lock._unlock(handle)
            return False
        return True
    except OSError:
        return False
    finally:
        handle.close()


def _pid_is_alive(pid: int) -> bool:
    try:
        import psutil

        proc = psutil.Process(pid)
        return proc.is_running() and proc.status() != psutil.STATUS_ZOMBIE
    except Exception as error:  # noqa: BLE001
        name = type(error).__name__
        if name == "AccessDenied":
            return True
        if name == "NoSuchProcess":
            return False
    if os.name == "nt":
        return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def _is_instance_alive(instance: str) -> bool:
    """Best-effort cross-process liveness check for another backend instance on the same data dir."""
    if not isinstance(instance, str) or not instance:
        return False
    lock_path = _instance_claim_lock_path(instance)
    if lock_path is not None and _probe_claim_lock_held(lock_path):
        return True
    try:
        from backend.services.studio import run_heartbeat, shutdown_marker

        root = shutdown_marker._root()
        # A persisted shutdown marker means this instance has already exited or initiated shutdown.
        if (root / instance).exists():
            return False
        hb_path = root / f"{instance}.hb"
        if not hb_path.is_file():
            return False
        payload = json.loads(hb_path.read_text(encoding="ascii"))
        if not isinstance(payload, dict):
            return False
        pid = payload.get("pid")
        ts = payload.get("ts")
        if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0 or pid == os.getpid():
            return False
        if not isinstance(ts, (int, float)) or time.time() - float(ts) > run_heartbeat._STALE_S:
            return False
        return _pid_is_alive(pid)
    except Exception:  # noqa: BLE001 - liveness probe must never break startup
        return False


def _local_claims_active() -> bool:
    with _LOCAL_CLAIMS_LOCK:
        return _ACTIVE_LOCAL_CLAIMS > 0


def _claim_is_live(claim_instance: str | None, *, local_active: bool) -> bool:
    from backend.services.studio import store

    if not claim_instance:
        return False
    if claim_instance == store.INSTANCE:
        return local_active
    return _is_instance_alive(claim_instance)


def process_one() -> bool:
    """Claim and fully process one item. Returns whether work was claimed."""
    global _ACTIVE_LOCAL_CLAIMS
    from backend.core import file_lock
    from backend.services.studio import store as _studio_store

    claim_handle = None
    with _QUEUE_PROCESS_LOCK:
        item = _claim_next()
        if item is not None:
            owner = item.get("claim_instance") or _studio_store.INSTANCE
            lock_path = _instance_claim_lock_path(owner)
            if lock_path is not None:
                try:
                    claim_handle = file_lock.acquire(lock_path, timeout=0)
                except OSError:
                    claim_handle = None
            with _LOCAL_CLAIMS_LOCK:
                _ACTIVE_LOCAL_CLAIMS += 1
    if item is None:
        return False
    try:
        _run_claimed(item)
    finally:
        with _LOCAL_CLAIMS_LOCK:
            _ACTIVE_LOCAL_CLAIMS = max(0, _ACTIVE_LOCAL_CLAIMS - 1)
        if claim_handle is not None:
            file_lock.release(claim_handle)
    return True


def retry_item(item_id: str) -> dict[str, Any]:
    with _transaction() as conn:
        updated = conn.execute(
            """
            UPDATE items SET status='ready',issue='',claim_instance=NULL,retry_requested=1,updated_at=?
            WHERE id=? AND status IN ('failed','partial','blocked','missing_source')
            """,
            (_now(), item_id),
        ).rowcount
        if updated != 1:
            row = conn.execute("SELECT status FROM items WHERE id=?", (item_id,)).fetchone()
            if row is None:
                raise FileNotFoundError("queue item not found")
            raise QueueConflict("only a stopped item can be retried")
    wake()
    return get_item(item_id)


def delete_item(item_id: str) -> None:
    with _transaction() as conn:
        row = conn.execute("SELECT status FROM items WHERE id=?", (item_id,)).fetchone()
        if row is None:
            raise FileNotFoundError("queue item not found")
        if row["status"] in {"importing", "processing"}:
            raise QueueConflict("active queue item cannot be removed")
        deleted = conn.execute(
            "DELETE FROM items WHERE id=? AND status NOT IN ('importing','processing')",
            (item_id,),
        ).rowcount
        if deleted != 1:
            raise QueueConflict("queue item changed before removal")
    directory = item_directory(item_id)
    if directory.is_dir():
        shutil.rmtree(directory, ignore_errors=False)


def clear_terminal() -> int:
    with _transaction() as conn:
        rows = conn.execute(
            "SELECT id FROM items WHERE status IN ('completed','partial','failed','cancelled')"
        ).fetchall()
        ids = [row["id"] for row in rows]
        if not ids:
            return 0
        placeholders = ",".join("?" for _ in ids)
        deleted = conn.execute(
            f"DELETE FROM items WHERE id IN ({placeholders}) "
            "AND status IN ('completed','partial','failed','cancelled')",
            ids,
        ).rowcount
        if deleted != len(ids):
            raise QueueConflict("queue item changed while clearing finished history")
    for item_id in ids:
        directory = item_directory(item_id)
        if directory.is_dir():
            shutil.rmtree(directory, ignore_errors=True)
    return len(ids)


def cleanup_orphans(*, remove_uploads: bool = True) -> int:
    """Remove only queue-owned partial uploads and folders with no ledger row."""
    conn = connect()
    try:
        known = {row[0] for row in conn.execute("SELECT id FROM items").fetchall()}
    finally:
        conn.close()
    root = queue_root()
    if not root.is_dir():
        return 0
    removed = 0
    for child in root.iterdir():
        if not child.is_dir() or child.is_symlink():
            continue
        if child.name not in known:
            try:
                shutil.rmtree(child)
                removed += 1
            except OSError:
                logger.warning("Could not remove an orphaned Studio queue folder")
            continue
        if remove_uploads:
            for partial in child.glob(".upload-*"):
                partial.unlink(missing_ok=True)
            for partial in child.glob(".subtitle-*.part"):
                partial.unlink(missing_ok=True)
    return removed


def reconcile_startup(*, cleanup_uploads: bool = True) -> dict[str, Any]:
    """Repair claims and honor crash vs intentional shutdown after a restart."""
    with _QUEUE_PROCESS_LOCK:
        return _reconcile_startup_locked(cleanup_uploads=cleanup_uploads)


def _reconcile_startup_locked(*, cleanup_uploads: bool = True) -> dict[str, Any]:
    from backend.services.studio import shutdown_marker

    cleanup_orphans(remove_uploads=cleanup_uploads)
    conn = connect()
    try:
        control_row = conn.execute("SELECT * FROM control WHERE singleton=1").fetchone()
        active = [
            dict(row)
            for row in conn.execute(
                "SELECT * FROM items WHERE status IN ('importing','processing') ORDER BY position,created_at"
            ).fetchall()
        ]
        open_items = [
            dict(row)
            for row in conn.execute(
                "SELECT * FROM items WHERE status NOT IN ('completed','partial','failed','cancelled') "
                "ORDER BY position,created_at"
            ).fetchall()
        ]
        has_unknown = conn.execute("SELECT 1 FROM items WHERE status='unknown' LIMIT 1").fetchone() is not None
    finally:
        conn.close()
    from backend.services.studio import store as _studio_store

    worker_running = bool(_WORKER is not None and _WORKER.is_alive() and not _STOP.is_set())
    local_active = worker_running or _local_claims_active()
    if local_active:
        active = [item for item in active if item.get("claim_instance") != _studio_store.INSTANCE]
    live_instances: set[str] = set()
    filtered_active: list[dict[str, Any]] = []
    for item in active:
        owner = item.get("claim_instance")
        if owner and _claim_is_live(owner, local_active=local_active):
            live_instances.add(owner)
            continue
        filtered_active.append(item)
    active = filtered_active
    missing_ids: set[str] = set()
    for item in open_items:
        project_id = item.get("project_id") or _project_id(item["id"])
        try:
            _recover_source_transition(project_id)
        except OSError:
            logger.warning("Could not recover an interrupted source transition for %s", project_id)
        if _claim_is_live(item.get("claim_instance"), local_active=local_active):
            continue
        if item.get("source_rel"):
            continue
        link = _read_item_source_link(item["id"])
        if link and not _item_has_source(item):
            _update_item(item["id"], status="missing_source", issue="missing_source", claim_instance=None)
            missing_ids.add(item["id"])
    active = [item for item in active if item["id"] not in missing_ids]
    reasons: dict[str, str] = {}
    last_instance = control_row["last_instance"]
    if (
        last_instance
        and not (local_active and last_instance == _studio_store.INSTANCE)
        and last_instance not in live_instances
        and not (last_instance != _studio_store.INSTANCE and _is_instance_alive(last_instance))
    ):
        reasons[last_instance] = shutdown_marker.restart_reason(last_instance)
    for item in active:
        instance = item.get("claim_instance")
        if instance and instance not in reasons:
            reasons[instance] = shutdown_marker.restart_reason(instance)
    crashed = any(reason == "crash" for reason in reasons.values())
    intentional = any(reason != "crash" for reason in reasons.values())
    if intentional and not crashed:
        _set_paused("restart_paused")
    elif has_unknown:
        _set_paused("queue_result_unknown")
    elif os.getenv("AUTOCLIP_DISABLE_AUTO_RESUME") == "1" and control_row["desired_state"] == "running":
        _set_paused("restart_paused")
    elif not reasons and control_row["desired_state"] == "running":
        # An interrupted upload has no project claim. Its metadata survives and the
        # row remains needs_source until the user re-selects the file.
        pass
    for item in active:
        project_id = item.get("project_id") or _project_id(item["id"])
        state = _generation_state(project_id)
        if state and state[0] in _PROJECT_TERMINAL:
            _update_item(
                item["id"],
                status=state[0],
                issue=str(state[1].get("error") or "")[:1000],
                claim_instance=None,
            )
        elif item["status"] == "importing":
            if _project_exists(project_id) or state:
                _update_item(
                    item["id"],
                    status="ready",
                    project_id=project_id,
                    claim_instance=None,
                )
            else:
                source_available = _item_has_source(item)
                _update_item(
                    item["id"],
                    status="ready" if source_available else "needs_source",
                    claim_instance=None,
                )
        else:
            # The project worker died with this process. Re-enter the single lane;
            # ready + its stored project_id resumes that project instead of reimporting.
            _update_item(
                item["id"],
                status="ready",
                issue="restart_paused" if intentional else "",
                project_id=project_id if state or _project_exists(project_id) else None,
                claim_instance=None,
                retry_requested=1 if intentional and (state or _project_exists(project_id)) else 0,
            )
    current = read_queue()
    if current["desired_state"] == "running" and not live_instances:
        from backend.services.studio import store

        with _transaction() as conn:
            conn.execute(
                "UPDATE control SET last_instance=?,updated_at=? WHERE singleton=1",
                (store.INSTANCE, _now()),
            )
    return read_queue()


_STOP = threading.Event()
_WAKE = threading.Event()
_WORKER_LOCK = threading.Lock()
_WORKER: threading.Thread | None = None


def wake() -> None:
    _WAKE.set()


def _worker_loop() -> None:
    while not _STOP.is_set():
        try:
            did_work = process_one()
        except Exception:
            logger.exception("Studio import queue worker failed")
            try:
                _set_paused("queue_worker_failed")
            except Exception:
                logger.exception("Could not pause the failed Studio import queue")
            did_work = False
        if did_work:
            continue
        _WAKE.wait(2)
        _WAKE.clear()


def start_background() -> threading.Thread | None:
    global _WORKER
    with _WORKER_LOCK:
        if _WORKER and _WORKER.is_alive():
            wake()
            return _WORKER
        _STOP.clear()
        _WORKER = threading.Thread(target=_worker_loop, name="studio-import-queue", daemon=True)
        _WORKER.start()
        return _WORKER


def _coordinator_alive() -> bool:
    worker = _WORKER
    return bool(worker and worker.is_alive() and not _STOP.is_set())


def stop_background() -> None:
    global _WORKER
    with _WORKER_LOCK:
        _STOP.set()
        wake()
        worker = _WORKER
    if worker and worker.is_alive():
        worker.join(timeout=5)
    with _WORKER_LOCK:
        if _WORKER is worker and (not worker or not worker.is_alive()):
            _WORKER = None
            _STOP.clear()
