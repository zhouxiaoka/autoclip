"""Semantic B-Roll Director for AutoMotion v10.3.

Enforces three editorial iron rules (pure Python, zero top-level numpy/PIL/cv2):
1. 100% Grounded Concrete Visuals & Real Spoken Numbers:
   - Never fabricates metrics; `data_motion` uses only numbers literally spoken in ASR cues.
   - Bans abstract AI clichés ("monolith", "portal", "obsidian", "sci-fi corridor", etc.).
   - Applies a visualizability confidence gate (`>= 0.65`): if a cue has no concrete
     physical anchor, returns None ("宁缺毋滥") instead of forcing a random B-Roll.
2. Genre Gate (Earn the Cut):
   - Respects `profile.allow_generative_broll` (e.g. `interview` defaults to False).
3. Source Lighting & Color-Temperature Inheritance:
   - Matches bright daylight whiteboard clips with bright natural daylight photography,
     and moody studio clips with warm tungsten lighting — zero jarring darkroom cuts.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from backend.services.studio.automotion.v10.profile import GenreProfile
from backend.services.studio.automotion.v10.registry import AspectMode, BlockSpec
from backend.services.studio.automotion.v10.signals import AsrCue

LightingMood = Literal["bright_daylight", "neutral_studio", "moody_dark"]
ColorTemp = Literal["warm", "neutral", "cool"]

BANNED_ABSTRACT_CLICHES: tuple[str, ...] = (
    "monolith",
    "portal",
    "obsidian",
    "glowing cube",
    "floating cube",
    "floating sphere",
    "sci-fi corridor",
    "neon matrix",
    "hologram",
    "cyberpunk",
    "abstract light",
    "darkroom",
    "prism",
    "暗房",
    "光门",
    "悬浮方块",
    "赛博朋克",
    "全息",
)

_METRIC_RE = re.compile(
    r"(?<![A-Za-z0-9])(?P<sign>[+-])?(?P<currency>[$€£¥])?\s*(?P<num>\d+(?:,\d{3})*(?:\.\d+)?)\s*(?P<suffix>%|percent|million|billion|thousand|k|m|b|x|万|亿|倍|元|美元|块)?(?:\s*/\s*(?P<per>mo|month|yr|year|day|月|年))?",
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
class LightingProfile:
    mood: LightingMood
    color_temp: ColorTemp
    mean_luma: float
    warmth_bias: float

    def prompt_clause(self) -> str:
        if self.mood == "bright_daylight":
            temp = "warm natural sunlight" if self.color_temp == "warm" else "clean crisp natural window daylight"
            return f"{temp}, bright airy high-key documentary exposure, soft realistic shadows, full-frame edge-to-edge composition"
        if self.mood == "neutral_studio":
            temp = "soft warm indoor studio lighting" if self.color_temp == "warm" else "balanced neutral indoor daylight"
            return f"{temp}, realistic editorial documentary look, full-frame edge-to-edge composition"
        temp = "warm tungsten key light" if self.color_temp == "warm" else "cool restrained low-key lighting"
        return f"{temp}, shallow depth of field, natural documentary realism, full-frame edge-to-edge composition"


@dataclass(frozen=True)
class SpokenMetric:
    label: str
    display_value: str
    numeric_value: float
    start: float
    end: float
    cue_text: str


@dataclass(frozen=True)
class ConcreteBrollProposal:
    prompt: str
    concept_tag: str
    confidence: float
    lighting: LightingProfile
    source_quote: str


def infer_lighting_profile(mean_luma: float, warmth_bias: float = 0.0) -> LightingProfile:
    """Classify source video brightness and color temperature for seamless B-Roll matching."""
    if mean_luma >= 135.0:
        mood: LightingMood = "bright_daylight"
    elif mean_luma >= 85.0:
        mood = "neutral_studio"
    else:
        mood = "moody_dark"

    if warmth_bias >= 6.0:
        color_temp: ColorTemp = "warm"
    elif warmth_bias <= -6.0:
        color_temp = "cool"
    else:
        color_temp = "neutral"

    return LightingProfile(
        mood=mood,
        color_temp=color_temp,
        mean_luma=round(float(mean_luma), 1),
        warmth_bias=round(float(warmth_bias), 1),
    )


def has_banned_abstract_cliche(prompt: str) -> bool:
    lowered = str(prompt or "").lower()
    return any(term in lowered for term in BANNED_ABSTRACT_CLICHES)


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
            ctx_words = re.sub(r"\s+", " ", text[max(0, match.start() - 24) : min(len(text), match.end() + 24)]).strip()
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


def build_grounded_data_motion_spec(
    cues: list[AsrCue],
    *,
    start: float,
    end: float,
    title: str = "",
) -> BlockSpec | None:
    """Build a `data_motion` block strictly from real spoken metrics (never fabricates numbers)."""
    metrics = extract_spoken_metrics(cues)
    if len(metrics) < 2:
        return None
    picked = metrics[:3]
    bars = [
        {
            "label": m.display_value[:12],
            "value": abs(m.numeric_value),
            "display": m.display_value,
            "highlight": idx == 0,
        }
        for idx, m in enumerate(picked)
    ]
    headline = (title or picked[0].cue_text)[:32].strip()
    return BlockSpec(
        kind="data_motion",
        start=round(start, 2),
        end=round(end, 2),
        params={
            "title": headline,
            "hero_display": picked[0].display_value,
            "subtitle": "Spoken figures",
            "bars": bars,
            "footnote": " · ".join(m.display_value for m in picked),
        },
    )


# Concrete, everyday documentary visual mappings keyed by spoken domain cues
_CONCRETE_SCENE_RULES: tuple[tuple[str, tuple[str, ...], str, float], ...] = (
    (
        "subscription_churn",
        ("churn", "cancel", "unsubscribe", "retention", "流失", "退订", "留存", "续费"),
        (
            "Close-up realistic documentary shot of clear water steadily pouring from a pitcher into a "
            "metal bucket while water leaks out through small holes near the bottom on a bright wooden table, "
            "tangible metaphor for customer churn and retention"
        ),
        0.86,
    ),
    (
        "recurring_revenue_math",
        ("million", "revenue", "price", "per month", "/mo", "customers", "营收", "客单价", "月费", "现金流"),
        (
            "Over-the-shoulder realistic documentary close-up of a founder's hands writing clear revenue math "
            "in black marker on a clean office notebook beside a laptop showing a simple bar chart, "
            "no readable brand logos"
        ),
        0.78,
    ),
    (
        "software_engineering",
        ("code", "algorithm", "model", "server", "gpu", "benchmark", "推理", "模型", "代码", "算力"),
        (
            "Realistic handheld documentary close-up of an engineer's hands typing on a mechanical keyboard "
            "with soft out-of-focus terminal lines reflected on desk surface, authentic tech office environment"
        ),
        0.74,
    ),
    (
        "factory_supply_chain",
        ("factory", "supply chain", "shipping", "manufacturing", "工厂", "供应链", "制造", "物流"),
        (
            "Realistic documentary medium shot of an automated assembly line moving packaged boxes smoothly "
            "along a conveyor belt in a clean modern warehouse"
        ),
        0.82,
    ),
    (
        "history_archive",
        ("history", "newspaper", "archive", "decade", "century", "历史", "档案", "报纸", "年代"),
        (
            "Slow macro documentary pan across aged archival newspaper clippings and handwritten field notes "
            "spread neatly on a wooden library desk"
        ),
        0.80,
    ),
    (
        "city_economy",
        ("market", "economy", "inflation", "city", "housing", "经济", "市场", "通胀", "房价", "消费"),
        (
            "Realistic street-level documentary shot of morning commuters walking past sunlit glass storefronts "
            "and a busy neighborhood coffee shop window"
        ),
        0.72,
    ),
)


def _keyword_matches(keyword: str, lowered_text: str) -> bool:
    if keyword.isascii():
        left = r"\b" if keyword[0].isalnum() else ""
        right = r"\b" if keyword[-1].isalnum() else ""
        return bool(re.search(f"{left}{re.escape(keyword)}{right}", lowered_text))
    return keyword in lowered_text


def propose_semantic_broll(
    cue: AsrCue,
    lighting: LightingProfile,
    *,
    aspect: AspectMode,
    profile: GenreProfile,
    min_confidence: float = 0.65,
) -> ConcreteBrollProposal | None:
    """Propose a concrete, lighting-matched B-Roll prompt strictly grounded in ``cue.text``.

    Returns ``None`` when:
    - The profile disables generative B-Roll (e.g. ``interview``).
    - The cue has no high-confidence concrete physical scene anchor ("宁缺毋滥").
    - The resulting prompt triggers any banned abstract cliché filter.
    """
    if not profile.allow_generative_broll or profile.broll_max_share <= 0.0:
        return None

    text = (cue.text or "").strip()
    if len(text) < 6:
        return None
    lowered = text.lower()

    best: tuple[str, str, float] | None = None
    for concept_tag, keywords, scene_desc, conf in _CONCRETE_SCENE_RULES:
        hits = sum(1 for kw in keywords if _keyword_matches(kw, lowered))
        if hits == 0:
            continue
        score = min(0.95, conf + 0.04 * (hits - 1))
        if best is None or score > best[2]:
            best = (concept_tag, scene_desc, score)

    if best is None or best[2] < min_confidence:
        return None

    concept_tag, scene_desc, confidence = best
    framing = "Vertical 9:16 full-bleed framing" if aspect == "9:16" else "Widescreen 16:9 full-bleed framing"
    prompt = (
        f"{framing}, {scene_desc}, {lighting.prompt_clause()}, "
        "natural camera movement, real-life documentary cinematography, no text, no watermarks, no black borders."
    )
    if has_banned_abstract_cliche(prompt):
        return None

    return ConcreteBrollProposal(
        prompt=prompt,
        concept_tag=concept_tag,
        confidence=round(confidence, 2),
        lighting=lighting,
        source_quote=text,
    )
