"""AutoMotion v11.4 Visual Style Kits — 20 Distinct Measured `extract-taste` Identities.

Strict portable-Python contract: pure stdlib, zero top-level numpy/PIL/cv2/playwright.
Every StyleKit is grounded in real reference productions with distinct surface material,
color polarity, typography pairing, border geometry, subtitle styling, numeric `rules`,
and explicit `avoid` anti-pattern guardrails (1:1 zero repetition across 20-case matrices).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

ThemePolarity = Literal[
    "dark_glass",
    "light_editorial",
    "frameless_serif",
    "cartographic_slate",
    "kinetic_bold",
    "terminal_neon",
    "chalk_lab",
    "broadcast_news",
    "finance_amber",
    "warm_pop",
    "swiss_grid",
    "film_grain",
    "blueprint_cyan",
    "newsprint_ink",
    "keynote_minimal",
    "bloomberg_mono",
    "kurzgesagt_flat",
    "japanese_zen",
    "cyber_emerald",
    "brutalist_yellow",
]

LIGHT_POLARITIES: frozenset[str] = frozenset(
    {
        "light_editorial",
        "kinetic_bold",
        "warm_pop",
        "swiss_grid",
        "newsprint_ink",
        "japanese_zen",
        "brutalist_yellow",
    }
)


@dataclass(frozen=True)
class StyleKit:
    """Declarative visual identity token set for AutoMotion v11 HTML/GSAP overlays."""

    kit_id: str
    display_name: str
    reference_source: str
    theme_polarity: ThemePolarity
    css_tokens: dict[str, str]
    rules: tuple[str, ...]
    avoid: tuple[str, ...]
    recommended_genres: tuple[str, ...]

    def is_light(self) -> bool:
        return self.theme_polarity in LIGHT_POLARITIES

    def to_css_root_block(self) -> str:
        """Serialize measured tokens into a deterministic CSS `:root` block."""
        lines = [":root {"]
        for key, value in self.css_tokens.items():
            css_var = key if key.startswith("--") else f"--{key}"
            lines.append(f"  {css_var}: {value};")
        lines.append("}")
        return "\n".join(lines)


def _kit(
    kit_id: str,
    display_name: str,
    reference_source: str,
    theme_polarity: ThemePolarity,
    tokens: dict[str, str],
    rules: tuple[str, ...],
    avoid: tuple[str, ...],
    genres: tuple[str, ...],
) -> StyleKit:
    return StyleKit(
        kit_id=kit_id,
        display_name=display_name,
        reference_source=reference_source,
        theme_polarity=theme_polarity,
        css_tokens=tokens,
        rules=rules,
        avoid=avoid,
        recommended_genres=genres,
    )


# 1–5: Original v11.1–v11.3 Core Kits
STUDIO_DARK_GLASS = _kit(
    "studio-dark-glass",
    "Studio Dark Glass",
    "MKBHD Studio / Andrej Karpathy Podcast (17_cinema_mkbhd.mp4)",
    "dark_glass",
    {
        "ac-surface": "linear-gradient(155deg, rgba(16, 18, 25, 0.86) 0%, rgba(12, 13, 18, 0.78) 100%)",
        "ac-surface-subtle": "rgba(255, 255, 255, 0.055)",
        "ac-border": "rgba(255, 255, 255, 0.14)",
        "ac-border-strong": "rgba(245, 184, 58, 0.55)",
        "ac-shadow": "0 28px 64px rgba(0, 0, 0, 0.52), inset 0 1px 0 rgba(255, 255, 255, 0.18)",
        "ac-ink-primary": "#F5F3EE",
        "ac-ink-secondary": "rgba(245, 243, 238, 0.68)",
        "ac-accent": "#F5B83A",
        "ac-accent-soft": "rgba(245, 184, 58, 0.16)",
        "ac-positive": "#34D399",
        "ac-danger": "#F87171",
        "ac-radius-card": "20px",
        "ac-radius-row": "12px",
        "ac-font-display": '-apple-system, BlinkMacSystemFont, "SF Pro Display", "PingFang SC", sans-serif',
        "ac-font-body": '-apple-system, BlinkMacSystemFont, "SF Pro Text", "PingFang SC", sans-serif',
        "ac-font-mono": '"SF Mono", ui-monospace, Menlo, monospace',
        "ac-sub-bg": "rgba(10, 11, 16, 0.72)",
        "ac-sub-border": "rgba(255, 255, 255, 0.12)",
        "ac-sub-color": "#F5F3EE",
        "ac-sub-hl": "#F5B83A",
    },
    (
        "Card width <= 37% of frame width, placed strictly in negative space.",
        "20px primary HUD radius, 12px row radius, 1px specular top-edge sheen.",
        "Single warm amber accent (#F5B83A); tabular numerals mandatory on counters.",
        "GSAP power3.out (0.45s) entrances with y+scale+opacity; exits power2.in (0.28s).",
    ),
    ("Full-screen PPT cutaways.", "Neon cyberpunk gradients.", "Pure #FFFFFF or #000000."),
    ("tech", "podcast"),
)

EDITORIAL_VOX_LIGHT = _kit(
    "editorial-vox-light",
    "Editorial Vox Light",
    "Vox Borders / Archival Newsroom (13_doc_vox.mp4)",
    "light_editorial",
    {
        "ac-surface": "#F6F3EB",
        "ac-surface-subtle": "#EBE6D9",
        "ac-border": "rgba(24, 25, 26, 0.18)",
        "ac-border-strong": "#18191A",
        "ac-shadow": "0 20px 48px rgba(14, 16, 20, 0.34), 6px 6px 0px rgba(24, 25, 26, 0.88)",
        "ac-ink-primary": "#18191A",
        "ac-ink-secondary": "#4B4D50",
        "ac-accent": "#E6C229",
        "ac-accent-soft": "#F7E84A",
        "ac-positive": "#1D7A5F",
        "ac-danger": "#D9483B",
        "ac-radius-card": "6px",
        "ac-radius-row": "4px",
        "ac-font-display": '"Helvetica Neue", "PingFang SC", Arial, sans-serif',
        "ac-font-body": '"Helvetica Neue", "PingFang SC", Arial, sans-serif',
        "ac-font-mono": '"SF Mono", ui-monospace, Menlo, monospace',
        "ac-sub-bg": "rgba(246, 243, 235, 0.94)",
        "ac-sub-border": "rgba(24, 25, 26, 0.22)",
        "ac-sub-color": "#18191A",
        "ac-sub-hl": "#D9483B",
    },
    (
        "Warm archival paper (#F6F3EB), crisp 6px corners, hard 6px ink offset shadow.",
        "Deep charcoal ink (#18191A) with monospace telemetry kickers.",
        "Vox highlighter (#F7E84A) behind kickers and coral-red (#D9483B) ceiling markers.",
        "Auto-collapses to corner micro-tag when speaker is centered (0.47 <= face_cx <= 0.53).",
    ),
    ("Dark blurred glassmorphism.", "Low-contrast pastel text.", "Covering centered hosts."),
    ("explainer", "news"),
)

CINEMA_MINIMAL_SERIF = _kit(
    "cinema-minimal-serif",
    "Cinema Minimal Serif",
    "Criterion / A24 Documentary (03_interview_shisanyao.mp4)",
    "frameless_serif",
    {
        "ac-surface": "transparent",
        "ac-surface-subtle": "rgba(250, 247, 240, 0.06)",
        "ac-border": "rgba(216, 199, 166, 0.42)",
        "ac-border-strong": "#D8C7A6",
        "ac-shadow": "none",
        "ac-ink-primary": "#FAF7F0",
        "ac-ink-secondary": "rgba(250, 247, 240, 0.72)",
        "ac-accent": "#D8C7A6",
        "ac-accent-soft": "rgba(216, 199, 166, 0.16)",
        "ac-positive": "#86C5A4",
        "ac-danger": "#E07A5F",
        "ac-radius-card": "0px",
        "ac-radius-row": "2px",
        "ac-font-display": '"Georgia", "Songti SC", "STSong", serif',
        "ac-font-body": '"PingFang SC", -apple-system, sans-serif',
        "ac-font-mono": '"SF Mono", ui-monospace, Menlo, monospace',
        "ac-sub-bg": "transparent",
        "ac-sub-border": "transparent",
        "ac-sub-color": "#FAF7F0",
        "ac-sub-hl": "#E8D5A8",
    },
    (
        "FRAMELESS: zero opaque card container boxes; feather-soft edge scrim only.",
        "Literary Serif headlines (30-34px) + tracked uppercase micro-kickers (0.22em).",
        "Single 1px warm champagne hairline (#D8C7A6) structural divider.",
        "Frameless cinema subtitles with subtle text-shadow only.",
    ),
    ("Heavy dark boxes or rounded borders.", "Loud saturated highlight pills.", "Bouncy overshoots."),
    ("interview", "documentary"),
)

DOCUMENTARY_CARTOGRAPHIC = _kit(
    "documentary-cartographic",
    "Documentary Cartographic",
    "Johnny Harris Investigative Documentary (14_doc_johnny_harris.mp4)",
    "cartographic_slate",
    {
        "ac-surface": "rgba(22, 32, 40, 0.90)",
        "ac-surface-subtle": "rgba(243, 237, 226, 0.08)",
        "ac-border": "rgba(243, 237, 226, 0.20)",
        "ac-border-strong": "#E85D5A",
        "ac-shadow": "0 24px 54px rgba(0, 0, 0, 0.48)",
        "ac-ink-primary": "#F3EDE2",
        "ac-ink-secondary": "rgba(243, 237, 226, 0.74)",
        "ac-accent": "#E85D5A",
        "ac-accent-soft": "rgba(232, 93, 90, 0.16)",
        "ac-positive": "#68A08E",
        "ac-danger": "#E85D5A",
        "ac-radius-card": "4px",
        "ac-radius-row": "3px",
        "ac-font-display": '"Georgia", "Songti SC", serif',
        "ac-font-body": '"PingFang SC", "Helvetica Neue", sans-serif',
        "ac-font-mono": '"SF Mono", ui-monospace, Menlo, monospace',
        "ac-sub-bg": "rgba(14, 20, 26, 0.84)",
        "ac-sub-border": "#E85D5A",
        "ac-sub-color": "#F3EDE2",
        "ac-sub-hl": "#FF8E8B",
    },
    (
        "Deep maritime slate (#162028 @ 90%) with subtle 18px topographic dot-grid.",
        "Sharp 3-4px dossier corners + 3px coral-rose (#E85D5A) accent pin.",
        "Georgia/Songti Serif titles paired with monospace coordinate kickers.",
        "Auto-retreat cleanly when source video cuts to its own split-screen chart.",
    ),
    ("Empty building-exterior B-Roll.", "Rounded tech HUD pills.", "Overlapping source charts."),
    ("macro_finance", "geopolitics"),
)

KINETIC_CREATOR_BOLD = _kit(
    "kinetic-creator-bold",
    "Kinetic Creator Bold",
    "9:16 Vertical Business & History Explainer",
    "kinetic_bold",
    {
        "ac-surface": "rgba(251, 248, 241, 0.95)",
        "ac-surface-subtle": "rgba(20, 20, 20, 0.05)",
        "ac-border": "rgba(20, 20, 20, 0.16)",
        "ac-border-strong": "#141414",
        "ac-shadow": "0 22px 48px rgba(0, 0, 0, 0.32), 6px 6px 0px #141414",
        "ac-ink-primary": "#141414",
        "ac-ink-secondary": "#525252",
        "ac-accent": "#E03E2D",
        "ac-accent-soft": "rgba(224, 62, 45, 0.12)",
        "ac-positive": "#1D7A5F",
        "ac-danger": "#E03E2D",
        "ac-radius-card": "14px",
        "ac-radius-row": "8px",
        "ac-font-display": '"PingFang SC", "Hiragino Sans GB", -apple-system, sans-serif',
        "ac-font-body": '"PingFang SC", "Hiragino Sans GB", -apple-system, sans-serif',
        "ac-font-mono": '"SF Mono", ui-monospace, Menlo, monospace',
        "ac-sub-bg": "rgba(20, 20, 20, 0.86)",
        "ac-sub-border": "rgba(251, 248, 241, 0.18)",
        "ac-sub-color": "#FBF8F1",
        "ac-sub-hl": "#FF7A6B",
    },
    (
        "9:16 native: lower-chest safe zone strictly below chin & above subtitles.",
        "Vertical split uses Top 52% mechanism B-Roll / Bottom 48% full head-and-shoulders.",
        "Split subtitles mount cleanly on the split seam — 0% chin/mouth clipping.",
        "Warm cream paper (#FBF8F1) + solid 2px charcoal frame + vermilion (#E03E2D) figures.",
    ),
    ("Shrinking 16:9 sidebars onto 9:16.", "Clipping chin/mouth in split panes.", "Empty desk B-Roll."),
    ("vertical_shorts", "business_history"),
)

# 6–20: 15 New Measured Style Kits for 20-Case 1:1 Zero-Repetition Matrix
FIRESHIP_TERMINAL_NEON = _kit(
    "fireship-terminal-neon",
    "Fireship Terminal Neon",
    "Fireship Code-in-100s (10_tech_fireship.mp4)",
    "terminal_neon",
    {
        "ac-surface": "rgba(9, 13, 18, 0.92)",
        "ac-surface-subtle": "rgba(0, 245, 160, 0.07)",
        "ac-border": "rgba(0, 245, 160, 0.28)",
        "ac-border-strong": "#00F5A0",
        "ac-shadow": "0 20px 50px rgba(0, 0, 0, 0.65), 0 0 0 1px rgba(0, 245, 160, 0.20)",
        "ac-ink-primary": "#E6FFF6",
        "ac-ink-secondary": "#7CE8C4",
        "ac-accent": "#00F5A0",
        "ac-accent-soft": "rgba(0, 245, 160, 0.16)",
        "ac-positive": "#00D9F5",
        "ac-danger": "#FF4D6D",
        "ac-radius-card": "8px",
        "ac-radius-row": "4px",
        "ac-font-display": '"SF Mono", ui-monospace, Menlo, monospace',
        "ac-font-body": '"SF Mono", "PingFang SC", ui-monospace, monospace',
        "ac-font-mono": '"SF Mono", ui-monospace, Menlo, monospace',
        "ac-sub-bg": "rgba(7, 11, 16, 0.88)",
        "ac-sub-border": "#00F5A0",
        "ac-sub-color": "#E6FFF6",
        "ac-sub-hl": "#00F5A0",
    },
    (
        "Monospace CLI aesthetic with terminal prompt kickers (`$ >`).",
        "Deep obsidian-navy (#090D12) + electric mint (#00F5A0) + cyan (#00D9F5).",
        "Fast 0.28s power4.out snap entrances matching rapid-fire dev pacing.",
        "8px crisp window corners with 1px luminous mint hairline.",
    ),
    ("Warm serif fonts.", "Slow documentary fades.", "Beige paper backgrounds."),
    ("coding", "developer"),
)

VERITASIUM_CHALK_LAB = _kit(
    "veritasium-chalk-lab",
    "Veritasium Chalk Lab",
    "Veritasium Physics & Science Lab (11_tech_veritasium.mp4)",
    "chalk_lab",
    {
        "ac-surface": "rgba(24, 34, 46, 0.92)",
        "ac-surface-subtle": "rgba(240, 244, 248, 0.08)",
        "ac-border": "rgba(240, 244, 248, 0.24)",
        "ac-border-strong": "#FF8C42",
        "ac-shadow": "0 24px 54px rgba(8, 12, 18, 0.52)",
        "ac-ink-primary": "#F2F5F8",
        "ac-ink-secondary": "#B2C2D2",
        "ac-accent": "#FF8C42",
        "ac-accent-soft": "rgba(255, 140, 66, 0.16)",
        "ac-positive": "#56CFE1",
        "ac-danger": "#FF595E",
        "ac-radius-card": "6px",
        "ac-radius-row": "4px",
        "ac-font-display": '"Georgia", "PingFang SC", serif',
        "ac-font-body": '"PingFang SC", -apple-system, sans-serif',
        "ac-font-mono": '"SF Mono", ui-monospace, Menlo, monospace',
        "ac-sub-bg": "rgba(20, 29, 40, 0.86)",
        "ac-sub-border": "rgba(255, 140, 66, 0.55)",
        "ac-sub-color": "#F2F5F8",
        "ac-sub-hl": "#FF8C42",
    },
    (
        "Slate chalkboard surface (#18222E) with chalk-white diagram lines.",
        "Warm lab orange (#FF8C42) for force/causality arrows and sky-cyan (#56CFE1) constants.",
        "Mechanism cross-sections prioritized over decorative B-Roll.",
        "Generous 4.5s+ dwell for equations and physical intuition diagrams.",
    ),
    ("Neon green gaming HUDs.", "Heavy drop-shadow bubbles.", "Unlabeled abstract shapes."),
    ("science", "physics"),
)

DAILYSHOW_BROADCAST_NEWS = _kit(
    "dailyshow-broadcast-news",
    "DailyShow Broadcast News",
    "Late-Night Broadcast Desk (05_talkshow_daily_show.mp4)",
    "broadcast_news",
    {
        "ac-surface": "linear-gradient(180deg, rgba(16, 36, 78, 0.94) 0%, rgba(10, 22, 52, 0.92) 100%)",
        "ac-surface-subtle": "rgba(255, 255, 255, 0.08)",
        "ac-border": "rgba(255, 255, 255, 0.22)",
        "ac-border-strong": "#E63946",
        "ac-shadow": "0 22px 48px rgba(4, 10, 28, 0.55)",
        "ac-ink-primary": "#F8FAFC",
        "ac-ink-secondary": "#BFD3F2",
        "ac-accent": "#E63946",
        "ac-accent-soft": "rgba(230, 57, 70, 0.22)",
        "ac-positive": "#38BDF8",
        "ac-danger": "#E63946",
        "ac-radius-card": "3px",
        "ac-radius-row": "2px",
        "ac-font-display": '"Helvetica Neue", "PingFang SC", Arial, sans-serif',
        "ac-font-body": '"Helvetica Neue", "PingFang SC", Arial, sans-serif',
        "ac-font-mono": '"SF Mono", ui-monospace, Menlo, monospace',
        "ac-sub-bg": "rgba(12, 28, 64, 0.90)",
        "ac-sub-border": "#E63946",
        "ac-sub-color": "#F8FAFC",
        "ac-sub-hl": "#FFD166",
    },
    (
        "Cobalt broadcast navy (#10244E) + crisp news-red (#E63946) top ribbon.",
        "Sharp 2-3px lower-third geometry with high-legibility uppercase kickers.",
        "Broadcast yellow (#FFD166) subtitle keyword callouts.",
        "Clean punchy 0.35s slide entrances.",
    ),
    ("Soft pastel palettes.", "Handwritten cursive fonts.", "Rounded 20px glass pills."),
    ("talkshow", "current_affairs"),
)

XIAOLIN_FINANCE_AMBER = _kit(
    "xiaolin-finance-amber",
    "Xiaolin Finance Amber",
    "Xiaolin Finance Deep-Dive (07_finance_xiaolin.mp4)",
    "finance_amber",
    {
        "ac-surface": "rgba(23, 21, 19, 0.92)",
        "ac-surface-subtle": "rgba(234, 179, 8, 0.08)",
        "ac-border": "rgba(234, 179, 8, 0.30)",
        "ac-border-strong": "#EAB308",
        "ac-shadow": "0 24px 54px rgba(0, 0, 0, 0.55)",
        "ac-ink-primary": "#FAF6ED",
        "ac-ink-secondary": "#C9BFA8",
        "ac-accent": "#EAB308",
        "ac-accent-soft": "rgba(234, 179, 8, 0.18)",
        "ac-positive": "#22C55E",
        "ac-danger": "#EF4444",
        "ac-radius-card": "10px",
        "ac-radius-row": "6px",
        "ac-font-display": '"PingFang SC", "Helvetica Neue", sans-serif',
        "ac-font-body": '"PingFang SC", "Helvetica Neue", sans-serif',
        "ac-font-mono": '"SF Mono", ui-monospace, Menlo, monospace',
        "ac-sub-bg": "rgba(20, 18, 16, 0.88)",
        "ac-sub-border": "rgba(234, 179, 8, 0.45)",
        "ac-sub-color": "#FAF6ED",
        "ac-sub-hl": "#FACC15",
    },
    (
        "Warm charcoal (#171513) + bullion gold (#EAB308) + market red/green deltas.",
        "Evidence-ledger numeric callouts with tabular alignment.",
        "10px refined editorial card radius.",
        "Explicit currency/unit labels on every bar.",
    ),
    ("Cold neon blue gradients.", "Unverified placeholder percentages.", "Cluttered multi-axis graphs."),
    ("finance", "markets"),
)

HOTONES_WARM_POP = _kit(
    "hotones-warm-pop",
    "HotOnes Warm Pop",
    "Hot Ones / High-Energy Podcast (02_interview_hot_ones.mp4)",
    "warm_pop",
    {
        "ac-surface": "#FFF8EE",
        "ac-surface-subtle": "#FFEAD1",
        "ac-border": "rgba(28, 20, 14, 0.22)",
        "ac-border-strong": "#1C140E",
        "ac-shadow": "0 18px 40px rgba(0, 0, 0, 0.36), 5px 5px 0px #FF6B2B",
        "ac-ink-primary": "#1C140E",
        "ac-ink-secondary": "#664C3A",
        "ac-accent": "#FF6B2B",
        "ac-accent-soft": "rgba(255, 107, 43, 0.16)",
        "ac-positive": "#16A34A",
        "ac-danger": "#DC2626",
        "ac-radius-card": "12px",
        "ac-radius-row": "8px",
        "ac-font-display": '"Helvetica Neue", "PingFang SC", sans-serif',
        "ac-font-body": '"PingFang SC", "Helvetica Neue", sans-serif',
        "ac-font-mono": '"SF Mono", ui-monospace, Menlo, monospace',
        "ac-sub-bg": "rgba(28, 20, 14, 0.88)",
        "ac-sub-border": "#FF6B2B",
        "ac-sub-color": "#FFF8EE",
        "ac-sub-hl": "#FF8F52",
    },
    (
        "Warm cream card (#FFF8EE) + vivid tangerine offset shadow (#FF6B2B).",
        "Bold geometric pop typography with crisp 2px espresso borders.",
        "High-contrast dark espresso subtitle bar with tangerine highlight.",
        "Energetic 0.36s power3.out entrance.",
    ),
    ("Cold corporate grays.", "Thin low-contrast hairlines.", "Muted gloomy overlays."),
    ("entertainment", "sports"),
)

SWISS_EDITORIAL_GRID = _kit(
    "swiss-editorial-grid",
    "Swiss Editorial Grid",
    "International Typographic Style / Economist Print",
    "swiss_grid",
    {
        "ac-surface": "#FFFFFF",
        "ac-surface-subtle": "#F2F2F2",
        "ac-border": "#D4D4D4",
        "ac-border-strong": "#0A0A0A",
        "ac-shadow": "0 18px 44px rgba(0, 0, 0, 0.28)",
        "ac-ink-primary": "#0A0A0A",
        "ac-ink-secondary": "#525252",
        "ac-accent": "#E11D2E",
        "ac-accent-soft": "rgba(225, 29, 46, 0.10)",
        "ac-positive": "#0A0A0A",
        "ac-danger": "#E11D2E",
        "ac-radius-card": "0px",
        "ac-radius-row": "0px",
        "ac-font-display": '"Helvetica Neue", "PingFang SC", Helvetica, Arial, sans-serif',
        "ac-font-body": '"Helvetica Neue", "PingFang SC", Helvetica, Arial, sans-serif',
        "ac-font-mono": '"SF Mono", ui-monospace, Menlo, monospace',
        "ac-sub-bg": "rgba(10, 10, 10, 0.90)",
        "ac-sub-border": "#E11D2E",
        "ac-sub-color": "#FFFFFF",
        "ac-sub-hl": "#FF4D5E",
    },
    (
        "Strict 0px Swiss modernist corners, pure black/white contrast, single Swiss red (#E11D2E).",
        "Asymmetric Helvetica Neue display hierarchy with crisp hairline dividers.",
        "Zero decorative gradients or drop-shadow glow.",
        "Clean mathematical grid alignment on all data rows.",
    ),
    ("Rounded corners (> 0px).", "Pastel or multi-color rainbows.", "Blurred glass surfaces."),
    ("economics", "strategy"),
)

FILM_ESSAY_WARM_GRAIN = _kit(
    "film-essay-warm-grain",
    "Film Essay Warm Grain",
    "Nerdwriter / Shisanyao Warm 35mm Essay (03_interview_shisanyao.mp4)",
    "film_grain",
    {
        "ac-surface": "rgba(28, 22, 18, 0.86)",
        "ac-surface-subtle": "rgba(238, 224, 203, 0.08)",
        "ac-border": "rgba(238, 224, 203, 0.24)",
        "ac-border-strong": "#D4A373",
        "ac-shadow": "0 24px 60px rgba(10, 6, 4, 0.56)",
        "ac-ink-primary": "#F4E9D8",
        "ac-ink-secondary": "#CBB99F",
        "ac-accent": "#D4A373",
        "ac-accent-soft": "rgba(212, 163, 115, 0.16)",
        "ac-positive": "#A3B18A",
        "ac-danger": "#BC6C25",
        "ac-radius-card": "2px",
        "ac-radius-row": "2px",
        "ac-font-display": '"Georgia", "Songti SC", serif',
        "ac-font-body": '"Songti SC", "Georgia", "PingFang SC", serif',
        "ac-font-mono": '"SF Mono", ui-monospace, Menlo, monospace',
        "ac-sub-bg": "rgba(22, 17, 13, 0.78)",
        "ac-sub-border": "rgba(212, 163, 115, 0.40)",
        "ac-sub-color": "#F4E9D8",
        "ac-sub-hl": "#E9C46A",
    },
    (
        "Warm sepia-espresso 35mm dark surface (#1C1612) + burnished sand (#D4A373).",
        "All-serif literary display + body pairing with generous tracking.",
        "Slow 0.55s poetic fade transitions.",
        "Ultra-restrained 2px corners matching cinema title cards.",
    ),
    ("Neon colors.", "Fast bouncy kinetic pops.", "Technical HUD chrome."),
    ("humanities", "film_essay"),
)

BLUEPRINT_ENGINEERING_CYAN = _kit(
    "blueprint-engineering-cyan",
    "Blueprint Engineering Cyan",
    "Real Engineering / CAD Architectural Schematic",
    "blueprint_cyan",
    {
        "ac-surface": "rgba(11, 37, 69, 0.92)",
        "ac-surface-subtle": "rgba(142, 202, 230, 0.10)",
        "ac-border": "rgba(142, 202, 230, 0.34)",
        "ac-border-strong": "#8ECAE6",
        "ac-shadow": "0 24px 52px rgba(4, 14, 30, 0.54)",
        "ac-ink-primary": "#F0F8FF",
        "ac-ink-secondary": "#9FD4EE",
        "ac-accent": "#38BDF8",
        "ac-accent-soft": "rgba(56, 189, 248, 0.18)",
        "ac-positive": "#7DD3FC",
        "ac-danger": "#FB923C",
        "ac-radius-card": "2px",
        "ac-radius-row": "2px",
        "ac-font-display": '"SF Mono", "PingFang SC", ui-monospace, monospace',
        "ac-font-body": '"PingFang SC", -apple-system, sans-serif',
        "ac-font-mono": '"SF Mono", ui-monospace, Menlo, monospace',
        "ac-sub-bg": "rgba(8, 28, 54, 0.88)",
        "ac-sub-border": "#38BDF8",
        "ac-sub-color": "#F0F8FF",
        "ac-sub-hl": "#7DD3FC",
    },
    (
        "Prussian blueprint navy (#0B2545) + crisp white/cyan schematic lines (#38BDF8).",
        "CAD-grade 2px corners + monospace dimension callouts.",
        "Safety orange (#FB923C) reserved strictly for bottleneck warnings.",
        "Ideal for hardware, semiconductor, and systems architecture topics.",
    ),
    ("Warm beige paper.", "Organic curved blobs.", "Soft blurred cards."),
    ("hardware", "engineering"),
)

NYT_NEWSPRINT_INK = _kit(
    "nyt-newsprint-ink",
    "NYT Newsprint Ink",
    "New York Times Visual Investigations Broadsheet",
    "newsprint_ink",
    {
        "ac-surface": "#F4F1EA",
        "ac-surface-subtle": "#E8E3D8",
        "ac-border": "rgba(18, 18, 18, 0.24)",
        "ac-border-strong": "#121212",
        "ac-shadow": "0 18px 42px rgba(0, 0, 0, 0.32)",
        "ac-ink-primary": "#121212",
        "ac-ink-secondary": "#4A4A4A",
        "ac-accent": "#1F4E79",
        "ac-accent-soft": "rgba(31, 78, 121, 0.12)",
        "ac-positive": "#2E6F40",
        "ac-danger": "#9B2226",
        "ac-radius-card": "2px",
        "ac-radius-row": "2px",
        "ac-font-display": '"Georgia", "Songti SC", "Times New Roman", serif',
        "ac-font-body": '"Georgia", "PingFang SC", serif',
        "ac-font-mono": '"SF Mono", ui-monospace, Menlo, monospace',
        "ac-sub-bg": "rgba(244, 241, 234, 0.95)",
        "ac-sub-border": "#121212",
        "ac-sub-color": "#121212",
        "ac-sub-hl": "#9B2226",
    },
    (
        "Classic broadsheet newsprint (#F4F1EA) + deep newspaper ink (#121212).",
        "Authoritative serif masthead headlines with navy (#1F4E79) & crimson (#9B2226) data accents.",
        "Crisp 1px ink rules and archival footnote citations.",
        "Light broadsheet subtitle strip with black 1.5px hairline border.",
    ),
    ("Neon highlights.", "Rounded 16px+ consumer app cards.", "Dark glass overlays."),
    ("journalism", "policy"),
)

APPLE_KEYNOTE_MINIMAL = _kit(
    "apple-keynote-minimal",
    "Apple Keynote Minimal",
    "Apple Event Titanium Dark Stage",
    "keynote_minimal",
    {
        "ac-surface": "linear-gradient(160deg, rgba(28, 28, 32, 0.90) 0%, rgba(12, 12, 14, 0.88) 100%)",
        "ac-surface-subtle": "rgba(255, 255, 255, 0.06)",
        "ac-border": "rgba(255, 255, 255, 0.14)",
        "ac-border-strong": "#A1A1AA",
        "ac-shadow": "0 30px 70px rgba(0, 0, 0, 0.60)",
        "ac-ink-primary": "#F5F5F7",
        "ac-ink-secondary": "#A1A1A6",
        "ac-accent": "#2997FF",
        "ac-accent-soft": "rgba(41, 151, 255, 0.16)",
        "ac-positive": "#30D158",
        "ac-danger": "#FF453A",
        "ac-radius-card": "22px",
        "ac-radius-row": "14px",
        "ac-font-display": '-apple-system, BlinkMacSystemFont, "SF Pro Display", "PingFang SC", sans-serif',
        "ac-font-body": '-apple-system, BlinkMacSystemFont, "SF Pro Text", "PingFang SC", sans-serif',
        "ac-font-mono": '"SF Mono", ui-monospace, Menlo, monospace',
        "ac-sub-bg": "rgba(18, 18, 20, 0.78)",
        "ac-sub-border": "rgba(255, 255, 255, 0.12)",
        "ac-sub-color": "#F5F5F7",
        "ac-sub-hl": "#2997FF",
    },
    (
        "Space-black titanium surface (#1C1C20) + Apple Blue (#2997FF) precision accent.",
        "Generous 22px squircle corners + SF Pro tight headline tracking (-0.03em).",
        "Ultra-clean spacious negative space with minimal chrome.",
        "Silky 0.50s power3.out entrance choreography.",
    ),
    ("Hard offset shadows.", "Busy gridlines or newspaper borders.", "Warm sepia tones."),
    ("product_launch", "keynote"),
)

BLOOMBERG_TERMINAL_AMBER = _kit(
    "bloomberg-terminal-amber",
    "Bloomberg Terminal Amber",
    "Bloomberg Professional Market Terminal",
    "bloomberg_mono",
    {
        "ac-surface": "rgba(8, 8, 10, 0.94)",
        "ac-surface-subtle": "rgba(255, 159, 28, 0.08)",
        "ac-border": "rgba(255, 159, 28, 0.34)",
        "ac-border-strong": "#FF9F1C",
        "ac-shadow": "0 20px 48px rgba(0, 0, 0, 0.70)",
        "ac-ink-primary": "#FFB703",
        "ac-ink-secondary": "#D99B26",
        "ac-accent": "#FF9F1C",
        "ac-accent-soft": "rgba(255, 159, 28, 0.18)",
        "ac-positive": "#2EC4B6",
        "ac-danger": "#E71D36",
        "ac-radius-card": "2px",
        "ac-radius-row": "2px",
        "ac-font-display": '"SF Mono", ui-monospace, Menlo, monospace',
        "ac-font-body": '"SF Mono", "PingFang SC", ui-monospace, monospace',
        "ac-font-mono": '"SF Mono", ui-monospace, Menlo, monospace',
        "ac-sub-bg": "rgba(6, 6, 8, 0.92)",
        "ac-sub-border": "#FF9F1C",
        "ac-sub-color": "#FFF3D6",
        "ac-sub-hl": "#FF9F1C",
    },
    (
        "Pure terminal black (#08080A) + Bloomberg amber (#FF9F1C) + teal/crimson deltas.",
        "100% tabular monospace data density with 2px sharp institutional borders.",
        "Uppercase ticker-style kickers (`USD · MACRO · LIVE`).",
        "Zero decorative curves or soft shadows.",
    ),
    ("Serif editorial typography.", "Rounded consumer cards.", "Pastel backgrounds."),
    ("trading", "institutional_finance"),
)

KURZGESAGT_FLAT_VIBRANT = _kit(
    "kurzgesagt-flat-vibrant",
    "Kurzgesagt Flat Vibrant",
    "Kurzgesagt — In a Nutshell Cosmic Flat Vector",
    "kurzgesagt_flat",
    {
        "ac-surface": "linear-gradient(145deg, rgba(24, 24, 68, 0.94) 0%, rgba(42, 27, 94, 0.92) 100%)",
        "ac-surface-subtle": "rgba(255, 255, 255, 0.09)",
        "ac-border": "rgba(125, 211, 252, 0.30)",
        "ac-border-strong": "#FF7A59",
        "ac-shadow": "0 24px 54px rgba(10, 8, 36, 0.56)",
        "ac-ink-primary": "#F8FAFF",
        "ac-ink-secondary": "#C4CCF5",
        "ac-accent": "#FF7A59",
        "ac-accent-soft": "rgba(255, 122, 89, 0.22)",
        "ac-positive": "#38E4AE",
        "ac-danger": "#FF4D8D",
        "ac-radius-card": "24px",
        "ac-radius-row": "14px",
        "ac-font-display": '"Helvetica Neue", "PingFang SC", sans-serif',
        "ac-font-body": '"PingFang SC", "Helvetica Neue", sans-serif',
        "ac-font-mono": '"SF Mono", ui-monospace, Menlo, monospace',
        "ac-sub-bg": "rgba(20, 18, 56, 0.90)",
        "ac-sub-border": "#FF7A59",
        "ac-sub-color": "#F8FAFF",
        "ac-sub-hl": "#FFD166",
    },
    (
        "Deep cosmic indigo (#181844) + friendly flat coral (#FF7A59) + mint (#38E4AE).",
        "Playful 24px rounded vector card corners with crisp flat color fills.",
        "Warm sunshine yellow (#FFD166) highlights on cosmic subtitle pill.",
        "Accessible, friendly science explainer visual tone.",
    ),
    ("Gritty film grain.", "Sharp 0px brutalist borders.", "Monochrome gray palettes."),
    ("science_explainer", "education"),
)

JAPANESE_MAGAZINE_ZEN = _kit(
    "japanese-magazine-zen",
    "Japanese Magazine Zen",
    "BRUTUS / Casa BRUTUS Japanese Editorial Print",
    "japanese_zen",
    {
        "ac-surface": "#F7F3EC",
        "ac-surface-subtle": "#EFE9DE",
        "ac-border": "rgba(30, 45, 74, 0.20)",
        "ac-border-strong": "#1E2D4A",
        "ac-shadow": "0 18px 42px rgba(20, 24, 34, 0.24)",
        "ac-ink-primary": "#1E2D4A",
        "ac-ink-secondary": "#5C6880",
        "ac-accent": "#2B4C7E",
        "ac-accent-soft": "rgba(43, 76, 126, 0.12)",
        "ac-positive": "#3A6B5C",
        "ac-danger": "#B84A39",
        "ac-radius-card": "4px",
        "ac-radius-row": "3px",
        "ac-font-display": '"Songti SC", "Hiragino Mincho ProN", "Georgia", serif',
        "ac-font-body": '"PingFang SC", "Hiragino Sans", sans-serif',
        "ac-font-mono": '"SF Mono", ui-monospace, Menlo, monospace',
        "ac-sub-bg": "rgba(247, 243, 236, 0.94)",
        "ac-sub-border": "rgba(30, 45, 74, 0.28)",
        "ac-sub-color": "#1E2D4A",
        "ac-sub-hl": "#B84A39",
    },
    (
        "Warm washi-cream paper (#F7F3EC) + deep indigo ink (#1E2D4A) + persimmon (#B84A39) accents.",
        "Generous editorial breathing whitespace and delicate 1px indigo dividers.",
        "Serene serif headlines paired with clean sans body copy.",
        "Calm, refined 0.50s transitions with zero visual noise.",
    ),
    ("Loud neon colors.", "Heavy thick black brutalist outlines.", "Dense cluttered tables."),
    ("lifestyle", "design"),
)

CYBER_HUD_EMERALD = _kit(
    "cyber-hud-emerald",
    "Cyber HUD Emerald",
    "Tactical Telemetry & Systems Monitor",
    "cyber_emerald",
    {
        "ac-surface": "rgba(7, 20, 18, 0.92)",
        "ac-surface-subtle": "rgba(16, 185, 129, 0.10)",
        "ac-border": "rgba(16, 185, 129, 0.34)",
        "ac-border-strong": "#10B981",
        "ac-shadow": "0 22px 54px rgba(0, 10, 8, 0.62)",
        "ac-ink-primary": "#ECFDF5",
        "ac-ink-secondary": "#6EE7B7",
        "ac-accent": "#10B981",
        "ac-accent-soft": "rgba(16, 185, 129, 0.18)",
        "ac-positive": "#34D399",
        "ac-danger": "#F59E0B",
        "ac-radius-card": "4px",
        "ac-radius-row": "3px",
        "ac-font-display": '"SF Mono", "PingFang SC", ui-monospace, monospace',
        "ac-font-body": '"PingFang SC", "SF Mono", sans-serif',
        "ac-font-mono": '"SF Mono", ui-monospace, Menlo, monospace',
        "ac-sub-bg": "rgba(6, 18, 16, 0.90)",
        "ac-sub-border": "#10B981",
        "ac-sub-color": "#ECFDF5",
        "ac-sub-hl": "#34D399",
    },
    (
        "Deep tactical pine-black (#071412) + crisp emerald telemetry lines (#10B981).",
        "4px technical bezel corners + monospace radar/metric kickers.",
        "Amber (#F59E0B) reserved for alert thresholds.",
        "High contrast readability over dark server/keynote stages.",
    ),
    ("Warm beige or cream paper.", "Literary serif typography.", "Soft pastel gradients."),
    ("security", "infrastructure"),
)

BRUTALIST_POSTER_YELLOW = _kit(
    "brutalist-poster-yellow",
    "Brutalist Poster Yellow",
    "Neo-Brutalist High-Impact Poster & Viral Shorts",
    "brutalist_yellow",
    {
        "ac-surface": "#FFE81A",
        "ac-surface-subtle": "#FFFFFF",
        "ac-border": "#0F0F0F",
        "ac-border-strong": "#0F0F0F",
        "ac-shadow": "8px 8px 0px #0F0F0F",
        "ac-ink-primary": "#0F0F0F",
        "ac-ink-secondary": "#262626",
        "ac-accent": "#0F0F0F",
        "ac-accent-soft": "#FFFFFF",
        "ac-positive": "#0F0F0F",
        "ac-danger": "#D90429",
        "ac-radius-card": "0px",
        "ac-radius-row": "0px",
        "ac-font-display": '"Helvetica Neue", "PingFang SC", Arial, sans-serif',
        "ac-font-body": '"PingFang SC", "Helvetica Neue", sans-serif',
        "ac-font-mono": '"SF Mono", ui-monospace, Menlo, monospace',
        "ac-sub-bg": "#FFE81A",
        "ac-sub-border": "#0F0F0F",
        "ac-sub-color": "#0F0F0F",
        "ac-sub-hl": "#D90429",
    },
    (
        "Pure poster yellow (#FFE81A) + crisp white inner blocks + 2px solid black border + 8px hard shadow.",
        "0px sharp brutalist poster corners — zero soft blur or glassmorphism.",
        "High-contrast crimson (#D90429) highlight on bright yellow subtitle bar.",
        "Unmistakable bold poster energy for punchy opinions & vertical shorts.",
    ),
    ("Soft shadows or frosted glass.", "Low-contrast muted grays.", "Delicate serif flourishes."),
    ("opinion", "viral_shorts"),
)

ALL_BUILTIN_STYLE_KITS: tuple[StyleKit, ...] = (
    STUDIO_DARK_GLASS,
    EDITORIAL_VOX_LIGHT,
    CINEMA_MINIMAL_SERIF,
    DOCUMENTARY_CARTOGRAPHIC,
    KINETIC_CREATOR_BOLD,
    FIRESHIP_TERMINAL_NEON,
    VERITASIUM_CHALK_LAB,
    DAILYSHOW_BROADCAST_NEWS,
    XIAOLIN_FINANCE_AMBER,
    HOTONES_WARM_POP,
    SWISS_EDITORIAL_GRID,
    FILM_ESSAY_WARM_GRAIN,
    BLUEPRINT_ENGINEERING_CYAN,
    NYT_NEWSPRINT_INK,
    APPLE_KEYNOTE_MINIMAL,
    BLOOMBERG_TERMINAL_AMBER,
    KURZGESAGT_FLAT_VIBRANT,
    JAPANESE_MAGAZINE_ZEN,
    CYBER_HUD_EMERALD,
    BRUTALIST_POSTER_YELLOW,
)


class StyleKitRegistry:
    """Registry of measured AutoMotion v11 Visual Style Kits."""

    def __init__(self, kits: tuple[StyleKit, ...] | None = None) -> None:
        self._kits: dict[str, StyleKit] = {}
        for kit in kits or ALL_BUILTIN_STYLE_KITS:
            self.register(kit)

    def register(self, kit: StyleKit) -> None:
        self._kits[kit.kit_id] = kit

    def get(self, kit_id: str) -> StyleKit:
        if kit_id not in self._kits:
            raise KeyError(f"Unknown AutoMotion v11 StyleKit: {kit_id!r}")
        return self._kits[kit_id]

    def list_ids(self) -> list[str]:
        return sorted(self._kits.keys())

    def all_kits(self) -> list[StyleKit]:
        return [self._kits[k] for k in self.list_ids()]

    def resolve_for_genre(self, genre_id: str | None) -> StyleKit:
        key = str(genre_id or "").strip().lower()
        for kit in self._kits.values():
            if key in kit.recommended_genres:
                return kit
        if "studio-dark-glass" in self._kits:
            return self._kits["studio-dark-glass"]
        return next(iter(self._kits.values()))


GLOBAL_STYLE_KIT_REGISTRY = StyleKitRegistry()
