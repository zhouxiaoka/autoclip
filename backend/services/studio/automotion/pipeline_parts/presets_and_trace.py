"""Style family fallbacks, domain inference, kwarg filtering, and upstream director trace helpers."""
from __future__ import annotations

import inspect
from typing import Any, Callable

from backend.services.studio.automotion.contracts import (
    ArtDirectionSpec,
    AutoMotionUXMode,
    CleanClipBundle,
    CognitivePlan,
    DirectorLiveStep,
    FootageProfile,
    StyleFamilyOverride,
)


def _pl():
    from backend.services.studio.automotion import pipeline as m
    return m


_STYLE_FAMILY_FALLBACK_SPECS: dict[str, dict[str, Any]] = {
    "archival_paper": {
        "design_system_name": "NYT Warm Archival Sheet",
        "surface_bg_hex": "#F3EFE6",
        "surface_secondary_hex": "#E8E2D5",
        "ink_primary_hex": "#1C1917",
        "ink_muted_hex": "#6B635B",
        "accent_hex": "#C84B31",
        "ocean_or_grid_hex": "#DCE7EB",
        "is_light_surface": True,
        "texture_kind": "archival_cotton_paper",
        "layout_grammar": "archival_cartography",
    },
    "darkroom_journalism": {
        "design_system_name": "Vox / Bloomberg Darkroom Journalism",
        "surface_bg_hex": "#171513",
        "surface_secondary_hex": "#231F1C",
        "ink_primary_hex": "#F4EFE6",
        "ink_muted_hex": "#A69D90",
        "accent_hex": "#E05A3A",
        "ocean_or_grid_hex": "#2D2824",
        "is_light_surface": False,
        "texture_kind": "35mm_film_grain",
        "layout_grammar": "architectural_data_journalism",
    },
    "swiss_schematic": {
        "design_system_name": "Swiss Alabaster Technical Schematic",
        "surface_bg_hex": "#F5F7F8",
        "surface_secondary_hex": "#E7ECF0",
        "ink_primary_hex": "#14181D",
        "ink_muted_hex": "#5C6672",
        "accent_hex": "#1D4ED8",
        "ocean_or_grid_hex": "#D6DFE8",
        "is_light_surface": True,
        "texture_kind": "technical_cross_tick",
        "layout_grammar": "unboxed_editorial_grid",
    },
    "poster_callout": {
        "design_system_name": "High-Tension Amber Editorial Poster",
        "surface_bg_hex": "#161412",
        "surface_secondary_hex": "#24201B",
        "ink_primary_hex": "#FAF6EE",
        "ink_muted_hex": "#B5ABA0",
        "accent_hex": "#D97706",
        "ocean_or_grid_hex": "#332C24",
        "is_light_surface": False,
        "texture_kind": "swiss_hairline_grid",
        "layout_grammar": "high_tension_poster_callout",
    },
}

_DOMAIN_KEYWORDS: dict[str, tuple[str, ...]] = {
    "humanities": (
        "历史", "人文", "哲学", "地理", "文学", "艺术", "求学", "城市", "迁徙", "古籍", "文明",
        "心理", "焦虑", "情绪", "潜意识", "内耗", "防御", "自我", "接纳", "执念",
        "history", "humanities", "geography", "literature", "philosophy", "city", "migration", "archive",
        "psychology", "psychological", "mental", "anxiety", "paradox", "emotion", "ego", "avoidance",
    ),
    "ai_tech": (
        "大模型", "人工智能", "算法", "算力", "推理", "基准", "神经网络", "芯片", "模型", "代码",
        "ai", "llm", "benchmark", "arc-agi", "neural", "compute", "algorithm", "reasoning", "gpu",
    ),
    "finance_business": (
        "经济", "金融", "财报", "利率", "国债", "通胀", "营收", "市场", "商业", "估值", "赤字",
        "finance", "economy", "market", "yield", "revenue", "inflation", "macro", "business", "fiscal",
    ),
    "medical_engineering": (
        "医学", "解剖", "临床", "关节", "生理", "细胞", "工程", "力学", "诊断", "结构", "实验",
        "medical", "anatomy", "clinical", "biomechanics", "engineering", "cell", "diagnostic", "physics",
    ),
    "sports_culture": (
        "体育", "纪录", "爆发", "比赛", "冲刺", "夺冠", "街头", "极限", "速度", "赛季", "竞技",
        "sports", "athletic", "sprint", "record", "championship", "velocity", "stadium", "workout",
    ),
}


def _call_with_supported_kwargs(fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    """Invoke `fn(*args, **filtered_kwargs)` safely across evolving peer or mock signatures."""
    try:
        sig = inspect.signature(fn)
    except (TypeError, ValueError):
        return fn(*args, **kwargs)
    params = sig.parameters
    if any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()):
        return fn(*args, **kwargs)
    accepted = {k: v for k, v in kwargs.items() if k in params}
    return fn(*args, **accepted)


