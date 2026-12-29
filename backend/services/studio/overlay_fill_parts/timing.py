"""Timeline alignment, cross-cut phrase placement, and screen splitting for overlay_fill."""
from __future__ import annotations

import math
import re

from backend.services.studio.caption_layout import LIST_PREFIX, width

_EDITORIAL_SCREEN = 8
_SCREEN_SEC = 2.6


def _of():
    from backend.services.studio import overlay_fill as m
    return m


def _kept_spans(start: float, end: float, scenes) -> list[tuple[float, float, float, float]]:
    """Each kept overlap as (source start, source end, output start, output end)."""
    start, end = float(start or 0), float(end or 0)
    if end <= start:
        return []
    if not scenes:
        return [(start, end, start, end)]
    from backend.services.studio.audio import scene_duration
    from backend.services.studio.packaging_render import timeline
    spans = []
    for scene, (src_start, src_end, offset) in zip(scenes, timeline(scenes)):
        lo, hi = max(start, float(src_start)), min(end, float(src_end))
        if hi <= lo:
            continue
        length = scene_duration(scene)
        out_start = max(offset, offset + lo - float(src_start))
        out_end = min(offset + length, offset + hi - float(src_start))
        if out_end > out_start:
            spans.append((lo, hi, out_start, out_end))
    return spans


def _source_words(cue, word_timing) -> list | None:
    """ASR words overlapping this cue, still on the source clock."""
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
            rows.append({'text': token, 'start': max(word_start, start), 'end': min(word_end, end)})
    rows.sort(key=lambda item: (item['start'], item['end']))
    return rows or None


def _align_phrase_times(pieces: list[str], words: list, start: float, end: float) -> list[tuple[str, float, float]] | None:
    """Give each phrase the source interval of the words it covers. None when the text does not line up."""
    def norm(value: str) -> str:
        return re.sub(r'[\s，。、！？：；,.!?¿¡]+', '', value).lower()

    cursor = 0
    rows = []
    for piece in pieces:
        target = norm(piece)
        if not target:
            continue
        if cursor >= len(words):
            return None
        acc = ''
        t0 = t1 = None
        while cursor < len(words) and target not in acc:
            acc += norm(words[cursor]['text'])
            if t0 is None:
                t0 = float(words[cursor]['start'])
            t1 = float(words[cursor]['end'])
            cursor += 1
            if len(acc) > len(target) + 12 and target not in acc:
                return None
        if t0 is None or t1 is None or t1 <= t0:
            return None
        rows.append((piece, max(start, t0), min(end, t1)))
    return rows or None


def _length_bounds(pieces: list[str], start: float, end: float) -> list[tuple[str, float, float]]:
    weights = [max(width(piece), 1) for piece in pieces]
    total_weight = sum(weights) or 1
    span = max(end - start, 0.05)
    cursor = start
    rows = []
    for piece, weight in zip(pieces, weights):
        dur = span * weight / total_weight
        rows.append((piece, cursor, cursor + dur))
        cursor += dur
    if rows:
        piece, t0, _t1 = rows[-1]
        rows[-1] = (piece, t0, end)
    return rows


def _hold_phrases(placed: list[tuple], line_limit: float | None = None) -> list[tuple]:
    """A phrase under about 0.6s joins a neighbour on the same side of a cut.

    80小时 and 15小时 were on screen for 0.37s. Join only when the combined line still
    fits; otherwise the phrase borrows time from a touching neighbour. Merging across a
    removed gap would replay the line on the next shot.
    """
    of = _of()

    def fits(left: str, right: str) -> bool:
        if not line_limit:
            return True
        return width(of._join_phrases(left, right)) <= float(line_limit) + 1e-6

    items = list(placed)
    skipped: set[int] = set()
    guard = 0
    while guard < 32:
        guard += 1
        short = next((index for index, item in enumerate(items)
                      if index not in skipped and item[2] - item[1] < of._MIN_PHRASE_SEC - 1e-3), None)
        if short is None:
            break
        item = items[short]
        prev = items[short - 1] if short else None
        nxt = items[short + 1] if short + 1 < len(items) else None
        if prev is not None and prev[2] >= item[1] - 0.05 and fits(prev[0], item[0]):
            items[short - 1] = (of._join_phrases(prev[0], item[0]), prev[1], max(prev[2], item[2]), prev[3], max(prev[4], item[4]))
            del items[short]
            skipped.clear()
            continue
        if nxt is not None and item[2] >= nxt[1] - 0.05 and fits(item[0], nxt[0]):
            items[short + 1] = (of._join_phrases(item[0], nxt[0]), item[1], max(item[2], nxt[2]), item[3], max(item[4], nxt[4]))
            del items[short]
            skipped.clear()
            continue
        if not of._borrow_time(items, short):
            skipped.add(short)
    return items


