"""Bind target content once, before capture. Never copy source words to the template."""

import re
from itertools import pairwise

_STOP = frozenset(
    [
        "a",
        "an",
        "the",
        "of",
        "is",
        "are",
        "and",
        "with",
        "for",
        "it",
        "i",
        "you",
        "your",
        "he",
        "she",
        "me",
        "in",
        "this",
        "that",
        "to",
        "on",
        "at",
        "so",
        "do",
        "we",
        "my",
        "they",
        "as",
        "but",
        "be",
        "too",
        "get",
        "up",
        "once",
        "little",
        "bit",
        "what",
        "how",
        "when",
        "if",
        "or",
        "not",
        "的",
        "了",
        "是",
        "在",
    ]
)


def _token(text):
    return re.sub(r"[^\w]+", "", text).casefold()


def bind(moment, timing, rules):
    parts = moment["zh"]
    raw = [p["s"] for p in parts if p["s"]]
    if not raw:
        return
    phrase = next(
        (p.get("hl") or p["s"] for p in parts if p.get("hl") or p.get("key")), ""
    )
    text = " ".join(raw)
    cjk = bool(re.search(r"[\u3400-\u9fff]", text))
    if cjk:
        text = "".join(raw)
        # Preserve the marked span even when a fixed four-character break would split it.
        hit = next((m for pattern, _ in rules if (m := pattern.search(text))), None)
        focus = phrase or (hit.group() if hit else "")
        start = text.find(focus) if focus else -1
        runs = (
            [text[:start], focus, text[start + len(focus) :]] if start >= 0 else [text]
        )
        chunks = [s[i : i + 4] for s in runs for i in range(0, len(s), 4)]
    else:
        chunks = text.split()
    if not chunks:
        return
    explicit = _token(phrase)

    def rank(word):
        token = _token(word)
        if (
            explicit
            and token
            and (token == explicit or token in {_token(p) for p in phrase.split()})
        ):
            return 10
        if not token or token in _STOP:
            return 0
        if any(c.isdigit() for c in word):
            return 6
        if any(rule.search(word) for rule, _ in rules):
            return 4
        return 1

    best = max(range(len(chunks)), key=lambda i: rank(chunks[i]))
    moment["binding"] = {
        "chunks": chunks,
        "spaces": not cjk,
        "focus": best if rank(chunks[best]) else -1,
    }
    rows = [
        w for w in timing or () if w["end"] > moment["t0"] and w["start"] < moment["t1"]
    ]
    if rows and [_token(w["text"]) for w in rows] == [_token(s) for s in chunks]:
        starts = [max(moment["t0"], w["start"]) for w in rows]
        if all(a < b for a, b in pairwise(starts)):
            moment["binding"]["starts"] = starts
