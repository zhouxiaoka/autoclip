"""AutoMotion v11.1 Visual Style Kits (extract-taste measured design tokens).

Strict portable-Python contract: pure stdlib, zero top-level numpy/PIL/cv2/playwright.
Each StyleKit is grounded in real measured Golden Case keyframes rather than
generic LLM defaults, exporting deterministic CSS `:root` tokens, numeric layout
rules, and explicit anti-pattern (`avoid`) guardrails.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

ThemePolarity = Literal["dark_glass", "light_editorial", "frameless_serif", "cartographic_slate", "kinetic_bold"]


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

    def to_css_root_block(self) -> str:
        """Serialize measured tokens into a deterministic CSS `:root` block."""
        lines = [":root {"]
        for key, value in self.css_tokens.items():
            css_var = key if key.startswith("--") else f"--{key}"
            lines.append(f"  {css_var}: {value};")
        lines.append("}")
        return "\n".join(lines)


STUDIO_DARK_GLASS = StyleKit(
    kit_id="studio-dark-glass",
    display_name="Studio Dark Glass",
    reference_source="MKBHD Studio / Andrej Karpathy Podcast (17_cinema_mkbhd.mp4)",
    theme_polarity="dark_glass",
    css_tokens={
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
        "ac-sub-bg": "rgba(10, 11, 16, 0.68)",
        "ac-sub-border": "rgba(255, 255, 255, 0.11)",
        "ac-sub-color": "#F5F3EE",
        "ac-sub-hl": "#F5B83A",
    },
    rules=(
        "Card width <= 37% of frame width (472px @ 1280w), placed strictly in negative space.",
        "Border radius 20px on primary HUD, 12px on nested rows, 1px specular top-edge sheen.",
        "Single warm amber accent (#F5B83A); emerald (#34D399) reserved strictly for checkmarks.",
        "Tabular numerals (`font-variant-numeric: tabular-nums`) mandatory on all KPI counters.",
        "Entrances use GSAP power3.out (0.42–0.48s) with y+scale+opacity; exits power2.in (0.28s).",
    ),
    avoid=(
        "Full-screen black or beige PPT cutaways that hide the speaker.",
        "Neon cyan/purple cyberpunk gradients or heavy outer glow blurs.",
        "Pure #FFFFFF or #000000 — always warm-tint neutrals (#F5F3EE / #0E1016).",
    ),
    recommended_genres=("tech", "podcast", "commentary"),
)

EDITORIAL_VOX_LIGHT = StyleKit(
    kit_id="editorial-vox-light",
    display_name="Editorial Vox Light",
    reference_source="Vox Borders / Johnny Harris Archival Newsroom (13_doc_vox.mp4)",
    theme_polarity="light_editorial",
    css_tokens={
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
        "ac-font-display": '"Helvetica Neue", "PingFang SC", "Hiragino Sans GB", Arial, sans-serif',
        "ac-font-body": '"Helvetica Neue", "PingFang SC", "Hiragino Sans GB", Arial, sans-serif',
        "ac-font-mono": '"SF Mono", ui-monospace, Menlo, monospace',
        "ac-sub-bg": "rgba(246, 243, 235, 0.94)",
        "ac-sub-border": "rgba(24, 25, 26, 0.22)",
        "ac-sub-color": "#18191A",
        "ac-sub-hl": "#D9483B",
    },
    rules=(
        "Warm archival paper card surface (#F6F3EB) with crisp 6px editorial corners and hard 6px ink offset shadow.",
        "High-contrast deep ink typography (#18191A, WCAG AAA > 14:1) with monospace telemetry kickers.",
        "Signature Vox highlighter band (#F7E84A) behind key phrases/kicker tags and coral-red (#D9483B) ceiling markers.",
        "Visible 1px editorial grid hairlines behind charts; zero blurred dark glass.",
        "Auto-collapses to compact corner micro-tag whenever speaker is centered (0.47 <= face_cx <= 0.53).",
    ),
    avoid=(
        "Dark blurred glassmorphism or rounded bubble pills (radius > 8px).",
        "Low-contrast pastel text on light paper.",
        "Blocking the speaker's face or shoulders on centered camera angles.",
    ),
    recommended_genres=("explainer", "finance", "news"),
)

CINEMA_MINIMAL_SERIF = StyleKit(
    kit_id="cinema-minimal-serif",
    display_name="Cinema Minimal Serif",
    reference_source="Shisanyao / Criterion / A24 Documentary (03_interview_shisanyao.mp4)",
    theme_polarity="frameless_serif",
    css_tokens={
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
        "ac-font-display": '"Georgia", "Songti SC", "STSong", "Times New Roman", serif',
        "ac-font-body": '"PingFang SC", -apple-system, "Helvetica Neue", sans-serif',
        "ac-font-mono": '"SF Mono", ui-monospace, Menlo, monospace',
        "ac-sub-bg": "transparent",
        "ac-sub-border": "transparent",
        "ac-sub-color": "#FAF7F0",
        "ac-sub-hl": "#E8D5A8",
    },
    rules=(
        "FRAMELESS: zero opaque card container boxes; float typography over a feather-soft edge scrim.",
        "Pair literary Serif headlines (Georgia / Songti SC, 30–34px) with tracked uppercase micro-kickers (11px, 0.22em).",
        "Use a single 1px warm champagne hairline (#D8C7A6, 40px wide) as the sole structural divider.",
        "Pure cinema subtitles with zero pill background — crisp warm ivory (#FAF7F0) + soft 0 2px 14px shadow.",
        "Restrained motion: slow editorial fades (0.55s power2.out), minimal travel (10px max).",
    ),
    avoid=(
        "Heavy dark boxes, thick rounded borders, drop-shadowed cards, or bouncy spring overshoots.",
        "Loud saturated highlight colors or gaming/HUD chrome.",
        "Crowding more than 3 data points on screen simultaneously.",
    ),
    recommended_genres=("interview", "documentary", "short_drama"),
)


DOCUMENTARY_CARTOGRAPHIC = StyleKit(
    kit_id="documentary-cartographic",
    display_name="Documentary Cartographic",
    reference_source="Johnny Harris Investigative Documentary (14_doc_johnny_harris.mp4)",
    theme_polarity="cartographic_slate",
    css_tokens={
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
        "ac-font-display": '"Georgia", "Songti SC", "Times New Roman", serif',
        "ac-font-body": '"PingFang SC", "Helvetica Neue", -apple-system, sans-serif',
        "ac-font-mono": '"SF Mono", ui-monospace, Menlo, monospace',
        "ac-sub-bg": "rgba(14, 20, 26, 0.84)",
        "ac-sub-border": "#E85D5A",
        "ac-sub-color": "#F3EDE2",
        "ac-sub-hl": "#FF8E8B",
    },
    rules=(
        "Deep maritime slate surface (#162028 @ 90%) with subtle 18px topographic dot-grid.",
        "Sharp 3-4px dossier corners + 3px coral-rose (#E85D5A) top/left pin rule.",
        "Georgia/Songti Serif editorial titles paired with uppercase monospace coordinate kickers.",
        "Muted moss-teal (#68A08E) for baseline series; coral-rose (#E85D5A) for crossover inflection points.",
        "Auto-retreat cleanly when source video cuts to its own native split-screen chart.",
    ),
    avoid=(
        "Empty building-exterior B-Roll without mechanism annotations.",
        "Rounded tech HUD pills or neon cyberpunk gradients.",
        "Overlapping speaker hands, physical props, or source charts.",
    ),
    recommended_genres=("macro_finance", "history", "geopolitics"),
)

KINETIC_CREATOR_BOLD = StyleKit(
    kit_id="kinetic-creator-bold",
    display_name="Kinetic Creator Bold",
    reference_source="Vertical Creator Business & History Explainer (9:16 Native)",
    theme_polarity="kinetic_bold",
    css_tokens={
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
    rules=(
        "9:16 vertical-native: lower-chest safe zone (bottom: 232px) strictly below chin & above subtitles.",
        "Vertical split-screen uses Top 52% mechanism B-Roll / Bottom 48% full head-and-shoulders speaker.",
        "Split-screen subtitles mount cleanly at the split seam or below chin — 0% mouth/chin clipping.",
        "Warm cream paper (#FBF8F1) + solid 2px charcoal frame + vermilion (#E03E2D) kinetic figures.",
    ),
    avoid=(
        "Shrinking 16:9 sidebars onto a 9:16 vertical frame.",
        "Clipping the speaker's chin or mouth in bottom split-screen panes.",
        "Decorative empty notebook/desk B-Roll with zero quantitative information gain.",
    ),
    recommended_genres=("vertical_shorts", "business_history", "creator_explainer"),
)


class StyleKitRegistry:
    """Registry of measured AutoMotion v11 Visual Style Kits."""

    def __init__(self, kits: tuple[StyleKit, ...] | None = None) -> None:
        self._kits: dict[str, StyleKit] = {}
        for kit in kits or (
            STUDIO_DARK_GLASS,
            EDITORIAL_VOX_LIGHT,
            CINEMA_MINIMAL_SERIF,
            DOCUMENTARY_CARTOGRAPHIC,
            KINETIC_CREATOR_BOLD,
        ):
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
