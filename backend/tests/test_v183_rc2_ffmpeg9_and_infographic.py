"""Regression tests for v1.8.3-rc2 real-device blockers:

1. FFmpeg 9.0.2 removed `-vsync` (exits 254 `Unrecognized option 'vsync'`).
2. Windows `ffprobe.exe` resolution alongside bundled `ffmpeg.exe`.
3. `infographic.py` prompt slash-shorthand & strict-whitelist `kind/relation` normalization.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from backend.services.studio.automotion import infographic, studio_bridge


def test_no_deprecated_ffmpeg_vsync_flag_in_production_backend():
    """Permanent guard: FFmpeg 9+ deleted `-vsync`; production code must use `-fps_mode`."""
    backend_root = Path(__file__).resolve().parents[1]
    tests_root = backend_root / "tests"
    offenders: list[str] = []
    for py_file in sorted(backend_root.rglob("*.py")):
        if tests_root in py_file.parents or py_file == tests_root:
            continue
        text = py_file.read_text(encoding="utf-8", errors="ignore")
        for lineno, line in enumerate(text.splitlines(), start=1):
            if '"-vsync"' in line or "'-vsync'" in line:
                rel = py_file.relative_to(backend_root.parent).as_posix()
                offenders.append(f"{rel}:{lineno}: {line.strip()}")
    assert not offenders, "Found FFmpeg 9-incompatible `-vsync` flag in production code:\n" + "\n".join(offenders)


def test_resolve_ffprobe_bin_finds_windows_sibling_exe(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    ffmpeg_exe = tmp_path / "ffmpeg.exe"
    ffprobe_exe = tmp_path / "ffprobe.exe"
    ffmpeg_exe.write_bytes(b"")
    ffprobe_exe.write_bytes(b"")

    monkeypatch.setattr(studio_bridge.shutil, "which", lambda _name: None)
    resolved = studio_bridge._resolve_ffprobe_bin(str(ffmpeg_exe))
    assert resolved == str(ffprobe_exe)


def test_resolve_ffprobe_bin_finds_posix_sibling(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    ffmpeg_bin = tmp_path / "ffmpeg"
    ffprobe_bin = tmp_path / "ffprobe"
    ffmpeg_bin.write_bytes(b"")
    ffprobe_bin.write_bytes(b"")

    monkeypatch.setattr(studio_bridge.shutil, "which", lambda _name: None)
    resolved = studio_bridge._resolve_ffprobe_bin(str(ffmpeg_bin))
    assert resolved == str(ffprobe_bin)


def test_resolve_ffprobe_bin_falls_back_to_ffmpeg_utils(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    bundled_ffprobe = tmp_path / "bundled" / "ffprobe.exe"
    bundled_ffprobe.parent.mkdir(parents=True)
    bundled_ffprobe.write_bytes(b"")

    import backend.utils.ffmpeg_utils as ffmpeg_utils

    monkeypatch.setattr(ffmpeg_utils, "get_ffprobe_path", lambda: str(bundled_ffprobe))
    monkeypatch.setattr(studio_bridge.shutil, "which", lambda _name: None)

    missing_ffmpeg = tmp_path / "missing" / "ffmpeg.exe"
    resolved = studio_bridge._resolve_ffprobe_bin(str(missing_ffmpeg))
    assert resolved == str(bundled_ffprobe)


def test_resolve_ffprobe_bin_falls_back_to_which_exe(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    import backend.utils.ffmpeg_utils as ffmpeg_utils

    monkeypatch.setattr(ffmpeg_utils, "get_ffprobe_path", lambda: "nonexistent-ffprobe-bin")
    monkeypatch.setattr(
        studio_bridge.shutil,
        "which",
        lambda name: r"C:\ffmpeg\bin\ffprobe.exe" if name == "ffprobe.exe" else None,
    )

    resolved = studio_bridge._resolve_ffprobe_bin(str(tmp_path / "ffmpeg.exe"))
    assert resolved == r"C:\ffmpeg\bin\ffprobe.exe"


def test_infographic_prompt_avoids_slash_shorthand():
    for slash_token in (
        "contrast/pair",
        "process/parts",
        "process/sequence",
        "metric/focus",
        "metric/pair",
    ):
        assert slash_token not in infographic.PROMPT
    assert 'kind="contrast" with relation="pair"' in infographic.PROMPT
    assert 'kind="metric" with relation="pair"' in infographic.PROMPT


def _sample_scene_payload(**overrides):
    payload = {
        "window": "w1",
        "kind": "metric",
        "relation": "pair",
        "beats": [
            {"cue": "q1", "label": "10%"},
            {"cue": "q2", "label": "90%"},
        ],
        "reason": "Direct comparison of two measured quantities.",
    }
    payload.update(overrides)
    return payload


def test_infographic_scene_normalizes_whitelisted_slash_kind():
    # Live gpt-4o regression: emitted kind="metric/pair" with bogus relation="contrast"
    scene = infographic.Scene.model_validate(
        _sample_scene_payload(kind="metric/pair", relation="contrast")
    )
    assert scene.kind == "metric"
    assert scene.relation == "pair"

    # Missing relation filled from whitelisted slash pair
    payload_no_relation = _sample_scene_payload(kind="contrast/pair")
    payload_no_relation.pop("relation")
    scene2 = infographic.Scene.model_validate(payload_no_relation)
    assert scene2.kind == "contrast"
    assert scene2.relation == "pair"

    # Valid relation for the kind is preserved
    scene3 = infographic.Scene.model_validate(
        _sample_scene_payload(kind="process/sequence", relation="parts")
    )
    assert scene3.kind == "process"
    assert scene3.relation == "parts"


@pytest.mark.parametrize(
    "bad_kind,relation",
    [
        ("bogus/pair", "pair"),
        ("metric/contrast", "pair"),
        ("contrast/sequence", "pair"),
        ("metric/pair/extra", "pair"),
    ],
)
def test_infographic_scene_rejects_non_whitelisted_slash_kind(bad_kind: str, relation: str):
    with pytest.raises(ValidationError):
        infographic.Scene.model_validate(_sample_scene_payload(kind=bad_kind, relation=relation))