def _borrow_time(items: list[tuple], short: int) -> bool:
    """A short phrase that cannot share a line takes time from a touching neighbour.

    Both keep at least 0.6s; time never crosses a cut, because only touching phrases trade.
    """
    of = _of()
    item = items[short]
    fps = next((it[3] / it[1] for it in items if it[1] > 0 and it[3] > 0), 30.0)
    need = max(1, round(of._MIN_PHRASE_SEC * fps)) - (item[4] - item[3])
    keep = round(of._MIN_PHRASE_SEC * fps)
    for side in (1, -1):
        index = short + side
        if not 0 <= index < len(items):
            continue
        other = items[index]
        touching = other[3] == item[4] if side == 1 else other[4] == item[3]
        spare = (other[4] - other[3]) - keep
        if not touching or spare <= 0:
            continue
        take = min(need, spare)
        if side == 1:
            cut = item[4] + take
            items[short] = (item[0], item[1], cut / fps, item[3], cut)
            items[index] = (other[0], cut / fps, other[2], cut, other[4])
        else:
            cut = item[3] - take
            items[short] = (item[0], cut / fps, item[2], cut, item[4])
            items[index] = (other[0], other[1], cut / fps, other[3], cut)
        need -= take
        if need <= 0:
            return True
    return False


def cue_lines(cue_start: float, cue_end: float, rows: list[tuple], scenes) -> list[tuple] | None:
    """The subtitle lines a packaged cue was built from, as (src lo, src hi, out lo, out hi, text).

    Packaging groups consecutive draft lines (``packaging.draft_lines``: rows clipped to each
    scene, in timeline order) and stamps the cue with the first line's start and the last
    line's end. A cue across a cold open can therefore run backwards in source time
    (1245.78 -> 1236.22). Rebuilding the lines the same way recovers the real spoken parts.
    None when the rows do not reproduce the cue's bounds.
    """
    if not rows or not scenes:
        return None
    from backend.services.studio.audio import scene_duration
    from backend.services.studio.packaging_render import timeline
    lines = []
    for scene, (src_start, src_end, offset) in zip(scenes, timeline(scenes)):
        src_start, src_end = float(src_start), float(src_end)
        length = scene_duration(scene)
        for start, end, text, _speaker in rows:
            if end <= src_start or start >= src_end:
                continue
            lo, hi = max(start, src_start), min(end, src_end)
            if hi - lo < min(.15, (end - start) * .2):
                continue
            out_lo = offset + lo - src_start
            out_hi = min(offset + length, offset + hi - src_start)
            if out_hi > out_lo:
                lines.append((lo, hi, out_lo, out_hi, text))
    cue_start, cue_end = float(cue_start or 0), float(cue_end or 0)
    for first, line in enumerate(lines):
        if abs(line[0] - cue_start) > .05:
            continue
        for last in range(first, min(len(lines), first + 40)):
            if abs(lines[last][1] - cue_end) <= .05:
                return lines[first:last + 1]
    return None


