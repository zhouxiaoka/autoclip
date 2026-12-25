"""Hindi titles: real letters, joined the way a reader expects, broken only between words."""
from __future__ import annotations

import io
import shutil
import subprocess
import unicodedata
from pathlib import Path

import pytest

pytest.importorskip("PIL")
from PIL import Image

from backend.services import publish_export
from backend.services.cover_brief_parts import typesetting
from backend.services.studio import (
    cover_design,
    devanagari,
    title_art,
    title_materials,
    titles,
)

needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="本机没有 ffmpeg")

SENTENCE = "श्रद्धा और आत्मज्ञान के बिना वास्तविक शांति नहीं मिलती है"
LONG_WORD = "आत्मसाक्षात्कार"

FACES = {
    "title_art": lambda text, size: title_art.font_for(text, size),
    "title_art_heavy": lambda text, size: title_art._anton_or_cjk_font(text, size),
    "cover": lambda text, size: cover_design._font(size, "Black", cover_design.font_for_text(text)),
    "cover_brief": lambda text, size: typesetting._font(
        typesetting._resolve_cover_font_path("bold_statement", False, text), size, "bold_statement"
    ),
}
WRAPPERS = {
    "title_art": lambda text, limit: title_art.lines_for(text, title_art.font_for(text, 100), limit * 100),
    "ffmpeg_title": lambda text, limit: titles.wrap_title(text, limit),
    "cover_brief": lambda text, limit: typesetting._wrap(text, title_art.font_for(text, 100), limit * 100, ""),
}


@pytest.fixture(params=FACES, ids=str)
def face(request):
    return FACES[request.param]


@pytest.fixture(params=WRAPPERS, ids=str)
def wrap(request):
    return WRAPPERS[request.param]


@pytest.mark.parametrize("text", ["भक्ति की शक्ति", "AI से पैसे कैसे कमाएँ?"])
def test_face_has_every_letter_of_a_hindi_title(face, text):
    # Hindi titles mix in Latin words all the time, so the face needs both scripts.
    assert not cover_design.missing_glyphs(face(text, 64), text)


@needs_ffmpeg
def test_other_scripts_in_a_hindi_title_keep_their_letters(face):
    # One face serves the whole title, so it also gets its Chinese or Russian line, or a line with both.
    font = face("भक्ति", 200)
    assert not cover_design.missing_glyphs(font, "भक्ति 中文 Почему")
    assert bytes(font.getmask("中文")) != bytes(font.getmask("国家"))
    assert bytes(font.getmask("भक्ति 中文")) != bytes(font.getmask("भक्ति 国家"))
    # They stand on the same baseline and take up the room they are drawn in.
    assert font.getbbox("Н")[3] == pytest.approx(font.getbbox("H")[3], abs=3)
    # И followed by a separate breve is the same letter as Й.
    assert bytes(font.getmask("भक्ति И\u0306")) == bytes(font.getmask("भक्ति Й"))
    assert bytes(font.getmask("И\u0306")) == bytes(font.getmask("Й"))
    left, _, right, _ = font.getbbox("भक्ति 中文")
    assert font.getlength("भक्ति 中文") == pytest.approx(right - left, abs=30)


@needs_ffmpeg
def test_conjunct_is_joined_without_a_visible_halant(face):
    # An unjoined क् + त hangs a halant about 50 px below the baseline that म sits on; the joined form dips 5 px.
    font = face("शक्ति", 200)
    assert font.getbbox("शक्ति")[3] <= font.getbbox("म")[3] + 10


