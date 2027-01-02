"""Snap clip boundaries so a clip never starts or ends in the middle of a sentence or a thought.

ASR subtitle rows are often half sentences, and the content pipeline picks clips on row edges,
so clips ended on "It seems like" or "having this". Two passes:

1. `sentence_bounds` (always, no model): cut inside a row at its sentence end when the row holds
   one ("...responsible. It seems like" ends after "responsible."), otherwise extend to the row
   that finishes the sentence; start at the first full sentence the same way. Pauses count as
   sentence ends only when the transcript has no punctuation (e.g. Japanese ASR). A trailing
   question is dropped: it is the next topic, not this answer.
2. `refine_with_model` (when a text model is available): show the rows around both cuts and let
   the model pick where the question starts and where the answer is finished. Every choice is
   validated and snapped by pass 1; anything implausible keeps pass 1.
"""
from __future__ import annotations

import logging
import re
from collections.abc import Callable

from backend.pipeline.editorial_v2.discourse_rules import (
    is_dangling_eof_clause,
    is_question_clause,
    is_topic_pivot_opener,
)

logger = logging.getLogger(__name__)

TERMINAL = re.compile(r'(?:[.?!。？！…؟۔।॥]»?|[」』"”])\s*$')
INNER_END = re.compile(r'[.?!。？！…؟۔।॥]+["”」』»]?(?=\s|$)|[。？！؟۔।॥]')
PUNCT = re.compile(r'[.,?!。，？！、،؟۔।॥]')
QUESTION = re.compile(r'(\?|？|؟|ですか|ますか|でしょうか|吗|呢)["”」』»]?\s*$')
# Japanese ASR has no punctuation: polite sentence-final forms still mark a finished sentence.
JA_END = re.compile(r'(です|ます|ました|でした|ございます|ません|でしょう|ですね|ますね|ですよ|ますよ)\s*$')
COLD_OPEN_CONNECTOR = re.compile(
    r'^(?:>>\s*)?(?:所以(?:现在|说|呢|其实)?|因此|正因(?:为)?如此|这也就是为什么|这就是为什么|结果就是)'
)
COLD_OPEN_LEAD_MAX_SEC = 10.0
COLD_OPEN_GAP_MAX_SEC = 2.0
TRAILING_BARE_STUB = re.compile(
    r'^(?:>>\s*)?(?:所以|然后|但是|不过|那么|而且|因为|其实|那|对吧|还有|另外|也就是说|'
    r'So|And|But|Well|Because|However|Therefore)[,，.。…\s]*$',
    re.IGNORECASE,
)
TRAILING_HOST_PROMPT_STUB = re.compile(
    r'^(?:>>\s*)?(?:可能你(?:那时候|当时)?|那你(?:当时|觉得|那时候)?|你那时候|你当时|最后一个问题|还有一个问题)'
)
TRAILING_QUESTION_SEC = 20  # look this far back from the end for the next topic's question
ANSWER_STUB_SEC = 12        # an answer shorter than this after the question is the next topic's opening
TOPIC_PIVOT_MAX_SEC = 14.0  # look this far back from EOF for an unanswered topic-pivot or dangling clause
PAUSE_SEC = 0.6
MAX_LEAD_SEC = 20      # how far a start may move back to reach its sentence start (a question's opening)
MAX_TAIL_SEC = 25      # how far an end may move forward to finish its sentence
CONTEXT_BEFORE, CONTEXT_AFTER = 40, 75
MODEL_MAX_EXTEND = 60  # the model may extend the end by at most this much


Row = tuple[float, float, str]


def rows_from_entries(entries) -> list[Row]:
    from backend.pipeline.quality import to_seconds
    rows = []
    for entry in entries:
        try:
            rows.append((to_seconds(entry['start_time']), to_seconds(entry['end_time']), str(entry.get('text') or '').strip()))
        except (KeyError, ValueError):
            continue
    return sorted(r for r in rows if r[2])


def punctuated(rows: list[Row]) -> bool:
    """Enough rows have punctuation, and some of it ends a sentence: commas alone don't show where one ends."""
    return (
        bool(rows)
        and sum(bool(PUNCT.search(r[2])) for r in rows) >= len(rows) * 0.3
        and any(INNER_END.search(r[2]) for r in rows)
    )


def ends_sentence(rows: list[Row], index: int, has_punct: bool | None = None) -> bool:
    text = rows[index][2]
    if index + 1 < len(rows) and rows[index + 1][2].lstrip().startswith('>>'):
        return True  # an explicit speaker turn ends even an unpunctuated ASR answer
    if TERMINAL.search(text) or (JA_END.search(text) and not QUESTION.search(text)):
        return True
    if has_punct is None:
        has_punct = punctuated(rows)
    if has_punct:
        return index + 1 >= len(rows)
    return index + 1 >= len(rows) or rows[index + 1][0] - rows[index][1] >= PAUSE_SEC


