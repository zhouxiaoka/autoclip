"""Phrase wrapping, punctuation/emphasis rules, English word timing, and blink/accent helpers for overlay_fill."""
from __future__ import annotations

import re

from backend.services.studio.caption_layout import (
    _KANA_NO_LINE_START,
    CJK,
    NO_LINE_START,
    display_text,
    width,
)

_EN_SCREEN = 60
_BLINK = 0.3

# English/Latin function words that should never be left dangling at the end of a
# wrapped line or caption page when a cleaner syntactic split is available.
_EN_NO_LINE_END = frozenset({
    # Articles & determiners
    'a', 'an', 'the', 'this', 'that', 'these', 'those',
    'my', 'your', 'his', 'her', 'its', 'our', 'their',
    'some', 'any', 'no', 'every',
    # Prepositions & particles
    'for', 'to', 'of', 'in', 'on', 'at', 'with', 'from', 'by',
    'about', 'among', 'out', 'into', 'onto', 'over', 'under',
    'through', 'between', 'without', 'within', 'after', 'before',
    'during', 'as',
    # Conjunctions & subordinators
    'and', 'or', 'but', 'so', 'if', 'where', 'when', 'which', 'who',
    'whom', 'whose', 'while', 'because', 'although', 'unless', 'until',
    'since', 'than',
    # Auxiliaries & linking verbs
    'am', 'is', 'are', 'was', 'were', 'be', 'been', 'being',
    'have', 'has', 'had', 'do', 'does', 'did',
    'will', 'would', 'shall', 'should', 'can', 'could', 'may', 'might', 'must',
})

# Natural English clause openers where breaking *before* the word reads cleanly.
_EN_CLAUSE_START = frozenset({
    'and', 'or', 'but', 'so', 'if', 'where', 'when', 'while',
    'because', 'what', 'that', 'which', 'who', 'then', 'for',
    'with', 'among', 'at',
})

_LATIN_WORD_RE = re.compile(r"[A-Za-z]")
_TRAIL_CLAUSE_PUNCT_RE = re.compile(r"[,.;:!?]+$")


def _latin_edge_word(chunk: str, *, last: bool) -> str:
    tokens = chunk.split()
    if not tokens:
        return ''
    raw = tokens[-1] if last else tokens[0]
    if not _LATIN_WORD_RE.search(raw):
        return ''
    return re.sub(r"[^A-Za-z']+", '', raw).lower()


def _of():
    from backend.services.studio import overlay_fill as m
    return m


def _clip_units(text: str, limit: float) -> str:
    of = _of()
    out = ''
    for ch in text:
        if width(out + ch) > limit:
            break
        out += ch
    return out.strip().strip(of._PUNCT).strip()


def _hard_slices(token: str, limit: float) -> list[str]:
    """A single token wider than the line. Cut by character only then."""
    slices: list[str] = []
    buf = ''
    for ch in token:
        if buf and width(buf + ch) > limit + 1e-6:
            slices.append(buf)
            buf = ch
        else:
            buf += ch
    if buf:
        slices.append(buf)
    return slices


def _protected_token(token: str, emphasis: str) -> bool:
    """A highlight, a number or a non-CJK word token stays whole even when it is wider than the line."""
    from backend.services.studio.caption_layout import CJK
    if emphasis and token.strip() == emphasis:
        return True
    if any(ch.isdigit() for ch in token):
        return True
    return any(ch.isalnum() and not CJK.match(ch) for ch in token)


