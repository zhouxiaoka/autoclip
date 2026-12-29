"""Layer 1 V3 Symmetric Bilingual Semantic Pager.

Single authoritative backend pagination engine for bilingual & monolingual captions:
- Completely symmetric across language pairs (zh+en, en+zh, ru/fr/es/pt/id/tr + en/zh).
- Uses CJK=1.0 / Latin=0.52 physical character-width model against template container geometry.
- 3-Tier strategy:
  - Tier 0: Direct LLM pre-paired `paired_screens` when supplied on a cue.
  - Tier 1: Keep <= `max_total_lines` (default 3) unsplit on one screen; only when >= 4 lines,
    split at paired primary/secondary clause/punctuation boundaries without producing unreadable
    punctuation-free fragments (e.g. `Cursor 是`, `不如沉下心`).
  - Tier 2: When no paired clause boundary exists, never blindly cut primary and secondary
    independently; preserve full semantic alignment and guarantee non-empty primary & secondary
    on every screen in bilingual mode.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any

_CJK_RE = re.compile(r'[\u4e00-\u9fff\u3400-\u4dbf\u3040-\u30ff\uac00-\ud7af\uff00-\uffef]')
_CYRILLIC_RE = re.compile(r'[\u0400-\u04ff]')
_LATIN_RE = re.compile(r'[A-Za-z]')

_CJK_CLAUSE_BREAK_RE = re.compile(r'[，。！？；：、]')
_LATIN_CLAUSE_BREAK_RE = re.compile(r'[,.;:!?](?:\s+|$)')
_TRAILING_PUNCT_RE = re.compile(r'[，。！？；：、,.;:!?]+$')

_DEFAULT_BOX_WIDTH_RATIO = 0.86
_DEFAULT_FONT_PX = 52
_DEFAULT_SECONDARY_SCALE = 0.65
_DEFAULT_MAX_TOTAL_LINES = 3


@dataclass(frozen=True)
class BilingualScreen:
    t0: float
    t1: float
    primary_text: str
    primary_lang: str
    secondary_text: str | None = None
    secondary_lang: str | None = None
    primary_words: tuple[dict[str, Any], ...] = ()
    emphasis: str = ''
    speaker: str = ''

    def to_fill_dict(self) -> dict[str, Any]:
        primary_obj: dict[str, Any] = {
            'text': self.primary_text,
            'lang': self.primary_lang,
        }
        if self.primary_words:
            primary_obj['words'] = [dict(w) for w in self.primary_words]
        secondary_obj = (
            {'text': self.secondary_text, 'lang': self.secondary_lang or detect_lang(self.secondary_text)}
            if self.secondary_text
            else None
        )
        out: dict[str, Any] = {
            't0': round(float(self.t0), 4),
            't1': round(float(self.t1), 4),
            'primary': primary_obj,
            'secondary': secondary_obj,
        }
        if self.emphasis:
            out['emphasis'] = self.emphasis
        if self.speaker:
            out['speaker'] = self.speaker
        return out


def detect_lang(text: str, hint: str = '') -> str:
    """Detect coarse language tag symmetrically from text (falling back to hint)."""
    s = (text or '').strip()
    if not s:
        return (hint or 'und').split('-')[0].lower() or 'und'
    cjk = len(_CJK_RE.findall(s))
    cyr = len(_CYRILLIC_RE.findall(s))
    lat = len(_LATIN_RE.findall(s))
    if cjk > 0 and cjk * 2 >= max(1, lat + cyr):
        if re.search(r'[\u3040-\u30ff]', s):
            return 'ja'
        if re.search(r'[\uac00-\ud7af]', s):
            return 'ko'
        return 'zh'
    if cyr > lat:
        return 'ru'
    if lat > 0:
        h = (hint or '').split('-')[0].lower()
        if h in ('en', 'fr', 'es', 'pt', 'de', 'id', 'tr', 'it', 'vi'):
            return h
        return 'en'
    return (hint or 'und').split('-')[0].lower() or 'und'


def visual_width_em(text: str) -> float:
    """Physical character-width model in CJK em units: CJK=1.0, Latin/digit=0.52, space=0.30."""
    total = 0.0
    for ch in (text or ''):
        if ch.isspace():
            total += 0.30
        elif _CJK_RE.match(ch):
            total += 1.0
        else:
            total += 0.52
    return total


def is_cjk_no_space(text: str) -> bool:
    """True when text is CJK-dominant and cannot be tokenized by whitespace alone."""
    s = (text or '').strip()
    if not s:
        return False
    cjk = len(_CJK_RE.findall(s))
    spaces = s.count(' ')
    return cjk >= 2 and spaces < max(2, cjk // 4)


def estimate_lines(
    text: str,
    *,
    canvas_w: int = 1080,
    box_width_ratio: float = _DEFAULT_BOX_WIDTH_RATIO,
    font_px: int = _DEFAULT_FONT_PX,
) -> int:
    """Estimate rendered line count from physical container width and CJK=1.0 / Latin=0.52 model."""
    s = ' '.join((text or '').split())
    if not s:
        return 0
    box_px = max(120.0, float(canvas_w) * max(0.15, min(1.0, float(box_width_ratio))))
    chars_per_line = max(4.0, box_px / max(14.0, float(font_px)))
    # Leave a small 6% word-wrap slack so borderline lines don't silently spill to line N+1.
    effective_cpl = max(4.0, chars_per_line * 0.94)
    w = visual_width_em(s)
    return max(1, int(math.ceil(w / effective_cpl)))


def estimate_bilingual_lines(
    primary: str,
    secondary: str,
    *,
    canvas_w: int = 1080,
    box_width_ratio: float = _DEFAULT_BOX_WIDTH_RATIO,
    font_px: int = _DEFAULT_FONT_PX,
) -> tuple[int, int, int]:
    """Return `(primary_lines, secondary_lines, total_lines)`."""
    p_lines = estimate_lines(primary, canvas_w=canvas_w, box_width_ratio=box_width_ratio, font_px=font_px)
    sec_font = max(18, int(round(font_px * _DEFAULT_SECONDARY_SCALE)))
    s_lines = (
        estimate_lines(secondary, canvas_w=canvas_w, box_width_ratio=box_width_ratio, font_px=sec_font)
        if (secondary or '').strip()
        else 0
    )
    return p_lines, s_lines, p_lines + s_lines


def _is_unreadable_fragment(text: str) -> bool:
    """Reject <=4 CJK-em punctuation-free fragments (e.g. `Cursor 是`, `不如沉下心`)."""
    s = (text or '').strip()
    if not s:
        return True
    if _TRAILING_PUNCT_RE.search(s):
        # Punctuation-ended clause like "没错。" or "Wait!" is a valid utterance if >=2 chars.
        core = _TRAILING_PUNCT_RE.sub('', s).strip()
        return visual_width_em(core) < 1.8
    # Without punctuation: reject very short hanging fragments (<=4 CJK chars or <=2 Latin words).
    if is_cjk_no_space(s):
        return visual_width_em(s) <= 4.2
    words = [w for w in s.split() if w]
    return len(words) <= 2 and visual_width_em(s) <= 4.2


def _split_clauses(text: str) -> list[str]:
    """Split text at natural punctuation/clause boundaries, keeping punctuation attached to its clause."""
    s = ' '.join((text or '').split())
    if not s:
        return []
    parts: list[str] = []
    if is_cjk_no_space(s):
        last = 0
        for m in _CJK_CLAUSE_BREAK_RE.finditer(s):
            end = m.end()
            chunk = s[last:end].strip()
            if chunk:
                parts.append(chunk)
            last = end
        tail = s[last:].strip()
        if tail:
            parts.append(tail)
    else:
        last = 0
        for m in _LATIN_CLAUSE_BREAK_RE.finditer(s):
            end = m.end()
            chunk = s[last:end].strip()
            if chunk:
                parts.append(chunk)
            last = end
        tail = s[last:].strip()
        if tail:
            parts.append(tail)
    return parts or [s]


def _best_clause_split(text: str) -> tuple[str, str] | None:
    """Find the most balanced punctuation/clause split `(left, right)` avoiding unreadable fragments."""
    clauses = _split_clauses(text)
    if len(clauses) < 2:
        return None
    sep = '' if is_cjk_no_space(text) else ' '
    total_w = max(1e-6, visual_width_em(text))
    best: tuple[float, str, str] | None = None
    for idx in range(1, len(clauses)):
        left = sep.join(clauses[:idx]).strip()
        right = sep.join(clauses[idx:]).strip()
        if not left or not right:
            continue
        if _is_unreadable_fragment(left) or _is_unreadable_fragment(right):
            continue
        balance = abs(visual_width_em(left) / total_w - 0.5)
        if best is None or balance < best[0]:
            best = (balance, left, right)
    return (best[1], best[2]) if best is not None else None


def _split_cjk_to_k_clauses(text: str, k: int) -> list[str]:
    """Split a CJK/no-space secondary string across `k` screens without ever dropping content.

    Prefers clause punctuation boundaries; if fewer than `k` clauses exist, holds the full
    string on every screen rather than cutting mid-word or leaving any screen empty.
    """
    s = ' '.join((text or '').split())
    if k <= 1 or not s:
        return [s] * max(1, k)
    clauses = _split_clauses(s)
    if len(clauses) < k:
        # Hold complete translation across screens rather than creating empty or broken halves.
        return [s] * k
    # Greedily merge clauses into exactly `k` balanced non-empty buckets.
    total_w = sum(visual_width_em(c) for c in clauses) or 1.0
    target = total_w / k
    buckets: list[list[str]] = []
    cur: list[str] = []
    cur_w = 0.0
    for idx, cl in enumerate(clauses):
        remaining_clauses = len(clauses) - idx
        remaining_buckets = k - len(buckets)
        cur.append(cl)
        cur_w += visual_width_em(cl)
        if remaining_buckets > 1 and (cur_w >= target * 0.85 or remaining_clauses == remaining_buckets):
            buckets.append(cur)
            cur = []
            cur_w = 0.0
    if cur:
        if len(buckets) < k:
            buckets.append(cur)
        else:
            buckets[-1].extend(cur)
    sep = '' if is_cjk_no_space(s) else ' '
    result = [sep.join(b).strip() for b in buckets]
    if len(result) != k or any(not item or _is_unreadable_fragment(item) for item in result):
        return [s] * k
    return result


def should_takeover_bilingual_cue(
    primary: str,
    secondary: str,
    *,
    canvas_w: int = 1080,
    box_width_ratio: float = _DEFAULT_BOX_WIDTH_RATIO,
    font_px: int = _DEFAULT_FONT_PX,
    max_total_lines: int = _DEFAULT_MAX_TOTAL_LINES,
) -> bool:
    """Return True when the V3 bilingual pager should take over a cue for legacy/V3 templates.

    Triggers on:
    1. Any bilingual cue whose estimated primary+secondary lines exceed `max_total_lines` (default 3);
    2. Any bilingual cue where secondary is CJK/no-space (fixes `_en_for_groups` en+zh drop bug).
    """
    p = (primary or '').strip()
    s = (secondary or '').strip()
    if not p or not s:
        return False
    if is_cjk_no_space(s):
        return True
    _, _, total = estimate_bilingual_lines(
        p,
        s,
        canvas_w=canvas_w,
        box_width_ratio=box_width_ratio,
        font_px=font_px,
    )
    return total > max(1, int(max_total_lines))


def _best_paired_clause_split(p_txt: str, s_txt: str) -> tuple[tuple[str, str], tuple[str, str]] | None:
    """Choose ONE aligned clause boundary across both primary and secondary languages.

    When both sides have equal clause counts, uses the exact same clause index `k`.
    When counts differ, picks `(i, j)` minimizing proportional position divergence
    so both sides stay semantically aligned and avoid unreadable fragments.
    """
    p_clauses = _split_clauses(p_txt)
    s_clauses = _split_clauses(s_txt)
    if len(p_clauses) < 2 or len(s_clauses) < 2:
        return None
    p_sep = '' if is_cjk_no_space(p_txt) else ' '
    s_sep = '' if is_cjk_no_space(s_txt) else ' '
    p_total = max(1e-6, visual_width_em(p_txt))
    s_total = max(1e-6, visual_width_em(s_txt))

    best: tuple[float, tuple[str, str], tuple[str, str]] | None = None
    if len(p_clauses) == len(s_clauses):
        for k in range(1, len(p_clauses)):
            p_l, p_r = p_sep.join(p_clauses[:k]).strip(), p_sep.join(p_clauses[k:]).strip()
            s_l, s_r = s_sep.join(s_clauses[:k]).strip(), s_sep.join(s_clauses[k:]).strip()
            if not (p_l and p_r and s_l and s_r):
                continue
            if _is_unreadable_fragment(p_l) or _is_unreadable_fragment(p_r) or _is_unreadable_fragment(s_l) or _is_unreadable_fragment(s_r):
                continue
            score = abs(visual_width_em(p_l) / p_total - 0.5)
            if best is None or score < best[0]:
                best = (score, (p_l, p_r), (s_l, s_r))
        return (best[1], best[2]) if best is not None else None

    s_candidates: list[tuple[str, str, float]] = []
    for j in range(1, len(s_clauses)):
        s_l, s_r = s_sep.join(s_clauses[:j]).strip(), s_sep.join(s_clauses[j:]).strip()
        if not (s_l and s_r) or _is_unreadable_fragment(s_l) or _is_unreadable_fragment(s_r):
            continue
        s_candidates.append((s_l, s_r, visual_width_em(s_l) / s_total))
    if not s_candidates:
        return None

    for i in range(1, len(p_clauses)):
        p_l, p_r = p_sep.join(p_clauses[:i]).strip(), p_sep.join(p_clauses[i:]).strip()
        if not (p_l and p_r) or _is_unreadable_fragment(p_l) or _is_unreadable_fragment(p_r):
            continue
        p_share = visual_width_em(p_l) / p_total
        for s_l, s_r, s_share in s_candidates:
            score = abs(p_share - s_share) + 0.35 * abs(p_share - 0.5)
            if best is None or score < best[0]:
                best = (score, (p_l, p_r), (s_l, s_r))
    return (best[1], best[2]) if best is not None else None


def paginate_bilingual_cue(
    primary: str,
    secondary: str,
    t0: float,
    t1: float,
    *,
    primary_lang: str = '',
    secondary_lang: str = '',
    canvas_w: int = 1080,
    box_width_ratio: float = _DEFAULT_BOX_WIDTH_RATIO,
    font_px: int = _DEFAULT_FONT_PX,
    max_total_lines: int = _DEFAULT_MAX_TOTAL_LINES,
    paired_screens: list[dict[str, Any]] | None = None,
    emphasis: str = '',
    speaker: str = '',
) -> list[BilingualScreen]:
    """Paginate one cue into 1..N semantically paired `BilingualScreen` items."""
    p_clean = ' '.join((primary or '').split())
    s_clean = ' '.join((secondary or '').split())
    if not p_clean:
        return []
    p_lang = detect_lang(p_clean, primary_lang)
    s_lang = detect_lang(s_clean, secondary_lang) if s_clean else None
    t0_f = float(t0)
    t1_f = max(t0_f + 0.05, float(t1))

    # Tier 0: LLM pre-paired screens (zero extra API call, already 100% aligned).
    if paired_screens:
        valid_pairs = [
            item
            for item in paired_screens
            if isinstance(item, dict) and str(item.get('primary') or '').strip()
        ]
        if valid_pairs:
            weights = [max(1.0, visual_width_em(str(item.get('primary') or ''))) for item in valid_pairs]
            total_w = sum(weights) or 1.0
            cursor = t0_f
            out: list[BilingualScreen] = []
            def _finite_opt(val: Any) -> float | None:
                if val is None or isinstance(val, bool) or not isinstance(val, (int, float)):
                    return None
                try:
                    num = float(val)
                except OverflowError:
                    return None
                return num if math.isfinite(num) else None

            # Validate supplied timestamps first; if any conflict with monotonic ordering,
            # fall back to clean ordered proportional timing across [t0_f, t1_f].
            use_supplied_times = True
            probe_cursor = t0_f
            for idx, (item, w) in enumerate(zip(valid_pairs, weights)):
                dur = (t1_f - t0_f) * (w / total_w)
                opt_t0 = _finite_opt(item.get('t0'))
                opt_t1 = _finite_opt(item.get('t1'))
                if opt_t0 is not None and opt_t0 < probe_cursor - 1e-6:
                    use_supplied_times = False
                    break
                p_t0 = max(probe_cursor, min(t1_f, opt_t0)) if opt_t0 is not None else probe_cursor
                if opt_t1 is not None and opt_t1 <= p_t0 + 1e-6:
                    use_supplied_times = False
                    break
                p_t1 = (
                    min(t1_f, opt_t1)
                    if opt_t1 is not None
                    else (t1_f if idx == len(valid_pairs) - 1 else min(t1_f, p_t0 + dur))
                )
                probe_cursor = max(p_t0 + 0.05, p_t1)

            for idx, (item, w) in enumerate(zip(valid_pairs, weights)):
                dur = (t1_f - t0_f) * (w / total_w)
                if use_supplied_times:
                    opt_t0 = _finite_opt(item.get('t0'))
                    opt_t1 = _finite_opt(item.get('t1'))
                else:
                    opt_t0 = None
                    opt_t1 = None
                seg_t0 = max(cursor, min(t1_f, opt_t0)) if opt_t0 is not None else cursor
                seg_t1 = (
                    min(t1_f, opt_t1)
                    if opt_t1 is not None
                    else (t1_f if idx == len(valid_pairs) - 1 else cursor + dur)
                )
                seg_t1 = max(seg_t0 + 0.05, min(t1_f, seg_t1)) if seg_t0 < t1_f else seg_t0 + 0.05
                cursor = seg_t1
                p_part = ' '.join(str(item.get('primary') or '').split())
                s_part = ' '.join(str(item.get('secondary') or '').split())
                if s_clean and not s_part:
                    s_part = s_clean
                out.append(
                    BilingualScreen(
                        t0=seg_t0,
                        t1=max(seg_t0 + 0.05, seg_t1),
                        primary_text=p_part,
                        primary_lang=p_lang,
                        secondary_text=s_part or None,
                        secondary_lang=s_lang if s_part else None,
                        emphasis=emphasis if emphasis and emphasis in p_part else '',
                        speaker=speaker,
                    )
                )
            return out

    # Tier 1 & Tier 2 recursive paired clause splitting (only when total_lines > max_total_lines).
    def _recurse(p_txt: str, s_txt: str, depth: int) -> list[tuple[str, str]]:
        _, _, total = estimate_bilingual_lines(
            p_txt,
            s_txt,
            canvas_w=canvas_w,
            box_width_ratio=box_width_ratio,
            font_px=font_px,
        )
        if total <= max_total_lines or depth >= 6:
            return [(p_txt, s_txt)]
        if not s_txt:
            p_split = _best_clause_split(p_txt)
            if p_split is None:
                return [(p_txt, '')]
            return _recurse(p_split[0], '', depth + 1) + _recurse(p_split[1], '', depth + 1)
        paired = _best_paired_clause_split(p_txt, s_txt)
        if paired is not None:
            (p_l, p_r), (s_l, s_r) = paired
            return _recurse(p_l, s_l, depth + 1) + _recurse(p_r, s_r, depth + 1)
        # Tier 2: no paired punctuation/clause boundary on both sides -> NEVER cut one side blindly
        # or leave a screen without translation; keep intact on one screen.
        return [(p_txt, s_txt)]

    pairs = _recurse(p_clean, s_clean, 0)
    # Hard invariant: in bilingual mode, every screen MUST have non-empty primary & secondary.
    if s_clean:
        pairs = [(p, s if s else s_clean) for p, s in pairs if p]
    weights = [max(1.0, visual_width_em(p)) for p, _ in pairs]
    total_w = sum(weights) or 1.0
    cursor = t0_f
    screens: list[BilingualScreen] = []
    for idx, ((p_part, s_part), w) in enumerate(zip(pairs, weights)):
        seg_t1 = t1_f if idx == len(pairs) - 1 else min(t1_f, cursor + (t1_f - t0_f) * (w / total_w))
        screens.append(
            BilingualScreen(
                t0=cursor,
                t1=max(cursor, seg_t1),
                primary_text=p_part,
                primary_lang=p_lang,
                secondary_text=s_part or None,
                secondary_lang=s_lang if s_part else None,
                emphasis=emphasis if emphasis and emphasis in p_part else '',
                speaker=speaker,
            )
        )
        cursor = seg_t1
    return screens