def _inner_ends(text: str) -> list[int]:
    """Character offsets just after each sentence end inside `text` (not at its very end)."""
    return [m.end() for m in INNER_END.finditer(text) if text[m.end():].strip()]


def _time_at(row: Row, offset: int) -> float:
    s, e, text = row
    return s + (e - s) * offset / max(len(text), 1)


def _index_at(rows: list[Row], t: float) -> int | None:
    for i, (s, e, _) in enumerate(rows):
        if s <= t < e or (i + 1 < len(rows) and e <= t < rows[i + 1][0]):
            return i
    return None


def _end_cut(rows: list[Row], last: int, end: float, has_punct: bool) -> tuple[int, int]:
    """(row index, char offset) where the sentence running through `end` finishes."""
    i = last
    while True:
        text = rows[i][2]
        if ends_sentence(rows, i, has_punct):
            return i, len(text)
        inner = _inner_ends(text)
        if inner:
            return i, inner[-1]
        if i + 1 < len(rows) and rows[i + 1][1] - end <= MAX_TAIL_SEC:
            i += 1
            continue
        return i, len(text)


def _build_sentence_spans(
    rows: list[Row],
    first: int,
    last_i: int,
    last_offset: int,
    has_punct: bool,
) -> list[tuple[int, int, int, int, str]]:
    """Segment `rows[first..last_i]` (up to `last_offset` in `last_i`) into `(sr, so, er, eo, text)` spans."""
    spans: list[tuple[int, int, int, int, str]] = []
    cur_sr, cur_so = first, 0
    parts: list[str] = []

    for idx in range(first, last_i + 1):
        full_txt = rows[idx][2]
        txt = full_txt[:last_offset] if idx == last_i else full_txt
        if not txt:
            continue
        if idx > first and full_txt.lstrip().startswith('>>') and parts:
            prev_txt = rows[idx - 1][2]
            spans.append((cur_sr, cur_so, idx - 1, len(prev_txt), ' '.join(parts).strip()))
            parts = []
            cur_sr, cur_so = idx, 0

        inners = [o for o in _inner_ends(txt)]
        pos = 0
        for cut_o in inners:
            seg = txt[pos:cut_o].strip()
            if seg:
                if not parts:
                    cur_sr, cur_so = idx, pos
                parts.append(seg)
            if parts:
                spans.append((cur_sr, cur_so, idx, cut_o, ' '.join(parts).strip()))
                parts = []
            pos = cut_o
            while pos < len(txt) and txt[pos] == ' ':
                pos += 1
            cur_sr, cur_so = idx, pos

        rem = txt[pos:].strip()
        if rem:
            if not parts:
                cur_sr, cur_so = idx, pos
            parts.append(rem)

        is_end_here = (
            (idx == last_i)
            or ends_sentence(rows, idx, has_punct)
            or (not has_punct and bool(re.search(r'[\u4e00-\u9fff]', txt)))
        )
        if is_end_here and parts:
            eo = last_offset if idx == last_i else len(full_txt)
            spans.append((cur_sr, cur_so, idx, eo, ' '.join(parts).strip()))
            parts = []
            if idx + 1 <= last_i:
                cur_sr, cur_so = idx + 1, 0

    if parts:
        spans.append((cur_sr, cur_so, last_i, last_offset, ' '.join(parts).strip()))
    return [sp for sp in spans if sp[4]]


def _span_end_time(rows: list[Row], er: int, eo: int) -> float:
    return rows[er][1] if eo >= len(rows[er][2]) else _time_at(rows[er], eo)


def _span_start_time(rows: list[Row], sr: int, so: int) -> float:
    return rows[sr][0] if so <= 0 else _time_at(rows[sr], so)


