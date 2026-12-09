"""Stage 3 — Per-Clip Dynamic Design System Synthesizer for AutoMotion v8.

Synthesizes a bespoke ``ArtDirectionSpec`` in continuous **OKLCH** color space from
``(CognitivePlan × FootageProfile × optional BrandKit × optional Exemplar inspirations)``.

Core Design Laws enforced in math (ZERO fixed template switching):
1. **OKLCH Color Assimilation**:
   - Zero pure ``#000000`` or pure ``#FFFFFF``.
   - Tints dark charcoal or light archival paper / Swiss alabaster surfaces by ``0.015–0.040``
     OKLCH Chroma toward the footage's ``dominant_oklch`` hue (or ``BrandKit`` anchor).
   - Selects **1** high-chroma editorial accent (vermilion, terracotta, cobalt, emerald, amber,
     or BrandKit primary) mathematically luminance-locked for WCAG ``>= 4.55:1`` text contrast.
   - **Explicitly bans** AI SaaS ``#11161F`` + ``#38BDF8`` cyan-on-dark defaults and neighbors.
2. **Register-Switched Typography**:
   - Pairs expressive narrative serif/display (``ACEdSerif`` / ``ACNoto``) with industrial
     tabular data voice (``ACDin`` / ``ACMono``) and cartographic serif (``ACGeorgia``).
3. **Topic × WPM Texture, Layout Grammar & Motion Damping**:
   - Maps domain + primary archetype + speaking cadence continuously to ``texture_kind``,
     ``layout_grammar``, ``motion_easing``, and ``enter_ms``.
"""
from __future__ import annotations

import math
import re
from typing import Any, Literal, Sequence

from backend.services.studio.automotion.contracts import (
    ArtDirectionSpec,
    AutoMotionUXMode,
    CleanClipBundle,
    CognitiveArchetype,
    CognitivePlan,
    FootageProfile,
    LayoutGrammar,
    StudioAutoMotionOptions,
    StyleFamilyOverride,
    TextureKind,
)
from backend.services.studio.automotion.stage1_profiler import (
    _srgb_channel_to_linear,
    hex_to_oklch,
    oklch_to_hex,
)

BANNED_EXACT_HEXES: frozenset[str] = frozenset(
    {
        "#000000",
        "#FFFFFF",
        "#11161F",
        "#38BDF8",
    }
)

# Canonical editorial accent anchors: (name, hex)
EDITORIAL_ACCENTS: dict[str, str] = {
    "vermilion": "#C84B31",
    "terracotta": "#E05A3A",
    "muted_terracotta": "#B84A32",
    "warm_terracotta": "#E06D50",
    "cobalt": "#1D4ED8",
    "emerald": "#0F766E",
    "sage_deep": "#1F6E5C",
    "sage_soft": "#5EB098",
    "amber": "#B45309",
}

_HUMANITIES_GEO_RE = re.compile(
    r"(?:求学|未名湖|哈德逊|密歇根|普林斯顿|迁徙|历史|人文|地理|考古|文学|博物馆|临水|海岸|"
    r"history|humanities|geography|cartography|migration|archive|waterfront|journey)",
    re.IGNORECASE,
)
_PSYCH_PHILOSOPHY_RE = re.compile(
    r"(?:心理|潜意识|潛意識|猎物|獵物|牧羊犬|主体性|主體性|内耗|內耗|精神损耗|防御机制|防禦機制|防御惯性|"
    r"执念|執念|接纳|接納|边界|邊界|孤独|孤獨|哲学|哲學|人性|存在|无常|無常|侥幸|僥倖|自我觉察|自我覺察|"
    r"内在折点|表层惯性|主体转向|自我秩序|自我认知|自我認同|内在循环|觉察破局|亲密关系|親密關係|原生家庭|讨好|焦虑|焦慮|"
    r"psycholog|philosoph|paradox|dialectic|ego|avoidance|subconscious|identity|vulnerability|agency|"
    r"feedback loop|surface trap|conscious shift|inner boundary|self-worth)",
    re.IGNORECASE,
)
_MEDICAL_SCIENCE_RE = re.compile(
    r"(?:医学|临床|解剖|关节|膝|韧带|半月板|生理|手术|细胞|基因|神经|物理|工程|实验室|诊室|受力|"
    r"medical|clinical|anatomy|biomechanics|knee|ligament|surgery|physiology|laboratory|schematic|engineering)",
    re.IGNORECASE,
)
_SPORTS_ACTION_RE = re.compile(
    r"(?:体育|跳高|百米|短跑|奥运|夺冠|世界纪录|破纪录|爆发力|极限|篮球|足球|训练最好|比赛巅峰|"
    r"sports|olympic|world record|sprint|jump|athlete|championship|explosive|peak)",
    re.IGNORECASE,
)
_FINANCE_DATA_RE = re.compile(
    r"(?:国债|利率|通胀|财报|市值|营收|赤字|宏观|基准|天花板|算力|大模型|推理|ARC-AGI|"
    r"benchmark|revenue|gdp|debt|yield|inflation|market|data center|agi|llm)",
    re.IGNORECASE,
)


