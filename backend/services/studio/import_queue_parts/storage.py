"""SQLite ledger initialization, schema, path helpers, and transaction management."""
from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import contextmanager, suppress
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


def _iq():
    from backend.services.studio import import_queue as m
    return m


def queue_root() -> Path:
    return _iq().get_data_directory() / "studio-import-queue"


def ledger_path() -> Path:
    return _iq().get_data_directory() / "studio-import-queue.sqlite3"


def initialized_marker(path: Path) -> Path:
    return path.with_suffix(".initialized")


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _owned_child(root: Path, value: str) -> Path:
    iq = _iq()
    if not isinstance(value, str) or not value or Path(value).name != value or value in {".", ".."}:
        raise iq.QueueCorrupt("queue path is invalid")
    result = (root / value).resolve()
    try:
        result.relative_to(root.resolve())
    except ValueError:
        raise iq.QueueCorrupt("queue path escaped its root") from None
    return result


def item_directory(item_id: str) -> Path:
    iq = _iq()
    if not iq._ITEM_ID_PATTERN.fullmatch(item_id):
        raise iq.QueueInvalid("queue item id is invalid")
    root = iq.queue_root()
    root.mkdir(parents=True, exist_ok=True)
    return iq._owned_child(root, item_id)


def _read_marker_bytes(marker: Path) -> bytes:
    iq = _iq()
    for delay in (*iq._MARKER_RETRY_DELAYS, None):
        try:
            return marker.read_bytes()
        except PermissionError:
            if delay is None:
                raise
            iq.time.sleep(delay)
    return b""


def _initialize_marker(path: Path) -> None:
    iq = _iq()
    marker = iq.initialized_marker(path)
    if marker.is_symlink():
        raise iq.QueueCorrupt("queue initialization marker is invalid")
    if marker.exists():
        if iq._read_marker_bytes(marker) != iq._INITIALIZED:
            raise iq.QueueCorrupt("queue initialization marker is invalid")
        return
    temporary = marker.with_name(f".{marker.name}.{uuid.uuid4().hex}.tmp")
    try:
        fd = iq.os.open(
            temporary,
            iq.os.O_WRONLY | iq.os.O_CREAT | iq.os.O_EXCL | getattr(iq.os, "O_BINARY", 0) | getattr(iq.os, "O_NOFOLLOW", 0),
            0o600,
        )
        try:
            iq.os.write(fd, iq._INITIALIZED)
            iq.os.fsync(fd)
        finally:
            iq.os.close(fd)
        for delay in (*iq._MARKER_RETRY_DELAYS, None):
            if marker.is_symlink():
                raise iq.QueueCorrupt("queue initialization marker is invalid")
            try:
                iq.os.replace(temporary, marker)
                return
            except (PermissionError, FileExistsError):
                if marker.exists() and not marker.is_symlink():
                    try:
                        if iq._read_marker_bytes(marker) == iq._INITIALIZED:
                            return
                    except OSError:
                        pass
                if delay is None:
                    raise
                iq.time.sleep(delay)
    finally:
        with suppress(OSError):
            if temporary.exists():
                temporary.unlink()


_SCHEMA_RETRY_DELAYS = (0.05, 0.1, 0.2, 0.4, 0.8, 1.5, 2.5)
_BUSY_TIMEOUT_MS = 15000


def _create_schema(conn: sqlite3.Connection) -> None:
    iq = _iq()
    from backend.core.database import is_transient_sqlite_operational_error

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
    for delay in (*_SCHEMA_RETRY_DELAYS, None):
        try:
            conn.execute(f"PRAGMA busy_timeout={_BUSY_TIMEOUT_MS}")
            conn.execute(f"PRAGMA application_id={iq.APPLICATION_ID}")
            conn.execute(f"PRAGMA user_version={iq.SCHEMA_VERSION}")
            conn.executescript(schema_sql)
            return
        except sqlite3.OperationalError as exc:
            if delay is None or not is_transient_sqlite_operational_error(exc):
                raise
            iq.time.sleep(delay)


def connect() -> sqlite3.Connection:
    iq = _iq()
    path = iq.ledger_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_symlink():
        raise iq.QueueCorrupt("queue ledger must not be a symlink")
    marker = iq.initialized_marker(path)
    if marker.exists() and not path.exists():
        raise iq.QueueCorrupt("initialized queue ledger is missing")
    if not path.exists():
        with iq._INIT_LOCK:
            if marker.exists() and not path.exists():
                raise iq.QueueCorrupt("initialized queue ledger is missing")
            if not path.exists():
                iq._create_fresh_ledger(path)
    conn = iq.sqlite3.connect(path, timeout=20)
    conn.row_factory = iq.sqlite3.Row
    try:
        conn.execute(f"PRAGMA busy_timeout={_BUSY_TIMEOUT_MS}")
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
        if application_id != iq.APPLICATION_ID or version != iq.SCHEMA_VERSION:
            raise iq.QueueCorrupt("queue ledger version mismatch")
        elif tables != {"control", "batches", "items"}:
            raise iq.QueueCorrupt("queue ledger structure mismatch")
        elif conn.execute("SELECT COUNT(*) FROM control WHERE singleton=1").fetchone()[0] != 1:
            raise iq.QueueCorrupt("queue control row is missing")
        iq._initialize_marker(path)
        return conn
    except BaseException:
        conn.close()
        raise


def _create_fresh_ledger(path: Path) -> None:
    iq = _iq()
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.init")
    try:
        fd = iq.os.open(
            temporary,
            iq.os.O_RDWR | iq.os.O_CREAT | iq.os.O_EXCL | getattr(iq.os, "O_BINARY", 0) | getattr(iq.os, "O_NOFOLLOW", 0),
            0o600,
        )
        iq.os.close(fd)
        conn = iq.sqlite3.connect(temporary, timeout=20)
        try:
            conn.execute(f"PRAGMA busy_timeout={_BUSY_TIMEOUT_MS}")
            conn.execute("PRAGMA synchronous=FULL")
            iq._create_schema(conn)
            conn.commit()
        finally:
            conn.close()
        with temporary.open("rb+") as handle:
            iq.os.fsync(handle.fileno())
        iq.os.replace(temporary, path)
        if iq.os.name != "nt":
            parent = iq.os.open(path.parent, iq.os.O_RDONLY | getattr(iq.os, "O_DIRECTORY", 0))
            try:
                iq.os.fsync(parent)
            finally:
                iq.os.close(parent)
    finally:
        temporary.unlink(missing_ok=True)


@contextmanager
def _transaction():
    iq = _iq()
    conn = iq.connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()
