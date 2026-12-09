"""Stage 4 Capability-Augmented Code-as-IR Composer & Hardened Offline Chromium Renderer.

Lightweight public entrypoint orchestrating `backend.services.studio.automotion.composer.*`
submodules while preserving full backwards-compatible symbol exports.
"""
from __future__ import annotations

import inspect
import json
import logging
import re
import shutil
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

from backend.services.studio.automotion.composer.geometry import (
    _active_burned_sub_precrop_frac,
    _fallback_cartography_svg,
    _map_face_sample_box_1080x1920_xyxy,
    _normalize_svg_open_tag,
    _normalized_beat_times,
    _project_cartography_via_sdk,
    _score_rect_vs_face_boxes,
    _window_face_boxes_1080x1920_xyxy,
    resolve_callout_rect_1080x1920,
    resolve_pip_reserved_rect_1080x1920,
)
from backend.services.studio.automotion.composer.html_shell import _build_html_document
from backend.services.studio.automotion.composer.renderer import (
    _RENDER_WORKER,
    _DedicatedRenderWorker,
    _allowed_file_uris,
    create_offline_renderer_context,
    is_offline_sandbox_url_allowed,
    launch_offline_chromium,
    render_html_frames_to_mov,
)
from backend.services.studio.automotion.composer.templates_kinetic import (
    _compose_in_frame_kinetic_ir,
    _compose_poetic_metaphor_vo_ir,
    _compose_poetic_quote_kinetic_ir,
    _resolve_poetic_quote_rect_and_lines,
)
from backend.services.studio.automotion.composer.templates_split import (
    _compose_benchmark_contrast_split,
    _compose_mechanism_specimen_split,
    _compose_scale_shift_split,
    _compose_spatial_cartography_split,
    _compose_strap_or_callout_ir,
    _compose_structural_flow_split,
    _extract_cartography_points,
)
from backend.services.studio.automotion.composer.templates_vertical import (
    _build_vertical_stage_viz,
    _compose_full_or_corner_vertical_ir,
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
    _CJK_RE,
    _EMOJI_RE,
    _FAKE_DECORATION_RE,
    _OFFLINE_GAZETTEER,
    _cjk_ratio,
    _clamp_non_pure_extremes,
    _clean_poetic_line,
    _default_art_direction,
    _derive_art_tokens,
    _ensure_language_headline,
    _esc,
    _extract_poetic_metaphor_quote,
    _extract_poetic_quote_lines,
    _fallback_texture_data_uri,
    _first_bundled_noto_font,
    _is_banned_ai_slop_pair,
    _load_sdk_js_bundle,
    _mix_hex,
    _parse_hex_rgb,
    _rel_luminance,
    _resolve_font_css_and_allowlist,
    _resolve_hatch_pattern_svg,
    _resolve_localized_thesis,
    _resolve_texture_data_uri,
    _rgb_to_hex,
    _sanitize_copy,
    ensure_wcag_contrast,
    wcag_contrast_ratio,
)
from backend.services.studio.automotion.contracts import (
    ArtDirectionSpec,
    CapabilityTier,
    CleanClipBundle,
    CognitiveCue,
    DiagnosticPatchSpec,
    FootageProfile,
    PipCorner,
    RenderedCueArtifact,
    StageMode,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Flagship LLM Code-as-IR Composer & Deterministic Surgical Patch Repairer
# ---------------------------------------------------------------------------
_CONSTITUTION_BANNED_SUBSTRINGS = (
    "<feturbulence",
    "math.random",
    "date.now",
    "performance.now",
    "http://",
    "https://",
    "@import",
    ".pip-zone",
    "#38bdf8",
    "#11161f",
)


def _extract_html_from_llm(raw_text: str) -> str:
    txt = str(raw_text or "").strip()
    if txt.startswith("```"):
        txt = re.sub(r"^```(?:html)?\s*", "", txt, flags=re.IGNORECASE)
        txt = re.sub(r"\s*```$", "", txt)
    idx = txt.lower().find("<!doctype html")
    if idx < 0:
        idx = txt.lower().find("<html")
    return txt[idx:].strip() if idx >= 0 else txt


def _validate_flagship_llm_html(candidate: str, is_zh: bool) -> bool:
    if not candidate or "<html" not in candidate.lower() or "__AC_SEEK__" not in candidate:
        return False
    low = candidate.lower()
    if any(b in low for b in _CONSTITUTION_BANNED_SUBSTRINGS):
        return False
    if _EMOJI_RE.search(candidate) or _FAKE_DECORATION_RE.search(candidate):
        return False
    if is_zh and not _CJK_RE.search(candidate):
        return False
    return True


def apply_diagnostic_patch(
    previous_html: str,
    diagnostic_patch: DiagnosticPatchSpec,
    *,
    cue: CognitiveCue | None = None,
    art_direction: ArtDirectionSpec | None = None,
    footage_profile: FootageProfile | None = None,
    language: str = "zh",
    llm_call: Callable[[str, str], str] | None = None,
) -> str:
    """Apply surgical repair directives from DiagnosticPatchSpec to Code-as-IR HTML."""
    tokens = _derive_art_tokens(art_direction, footage_profile)
    is_zh = str(language or "zh").lower().startswith("zh")

    if llm_call is not None:
        violations_json = json.dumps(
            [v.model_dump() for v in (diagnostic_patch.hard_violations or [])],
            ensure_ascii=False,
        )
        sys_prompt = (
            "You are AutoMotion v8's Surgical Code-as-IR Patch Repairer. "
            "Apply ONLY the minimal CSS/SVG/DOM fixes specified in DiagnosticPatchSpec. "
            "Preserve window.__AC_SEEK__(t), zero external URLs, zero Unicode Emojis, "
            "zero <feTurbulence>, zero fake FIG.01/CLIPPING labels, and keep every ArtDirectionSpec color token. "
            "Return ONLY the complete repaired HTML document."
        )
        usr_prompt = (
            f"Surgical directive: {diagnostic_patch.surgical_directive}\n"
            f"Violations: {violations_json}\n"
            f"Target ArtDirectionSpec surface={tokens['bg']} ink={tokens['ink']} accent={tokens['accent']}\n\n"
            f"Previous HTML:\n{previous_html}"
        )
        try:
            repaired_llm = _extract_html_from_llm(llm_call(sys_prompt, usr_prompt))
            if _validate_flagship_llm_html(repaired_llm, is_zh):
                return repaired_llm
        except Exception as exc:  # noqa: BLE001
            logger.warning("LLM surgical repair failed, running deterministic patcher: %s", exc)

    patched = str(previous_html or "")
    # 1. Constitutional Tier-1 surgical sanitizers
    patched = _EMOJI_RE.sub("", patched)
    patched = _FAKE_DECORATION_RE.sub("", patched)
    patched = re.sub(r"<feTurbulence\b[^>]*>(?:.*?</feTurbulence>)?", "", patched, flags=re.IGNORECASE | re.DOTALL)
    patched = re.sub(r"<feTurbulence\b[^>]*/?>", "", patched, flags=re.IGNORECASE)
    patched = re.sub(r"@import\s+[^;]+;", "", patched, flags=re.IGNORECASE)
    patched = re.sub(r"https?://[^\s\"')>]+", "about:blank", patched, flags=re.IGNORECASE)
    patched = re.sub(r"Math\.random\s*\(\s*\)", "0.42", patched)
    patched = re.sub(r"(?:Date|performance)\.now\s*\(\s*\)", "0", patched)
    patched = re.sub(r"#11161f", tokens["bg"], patched, flags=re.IGNORECASE)
    patched = re.sub(r"#08101d", tokens["bg"], patched, flags=re.IGNORECASE)
    patched = re.sub(r"#38bdf8", tokens["accent"], patched, flags=re.IGNORECASE)
    patched = re.sub(r'class="([^"]*)\bpip-zone\b([^"]*)"', r'class="\1\2"', patched)

    # 2. Tier-2 & Tier-3 selector-targeted CSS/SVG patches
    injected_css_rules: list[str] = []
    directive_low = (diagnostic_patch.surgical_directive or "").lower()
    if "color" in directive_low or "temperature" in directive_low or "warm" in directive_low or "cool" in directive_low or "harmony" in directive_low:
        patched = re.sub(
            r"(background(?:-color)?\s*:\s*)#[0-9a-fA-F]{3,6}",
            lambda m: f"{m.group(1)}{tokens['bg']}",
            patched,
        )
        injected_css_rules.append(
            f":root {{ --ac-bg: {tokens['bg']} !important; --ac-ink: {tokens['ink']} !important; "
            f"--ac-muted: {tokens['muted']} !important; --ac-accent: {tokens['accent']} !important; "
            f"--ac-accent-text: {tokens['accent_text']} !important; }}"
        )
        injected_css_rules.append(
            f".ac-split-sheet, .ac-placard, .ac-full-vo-sheet, .ac-corner-pip-sheet {{ background-color: {tokens['bg']} !important; color: {tokens['ink']} !important; }}"
        )

    for v in diagnostic_patch.hard_violations or []:
        code_low = (v.code or "").lower()
        sel = (v.selector or "").strip()
        metrics = v.metrics or {}
        if "contrast" in code_low:
            target_sel = sel or "body *"
            injected_css_rules.append(f"{target_sel} {{ color: {tokens['ink']} !important; fill: {tokens['ink']} !important; opacity: 1 !important; }}")
        if "pip" in code_low and cue is not None:
            r_corner, r_pip = resolve_pip_reserved_rect_1080x1920(
                cue.stage_mode, cue.pip_corner, cue.pip_reserved_rect_1080x1920
            )
            if r_pip is not None:
                px, py, pw, _ = r_pip
                up_h = max(600, py - 112)
                if r_corner == "bottom_left":
                    ll = max(348, px + pw + 40)
                    lw = max(300, 1024 - ll)
                else:
                    ll = 56
                    lw = max(300, px - 40 - 56)
                injected_css_rules.append(f".ac-pip-upper {{ max-height: {up_h}px !important; overflow: hidden !important; }}")
                injected_css_rules.append(
                    f".ac-pip-lower, #ac-pip-lower {{ left: {ll}px !important; width: {lw}px !important; "
                    f"max-height: {max(160, min(300, 1348 - py))}px !important; overflow: hidden !important; }}"
                )
        if "clip" in code_low or "overflow" in code_low or "bound" in code_low:
            dx = float(metrics.get("dx", metrics.get("overflow_right", 0.0)) or 0.0)
            dy = float(metrics.get("dy", metrics.get("overflow_bottom", 0.0)) or 0.0)
            if sel:
                shift_x = -abs(dx) - 8.0 if dx > 0 else (abs(dx) + 8.0 if dx < 0 else 0.0)
                shift_y = -abs(dy) - 8.0 if dy > 0 else (abs(dy) + 8.0 if dy < 0 else 0.0)
                injected_css_rules.append(
                    f"{sel} {{ max-width: 100% !important; overflow: hidden !important; text-overflow: ellipsis !important; "
                    f"transform: translate({shift_x:.1f}px, {shift_y:.1f}px) !important; }}"
                )
        if "halo" in code_low or "overlap" in code_low:
            target_sel = sel or "svg text"
            injected_css_rules.append(
                f"{target_sel} {{ paint-order: stroke fill !important; stroke: {tokens['bg']} !important; stroke-width: 7px !important; }}"
            )
        if "face" in code_low or "caption" in code_low or "subtitle" in code_low or "iou" in code_low:
            if cue is not None:
                if cue.stage_mode in ("full_canvas_vo", "canvas_corner_pip"):
                    injected_css_rules.append(".ac-vo-stage { height: 1244px !important; overflow: hidden !important; }")
                    injected_css_rules.append(".ac-pip-lower, #ac-pip-lower { max-height: 296px !important; overflow: hidden !important; }")
                else:
                    prefer_top_metric = metrics.get("prefer_top_y")
                    patch_dock = (
                        "top"
                        if (
                            "caption" in code_low
                            or "subtitle" in code_low
                            or (prefer_top_metric is not None and float(prefer_top_metric) < 400.0)
                        )
                        else "auto"
                    )
                    card_h_patch = (
                        148
                        if cue.stage_mode == "editorial_strap"
                        else (164 if cue.archetype in ("poetic_quote", "poetic_metaphor") else 220)
                    )
                    safe_rect = resolve_callout_rect_1080x1920(
                        stage_mode=cue.stage_mode,
                        dock_pref=patch_dock,
                        card_height=card_h_patch,
                        footage_profile=footage_profile,
                        start=cue.start,
                        end=cue.end,
                    )
                    injected_css_rules.append(
                        f".ac-placard, #ac-placard, .ac-kinetic-lockup, #ac-kinetic {{ left: {safe_rect[0]}px !important; top: {safe_rect[1]}px !important; "
                        f"width: {safe_rect[2]}px !important; height: {safe_rect[3]}px !important; }}"
                    )
        if "font" in code_low or "size" in code_low:
            if sel:
                is_full_headline = cue is not None and cue.stage_mode in ("full_canvas_vo", "canvas_corner_pip")
                min_px = (48 if is_full_headline else 44) if "headline" in sel else 19
                injected_css_rules.append(f"{sel} {{ font-size: {min_px}px !important; }}")
        if "language" in code_low or "cjk" in code_low:
            if is_zh and cue is not None:
                zh_h = _ensure_language_headline(cue.headline, cue, True)
                patched = re.sub(
                    r'(<h1[^>]*class="[^"]*ac-headline[^"]*"[^>]*>).*?(</h1>)',
                    lambda m: f"{m.group(1)}{_esc(zh_h, 34)}{m.group(2)}",
                    patched,
                    flags=re.DOTALL,
                )

    if injected_css_rules and "</style>" in patched:
        patch_block = "\n/* Surgical DiagnosticPatchSpec Override */\n" + "\n".join(injected_css_rules) + "\n"
        patched = patched.replace("</style>", patch_block + "</style>", 1)

    return patched


# ---------------------------------------------------------------------------
# Studio Inline Headline Overrides & Transparent RGBA NLE Track Export
# ---------------------------------------------------------------------------
def resolve_cue_headline_overrides_map(
    cue_headline_overrides: dict[str, str] | None = None,
    options: Any | None = None,
) -> dict[str, str]:
    """Merge explicit cue_headline_overrides with StudioAutoMotionOptions.cue_headline_overrides."""
    merged: dict[str, str] = {}
    opt_map = getattr(options, "cue_headline_overrides", None) if options is not None else None
    if isinstance(opt_map, dict):
        for k, v in opt_map.items():
            if isinstance(k, str) and isinstance(v, str) and v.strip():
                merged[k] = v.strip()
    if isinstance(cue_headline_overrides, dict):
        for k, v in cue_headline_overrides.items():
            if isinstance(k, str) and isinstance(v, str) and v.strip():
                merged[k] = v.strip()
    return merged


def apply_cue_headline_override(
    cue: CognitiveCue,
    cue_headline_overrides: dict[str, str] | None = None,
    options: Any | None = None,
) -> CognitiveCue:
    """Return a copy of CognitiveCue with Studio inline headline override applied if present."""
    overrides = resolve_cue_headline_overrides_map(cue_headline_overrides, options)
    if cue.cue_id not in overrides:
        return cue
    override_txt = _sanitize_copy(overrides[cue.cue_id], max_chars=48)
    if not override_txt:
        return cue
    updated_payload = dict(cue.structured_payload or {})
    updated_payload["_user_headline_override"] = True
    return cue.model_copy(update={"headline": override_txt, "structured_payload": updated_payload})


def persist_transparent_cue_tracks(
    artifacts: list[RenderedCueArtifact],
    destination_dir: Path | str,
) -> list[str]:
    """Persist approved cues' 32-bit RGBA transparent .mov tracks for Jianying / CapCut / NLE import."""
    dest_root = Path(destination_dir).expanduser().resolve()
    dest_root.mkdir(parents=True, exist_ok=True)
    persisted_paths: list[str] = []

    for idx, art in enumerate(artifacts or [], start=1):
        src_mov = Path(art.frames_dir_or_mov) if art.frames_dir_or_mov else None
        if src_mov is None or not src_mov.is_file():
            continue
        safe_id = re.sub(r"[^A-Za-z0-9_\-]", "_", str(art.cue_id or f"cue_{idx:02d}"))
        start_ms = max(0, round(float(art.start) * 1000.0))
        end_ms = max(start_ms, round(float(art.end) * 1000.0))
        target_mov = (dest_root / f"{idx:02d}_{safe_id}_{start_ms}ms_{end_ms}ms_rgba.mov").resolve()
        if src_mov.resolve() != target_mov:
            shutil.copy2(src_mov, target_mov)
        art.frames_dir_or_mov = str(target_mov)
        persisted_paths.append(str(target_mov))

    return persisted_paths


export_transparent_nle_tracks = persist_transparent_cue_tracks


# ---------------------------------------------------------------------------
# Public Entry Point 1: compose_cue_html
# ---------------------------------------------------------------------------
def compose_cue_html(
    cue: CognitiveCue,
    art_direction: ArtDirectionSpec | None = None,
    capability_tier: CapabilityTier = "flagship",
    *,
    footage_profile: FootageProfile | None = None,
    clean_clip: CleanClipBundle | None = None,
    language: str | None = None,
    diagnostic_patch: DiagnosticPatchSpec | None = None,
    previous_html: str | None = None,
    exemplar_inspirations: list[dict[str, Any]] | None = None,
    cue_headline_overrides: dict[str, str] | None = None,
    options: Any | None = None,
    llm_call: Callable[[str, str], str] | None = None,
) -> str:
    """Compose self-contained deterministic Code-as-IR HTML for a CognitiveCue."""
    cue = apply_cue_headline_override(cue, cue_headline_overrides=cue_headline_overrides, options=options)
    if options is not None and capability_tier == "flagship" and getattr(options, "capability_tier", None):
        capability_tier = options.capability_tier
    resolved_lang = language or (getattr(clean_clip, "language", None) if clean_clip else None) or "zh"
    is_zh = str(resolved_lang).lower().startswith("zh") or bool(_CJK_RE.search(cue.headline + cue.thesis_delta_i))
    tokens = _derive_art_tokens(art_direction, footage_profile)
    texture_uri = _resolve_texture_data_uri(tokens)
    font_css, _ = _resolve_font_css_and_allowlist()
    sdk_js = _load_sdk_js_bundle()

    # Surgical inner-loop patch path
    if diagnostic_patch is not None and previous_html:
        return apply_diagnostic_patch(
            previous_html,
            diagnostic_patch,
            cue=cue,
            art_direction=art_direction,
            footage_profile=footage_profile,
            language="zh" if is_zh else "en",
            llm_call=llm_call if capability_tier == "flagship" else None,
        )

    # Local Safe tier enforces minimal high-contrast unboxed strap / in_frame_callout only
    effective_mode: StageMode = cue.stage_mode
    if capability_tier == "local_safe" and effective_mode in ("split_stage", "full_canvas_vo", "canvas_corner_pip"):
        effective_mode = "in_frame_callout"

    # A24 /《十三邀》Non-PPT Literary Cinema Routing (`poetic_quote` & `poetic_metaphor`)
    if cue.archetype == "poetic_quote":
        if effective_mode in ("full_canvas_vo", "canvas_corner_pip") and capability_tier != "local_safe":
            return _compose_poetic_metaphor_vo_ir(
                cue,
                tokens,
                stage_mode=effective_mode,
                is_zh=is_zh,
                font_css=font_css,
                sdk_js=sdk_js,
            )
        rect, epigraph_lines = _resolve_poetic_quote_rect_and_lines(cue, is_zh, footage_profile)
        return _compose_poetic_quote_kinetic_ir(
            cue,
            tokens,
            rect_1080x1920=rect,
            is_zh=is_zh,
            font_css=font_css,
            sdk_js=sdk_js,
            resolved_lines=epigraph_lines,
        )

    if cue.archetype == "poetic_metaphor":
        if capability_tier == "local_safe" or effective_mode in ("in_frame_kinetic", "in_frame_callout", "editorial_strap"):
            rect, epigraph_lines = _resolve_poetic_quote_rect_and_lines(cue, is_zh, footage_profile)
            return _compose_poetic_quote_kinetic_ir(
                cue,
                tokens,
                rect_1080x1920=rect,
                is_zh=is_zh,
                font_css=font_css,
                sdk_js=sdk_js,
                resolved_lines=epigraph_lines,
            )
        return _compose_poetic_metaphor_vo_ir(
            cue,
            tokens,
            stage_mode="canvas_corner_pip" if effective_mode == "canvas_corner_pip" else "full_canvas_vo",
            is_zh=is_zh,
            font_css=font_css,
            sdk_js=sdk_js,
        )

    if effective_mode in ("editorial_strap", "in_frame_callout"):
        card_h = 148 if effective_mode == "editorial_strap" else (196 if capability_tier == "local_safe" else 236)
        local_cue = cue.model_copy(update={"stage_mode": effective_mode})
        rect = resolve_callout_rect_1080x1920(
            stage_mode=effective_mode,
            dock_pref=cue.callout_dock,
            card_height=card_h,
            footage_profile=footage_profile,
            start=cue.start,
            end=cue.end,
        )
        base_html = _compose_strap_or_callout_ir(
            local_cue,
            tokens,
            rect_1080x1920=rect,
            is_zh=is_zh,
            texture_uri=texture_uri,
            font_css=font_css,
            sdk_js=sdk_js,
            minimal_safe=(capability_tier == "local_safe"),
        )
        if capability_tier != "flagship" or llm_call is None:
            return base_html
    elif effective_mode == "in_frame_kinetic":
        rect = resolve_callout_rect_1080x1920(
            stage_mode="in_frame_kinetic",
            dock_pref=cue.callout_dock,
            card_height=248,
            footage_profile=footage_profile,
            start=cue.start,
            end=cue.end,
        )
        base_html = _compose_in_frame_kinetic_ir(
            cue,
            tokens,
            rect_1080x1920=rect,
            is_zh=is_zh,
            font_css=font_css,
            sdk_js=sdk_js,
        )
        if capability_tier != "flagship" or llm_call is None:
            return base_html
    elif effective_mode in ("full_canvas_vo", "canvas_corner_pip"):
        res_corner, res_pip_rect = resolve_pip_reserved_rect_1080x1920(
            effective_mode, cue.pip_corner, cue.pip_reserved_rect_1080x1920
        )
        base_html = _compose_full_or_corner_vertical_ir(
            cue,
            tokens,
            stage_mode=effective_mode,
            pip_corner=res_corner,
            pip_rect_1080x1920=res_pip_rect,
            is_zh=is_zh,
            texture_uri=texture_uri,
            font_css=font_css,
            sdk_js=sdk_js,
        )
    else:
        builders = {
            "spatial_cartography": _compose_spatial_cartography_split,
            "mechanism_specimen": _compose_mechanism_specimen_split,
            "benchmark_contrast": _compose_benchmark_contrast_split,
            "structural_flow": _compose_structural_flow_split,
            "scale_shift": _compose_scale_shift_split,
        }
        builder = builders.get(cue.archetype, _compose_benchmark_contrast_split)
        base_html = builder(
            cue,
            tokens,
            is_zh=is_zh,
            texture_uri=texture_uri,
            font_css=font_css,
            sdk_js=sdk_js,
        )

    # Flagship LLM Code-as-IR generation when explicit llm_call is supplied
    if capability_tier == "flagship" and llm_call is not None:
        sdk_geo_hint = ""
        if cue.archetype == "spatial_cartography":
            pts, _ = _extract_cartography_points(cue, is_zh)
            sdk_geo_hint = _project_cartography_via_sdk(pts, 928, 600, tokens)
        exemplar_txt = json.dumps(exemplar_inspirations or [], ensure_ascii=False)[:1200]
        sys_prompt = (
            "You are AutoMotion v8's Flagship Code-as-IR Visual Journalism Composer. "
            "Produce a single deterministic 1080x1920 HTML5 document driven strictly by window.__AC_SEEK__(t). "
            "ANTI-SLOP CONSTITUTION: 0 external http/https/@import URLs, 0 Math.random/Date.now, "
            "0 <feTurbulence>, 0 Unicode Emojis, 0 nested rounded SaaS boxes/pills/left-stripes, "
            "0 fake FIG.01/CLIPPING/SEQ./QUOTE decorations. Use ONLY the provided ArtDirectionSpec palette, "
            "pre-baked texture data-URI, offline @font-face CSS, and SDK SVG/JS helpers."
        )
        usr_prompt = (
            f"Cue: id={cue.cue_id} archetype={cue.archetype} stage_mode={effective_mode} "
            f"duration={max(0.8, cue.end - cue.start):.2f}s language={'zh' if is_zh else 'en'}\n"
            f"Headline: {cue.headline}\nThesis Delta-I: {cue.thesis_delta_i}\n"
            f"Payload: {json.dumps(cue.structured_payload, ensure_ascii=False)}\n"
            f"ArtDirectionSpec tokens: bg={tokens['bg']} sec={tokens['bg_sec']} ink={tokens['ink']} "
            f"muted={tokens['muted']} accent={tokens['accent']} layout={tokens['layout_grammar']}\n"
            f"Exemplar inspirations: {exemplar_txt}\n"
            + (f"Pre-projected ACGeo SVG:\n{sdk_geo_hint}\n" if sdk_geo_hint else "")
            + f"\nReference SDK baseline HTML:\n{base_html}"
        )
        try:
            llm_html = _extract_html_from_llm(llm_call(sys_prompt, usr_prompt))
            if _validate_flagship_llm_html(llm_html, is_zh):
                return llm_html
        except Exception as exc:  # noqa: BLE001
            logger.warning("Flagship LLM Code-as-IR call failed, using deterministic SDK composition: %s", exc)

    if diagnostic_patch is not None:
        return apply_diagnostic_patch(
            base_html,
            diagnostic_patch,
            cue=cue,
            art_direction=art_direction,
            footage_profile=footage_profile,
            language="zh" if is_zh else "en",
        )
    return base_html


def build_editorial_strap_cue(
    clean_clip: CleanClipBundle,
    *,
    duration_sec: float = 3.2,
) -> CognitiveCue:
    """Construct a cold-open editorial_strap CognitiveCue from CleanClipBundle."""
    dur = min(float(duration_sec), max(1.2, float(clean_clip.duration_sec) * 0.45))
    is_zh = str(clean_clip.language or "zh").lower().startswith("zh")
    strap_text = _sanitize_copy(
        clean_clip.context_strap_text or ("背景导语 · 核心话题建立" if is_zh else "Editorial Context"),
        max_chars=34,
    )
    return CognitiveCue(
        cue_id="cold_open_strap",
        start=0.0,
        end=round(dur, 3),
        archetype="mechanism_specimen",
        stage_mode="editorial_strap",
        headline=strap_text,
        thesis_delta_i="",
        structured_payload={"kicker": "背景导语 · 语境建立" if is_zh else "CONTEXT LEAD"},
        callout_dock="top",
    )


# ---------------------------------------------------------------------------
# Public Entry Point 2: render_cue_artifact
# ---------------------------------------------------------------------------
def render_cue_artifact(
    cue: CognitiveCue,
    art_direction: ArtDirectionSpec | None = None,
    work_dir: Path | str | None = None,
    *,
    html_code: str | None = None,
    capability_tier: CapabilityTier = "flagship",
    footage_profile: FootageProfile | None = None,
    clean_clip: CleanClipBundle | None = None,
    language: str | None = None,
    diagnostic_patch: DiagnosticPatchSpec | None = None,
    previous_html: str | None = None,
    exemplar_inspirations: list[dict[str, Any]] | None = None,
    cue_headline_overrides: dict[str, str] | None = None,
    options: Any | None = None,
    persist_transparent_dir: Path | str | None = None,
    llm_call: Callable[[str, str], str] | None = None,
    fps: int = 30,
    blocked_requests_out: list[str] | None = None,
    render_stats_out: dict[str, Any] | None = None,
) -> RenderedCueArtifact:
    """Compose (if html_code not pre-supplied) and render a CognitiveCue into a lossless RGBA .mov artifact."""
    cue = apply_cue_headline_override(cue, cue_headline_overrides=cue_headline_overrides, options=options)
    out_dir = Path(work_dir) if work_dir is not None else Path(tempfile.mkdtemp(prefix="automotion_v8_cue_"))
    out_dir.mkdir(parents=True, exist_ok=True)

    effective_mode: StageMode = (
        "in_frame_callout"
        if (capability_tier == "local_safe" and cue.stage_mode in ("split_stage", "full_canvas_vo", "canvas_corner_pip"))
        else cue.stage_mode
    )
    resolved_pip_corner, resolved_pip_rect = resolve_pip_reserved_rect_1080x1920(
        effective_mode, cue.pip_corner, cue.pip_reserved_rect_1080x1920
    )
    resolved_html = html_code or compose_cue_html(
        cue,
        art_direction,
        capability_tier=capability_tier,
        footage_profile=footage_profile,
        clean_clip=clean_clip,
        language=language,
        diagnostic_patch=diagnostic_patch,
        previous_html=previous_html,
        exemplar_inspirations=exemplar_inspirations,
        cue_headline_overrides=cue_headline_overrides,
        options=options,
        llm_call=llm_call,
    )

    safe_id = re.sub(r"[^A-Za-z0-9_\-]", "_", str(cue.cue_id or "cue"))
    suffix = f"_r{diagnostic_patch.round_index}" if diagnostic_patch is not None else ""
    html_path = out_dir / f"{safe_id}{suffix}.html"
    mov_path = out_dir / f"{safe_id}{suffix}.mov"
    html_path.write_text(resolved_html, encoding="utf-8")

    dur = max(0.4, float(cue.end) - float(cue.start))
    _, measured_rect = render_html_frames_to_mov(
        resolved_html,
        dur,
        mov_path,
        fps=fps,
        blocked_requests_out=blocked_requests_out,
        render_stats_out=render_stats_out,
    )

    final_mov_path = mov_path.resolve()
    if persist_transparent_dir is not None:
        p_root = Path(persist_transparent_dir).expanduser().resolve()
        p_root.mkdir(parents=True, exist_ok=True)
        start_ms = max(0, round(float(cue.start) * 1000.0))
        end_ms = max(start_ms, round(float(cue.end) * 1000.0))
        persisted_mov = (p_root / f"{safe_id}_{start_ms}ms_{end_ms}ms_rgba.mov").resolve()
        if persisted_mov != final_mov_path:
            shutil.copy2(final_mov_path, persisted_mov)
        final_mov_path = persisted_mov

    fallback_rect = resolve_callout_rect_1080x1920(
        stage_mode=effective_mode,
        dock_pref="top" if cue.archetype in ("poetic_quote", "poetic_metaphor") else cue.callout_dock,
        card_height=(
            148
            if effective_mode == "editorial_strap"
            else (
                (104 if len(_extract_poetic_quote_lines(cue, True)) <= 1 else 164)
                if cue.archetype in ("poetic_quote", "poetic_metaphor")
                else (248 if effective_mode == "in_frame_kinetic" else 236)
            )
        ),
        footage_profile=footage_profile,
        start=cue.start,
        end=cue.end,
    )
    return RenderedCueArtifact(
        cue_id=cue.cue_id,
        stage_mode=effective_mode,
        start=round(float(cue.start), 3),
        end=round(float(cue.end), 3),
        html_code=resolved_html,
        html_path=str(html_path.resolve()),
        frames_dir_or_mov=str(final_mov_path),
        canvas_width=CANVAS_W,
        canvas_height=CANVAS_H,
        callout_rect_1080x1920=measured_rect or fallback_rect,
        pip_corner=resolved_pip_corner,
        pip_reserved_rect_1080x1920=resolved_pip_rect,
    )