# ---------------------------------------------------------------------------
# Photometric Contrast & Circular Hue Mathematics
# ---------------------------------------------------------------------------
def relative_luminance(hex_color: str) -> float:
    """Compute WCAG 2.1 relative luminance Y in [0.0, 1.0]."""
    h = str(hex_color or "").strip().lstrip("#")
    if len(h) == 3:
        h = "".join(ch * 2 for ch in h)
    r = _srgb_channel_to_linear(int(h[0:2], 16) / 255.0)
    g = _srgb_channel_to_linear(int(h[2:4], 16) / 255.0)
    b = _srgb_channel_to_linear(int(h[4:6], 16) / 255.0)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def wcag_contrast_ratio(fg_hex: str, bg_hex: str) -> float:
    """Compute WCAG 2.1 contrast ratio (>= 1.0) between two hex colors."""
    y1 = relative_luminance(fg_hex)
    y2 = relative_luminance(bg_hex)
    hi, lo = (y1, y2) if y1 >= y2 else (y2, y1)
    return (hi + 0.05) / (lo + 0.05)


def _blend_hue_deg(h1: float, h2: float, weight2: float) -> float:
    """Circularly interpolate two hue angles in degrees."""
    w2 = max(0.0, min(1.0, float(weight2)))
    w1 = 1.0 - w2
    x = w1 * math.cos(math.radians(h1)) + w2 * math.cos(math.radians(h2))
    y = w1 * math.sin(math.radians(h1)) + w2 * math.sin(math.radians(h2))
    if abs(x) < 1e-7 and abs(y) < 1e-7:
        return h1 % 360.0
    return (math.degrees(math.atan2(y, x)) + 360.0) % 360.0


def ensure_luminance_safe_hex(
    candidate_hex: str,
    bg_hex: str,
    *,
    min_contrast: float = 4.65,
) -> str:
    """Preserve exact candidate hex if WCAG >= ``min_contrast``, else adjust OKLCH L minimally."""
    norm = candidate_hex.strip().upper()
    if norm not in BANNED_EXACT_HEXES and wcag_contrast_ratio(norm, bg_hex) >= min_contrast:
        return norm

    L, C, H = hex_to_oklch(norm if norm not in ("#000000", "#FFFFFF") else "#C84B31")
    bg_lum = relative_luminance(bg_hex)
    # Darken on light surfaces; lighten on dark surfaces
    if bg_lum >= 0.42:
        lo, hi = 0.14, L
        best = oklch_to_hex(lo, C, H)
        for _ in range(20):
            mid = 0.5 * (lo + hi)
            cand = oklch_to_hex(mid, C, H)
            if wcag_contrast_ratio(cand, bg_hex) >= min_contrast:
                best = cand
                lo = mid
            else:
                hi = mid
        return best

    lo, hi = L, 0.94
    best = oklch_to_hex(hi, C, H)
    for _ in range(20):
        mid = 0.5 * (lo + hi)
        cand = oklch_to_hex(mid, C, H)
        if wcag_contrast_ratio(cand, bg_hex) >= min_contrast:
            best = cand
            hi = mid
        else:
            lo = mid
    return best


def is_banned_ai_slop_palette(surface_bg_hex: str, accent_hex: str) -> bool:
    """Detect banned AI SaaS dark-navy + neon-cyan palette neighborhood (``#11161F`` + ``#38BDF8``)."""
    bg_u = surface_bg_hex.strip().upper()
    ac_u = accent_hex.strip().upper()
    if bg_u in BANNED_EXACT_HEXES or ac_u in BANNED_EXACT_HEXES:
        return True
    L_bg, _, H_bg = hex_to_oklch(bg_u)
    L_ac, C_ac, H_ac = hex_to_oklch(ac_u)
    # Dark cool blue/navy background paired with bright neon cyan/sky-blue accent
    if L_bg < 0.30 and 220.0 <= H_bg <= 280.0 and 185.0 <= H_ac <= 240.0 and L_ac >= 0.62 and C_ac >= 0.08:
        return True
    return False