def _drop_trailing_question(rows: list[Row], i: int, offset: int, first: int, has_punct: bool, end_time: float) -> tuple[int, int]:
    """End before the next topic: a question near the end followed by only the opening of its answer."""
    # 1. Explicit `>>` speaker-turn scan (catches declarative host lead-ins before `?` or lexical question)
    for j in range(i, first, -1):
        if rows[j][0] < end_time - TRAILING_QUESTION_SEC:
            break
        if not rows[j][2].lstrip().startswith('>>'):
            continue
        turn = []
        for k in range(j, len(rows)):
            if rows[k][0] > end_time + MAX_TAIL_SEC or (k > j and rows[k][2].lstrip().startswith('>>')):
                break
            turn.append(rows[k])
        questions = [r for r in turn if is_question_clause(r[2])]
        if questions and end_time - questions[-1][1] <= ANSWER_STUB_SEC:
            return j - 1, len(rows[j - 1][2])

    # 2. Sentence-span rollback: handles unpunctuated ZH 2-row questions ("那个是哪一年 / 开始写这个剧")
    #    and multi-sentence compound EN host questions ("Do you expect... builders. Do you expect...?").
    spans = _build_sentence_spans(rows, first, i, offset, has_punct)
    if len(spans) >= 2:
        q_idx: int | None = None
        for idx_s in range(len(spans) - 1, 0, -1):
            sr, so, er, eo, stxt = spans[idx_s]
            sp_end = _span_end_time(rows, er, eo)
            if sp_end < end_time - TRAILING_QUESTION_SEC:
                break
            if is_question_clause(stxt):
                if end_time - sp_end <= ANSWER_STUB_SEC:
                    q_idx = idx_s
                break
        if q_idx is not None:
            # Walk backward past all contiguous/compound question sentences (e.g. Sentence 1 + Sentence 2 of host question)
            land_idx = q_idx - 1
            while land_idx > 0 and is_question_clause(spans[land_idx][4]):
                land_idx -= 1
            if not is_question_clause(spans[land_idx][4]):
                return spans[land_idx][2], spans[land_idx][3]

    return i, offset


def _drop_trailing_pivot_or_dangling(
    rows: list[Row],
    i: int,
    offset: int,
    first: int,
    has_punct: bool,
    end_time: float,
) -> tuple[int, int]:
    """Roll back unanswered trailing topic-pivot openers or EOF-truncated dangling clauses to the last closed sentence."""
    spans = _build_sentence_spans(rows, first, i, offset, has_punct)
    if len(spans) < 2:
        return i, offset

    at_transcript_eof = (i >= len(rows) - 1) and (offset >= len(rows[i][2].rstrip()))

    # (a) Check unanswered declarative topic-pivot opener near the end (e.g. "Another version of this for the US is...")
    for idx_s in range(len(spans) - 1, 0, -1):
        sr, so, er, eo, stxt = spans[idx_s]
        sp_start = _span_start_time(rows, sr, so)
        if end_time - sp_start > TOPIC_PIVOT_MAX_SEC:
            break
        if is_topic_pivot_opener(stxt):
            prev_span = spans[idx_s - 1]
            if not is_dangling_eof_clause(prev_span[4]) and not is_question_clause(prev_span[4]):
                return prev_span[2], prev_span[3]

    # (b) When cut reached transcript EOF on a syntactically truncated/dangling sentence, step back to last closed sentence
    if at_transcript_eof and is_dangling_eof_clause(spans[-1][4]):
        land_idx = len(spans) - 2
        while land_idx >= 0:
            cand_txt = spans[land_idx][4]
            cand_end = _span_end_time(rows, spans[land_idx][2], spans[land_idx][3])
            if end_time - cand_end > TOPIC_PIVOT_MAX_SEC:
                break
            if not is_dangling_eof_clause(cand_txt) and not is_question_clause(cand_txt):
                return spans[land_idx][2], spans[land_idx][3]
            land_idx -= 1

    return i, offset


def _start_cut(rows: list[Row], first: int, start: float, has_punct: bool) -> tuple[int, int]:
    """(row index, char offset) of the first full sentence at or before `start`."""
    if first == 0 or ends_sentence(rows, first - 1, has_punct):
        return first, 0
    inner = _inner_ends(rows[first][2])
    if inner:  # the row starts with the tail of the previous sentence: begin at the next one
        text = rows[first][2]
        offset = inner[0]
        while offset < len(text) and text[offset] == ' ':
            offset += 1
        return first, offset
    i = first
    while i > 0 and start - rows[i - 1][1] <= MAX_LEAD_SEC:
        i -= 1
        inner = _inner_ends(rows[i][2])
        if not inner and (i == 0 or ends_sentence(rows, i - 1, has_punct)):
            return (i, 0) if start - rows[i][0] <= MAX_LEAD_SEC else (first, 0)
        if inner:
            offset = inner[-1] + (1 if rows[i][2][inner[-1]:inner[-1] + 1] == ' ' else 0)
            return (i, offset) if start - _time_at(rows[i], offset) <= MAX_LEAD_SEC else (first, 0)
    return first, 0


