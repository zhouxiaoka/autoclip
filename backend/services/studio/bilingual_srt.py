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

# High-signal diacritic and function-word markers for Latin-script languages in languages.py
# so bilingual SRTs pairing two Latin languages (e.g. EN+ES, EN+FR, EN+DE, EN+PT, EN+VI)
# split cleanly without false positives on monolingual wrapped sentences.
_LATIN_WORD_RE = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿĀ-žḀ-ỿ']+")
_LATIN_DIACRITIC_MARKERS: dict[str, re.Pattern[str]] = {
    'es': re.compile(r'[¿¡ñÑ]'),
    'pt': re.compile(r'[ãõÃÕ]'),
    'fr': re.compile(r'[œæŒÆêëîïûùàâç]'),
    'de': re.compile(r'[ßäöüÄÖÜ]'),
    'vi': re.compile(r'[ăâđêôơưĂÂĐÊÔƠƯạảấầẩẫậắằẳẵặẹẻẽếềểễệỉịọỏốồổỗộớờởỡợụủứừửữựỳỷỹỵ]'),
    'tr': re.compile(r'[ğışİĞŞ]'),
    'pl': re.compile(r'[ąćęłńóśźżĄĆĘŁŃÓŚŹŻ]'),
}
_LATIN_STOPWORDS: dict[str, frozenset[str]] = {
    'en': frozenset({'the', 'and', 'is', 'are', 'you', 'we', 'to', 'of', 'that', 'this', 'for', 'with', 'welcome', 'hello', 'today', 'our', 'your', 'not', 'but', 'have', 'from', 'they', 'what', 'about'}),
    'es': frozenset({'el', 'la', 'los', 'las', 'que', 'de', 'en', 'es', 'por', 'para', 'con', 'una', 'un', 'todos', 'hola', 'bienvenidos', 'hoy', 'como', 'pero', 'más', 'está', 'son', 'del', 'al', 'nosotros'}),
    'pt': frozenset({'o', 'a', 'os', 'as', 'que', 'de', 'em', 'para', 'com', 'uma', 'um', 'não', 'olá', 'bem', 'hoje', 'como', 'mas', 'mais', 'está', 'são', 'dos', 'das', 'você', 'nós'}),
    'fr': frozenset({'le', 'la', 'les', 'des', 'est', 'que', 'dans', 'pour', 'avec', 'une', 'bonjour', 'bienvenue', 'nous', 'vous', 'mais', 'plus', 'sont', 'pas', 'tout', 'sur', 'cette'}),
    'de': frozenset({'der', 'die', 'das', 'und', 'ist', 'nicht', 'ein', 'eine', 'mit', 'für', 'wir', 'sie', 'ich', 'hallo', 'willkommen', 'heute', 'aber', 'auch', 'von', 'auf', 'sind'}),
    'it': frozenset({'il', 'lo', 'la', 'gli', 'che', 'di', 'per', 'con', 'una', 'ciao', 'benvenuti', 'oggi', 'non', 'sono', 'come', 'anche', 'questo', 'tutti', 'della', 'nel'}),
    'nl': frozenset({'de', 'het', 'een', 'en', 'van', 'ik', 'te', 'dat', 'die', 'niet', 'zijn', 'voor', 'met', 'welkom', 'hallo', 'vandaag', 'wij', 'maar', 'ook', 'aan'}),
    'pl': frozenset({'i', 'w', 'nie', 'na', 'do', 'to', 'że', 'się', 'jest', 'jak', 'dla', 'witamy', 'cześć', 'dzisiaj', 'ale', 'czy', 'przez', 'tylko'}),
    'tr': frozenset({'ve', 'bir', 'bu', 'da', 'de', 'için', 'ile', 'ne', 'var', 'merhaba', 'hoş', 'geldiniz', 'bugün', 'ama', 'çok', 'daha', 'olarak'}),
    'id': frozenset({'dan', 'yang', 'di', 'ini', 'itu', 'untuk', 'dengan', 'tidak', 'dari', 'selamat', 'datang', 'halo', 'hari', 'kita', 'kami', 'tetapi', 'juga'}),
}