def _clock_rough(pieces: list[str], lines: list[tuple], text: str = '') -> list[tuple]:
    """Split the pieces over the lines by text length, then lay each line's pieces over its kept time.

    The translation follows the source line by line, so a piece's share of the Chinese text
    lands on the same share of the source text: 我完全不同意 stays on "I completely disagree."
    Lines get their own length of the clock, so silence and cuts between lines take no text.

    Pieces go to lines in order, each to the line holding most of it, except that a line is
    not left empty while there are pieces to spare: dad_suit e put 带了巧克力 on the line after
    "He brought chocolate." and the screen was blank for 3.2s while he said it. A line that
    still gets nothing is covered by the piece before it. When the cue has exactly one
    clause per line (他把在机场买的东西全带回来了，带了巧克力，...), clause k is line k.
    """
    of = _of()
    weights = [max(1, len(' '.join(str(line[4] or '').split()))) for line in lines]
    clock = []
    cursor = 0.0
    for line, weight in zip(lines, weights):
        clock.append((cursor, cursor + weight, line[2], line[3]))
        cursor += weight
    bounds = of._length_bounds(pieces, 0.0, cursor)
    if not bounds:
        return []
    count, n_lines = len(bounds), len(clock)

    def miss(i: int, k: int) -> float:
        _piece, c0, c1 = bounds[i]
        k0, k1 = clock[k][0], clock[k][1]
        return 1.0 - max(0.0, min(c1, k1) - max(c0, k0)) / max(c1 - c0, 1e-6)

    skip = 1.0 if count >= n_lines else 0.0
    clause_of = of._clause_index(pieces, text) if text else None
    if clause_of is not None and max(clause_of) + 1 == n_lines and sorted(clause_of) == clause_of:
        return of._lay_lines(bounds, clause_of, clock)
    inf = float('inf')
    cost = [[inf] * n_lines for _ in range(count)]
    back = [[-1] * n_lines for _ in range(count)]
    for k in range(n_lines):
        cost[0][k] = miss(0, k) + skip * k
    for i in range(1, count):
        for k in range(n_lines):
            best, arg = inf, -1
            for j in range(k + 1):
                value = cost[i - 1][j] + skip * max(0, k - j - 1)
                if value < best - 1e-9:
                    best, arg = value, j
            cost[i][k] = best + miss(i, k)
            back[i][k] = arg
    last = min(range(n_lines), key=lambda k: cost[count - 1][k] + skip * (n_lines - 1 - k))
    assign = [0] * count
    assign[-1] = last
    for i in range(count - 1, 0, -1):
        assign[i - 1] = back[i][assign[i]]
    return of._lay_lines(bounds, assign, clock)


def _clause_index(pieces: list[str], text: str) -> list[int] | None:
    """Which comma-separated clause of the cue each piece falls in, or None if they do not tile it."""
    clauses = [''.join(part.split()) for part in re.split(r'[，。！？；、,.!?;]+', text)]
    clauses = [part for part in clauses if part]
    if ''.join(''.join(piece.split()) for piece in pieces) != ''.join(clauses):
        return None
    ends, acc = [], 0
    for part in clauses:
        acc += len(part)
        ends.append(acc)
    out, at = [], 0
    for piece in pieces:
        size = len(''.join(piece.split()))
        mid = at + size / 2
        out.append(next(index for index, end in enumerate(ends) if mid < end or index == len(ends) - 1))
        at += size
    return out


def _lay_lines(bounds: list[tuple], assign: list[int], clock: list[tuple]) -> list[tuple]:
    of = _of()
    count = len(bounds)
    rough = []
    for k, (_k0, _k1, out_lo, out_hi) in enumerate(clock):
        mine = [bounds[i][0] for i in range(count) if assign[i] == k]
        if mine:
            rough.extend(of._length_bounds(mine, out_lo, out_hi))
        elif rough:
            piece, t0, _t1 = rough[-1]
            rough[-1] = (piece, t0, out_hi)
    first = assign[0]
    if first > 0 and rough:
        piece, _t0, t1 = rough[0]
        rough[0] = (piece, clock[0][2], t1)
    return rough


def _place_on_lines(pieces: list[str], lines: list[tuple], total: int, fps: int, source_words, line_limit: float | None, text: str = '') -> list[tuple]:
    """Every piece once, on the kept footage where its line is spoken."""
    of = _of()
    rough = None
    aligned = of._align_phrase_times(pieces, source_words, min(l[0] for l in lines), max(l[1] for l in lines)) if source_words else None
    if aligned:
        mapped = []
        for piece, t0, t1 in aligned:
            best = None
            best_len = 0.0
            for lo, hi, out_lo, out_hi, _text in lines:
                ov0, ov1 = max(t0, lo), min(t1, hi)
                if ov1 - ov0 > best_len + 1e-6:
                    best_len = ov1 - ov0
                    scale = (out_hi - out_lo) / max(hi - lo, 1e-6)
                    best = (piece, out_lo + (ov0 - lo) * scale, out_lo + (ov1 - lo) * scale)
            if best is None:
                mapped = None
                break
            mapped.append(best)
        if mapped and all(b[1] >= a[1] for a, b in zip(mapped, mapped[1:])):
            rough = mapped
    if rough is None:
        rough = of._clock_rough(pieces, lines, text)
    placed = of._place_rough(rough, total, fps, None)
    if len(placed) < len(rough):
        # Frame rounding pushed a piece past its end. Retile the run so none is lost.
        first, last = of._frames(rough[0][1], fps), min(total, max(of._frames(rough[-1][2], fps), of._frames(rough[0][1], fps) + len(rough)))
        counts = of._frame_counts(max(1, last - first), [max(width(piece), 1) for piece, _a, _b in rough])
        placed, cursor = [], first
        for (piece, _a, _b), count in zip(rough, counts):
            if count <= 0 or cursor >= total:
                continue
            placed.append((piece, cursor / fps, (cursor + count) / fps, cursor, cursor + count))
            cursor += count
    return of._hold_phrases(placed, line_limit)


