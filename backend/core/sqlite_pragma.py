"""Shared SQLite connection pragma configuration for lock-resilient desktop concurrency."""
from __future__ import annotations

import sqlite3
from os import PathLike
from typing import Any

DEFAULT_BUSY_TIMEOUT_MS = 15000
DEFAULT_CONNECT_TIMEOUT_S = 15.0
_ALLOWED_SYNC_MODES = frozenset({"OFF", "NORMAL", "FULL", "EXTRA"})


def configure_sqlite_connection(
    conn: sqlite3.Connection,
    *,
    busy_timeout_ms: int = DEFAULT_BUSY_TIMEOUT_MS,
    wal: bool = True,
    synchronous: str | None = None,
) -> sqlite3.Connection:
    """Apply standard busy_timeout, optional WAL journal mode, and synchronous mode."""
    timeout_ms = max(0, int(busy_timeout_ms))
    conn.execute(f"PRAGMA busy_timeout={timeout_ms}")
    if wal:
        try:
            conn.execute("PRAGMA journal_mode=WAL")
        except sqlite3.OperationalError:
            # Read-only or in-memory connections cannot switch to WAL; busy_timeout still applies.
            pass
    if synchronous is not None:
        mode = synchronous.strip().upper()
        if mode not in _ALLOWED_SYNC_MODES:
            raise ValueError(f"Unsupported SQLite synchronous mode: {synchronous!r}")
        conn.execute(f"PRAGMA synchronous={mode}")
    return conn


def open_sqlite(
    path: str | PathLike[str],
    *,
    timeout: float = DEFAULT_CONNECT_TIMEOUT_S,
    busy_timeout_ms: int = DEFAULT_BUSY_TIMEOUT_MS,
    wal: bool = True,
    synchronous: str | None = None,
    **connect_kwargs: Any,
) -> sqlite3.Connection:
    """Open a SQLite connection with mandatory timeout and standard concurrency pragmas."""
    if timeout is None or timeout <= 0:
        raise ValueError(f"open_sqlite requires a positive timeout, got {timeout!r}")
    conn = sqlite3.connect(path, timeout=timeout, **connect_kwargs)
    try:
        configure_sqlite_connection(
            conn,
            busy_timeout_ms=busy_timeout_ms,
            wal=wal,
            synchronous=synchronous,
        )
    except BaseException:
        conn.close()
        raise
    return conn
