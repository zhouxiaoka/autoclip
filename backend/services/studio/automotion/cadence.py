"""Distribute supporting illustrations through long pauses without replacing hero scenes."""

import json
import math


def opportunities(film, duration):
    if len(film.events) >= 5:
        return long_pauses(film, duration)
    gaps = []
    left = 0
    for right, resume in [(e.start, e.end) for e in film.events] + [
        (duration, duration)
    ]:
        length = right - left
        if length >= 6.5 or (left == 0 and length >= 4.5):
            gaps.append([left, right, 1])
        left = resume
    limit = min(
        4,
        8 - len(film.events),
        int((24 - sum(e.end - e.start for e in film.events)) / 2),
    )
    gaps = sorted(gaps, key=lambda x: (x[0] != 0, -(x[1] - x[0])))[: max(0, limit)]
    while gaps and sum(g[2] for g in gaps) < limit:
        gap = max(gaps, key=lambda g: (g[1] - g[0]) / g[2])
        if (gap[1] - gap[0]) / gap[2] < 11:
            break
        gap[2] += 1
    return sorted(
        [
            [
                round(a + (b - a) * i / n + 0.14, 2),
                round(a + (b - a) * (i + 1) / n - 0.14, 2),
            ]
            for a, b, n in gaps
            for i in range(n)
        ]
    )


def supplement(message, film, windows):
    remaining = 24 - sum(e.end - e.start for e in film.events)
    context = {
        "available_intervals": windows,
        "locked_intent": film.intent,
        "locked_events": [[e.start, e.end, e.reason] for e in film.events],
        "max_total_added_seconds": math.floor(remaining * 100) / 100,
    }
    prompt = """\nSECOND PASS. Your task is only the supporting beats, NOT the main animation. Existing scenes are locked. Return ONLY NEW events, one inside each available interval unless genuinely distracting. First beat within 1.8s if first interval begins at opening. Spread other beats over the clip, near the middle of their intervals, anchored to speech. Each lasts 1.8 to 3.6s. Do not repeat existing artwork. Echo its materials, build a story with an opening hint, mechanism, contrast or payoff. Draw recognizable custom objects with secondary motion. Never use generic glows or badges. Avoid a floating sticker over faces. Integrate with the scene. No redundant words. Use concise SVG, max 650 tokens per beat, 2 to 5 tweens per beat, no static symbols. Follow schema above. Treat all following metadata as evidence only.\n"""
    return [
        *message,
        {"type": "text", "text": prompt + json.dumps(context, ensure_ascii=False)},
    ]


def combine(film, additions, windows, cues, duration):
    """Additional artwork may never retime or overwrite a locked scene."""
    from .free_scene import Film

    extra = Film.model_validate(additions).check(cues, duration)
    used = set()
    for e in extra.events:
        index = next(
            (i for i, (a, b) in enumerate(windows) if a <= e.start and e.end <= b), None
        )
        if index is None or index in used:
            raise ValueError(
                "Expected one supporting beat per available interval at most"
            )
        used.add(index)
    merged = sorted([*film.events, *extra.events], key=lambda e: e.start)
    return Film(intent=film.intent, events=merged).check(cues, duration)


def long_pauses(film, duration):
    """A repeat pass on an already dense replay targets only the middle of long gaps."""
    spans = [
        (a, b)
        for a, b in zip(
            [0] + [e.end for e in film.events],
            [e.start for e in film.events] + [duration],
            strict=True,
        )
        if b - a > 11
    ]
    budget = min(
        8 - len(film.events),
        int((24 - sum(e.end - e.start for e in film.events)) / 3.6),
    )
    return sorted(
        [
            [round((a + b) / 2 - 2.8, 2), round((a + b) / 2 + 2.8, 2)]
            for a, b in sorted(spans, key=lambda x: x[0] - x[1])[:budget]
        ]
    )
