"""Packaging & offline-asset integrity guards.

Ensures critical runtime offline assets (GSAP SDK, bundled fonts, models,
templates, catalogs) exist on disk, are non-empty, and are covered by
``pyproject.toml`` ``[tool.setuptools.package-data]`` so packaged desktop /
wheel builds never silently omit required assets. Also guards against
reintroducing retired AutoMotion v8/v10 modules.
"""
from __future__ import annotations

import ast
import tomllib
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
_BACKEND_DIR = _REPO_ROOT / "backend"
_PYPROJECT = _REPO_ROOT / "pyproject.toml"


def _backend_package_data_globs() -> list[str]:
    cfg = tomllib.loads(_PYPROJECT.read_text(encoding="utf-8"))
    globs = cfg.get("tool", {}).get("setuptools", {}).get("package-data", {}).get("backend", [])
    assert isinstance(globs, list) and globs, "pyproject.toml missing [tool.setuptools.package-data].backend"
    return globs


def _matches_any_glob(rel_posix: str, globs: list[str]) -> bool:
    for pattern in globs:
        if Path(rel_posix).match(pattern):
            return True
    return False


def test_every_declared_backend_package_data_glob_matches_real_files() -> None:
    """No stale or misspelled package-data glob in pyproject.toml."""
    globs = _backend_package_data_globs()
    empty_globs: list[str] = []
    for pattern in globs:
        matches = [p for p in _BACKEND_DIR.glob(pattern) if p.is_file() and p.stat().st_size > 0]
        if not matches:
            empty_globs.append(pattern)
    assert not empty_globs, f"pyproject.toml package-data globs matched zero non-empty files: {empty_globs}"


def test_critical_offline_runtime_assets_exist_and_are_packaged() -> None:
    """Key offline assets used at runtime must exist, be non-empty, and match package-data."""
    globs = _backend_package_data_globs()
    required_assets = [
        "assets/automotion_sdk/gsap.min.js",
        "assets/fonts/NotoSansSC.ttf",
        "assets/fonts/Anton-Regular.ttf",
        "assets/fonts/BarlowCondensed-Black.ttf",
        "assets/fonts/Montserrat.ttf",
        "assets/fonts/Montserrat-OFL.txt",
        "assets/fonts/Poppins-Bold.ttf",
        "assets/fonts/Poppins-ExtraBold.ttf",
        "assets/fonts/Poppins-OFL.txt",
        "assets/fonts/NotoSerifSC.ttf",
        "assets/fonts/NotoSerifSC-OFL.txt",
        "assets/fonts/ZCOOLQingKeHuangYou-Regular.ttf",
        "assets/fonts/ZCOOLQingKeHuangYou-OFL.txt",
        "assets/fonts/NotoSansDevanagari-Bold.ttf",
        "assets/fonts/NotoSansDevanagari-OFL.txt",
        "assets/fonts/manifest.json",
        "assets/models/face_detection_yunet_2023mar.onnx",
        "assets/templates/_shared/ac-template-sdk.js",
        "core/event_catalog.json",
        "core/failure_messages.json",
        "core/infistar_models.json",
    ]
    missing: list[str] = []
    unpackaged: list[str] = []
    for rel in required_assets:
        path = _BACKEND_DIR / rel
        if not path.is_file() or path.stat().st_size == 0:
            missing.append(rel)
            continue
        if not _matches_any_glob(rel, globs):
            unpackaged.append(rel)
    assert not missing, f"Critical offline assets missing or empty: {missing}"
    assert not unpackaged, f"Critical offline assets not covered by pyproject.toml package-data: {unpackaged}"


def test_automotion_v11_has_zero_imports_from_retired_v8_or_v10() -> None:
    """Retired AutoMotion v8/v10 modules must stay gone and never be imported by v11 or studio_bridge."""
    automotion_dir = _BACKEND_DIR / "services" / "studio" / "automotion"
    forbidden_prefixes = (
        "backend.services.studio.automotion.v10",
        "backend.services.studio.automotion.pipeline",
        "backend.services.studio.automotion.composer",
        "backend.services.studio.automotion.sdk",
        "backend.services.studio.automotion.stage0_integrity",
        "backend.services.studio.automotion.stage1_profiler",
        "backend.services.studio.automotion.stage2_cognitive",
        "backend.services.studio.automotion.stage3_art_director",
        "backend.services.studio.automotion.stage4_composer",
        "backend.services.studio.automotion.stage4_compositor",
        "backend.services.studio.automotion.stage5_gate",
        "backend.services.studio.automotion.patch_compiler",
        "backend.services.studio.automotion._asr_helpers",
    )
    offenders: list[str] = []
    for py_file in sorted(automotion_dir.rglob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.startswith(forbidden_prefixes):
                        offenders.append(f"{py_file.relative_to(_REPO_ROOT)}:{node.lineno} -> {alias.name}")
            elif isinstance(node, ast.ImportFrom) and node.module:
                if node.module.startswith(forbidden_prefixes):
                    offenders.append(f"{py_file.relative_to(_REPO_ROOT)}:{node.lineno} -> {node.module}")
    assert not offenders, f"Retired AutoMotion v8/v10 imports detected: {offenders}"
