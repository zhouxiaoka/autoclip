"""Regression tests verifying portable Python (no numpy / Pillow) safety for editorial_v2 and automotion."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]


def _run_without_numpy(code: str, extra_env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    """Execute *code* in a fresh Python subprocess where importing numpy raises ModuleNotFoundError."""
    prelude = """
import sys
from importlib.abc import MetaPathFinder

class _BlockOptionalDeps(MetaPathFinder):
    def find_spec(self, fullname, path, target=None):
        root = fullname.split('.')[0]
        if root in {'numpy', 'PIL'}:
            raise ModuleNotFoundError(f"No module named '{root}'")
        return None

sys.meta_path.insert(0, _BlockOptionalDeps())
"""
    env = {**os.environ, "PYTHONPATH": str(_REPO_ROOT), **(extra_env or {})}
    return subprocess.run(
        [sys.executable, "-c", prelude + "\n" + code],
        capture_output=True,
        text=True,
        env=env,
        timeout=30,
        check=False,
    )


def test_editorial_v2_imports_and_runs_without_numpy(tmp_path: Path) -> None:
    """Portable Python without numpy must import editorial_v2, build discourse docs, and run find_editorial_clips."""
    dummy_video = tmp_path / "sample.mp4"
    dummy_video.write_bytes(b"fake-mp4")
    script = f"""
import json
from pathlib import Path
import backend.pipeline.editorial_v2 as ev2
from backend.pipeline.editorial_v2.discourse_index import (
    _extract_6d_acoustic_features,
    build_discourse_document,
    build_voice_valley_index,
)
from backend.pipeline.editorial_v2.engine import find_editorial_clips

assert ev2.discourse_index.np is None
valleys, bgm_ratio, pcm = build_voice_valley_index(Path({str(dummy_video)!r}))
assert valleys == [] and bgm_ratio == 0.0 and pcm is None
assert _extract_6d_acoustic_features(None, 0.0, 5.0) is None

subtitles = [
    {{"index": 1, "start_time": "00:00:00,000", "end_time": "00:00:06,000", "text": "Why do so many AI products fail in their first week?"}},
    {{"index": 2, "start_time": "00:00:06,200", "end_time": "00:00:18,000", "text": "Because they force heavy setup walls before the user gets a single useful result."}},
    {{"index": 3, "start_time": "00:00:18,300", "end_time": "00:00:32,000", "text": "When we removed the upfront install gate, completion jumped immediately."}},
    {{"index": 4, "start_time": "00:00:32,400", "end_time": "00:00:46,000", "text": "That single change taught us to optimize for first-minute clarity above everything else."}},
]

doc = build_discourse_document(subtitles, video_path=Path({str(dummy_video)!r}))
assert len(doc.rows) == 4
assert isinstance(doc.valleys, tuple)

def _fake_llm(prompt: str, payload: dict):
    return json.dumps({{
        "clips": [{{
            "title": "Why AI Products Fail Early",
            "reason": "Clear question and complete takeaway.",
            "start_row": 0,
            "end_row": 3,
            "start_quote": "Why do so many AI products fail",
            "end_quote": "above everything else.",
            "score": 0.92,
        }}]
    }})

clips = find_editorial_clips(
    subtitles,
    _fake_llm,
    video_path=Path({str(dummy_video)!r}),
)
assert len(clips) >= 1
assert clips[0].get("editorial_v2", {{}}).get("verified") is True
print(json.dumps({{"rows": len(doc.rows), "clips": len(clips), "title": clips[0].get("generated_title") or clips[0].get("title") or ""}}))
"""
    proc = _run_without_numpy(script, extra_env={"AUTOCLIP_DATA_DIR": str(tmp_path / "data")})
    assert proc.returncode == 0, f"editorial_v2 failed without numpy:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    payload = json.loads(proc.stdout.strip().splitlines()[-1])
    assert payload["rows"] == 4
    assert payload["clips"] >= 1


def test_automotion_studio_bridge_fails_safe_without_numpy(tmp_path: Path) -> None:
    """When numpy/PIL are absent on portable Python, studio_bridge must import cleanly and fall back silently."""
    video = tmp_path / "clean_template.mp4"
    video.write_bytes(b"CLEAN-TEMPLATE-MP4-BYTES")
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)

    script = f"""
import json
from pathlib import Path
from backend.services import labs_settings
from backend.services.studio.automotion.studio_bridge import apply_automotion_post_packaging

target = Path({str(video)!r})

# 1. Disabled: returns immediately with zero fallback
labs_settings.save_settings(labs_settings.LabsSettings(automotion_enabled=False))
out_disabled, meta_disabled = apply_automotion_post_packaging(target, None)
assert out_disabled == target
assert meta_disabled == {{"automotion_enabled": False, "automotion_fallback": False}}
assert target.read_bytes() == b"CLEAN-TEMPLATE-MP4-BYTES"

# 2. Enabled without numpy/PIL: must NOT raise; must return automotion_fallback=True and preserve clean MP4
labs_settings.save_settings(labs_settings.LabsSettings(automotion_enabled=True))
out_enabled, meta_enabled = apply_automotion_post_packaging(target, None)
assert out_enabled == target
assert meta_enabled == {{"automotion_enabled": True, "automotion_fallback": True}}
assert target.read_bytes() == b"CLEAN-TEMPLATE-MP4-BYTES"

print(json.dumps({{"disabled": meta_disabled, "enabled": meta_enabled}}))
"""
    proc = _run_without_numpy(script, extra_env={"AUTOCLIP_DATA_DIR": str(data_dir)})
    assert proc.returncode == 0, f"studio_bridge failed without numpy:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    payload = json.loads(proc.stdout.strip().splitlines()[-1])
    assert payload["enabled"] == {"automotion_enabled": True, "automotion_fallback": True}
