"""Devanagari (Hindi, Marathi, Nepali) text for titles and covers.

Pillow joins and reorders these letters only when it can load the optional FriBiDi library. Without it
भक्ति comes out misspelled: a visible halant, and the short i after its consonant instead of before.
libass already shapes the captions, so ``ShapedFont`` has it draw title text too.
"""
from __future__ import annotations

import logging
import math
import re
import subprocess
import tempfile
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from backend.core.subprocess_safe import run_subprocess
from backend.utils.ffmpeg_utils import get_ffmpeg_path

logger = logging.getLogger(__name__)

FONT = Path(__file__).resolve().parents[2] / 'assets' / 'fonts' / 'NotoSansDevanagari-Bold.ttf'
# Regex for one unbroken run of Devanagari; the joiners U+200C/U+200D may sit inside a word.
WORD = r'[\u0900-\u097F\u200c\u200d]+'
_LETTER = re.compile(r'[\u0900-\u097F]')
_SYLLABLE = re.compile(
    r'.(?:\u094d[\u200c\u200d]?[\u0915-\u0939\u0958-\u095f]'
    r'|[\u0900-\u0903\u093a-\u093c\u093e-\u094f\u0951-\u0957\u0962\u0963\u200c\u200d])*'
)


def has_devanagari(text: str) -> bool:
    return bool(_LETTER.search(text or ''))


def syllables(text: str) -> list[str]:
    """Pieces a line may break between: a consonant cluster keeps its vowel signs; other scripts split per character."""
    return _SYLLABLE.findall(text)


class ShapedFont(ImageFont.FreeTypeFont):
    """``FONT`` with joined Devanagari, for any Pillow call that takes a font. Knows the 'la' and 'lt' anchors."""

    def __init__(self, size: float):
        super().__init__(str(FONT), size)

    def getlength(self, text, *args, **kwargs):
        if not _needs_shaping(text):
            return super().getlength(text, *args, **kwargs)
        try:
            # Letters never join across a space, so each word is measured once and reused at every size.
            return sum(
                _advance(part) * self.size if _needs_shaping(part) else super(ShapedFont, self).getlength(part)
                for part in re.split(r'(\s+)', text)
            )
        except (OSError, subprocess.SubprocessError) as error:
            _warn_unshaped(error)
            return super().getlength(text, *args, **kwargs)

    def getbbox(self, text, mode='', direction=None, features=None, language=None, stroke_width=0, anchor=None):
        if not _needs_shaping(text):
            return super().getbbox(text, mode, direction, features, language, stroke_width, anchor)
        mask, (left, top) = self.getmask2(text, mode, stroke_width=stroke_width, anchor=anchor)
        return left, top, left + mask.size[0], top + mask.size[1]

    def getmask2(self, text, mode='', direction=None, features=None, language=None, stroke_width=0, anchor=None,
                 *args, **kwargs):
        if _needs_shaping(text):
            try:
                word = text.lstrip()  # libass trims a leading space
                mask, left, top = _ink(word, self.size, stroke_width)
                left += round(super().getlength(text[:-len(word)]))
                return mask.im, (left, -math.ceil(stroke_width) if anchor == 'lt' else top + self.getmetrics()[0])
            except (OSError, subprocess.SubprocessError) as error:
                _warn_unshaped(error)
        return super().getmask2(text, mode, direction, features, language, stroke_width, anchor, *args, **kwargs)


def save_title(lines: list[str], size: int, path: Path, *, fill: str, stroke: int, stroke_fill: str,
               shadow: int = 0, padding: int = 0, background=(0, 0, 0, 0)) -> int:
    """Write `lines` as a transparent PNG for FFmpeg to overlay; returns the margin around the text.

    drawtext shapes a whole line by the script of its first letter, so "AI से भक्ति" came out unjoined.
    """
    face = ShapedFont(size)
    margin = padding + stroke + shadow
    line_height = sum(face.getmetrics())
    width = math.ceil(max(face.getlength(line) for line in lines)) + 2 * margin
    image = Image.new('RGBA', (width, line_height * len(lines) + 2 * margin), background)
    draw = ImageDraw.Draw(image)
    for row, line in enumerate(lines):
        y = margin + row * line_height
        if shadow:
            draw.text((margin, y + shadow), line, font=face, fill=stroke_fill, stroke_width=stroke, stroke_fill=stroke_fill)
        draw.text((margin, y), line, font=face, fill=fill, stroke_width=stroke, stroke_fill=stroke_fill)
    image.save(path)
    return margin


def _needs_shaping(text: str) -> bool:
    return len(text) > 1 and has_devanagari(text)


def _warn_unshaped(error: Exception) -> None:
    logger.warning('Hindi title drawn without joined letters, ffmpeg/libass failed: %s', type(error).__name__)


@lru_cache(maxsize=1024)
def _advance(word: str) -> float:
    """Pen advance of `word` in ems: how far it pushes a bar drawn right after it."""
    size = 200
    bar, bar_left, _ = _ink('|', size)
    both, left, _ = _ink(word + '|', size)
    return (left + both.width - bar_left - bar.width) / size


@lru_cache(maxsize=128)
def _ink(text: str, size: float, stroke: float = 0) -> tuple[Image.Image, int, int]:
    """Cropped coverage mask of `text`, and where its corner sits relative to the pen start on the baseline."""
    from backend.services.studio.packaging_render import _esc

    # libass sizes a face by OS/2 winAscent + winDescent and Pillow by the em; these are FONT's values in ems.
    ascent, line_height = 1.348, 1.906
    pad = math.ceil(size + stroke)
    width = math.ceil(ImageFont.truetype(str(FONT), size).getlength(text)) + 2 * pad
    height = math.ceil(size * line_height) + 2 * pad
    script = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 2
ScaledBorderAndShadow: yes
YCbCr Matrix: None

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, OutlineColour, Bold, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: T,Noto Sans Devanagari,{size * line_height:.3f},&H00FFFFFF,&H00FFFFFF,-1,1,{stroke},0,7,0,0,0,1

[Events]
Format: Layer, Start, End, Style, Text
Dialogue: 0,0:00:00.00,0:00:09.00,T,{{\\pos({pad},{pad})}}{_esc(text)}
"""
    with tempfile.TemporaryDirectory(prefix='ac-title-', ignore_cleanup_errors=True) as folder:
        # A folder with one font: libass loads every file in fontsdir, and ours hold 60 MB of CJK faces.
        (Path(folder) / FONT.name).write_bytes(FONT.read_bytes())
        (Path(folder) / 'title.ass').write_text(script, encoding='utf-8')
        pixels = run_subprocess(
            [get_ffmpeg_path(), '-v', 'error', '-f', 'lavfi', '-i', f'color=black:s={width}x{height}:r=1:d=1,format=rgb24',
             '-vf', 'ass=title.ass:fontsdir=.', '-frames:v', '1', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-'],
            timeout=30, check=True, cwd=folder, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        ).stdout
    mask = Image.frombytes('RGB', (width, height), pixels).getchannel('G')
    box = mask.getbbox() or (pad, pad, pad + 1, pad + 1)
    return mask.crop(box), box[0] - pad, box[1] - pad - round(size * ascent)