def _wrap_units(text: str, limit: float, emphasis: str = '') -> list[str]:
    """One line per chunk, broken between words: never 增长八|倍, 生|产力 or 每周工|作80小时.

    Fewest lines first; then no line under three characters (一项|预测 left 预测 alone for
    0.5s), no line opening with 的/了, and lines of similar length.
    """
    of = _of()
    if width(text) <= limit + 1e-6:
        return [text]
    from backend.services.studio.cjk_segment import break_units, crosses_word
    # A highlight wider than the line cannot be one atom; a short one such as 机会 can.
    guard = emphasis if emphasis and width(emphasis) <= limit + 1e-6 else ''
    units: list[str] = []
    for unit in break_units(text, guard):
        if width(unit.strip()) > limit + 1e-6 and not of._protected_token(unit, emphasis):
            units.extend(of._hard_slices(unit.strip(), limit))
        elif unit.strip():
            units.append(unit)
    n = len(units)
    best: list[tuple | None] = [(0, 0.0)] + [None] * n
    back = [0] * (n + 1)
    for end in range(1, n + 1):
        for begin in range(end - 1, -1, -1):
            chunk = ''.join(units[begin:end]).strip()
            size = width(chunk)
            if size > limit + 1e-6 and end - begin > 1:
                break
            if best[begin] is None:
                continue
            penalty = (limit - size) ** 2 * 0.2
            if size < 3:
                penalty += 40
            if chunk[:1] in of._LEAD or chunk[:1] in NO_LINE_START or chunk[:1] in _KANA_NO_LINE_START:
                penalty += 30
            if begin and crosses_word(''.join(units[:begin]), ''.join(units[begin:])):
                penalty += 25
            if end < n and not _TRAIL_CLAUSE_PUNCT_RE.search(chunk):
                last_w = _latin_edge_word(chunk, last=True)
                if last_w in _EN_NO_LINE_END:
                    penalty += 45
            if begin > 0:
                prev_tail = ''.join(units[:begin]).rstrip()
                if _TRAIL_CLAUSE_PUNCT_RE.search(prev_tail):
                    penalty -= 8
                else:
                    first_w = _latin_edge_word(chunk, last=False)
                    if first_w in _EN_CLAUSE_START:
                        penalty -= 5
            lines, cost = best[begin]
            candidate = (lines + 1, cost + penalty)
            if best[end] is None or candidate < best[end]:
                best[end], back[end] = candidate, begin
    chunks: list[str] = []
    end = n
    while end > 0:
        chunks.append(''.join(units[back[end]:end]).strip())
        end = back[end]
    return [chunk for chunk in chunks[::-1] if chunk]


def _attach_emphasis(previous: str, piece: str, limit: float) -> list[str]:
    """Keep a highlight off its own line without blowing the line budget.

    If the previous line has room, the highlight joins it. Otherwise a few characters
    move down with it, so 「机会」 is not a phrase by itself and neither line overflows.
    """
    if width(previous + piece) <= limit + 1e-6:
        return [previous + piece]
    from backend.services.studio.cjk_segment import crosses_word
    fits = []
    for take in range(1, len(previous)):
        left, right = previous[:-take], previous[-take:] + piece
        if left and width(left) <= limit + 1e-6 and width(right) <= limit + 1e-6:
            fits.append((left, right))
    # Move whole words down: 就越发|现还有更多事要做 split 发现.
    for left, right in fits:
        if not crosses_word(left, right):
            return [left, right]
    if fits:
        return list(fits[0])
    return [previous + piece]


def _merge_isolated_emphasis(pieces: list[str], emphasis: str, limit: float) -> list[str]:
    """A highlight is not its own phrase. 「机会」 stays with the words around it."""
    of = _of()
    emphasis = str(emphasis or '').strip().strip(of._PUNCT)
    # 还有更多事要做 reads as a phrase on its own; pulling words down to it split 发现.
    # _attach_emphasis moves individual characters without reinserting spaces.
    # Keep word boundaries from _wrap_units for space-delimited languages.
    if not emphasis or width(emphasis) > 3 or not CJK.search(emphasis):
        return pieces
    merged: list[str] = []
    for piece in pieces:
        if merged and piece.strip().strip(of._PUNCT) == emphasis:
            merged[-1:] = of._attach_emphasis(merged[-1], piece, limit)
        else:
            merged.append(piece)
    return merged


def _no_leading_closer(pieces: list[str]) -> list[str]:
    """Don't start a line with ，。！？ or Japanese small/prolonged kana. The mark stays on the previous line."""
    no_start = NO_LINE_START | _KANA_NO_LINE_START
    fixed: list[str] = []
    for piece in pieces:
        if fixed and piece and piece[0] in no_start:
            take = 0
            while take < len(piece) and piece[take] in no_start:
                take += 1
            fixed[-1] += piece[:take]
            rest = piece[take:]
            if rest:
                fixed.append(rest)
            continue
        fixed.append(piece)
    return [piece for piece in fixed if piece]


