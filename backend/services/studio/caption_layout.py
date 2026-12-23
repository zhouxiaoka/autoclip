"""Caption screens that never exceed two lines on any output frame.

Rows are cut into clauses at punctuation, each clause gets its own line when it fits, and lines
are paired into screens; so line breaks land on punctuation whenever the text allows. A clause
wider than one line is cut at a natural joint (after 的/了/着…, before 和/在/但…, or a space),
never through the middle when a better joint exists. Screen time is shared by displayed width.
Widths count a full-width character (Han, kana, Hangul syllables) as 1 and Latin as 0.55.
"""
from __future__ import annotations

import re
from collections import defaultdict
from hashlib import sha256
from itertools import pairwise
from unicodedata import category

# CJK punctuation, kana, Han and full-width forms: one full-width cell each, written without
# spaces, so a line may break between any two of them and pieces join without a space.
CJK = re.compile(r'[\u3000-\u30ff\u31f0-\u31ff\u3400-\u9fff\uff00-\uffef]')
# Hangul syllables are wide but usually space-separated; leave CJK's joining rules unchanged.
_HANGUL_SYLLABLE = re.compile(r'[\uac00-\ud7a3]')
ARABIC_DIACRITICS = re.compile(r'[\u064B-\u065F\u0670\u06D6-\u06DC\u06DF-\u06E4\u06E7-\u06E8\u06EA-\u06ED]')
# Numbered instructions. A dot needs whitespace so 3.14 and 1.5x remain figures.
LIST_PREFIX = re.compile(
    r'^(?:\d{1,3}\.\s+|(?:\d{1,3}[)、]|[一二三四五六七八九十百]+、)\s*|#\d{1,3}\s+)(?=\S)'
)
# A comma or colon between two digits is part of the number (1,000,000, 10:30, 16:9), not a clause end.
CLAUSE = re.compile(r'(?:[^，。！？!?；;、,：:،؛؟۔]|(?<=\d)[,:：](?=\d))+[，。！？!?；;、,：:،؛؟۔]*')
NUMBER = re.compile(r'\d+(?:[,:：]\d+)+')
AFTER = set('的了着过地得们吗呢吧啊')
BEFORE = set('和与及在把被就而但又还也都让对从向为')
# 避头尾: a line does not open on a closer, or end on an opener.
NO_LINE_START = frozenset('，。！？、；：,.!?;:،؛؟۔」』）)]}〉》】»')
NO_LINE_END = frozenset('「『（([〈《【«¿¡')
# Japanese 行頭禁則: small kana, the long-vowel mark and iteration marks stay with the kana before them.
_KANA_NO_LINE_START = frozenset('ぁぃぅぇぉっゃゅょゎァィゥェォッャュョヮヵヶーゝゞヽヾ々')
# English & Arabic breaks avoid leaving a function word alone at the end of a line.
_FUNCTION = frozenset({
    'a', 'an', 'the', 'of', 'to', 'and', 'or', 'in', 'on', 'for', 'at', 'by', 'as', 'from',
    'في', 'من', 'على', 'إلى', 'الى', 'عن', 'مع', 'أو', 'او', 'ثم', 'أن', 'ان', 'إن',
    'لا', 'ما', 'كل', 'هل', 'بل', 'قد', 'لم', 'لن', 'بين', 'حتى', 'منذ', 'لدى',
})
_SPEAKER_MARK = re.compile(r'^(?:>>\s*)+')
_FILLER = re.compile(r'(?i)(?<![A-Za-z])(?:uh+|um+|erm)(?![A-Za-z])')
# Non-speech stage/sound cues injected by YouTube/ASR auto-captions (Case 18).
# Scoped strictly to known sound/stage descriptors so normal brackets like [0] or [AI] stay intact.
_NON_SPEECH_EN_TERMS = (
    r'music(?:\s+playing)?|(?:upbeat|soft|dramatic|background|intro|outro|slow|loud|instrumental)\s+music|'
    r'laughter|laughing|laughs|(?:audience\s+)?applause|applauding|cheering|cheers|'
    r'inaudible|unintelligible|silence|silent|sighs?|sighing|crosstalk|overtalking|'
    r'coughs?|coughing|clapping|chuckles?|chuckling|snickers?|gasps?|groans?|'
    r'screaming|screams?|cheering\s+and\s+applause|applause\s+and\s+cheering|'
    r'sound\s+effects?|sfx|beep(?:ing)?|bleep(?:ed|ing)?|static|panting|breathing|'
    r'clearing\s+throat|throat\s+clearing|sniffling|yawning|foreign(?:\s+language)?|'
    r'speaking\s+foreign\s+language|bell\s+rings?|phone\s+rings?|door\s+(?:opens|closes)'
)
_NON_SPEECH_ZH_TERMS = (
    r'音乐|背景音乐|片头音乐|片尾音乐|笑声|大笑|轻笑|掌声|鼓掌|欢呼|欢呼声|'
    r'叹气|咳嗽|沉默|静音|杂音|音效|听不清|无法听清|嘘声|口哨声'
)
_NON_SPEECH_BRACKET_RE = re.compile(
    rf'(?i)(?:\[\s*(?:{_NON_SPEECH_EN_TERMS}|{_NON_SPEECH_ZH_TERMS})\s*\]'
    rf'|\(\s*(?:{_NON_SPEECH_EN_TERMS}|{_NON_SPEECH_ZH_TERMS})\s*\)'
    rf'|（\s*(?:{_NON_SPEECH_EN_TERMS}|{_NON_SPEECH_ZH_TERMS})\s*）'
    rf'|【\s*(?:{_NON_SPEECH_EN_TERMS}|{_NON_SPEECH_ZH_TERMS})\s*】)'
)
_MUSICAL_NOTE_RE = re.compile(r'[♪♫🎵🎶][^♪♫🎵🎶]{0,40}[♪♫🎵🎶]|[♪♫🎵🎶]+')