def _once_per_clip(pieces: list[str], cue_start: float, cue_end: float, scenes, total: int, fps: int, source_words, line_limit: float | None = None, lines: list[tuple] | None = None, text: str = '') -> list[tuple]:
    """Place each phrase on the output clock once, at the moment it is spoken.

    A cue that crosses a cut used to restart its whole phrase list inside every shot.
    Phrases are timed across the cue, then mapped through the shots. A phrase the cut
    removes entirely is dropped. A phrase the cut splits is kept on the shot that holds
    most of it, so a sliver at the end of the first shot does not eat the line.
    One shot that contains the whole cue keeps the old frame tiling, so a single scene
    still meets the caption page exactly.
    """
    of = _of()
    spans = of._kept_spans(cue_start, cue_end, scenes)
    whole = bool(spans) and len(spans) == 1 and abs(spans[0][0] - cue_start) <= 1e-3 and abs(spans[0][1] - cue_end) <= 1e-3
    if lines and not whole:
        # The cue's own subtitle lines, in timeline order and on kept footage only. The span
        # [cue_start, cue_end] also covers removed source time and other shots (a cold open),
        # and a length split over it dropped phrases that were spoken in a kept shot.
        return of._place_on_lines(pieces, lines, total, fps, source_words, line_limit, text)
    if not spans:
        return []
    src_lo, src_hi, out_lo, out_hi = spans[0]
    aligned = of._align_phrase_times(pieces, source_words, cue_start, cue_end) if source_words else None
    if whole and not aligned:
        frames = of._clip_frames(out_lo, out_hi, total, fps)
        if frames is None:
            return []
        shown = of._fit_pieces(pieces, frames[1] - frames[0])
        counts = of._frame_counts(frames[1] - frames[0], [max(width(piece), 1) for piece in shown])
        cursor = frames[0]
        placed = []
        for piece, count in zip(shown, counts):
            placed.append((piece, cursor / fps, (cursor + count) / fps, cursor, cursor + count))
            cursor += count
        return of._hold_phrases(placed, line_limit)
    bounds = aligned or of._length_bounds(pieces, cue_start, cue_end)
    rough = []
    for piece, t0, t1 in bounds:
        best = None
        best_len = 0.0
        for span_lo, span_hi, span_out, span_end in spans:
            ov0, ov1 = max(t0, span_lo), min(t1, span_hi)
            if ov1 <= ov0 + 1e-4:
                continue
            length = ov1 - ov0
            if length <= best_len:
                continue
            best_len = length
            scale = (span_end - span_out) / max(span_hi - span_lo, 1e-6)
            best = (piece, span_out + (ov0 - span_lo) * scale, span_out + (ov1 - span_lo) * scale)
        if best:
            rough.append(best)
    return of._place_rough(rough, total, fps, line_limit)


def _place_rough(rough: list[tuple], total: int, fps: int, line_limit: float | None) -> list[tuple]:
    of = _of()
    placed = []
    for piece, ot0, ot1 in rough:
        start = of._frames(ot0, fps)
        end = of._frames(ot1, fps)
        if end <= start:
            end = start + 1
        if placed and start < placed[-1][4]:
            start = placed[-1][4]
        if start >= total:
            continue
        end = min(end, total)
        if end <= start:
            continue
        placed.append((piece, start / fps, end / fps, start, end))
    return of._hold_phrases(placed, line_limit)


def _split_long_screens(spoken: list, fps: int) -> list:
    """A screen that stays up over 2.6s splits at a natural break into two.

    The preview turns a screen about every 1.5s. A slow 8-character phrase held for 3s
    reads as a stuck caption. Each half gets time by its share of the characters.
    """
    of = _of()
    out = []
    for piece, t0, t1, f0, f1 in spoken:
        halves = of._wrap_units(piece, math.ceil(width(piece) / 2) + 1) if t1 - t0 > of._SCREEN_SEC and width(piece) >= 6 else [piece]
        if len(halves) != 2 or min(width(half) for half in halves) < 2:
            out.append((piece, t0, t1, f0, f1))
            continue
        share = width(halves[0]) / max(1e-6, width(piece))
        mid_t = t0 + (t1 - t0) * share
        mid_f = max(f0 + 1, min(f1 - 1, f0 + int(round((f1 - f0) * share))))
        out.append((halves[0], t0, mid_t, f0, mid_f))
        out.append((halves[1], mid_t, t1, mid_f, f1))
    return out