# ---------------------------------------------------------------------------
# Speaking Cadence (WPM / CPM) & Domain Signal Extraction
# ---------------------------------------------------------------------------
def _estimate_speaking_pace_cpm(
    cognitive_plan: CognitivePlan,
    footage_profile: FootageProfile,
    clean_clip: CleanClipBundle | None = None,
) -> float:
    """Estimate speaking pace in character-equivalents per minute (normal baseline ~210 CPM)."""
    dur_min = max(0.1, footage_profile.duration_sec / 60.0)
    if clean_clip is not None and clean_clip.captions:
        units = 0.0
        for c in clean_clip.captions:
            for ch in c.text:
                units += 1.0 if "\u4e00" <= ch <= "\u9fff" else 0.45
        return units / dur_min

    # Estimate from cue word_beats density when CleanClipBundle is not passed directly
    total_words = sum(len(c.word_beats) for c in cognitive_plan.cues)
    if total_words > 0:
        cue_dur_min = max(0.08, sum(max(1.0, c.end - c.start) for c in cognitive_plan.cues) / 60.0)
        return min(340.0, max(130.0, (total_words * 2.2) / cue_dur_min))
    return 210.0


def _extract_exemplar_dict(
    inspirations: Sequence[dict[str, Any] | ArtDirectionSpec] | None,
) -> dict[str, Any]:
    if not inspirations:
        return {}
    first = inspirations[0]
    if isinstance(first, ArtDirectionSpec):
        return first.model_dump()
    if isinstance(first, dict):
        # Unwrap nested recipe dict if ExemplarBank stores {"art_direction": {...}}
        if isinstance(first.get("art_direction"), dict):
            return dict(first["art_direction"])
        if isinstance(first.get("recipe"), dict):
            return dict(first["recipe"])
        return dict(first)
    return {}


EditorialVoice = Literal[
    "humanities_cartography",
    "humanist_monograph",
    "medical_schematic",
    "sports_poster",
    "dark_specimen",
    "data_journalism",
]


def _classify_domain_editorial_voice(
    cognitive_plan: CognitivePlan,
    footage_profile: FootageProfile,
    domain_hint: str = "",
) -> EditorialVoice:
    """Determine editorial publication register from ``(Content × Archetype × Footage)``."""
    cues = cognitive_plan.cues
    primary_arch: CognitiveArchetype = cues[0].archetype if cues else "benchmark_contrast"
    primary_stage = cues[0].stage_mode if cues else "split_stage"
    corpus = " ".join(
        [domain_hint, cognitive_plan.clip_summary]
        + [f"{c.headline} {c.thesis_delta_i}" for c in cues]
    )
    has_conceptual_psych_payload = any(
        c.structured_payload.get("diagram_kind") == "conceptual_polarity"
        or c.structured_payload.get("conceptual_mode")
        in ("dialectical_polarity", "psychological_loop", "life_stage_progression", "philosophical_cycle")
        for c in cues
    )

    if primary_arch == "spatial_cartography":
        return "humanities_cartography"
    if primary_arch in ("poetic_quote", "poetic_metaphor") or has_conceptual_psych_payload or (
        _PSYCH_PHILOSOPHY_RE.search(corpus)
        and not _FINANCE_DATA_RE.search(corpus)
        and not _MEDICAL_SCIENCE_RE.search(corpus)
        and not _SPORTS_ACTION_RE.search(corpus)
    ):
        return "humanist_monograph"
    if _SPORTS_ACTION_RE.search(corpus) or (
        footage_profile.color_temperature == "high_contrast_stage"
        and (primary_arch == "scale_shift" or primary_stage in ("in_frame_callout", "in_frame_kinetic"))
    ):
        return "sports_poster"
    if _MEDICAL_SCIENCE_RE.search(corpus) or (
        footage_profile.color_temperature == "cool_daylight"
        and primary_arch in ("mechanism_specimen", "structural_flow")
        and not _FINANCE_DATA_RE.search(corpus)
    ):
        return "medical_schematic"
    if _HUMANITIES_GEO_RE.search(corpus) and footage_profile.color_temperature == "warm_tungsten" and not _FINANCE_DATA_RE.search(corpus):
        return "humanities_cartography"
    if primary_arch == "mechanism_specimen":
        return "dark_specimen"
    return "data_journalism"


