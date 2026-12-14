"""Local covers draw titles in scripts the bundled Noto Sans SC lacks (Hangul, Latin-Extended) with a system face."""
from __future__ import annotations

import io
from pathlib import Path

import pytest

PIL = pytest.importorskip("PIL")
from PIL import Image, ImageFont

from backend.services.cover_brief_parts import typesetting
from backend.services.studio import cover_design


def _hangul_face() -> Path | None:
    for candidate in cover_design.FALLBACK_FONTS:
        path = Path(candidate)
        if path.is_file():
            try:
                if not cover_design.missing_glyphs(ImageFont.truetype(str(path), 32), "한글"):
                    return path
            except OSError:
                continue
    return None


def test_bundled_font_lacks_hangul():
    # Why the fallback exists: the bundled face renders Hangul as .notdef boxes.
    assert cover_design.missing_glyphs(ImageFont.truetype(str(cover_design.FONT), 32), "무료가 유료를 이겼다")


def test_font_for_text_keeps_bundled_face_for_chinese_and_latin():
    assert cover_design.font_for_text("免费开源 Transcribe 2") == cover_design.FONT


def test_font_for_text_falls_back_to_a_face_with_hangul(monkeypatch, tmp_path):
    face = _hangul_face()
    if face is None:
        pytest.skip("no Hangul-capable system font on this machine")
    monkeypatch.setattr(cover_design, "FALLBACK_FONTS", (str(tmp_path / "missing.ttf"), str(face)))
    chosen = cover_design.font_for_text("무료가 유료를 이겼다")
    assert chosen == face
    assert not cover_design.missing_glyphs(ImageFont.truetype(str(chosen), 32), "무료가 유료를 이겼다")


def test_font_for_text_without_any_fallback_keeps_bundled_face(monkeypatch, tmp_path):
    monkeypatch.setattr(cover_design, "FALLBACK_FONTS", (str(tmp_path / "missing.ttf"),))
    assert cover_design.font_for_text("한글 제목") == cover_design.FONT


def test_design_uses_hangul_face_for_korean_title(monkeypatch):
    face = _hangul_face()
    if face is None:
        pytest.skip("no Hangul-capable system font on this machine")
    used: list[Path | None] = []
    real_font = cover_design._font
    monkeypatch.setattr(
        cover_design,
        "_font",
        lambda size, weight, path=None: used.append(path) or real_font(size, weight, path),
    )
    frame = io.BytesIO()
    Image.new("RGB", (1920, 1080), (40, 40, 40)).save(frame, format="JPEG")
    out = cover_design.design(frame.getvalue(), width=1080, height=1920, title_lines=["무료가 유료를", "이겼다"])
    assert out[:2] == b"\xff\xd8"
    assert used and all(path == face for path in used)


def test_font_for_text_and_typesetting_cover_latin_extended_and_hangul():
    """Unified contract: PR #1114 (Lithuanian/Polish Latin-Extended) and PR #1109 (Hangul)
    both resolve to system faces without .notdef tofu boxes in cover_design and cover_brief typesetting."""
    for sample in ("ĄČĘĖĮŠŲŽ ąčęėįšųž", "ŁŃŚŹŻ łńśźż"):
        chosen = cover_design.font_for_text(sample)
        assert not cover_design.missing_glyphs(ImageFont.truetype(str(chosen), 32), sample)
        resolved = typesetting._resolve_cover_font_path("bold_statement", False, sample)
        assert not cover_design.missing_glyphs(ImageFont.truetype(str(resolved), 32), sample)

    face = _hangul_face()
    if face is not None:
        resolved_ko = typesetting._resolve_cover_font_path("bold_statement", False, "무료가 유료를 이겼다")
        assert not cover_design.missing_glyphs(ImageFont.truetype(str(resolved_ko), 32), "무료가 유료를 이겼다")