def _apply_style_or_brand_post_overrides(
    spec: ArtDirectionSpec | None,
    *,
    style_family_override: StyleFamilyOverride = "auto",
    ux_mode: AutoMotionUXMode = "adaptive_director",
    brand_kit: dict[str, Any] | None = None,
    stage3_accepted_style_kwarg: bool = False,
    stage3_accepted_mode_kwarg: bool = False,
) -> ArtDirectionSpec | None:
    """Ensure style-family rerolls and brand_shell_fusion apply deterministically even on custom stage3 mocks."""
    pl = _pl()
    if spec is None:
        return None
    updated = spec
    if (
        style_family_override != "auto"
        and not stage3_accepted_style_kwarg
        and style_family_override in pl._STYLE_FAMILY_FALLBACK_SPECS
    ):
        preset = pl._STYLE_FAMILY_FALLBACK_SPECS[style_family_override]
        updated = updated.model_copy(
            update={
                **preset,
                "mood_rationale": f"Style family override `{style_family_override}` applied over footage profile.",
            }
        )

    if ux_mode == "brand_shell_fusion" and brand_kit:
        raw_primary = str(
            brand_kit.get("primary_color")
            or brand_kit.get("accent_color")
            or ""
        ).strip()
        if raw_primary.startswith("#") and not stage3_accepted_mode_kwarg:
            safe_acc = pl.ensure_luminance_safe_hex(raw_primary, updated.surface_bg_hex, min_contrast=4.55)
            updated = updated.model_copy(
                update={
                    "accent_hex": safe_acc,
                    "design_system_name": f"{updated.design_system_name} · Brand Shell Fusion",
                }
            )
    return updated


def infer_domain_from_text(text: str) -> str:
    """Deterministically infer editorial domain tag from transcript summary or headline."""
    pl = _pl()
    lowered = (text or "").lower()
    if not lowered.strip():
        return "general"
    best_domain = "general"
    best_hits = 0
    for dom, keywords in pl._DOMAIN_KEYWORDS.items():
        hits = sum(1 for kw in keywords if kw in lowered)
        if hits > best_hits:
            best_hits = hits
            best_domain = dom
    return best_domain


def build_upstream_trace(
    clean_clip: CleanClipBundle,
    footage_profile: FootageProfile,
    cognitive_plan: CognitivePlan,
    *,
    ux_mode: AutoMotionUXMode = "adaptive_director",
    disabled_count: int = 0,
    edited_count: int = 0,
) -> list[DirectorLiveStep]:
    strap_note = (
        f"cold-open strap='{clean_clip.context_strap_text}'"
        if clean_clip.requires_context_strap
        else "self-contained opening"
    )
    closure_act = str(getattr(clean_clip, "closure_action", "intact") or "intact")
    settle_sec = float(getattr(clean_clip, "post_speech_settle_sec", 0.0) or 0.0)
    closure_note = f"closure={closure_act} (+{settle_sec:.2f}s settle)" if settle_sec > 0 else f"closure={closure_act}"
    s0 = DirectorLiveStep(
        stage="stage0_integrity",
        headline=f"Acoustic trim ({clean_clip.head_trim_sec:.2f}s / {clean_clip.tail_trim_sec:.2f}s) · {len(clean_clip.captions)} short captions",
        detail=f"lang={clean_clip.language}, glossary={len(clean_clip.glossary)} terms, {strap_note}, {closure_note}",
    )
    L_val, C_val, H_val = footage_profile.dominant_oklch
    wide_cnt = len(getattr(footage_profile, "wide_graphic_zones", None) or [])
    shot_cnt = len(getattr(footage_profile, "framing_crop_track", None) or [])
    s1 = DirectorLiveStep(
        stage="stage1_profiler",
        headline=f"OKLCH({L_val:.2f}, {C_val:.3f}, {H_val:.0f}deg) · {footage_profile.color_temperature}",
        detail=(
            f"aspect={footage_profile.aspect_source}, framing_shots={shot_cnt}, "
            f"face_samples={len(footage_profile.face_tracks)}, wide_16x9_zones={wide_cnt}"
        ),
    )
    if ux_mode == "off":
        s2 = DirectorLiveStep(
            stage="stage2_cognitive",
            headline="AutoMotion off · pure reframed speaker delivery",
            detail="User selected mode='off'; preserving wide 16:9 graphic zones and continuous short captions.",
        )
    elif not cognitive_plan.cues:
        s2 = DirectorLiveStep(
            stage="stage2_cognitive",
            headline="Delta-I == 0 · Zero-card editorial restraint",
            detail=cognitive_plan.clip_summary[:160],
        )
    else:
        archs = ", ".join(dict.fromkeys(c.archetype for c in cognitive_plan.cues))
        choreo_tokens = [
            f"{c.stage_mode}({getattr(c, 'pip_corner', 'bottom_right')})"
            if c.stage_mode == "canvas_corner_pip"
            else c.stage_mode
            for c in cognitive_plan.cues
        ]
        choreo_seq = " -> ".join(choreo_tokens)
        non_strap = [c.stage_mode for c in cognitive_plan.cues if c.stage_mode != "editorial_strap"]
        if len(non_strap) >= 2 and all(a != b for a, b in zip(non_strap, non_strap[1:])):
            montage_rationale = "anti-monotony UP-creator montage"
        elif "full_canvas_vo" in non_strap:
            montage_rationale = "100% full-canvas voiceover narration takeover"
        elif "canvas_corner_pip" in non_strap:
            montage_rationale = "full vertical canvas + corner speaker anchor"
        elif "in_frame_kinetic" in non_strap:
            montage_rationale = "frameless negative-space kinetic typography"
        else:
            montage_rationale = "bespoke stage choreography"
        ux_notes = []
        if disabled_count:
            ux_notes.append(f"{disabled_count} toggled off")
        if edited_count:
            ux_notes.append(f"{edited_count} inline-edited")
        suffix = f" ({', '.join(ux_notes)})" if ux_notes else ""
        s2 = DirectorLiveStep(
            stage="stage2_cognitive",
            headline=f"{len(cognitive_plan.cues)} high-value Delta-I moments ({archs}){suffix}",
            detail=f"Choreography: {choreo_seq} ({montage_rationale}) | {cognitive_plan.clip_summary[:100]}",
        )
    return [s0, s1, s2]
