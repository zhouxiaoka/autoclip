"""AutoMotion v11.1 — HTML/CSS + GSAP Style Kit Engine & Per-Shot Face Auto-Flip.

Strict portable-Python contract: zero top-level numpy, PIL, cv2, or playwright imports.
"""
from __future__ import annotations

from backend.services.studio.automotion.v11.engine import (
    AutoMotionV11Engine,
    AutoMotionV11RunResult,
    parse_bilingual_srt_cues,
    plan_v11_beats_from_cues,
    select_style_kit,
)
from backend.services.studio.automotion.v11.face_layout import (
    OverlayPlacement,
    PipScreencastProfile,
    ShotFaceZone,
    VerticalSplitLayout,
    build_pip_split_filter_complex,
    build_placement_timeline,
    classify_pip_screencast_samples,
    compute_vertical_split_layout,
    detect_pip_screencast_layout,
    detect_shot_face_zones,
    resolve_overlay_placement,
)
from backend.services.studio.automotion.v11.html_overlay import (
    MIN_DWELL_FLOOR_SEC,
    HtmlOverlayScene,
    OverlayBeat,
    SubtitleCue,
    compute_min_dwell_sec,
    enforce_beat_dwell_guardrails,
    render_html_to_alpha_mov,
    render_overlay_html,
    render_taste_canvas_html,
    resolve_burned_caption_guard,
)
from backend.services.studio.automotion.v11.style_kits import (
    ALL_BUILTIN_STYLE_KITS,
    CINEMA_MINIMAL_SERIF,
    DOCUMENTARY_CARTOGRAPHIC,
    EDITORIAL_VOX_LIGHT,
    GLOBAL_STYLE_KIT_REGISTRY,
    KINETIC_CREATOR_BOLD,
    STUDIO_DARK_GLASS,
    StyleKit,
    StyleKitRegistry,
)

__all__ = [
    "ALL_BUILTIN_STYLE_KITS",
    "AutoMotionV11Engine",
    "AutoMotionV11RunResult",
    "CINEMA_MINIMAL_SERIF",
    "DOCUMENTARY_CARTOGRAPHIC",
    "EDITORIAL_VOX_LIGHT",
    "GLOBAL_STYLE_KIT_REGISTRY",
    "KINETIC_CREATOR_BOLD",
    "STUDIO_DARK_GLASS",
    "MIN_DWELL_FLOOR_SEC",
    "HtmlOverlayScene",
    "OverlayBeat",
    "OverlayPlacement",
    "PipScreencastProfile",
    "ShotFaceZone",
    "StyleKit",
    "StyleKitRegistry",
    "SubtitleCue",
    "VerticalSplitLayout",
    "build_pip_split_filter_complex",
    "build_placement_timeline",
    "classify_pip_screencast_samples",
    "compute_min_dwell_sec",
    "compute_vertical_split_layout",
    "detect_pip_screencast_layout",
    "detect_shot_face_zones",
    "enforce_beat_dwell_guardrails",
    "parse_bilingual_srt_cues",
    "plan_v11_beats_from_cues",
    "render_html_to_alpha_mov",
    "render_overlay_html",
    "render_taste_canvas_html",
    "resolve_burned_caption_guard",
    "resolve_overlay_placement",
    "select_style_kit",
]
