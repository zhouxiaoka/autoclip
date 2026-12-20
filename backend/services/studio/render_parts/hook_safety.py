"""Safe plain-hook typography and opening-subtitle deduplication for Studio renders."""
from __future__ import annotations

import re
import textwrap
from difflib import SequenceMatcher
from typing import Sequence

_PUNCT_RE = re.compile(r"[^\w\u4e00-\u9fff]+", re.UNICODE)
_CJK_RE = re.compile(r"[\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]")


def _normalize_text(text: str | None) -> str:
    if not text:
        return ""
    cleaned = _PUNCT_RE.sub(" ", text.lower()).strip()
    return re.sub(r"\s+", " ", cleaned)


def _is_cjk_dominant(text: str) -> bool:
    non_space = re.sub(r"\s+", "", text)
    if not non_space:
        return False
    return len(_CJK_RE.findall(non_space)) / len(non_space) >= 0.3


def plain_hook_fontsize(w: int, h: int) -> int:
    """Scale plain-hook font size from min(w, h) with safe caps so 1080p landscape stays ~42-46px."""
    base = min(max(1, int(w)), max(1, int(h)))
    if int(w) >= int(h):
        return max(20, min(46, round(base * 0.041)))
    return max(22, min(52, round(base * 0.048)))


def format_plain_hook(hook: str, w: int, h: int) -> str:
    """Wrap a plain opening hook adaptively for CJK/Latin & aspect ratio, strictly capped at <=2 lines."""
    text = re.sub(r"\s+", " ", (hook or "").strip())
    if not text:
        return ""
    cjk = _is_cjk_dominant(text)
    if int(w) >= int(h):
        width = 18 if cjk else 34
    else:
        width = 12 if cjk else 22

    if cjk:
        lines = [text[i : i + width] for i in range(0, len(text), width)]
    else:
        lines = textwrap.wrap(text, width=width, break_long_words=True, break_on_hyphens=True)

    if len(lines) <= 2:
        return "\n".join(lines)
    second = lines[1].rstrip(" ,.;:，。；：")
    if len(second) >= width:
        second = second[: max(1, width - 1)].rstrip()
    return f"{lines[0]}\n{second}…"


_TIME_STR_RE = re.compile(r"^(\d{1,2}):(\d{2}):(\d{2})(?:[,.](\d{1,3}))?$")


def _parse_seconds(val) -> float | None:
    if isinstance(val, (int, float)):
        return float(val)
    if isinstance(val, str):
        raw = val.strip()
        if not raw:
            return None
        try:
            return float(raw)
        except ValueError:
            m = _TIME_STR_RE.match(raw)
            if m:
                h, mn, s, ms = m.groups()
                ms_val = int(ms.ljust(3, "0")) if ms else 0
                return int(h) * 3600 + int(mn) * 60 + int(s) + ms_val / 1000.0
    return None


def _unpack_entry(entry) -> tuple[float, float, str] | None:
    if isinstance(entry, dict):
        start = _parse_seconds(entry.get("start"))
        if start is None:
            start = _parse_seconds(entry.get("start_time"))
        end = _parse_seconds(entry.get("end"))
        if end is None:
            end = _parse_seconds(entry.get("end_time"))
        if start is None or end is None:
            return None
        return start, end, str(entry.get("text") or "")
    if isinstance(entry, (tuple, list)):
        if len(entry) == 3:
            start, end = _parse_seconds(entry[0]), _parse_seconds(entry[1])
            return (start, end, str(entry[2] or "")) if (start is not None and end is not None) else None
        if len(entry) >= 4:
            if isinstance(entry[2], str):
                start, end = _parse_seconds(entry[0]), _parse_seconds(entry[1])
                return (start, end, str(entry[2] or "")) if (start is not None and end is not None) else None
            start, end = _parse_seconds(entry[1]), _parse_seconds(entry[2])
            return (start, end, str(entry[3] or "")) if (start is not None and end is not None) else None
    return None


def should_skip_duplicate_hook(
    hook: str | None,
    entries: Sequence | None,
    scene_start: float,
    *,
    window_sec: float = 4.5,
    threshold: float = 0.65,
) -> bool:
    """Return True when the opening hook duplicates the first 0-4.5s spoken subtitles."""
    norm_hook = _normalize_text(hook)
    if not norm_hook:
        return True
    if not entries:
        return False

    window_end = float(scene_start) + float(window_sec)
    opening_parts: list[str] = []
    for raw_entry in entries:
        unpacked = _unpack_entry(raw_entry)
        if unpacked is None:
            continue
        start, end, text = unpacked
        if end > float(scene_start) and start < window_end and text.strip():
            opening_parts.append(text)
    if not opening_parts:
        return False

    norm_sub = _normalize_text(" ".join(opening_parts))
    if not norm_sub:
        return False

    # Compact strings (space-stripped) handle CJK & punctuation spacing differences cleanly.
    compact_hook = norm_hook.replace(" ", "")
    compact_sub = norm_sub.replace(" ", "")
    if len(compact_hook) >= 4 and len(compact_sub) >= 4:
        if compact_hook in compact_sub or compact_sub in compact_hook:
            return True

    if SequenceMatcher(None, compact_hook, compact_sub).ratio() >= threshold:
        return True

    if _is_cjk_dominant(norm_hook):
        hook_chars = set(compact_hook)
        sub_chars = set(compact_sub)
        if hook_chars and (len(hook_chars & sub_chars) / len(hook_chars)) >= threshold:
            return True
    else:
        hook_words = set(norm_hook.split())
        sub_words = set(norm_sub.split())
        if hook_words and (len(hook_words & sub_words) / len(hook_words)) >= threshold:
            return True

    return False
