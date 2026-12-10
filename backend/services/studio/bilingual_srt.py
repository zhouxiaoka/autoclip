"""Bilingual SRT parsing and secondary-caption helpers built on languages.py.

Fixes D#855: when a user uploads a bilingual ``.srt`` file where each cue carries two
distinct-language lines (e.g. English + Chinese, Japanese + Chinese, Arabic + English),
split the cue cleanly into ``primary`` (``text``) and ``secondary`` (``source_text``)
instead of flattening both languages onto one garbled line.
"""
from __future__ import annotations

import re
from typing import Any, Sequence

from backend.services.studio.languages import (
    ARABIC_SCRIPT_RE,
    CJK_RE,
    CYRILLIC_RE,
    DEVANAGARI_RE,
    HANGUL_RE,
    KANA_RE,
    LATIN_RE,
    THAI_RE,
    get_language_spec,
)

# Strip basic SRT/ASS formatting tags only when measuring script composition.
_TAG_RE = re.compile(r'<[^<>]{1,64}>|\{[^{}]{1,64}\}')
_SPEAKER_PREFIX_RE = re.compile(r'^[\-\u2013\u2014]\s*')

_SCRIPT_MATCHERS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ('kana', KANA_RE),
    ('hangul', HANGUL_RE),
    ('cjk', CJK_RE),
    ('cyrillic', CYRILLIC_RE),
    ('arabic', ARABIC_SCRIPT_RE),
    ('devanagari', DEVANAGARI_RE),
    ('thai', THAI_RE),
    ('latin', LATIN_RE),
)


def dominant_script(line: str) -> str | None:
    """Return the dominant writing script for ``line``, or None if no letter characters exist.

    Japanese lines often mix kana and kanji (CJK); if kana is present, classify as ``kana``
    so Japanese + Chinese bilingual SRT cues are still recognized as distinct scripts.
    """
    cleaned = _TAG_RE.sub('', line or '')
    cleaned = _SPEAKER_PREFIX_RE.sub('', cleaned).strip()
    if not cleaned:
        return None
    counts: dict[str, int] = {}
    for name, pattern in _SCRIPT_MATCHERS:
        hits = len(pattern.findall(cleaned))
        if hits:
            counts[name] = hits
    if not counts:
        return None
    # Japanese text mixes kana and CJK kanji; kana presence distinguishes Japanese from Chinese.
    if counts.get('kana', 0) > 0:
        ja_total = counts['kana'] + counts.get('cjk', 0)
        latin_total = counts.get('latin', 0)
        if ja_total >= latin_total:
            return 'kana'
    if counts.get('hangul', 0) > 0:
        ko_total = counts['hangul'] + counts.get('cjk', 0)
        latin_total = counts.get('latin', 0)
        if ko_total >= latin_total:
            return 'hangul'
    return max(counts.items(), key=lambda item: item[1])[0]


def _join_block(lines: Sequence[str], script: str | None) -> str:
    """Join wrapped lines belonging to the same language block cleanly."""
    cleaned = [line.strip() for line in lines if line and line.strip()]
    if not cleaned:
        return ''
    if len(cleaned) == 1:
        return cleaned[0]
    if script in ('cjk', 'kana', 'thai'):
        return ''.join(cleaned)
    return ' '.join(cleaned)


def split_bilingual_srt_lines(raw_text: str) -> tuple[str, str | None]:
    """Split a multi-line SRT cue into ``(primary, secondary)`` when two distinct scripts appear.

    - Monolingual 1-line or wrapped multi-line cues return ``(raw_text.strip(), None)``
      so existing monolingual SRT handling stays 100% backward-compatible.
    - Bilingual 2-line cues (e.g. ``Hello world.\\n你好世界。``) return
      ``('Hello world.', '你好世界。')``.
    - Wrapped 3+ line bilingual cues with two contiguous script blocks (e.g. two lines of
      English followed by one line of Chinese) group each block cleanly.
    """
    stripped = (raw_text or '').strip()
    if not stripped or '\n' not in stripped:
        return stripped, None

    raw_lines = [line.strip() for line in stripped.splitlines() if line.strip()]
    if len(raw_lines) < 2:
        return stripped, None

    # Group consecutive lines by their dominant script.
    blocks: list[tuple[str | None, list[str]]] = []
    for line in raw_lines:
        script = dominant_script(line)
        if blocks and (script is None or blocks[-1][0] == script):
            blocks[-1][1].append(line)
        elif blocks and blocks[-1][0] is None:
            blocks[-1] = (script, [*blocks[-1][1], line])
        else:
            blocks.append((script, [line]))

    # Distinct bilingual cues form exactly 2 script blocks with different non-None scripts.
    # Japanese sentences frequently wrap between kanji-only lines ('cjk') and kana lines ('kana');
    # do not misclassify compatible Japanese script blocks as two different languages.
    if len(blocks) == 2 and blocks[0][0] and blocks[1][0] and blocks[0][0] != blocks[1][0]:
        if {blocks[0][0], blocks[1][0]} == {'cjk', 'kana'}:
            return stripped, None
        primary = _join_block(blocks[0][1], blocks[0][0])
        secondary = _join_block(blocks[1][1], blocks[1][0])
        if primary and secondary and primary != secondary:
            return primary, secondary

    return stripped, None


def has_bilingual_entries(entries: Sequence[dict[str, Any]]) -> bool:
    """Return True when parsed SRT entries contain bilingual ``source_text`` lines."""
    if not entries:
        return False
    bilingual_count = sum(
        1 for entry in entries
        if isinstance(entry, dict)
        and str(entry.get('source_text') or '').strip()
        and str(entry.get('source_text') or '').strip() != str(entry.get('text') or '').strip()
    )
    if bilingual_count == 0:
        return False
    # Single-cue files or >= 25% bilingual cues indicate an intentional bilingual SRT.
    return bilingual_count >= max(1, len(entries) // 4)


def cue_secondary_text(cue: Any) -> str:
    """Read the secondary (source/original) text from a PackagingCue or dict."""
    if isinstance(cue, dict):
        return str(cue.get('source_text') or cue.get('original') or '').strip()
    return str(getattr(cue, 'source_text', None) or getattr(cue, 'original', '') or '').strip()


def is_rtl_text(text: str, language_code: str | None = None) -> bool:
    """Return True when the text or its language spec uses right-to-left script."""
    if language_code:
        spec = get_language_spec(language_code)
        if spec and spec.rtl:
            return True
    return bool(ARABIC_SCRIPT_RE.search(text or ''))


def format_rtl_line(text: str, language_code: str | None = None) -> str:
    """Prefix RTL lines with Right-to-Left Mark (U+200F) so libass/browsers align punctuation."""
    if not text:
        return text
    if is_rtl_text(text, language_code) and not text.startswith('\u200f'):
        return '\u200f' + text
    return text


def preferred_font_for(language_code: str | None, fallback: str) -> str:
    """Consult languages.py font hints for a language, falling back to the renderer default."""
    if not language_code:
        return fallback
    spec = get_language_spec(language_code)
    if spec is None:
        return fallback
    # Keep the bundled Noto Sans SC Medium for CJK/default unless the language needs a
    # specialized script font (Arabic, Devanagari, Thai).
    if spec.script in ('arabic', 'devanagari', 'thai') and spec.font_hints:
        return spec.font_hints[0]
    return fallback