def _absorb_leading_anchor(
    rows: list[Row], s_row: int, s_off: int, has_punct: bool, min_start: float,
) -> tuple[int, int]:
    """Pull start back one sentence when a clip cold-opens on a bare causal conclusion ('所以现在…')."""
    if s_off != 0 or s_row <= 0:
        return s_row, s_off
    if not COLD_OPEN_CONNECTOR.search(rows[s_row][2].lstrip()):
        return s_row, s_off
    if rows[s_row][0] - rows[s_row - 1][1] > COLD_OPEN_GAP_MAX_SEC:
        return s_row, s_off
    cand_row, cand_off = _start_cut(rows, s_row - 1, rows[s_row - 1][0], has_punct)
    cand_t = rows[cand_row][0] if cand_off == 0 else _time_at(rows[cand_row], cand_off)
    if cand_t < min_start or rows[s_row][0] - cand_t > COLD_OPEN_LEAD_MAX_SEC:
        return s_row, s_off
    return cand_row, cand_off


def _drop_trailing_fragment(
    rows: list[Row],
    e_row: int,
    e_off: int,
    s_row: int,
    silences: SilenceFinder | None,
) -> tuple[int, int, bool]:
    """Drop a dangling next-sentence connector ('所以') or unfinished host prompt stub after a pause."""
    if e_row <= s_row or e_off < len(rows[e_row][2]):
        return e_row, e_off, False
    r_start, r_end, r_text = rows[e_row]
    stripped = r_text.strip()
    dur = r_end - r_start
    is_bare = dur <= 2.2 and bool(TRAILING_BARE_STUB.match(stripped))
    is_prompt_stub = (
        dur <= 3.2
        and not TERMINAL.search(stripped)
        and not QUESTION.search(stripped)
        and bool(TRAILING_HOST_PROMPT_STUB.search(stripped))
    )
    if not (is_bare or is_prompt_stub):
        return e_row, e_off, False
    prev_end = rows[e_row - 1][1]
    gap = r_start - prev_end
    has_pause = gap >= (0.18 if is_bare else 0.45)
    if not has_pause and silences is not None:
        has_pause = any(
            (g[1] - g[0]) >= 0.20 and prev_end - 0.5 <= g[0] <= r_start + 0.4
            for g in silences(prev_end - 0.6, r_end)
        )
    if not has_pause:
        return e_row, e_off, False
    return e_row - 1, len(rows[e_row - 1][2]), True


def sentence_bounds(
    rows: list[Row],
    start: float,
    end: float,
    silences: SilenceFinder | None = None,
    *,
    min_start: float = float('-inf'),
) -> tuple[float, float]:
    """(start, end) on complete sentences, within MAX_LEAD_SEC / MAX_TAIL_SEC.

    With `silences`, both cuts snap to real pauses in the audio: subtitle rows carry no word
    timing, so a cut estimated inside a row can be a few hundred ms into the next sentence.
    """
    if not rows:
        return start, end
    first = _index_at(rows, start + 0.05)
    if first is None:
        first = next((i for i, r in enumerate(rows) if r[0] >= start), None)
    last = _index_at(rows, end - 0.05)
    if first is None or last is None or last < first:
        return start, end
    has_punct = punctuated(rows)
    s_row, s_off = _start_cut(rows, first, start, has_punct)
    s_row, s_off = _absorb_leading_anchor(rows, s_row, s_off, has_punct, min_start)
    e_row, e_off = _end_cut(rows, last, end, has_punct)
    cut_end = rows[e_row][1] if e_off >= len(rows[e_row][2]) else _time_at(rows[e_row], e_off)
    q_row, q_off = _drop_trailing_question(rows, e_row, e_off, s_row, has_punct, cut_end)
    dropped_tail = False
    q_end = rows[q_row][1] if q_off >= len(rows[q_row][2]) else _time_at(rows[q_row], q_off)
    if (q_row, q_off) != (e_row, e_off) and q_end - (rows[s_row][0]) >= (end - start) * 0.58:  # never gut the clip to drop a question
        e_row, e_off = q_row, q_off
        cut_end = q_end
        dropped_tail = True
    f_row, f_off, f_dropped = _drop_trailing_fragment(rows, e_row, e_off, s_row, silences)
    if f_dropped and rows[f_row][1] - rows[s_row][0] >= (end - start) * 0.58:
        e_row, e_off = f_row, f_off
        cut_end = rows[e_row][1]
        dropped_tail = True
    p_row, p_off = _drop_trailing_pivot_or_dangling(rows, e_row, e_off, s_row, has_punct, cut_end)
    p_end = rows[p_row][1] if p_off >= len(rows[p_row][2]) else _time_at(rows[p_row], p_off)
    if (p_row, p_off) != (e_row, e_off) and p_end - (rows[s_row][0]) >= (end - start) * 0.58:
        e_row, e_off = p_row, p_off
        dropped_tail = True
    new_start = rows[s_row][0] if s_off == 0 else _time_at(rows[s_row], s_off)
    if e_off >= len(rows[e_row][2]):
        # A short tail keeps the last word from being clipped, without running into the next row.
        nxt = rows[e_row + 1][0] if e_row + 1 < len(rows) else rows[e_row][1] + 0.4
        new_end = max(rows[e_row][1], min(rows[e_row][1] + 0.4, nxt))
    else:
        new_end = _time_at(rows[e_row], e_off) + 0.25
    if new_end - new_start < 1:
        return start, end
    if silences is not None:
        min_end = new_start + (end - start) * 0.6
        estimate = rows[e_row][1] if e_off >= len(rows[e_row][2]) else _time_at(rows[e_row], e_off)
        new_end = _snap_end(rows, e_row, e_off, estimate, min_end, silences, allow_extend=not dropped_tail) or new_end
        new_start = _snap_start(new_start, silences, inner=s_off > 0)
    return round(new_start, 3), round(new_end, 3)


