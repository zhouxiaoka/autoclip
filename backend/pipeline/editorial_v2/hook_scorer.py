"""First 2-3s Hook-first scoring and Chinese natural headline polishing for editorial_v2 (P1-5)."""
from __future__ import annotations

import re
from dataclasses import replace

from .contracts import DiscourseDocument, EditorialClip

_HOOK_WINDOW_SEC = 3.0
_MAX_HOOK_BOOST = 0.08
_MAX_HOOK_PENALTY = 0.09

_CJK_RE = re.compile(r"[\u4e00-\u9fff]")

_STRONG_HOOK_PATTERNS = (
    # Crisp questions / direct curiosity triggers
    re.compile(r"[？?]"),
    # Chinese contrarian / high-signal opening hooks
    re.compile(
        r"(?:其实|真相是?|为什么|千万别|最大的误区|很多人以为|反常识|核心原因|恰恰相反|真正决定|一针见血|说白了|本质上|最致命|别再)"
    ),
    # English contrarian / high-signal opening hooks
    re.compile(
        r"\b(?:actually|the truth is|most people think|biggest mistake|why\s+\w+|never\s+\w+|the real reason|here'?s why|stop\s+\w+ing)\b",
        re.IGNORECASE,
    ),
)

_NUMERIC_ANCHOR_RE = re.compile(
    r"(?:\d+(?:\.\d+)?\s*(?:%|倍|亿|万|千|年|天|小时|分钟|次|个|美元|元|x\b|percent|million|billion|times))",
    re.IGNORECASE,
)

_WEAK_OPENING_PATTERNS = (
    # Chinese throat-clearing / dead filler / generic channel greeting
    re.compile(
        r"^(?:[嗯呃啊哦诶哈]+[\s，,。.]*|那个[\s，,]+|就是说[\s，,]+|然后呢?[\s，,]+|接下来我们|大家好|欢迎来到|欢迎回到|今天我们(?:来聊聊|要讲的是))"
    ),
    # English filler / generic greeting
    re.compile(
        r"^(?:(?:um|uh|ah|er|so\s+basically|okay\s+so|well\s+um|hey\s+guys|welcome\s+back|hello\s+everyone)\b[\s,]*)",
        re.IGNORECASE,
    ),
)

_CONJUNCTION_ONLY_OPEN_RE = re.compile(r"^(?:所以|但是|而且|并且|不过|然而|于是)[\s，,]")

# Chinese translationese / robotic template scrubbers (order matters: specific wrappers first).
_ZH_WRAPPER_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"^关于[「“\"']?(.+?)[」”\"']?的(?:深度)?(?:探讨|解析|解读|思考|分析|分享|讨论|见解)$"), r"\1"),
    (re.compile(r"^探索[「“\"']?(.+?)[」”\"']?的(?:奥秘|本质|真相|未来|力量)$"), r"\1"),
    (re.compile(r"^(?:深度解析|深度解读|深度探讨|全面解析|深入剖析|本期分享|本段探讨|专家解读|嘉宾分享)[:：]\s*"), ""),
    (re.compile(r"^(?:在这段(?:视频|访谈|对话)中[，,]?\s*)"), ""),
    (re.compile(r"^(?:主持人与嘉宾|嘉宾|演讲者|他|她)(?:探讨了|分享了|解释了|讲述了)(?:关于)?"), ""),
)


def _opening_speech(doc: DiscourseDocument, clip: EditorialClip) -> str:
    """Return concatenated speech from the first ~3 seconds of ``clip``."""
    rows = doc.rows
    if not rows:
        return (clip.start_quote or "").strip()
    lo = max(0, min(int(clip.start_row), len(rows) - 1))
    hi = max(lo, min(int(clip.end_row), len(rows) - 1))
    window_end = float(clip.start_sec) + _HOOK_WINDOW_SEC
    chunks: list[str] = []
    for idx in range(lo, hi + 1):
        row = rows[idx]
        if idx > lo and float(row.start) >= window_end:
            break
        text = str(row.text or "").strip()
        if text:
            chunks.append(text)
    if chunks:
        return " ".join(chunks).strip()
    return (clip.start_quote or "").strip()