def strip_non_speech_tags(text: str) -> str:
    """Remove auto-caption non-speech stage cues ([music], [laughter], ♪, [音乐]) while keeping normal text."""
    if not text:
        return ''
    cleaned = _NON_SPEECH_BRACKET_RE.sub(' ', text)
    cleaned = _MUSICAL_NOTE_RE.sub(' ', cleaned)
    cleaned = re.sub(r'[ \t]+', ' ', cleaned)
    cleaned = re.sub(r'\s+([，。！？、；：,.!?;:،؛؟۔])', r'\1', cleaned).strip()
    if not _SPEAKER_MARK.sub('', cleaned).strip():
        return ''
    return cleaned


def display_text(text: str) -> str:
    """Caption text as burned. Speaker turns stay in the transcript; fillers and stage cues are not words."""
    cleaned = _SPEAKER_MARK.sub('', text or '')
    cleaned = strip_non_speech_tags(cleaned)
    cleaned = _FILLER.sub(' ', cleaned)
    cleaned = re.sub(r'[ \t]+', ' ', cleaned)
    cleaned = re.sub(r'\s+([，。！？、；：,.!?;:،؛؟۔])', r'\1', cleaned)
    return cleaned.strip(' ,،')


# Role labels burned in front of a Chinese/English/Arabic line. Guest names are stripped only when they
# match the cue's own speaker, so a sentence that merely mentions someone stays intact.
_ROLE_PREFIX = re.compile(
    r'^(?:(?:主持人|嘉宾|采访者|记者|host|interviewer|guest|المضيف|الضيف|المحاور|المذيع|المتحدث)\s*[:：]\s*)+',
    re.IGNORECASE,
)


def strip_speaker_prefix(text: str, speaker: str = '') -> str:
    """Drop a leading 「主持人：」 (or the cue's own name) from a Chinese caption.

    Interview clips leave this off. The nameplate can still show who is talking.
    """
    cleaned = _ROLE_PREFIX.sub('', text or '')
    name = (speaker or '').strip()
    if name:
        cleaned = re.sub(rf'^{re.escape(name)}\s*[:：]\s*', '', cleaned, flags=re.IGNORECASE)
    return cleaned.strip()


