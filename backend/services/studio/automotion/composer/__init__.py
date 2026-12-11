"""Modular Stage 4 Composer submodules for AutoMotion v8."""
from __future__ import annotations

from backend.services.studio.automotion.composer.geometry import (
    resolve_callout_rect_1080x1920,
    resolve_pip_reserved_rect_1080x1920,
)
from backend.services.studio.automotion.composer.renderer import (
    create_offline_renderer_context,
    is_offline_sandbox_url_allowed,
    launch_offline_chromium,
    render_html_frames_to_mov,
)
from backend.services.studio.automotion.composer.tokens import (
    CANVAS_H,
    CANVAS_W,
    CAPTION_SAFE_CEILING_Y,
    DEFAULT_PIP_BOTTOM_LEFT_RECT,
    DEFAULT_PIP_BOTTOM_RIGHT_RECT,
    FONTS_DIR,
    REPO_ROOT,
    SANDBOX_CSP,
    SDK_JS_DIR,
    SPLIT_RECT_1080X1920,
    SYS_SUPPLEMENTAL_FONTS,
    VO_CAPTION_SAFE_CEILING_Y,
    ensure_wcag_contrast,
    wcag_contrast_ratio,
)

__all__ = [
    "CANVAS_H",
    "CANVAS_W",
    "CAPTION_SAFE_CEILING_Y",
    "DEFAULT_PIP_BOTTOM_LEFT_RECT",
    "DEFAULT_PIP_BOTTOM_RIGHT_RECT",
    "FONTS_DIR",
    "REPO_ROOT",
    "SANDBOX_CSP",
    "SDK_JS_DIR",
    "SPLIT_RECT_1080X1920",
    "SYS_SUPPLEMENTAL_FONTS",
    "VO_CAPTION_SAFE_CEILING_Y",
    "create_offline_renderer_context",
    "ensure_wcag_contrast",
    "is_offline_sandbox_url_allowed",
    "launch_offline_chromium",
    "render_html_frames_to_mov",
    "resolve_callout_rect_1080x1920",
    "resolve_pip_reserved_rect_1080x1920",
    "wcag_contrast_ratio",
]
