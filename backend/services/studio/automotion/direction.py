"""Opt-in direction for a clean, cut Studio plate. Times are output seconds."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Literal

from ..models import Draft
from .motion_document import _percentage
from .studio_motion import StudioMotionPlan, _resolve


@dataclass(frozen=True)
class Shot:
    start: float
    end: float
    # Normalized stable single-face focus, absent for cuts with ambiguous framing.
    focus: tuple[float, float] | None = None


@dataclass(frozen=True)
class Graphic:
    kind: Literal["share", "timeline", "duration", "change", "fork", "count"]
    labels: tuple[str, ...]
    values: tuple[float, ...] = ()


@dataclass(frozen=True)
class Move:
    start: float
    end: float
    cue_index: int
    graphic: Graphic | None
    focus: tuple[float, float] | None
    action: str = "auto"
    side: str = "inset"
    color: str | None = None


@dataclass(frozen=True)
class Direction:
    revision: str
    accent: str
    duration: float
    portrait: bool
    moves: tuple[Move, ...]


_YEAR = re.compile(
    r"(?<![a-zA-Z0-9$€£.,])(?:19|20)\d{2}(?![a-zA-Z\d%.,]\d|[a-zA-Z\d%])"
)
_TIME = re.compile(
    r"(?<![\w.,+\-])(\d{1,3}|one|two|three|four|five|six|seven|eight|nine|ten)\s*(seconds?|minutes?|hours?|days?|weeks?|months?|years?)\b|(?<![\d.,+-])(\d{1,3})\s*(秒钟?|分钟|小时|个月|星期|天|年)",
    re.IGNORECASE,
)
_WORDS = [
    "zero",
    "one",
    "two",
    "three",
    "four",
    "five",
    "six",
    "seven",
    "eight",
    "nine",
    "ten",
]
_CHANGE = re.compile(
    r"(?:\bfrom\s+|从)(\d+(?:\.\d+)?)([%％]?)\s*(?:to\s+|到|至)(\d+(?:\.\d+)?)([%％]?)(?![.,]\d|[\d%％a-zA-Z])",
    re.IGNORECASE,
)
_FORK = re.compile(
    r"\b([a-z]{3,14})\s+(?:versus|vs\.?|or)\s+([a-z]{3,14})\b", re.IGNORECASE
)
_GUARD = re.compile(
    r"[?？≈<>~≤≥]|\b(?:almost|roughly|nearly|about|under|over|at least|more than|less than|up to|around|approximately|not|maybe|minus)\b|大约|接近|不到|左右|超过|不足|至少|将近|约|以上|以下",
    re.IGNORECASE,
)


def graphic_for(text: str) -> Graphic | None:
    """Derive a graphic only when the spoken relation supplies its scale."""
    text = text.strip()
    if not text or len(text) > 160:
        return None
    # A conjunction by itself often introduces a synonym, not a choice.
    choices = list(_FORK.finditer(text))
    if len(choices) == 1:
        m = choices[0]
        a, b = m.groups()
        explicit = re.search(r"\b(?:versus|vs)\b", m[0], re.IGNORECASE)
        paired = a.lower().endswith("ing") and b.lower().endswith("ing")
        either = re.search(r"\beither\s+$", text[: m.start()], re.IGNORECASE)
        stop = frozenset(
            [
                "the",
                "this",
                "that",
                "what",
                "you",
                "your",
                "some",
                "more",
                "less",
                "something",
                "another",
                "whatever",
                "anything",
                "there",
                "even",
                "maybe",
                "not",
                "other",
                "they",
                "one",
                "two",
                "three",
                "how",
                "why",
                "just",
                "like",
                "can",
                "are",
                "any",
                "else",
                "all",
                "way",
                "make",
                "get",
                "going",
                "much",
                "many",
                "about",
                "too",
                "with",
                "for",
                "when",
            ]
        )
        if (
            (explicit or paired or either)
            and a.lower() != b.lower()
            and not stop.intersection((a.lower(), b.lower()))
            and not text[m.end() :].startswith("-")
        ):
            return Graphic("fork", (a, b))
    # Keep independent sentences separate when ASR groups multiple turns.
    if re.search(r"[?？!]\s*[^?？!]+$", text):
        return graphic_for(re.split(r"[?？!]", text)[-1])
    if _GUARD.search(text) or re.search(
        r"\b(?:like|say|roughly|almost|around)\s+\d|(?:差不多|大概|可能|大致)",
        text,
        re.IGNORECASE,
    ):
        return None
    counts = list(
        re.finditer(
            r"(?<![\d.,$+\-])(\d{1,3}(?:,\d{3})+|\d{2,4})\s+(people|users|clients|customers|students|employees|members|participants|subscribers|visitors)\b",
            text,
            re.IGNORECASE,
        )
    )
    if len(counts) == 1:
        m = counts[0]
        n = int(m[1].replace(",", ""))
        if 10 <= n <= 2500:
            unit = re.match(
                r"\s+(per (?:day|week|month|year))\b", text[m.end() :], re.IGNORECASE
            )
            noun = m[2] + (" " + unit[1] if unit else "")
            return Graphic("count", (m[1], noun), (float(n),))
    years = list(_YEAR.finditer(text))
    if len(years) in (1, 2) and all(
        re.search(
            r"(?:\b(?:in|since|by|from|to|until|during|of)\s+|(?:在|从|至|到))$",
            text[: m.start()],
            re.IGNORECASE,
        )
        or text[m.end() :].startswith("年")
        for m in years
    ):
        labels = tuple(m[0] for m in years)
        if len(set(labels)) == len(labels):
            return Graphic("timeline", labels, tuple(map(float, labels)))
    if text.count("%") + text.count("％") == 1:
        value = _percentage(text)
        if value is not None:
            return Graphic("share", (f"{value}%",), (float(value),))
    change = _CHANGE.search(text)
    if (
        change
        and change[2] == change[4]
        and len(re.findall(r"\d+(?:\.\d+)?", text)) == 2
    ):
        a, b = float(change[1]), float(change[3])
        if (
            max(a, b) <= 1e9
            and a != b
            and (not change[2] or max(a, b) <= 100)
            and (change[2] or max(a, b) < 1900)
        ):
            return Graphic(
                "change", (change[1] + change[2], change[3] + change[4]), (a, b)
            )
    times = list(_TIME.finditer(text))
    if len(times) == 1:
        m = times[0]
        raw = (m[1] or m[3]).lower()
        n = int(raw) if raw.isdigit() else _WORDS.index(raw)
        if (
            n
            and not re.match(r"\s*(?:to\b|or\b|[+–-])", text[m.end() :])
            and not re.search(r"\d\s*(?:to|or|[–-])\s*$", text[: m.start()])
        ):
            return Graphic("duration", (str(n), m[2] or m[4]), (float(n),))
    return None


def _anchor(cue, graphic, words):
    """Trust word onsets only for an exact transcript match in clip time."""
    text = cue.text

    def key(value):
        return "".join(value.lower().split())

    if graphic.kind == "duration":
        target = _TIME.search(text)
        if not target:
            return None
        label = target[0]
    elif graphic.kind == "change":
        label = graphic.labels[-1]
    else:
        label = graphic.labels[0]
    position = key(text).replace("％", "%").find(key(label).replace("％", "%"))
    if position < 0:
        return None
    if words:
        if key("".join(w[1] for w in words)) != key(text):
            return None
        prior = cue.start
        for at, _ in words:
            if not prior <= at < cue.end:
                return None
            prior = at
        length = 0
        for at, word in words:
            length += len(key(word))
            if length > position:
                return at
    # Late facts on long pages cannot be timed accurately from their start.
    if cue.end - cue.start > 4 and position > len(key(text)) * 0.35:
        return None
    return cue.start


def direct(
    plan: StudioMotionPlan,
    draft: Draft,
    *,
    shots: tuple[Shot, ...],
    word_times: dict[int, tuple[tuple[float, str], ...]] | None = None,
    **context,
) -> Direction:
    """Alternative to compile_plan. Never stack this pass on v11 graphics."""
    current, cues = _resolve(draft, **context)
    if current != plan or context.get("questions"):
        raise ValueError("Expected a fresh unedited Studio plan with questions off")
    doc = plan.document
    end = doc.duration_ms / 1000
    for j, shot in enumerate(shots):
        if not 0 <= shot.start < shot.end <= end + 0.001 or (
            j and shots[j - 1].end > shot.start
        ):
            raise ValueError("Invalid shot timeline")
        if shot.focus and not all(math.isfinite(v) and 0 <= v <= 1 for v in shot.focus):
            raise ValueError("Invalid camera focus")
    moves = []

    def available(a, b):
        return (
            0 <= a < b <= end
            and not any(a < c / 1000 < b for c in doc.cuts_ms)
            and not any(
                a < w.end_ms / 1000 and b > w.start_ms / 1000 for w in doc.reserved
            )
            and not any(a < m.end + 1.2 and b > m.start - 1.2 for m in moves)
        )

    for i, cue in enumerate(cues):
        graphic = graphic_for(cue.text)
        if not graphic:
            continue
        a = _anchor(cue, graphic, (word_times or {}).get(i))
        if a is None:
            continue
        b = min(a + 4.8, max(a + 3.6, cue.end + 0.45), end)
        if b - a >= 3.2 and available(a, b):
            moves.append(Move(a, b, i, graphic, None))
    if not draft.packaging.burned_captions:
        for shot in shots:
            if not shot.focus or shot.end - shot.start < 2.6:
                continue
            # Prioritize questions and emphasized speech. Otherwise use the longest
            # spoken phrase in this shot, then settle before the next cut.
            candidates = []
            for i, cue in enumerate(cues):
                if not shot.start <= cue.start < shot.end:
                    continue
                a = cue.start
                b = min(shot.end, end, a + max(3.4, min(5.8, cue.end - a + 1)))
                if b - a >= 2.5 and available(a, b):
                    score = (
                        bool(cue.highlights or "?" in cue.text or "？" in cue.text),
                        min(cue.end, b) - a,
                    )
                    candidates.append((score, Move(a, b, i, None, shot.focus)))
            if candidates:
                moves.append(max(candidates, key=lambda x: x[0])[1])
    return Direction(
        plan.revision,
        doc.accent,
        end,
        draft.aspect == "portrait",
        tuple(sorted(moves, key=lambda m: m.start)),
    )


def scan_plate(
    path, duration: float, *, focus_window: float | None = None
) -> tuple[Shot, ...]:
    """Detect cuts on the conformed plate. Reject unstable, clipped and group shots."""
    import cv2
    import numpy as np

    from ..framing_parts.detection import create_detector

    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        raise ValueError("Cannot read plate")
    try:
        fps = cap.get(cv2.CAP_PROP_FPS)
        if not fps > 0:
            raise ValueError("Invalid frame rate")
        w, h = map(int, (cap.get(3), cap.get(4)))
        scale = 480 / max(w, h)
        size = (round(w * scale), round(h * scale))
        detector = create_detector(cv2, *size, score=0.86)
        result = []

        def finish(t):
            focus = None
            valid = [p for p in points if p]
            if len(valid) >= 4 and len(valid) >= 0.85 * len(points) and not group:
                xs, ys = zip(*valid)
                if max(xs) - min(xs) < 0.14 and max(ys) - min(ys) < 0.14:
                    focus = (float(np.median(xs)), float(np.median(ys)))
            if t > start:
                result.append(Shot(start, t, focus))

        start = 0.0
        prev = None
        points = []
        group = False
        idx = 0
        while idx / fps < duration:
            ok, frame = cap.read()
            if not ok:
                break
            thumb = cv2.resize(frame, (48, 27), interpolation=cv2.INTER_AREA)
            if (prev is not None and cv2.absdiff(prev, thumb).mean() > 24) or (
                focus_window and idx / fps - start >= focus_window
            ):
                finish(idx / fps)
                start = idx / fps
                points = []
                group = False
            prev = thumb
            if idx % max(1, round(fps / 4)) == 0:
                faces = detector.detect(cv2.resize(frame, size))[1]
                focus = None
                if faces is not None:
                    if len(faces) > 1:
                        group = True
                    x, y, bw, bh = map(float, faces[0][:4])
                    if (
                        min(x, y, size[0] - x - bw, size[1] - y - bh) > min(size) * 0.05
                        and bh / size[1] < 0.56
                    ):
                        focus = ((x + bw * 0.5) / size[0], (y + bh * 0.42) / size[1])
                points.append(focus)
            idx += 1
        if abs(idx / fps - duration) > 0.1:
            raise ValueError("Plate shorter than plan")
        finish(duration)
        return tuple(result)
    finally:
        cap.release()