def _word_before(text: str, index: int) -> str:
    end = index
    while end > 0 and text[end - 1] == ' ':
        end -= 1
    start = end
    while start > 0 and not CJK.match(text[start - 1]) and (
        text[start - 1].isalnum() or text[start - 1] == "'" or bool(ARABIC_DIACRITICS.match(text[start - 1]))
    ):
        start -= 1
    return ARABIC_DIACRITICS.sub('', text[start:end]).lower()


def _nonspacing_mark(ch: str) -> bool:
    return category(ch) in ('Mn', 'Me')


def width(text: str) -> float:
    return sum(
        0.0 if _nonspacing_mark(ch) else
        1 if CJK.match(ch) or _HANGUL_SYLLABLE.match(ch) else 0.55
        for ch in text
    )


def wrap_mode_for_language(language: str | None) -> str:
    """Delegate caption wrapping strategy to the single-source language registry."""
    from backend.services.studio.languages import wrap_mode_for

    return wrap_mode_for(language)


def is_rtl_language(language: str | None) -> bool:
    """Delegate RTL layout detection to the single-source language registry."""
    from backend.services.studio.languages import is_rtl

    return is_rtl(language)


def _out_of_number(text: str, cut: int, limit: float) -> int:
    """`cut`, moved out of a number it lands in: to an end of the number when that fits a line, else after a separator."""
    for number in NUMBER.finditer(text):
        if number.start() < cut < number.end():
            start = number.start()
            while start and text[start - 1] in NO_LINE_END:
                start -= 1
            if width(text[start:number.end()]) <= limit:
                # A clause that opens with the number keeps it and breaks after it, like any token without a joint.
                return start or number.end()
            separators = [m.end() for m in re.finditer('[,:：]', text[:cut]) if m.start() > number.start()]
            return separators[-1] if separators else cut
    return cut


def _cut(text: str, limit: float) -> int:
    """Where to cut a clause wider than `limit`: the latest natural joint that still fits."""
    best, best_rank, acc = None, None, 0.0
    for i, ch in enumerate(text[:-1]):
        acc += width(ch)
        if acc > limit:
            break
        nxt = text[i + 1]
        # A kana and its combining voicing mark both match CJK, but form one unit.
        if _nonspacing_mark(nxt) or nxt in NO_LINE_START or nxt in _KANA_NO_LINE_START or ch in NO_LINE_END:
            continue
        if ch == ' ':
            rank = 5 if _word_before(text, i) in _FUNCTION else 0
        elif ch in AFTER or nxt in BEFORE:
            rank = 1
        elif CJK.match(ch) and CJK.match(nxt):
            rank = 3
        else:
            continue
        # Prefer better joints; among equals, the one that fills the line most.
        if best_rank is None or rank < best_rank or (rank == best_rank and acc >= limit * 0.5):
            best, best_rank = i + 1, rank
    if best is not None:
        # Full-width digits and the full-width colon count as CJK, so a joint can fall inside a number.
        return _out_of_number(text, best, limit)
    acc = 0.0
    for i, ch in enumerate(text):
        acc += width(ch)
        if acc > limit:
            return _out_of_number(text, max(1, i), limit)
    return len(text)


def lines_for(text: str, line_limit: float) -> list[str]:
    pieces = []
    for clause in CLAUSE.findall(text.strip()) or [text.strip()]:
        clause = clause.strip()
        while clause and width(clause) > line_limit:
            cut = _cut(clause, line_limit)
            pieces.append(clause[:cut].strip())
            clause = clause[cut:].strip()
        if clause:
            pieces.append(clause)
    lines = []
    for piece in pieces:
        joiner = ' ' if lines and not CJK.match(lines[-1][-1:] or ' ') and not CJK.match(piece[:1]) else ''
        if lines and width(lines[-1] + joiner + piece) <= line_limit:
            lines[-1] = lines[-1] + joiner + piece
        else:
            lines.append(piece)
    return _avoid_orphan(_kinsoku([line for line in lines if line], line_limit), line_limit)