SilenceFinder = Callable[[float, float], list[tuple[float, float]]]
MATCH_SEC = 1.3          # a sentence end estimated inside a row may be off by this much either way
MIN_CHAR_SEC = 0.03      # speech takes at least this long per character (bounds an estimate's drift)
BREATH_SEC = 0.5         # a pause this long is a clear breath between statements
PARAGRAPH_SEC = 1.2      # a pause this long right after a row ends a whole passage
END_SEARCH_FORWARD = 10.0
PARAGRAPH_REACH = 4.0


def _cut_window(rows: list[Row], row: int, offset: int, estimate: float) -> tuple[float, float]:
    """Where the pause after this cut can really be: text before the cut is spoken before it, text after after it."""
    s, e, text = rows[row]
    if offset >= len(text):
        nxt = rows[row + 1][0] if row + 1 < len(rows) else e + 0.9
        next_turn = row + 1 < len(rows) and rows[row + 1][2].lstrip().startswith('>>')
        return e - 0.4, max(e, nxt) + (0 if next_turn else .5)
    before, after = len(text[:offset].replace(' ', '')), len(text[offset:].replace(' ', ''))
    return max(s + before * MIN_CHAR_SEC, estimate - MATCH_SEC), min(e - after * MIN_CHAR_SEC, estimate + MATCH_SEC)


def _later_ends(rows: list[Row], row: int, offset: int, limit: float):
    """(row, offset, estimated time) of each later sentence end, stopping before the next question."""
    for i in range(row, len(rows)):
        if rows[i][0] > limit:
            return
        text = rows[i][2]
        if i > row and text.lstrip().startswith('>>'):
            return
        offsets = [o for o in _inner_ends(text) if i > row or o > offset]
        if ends_sentence(rows, i, None) and (i > row or offset < len(text)):
            offsets.append(len(text))
        for o in offsets:
            if re.search(r'[?？؟]["”」』»]?\s*$', text[:o]) or (o == len(text) and QUESTION.search(text)):
                return
            yield i, o, _time_at(rows[i], o)


def _pause_in(gaps, lo: float, hi: float, near: float, min_sec: float = 0.0):
    fit = [(s, e) for s, e in gaps if lo <= s <= hi and e - s >= min_sec]
    return min(fit, key=lambda g: (g[1] - g[0] < BREATH_SEC, abs(g[0] - near))) if fit else None


def _snap_end(
    rows: list[Row],
    row: int,
    offset: int,
    estimate: float,
    min_end: float,
    silences: SilenceFinder,
    *,
    allow_extend: bool = True,
) -> float | None:
    """End inside a real pause after a finished sentence, preferring the end of a whole passage.

    1. A pause where the chosen sentence ends (the estimate inside a row may drift, bounded by
       how fast the words around the cut can be spoken).
    2. The speaker runs straight on: finish the next sentence that ends on a clear breath, then
       on any pause, never past the next question.
    3. A long pause (the passage is over) within PARAGRAPH_REACH after that: extend to it.
    """
    gaps = [g for g in silences(estimate - MATCH_SEC, estimate + END_SEARCH_FORWARD + PARAGRAPH_REACH + 2) if g[0] >= min_end]
    lo, hi = _cut_window(rows, row, offset, estimate)
    pause, end_row, end_offset = _pause_in(gaps, lo, hi, estimate), row, offset
    if pause is None and allow_extend:
        later = list(_later_ends(rows, row, offset, estimate + END_SEARCH_FORWARD))
        for min_sec in (BREATH_SEC, 0.0):
            for i, o, t in later:
                pause = _pause_in(gaps, *_cut_window(rows, i, o, t), t, min_sec)
                if pause:
                    end_row, end_offset = i, o
                    break
            if pause:
                break
    if pause is None:
        return None
    if allow_extend:
        for s, e in gaps:  # the passage ends in a long pause just after: keep it whole
            if pause[0] < s <= pause[0] + PARAGRAPH_REACH and e - s >= PARAGRAPH_SEC:
                rows_before = [r for r in rows[end_row:] if r[0] < s]
                added = [rows[end_row][2][end_offset:], *(r[2] for r in rows_before[1:])]
                if rows_before and abs(rows_before[-1][1] - s) <= 0.6 and not any(t.lstrip().startswith('>>') or QUESTION.search(t) or re.search(r'[?？؟]', t) for t in added):
                    pause = (s, e)
                break
    return pause[0] + min(0.3, (pause[1] - pause[0]) / 2)


