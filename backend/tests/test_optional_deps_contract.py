"""Contract and regression tests for safe optional native-extension loading."""
from __future__ import annotations

import ast
import builtins
import logging
import sys
from pathlib import Path
from types import ModuleType

import pytest

from backend.core.optional_deps import (
    NATIVE_OPTIONAL_MODULES,
    reset_optional_import_warnings,
    safe_import_optional,
)

ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = ROOT / "backend"


def _imported_roots(stmts: list[ast.stmt]) -> set[str]:
    roots: set[str] = set()
    for node in stmts:
        for child in ast.walk(node):
            if isinstance(child, ast.Import):
                for alias in child.names:
                    roots.add(alias.name.split(".", 1)[0])
            elif isinstance(child, ast.ImportFrom) and child.module:
                roots.add(child.module.split(".", 1)[0])
    return roots


def _handler_exception_names(handler: ast.ExceptHandler) -> set[str]:
    if handler.type is None:
        return {"BaseException"}
    if isinstance(handler.type, ast.Name):
        return {handler.type.id}
    if isinstance(handler.type, ast.Attribute):
        return {handler.type.attr}
    if isinstance(handler.type, ast.Tuple):
        names: set[str] = set()
        for elt in handler.type.elts:
            if isinstance(elt, ast.Name):
                names.add(elt.id)
            elif isinstance(elt, ast.Attribute):
                names.add(elt.attr)
        return names
    return set()


def test_no_bare_import_error_on_native_optional_modules():
    """Static AST contract: backend code must never guard optional native C-extensions with only ImportError."""
    narrow_only = {"ImportError", "ModuleNotFoundError"}
    violations: list[str] = []

    for py_file in sorted(BACKEND_DIR.rglob("*.py")):
        rel = py_file.relative_to(ROOT)
        if "tests" in rel.parts or "__pycache__" in rel.parts:
            continue
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(rel))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Try) or not node.handlers:
                continue
            native_hits = _imported_roots(node.body) & NATIVE_OPTIONAL_MODULES
            if not native_hits:
                continue
            caught: set[str] = set()
            for handler in node.handlers:
                caught |= _handler_exception_names(handler)
            if caught and caught <= narrow_only:
                violations.append(
                    f"{rel}:{node.lineno} imports {sorted(native_hits)} guarded only by {sorted(caught)}; "
                    "use backend.core.optional_deps.safe_import_optional()"
                )

    assert not violations, "Narrow ImportError guards on native C-extensions found:\n" + "\n".join(violations)


def test_no_unprotected_bare_imports_on_native_optional_modules():
    """Static AST contract: backend business code must never write unprotected bare imports of native optional modules."""
    violations: list[str] = []

    for py_file in sorted(BACKEND_DIR.rglob("*.py")):
        rel = py_file.relative_to(ROOT)
        if "tests" in rel.parts or "__pycache__" in rel.parts or rel.as_posix() == "backend/core/optional_deps.py":
            continue
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(rel))

        def _visit(node: ast.AST, in_try: bool = False) -> None:
            if isinstance(node, ast.Try):
                for stmt in node.body:
                    _visit(stmt, True)
                for handler in node.handlers:
                    for stmt in handler.body:
                        _visit(stmt, in_try)
                for stmt in node.orelse + node.finalbody:
                    _visit(stmt, in_try)
                return
            if isinstance(node, ast.Import):
                for alias in node.names:
                    root = alias.name.split(".", 1)[0]
                    if root in NATIVE_OPTIONAL_MODULES and not in_try:
                        violations.append(
                            f"{rel}:{node.lineno} bare `import {alias.name}` outside try/except; "
                            "use backend.core.optional_deps.safe_import_optional()"
                        )
            elif isinstance(node, ast.ImportFrom) and node.module:
                root = node.module.split(".", 1)[0]
                if root in NATIVE_OPTIONAL_MODULES and not in_try:
                    violations.append(
                        f"{rel}:{node.lineno} bare `from {node.module} import ...` outside try/except; "
                        "use backend.core.optional_deps.safe_import_optional()"
                    )
            for child in ast.iter_child_nodes(node):
                _visit(child, in_try)

        _visit(tree)

    assert not violations, "Unprotected bare imports of native optional modules found:\n" + "\n".join(violations)


@pytest.mark.parametrize(
    "exc",
    [
        ImportError("missing wheel"),
        OSError("DLL load failed while importing _multiarray_umath"),
        RuntimeError("OpenBLAS initialization failed"),
        AttributeError("partially initialized module 'numpy' has no attribute 'asarray'"),
    ],
)
def test_safe_import_optional_handles_broken_native_wheels(monkeypatch, caplog, exc):
    reset_optional_import_warnings()
    real_import = builtins.__import__

    def _boom(name: str, *args, **kwargs):
        if name == "numpy" or name.startswith("numpy."):
            raise exc
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", _boom)
    with caplog.at_level(logging.WARNING, logger="backend.core.optional_deps"):
        assert safe_import_optional("numpy", reason="unit_test") is None
        assert safe_import_optional("numpy", reason="unit_test") is None

    if isinstance(exc, ImportError):
        assert not caplog.records
    else:
        assert len(caplog.records) == 1
        assert "numpy" in caplog.records[0].message


def test_safe_import_optional_succeeds_after_runtime_install(monkeypatch):
    reset_optional_import_warnings()
    state = {"installed": False}
    fake = ModuleType("fake_native_mod")
    fake.answer = 42  # type: ignore[attr-defined]

    real_import = builtins.__import__

    def _loader(name: str, *args, **kwargs):
        if name == "fake_native_mod" or name.startswith("fake_native_mod."):
            if not state["installed"]:
                raise OSError("not yet installed")
            return fake
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", _loader)
    assert safe_import_optional("fake_native_mod", attr="answer") is None
    state["installed"] = True
    assert safe_import_optional("fake_native_mod", attr="answer") == 42


def test_migrated_call_sites_degrade_cleanly_on_runtime_error(monkeypatch, tmp_path):
    """Broken Windows wheel raising RuntimeError must degrade cleanly, not crash callers."""
    reset_optional_import_warnings()

    real_import = builtins.__import__

    def _broken_import(name: str, *args, **kwargs):
        if name in {"numpy", "cv2", "webrtcvad"} or name.startswith("playwright"):
            raise RuntimeError(f"broken native wheel: {name}")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", _broken_import)
    monkeypatch.delitem(sys.modules, "webrtcvad", raising=False)

    from backend.services.studio import boundaries
    from backend.services.studio.automotion.v11 import face_layout
    from backend.services.studio.framing_parts import detection
    from backend.services.studio.game_highlights_parts import audio_and_reactions
    from backend.services.studio.qa import jitter

    dummy_video = tmp_path / "clip.mp4"
    dummy_video.write_bytes(b"")

    assert boundaries._adaptive_voice_band_silences(dummy_video, 0.0, 2.0) == []
    assert detection._dissolve_cuts(dummy_video, 0.0, 2.0) == []
    assert face_layout.detect_shot_face_zones(dummy_video) == []
    assert face_layout.detect_pip_screencast_layout(dummy_video) is None
    assert audio_and_reactions._voiced_frames(dummy_video, 0.0, 2.0) == []
    with pytest.raises(jitter.ProbeError):
        jitter.estimate_shift(b"\x00" * 64, b"\x00" * 64, 8, 8)