def split_screens(text: str, line_limit: float) -> list[str]:
    """Consecutive screens, each at most two lines joined by an ASS hard break."""
    lines = lines_for(text, line_limit)
    return ['\\N'.join(lines[i:i + 2]) for i in range(0, len(lines), 2)]


def _clause_spans(text: str) -> list[tuple[int, int]]:
    """Clause ranges that cover `text` exactly, punctuation kept with the clause before it."""
    spans = []
    cursor = 0
    for match in CLAUSE.finditer(text):
        if match.start() > cursor:
            spans.append((cursor, match.start()))
        if match.end() > match.start():
            spans.append((match.start(), match.end()))
        cursor = match.end()
    if cursor < len(text):
        spans.append((cursor, len(text)))
    return spans


def _cut_span(text: str, start: int, end: int, limit: float) -> int:
    """Exclusive end of the next piece inside text[start:end]. The cut keeps every character."""
    piece = text[start:end]
    cut = _cut(piece, limit)
    if cut <= 0:
        cut = 1
    if cut < len(piece):
        return start + cut
    acc = 0.0
    for index, ch in enumerate(piece):
        acc += width(ch)
        if acc > limit:
            return start + max(1, index)
    return end


def page_lines(text: str, line_limit: float) -> list[str]:
    """Lines that join back to `text`. Breaks prefer punctuation, then the same joints as `_cut`."""
    if not text:
        return []
    pieces: list[tuple[int, int]] = []
    for start, end in _clause_spans(text):
        while start < end and width(text[start:end]) > line_limit:
            cut = _cut_span(text, start, end, line_limit)
            if cut <= start:
                cut = min(end, start + 1)
            pieces.append((start, cut))
            start = cut
        if start < end:
            pieces.append((start, end))
    if not pieces:
        return [text]
    lines: list[tuple[int, int]] = []
    for start, end in pieces:
        if lines and lines[-1][1] == start and width(text[lines[-1][0]:end]) <= line_limit:
            lines[-1] = (lines[-1][0], end)
        else:
            lines.append((start, end))
    covered = lines[0][0] == 0 and lines[-1][1] == len(text)
    covered = covered and all(left[1] == right[0] for left, right in pairwise(lines))
    if not covered:
        return _hard_lines(text, line_limit)
    rendered = [text[start:end] for start, end in lines]
    return _kinsoku(_attach_break_spaces(rendered, line_limit), line_limit)


def _hard_lines(text: str, line_limit: float) -> list[str]:
    lines = []
    start = 0
    while start < len(text):
        acc = 0.0
        index = start
        while index < len(text):
            step = width(text[index])
            if index > start and acc + step > line_limit:
                break
            acc += step
            index += 1
        if index == start:
            index = start + 1
        lines.append(text[start:index])
        start = index
    return lines


def _attach_break_spaces(lines: list[str], line_limit: float) -> list[str]:
    """Keep a break-point space on the previous line when that line still fits."""
    out = list(lines)
    for index in range(1, len(out)):
        spaces = len(out[index]) - len(out[index].lstrip(' '))
        if spaces <= 0:
            continue
        moved = out[index][:spaces]
        if width(out[index - 1] + moved) <= line_limit:
            out[index - 1] += moved
            out[index] = out[index][spaces:]
    return [line for line in out if line]


def _kinsoku(lines: list[str], line_limit: float) -> list[str]:
    """Move a closer onto the previous line, and an opener onto the next, when it still fits."""
    out = [line for line in lines if line]
    index = 1
    while index < len(out):
        line = out[index]
        if line and line[0] in NO_LINE_START:
            take = 0
            while take < len(line) and line[take] in NO_LINE_START:
                take += 1
            chunk = line[:take]
            if width(out[index - 1] + chunk) <= line_limit + 1e-6:
                out[index - 1] += chunk
                out[index] = line[take:]
                if not out[index]:
                    out.pop(index)
                    continue
                continue
        if out[index - 1] and out[index - 1][-1] in NO_LINE_END:
            opener = out[index - 1][-1]
            if width(opener + out[index]) <= line_limit + 1e-6:
                out[index - 1] = out[index - 1][:-1]
                out[index] = opener + out[index]
                if not out[index - 1]:
                    out.pop(index - 1)
                    continue
                continue
        index += 1
    return [line for line in out if line]


