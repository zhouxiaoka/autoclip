"""Cross-platform CJK/Latin font loader & word-aware wrapper (lazy Pillow import)."""
from __future__ import annotations

from typing import Any

_FONT_CANDIDATES_BOLD = (
    "/System/Library/Fonts/PingFang.ttc",
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
    "C:/Windows/Fonts/msyhbd.ttc",
    "C:/Windows/Fonts/msyh.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
)
_FONT_CANDIDATES_REG = (
    "/System/Library/Fonts/PingFang.ttc",
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
    "C:/Windows/Fonts/msyh.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
)


def load_font(size: int, *, bold: bool = False) -> Any:
    from PIL import ImageFont  # noqa: PLC0415 - lazy optional runtime

    candidates = _FONT_CANDIDATES_BOLD if bold else _FONT_CANDIDATES_REG
    for path in candidates:
        try:
            idx = 2 if (bold and path.endswith("PingFang.ttc")) else 0
            return ImageFont.truetype(path, size=size, index=idx)
        except Exception:
            try:
                return ImageFont.truetype(path, size=size)
            except Exception:
                continue
    return ImageFont.load_default()


def wrap_text(text: str, font: Any, max_width: int) -> list[str]:
    """Word-aware wrapping for Latin text, character-aware wrapping for CJK text."""
    lines: list[str] = []
    for paragraph in str(text or "").split("\n"):
        if not paragraph:
            continue
        tokens: list[str] = []
        buf = ""
        for ch in paragraph:
            if ord(ch) < 128 and ch != " ":
                buf += ch
            elif ch == " ":
                if buf:
                    tokens.append(buf + " ")
                    buf = ""
                elif tokens:
                    tokens[-1] += " "
            else:
                if buf:
                    tokens.append(buf)
                    buf = ""
                tokens.append(ch)
        if buf:
            tokens.append(buf)

        cur = ""
        for tok in tokens:
            candidate = cur + tok
            if font.getlength(candidate.rstrip()) <= max_width or not cur:
                cur = candidate
            else:
                lines.append(cur.rstrip())
                cur = tok.lstrip()
        if cur.strip():
            lines.append(cur.rstrip())
    return lines
