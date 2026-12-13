"""Regression tests for Wave 6 PR B (P1-1 through P1-5 live bugs & stability)."""
from __future__ import annotations

import errno
import re
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.api.v1 import studio as studio_api
from backend.api.v1.studio_routes import editor_export
from backend.core import database
from backend.services.studio import cover_design, packaging_render
from backend.services.studio.models import Packaging, Scene

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_p1_1_cover_design_falls_back_for_lithuanian_and_polish_latin_extended():
    """GitHub #1111: Lithuanian/Polish Latin Extended-A characters must not render as .notdef tofu boxes."""
    lithuanian = "ĄČĘĖĮŠŲŽ ąčęėįšųž"
    polish = "ŁŃŚŹŻ łńśźż"
    f_lt = cover_design._font(48, "Black", lithuanian)
    f_pl = cover_design._font(48, "Bold", polish)
    assert cover_design._missing_glyphs(f_lt, lithuanian) is False
    assert cover_design._missing_glyphs(f_pl, polish) is False


def test_p1_2_studio_download_link_handles_http_404_and_empty_media_with_reexport_guidance():
    """Sentry AUTOCLIP-FRONTEND-X: http_404/empty_media shows re-export guidance without Sentry spam."""
    tsx = (REPO_ROOT / "frontend" / "src" / "features" / "studio" / "StudioDownloadLink.tsx").read_text(encoding="utf-8")
    assert "code === 'http_404' || code === 'empty_media'" in tsx
    assert "成片尚未完成或不存在，请返回项目重新导出" in tsx


def test_p1_3_sqlite_transient_busy_code_and_project_or_404_short_retry(monkeypatch):
    """Sentry PYTHON-FASTAPI-AM: transient SQLite busy/lock errors retry briefly in project_or_404."""
    busy_err = sqlite3.OperationalError("database is busy")
    assert database.is_transient_sqlite_operational_error(busy_err) is True

    calls = {"n": 0, "rollbacks": 0}
    fake_project = SimpleNamespace(id="proj-am")

    class _FakeQuery:
        def filter(self, *_args):
            return self

        def first(self):
            calls["n"] += 1
            if calls["n"] < 3:
                raise sqlite3.OperationalError("database is locked")
            return fake_project

    class _FakeSession:
        def query(self, *_args):
            return _FakeQuery()

        def rollback(self):
            calls["rollbacks"] += 1

    monkeypatch.setattr(studio_api, "call", lambda _fn, *_a, **_k: None)
    result = studio_api.project_or_404("proj-am", _FakeSession())  # type: ignore[arg-type]
    assert result is fake_project
    assert calls["n"] == 3
    assert calls["rollbacks"] == 2


def test_p1_4_clean_source_export_fails_fast_with_enospc_when_disk_critically_low(monkeypatch, tmp_path: Path):
    """P1-4 render/disk: _render_clean_source_mp4 rejects critically low free disk before invoking FFmpeg."""
    import shutil

    monkeypatch.setattr(
        shutil,
        "disk_usage",
        lambda _p: SimpleNamespace(total=10**9, used=999_000_000, free=5 * 1024 * 1024),
    )
    src = tmp_path / "src.mp4"
    src.write_bytes(b"src")
    with pytest.raises(OSError) as exc_info:
        editor_export._render_clean_source_mp4(src, [Scene(id="s1", start=0.0, end=10.0)], tmp_path / "out.mp4")
    assert exc_info.value.errno == errno.ENOSPC


def test_p1_5_podcast_en_non_overlapping_cues_and_cinema_letterbox_bounded_caption_box():
    """GitHub #1103 (podcast_en overlap) & #1098 (cinema_letterbox caption clipping)."""
    # 1. #1103: Overlapping adjacent cues in podcast_en must be clamped so Dialogue lines never overlap
    cues = [
        {"start": 1.0, "end": 4.2, "text": "First sentence overlaps the next cue here"},
        {"start": 3.0, "end": 6.0, "text": "Second sentence starts before first ended"},
    ]
    pkg = Packaging(
        template="podcast_en",
        audience_language="en",
        source_language="en",
        style="cinematic",
        cues=cues,
    )
    ass = packaging_render.scene_ass(pkg, [Scene(id="s1", start=0.0, end=8.0)], 0)
    layer2 = [line for line in ass.splitlines() if line.startswith("Dialogue: 2,")]
    assert len(layer2) >= 2

    def _parse_ass_ts(raw: str) -> float:
        h, m, s = raw.split(":")
        return int(h) * 3600 + int(m) * 60 + float(s)

    spans = []
    for line in layer2:
        parts = line.split(",", 9)
        spans.append((_parse_ass_ts(parts[1]), _parse_ass_ts(parts[2])))
    spans.sort()
    for (s1, e1), (s2, e2) in zip(spans, spans[1:]):
        assert e1 <= s2 + 0.02, f"Overlapping podcast_en Dialogue lines: ({s1}, {e1}) vs ({s2}, {e2})"

    # 2. #1098: cinema letterbox #cap must be bounded above #brand with overflow hidden & line-clamp
    css = (REPO_ROOT / "backend" / "assets" / "templates" / "cinema" / "style.css").read_text(encoding="utf-8")
    assert re.search(r"#cap\s*\{[^}]*bottom:\s*68px", css, re.S)
    assert re.search(r"#cap\s*\{[^}]*overflow:\s*hidden", css, re.S)
    assert "-webkit-line-clamp: 2" in css