def _avoid_orphan(lines: list[str], line_limit: float) -> list[str]:
    """A one-word English/Arabic tail joins a word from the line above when both still fit."""
    if len(lines) < 2:
        return lines
    out = list(lines)
    last_words = out[-1].split()
    prev_words = out[-2].split()
    if len(last_words) != 1 or CJK.match(last_words[0][:1] or '') or len(prev_words) < 2:
        return out
    new_prev = ' '.join(prev_words[:-1])
    new_last = f'{prev_words[-1]} {out[-1].strip()}'.strip()
    if width(new_prev) <= line_limit + 1e-6 and width(new_last) <= line_limit + 1e-6:
        out[-2] = new_prev
        out[-1] = new_last
    return out


def page_screens(text: str, line_limit: float) -> list[str]:
    """Two-line screens joined by a newline. Dropping the newlines restores `text`."""
    lines = page_lines(text, line_limit)
    return ['\n'.join(lines[i:i + 2]) for i in range(0, len(lines), 2)]




def _split_words(text: str, parts: int) -> list[str]:
    words = text.split()
    if parts <= 1 or len(words) <= 1:
        return [text.strip()] + [''] * (parts - 1)
    size = len(words) / parts
    return [' '.join(words[round(i * size):round((i + 1) * size)]) for i in range(parts)]


def _fit_two(text: str, line_limit: float) -> str:
    """Two lines at most; if the text needs more, cut the second line with an ellipsis."""
    lines = lines_for(text, line_limit)
    if len(lines) <= 2:
        return '\\N'.join(lines)
    second, budget = '', line_limit - width('…')
    for word in ' '.join(lines[1:]).split(' '):
        candidate = f'{second} {word}'.strip()
        if width(candidate) > budget:
            break
        second = candidate
    return f'{lines[0]}\\N{second}…'


def timed_screens(text: str, start: float, end: float, line_limit: float, original: str = '',
                  original_limit: float = 0) -> list[tuple[float, float, str, str]]:
    """(start, end, screen text, original text) screens covering [start, end).

    A long original (e.g. English under a short Chinese line) gets more screens: the caption then
    shows one line per screen so both stay within two lines; beyond that the original is cut.
    """
    screens = split_screens(text, line_limit)
    if not screens:
        return []
    if original and original_limit:
        needed = -(-width(original) // (2 * original_limit * 0.9))
        if needed > len(screens):
            screens = lines_for(text, line_limit)
    originals = _split_words(original, len(screens)) if original else [''] * len(screens)
    weights = [max(width(s.replace('\\N', '')), 1) for s in screens]
    out, cursor = [], start
    for screen, orig, weight in zip(screens, originals, weights):
        span = (end - start) * weight / sum(weights)
        out.append((cursor, cursor + span, screen, _fit_two(orig, original_limit) if orig and original_limit else orig))
        cursor += span
    return out


def line_count(text: str) -> int:
    return text.count('\\N') + 1 if text else 0


_TRIM_TOKEN_RE = re.compile(
    r'\s+|[\u3000-\u30ff\u31f0-\u31ff\u3400-\u9fff\uff00-\uffef]|[^\s\u3000-\u30ff\u31f0-\u31ff\u3400-\u9fff\uff00-\uffef]+'
)
_CLAUSE_END_PUNCT = frozenset('，。！？；、,:;!?،؛؟۔')
_LEADING_ORPHAN_PUNCT_RE = re.compile(r'^[，。！？、；：,.!?;:،؛؟۔—\-–\s」』）)\]\}〉》】»]+')
_TRAILING_OPENER_RE = re.compile(r'[「『（(\[〈《【«¿¡\s]+$')


def _parse_word_seconds(value: object) -> float | None:
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str) and value.strip():
        try:
            return float(value)
        except ValueError:
            from backend.pipeline.quality import to_seconds
            try:
                return float(to_seconds(value))
            except ValueError:
                return None
    return None