# ---------------------------------------------------------------------------
# Main Stage 3 Synthesizer
# ---------------------------------------------------------------------------
def run_stage3_art_director(
    cognitive_plan: CognitivePlan,
    footage_profile: FootageProfile,
    *,
    clean_clip: CleanClipBundle | None = None,
    brand_kit: dict[str, Any] | None = None,
    exemplar_inspirations: Sequence[dict[str, Any] | ArtDirectionSpec] | None = None,
    inspirations: Sequence[dict[str, Any] | ArtDirectionSpec] | None = None,
    domain_hint: str = "",
    style_family_override: StyleFamilyOverride = "auto",
    mode: AutoMotionUXMode = "adaptive_director",
    options: StudioAutoMotionOptions | None = None,
    force_synthesize: bool = False,
) -> ArtDirectionSpec | None:
    """Synthesize a bespoke per-clip ``ArtDirectionSpec`` in OKLCH space (or ``None`` when ``ΔI == 0``)."""
    eff_mode: AutoMotionUXMode = mode
    eff_override: StyleFamilyOverride = style_family_override
    eff_brand_kit = brand_kit
    if options is not None:
        if eff_mode == "adaptive_director" and options.mode != "adaptive_director":
            eff_mode = options.mode
        if eff_override == "auto" and options.style_family_override != "auto":
            eff_override = options.style_family_override
        if eff_brand_kit is None and options.brand_kit is not None:
            eff_brand_kit = options.brand_kit

    if eff_mode == "off" and not force_synthesize:
        return None

    needs_cold_strap = bool(clean_clip is not None and clean_clip.requires_context_strap)
    if not cognitive_plan.cues and not needs_cold_strap and not force_synthesize:
        return None

    L_foot, C_foot, H_foot = footage_profile.dominant_oklch
    temp = footage_profile.color_temperature
    exemplar = _extract_exemplar_dict(exemplar_inspirations if exemplar_inspirations is not None else inspirations)
    cues = cognitive_plan.cues
    primary_arch: CognitiveArchetype = cues[0].archetype if cues else "benchmark_contrast"

    # Apply explicit 1-Click Style Reroll family override when requested
    force_darkroom = False
    if eff_override == "archival_paper":
        voice: EditorialVoice = "humanities_cartography"
    elif eff_override == "darkroom_journalism":
        voice = "dark_specimen" if primary_arch == "mechanism_specimen" else "data_journalism"
        force_darkroom = True
    elif eff_override == "swiss_schematic":
        voice = "medical_schematic"
    elif eff_override == "poster_callout":
        voice = "sports_poster"
    else:
        voice = _classify_domain_editorial_voice(cognitive_plan, footage_profile, domain_hint=domain_hint)

    # Extract optional BrandKit anchor hue / accent (prefer primary_color in brand_shell_fusion)
    brand_accent_raw = ""
    if isinstance(eff_brand_kit, dict):
        if eff_mode == "brand_shell_fusion":
            brand_accent_raw = str(
                eff_brand_kit.get("primary_color")
                or eff_brand_kit.get("accent_hex")
                or eff_brand_kit.get("accent_color")
                or eff_brand_kit.get("brand_color")
                or ""
            ).strip()
        else:
            brand_accent_raw = str(
                eff_brand_kit.get("accent_hex")
                or eff_brand_kit.get("primary_color")
                or eff_brand_kit.get("accent_color")
                or eff_brand_kit.get("brand_color")
                or ""
            ).strip()
    brand_oklch: tuple[float, float, float] | None = None
    brand_norm_hex = ""
    if brand_accent_raw.startswith("#") and len(brand_accent_raw) in (4, 7):
        try:
            raw_h = brand_accent_raw[1:]
            if len(raw_h) == 3:
                raw_h = "".join(ch * 2 for ch in raw_h)
            brand_norm_hex = f"#{raw_h.upper()}"
            brand_oklch = hex_to_oklch(brand_norm_hex)
        except ValueError:
            brand_oklch = None
            brand_norm_hex = ""

    # In brand_shell_fusion without explicit style_family_override, pick surface polarity that lets
    # brand_kit["primary_color"] lock verbatim with >=4.55:1 WCAG contrast (and never cyan-on-dark slop)
    is_brand_fusion = eff_mode == "brand_shell_fusion" and brand_oklch is not None and bool(brand_norm_hex)
    if is_brand_fusion and eff_override == "auto" and brand_oklch is not None:
        brand_lum = relative_luminance(brand_norm_hex)
        # Mid-to-bright brand primaries (>= 0.21 relative luminance) contrast best on darkroom surfaces,
        # except neon cyan (185-240 deg) which flips to light Swiss alabaster to avoid AI SaaS slop!
        is_cyan_brand = 185.0 <= brand_oklch[2] <= 240.0 and brand_oklch[0] >= 0.60
        if is_cyan_brand:
            voice = "medical_schematic"
        elif brand_lum >= 0.21 and voice in ("humanities_cartography", "medical_schematic"):
            voice = "data_journalism"
            force_darkroom = True
        elif brand_lum < 0.16 and voice in ("data_journalism", "dark_specimen", "sports_poster") and primary_arch != "scale_shift":
            voice = "medical_schematic" if 170.0 <= brand_oklch[2] <= 290.0 else "humanities_cartography"

    # 1. Determine surface polarity & continuous OKLCH chroma tint (0.015 - 0.040)
    # Footage hue confidence grows smoothly with measured footage chroma
    foot_hue_weight = min(0.72, max(0.18, C_foot / 0.08))
    tint_chroma = max(0.016, min(0.036, 0.016 + 0.24 * C_foot))

    if voice == "humanities_cartography":
        is_light = True
        anchor_hue = 82.0  # Warm archival cotton parchment anchor
        surface_hue = _blend_hue_deg(anchor_hue, H_foot, foot_hue_weight * (0.8 if temp == "warm_tungsten" else 0.45))
        if brand_oklch is not None:
            surface_hue = _blend_hue_deg(surface_hue, brand_oklch[2], 0.25)
        L_bg = max(0.946, min(0.966, 0.948 + 0.018 * L_foot))
        c_bg = max(0.016, min(0.032, tint_chroma))
        surface_bg_hex = oklch_to_hex(L_bg, c_bg, surface_hue)
        surface_secondary_hex = oklch_to_hex(L_bg - 0.042, min(0.038, c_bg + 0.006), surface_hue)
        ocean_or_grid_hex = oklch_to_hex(0.902, 0.022, _blend_hue_deg(218.0, surface_hue, 0.14))
        ink_primary_hex = oklch_to_hex(0.225, 0.018, _blend_hue_deg(225.0, surface_hue, 0.35))
        ink_muted_hex = oklch_to_hex(0.415, 0.020, _blend_hue_deg(220.0, surface_hue, 0.35))
        base_accent = EDITORIAL_ACCENTS["vermilion"]
        texture_kind: TextureKind = "archival_cotton_paper"
        layout_grammar: LayoutGrammar = (
            "archival_cartography" if primary_arch == "spatial_cartography" else "unboxed_editorial_grid"
        )
        primary_font = "ACEdSerif"
        data_font = "ACDin"
        serif_font = "ACGeorgia"
        ds_prefix = "NYT / NatGeo Archival Cartography"

    elif voice == "humanist_monograph":
        # Contemplative psychological / philosophical / A24-十三邀 literary monograph:
        # Poetic archetypes default to intimate cinema charcoal (#151311..#1A1715 + 35mm_film_grain + Songti)
        # unless style_family_override explicitly selected archival_paper.
        is_poetic_cinema = primary_arch in ("poetic_quote", "poetic_metaphor")
        prefer_light_monograph = (
            not is_poetic_cinema
            and L_foot >= 0.40
            and temp != "high_contrast_stage"
            and not force_darkroom
        )
        if is_brand_fusion and brand_oklch is not None:
            b_lum = relative_luminance(brand_norm_hex)
            if b_lum >= 0.21:
                prefer_light_monograph = False
            elif b_lum < 0.16:
                prefer_light_monograph = True
        use_sage = 135.0 <= H_foot <= 255.0 and temp != "warm_tungsten"
        if prefer_light_monograph:
            is_light = True
            anchor_hue = 78.0  # Warm linen / literary monograph ivory (#F6F1E7 family)
            surface_hue = _blend_hue_deg(anchor_hue, H_foot, foot_hue_weight * 0.48)
            if brand_oklch is not None:
                surface_hue = _blend_hue_deg(surface_hue, brand_oklch[2], 0.22)
            L_bg = max(0.950, min(0.966, 0.948 + 0.020 * L_foot))
            c_bg = max(0.016, min(0.028, 0.015 + 0.18 * C_foot))
            surface_bg_hex = oklch_to_hex(L_bg, c_bg, surface_hue)
            surface_secondary_hex = oklch_to_hex(L_bg - 0.038, min(0.034, c_bg + 0.005), surface_hue)
            ocean_or_grid_hex = oklch_to_hex(L_bg - 0.095, 0.022, surface_hue)
            ink_primary_hex = oklch_to_hex(0.218, 0.018, _blend_hue_deg(58.0, surface_hue, 0.45))
            ink_muted_hex = oklch_to_hex(0.420, 0.020, _blend_hue_deg(62.0, surface_hue, 0.45))
            base_accent = EDITORIAL_ACCENTS["sage_deep"] if use_sage else EDITORIAL_ACCENTS["muted_terracotta"]
            texture_kind = "archival_cotton_paper"
            ds_prefix = "New Yorker / Aeon Warm Linen Monograph"
        else:
            is_light = False
            anchor_hue = 58.0  # Intimate cinema charcoal (#1A1715 family)
            surface_hue = _blend_hue_deg(
                anchor_hue,
                H_foot if not (210.0 <= H_foot <= 280.0) else 72.0,
                foot_hue_weight * 0.40,
            )
            L_bg = max(0.198, min(0.224, 0.196 + 0.052 * L_foot))
            c_bg = max(0.015, min(0.025, 0.015 + 0.15 * C_foot))
            surface_bg_hex = oklch_to_hex(L_bg, c_bg, surface_hue)
            surface_secondary_hex = oklch_to_hex(L_bg + 0.054, min(0.030, c_bg + 0.004), surface_hue)
            ocean_or_grid_hex = oklch_to_hex(L_bg + 0.138, 0.020, surface_hue)
            ink_primary_hex = oklch_to_hex(0.946, 0.016, _blend_hue_deg(80.0, surface_hue, 0.30))
            ink_muted_hex = oklch_to_hex(0.732, 0.019, _blend_hue_deg(76.0, surface_hue, 0.30))
            base_accent = EDITORIAL_ACCENTS["sage_soft"] if use_sage else EDITORIAL_ACCENTS["warm_terracotta"]
            texture_kind = "35mm_film_grain"
            ds_prefix = "Aeon / Cinema Charcoal Humanist Monograph"
        layout_grammar = (
            "live_rule_specimen" if primary_arch == "mechanism_specimen" else "unboxed_editorial_grid"
        )
        primary_font = "ACEdSerif"
        data_font = "ACMono"
        serif_font = "ACGeorgia"

    elif voice == "medical_schematic":
        is_light = True
        anchor_hue = 228.0  # Cool Swiss plaster / clinical blueprint anchor
        surface_hue = _blend_hue_deg(anchor_hue, H_foot, foot_hue_weight * 0.65)
        if brand_oklch is not None:
            surface_hue = _blend_hue_deg(surface_hue, brand_oklch[2], 0.25)
        L_bg = max(0.958, min(0.974, 0.960 + 0.014 * L_foot))
        c_bg = max(0.015, min(0.025, 0.015 + 0.14 * C_foot))
        surface_bg_hex = oklch_to_hex(L_bg, c_bg, surface_hue)
        surface_secondary_hex = oklch_to_hex(L_bg - 0.038, min(0.030, c_bg + 0.004), surface_hue)
        ocean_or_grid_hex = oklch_to_hex(0.875, 0.024, surface_hue)
        ink_primary_hex = oklch_to_hex(0.205, 0.022, surface_hue)
        ink_muted_hex = oklch_to_hex(0.410, 0.022, surface_hue)
        base_accent = EDITORIAL_ACCENTS["cobalt"] if (H_foot >= 195.0 or C_foot < 0.02) else EDITORIAL_ACCENTS["emerald"]
        texture_kind = "technical_cross_tick"
        layout_grammar = "unboxed_editorial_grid" if primary_arch != "mechanism_specimen" else "live_rule_specimen"
        primary_font = "ACNoto"
        data_font = "ACMono"
        serif_font = "ACGeorgia"
        ds_prefix = "Swiss Precision Clinical Schematic"

    elif voice == "sports_poster":
        is_light = False
        anchor_hue = 58.0  # High-tension arena obsidian-amber anchor
        surface_hue = _blend_hue_deg(anchor_hue, H_foot, foot_hue_weight * 0.55)
        L_bg = max(0.165, min(0.205, 0.172 + 0.030 * L_foot))
        c_bg = max(0.016, min(0.032, tint_chroma))
        surface_bg_hex = oklch_to_hex(L_bg, c_bg, surface_hue)
        surface_secondary_hex = oklch_to_hex(L_bg + 0.055, min(0.036, c_bg + 0.004), surface_hue)
        ocean_or_grid_hex = oklch_to_hex(L_bg + 0.145, 0.024, surface_hue)
        ink_primary_hex = oklch_to_hex(0.952, 0.016, 84.0)
        ink_muted_hex = oklch_to_hex(0.735, 0.022, 76.0)
        base_accent = EDITORIAL_ACCENTS["amber"]
        texture_kind = "35mm_film_grain"
        layout_grammar = "high_tension_poster_callout"
        primary_font = "ACNoto"
        data_font = "ACDin"
        serif_font = "ACGeorgia"
        ds_prefix = "High-Tension Arena Poster"

    else:
        # Dark Specimen or Architectural Data Journalism: adapt polarity to extreme bright warm daylight vs studio darkroom
        prefer_light_ft = (
            not force_darkroom
            and (
                (
                    voice == "data_journalism"
                    and temp == "warm_tungsten"
                    and L_foot >= 0.70
                    and not bool(exemplar.get("is_light_surface") is False)
                )
                or bool(exemplar.get("is_light_surface") is True and temp != "high_contrast_stage" and L_foot >= 0.58)
            )
        )

        if prefer_light_ft:
            is_light = True
            anchor_hue = 66.0  # Financial Times warm newsprint bisque
            surface_hue = _blend_hue_deg(anchor_hue, H_foot, foot_hue_weight * 0.6)
            L_bg = max(0.942, min(0.962, 0.944 + 0.018 * L_foot))
            c_bg = max(0.018, min(0.036, tint_chroma + 0.004))
            surface_bg_hex = oklch_to_hex(L_bg, c_bg, surface_hue)
            surface_secondary_hex = oklch_to_hex(L_bg - 0.044, min(0.038, c_bg + 0.005), surface_hue)
            ocean_or_grid_hex = oklch_to_hex(0.845, 0.025, surface_hue)
            ink_primary_hex = oklch_to_hex(0.215, 0.018, surface_hue)
            ink_muted_hex = oklch_to_hex(0.415, 0.020, surface_hue)
            base_accent = EDITORIAL_ACCENTS["vermilion"] if temp == "warm_tungsten" else EDITORIAL_ACCENTS["emerald"]
            texture_kind = "swiss_hairline_grid"
            layout_grammar = (
                "live_rule_specimen" if voice == "dark_specimen" else "architectural_data_journalism"
            )
            primary_font = "ACEdSerif"
            data_font = "ACDin"
            serif_font = "ACGeorgia"
            ds_prefix = "FT / Economist Newsprint Data Journalism"
        else:
            is_light = False
            # Avoid dark blue (#11161F)! Keep dark editorial surfaces in warm obsidian/graphite or neutral basalt
            if temp == "cool_daylight":
                anchor_hue = 205.0  # Deep mineral slate-basalt (paired with warm terracotta/amber or emerald, NEVER neon cyan!)
                c_bg = max(0.015, min(0.024, 0.015 + 0.12 * C_foot))
            else:
                anchor_hue = 64.0  # Warm darkroom charcoal (#171513 family)
                c_bg = max(0.016, min(0.032, tint_chroma))
            surface_hue = _blend_hue_deg(anchor_hue, H_foot if temp != "cool_daylight" else 200.0, foot_hue_weight * 0.45)
            L_bg = max(0.188, min(0.228, 0.192 + 0.042 * L_foot))
            surface_bg_hex = oklch_to_hex(L_bg, c_bg, surface_hue)
            surface_secondary_hex = oklch_to_hex(L_bg + 0.056, min(0.035, c_bg + 0.004), surface_hue)
            ocean_or_grid_hex = oklch_to_hex(L_bg + 0.145, 0.020, surface_hue)
            ink_primary_hex = oklch_to_hex(0.946, 0.016, _blend_hue_deg(82.0, surface_hue, 0.25))
            ink_muted_hex = oklch_to_hex(0.730, 0.019, _blend_hue_deg(78.0, surface_hue, 0.25))
            base_accent = (
                EDITORIAL_ACCENTS["terracotta"]
                if voice == "data_journalism" or temp in ("warm_tungsten", "neutral_studio")
                else EDITORIAL_ACCENTS["amber"]
            )
            texture_kind = (
                "35mm_film_grain"
                if (footage_profile.noise_and_texture == "film_soft" or temp == "warm_tungsten")
                else "swiss_hairline_grid"
            )
            layout_grammar = (
                "live_rule_specimen"
                if (voice == "dark_specimen" or primary_arch == "mechanism_specimen")
                else "architectural_data_journalism"
            )
            primary_font = "ACEdSerif"
            data_font = "ACDin"
            serif_font = "ACGeorgia"
            ds_prefix = (
                "Vox / Bloomberg Darkroom Live Specimen"
                if layout_grammar == "live_rule_specimen"
                else "Bloomberg / FT Darkroom Data Journalism"
            )

    # 1b. Brand-Shell Template Fusion: tint OKLCH surface toward brand identity & lock primary accent
    if is_brand_fusion and brand_oklch is not None:
        _, c_brand, h_brand = brand_oklch
        fused_hue = _blend_hue_deg(surface_hue, h_brand, 0.68)
        fused_c = max(0.018, min(0.036, 0.018 + 0.12 * c_brand))
        if is_light:
            L_fused = 0.968 if wcag_contrast_ratio(brand_norm_hex, surface_bg_hex) < 4.55 else L_bg
            surface_bg_hex = oklch_to_hex(L_fused, fused_c, fused_hue)
            surface_secondary_hex = oklch_to_hex(L_fused - 0.040, min(0.038, fused_c + 0.004), fused_hue)
            ocean_or_grid_hex = oklch_to_hex(0.885, 0.024, fused_hue)
            ink_primary_hex = oklch_to_hex(0.205, 0.020, fused_hue)
            ink_muted_hex = oklch_to_hex(0.410, 0.020, fused_hue)
        else:
            # Avoid dark-navy background if brand hue is cool blue
            safe_dark_hue = _blend_hue_deg(64.0, h_brand, 0.35) if 215.0 <= h_brand <= 275.0 else fused_hue
            L_fused = 0.175 if wcag_contrast_ratio(brand_norm_hex, surface_bg_hex) < 4.55 else L_bg
            surface_bg_hex = oklch_to_hex(L_fused, min(0.028, fused_c), safe_dark_hue)
            surface_secondary_hex = oklch_to_hex(L_fused + 0.055, min(0.032, fused_c + 0.004), safe_dark_hue)
            ocean_or_grid_hex = oklch_to_hex(L_fused + 0.145, 0.022, safe_dark_hue)
        ds_prefix = f"{ds_prefix} [Brand-Shell Fusion]"

    # 2. Honor BrandKit primary accent when non-slop, else use domain editorial accent
    chosen_accent = base_accent
    if brand_oklch is not None and brand_norm_hex:
        if is_brand_fusion:
            chosen_accent = brand_norm_hex
        elif not is_banned_ai_slop_palette(surface_bg_hex, brand_norm_hex):
            chosen_accent = brand_norm_hex

    # Enforce strict WCAG >= 4.55:1 (preserving exact brand_norm_hex verbatim whenever >= 4.55:1!)
    min_acc_contrast = 4.55 if is_brand_fusion else 4.65
    accent_hex = ensure_luminance_safe_hex(chosen_accent, surface_bg_hex, min_contrast=min_acc_contrast)
    ink_primary_hex = ensure_luminance_safe_hex(ink_primary_hex, surface_bg_hex, min_contrast=10.0)
    ink_muted_hex = ensure_luminance_safe_hex(ink_muted_hex, surface_bg_hex, min_contrast=5.1)
    ink_muted_hex = ensure_luminance_safe_hex(ink_muted_hex, surface_secondary_hex, min_contrast=4.65)

    # Final anti-slop constitutional guard: never allow dark-navy + neon-cyan
    if is_banned_ai_slop_palette(surface_bg_hex, accent_hex):
        surface_bg_hex = oklch_to_hex(0.198, 0.020, 65.0)
        surface_secondary_hex = oklch_to_hex(0.254, 0.022, 65.0)
        accent_hex = ensure_luminance_safe_hex(EDITORIAL_ACCENTS["terracotta"], surface_bg_hex, min_contrast=4.65)

    # 3. Speaking Cadence -> Motion Damping & Enter Timing
    cpm = _estimate_speaking_pace_cpm(cognitive_plan, footage_profile, clean_clip=clean_clip)
    if voice == "sports_poster" or cpm >= 265.0:
        enter_ms = max(165, min(200, int(round(215 - (cpm - 240.0) * 0.4))))
        motion_easing = "cubic-bezier(0.12, 0.96, 0.24, 1)"
    elif voice == "humanist_monograph":
        enter_ms = max(290, min(325, int(round(312 - (cpm - 175.0) * 0.30))))
        motion_easing = "cubic-bezier(0.22, 1, 0.36, 1)"
    elif voice == "humanities_cartography" or cpm <= 185.0:
        enter_ms = max(285, min(350, int(round(335 - (cpm - 150.0) * 0.5))))
        motion_easing = "cubic-bezier(0.22, 1, 0.36, 1)"
    else:
        enter_ms = max(215, min(270, int(round(255 - (cpm - 200.0) * 0.35))))
        motion_easing = "cubic-bezier(0.16, 1, 0.30, 1)"

    stage_seq = " -> ".join(c.stage_mode for c in cues) if cues else "portrait_only"
    design_system_name = f"{ds_prefix} · OKLCH({L_foot:.2f},{C_foot:.3f},{H_foot:.0f}deg)"
    mood_rationale = (
        f"Assimilated footage {temp} OKLCH({L_foot:.3f}, {C_foot:.3f}, {H_foot:.1f}deg) into "
        f"{'light archival/alabaster' if is_light else 'darkroom obsidian/charcoal'} surface {surface_bg_hex} "
        f"with single focal accent {accent_hex}, {layout_grammar} grammar ({stage_seq}), and {enter_ms}ms cadence-matched damping."
    )

    return ArtDirectionSpec(
        design_system_name=design_system_name,
        mood_rationale=mood_rationale,
        surface_bg_hex=surface_bg_hex,
        surface_secondary_hex=surface_secondary_hex,
        ink_primary_hex=ink_primary_hex,
        ink_muted_hex=ink_muted_hex,
        accent_hex=accent_hex,
        ocean_or_grid_hex=ocean_or_grid_hex,
        is_light_surface=is_light,
        texture_kind=texture_kind,
        primary_font_family=primary_font,
        data_font_family=data_font,
        serif_accent_family=serif_font,
        layout_grammar=layout_grammar,
        motion_easing=motion_easing,
        enter_ms=enter_ms,
    )