@needs_ffmpeg
def test_short_i_is_drawn_before_its_consonant(face):
    # कि is stored as क + ि but written with the upright of ि first.
    mask = title_materials.glyph_mask("कि", face("कि", 200))
    left = mask.crop((0, 0, mask.width // 4, mask.height)).point(lambda p: 255 * (p > 127))
    columns = [left.crop((x, 0, x + 1, left.height)).histogram()[255] for x in range(left.width)]
    assert max(columns) > 0.7 * mask.height


@needs_ffmpeg
def test_joined_word_is_measured_as_wide_as_it_is_drawn(face):
    # Titles are centred with getlength; the unjoined letters are visibly wider than the joined word.
    font = face("विद्यार्थी", 200)
    left, _, right, _ = font.getbbox("विद्यार्थी")
    assert font.getlength("विद्यार्थी") == pytest.approx(right - left, abs=24)


@needs_ffmpeg
def test_text_after_a_highlighted_word_keeps_its_leading_space(face):
    # Covers draw the rest of a line as its own piece, starting with the space; libass trims that space.
    font = face(" शक्ति", 200)
    assert font.getbbox(" शक्ति")[0] == pytest.approx(font.getbbox("शक्ति")[0] + font.getlength(" "), abs=2)


@needs_ffmpeg
@pytest.mark.parametrize("style, version", [
    ("comic", 1), ("neon", 1), ("arena", 1), ("editorial", 2),
    ("pixel", 3), ("frosted", 3), ("comic", 5), ("arena", 6), ("pixel", 6), ("frosted", 6),
])
def test_title_art_draws_letters_not_boxes(style, version):
    # Both words have five code points: as boxes they would be the same picture.
    first, second = (title_art.png_bytes(word, style, 540, 960, version=version) for word in ("भक्ति", "शक्ति"))
    assert first != second


@needs_ffmpeg
def test_local_cover_draws_letters_not_boxes():
    frame = io.BytesIO()
    Image.new("RGB", (640, 360), (40, 40, 40)).save(frame, format="JPEG")
    first, second = (
        cover_design.design(frame.getvalue(), width=540, height=960, title_lines=[word]) for word in ("भक्ति", "शक्ति")
    )
    assert first != second


def _burned_title(kind: str, text: str, folder) -> Image.Image:
    """Bright pixels of one frame with `text` burned in by the FFmpeg title path `kind`."""
    if kind == "export":
        path = folder / "title.txt"
        path.write_text(text, encoding="utf-8")
        graph, last = publish_export._build_filter(
            publish_export.ExportRequest("p", "c", layout="none"), {"layout": "none"}, None, path,
            publish_export.resolve_cjk_font(),
        )
    else:
        parts, last = titles.template_filters(text, kind, 540, 960, folder, None, "0:v", 4)
        graph = ";".join(parts)
    pixels = subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=black:s=540x960:r=1:d=1", "-filter_complex", graph,
         "-map", f"[{last}]", "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "gray", "-"],
        capture_output=True, check=True,
    ).stdout
    # Right of the card's green edge, only the letters are this bright.
    return Image.frombytes("L", (540, 960), pixels).crop((54, 0, 540, 960)).point(lambda p: 255 * (p > 200))


@needs_ffmpeg
@pytest.mark.parametrize("kind", ["card", "impact", "export"])
def test_ffmpeg_title_draws_letters_not_boxes(tmp_path, kind):
    first, second = (_burned_title(kind, word, tmp_path) for word in ("भक्ति", "शक्ति"))
    assert first.getbbox() and first.tobytes() != second.tobytes()


@needs_ffmpeg
@pytest.mark.parametrize("kind", ["card", "impact", "export"])
def test_ffmpeg_title_joins_hindi_after_a_latin_word(tmp_path, kind):
    # drawtext picks one script per line from its first letter, so "AI" used to switch the joining off.
    joined, plain = (_burned_title(kind, text, tmp_path).getbbox() for text in ("AI शक्ति", "AI मम"))
    assert joined[3] <= plain[3] + 4


@pytest.mark.parametrize("limit", [7, 9, 12])
def test_hindi_title_breaks_only_between_words(wrap, limit):
    lines = wrap(SENTENCE, limit)
    assert len(lines) > 1
    assert " ".join(lines).split() == SENTENCE.split()


def test_word_wider_than_the_line_breaks_between_syllables():
    for lines in (
        title_art.lines_for(LONG_WORD, title_art.font_for(LONG_WORD, 100), 260),
        titles.wrap_title(LONG_WORD, 4),
    ):
        assert len(lines) > 1 and "".join(lines) == LONG_WORD
        assert not any(unicodedata.category(line[0]).startswith("M") for line in lines)
        assert not any(line.endswith("\u094d") for line in lines[:-1])


def test_title_is_still_drawn_when_ffmpeg_cannot_shape_it(monkeypatch, caplog):
    monkeypatch.setattr(devanagari, "get_ffmpeg_path", lambda: "no-such-ffmpeg")
    devanagari._ink.cache_clear()
    devanagari._advance.cache_clear()
    image = title_art.artwork("भक्ति की शक्ति", "comic", 540, 960, version=6)
    assert image.getbbox()
    assert "without joined letters" in caplog.text


@needs_ffmpeg
def test_relative_ffmpeg_path_still_joins_letters(monkeypatch, caplog):
    # AUTOCLIP_FFMPEG_PATH=./bin/ffmpeg is relative to where the app runs.
    ffmpeg = Path(shutil.which("ffmpeg"))
    monkeypatch.chdir(ffmpeg.parent)
    monkeypatch.setattr(devanagari, "get_ffmpeg_path", lambda: f"./{ffmpeg.name}")
    devanagari._ink.cache_clear()
    font = devanagari.ShapedFont(200)
    assert font.getbbox("शक्ति")[3] <= font.getbbox("म")[3] + 10
    assert "without joined letters" not in caplog.text