def _snap_start(estimate: float, silences: SilenceFinder, *, inner: bool) -> float:
    """Start at the end of the pause just before the first word, so no tail of the previous line leaks in.

    A row start is close (ASR may include a little leading silence): never move it into the first words.
    If the previous sentence's trailing syllable bled <=0.65s past `estimate` followed by a clear silence
    valley (>=0.28s) within 1.5s, snap past that residual tail into the end of the valley.
    """
    ahead = 0.8 if inner else 0.35
    all_gaps = silences(estimate - 1.5, estimate + 1.5)
    gaps = [g for g in all_gaps if estimate - 1.2 <= g[1] <= estimate + ahead]
    if not gaps:
        tail_valleys = [
            g for g in all_gaps
            if 0.0 <= (g[0] - estimate) <= 0.65 and (g[1] - g[0]) >= 0.28 and (g[1] - estimate) <= 1.5
        ]
        if tail_valleys:
            s, e = tail_valleys[0]
            return max(s, e - min(0.08, (e - s) / 2))
        return estimate
    s, e = min(gaps, key=lambda g: abs(g[1] - estimate))
    return max(s, e - min(0.12, (e - s) / 2))


def detect_leading_residual_tail(video, *, noise_db: int = -30, max_tail_sec: float = 0.65, min_valley_sec: float = 0.30) -> dict[str, float] | None:
    """Detect an isolated residual tail (<0.65s) at t=0 followed by a clear silence valley (>=0.30s) within 1.5s."""
    gaps = audio_silences(video, noise_db=noise_db, min_sec=min_valley_sec)(0.0, 2.0)
    for s, e in gaps:
        if 0.02 <= s <= max_tail_sec and (e - s) >= min_valley_sec and e <= 1.55:
            return {
                'tail_end': round(s, 3),
                'silence_end': round(e, 3),
                'valley_dur': round(e - s, 3),
                'trim_start': round(max(s, e - 0.08), 3),
            }
    return None


_DANGLING_TAIL_RE = re.compile(r'^(?:所以|然后|但是|不过|那么|那|而且|因为|可能你|你那时候|对吧|就是|其实)')


def detect_trailing_residual_fragment(
    video,
    duration: float,
    srt_cues: list[dict[str, float | str]],
    *,
    noise_db: int = -30,
    min_valley_sec: float = 0.20,
    max_fragment_sec: float = 2.6,
) -> dict[str, float | str] | None:
    """Tail Guard: detect a dangling incomplete trailing fragment after a clean sentence end & silence valley."""
    if not srt_cues or duration < 6.0:
        return None
    last = srt_cues[-1]
    l_start = float(last.get('start', duration))
    l_end = float(last.get('end', duration))
    l_txt = str(last.get('text') or '').strip()
    frag_dur = max(0.0, duration - l_start)
    if frag_dur > max_fragment_sec:
        return None
    is_dangling = (len(l_txt) <= 4) or bool(_DANGLING_TAIL_RE.search(l_txt))
    if not is_dangling:
        return None
    prev_end = float(srt_cues[-2].get('end', 0.0)) if len(srt_cues) >= 2 else 0.0
    # Confirm silence valley directly via ffmpeg silencedetect (ASR timestamps often omit inter-cue gaps!)
    gaps = audio_silences(video, noise_db=noise_db, min_sec=min_valley_sec)(max(0.0, prev_end - 0.8), min(duration, l_end))
    valley = next((g for g in gaps if g[0] >= prev_end - 0.8 and g[0] <= l_start + 1.2 and (g[1] - g[0]) >= min_valley_sec), None)
    gap_before = l_start - prev_end
    if valley is None and gap_before < 0.18:
        return None
    trim_end = round((valley[0] + min(0.28, (valley[1] - valley[0]) * 0.5)) if valley else (prev_end + min(0.25, gap_before * 0.5)), 3)
    trim_end = max(prev_end - 0.2, min(duration - 0.1, trim_end))
    return {
        'dropped_text': l_txt,
        'prev_end': round(prev_end, 3),
        'frag_start': round(l_start, 3),
        'frag_end': round(l_end, 3),
        'trim_end': round(trim_end, 3),
    }