def _no_leading_particle(pieces: list[str]) -> list[str]:
    """Don't start a line with 的/了/吗. The particle stays on the previous line."""
    of = _of()
    fixed: list[str] = []
    for piece in pieces:
        if fixed and piece and piece[0] in of._LEAD:
            take = 0
            while take < len(piece) and piece[take] in of._LEAD:
                take += 1
            fixed[-1] += piece[:take]
            rest = piece[take:]
            if rest:
                fixed.append(rest)
            continue
        fixed.append(piece)
    return [piece for piece in fixed if piece]


def _with_punctuation(pieces: list[str], text: str) -> list[str]:
    """Re-attach the punctuation that followed each piece in the cue text. Unmatched pieces stay as-is."""
    of = _of()
    out: list[str] = []
    cursor = 0
    for piece in pieces:
        start = text.find(piece, cursor)
        if start < 0:
            out.append(piece)
            continue
        end = start + len(piece)
        while end < len(text) and text[end] in of._PUNCT:
            end += 1
        out.append(text[start:end])
        cursor = end
    return out


def _phrases(text: str, limit: float, emphasis: str = '') -> list[str]:
    """Short single-line pieces. Trailing punctuation is dropped, the same way the preview does."""
    from backend.services.studio.speech_unit import (
        coalesce_latin_clauses,
        is_latin_dominant,
        rebalance_latin_pieces,
    )

    of = _of()
    cleaned = display_text(text).strip(of._PUNCT).strip()
    if not cleaned:
        return []
    if is_latin_dominant(cleaned):
        parts = coalesce_latin_clauses(cleaned, limit)
        pieces: list[str] = []
        for part in parts:
            pieces.extend(of._wrap_units(part, limit, emphasis))
        pieces = rebalance_latin_pieces(pieces, limit)
        return pieces or [cleaned]
    parts = [part.strip() for part in re.split(r'[，。、！？：；,.!?]+', cleaned) if part.strip()]
    pieces = []
    for part in parts:
        pieces.extend(of._wrap_units(part, limit, emphasis))
    pieces = of._no_leading_closer(of._no_leading_particle(of._merge_isolated_emphasis(pieces, emphasis, limit)))
    return pieces or [cleaned]


def _en_key(token: str, emphasis: str) -> bool:
    """Lime only when this English token, or a digit run, actually occurs in the emphasis.

    一半 does not paint HALF. A shared number such as 8 does.
    """
    if not emphasis:
        return False
    leaf = re.sub(r'[^A-Za-z0-9]+', '', token).lower()
    folded = re.sub(r'[^A-Za-z0-9]+', '', emphasis).lower()
    if leaf and folded and (leaf == folded or (len(leaf) >= 3 and leaf in folded) or (len(folded) >= 3 and folded in leaf)):
        return True
    return any(digit and digit in token for digit in re.findall(r'\d+', emphasis))


def _map_time(t: float, scenes) -> float | None:
    if not scenes:
        return t
    from backend.services.studio.packaging_render import timeline
    for _scene, (src_start, src_end, offset) in zip(scenes, timeline(scenes)):
        if float(src_start) - 1e-3 <= t <= float(src_end) + 1e-3:
            return offset + (t - float(src_start))
    return None


def _tokenize_secondary(original: str) -> list[str]:
    """Split secondary/original subtitle text into distributable tokens.

    Space-separated languages (English, Spanish, etc.) keep one token per word.
    Unspaced CJK/Japanese runs wider than 4 full-width units are broken into short
    chunks (preserving every character & punctuation) so ``_en_for_groups`` can
    spread them across editorial screens instead of dumping the whole sentence
    onto the first screen.
    """
    normalized = ' '.join(str(original or '').split())
    if not normalized:
        return []
    no_start = NO_LINE_START | _KANA_NO_LINE_START
    out: list[str] = []
    for raw in normalized.split(' '):
        if not raw:
            continue
        if not CJK.search(raw) or width(raw) <= 4.0 + 1e-6:
            out.append(raw)
            continue
        from backend.services.studio.cjk_segment import break_units
        units = break_units(raw)
        buf = ''
        for unit in units:
            if not unit:
                continue
            if buf and unit[0] in no_start:
                buf += unit
                continue
            if buf and (buf[-1] in '，。、！？；：,.!?;:' or width(buf) + width(unit) > 5.0 + 1e-6):
                out.append(buf)
                buf = unit
            else:
                buf += unit
        if buf:
            out.append(buf)
    return out