# Several words and letters above belong to more languages than the one that lists them: ``a`` and
# ``do`` are English, ``un`` is French, ``ó`` is Spanish. These are the missing owners. Whole-file
# evidence counts them for every owner, so a common word cannot point away from its own language.
_LATIN_SHARED_WORDS: dict[str, str] = {
    'en': 'a al as com come dan die do i met per plus pour son van',
    'es': 'a come da di dos lo mas o os sur te van',
    'pt': 'da do na por te todos',
    'fr': 'a as de en il ne non os son te un',
    'de': 'da des es na nie per plus um',
    'it': 'a al da del i le ne o te un',
    'nl': 'al dan is na of per we',
    'pl': 'a o te',
    'tr': 'o para son',
}
_LATIN_SHARED_LETTERS: dict[str, str] = {
    'es': 'óü', 'pt': 'àâçêóô', 'fr': 'ôü', 'it': 'àóù', 'nl': 'ëïöü', 'tr': 'âçîöü', 'vi': 'àãóõù',
}
_LATIN_VOCABULARY = {
    lang: vocab.union(_LATIN_SHARED_WORDS.get(lang, '').split()) for lang, vocab in _LATIN_STOPWORDS.items()
}
# One matching word can be a name or a loanword.
_MIN_LATIN_EVIDENCE = 2


def _latin_sublanguage(line: str) -> str | None:
    """Identify the likely Latin-script language for ``line`` when strong markers exist."""
    cleaned = _TAG_RE.sub('', line or '')
    cleaned = _SPEAKER_PREFIX_RE.sub('', cleaned).strip()
    if not cleaned:
        return None
    words = [w.casefold() for w in _LATIN_WORD_RE.findall(cleaned)]
    if not words:
        return None
    scores: dict[str, int] = {}
    for lang, pattern in _LATIN_DIACRITIC_MARKERS.items():
        if pattern.search(cleaned):
            scores[lang] = scores.get(lang, 0) + 3
    for lang, vocab in _LATIN_STOPWORDS.items():
        hits = sum(1 for w in words if w in vocab)
        if hits:
            scores[lang] = scores.get(lang, 0) + hits * 2
    if not scores:
        return None
    ranked = sorted(scores.items(), key=lambda item: item[1], reverse=True)
    top_lang, top_score = ranked[0]
    second_score = ranked[1][1] if len(ranked) > 1 else 0
    if top_score >= 2 and top_score > second_score:
        return top_lang
    return None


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

    # Support Latin+Latin bilingual cues (e.g. English + Spanish / French / German / Portuguese)
    # when two lines carry clearly distinct Latin-language fingerprints.
    if len(raw_lines) == 2 and blocks and blocks[0][0] == 'latin' and len(blocks) == 1:
        lang0 = _latin_sublanguage(raw_lines[0])
        lang1 = _latin_sublanguage(raw_lines[1])
        if lang0 and lang1 and lang0 != lang1 and raw_lines[0] != raw_lines[1]:
            return raw_lines[0], raw_lines[1]

    return stripped, None


def _latin_evidence(lines: Sequence[str]) -> dict[str, int]:
    """Count the words and letters in ``lines`` that each Latin-script language uses."""
    text = _TAG_RE.sub('', '\n'.join(lines)).lower()
    evidence = dict.fromkeys((*_LATIN_STOPWORDS, *_LATIN_DIACRITIC_MARKERS), 0)
    for word in _LATIN_WORD_RE.findall(text.replace("'", ' ')):
        for lang, vocab in _LATIN_VOCABULARY.items():
            evidence[lang] += word in vocab
    for lang, pattern in _LATIN_DIACRITIC_MARKERS.items():
        evidence[lang] += len(pattern.findall(text))
    for lang, letters in _LATIN_SHARED_LETTERS.items():
        evidence[lang] += sum(text.count(letter) for letter in letters)
    return evidence


def _are_two_latin_languages(first_lines: Sequence[str], second_lines: Sequence[str]) -> bool:
    """Whether each side clearly prefers its own language over the language of the other side."""
    first, second = _latin_evidence(first_lines), _latin_evidence(second_lines)
    lang0, lang1 = max(first, key=first.__getitem__), max(second, key=second.__getitem__)
    return min(first[lang0] - first[lang1], second[lang1] - second[lang0]) >= _MIN_LATIN_EVIDENCE