def _adaptive_voice_band_silences(
    video,
    lo: float,
    hi: float,
    *,
    min_sec: float = 0.2,
) -> list[tuple[float, float]]:
    """Fallback voice-band (`280–3400Hz`) dynamic-range pause detector when `-25dB` BGM masks `-32dB` `silencedetect`."""
    import subprocess
    from backend.core.optional_deps import safe_import_optional
    from backend.services import render_limits
    from backend.utils.ffmpeg_utils import get_ffmpeg_path

    np = safe_import_optional("numpy", reason="voice_band_silence_fallback")
    if np is None:
        return []

    dur = max(0.5, hi - lo)
    cmd = [
        get_ffmpeg_path(),
        '-v', 'error',
        *render_limits.input_args(),
        '-ss', f'{lo:.3f}',
        '-t', f'{dur:.3f}',
        '-i', str(video),
        '-vn', '-ac', '1', '-ar', '16000',
        '-af', 'highpass=f=280,lowpass=f=3400',
        '-f', 's16le', '-',
    ]
    cmd, priority = render_limits.low_priority(cmd)
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=30, check=False, **priority)
        raw = getattr(proc, 'stdout', b'')
    except (OSError, subprocess.SubprocessError):
        return []
    if not isinstance(raw, (bytes, bytearray)) or len(raw) < 1600:
        return []

    samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    hop = 400  # 25ms @ 16kHz
    n_frames = samples.size // hop
    if n_frames < 8:
        return []
    rms = np.sqrt(np.mean(samples[: n_frames * hop].reshape(n_frames, hop) ** 2, axis=1))
    p10 = float(np.percentile(rms, 10))
    p80 = float(np.percentile(rms, 80))
    # Require genuine speech-over-BGM dynamic contrast so constant tones/silence don't invent pauses
    if p80 < 0.015 or (p80 / max(1e-5, p10)) < 2.2:
        return []

    thr = min(p80 * 0.44, max(0.008, p10 + 0.25 * (p80 - p10)))
    is_quiet = rms <= thr
    min_frames = max(1, int(round(min_sec / 0.025)))
    valleys: list[tuple[float, float]] = []
    run_start: int | None = None
    for idx_f, q_flag in enumerate(is_quiet):
        if q_flag and run_start is None:
            run_start = idx_f
        elif not q_flag and run_start is not None:
            if idx_f - run_start >= min_frames:
                valleys.append((round(lo + run_start * 0.025, 3), round(lo + idx_f * 0.025, 3)))
            run_start = None
    if run_start is not None and (n_frames - run_start) >= min_frames:
        valleys.append((round(lo + run_start * 0.025, 3), round(lo + n_frames * 0.025, 3)))
    return valleys


def audio_silences(video, noise_db: int = -32, min_sec: float = 0.2) -> SilenceFinder:
    """Silence intervals (absolute seconds) in a window of the source audio, via ffmpeg silencedetect + BGM fallback."""
    import subprocess
    from backend.services import render_limits
    from backend.utils.ffmpeg_utils import get_ffmpeg_path

    def find(lo: float, hi: float) -> list[tuple[float, float]]:
        lo = max(0.0, lo)
        win_dur = max(0.5, hi - lo)
        cmd = [get_ffmpeg_path(), '-hide_banner', '-nostats', *render_limits.input_args(), '-ss', f'{lo:.3f}', '-t', f'{win_dur:.3f}',
               '-i', str(video), '-vn', '-af', f'silencedetect=noise={noise_db}dB:d={min_sec}', '-f', 'null', '-']
        cmd, priority = render_limits.low_priority(cmd)
        try:
            log = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8',
                                 errors='replace', timeout=60, check=False, **priority).stderr
        except (OSError, subprocess.SubprocessError):
            return []
        # Pause detection is optional. Reader failures must keep text-based cuts usable.
        # Explicit UTF-8 also avoids Windows locale decoding failures in pipe readers.
        if isinstance(log, (bytes, bytearray)):
            log = log.decode('utf-8', errors='replace')
        if not isinstance(log, str):
            return []
        out, begin = [], None
        for line in log.splitlines():
            if 'silence_start:' in line:
                begin = lo + float(line.split('silence_start:')[1].split()[0])
            elif 'silence_end:' in line and begin is not None:
                out.append((begin, lo + float(line.split('silence_end:')[1].split('|')[0])))
                begin = None
        if not out and (hi - lo) >= 2.0:
            out = _adaptive_voice_band_silences(video, lo, hi, min_sec=min_sec)
        return out

    return find