def score_opening_hook(doc: DiscourseDocument, clip: EditorialClip) -> tuple[float, tuple[str, ...]]:
    """Compute a bounded score adjustment based on the clip's first 2-3 seconds."""
    opening = _opening_speech(doc, clip)
    if not opening:
        return 0.0, ()

    delta = 0.0
    ops: list[str] = []

    strong_hits = sum(1 for pat in _STRONG_HOOK_PATTERNS if pat.search(opening))
    has_number = bool(_NUMERIC_ANCHOR_RE.search(opening))
    if strong_hits >= 1:
        delta += 0.04 if strong_hits == 1 else 0.06
        ops.append("hook_first_boost")
    if has_number:
        delta += 0.02
        if "hook_first_boost" not in ops:
            ops.append("hook_first_boost")

    weak_open = any(pat.search(opening) for pat in _WEAK_OPENING_PATTERNS)
    conj_open = bool(_CONJUNCTION_ONLY_OPEN_RE.search(opening))
    if weak_open and strong_hits == 0:
        delta -= 0.07
        ops.append("weak_opening_penalty")
    elif conj_open and strong_hits == 0 and not has_number:
        delta -= 0.03
        ops.append("weak_opening_penalty")

    delta = max(-_MAX_HOOK_PENALTY, min(_MAX_HOOK_BOOST, round(delta, 4)))
    return delta, tuple(ops)


def polish_zh_headline(title: str, *, thesis: str = "", language: str = "zh") -> str:
    """Scrub robotic Chinese translationese wrappers while preserving concrete meaning."""
    raw = str(title or "").strip()
    if not raw:
        return raw
    is_zh = bool(_CJK_RE.search(raw)) or str(language or "").lower().startswith("zh")
    if not is_zh:
        return raw

    cleaned = raw
    for pat, repl in _ZH_WRAPPER_PATTERNS:
        candidate = pat.sub(repl, cleaned).strip(" ：:，,。.")
        if len(candidate) >= 4:
            cleaned = candidate

    # Remove awkward double quotes wrapping the whole title
    if len(cleaned) >= 6 and cleaned[0] in "「“\"'" and cleaned[-1] in "」”\"'":
        inner = cleaned[1:-1].strip()
        if len(inner) >= 4:
            cleaned = inner

    return cleaned if len(cleaned) >= 4 else raw


def hook_priority_score(doc: DiscourseDocument, clip: EditorialClip) -> float:
    """Return hook-adjusted ranking priority in [0, 1] without mutating calibrated ``standalone_score``."""
    delta, _ = score_opening_hook(doc, clip)
    return round(max(0.0, min(1.0, float(clip.standalone_score) + delta)), 4)


def apply_hook_first_ranking(
    doc: DiscourseDocument,
    clips: list[EditorialClip],
) -> list[EditorialClip]:
    """Annotate hook ops, polish Chinese headlines, and order clips by first-3s hook priority."""
    if not clips:
        return clips

    enriched: list[tuple[float, float, EditorialClip]] = []
    for clip in clips:
        delta, hook_ops = score_opening_hook(doc, clip)
        priority = round(max(0.0, min(1.0, float(clip.standalone_score) + delta)), 4)
        new_title = polish_zh_headline(clip.title, thesis=clip.thesis, language=doc.language)
        new_ops = tuple(dict.fromkeys([*clip.ops, *hook_ops])) if hook_ops else clip.ops
        if new_title != clip.title:
            new_ops = tuple(dict.fromkeys([*new_ops, "zh_headline_polished"]))
        updated = replace(
            clip,
            title=new_title,
            ops=new_ops,
        )
        enriched.append((priority, float(clip.start_sec), updated))

    enriched.sort(key=lambda row: (-row[0], row[1]))
    return [row[2] for row in enriched]


__all__ = [
    "apply_hook_first_ranking",
    "hook_priority_score",
    "polish_zh_headline",
    "score_opening_hook",
]
