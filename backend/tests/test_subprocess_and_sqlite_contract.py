"""Static AST and runtime contract tests for safe subprocess timeouts and SQLite concurrency pragmas."""
from __future__ import annotations

import ast
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from backend.core.sqlite_pragma import (
    DEFAULT_BUSY_TIMEOUT_MS,
    configure_sqlite_connection,
    open_sqlite,
)
from backend.core.subprocess_safe import run_subprocess
from backend.services.simple_progress import SqliteProgressStore

ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = ROOT / "backend"


def _is_subprocess_blocking_call(node: ast.Call) -> str | None:
    if not isinstance(node.func, ast.Attribute):
        return None
    if node.func.attr not in {"run", "check_output", "check_call"}:
        return None
    val = node.func.value
    if (isinstance(val, ast.Name) and val.id == "subprocess") or (
        isinstance(val, ast.Attribute) and val.attr == "subprocess"
    ):
        return f"subprocess.{node.func.attr}"
    return None


def _is_sqlite_connect_call(node: ast.Call) -> bool:
    if not isinstance(node.func, ast.Attribute) or node.func.attr != "connect":
        return False
    val = node.func.value
    return isinstance(val, ast.Name) and val.id == "sqlite3"


def test_no_unbounded_subprocess_blocking_calls_in_backend():
    """Static AST contract: every subprocess.run/check_output/check_call in backend/ must pass timeout=."""
    violations: list[str] = []
    for py_file in sorted(BACKEND_DIR.rglob("*.py")):
        rel = py_file.relative_to(ROOT)
        if "tests" in rel.parts or "__pycache__" in rel.parts:
            continue
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(rel))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            call_name = _is_subprocess_blocking_call(node)
            if not call_name:
                continue
            kw_names = {kw.arg for kw in node.keywords}
            has_star_kwargs = any(kw.arg is None for kw in node.keywords)
            if "timeout" not in kw_names and not has_star_kwargs:
                violations.append(
                    f"{rel}:{node.lineno} calls {call_name}() without timeout=; "
                    "pass an explicit timeout or use backend.core.subprocess_safe.run_subprocess()"
                )
    assert not violations, "Unbounded subprocess calls found:\n" + "\n".join(violations)


def test_no_raw_sqlite_connect_without_timeout_in_backend():
    """Static AST contract: every sqlite3.connect() in backend/ must specify timeout=."""
    violations: list[str] = []
    for py_file in sorted(BACKEND_DIR.rglob("*.py")):
        rel = py_file.relative_to(ROOT)
        if "tests" in rel.parts or "__pycache__" in rel.parts:
            continue
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(rel))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not _is_sqlite_connect_call(node):
                continue
            kw_names = {kw.arg for kw in node.keywords}
            has_star_kwargs = any(kw.arg is None for kw in node.keywords)
            if "timeout" not in kw_names and not has_star_kwargs:
                violations.append(
                    f"{rel}:{node.lineno} calls sqlite3.connect() without timeout=; "
                    "use backend.core.sqlite_pragma.open_sqlite()"
                )
    assert not violations, "Unprotected sqlite3.connect() calls found:\n" + "\n".join(violations)


def test_run_subprocess_enforces_positive_timeout_and_devnull_stdin(monkeypatch):
    with pytest.raises(ValueError, match="positive timeout"):
        run_subprocess([sys.executable, "-c", "pass"], timeout=0)
    with pytest.raises(ValueError, match="positive timeout"):
        run_subprocess([sys.executable, "-c", "pass"], timeout=-1)

    captured: dict = {}

    def _fake_run(cmd, **kwargs):
        captured["cmd"] = cmd
        captured["kwargs"] = kwargs
        return subprocess.CompletedProcess(cmd, 0, stdout="ok", stderr="")

    monkeypatch.setattr(subprocess, "run", _fake_run)
    res = run_subprocess(["ffmpeg", "-version"], timeout=10.0, capture_output=True)
    assert res.returncode == 0
    assert captured["kwargs"]["timeout"] == 10.0
    assert captured["kwargs"]["stdin"] == subprocess.DEVNULL


def test_open_sqlite_and_progress_store_apply_wal_and_busy_timeout(tmp_path):
    db_file = tmp_path / "progress.db"
    store = SqliteProgressStore(str(db_file))
    try:
        busy = store._conn.execute("PRAGMA busy_timeout").fetchone()[0]
        journal = str(store._conn.execute("PRAGMA journal_mode").fetchone()[0]).lower()
        assert busy == DEFAULT_BUSY_TIMEOUT_MS
        assert journal == "wal"
        store.save("p1", "analyze", 50, "working", 12345)
        snap = store.get("p1")
        assert snap is not None and snap["percent"] == 50
    finally:
        store._conn.close()

    with pytest.raises(ValueError, match="positive timeout"):
        open_sqlite(tmp_path / "bad.db", timeout=0)

    mem = sqlite3.connect(":memory:", timeout=5.0)
    try:
        configure_sqlite_connection(mem, busy_timeout_ms=5000, wal=True, synchronous="NORMAL")
        assert mem.execute("PRAGMA busy_timeout").fetchone()[0] == 5000
    finally:
        mem.close()