def _is_latin_translation_pair(line0: str, line1: str) -> bool:
    """Guard the file-level Latin bilingual fallback against wrapped sentences and dialogues."""
    a, b = line0.strip(), line1.strip()
    if not a or not b or a == b:
        return False
    if _SPEAKER_PREFIX_RE.match(a) and _SPEAKER_PREFIX_RE.match(b):
        return False
    first_clean = _TAG_RE.sub('', a).rstrip().rstrip('"\'”’»)]}')
    if not first_clean or first_clean[-1] not in '.!?;:…':
        return False
    lang0, lang1 = _latin_sublanguage(a), _latin_sublanguage(b)
    if lang0 and lang1 and lang0 == lang1:
        return False
    return True


def split_bilingual_srt_cues(raw_texts: Sequence[str]) -> list[tuple[str, str | None]]:
    """Split the cues of one SRT file into ``(primary, secondary)`` only when the file is bilingual.

    One cue cannot tell a second language from a wrapped sentence: ``best way to do it.`` looks
    Polish and ``GitHub Actions`` is Latin script in a Korean file. The callers drop ``secondary``
    by default, so a wrong split loses speech. In a bilingual file the line break separates two
    languages in most multi-line cues; in a monolingual file it is only layout.
    """
    texts = [raw.strip() for raw in raw_texts]
    splits = [split_bilingual_srt_lines(text) for text in texts]
    cue_lines = {
        index: [line for line in text.splitlines() if line.strip()]
        for index, text in enumerate(texts) if '\n' in text
    }
    latin_cues = {
        index for index, lines in cue_lines.items()
        if {dominant_script(line) for line in lines} == {'latin'}
    }
    two_line_latin = [cue_lines[index] for index in latin_cues if len(cue_lines[index]) == 2]
    latin_is_bilingual = _are_two_latin_languages(
        [lines[0] for lines in two_line_latin], [lines[1] for lines in two_line_latin],
    )
    # Short pairs such as ``Yes.`` / ``Sí.`` count although the per-cue rule misses them. Latin cues
    # of three or more lines do not: that rule never splits them, so they show only wrapping.
    bilingual_cues = {
        index for index, lines in cue_lines.items()
        if (
            latin_is_bilingual and len(lines) == 2
            and (bool(splits[index][1]) or _is_latin_translation_pair(lines[0], lines[1]))
            if index in latin_cues else splits[index][1]
        )
    }
    # An exact quarter. has_bilingual_entries rounds down, which would let a single product name
    # on its own line make a Korean or Chinese file of five to seven cues bilingual.
    if len(bilingual_cues) * 4 < len(texts) or len(bilingual_cues) * 2 < len(cue_lines):
        bilingual_cues = set()
    elif latin_cues:
        if latin_is_bilingual:
            for i in bilingual_cues & latin_cues:
                if splits[i][1] is None:
                    lines = cue_lines[i]
                    splits[i] = (lines[0].strip(), lines[1].strip())
        # A Latin brand can outweigh the Han characters in a Chinese line. Infer its slot
        # only from a strict majority of unambiguous two-line pairs in this bilingual file.
        for slot in (0, 1):
            votes = sum(
                len(lines) == 2 and dominant_script(lines[slot]) == 'cjk'
                and dominant_script(lines[1 - slot]) == 'latin'
                and not CJK_RE.search(_TAG_RE.sub('', lines[1 - slot]))
                for i, lines in cue_lines.items() if i in bilingual_cues
            )
            if votes < 2 or votes * 2 <= len(cue_lines):
                continue
            for i in latin_cues:
                lines = cue_lines[i]
                if (len(lines) == 2
                        and len(CJK_RE.findall(_TAG_RE.sub('', lines[slot]))) >= 2
                        and not CJK_RE.search(_TAG_RE.sub('', lines[1 - slot]))):
                    splits[i] = (lines[0].strip(), lines[1].strip())
                    bilingual_cues.add(i)
            break
    return [split if index in bilingual_cues else (texts[index], None) for index, split in enumerate(splits)]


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