def _clean_trimmed_edges(text: str) -> str:
    cleaned = _LEADING_ORPHAN_PUNCT_RE.sub('', text or '')
    cleaned = _TRAILING_OPENER_RE.sub('', cleaned)
    return re.sub(r'[ \t]{2,}', ' ', cleaned).strip()


def _tokenize_for_trim(text: str) -> list[tuple[str, bool]]:
    """Split text into indivisible word/CJK units while remembering leading whitespace."""
    raw = _TRIM_TOKEN_RE.findall(text)
    tokens: list[tuple[str, bool]] = []
    pending_space = False
    pending_opener = ''
    for piece in raw:
        if piece.isspace():
            pending_space = True
            continue
        if len(piece) == 1 and piece in NO_LINE_END:
            pending_opener += piece
            continue
        if pending_opener:
            piece = pending_opener + piece
            pending_opener = ''
        if (
            tokens
            and not pending_space
            and all(ch in NO_LINE_START or ch in _KANA_NO_LINE_START for ch in piece)
        ):
            prev_tok, prev_sp = tokens[-1]
            tokens[-1] = (prev_tok + piece, prev_sp)
        else:
            tokens.append((piece, pending_space))
        pending_space = False
    if pending_opener:
        if tokens:
            prev_tok, prev_sp = tokens[-1]
            tokens[-1] = (prev_tok + pending_opener, prev_sp)
        else:
            tokens.append((pending_opener, False))
    return tokens


def _join_trim_tokens(tokens: list[tuple[str, bool]]) -> str:
    if not tokens:
        return ''
    parts = [tokens[0][0]]
    for tok, had_space in tokens[1:]:
        parts.append((' ' if had_space else '') + tok)
    return ''.join(parts)


def trim_caption_to_window(
    text: str,
    cue_start: float,
    cue_end: float,
    win_start: float,
    win_end: float,
    *,
    words: list[dict] | tuple[dict, ...] | None = None,
    head_min_cut: float = 0.25,
    head_min_ratio: float = 0.15,
    tail_min_cut: float = 0.35,
    tail_min_ratio: float = 0.20,
) -> str:
    """Trim cross-cut subtitle words that fall outside [win_start, win_end].

    Uses word-level timestamps when available; otherwise trims proportionally by
    displayed width at full word/clause boundaries whenever the cut exceeds the
    head/tail thresholds. Never splits mid-word or leaves orphan punctuation.
    """
    normalized = (text or '').replace('\\N', ' ').replace('\n', ' ')
    normalized = re.sub(r'[ \t]+', ' ', normalized).strip()
    if not normalized or cue_end <= cue_start:
        return normalized
    if win_start <= cue_start and win_end >= cue_end:
        return normalized

    # Path 1: exact word-level timestamp filtering when provided
    if words:
        kept_words: list[str] = []
        any_valid = False
        for item in words:
            if not isinstance(item, dict):
                continue
            ws = _parse_word_seconds(item.get('start') if 'start' in item else item.get('start_time'))
            we = _parse_word_seconds(item.get('end') if 'end' in item else item.get('end_time'))
            wtext = str(item.get('word') if 'word' in item else item.get('text') or '')
            if ws is None or we is None or not wtext.strip():
                continue
            any_valid = True
            mid = 0.5 * (ws + we)
            if we > win_start and ws < win_end and win_start <= mid <= win_end:
                kept_words.append(wtext)
        if any_valid:
            if not kept_words:
                return ''
            if any(w[:1].isspace() for w in kept_words):
                joined = ''.join(kept_words)
            else:
                parts = [kept_words[0].strip()]
                for w in kept_words[1:]:
                    w_clean = w.strip()
                    if not w_clean:
                        continue
                    prev = parts[-1]
                    if prev and CJK.match(prev[-1]) and CJK.match(w_clean[0]):
                        parts.append(w_clean)
                    elif w_clean[0] in NO_LINE_START:
                        parts.append(w_clean)
                    else:
                        parts.append(' ' + w_clean)
                joined = ''.join(parts)
            return _clean_trimmed_edges(joined)

    # Path 2: sentence-level proportional fallback by display width
    duration = cue_end - cue_start
    head_cut = max(0.0, win_start - cue_start)
    tail_cut = max(0.0, cue_end - win_end)
    head_ratio = head_cut / duration
    tail_ratio = tail_cut / duration
    do_head = head_cut >= head_min_cut and head_ratio >= head_min_ratio
    do_tail = tail_cut >= tail_min_cut and tail_ratio >= tail_min_ratio
    if not do_head and not do_tail:
        return normalized

    tokens = _tokenize_for_trim(normalized)
    # Without word-level timestamps, proportional trimming on tiny 1–3 token cues
    # (e.g. "Manual caption", "Thank you") is unreliable due to intra-cue silence.
    if len(tokens) < 4:
        return normalized

    cum = [0.0]
    for idx, (tok, had_space) in enumerate(tokens):
        step = width((' ' if idx > 0 and had_space else '') + tok)
        cum.append(cum[-1] + step)
    total_w = cum[-1]
    if total_w <= 0:
        return normalized

    def _pick_boundary(target_w: float, lo: int, hi: int) -> int:
        best = min(range(lo, hi + 1), key=lambda i: abs(cum[i] - target_w))
        # Prefer a nearby clause punctuation boundary when within 12% of total width.
        snap_tol = total_w * 0.12
        clause_candidates = [
            i for i in range(lo, hi + 1)
            if i > 0 and tokens[i - 1][0] and tokens[i - 1][0][-1] in _CLAUSE_END_PUNCT
            and abs(cum[i] - target_w) <= snap_tol
        ]
        if clause_candidates:
            best = min(clause_candidates, key=lambda i: abs(cum[i] - target_w))
        return best

    start_idx = _pick_boundary(total_w * head_ratio, 1, len(tokens) - 1) if do_head else 0
    end_idx = _pick_boundary(total_w * (1.0 - tail_ratio), start_idx + 1, len(tokens)) if do_tail else len(tokens)

    trimmed = _clean_trimmed_edges(_join_trim_tokens(tokens[start_idx:end_idx]))
    return trimmed


