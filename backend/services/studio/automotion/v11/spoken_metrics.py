"""Pure-Python ASR cue & spoken-metric extraction for AutoMotion v11."""
from __future__ import annotations

import re
from dataclasses import dataclass

_METRIC_RE = re.compile(
    r"(?<![A-Za-z0-9])(?P<sign>[+-])?(?P<currency>[$€£¥])?\s*(?P<num>\d+(?:,\d{3})*(?:\.\d+)?)\s*(?P<suffix>%|(?:percent|million|billion|thousand|k|m|b|x)(?![A-Za-z])|万|亿|倍|元|美元|块)?(?:\s*/\s*(?P<per>mo|month|yr|year|day|月|年))?",
    re.IGNORECASE,
)

_SUFFIX_MULTIPLIERS: dict[str, float] = {
    "k": 1_000.0,
    "thousand": 1_000.0,
    "m": 1_000_000.0,
    "million": 1_000_000.0,
    "b": 1_000_000_000.0,
    "billion": 1_000_000_000.0,
    "万": 10_000.0,
    "亿": 100_000_000.0,
}


@dataclass(frozen=True)
class AsrCue:
    start: float
    end: float
    text: str
    emphasis: bool = False
    emotion_score: float = 0.0


@dataclass(frozen=True)
class SpokenMetric:
    label: str
    display_value: str
    numeric_value: float
    start: float
    end: float
    cue_text: str


def extract_spoken_metrics(cues: list[AsrCue]) -> list[SpokenMetric]:
    """Extract real spoken numbers/currencies/percentages directly from ASR cues."""
    metrics: list[SpokenMetric] = []
    seen_displays: set[str] = set()
    for cue in cues:
        text = (cue.text or "").strip()
        if not text:
            continue
        for match in _METRIC_RE.finditer(text):
            raw_num = match.group("num")
            if not raw_num:
                continue
            sign = match.group("sign") or ""
            currency = match.group("currency") or ""
            suffix = match.group("suffix") or ""
            per = match.group("per") or ""
            # Skip bare small integers without currency/suffix/per (e.g. "2 people" unless contextual)
            base_val = float(raw_num.replace(",", ""))
            if not (currency or suffix or per) and base_val < 50:
                continue
            multiplier = _SUFFIX_MULTIPLIERS.get(suffix.lower(), 1.0)
            signed_val = (-1.0 if sign == "-" else 1.0) * base_val * multiplier
            disp = f"{sign}{currency}{raw_num}{suffix}" + (f"/{per}" if per else "")
            disp = disp.strip()
            if disp.lower() in seen_displays:
                continue
            seen_displays.add(disp.lower())
            # Derive a concise label from surrounding words in the cue
            ctx_words = re.sub(
                r"\s+",
                " ",
                text[max(0, match.start() - 24) : min(len(text), match.end() + 24)],
            ).strip()
            label = ctx_words[:18]
            metrics.append(
                SpokenMetric(
                    label=label,
                    display_value=disp,
                    numeric_value=signed_val,
                    start=cue.start,
                    end=cue.end,
                    cue_text=text,
                )
            )
    return metrics


__all__ = ["AsrCue", "SpokenMetric", "extract_spoken_metrics"]