def _en_for_groups(english: list[dict], groups: list[list], timed: bool) -> list[list[dict]]:
    """Each English word on exactly one editorial screen: the one saying the same part.

    Overlap on a proportional clock put a word on both sides of a turn (O99 "and I gave
    them...", O219 "travel that much. They don't travel that much."). Without ASR times a
    screen takes the share of the sentence its Chinese is of the cue, the cut moved to a
    nearby comma or full stop, and its words are re-spread over that screen. With ASR times a
    word belongs to the screen holding its midpoint.
    """
    if not english or not groups:
        return [[] for _ in groups]
    # V3 symmetric guard (Round 13c #27): when the secondary language is CJK/no-space
    # (e.g. English primary + Chinese secondary), whitespace tokenization yields 1 token
    # whose midpoint would drop Chinese completely from earlier screens. Split at CJK clause
    # boundaries across groups, or hold complete Chinese across all screens — never drop it.
    from backend.services.studio.overlay_fill_parts.bilingual_pager import (
        _split_cjk_to_k_clauses,
        is_cjk_no_space,
    )

    joined_sec = ' '.join(str(w.get('w') or '') for w in english).strip()
    if len(groups) > 1 and is_cjk_no_space(joined_sec) and len(english) < len(groups):
        parts = _split_cjk_to_k_clauses(joined_sec, len(groups))
        out_cjk: list[list[dict]] = []
        for group, part in zip(groups, parts):
            t0, t1 = group[0][1], group[-1][2]
            out_cjk.append([{'w': part, 't0': t0, 't1': t1, 'key': False}])
        return out_cjk
    # The punctuation in "一、" or "1." is not a clause boundary.
    prefix = LIST_PREFIX.match(' '.join(w['w'] for w in english))
    first_end = 2 if prefix and prefix.group().strip() == english[0]['w'] else 1
    if timed:
        out = [[] for _ in groups]
        for word in english:
            mid = (word['t0'] + word['t1']) / 2
            index = next((i for i, group in enumerate(groups) if mid < group[-1][2] - 1e-6), len(groups) - 1)
            out[index].append(word)
        if first_end == 2:
            # The marker is typography. Leave every spoken word on its ASR clock.
            first = next(page for page in out if page)
            if len(first) == 1:
                following = next(page for page in out if page and page is not first)
                following.insert(0, first.pop())
        return out
    zh = [sum(width(item[0]) for item in group) for group in groups]
    total_zh = sum(zh) or 1.0
    sizes = [max(width(word['w']), 0.5) + 0.5 for word in english]
    total_en = float(sum(sizes)) or 1.0
    ends = []
    acc = 0.0
    for size in sizes:
        acc += size
        ends.append(acc / total_en)
    ideal, share = [], 0.0
    for count in zh[:-1]:
        share += count / total_zh
        ideal.append(min(range(len(english)), key=lambda i: abs(ends[i] - share)) + 1)
    cuts = []
    for index, cut in enumerate(ideal):
        low = cuts[-1] + 1 if cuts else first_end
        high = len(english) - (len(ideal) - index)
        if high < low:
            # Too few words to split without emptying a page.
            return [english] * len(groups)
        cut = min(high, max(low, cut))
        # Prefer a clause end within two words, without emptying a neighbour.
        near = [c for c in range(max(low, cut - 2), min(high, cut + 2) + 1) if english[c - 1]['w'][-1:] in ',.;:?!，。、！？；：']
        if near:
            cut = min(near, key=lambda c: abs(c - cut))
        cuts.append(max(cuts[-1] if cuts else 0, min(cut, len(english))))
    bounds = [0] + cuts + [len(english)]
    out = []
    for group, lo, hi in zip(groups, bounds, bounds[1:]):
        slice_ = english[lo:hi]
        t0, t1 = group[0][1], group[-1][2]
        weight = sum(len(word['w']) for word in slice_) or 1
        cursor, words = t0, []
        for word in slice_:
            dur = (t1 - t0) * len(word['w']) / weight
            words.append(dict(word, t0=cursor, t1=cursor + dur))
            cursor += dur
        out.append(words)
    return out