def _en_words(original: str, t0: float, t1: float, emphasis: str, timed: list | None) -> list[dict]:
    of = _of()
    original = ' '.join(str(original or '').split())
    if not original:
        return []
    if timed:
        rows = []
        for word in timed:
            token = str(word.get('text') or '').strip()
            if not token:
                continue
            try:
                start, end = float(word['start']), float(word['end'])
            except (KeyError, TypeError, ValueError):
                continue
            if end > start:
                rows.append((token, start, end))
        if rows:
            return [{'w': token, 't0': start, 't1': end, 'key': of._en_key(token, emphasis)} for token, start, end in rows]
    tokens = _tokenize_secondary(original)
    weights = [max(width(token), 0.5) for token in tokens]
    total = sum(weights) or 1
    span = max(t1 - t0, 0.05)
    cursor = t0
    words = []
    for token, weight in zip(tokens, weights):
        dur = span * weight / total
        words.append({'w': token, 't0': cursor, 't1': cursor + dur, 'key': of._en_key(token, emphasis)})
        cursor += dur
    return words


def _en_on_lines(original: str, lines: list[tuple], emphasis: str) -> list[dict]:
    """English words on the subtitle lines they were spoken on, on the output clock.

    The same text-length clock as ``_clock_rough``: a word's share of the source text lands on
    the line holding that share, and within that line on its share of the kept time. Spreading
    the whole sentence over its first-to-last time put each word one clause late after a pause.
    """
    of = _of()
    tokens = _tokenize_secondary(original)
    if not tokens or not lines:
        return []
    weights = [max(1, len(' '.join(str(line[4] or '').split()))) for line in lines]
    clock, cursor = [], 0.0
    for line, weight in zip(lines, weights):
        clock.append((cursor, cursor + weight, line[2], line[3]))
        cursor += weight
    sizes = [len(token) + 1 for token in tokens]
    total = float(sum(sizes)) or 1.0

    def at(position: float) -> float:
        position = min(max(position, 0.0), cursor)
        for k0, k1, out_lo, out_hi in clock:
            if position <= k1 + 1e-9:
                return out_lo + (position - k0) * (out_hi - out_lo) / max(k1 - k0, 1e-9)
        return clock[-1][3]

    words, used = [], 0.0
    for token, size in zip(tokens, sizes):
        lo = used / total * cursor
        hi = (used + size) / total * cursor
        used += size
        mid = (lo + hi) / 2
        line = next((row for row in clock if mid <= row[1] + 1e-9), clock[-1])
        # A word stays inside one line's kept time; the gap between lines is silence.
        start = at(max(lo, line[0]))
        end = at(min(hi, line[1]))
        if end <= start:
            end = start + 0.04
        words.append({'w': token, 't0': start, 't1': end, 'key': of._en_key(token, emphasis)})
    return words