def source_caption_pages(rows, line_limit):
    """Page original subtitles using the same source clock in preview and export."""
    occurrences = defaultdict(int)
    for start, end, text in rows:
        if not end > start >= 0:
            continue
        text = text.strip()
        identity = sha256(f'{float(start):.9f}:{float(end):.9f}:{text}'.encode()).hexdigest()[:24]
        occurrence = occurrences[identity]
        occurrences[identity] += 1
        for index, (a, b, page, _) in enumerate(timed_screens(text, start, end, line_limit)):
            yield a, b, page.replace('\\N', '\n'), f'{identity}:{occurrence}:{index}'


def source_captions_with_edits(rows, line_limit, edits):
    from backend.services.studio.models import PackagingCue

    source = list(source_caption_pages(rows, line_limit))
    by_id = {cue.source_page_id: cue for cue in edits if cue.source_page_id}
    legacy_edits = [cue for cue in edits if not cue.source_page_id]
    by_time = defaultdict(list)
    if legacy_edits:
        for start, end, text, page_id in source:
            by_time[start, end].append((text, page_id))
    unmatched = []
    for edit in legacy_edits:
        # Older saves identified pages by time. Prefer the saved original if two lines shared it.
        candidates = [(text, page_id) for text, page_id in by_time[edit.start, edit.end] if page_id not in by_id]
        match = next((page_id for text, page_id in candidates if text[:900] == edit.original), None)
        if match is None and candidates:
            match = candidates[0][1]
        if match is None:
            unmatched.append(edit)
        else:
            by_id[match] = edit.model_copy(update={'source_page_id': match})
    cues = []
    for start, end, text, page_id in source:
        cue = by_id.pop(page_id, None)
        cues.append(cue or PackagingCue(start=start, end=end, text=text[:600], original=text[:900], source_page_id=page_id))
    return sorted([*cues, *unmatched, *by_id.values()], key=lambda cue: (cue.start, cue.end))
