"""Unified `.acstyle` Editorial Master Profiles for AutoMotion v12.

Locks typography, ink polarity, single low-saturation accent color, frameless
editorial subtitle styling, GSAP easing curve, and Micro-SFX palette into one
cohesive design system — eliminating mismatched neon/boxy subtitle pills.

Strict portable-Python contract: pure stdlib only.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

EditorialMasterId = Literal[
    "editorial-magazine",
    "keynote-minimal",
    "finance-documentary",
    "creator-punch",
]


@dataclass(frozen=True)
class EditorialMasterStyle:
    """Cohesive `.acstyle` master specification shared by titles, recipes, subtitles, and SFX."""

    style_id: EditorialMasterId
    display_name: str
    accent_hex: str
    accent_dark_ink_hex: str
    ink_light: str
    ink_dark: str
    display_font: str
    body_font: str
    mono_font: str
    gsap_ease: str
    sfx_gain_db: float
    subtitle_font_weight: int
    subtitle_letter_spacing: str


EDITORIAL_MASTER_STYLES: dict[EditorialMasterId, EditorialMasterStyle] = {
    "editorial-magazine": EditorialMasterStyle(
        style_id="editorial-magazine",
        display_name="Editorial Magazine",
        accent_hex="#DFC070",
        accent_dark_ink_hex="#9A6B16",
        ink_light="#F7F4EC",
        ink_dark="#14151A",
        display_font="var(--font-editorial-serif)",
        body_font="var(--font-editorial-sans)",
        mono_font="var(--font-editorial-mono)",
        gsap_ease="power3.out",
        sfx_gain_db=-20.5,
        subtitle_font_weight=600,
        subtitle_letter_spacing="0.02em",
    ),
    "keynote-minimal": EditorialMasterStyle(
        style_id="keynote-minimal",
        display_name="Keynote Minimal",
        accent_hex="#7AC0FF",
        accent_dark_ink_hex="#1D5B9E",
        ink_light="#FAFAFC",
        ink_dark="#111318",
        display_font="var(--font-editorial-serif)",
        body_font="var(--font-editorial-sans)",
        mono_font="var(--font-editorial-mono)",
        gsap_ease="power3.out",
        sfx_gain_db=-21.0,
        subtitle_font_weight=500,
        subtitle_letter_spacing="0.01em",
    ),
    "finance-documentary": EditorialMasterStyle(
        style_id="finance-documentary",
        display_name="Finance Documentary",
        accent_hex="#E0AA4A",
        accent_dark_ink_hex="#98640E",
        ink_light="#F5F2EB",
        ink_dark="#121419",
        display_font="var(--font-editorial-serif)",
        body_font="var(--font-editorial-sans)",
        mono_font="var(--font-editorial-mono)",
        gsap_ease="power2.out",
        sfx_gain_db=-20.0,
        subtitle_font_weight=600,
        subtitle_letter_spacing="0.015em",
    ),
    "creator-punch": EditorialMasterStyle(
        style_id="creator-punch",
        display_name="Creator Punch",
        accent_hex="#E66452",
        accent_dark_ink_hex="#B53726",
        ink_light="#FFFFFF",
        ink_dark="#141418",
        display_font="var(--font-editorial-serif)",
        body_font="var(--font-editorial-sans)",
        mono_font="var(--font-editorial-mono)",
        gsap_ease="power4.out",
        sfx_gain_db=-19.5,
        subtitle_font_weight=700,
        subtitle_letter_spacing="0.02em",
    ),
}


def resolve_editorial_master_style(
    *,
    style_id: str | None = None,
    genre: str | None = None,
    title: str = "",
    scenario: str = "",
) -> EditorialMasterStyle:
    """Resolve one of the 4 `.acstyle` master profiles from explicit id or content cues."""
    if style_id and style_id in EDITORIAL_MASTER_STYLES:
        return EDITORIAL_MASTER_STYLES[style_id]  # type: ignore[index]
    hay = f"{genre or ''} {title} {scenario}".lower()
    if any(k in hay for k in ("wwdc", "apple", "keynote", "发布会", "tech", "科技", "product", "software")):
        return EDITORIAL_MASTER_STYLES["keynote-minimal"]
    if any(k in hay for k in ("财经", "黄金", "cpi", "金融", "finance", "market", "股市", "经济", "行情")):
        return EDITORIAL_MASTER_STYLES["finance-documentary"]
    if any(k in hay for k in ("辩论", "演讲", "debate", "punch", "快节奏", "强观点")):
        return EDITORIAL_MASTER_STYLES["creator-punch"]
    return EDITORIAL_MASTER_STYLES["editorial-magazine"]


def render_editorial_master_css(style: EditorialMasterStyle, *, is_vertical: bool) -> str:
    """Emit CSS token overrides and unified frameless editorial subtitle styling."""
    sub_size = 24 if is_vertical else 28
    sub_sec_size = 15 if is_vertical else 17
    return f"""
  :root {{
    --ac-accent: {style.accent_hex};
    --ac-accent-dark-ink: {style.accent_dark_ink_hex};
    --ac-ed-ink-light: {style.ink_light};
    --ac-ed-ink-dark: {style.ink_dark};
    --ac-sub-hl: {style.accent_hex};
  }}
  /* Unified frameless editorial subtitle — ZERO neon border, ZERO opaque pill box */
  .subtitle-pill.ed-frameless {{
    max-width: {'90%' if is_vertical else '84%'};
    padding: 6px 14px;
    background: transparent !important;
    border: none !important;
    box-shadow: none !important;
    border-radius: 0 !important;
    font-family: {style.body_font};
    font-size: {sub_size}px;
    font-weight: {style.subtitle_font_weight};
    letter-spacing: {style.subtitle_letter_spacing};
    line-height: 1.32;
    color: {style.ink_light};
    text-align: center;
    text-shadow:
      0 2px 16px rgba(0, 0, 0, 0.92),
      0 1px 4px rgba(0, 0, 0, 0.96),
      0 0 28px rgba(0, 0, 0, 0.55);
    opacity: 0;
  }}
  .subtitle-pill.ed-frameless .sub-secondary {{
    font-size: {sub_sec_size}px;
    font-weight: 400;
    opacity: 0.84;
    margin-top: 4px;
  }}
  .subtitle-pill.ed-frameless .hl {{
    color: {style.accent_hex};
    font-weight: 700;
  }}
"""