def _en_screens(english: list[dict], limit: int = _EN_SCREEN) -> list[list[int]]:
    """Index ranges of the English sentence, one source line wide each.

    Street keeps the whole English sentence up across its Chinese phrases. A sentence wider
    than one line is shown a line at a time, balanced, broken at a pause first and after
    punctuation when that still leaves a well-filled line, so "TO HAVE MORE TIME. I" does
    not end a line.
    """
    def chars(lo: int, hi: int) -> int:
        return max(0, sum(len(word['w']) + 1 for word in english[lo:hi]) - 1)

    if not english:
        return []
    runs, start = [], 0
    for index in range(1, len(english)):
        if english[index]['t0'] - english[index - 1]['t1'] >= 0.6:
            runs.append((start, index))
            start = index
    runs.append((start, len(english)))
    screens = []
    for lo, hi in runs:
        count = -(-chars(lo, hi) // limit)
        # Balanced lines: two 40-character halves, not 60 characters and an orphan word.
        line_width = min(limit, -(-chars(lo, hi) // count) + 6)
        start = lo
        while start < hi:
            end = start + 1
            while end < hi and chars(start, end + 1) <= line_width:
                end += 1
            if end < hi:
                for back in range(end - 1, start + 1, -1):
                    if re.search(r'[,.;:!?]$', english[back]['w']) and chars(start, back + 1) >= line_width * .55:
                        end = back + 1
                        break
            screens.append([start, end])
            start = end
    return screens


def _join_phrases(left: str, right: str) -> str:
    # Wrapping keeps Latin/European words whole and strips whitespace at the line edges.
    # Restore their separating space when two non-CJK caption phrases share a line again.
    from backend.services.studio.caption_layout import CJK
    if left and right and not left[-1].isspace() and not right[0].isspace():
        if not CJK.match(left[-1]) and not CJK.match(right[0]):
            if (left[-1].isalnum() or left[-1] in ',.;:!?»”\'"') and (right[0].isalnum() or right[0] in '¿¡«“\'"'):
                return left + ' ' + right
    return left + right


def _fit_pieces(pieces: list[str], span: int) -> list[str]:
    """Never ask for more phrases than frames. Extra pieces join the previous one."""
    of = _of()
    merged = list(pieces)
    while len(merged) > max(1, span):
        merged[-2] = of._join_phrases(merged[-2], merged[-1])
        merged.pop()
    return merged


def _timed_in_cue(cue, word_timing, scenes) -> list | None:
    """ASR words that overlap this cue, on the output clock. None when there is no sidecar."""
    of = _of()
    if not word_timing:
        return None
    start = float(of._get(cue, 'start', 0) or 0)
    end = float(of._get(cue, 'end', 0) or 0)
    rows = []
    for segment in word_timing:
        if not isinstance(segment, dict):
            continue
        words = segment.get('words')
        if not isinstance(words, list):
            words = [segment] if 'start' in segment and 'text' in segment else []
        for word in words:
            if not isinstance(word, dict):
                continue
            token = str(word.get('text') or '').strip()
            try:
                word_start, word_end = float(word['start']), float(word['end'])
            except (KeyError, TypeError, ValueError):
                continue
            if not token or word_end <= start or word_start >= end:
                continue
            mapped_start = of._map_time(max(word_start, start), scenes)
            mapped_end = of._map_time(min(word_end, end), scenes)
            if mapped_start is None or mapped_end is None or mapped_end <= mapped_start:
                continue
            rows.append({'text': token, 'start': mapped_start, 'end': mapped_end})
    return rows or None


def _groups(spoken: list, group_limit: float, max_sec: float | None = None) -> list[list]:
    """Phrases that share a line and a contiguous stretch of the output clock.

    A cut that removes the middle of a sentence leaves a gap. Those two sides are
    different moments, so the first phrase does not stay up through the other shot.
    """
    groups: list[list] = []
    current: list = []
    used = 0.0
    for item in spoken:
        piece_width = width(item[0])
        gap = current and item[3] > current[-1][4]
        too_long = bool(max_sec) and item[2] - current[0][1] > max_sec + 1e-6 if current else False
        # Split distinct sentences ending in ? / ! onto their own screen when each side is readable (>= 0.6s).
        sentence_break = (
            bool(current)
            and str(current[-1][0] or '').rstrip().endswith(('?', '!', '？', '！'))
            and (current[-1][2] - current[0][1]) >= 0.6 - 1e-6
            and (item[2] - item[1]) >= 0.6 - 1e-6
        )
        if current and (gap or too_long or sentence_break or used + piece_width > group_limit + 1e-6):
            groups.append(current)
            current = []
            used = 0.0
        current.append(item)
        used += piece_width
    if current:
        groups.append(current)
    return groups


def _close_blinks(moments: list[dict], words: list[dict], fps: int) -> None:
    """Hold a caption over a gap shorter than ``_BLINK`` instead of flashing an empty frame.

    Two cues 2 frames apart blanked the caption for 2 frames (O392-393); the preview never
    blinks between sentences. A real pause longer than that still clears the line.
    """
    of = _of()
    blink = of._BLINK
    ordered = sorted(moments, key=lambda moment: moment['t0'])
    for here, nxt in zip(ordered, ordered[1:]):
        gap = nxt['t0'] - here['t1']
        if 0 < gap <= blink + 1e-6:
            here['t1'] = nxt['t0']
            if here['zh']:
                here['zh'][-1]['t1'] = nxt['t0']
    frames = sorted(words, key=lambda word: word['start_frame'])
    for here, nxt in zip(frames, frames[1:]):
        gap = nxt['start_frame'] - here['end_frame']
        if 0 < gap <= round(blink * fps):
            here['end_frame'] = nxt['start_frame']


def _whole_word_mark(piece: str, mark: str) -> str:
    """The highlight grown to whole words: 差回 inside 出差回来 lights 出差回来."""
    from backend.services.studio.cjk_segment import crosses_word
    at = piece.find(mark)
    if at < 0:
        return mark
    end = at + len(mark)
    while at > 0 and crosses_word(piece[:at], piece[at:end]):
        at -= 1
    while end < len(piece) and crosses_word(piece[at:end], piece[end:]):
        end += 1
    return piece[at:end]


def _already_lit(text: str, used: set[str]) -> bool:
    """True when this highlight, or a longer/shorter form of it, already lit once this clip."""
    text = str(text or '').strip()
    if not text:
        return True
    if text in used:
        return True
    return any(text in prior or prior in text for prior in used if prior)


def _mark_accents(moments: list[dict], words: list[dict] | None = None) -> None:
    """One gold serif phrase per moment, not again for 3 seconds, and each text once a clip.

    dad_suit lit 24小时 at 4.9s and again at 25.7s, 纽约 twice, and 一套 after 买了一套.
    """
    of = _of()
    last = -9.0
    used: set[str] = set()
    for moment in moments:
        chosen = None
        for phrase in moment['zh']:
            text = phrase.get('hl') or phrase['s']
            if (phrase['key'] and len(phrase['s']) >= 2 and phrase['t0'] - last >= 3.0
                    and not of._already_lit(text, used)):
                chosen = phrase
                break
        for phrase in moment['zh']:
            phrase['acc'] = phrase is chosen
        if chosen is not None:
            last = chosen['t0']
            used.add(chosen.get('hl') or chosen['s'])
    if not words:
        return
    # Strip words[].emphasis only when uniqueness suppressed the same highlight (一套 after
    # 买了一套, a second 纽约). The 3s cooldown must not erase packaging emphasis — street
    # lime and multi-speaker cues still need the mark on the word that carries it.
    lit = {(round(phrase['t0'], 3), phrase.get('hl') or phrase['s'])
           for moment in moments for phrase in moment['zh'] if phrase.get('acc')}
    for word in words:
        mark = str(word.get('emphasis') or '').strip()
        if not mark:
            continue
        t0 = word['start_frame'] / 30
        if any(abs(t0 - at) < 0.05 and (mark == text or mark in text or text in mark)
               for at, text in lit):
            continue
        if of._already_lit(mark, used):
            word['emphasis'] = ''


def _short_topic(lines: list[str], speakers: list[dict]) -> str:
    of = _of()
    raw = (lines[0] if lines else '').strip()
    names = [item['name'] for item in speakers if item.get('name')]
    for _ in range(4):
        changed = False
        for name in names:
            for mark in (f'{name}：', f'{name}:'):
                if mark in raw:
                    raw = raw.replace(mark, '')
                    changed = True
        if not changed:
            break
    return of._clip_units(raw.strip().strip(of._PUNCT), 12)


def _timecode(seconds: float) -> str:
    whole = int(max(0, round(seconds)))
    hours, rem = divmod(whole, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f'{hours}:{minutes:02d}:{secs:02d}'
    return f'{minutes}:{secs:02d}'