BOUNDARY_PROMPT = (
    '你是访谈剪辑师。lines 是一段访谈的原字幕（已按时间排序，常被切成半句），start_line 与 end_line 是当前片段的首尾行。'
    '请调整首尾，让片段从一个完整问题或观点的开头开始，到这个回答或观点真正讲完才结束：'
    '开头不要突兀地从缺乏主语背景的因果连词或指代词（如“所以现在…”“因此…”“那这个…”）冷启动——若紧邻的前一两句交代了所谈主题或问题，请向前把主题句包含进来；'
    '结尾不能停在半句话，不能在对方刚开始回答时结束，绝对不能以主持人抛出的下一个问题结尾（即使原字幕没有问号，如「那个是哪一年…」「Do you expect…」），'
    '也不能带上下一句刚开头的连接词残片（如句末孤立的“所以”“可能你那时候…”）或开启下一个话题的起手句（如「另外还有一个…」「Another version of this…」）。'
    '可以向前或向后移动，但不要合并下一个话题。返回 JSON：{"start_line":0,"end_line":0,"reason":"..."}。'
)


def refine_with_model(rows: list[Row], start: float, end: float, call: Callable[[str, dict], dict], silences: SilenceFinder | None = None) -> tuple[float, float] | None:
    window = [(i, r) for i, r in enumerate(rows) if start - CONTEXT_BEFORE <= r[0] <= end + CONTEXT_AFTER]
    if len(window) < 3:
        return None
    ids = {i: n for n, (i, _) in enumerate(window)}
    first, last = _index_at(rows, start + 0.05), _index_at(rows, end - 0.05)
    if first not in ids or last not in ids:
        return None
    result = call(BOUNDARY_PROMPT, {'lines': [{'id': n, 'text': r[2]} for n, (_, r) in enumerate(window)],
                                    'start_line': ids[first], 'end_line': ids[last]})
    s_id, e_id = (result or {}).get('start_line'), (result or {}).get('end_line')
    if not (isinstance(s_id, int) and isinstance(e_id, int) and 0 <= s_id <= e_id < len(window)):
        return None
    new_start, new_end = window[s_id][1][0], window[e_id][1][1]
    length, original = new_end - new_start, end - start
    # Reject drastic rewrites: the model should adjust edges, not pick a different clip.
    if new_end > end + MODEL_MAX_EXTEND or new_start < start - CONTEXT_BEFORE or length < original * 0.6 or length > original + MODEL_MAX_EXTEND + 15:
        return None
    return sentence_bounds(rows, new_start, new_end, silences)


def neighbor_limits(clips: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """How far each clip's model refinement may reach: not past its neighbours' original edges.

    Clips are refined one by one in parallel, so each model call only sees its own clip. Without
    this limit two adjacent clips were both "finished" into the same span (RC156 Win QA #7: two
    drafts with an identical 0.0-57.8s scene). A clip may still keep its own original range.
    """
    order = sorted(range(len(clips)), key=lambda i: clips[i])
    limits = [(float('-inf'), float('inf'))] * len(clips)
    for n, i in enumerate(order):
        start, end = clips[i]
        lo = min(clips[order[n - 1]][1], start) if n > 0 else float('-inf')
        hi = max(clips[order[n + 1]][0], end) if n + 1 < len(order) else float('inf')
        limits[i] = (lo, hi)
    return limits


def refine_clips(rows: list[Row], clips: list[tuple[float, float]], call: Callable[[str, dict], dict] | None = None,
                 silences: SilenceFinder | None = None, *, refine_indices: set[int] | None = None) -> list[tuple[float, float]]:
    """Sentence-snapped bounds for every clip; model-refined where the model gives a valid answer.

    A model answer that reaches into a neighbouring clip keeps pass 1 instead.
    """
    limits = neighbor_limits(clips)
    snapped = [sentence_bounds(rows, s, e, silences, min_start=lo) for (s, e), (lo, _hi) in zip(clips, limits)]
    if call is None or not rows:
        return snapped

    from backend.core.job_budget import budget_expired
    from backend.pipeline.concurrency import map_chunks

    def one(item):
        idx, (s, e), fallback, (lo, hi) = item
        if refine_indices is not None and idx not in refine_indices:
            return fallback
        if budget_expired():
            return fallback
        try:
            refined = refine_with_model(rows, s, e, call, silences)
        except Exception as error:  # noqa: BLE001 - boundary polish never blocks output
            logger.warning('Boundary refinement fell back: %s', type(error).__name__)
            return fallback
        if refined is None:
            return fallback
        if refined[0] < lo or refined[1] > hi:
            logger.info('Boundary refinement crossed a neighbouring clip; keeping sentence bounds')
            return fallback
        return refined

    items = list(zip(range(len(clips)), clips, snapped, limits))
    return map_chunks(one, items)
