"""Top-Level AutoMotion v8 End-to-End Orchestrator (`AutoMotionV8Engine`).

Wires the full nested operator equation:
  stage0_integrity -> stage1_profiler -> stage2_cognitive (`cues == []` fast clean portrait short-circuit)
  -> stage3_art_director
  -> per-cue stage4_composer <-> stage5_gate + patch_compiler (up to 2 surgical repair rounds -> Clean Drop)
  -> stage4_compositor
  -> PipelineRunResult (with Studio `live_director_trace` & persistent NLE `transparent_track_paths`)

Also provides 1-click `reroll_art_style(...)` skipping Stages 0–2 and re-synthesizing Stages 3–5 in seconds.
"""
from __future__ import annotations

import inspect
import logging
import re
import shutil
import tempfile
from pathlib import Path
from typing import Any, Callable

from backend.services.studio.automotion.contracts import (
    ArtDirectionSpec,
    AutoMotionUXMode,
    CapabilityTier,
    CleanClipBundle,
    CognitiveCue,
    CognitivePlan,
    DiagnosticPatchSpec,
    DirectorLiveStep,
    FootageProfile,
    PipCorner,
    PipelineRunResult,
    RenderedCueArtifact,
    StageMode,
    StudioAutoMotionOptions,
    StyleFamilyOverride,
)
from backend.services.studio.automotion.patch_compiler import (
    MAX_REPAIR_ROUNDS,
    apply_deterministic_html_patch,
    should_clean_drop,
)
from backend.services.studio.automotion.stage0_integrity import run_stage0_integrity
from backend.services.studio.automotion.stage1_profiler import run_stage1_profiler
from backend.services.studio.automotion.stage2_cognitive import run_stage2_cognitive
from backend.services.studio.automotion.stage3_art_director import (
    ensure_luminance_safe_hex,
    run_stage3_art_director,
)
from backend.services.studio.automotion.stage4_composer import (
    CANVAS_H,
    CANVAS_W,
    build_editorial_strap_cue,
    compose_cue_html,
    render_cue_artifact,
    resolve_callout_rect_1080x1920,
)
from backend.services.studio.automotion.stage4_compositor import (
    composite_viewer_first_film,
)
from backend.services.studio.automotion.stage5_gate import evaluate_cue_gate

logger = logging.getLogger(__name__)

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
    if spec is None:
        return None
    updated = spec
    if (
        style_family_override != "auto"
        and not stage3_accepted_style_kwarg
        and style_family_override in _STYLE_FAMILY_FALLBACK_SPECS
    ):
        preset = _STYLE_FAMILY_FALLBACK_SPECS[style_family_override]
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
            safe_acc = ensure_luminance_safe_hex(raw_primary, updated.surface_bg_hex, min_contrast=4.55)
            updated = updated.model_copy(
                update={
                    "accent_hex": safe_acc,
                    "design_system_name": f"{updated.design_system_name} · Brand Shell Fusion",
                }
            )
    return updated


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


def infer_domain_from_text(text: str) -> str:
    """Deterministically infer editorial domain tag from transcript summary or headline."""
    lowered = (text or "").lower()
    if not lowered.strip():
        return "general"
    best_domain = "general"
    best_hits = 0
    for dom, keywords in _DOMAIN_KEYWORDS.items():
        hits = sum(1 for kw in keywords if kw in lowered)
        if hits > best_hits:
            best_hits = hits
            best_domain = dom
    return best_domain


class AutoMotionV8Engine:
    """End-to-end AutoMotion v8 orchestrator supporting Studio UX options and 1-click reroll."""

    def __init__(
        self,
        *,
        db_path: Path | str | None = None,
        max_repair_rounds: int = MAX_REPAIR_ROUNDS,
        capability_tier: CapabilityTier = "flagship",
        fps: int = 30,
        enable_llm: bool = False,
        enable_live_vlm: bool = False,
        stage0_fn: Callable[..., CleanClipBundle] | None = None,
        stage1_fn: Callable[..., FootageProfile] | None = None,
        stage2_fn: Callable[..., CognitivePlan] | None = None,
        stage3_fn: Callable[..., ArtDirectionSpec | None] | None = None,
        compose_html_fn: Callable[..., str] | None = None,
        render_cue_fn: Callable[..., RenderedCueArtifact] | None = None,
        gate_fn: Callable[..., DiagnosticPatchSpec] | None = None,
        compositor_fn: Callable[..., str] | None = None,
        timeline_sheet_fn: Callable[..., str] | None = None,
    ) -> None:
        _ = db_path
        self.max_repair_rounds = max(0, int(max_repair_rounds))
        self.default_capability_tier: CapabilityTier = capability_tier
        self.fps = max(12, int(fps))
        self.enable_llm = bool(enable_llm)
        self.enable_live_vlm = bool(enable_live_vlm)

        self._stage0_fn = stage0_fn or run_stage0_integrity
        self._stage1_fn = stage1_fn or run_stage1_profiler
        self._stage2_fn = stage2_fn or run_stage2_cognitive
        self._stage3_fn = stage3_fn or run_stage3_art_director
        self._compose_html_fn = compose_html_fn or compose_cue_html
        self._custom_render_cue_fn = render_cue_fn
        self._gate_fn = gate_fn or evaluate_cue_gate
        self._compositor_fn = compositor_fn or composite_viewer_first_film
        self._timeline_sheet_fn = timeline_sheet_fn

    @staticmethod
    def _build_upstream_trace(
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

    def _synthesize_and_render_downstream(
        self,
        *,
        clean_clip: CleanClipBundle,
        footage_profile: FootageProfile,
        cognitive_plan: CognitivePlan,
        out_mp4: Path,
        work_root: Path,
        persistent_tracks_dir: Path,
        tier: CapabilityTier,
        ux_mode: AutoMotionUXMode,
        style_family_override: StyleFamilyOverride,
        effective_brand_kit: dict[str, Any] | None,
        disabled_cue_ids: list[str],
        cue_headline_overrides: dict[str, str],
        domain_hint: str,
        title: str,
        render_timeline_sheet: bool,
        timeline_sheet_path: str | Path | None,
        allow_strap_on_zero_cues: bool,
        zero_touch_export: bool,
        burn_captions: bool,
        enable_sfx: bool,
        composer_llm_call: Callable[[str, str], str] | None,
        vlm_critic_fn: Callable[[Path, RenderedCueArtifact], dict[str, float]] | None,
        record_ux_telemetry: bool = True,
        reroll_from_spec: ArtDirectionSpec | None = None,
    ) -> PipelineRunResult:
        """Execute Stage 3 -> Stage 4 -> Stage 5 -> Compositor -> Timeline Sheet -> EvolutionDaemon."""
        resolved_domain = domain_hint or infer_domain_from_text(
            " ".join([title, cognitive_plan.clip_summary] + [c.headline for c in cognitive_plan.cues])
        )

        disabled_set = set(disabled_cue_ids or [])
        overrides_map = dict(cue_headline_overrides or {})

        # Apply user card toggles & inline headline overrides
        active_plan_cues: list[CognitiveCue] = []
        disabled_count = 0
        edited_count = 0
        _ = record_ux_telemetry
        for orig_cue in cognitive_plan.cues:
            if orig_cue.cue_id in disabled_set:
                disabled_count += 1
                continue

            cue_item = orig_cue
            if orig_cue.cue_id in overrides_map:
                new_h = str(overrides_map[orig_cue.cue_id] or "").strip()
                if new_h and new_h != orig_cue.headline:
                    edited_count += 1
                    cue_item = orig_cue.model_copy(update={"headline": new_h})
            active_plan_cues.append(cue_item)

        effective_plan = cognitive_plan.model_copy(update={"cues": active_plan_cues})
        trace = self._build_upstream_trace(
            clean_clip,
            footage_profile,
            effective_plan,
            ux_mode=ux_mode,
            disabled_count=disabled_count,
            edited_count=edited_count,
        )

        # Short-circuit when mode == "off" or Delta-I == 0 (or all cards toggled off)
        strap_requested = (
            ux_mode != "off"
            and allow_strap_on_zero_cues
            and clean_clip.requires_context_strap
            and ("cold_open_strap" not in disabled_set)
        )
        if ux_mode == "off" or (not effective_plan.cues and not strap_requested):
            comp_dir = work_root / "stage4_compositor"
            comp_dir.mkdir(parents=True, exist_ok=True)
            final_mp4_str = str(
                _call_with_supported_kwargs(
                    self._compositor_fn,
                    clean_clip,
                    footage_profile,
                    [],
                    out_mp4,
                    art_direction=None,
                    work_dir=comp_dir,
                    enable_sfx=False,
                    burn_captions=burn_captions,
                    fps=self.fps,
                )
            )
            sheet_str = ""
            if render_timeline_sheet and self._timeline_sheet_fn is not None:
                target_sheet = (
                    Path(timeline_sheet_path).expanduser().resolve()
                    if timeline_sheet_path is not None
                    else out_mp4.with_name(f"{out_mp4.stem}_12frame_sheet.jpg")
                )
                sheet_str = str(
                    _call_with_supported_kwargs(
                        self._timeline_sheet_fn,
                        final_mp4_str,
                        target_sheet,
                        clean_clip=clean_clip,
                        footage_profile=footage_profile,
                        approved_artifacts=[],
                        art_direction=None,
                        clip_label=title or Path(clean_clip.source_video_path).stem,
                        work_dir=work_root / "timeline_sheet",
                    )
                )
            return PipelineRunResult(
                clean_clip=clean_clip,
                footage_profile=footage_profile,
                cognitive_plan=effective_plan,
                art_direction=None,
                approved_artifacts=[],
                dropped_cue_ids=[],
                diagnostics=[],
                output_mp4_path=final_mp4_str,
                timeline_sheet_path=sheet_str,
                capability_tier=tier,
                live_director_trace=trace,
                transparent_track_paths=[],
            )

        inspirations: list[dict[str, Any]] = []

        # 5. Stage 3: Per-Clip Adaptive Art Director (with style_family_override & brand_shell_fusion)
        try:
            s3_params = inspect.signature(self._stage3_fn).parameters
            has_var_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in s3_params.values())
            accepts_style_kw = has_var_kw or ("style_family_override" in s3_params)
            accepts_mode_kw = has_var_kw or ("mode" in s3_params or "ux_mode" in s3_params)
        except (TypeError, ValueError):
            accepts_style_kw = False
            accepts_mode_kw = False

        art_direction = _call_with_supported_kwargs(
            self._stage3_fn,
            effective_plan,
            footage_profile,
            clean_clip=clean_clip,
            brand_kit=effective_brand_kit,
            exemplar_inspirations=inspirations,
            domain_hint=resolved_domain,
            force_synthesize=True,
            style_family_override=style_family_override,
            mode=ux_mode,
            ux_mode=ux_mode,
        )
        art_direction = _apply_style_or_brand_post_overrides(
            art_direction,
            style_family_override=style_family_override,
            ux_mode=ux_mode,
            brand_kit=effective_brand_kit,
            stage3_accepted_style_kwarg=accepts_style_kw,
            stage3_accepted_mode_kwarg=accepts_mode_kw,
        )

        if art_direction is not None:
            trace.append(
                DirectorLiveStep(
                    stage="stage3_art_director",
                    headline=f"{art_direction.design_system_name} ({art_direction.layout_grammar})",
                    detail=(
                        f"bg={art_direction.surface_bg_hex}, ink={art_direction.ink_primary_hex}, "
                        f"accent={art_direction.accent_hex}, mode={ux_mode}, family={style_family_override}"
                    ),
                )
            )

        if reroll_from_spec is not None and art_direction is not None:
            trace.append(
                DirectorLiveStep(
                    stage="style_reroll",
                    headline=f"1-Click Style Reroll -> {style_family_override}",
                    detail=f"Switched from `{reroll_from_spec.design_system_name}` without re-running Stages 0-2.",
                )
            )

        # Assemble working cue list (prepending 0-3.2s cold-open strap if needed and not disabled)
        working_cues: list[CognitiveCue] = list(effective_plan.cues)
        if (
            clean_clip.requires_context_strap
            and "cold_open_strap" not in disabled_set
            and not any(c.stage_mode == "editorial_strap" for c in working_cues)
        ):
            strap = build_editorial_strap_cue(clean_clip)
            if "cold_open_strap" in overrides_map and overrides_map["cold_open_strap"].strip():
                strap = strap.model_copy(update={"headline": overrides_map["cold_open_strap"].strip()})
            if working_cues:
                earliest = min(float(c.start) for c in working_cues)
                if earliest > 1.2:
                    strap.end = round(min(float(strap.end), earliest - 0.12), 3)
                    working_cues.insert(0, strap)
            else:
                working_cues.append(strap)

        # 6. Inner Loop: Per-Cue Stage 4 Composer <-> Stage 5 Gate + Surgical Patch Compiler
        approved_artifacts: list[RenderedCueArtifact] = []
        dropped_cue_ids: list[str] = []
        all_diagnostics: list[DiagnosticPatchSpec] = []
        final_diag_by_cue: dict[str, DiagnosticPatchSpec] = {}
        cues_by_id: dict[str, CognitiveCue] = {c.cue_id: c for c in working_cues}
        repair_records: list[dict[str, Any]] = []
        transparent_track_paths: list[str] = []

        cues_work_dir = work_root / "stage4_cues"
        cues_work_dir.mkdir(parents=True, exist_ok=True)
        persistent_tracks_dir.mkdir(parents=True, exist_ok=True)

        for cue in working_cues:
            safe_cid = re.sub(r"[^A-Za-z0-9_\-]", "_", cue.cue_id)
            cue_dir = cues_work_dir / safe_cid
            cue_dir.mkdir(parents=True, exist_ok=True)

            effective_mode: StageMode = (
                "in_frame_callout"
                if (
                    tier == "local_safe"
                    and cue.stage_mode in ("split_stage", "canvas_corner_pip", "full_canvas_vo")
                )
                else cue.stage_mode
            )
            raw_pip_corner = getattr(cue, "pip_corner", "none") or "none"
            if effective_mode == "canvas_corner_pip":
                eff_pip_corner: PipCorner = (
                    raw_pip_corner
                    if raw_pip_corner in ("bottom_right", "bottom_left")
                    else "bottom_right"
                )
                eff_pip_rect: tuple[int, int, int, int] | None = (
                    getattr(cue, "pip_reserved_rect_1080x1920", None)
                    or (
                        (56, 1036, 256, 312)
                        if eff_pip_corner == "bottom_left"
                        else (768, 1036, 256, 312)
                    )
                )
            else:
                eff_pip_corner = "none"
                eff_pip_rect = None

            staged_cue = cue.model_copy(
                update={
                    "stage_mode": effective_mode,
                    "pip_corner": eff_pip_corner,
                    "pip_reserved_rect_1080x1920": eff_pip_rect,
                }
            )
            cues_by_id[staged_cue.cue_id] = staged_cue

            current_patch: DiagnosticPatchSpec | None = None
            prev_html: str | None = None

            for round_idx in range(0, self.max_repair_rounds + 1):
                if self._custom_render_cue_fn is not None:
                    candidate_art = _call_with_supported_kwargs(
                        self._custom_render_cue_fn,
                        staged_cue,
                        art_direction,
                        work_dir=cue_dir,
                        capability_tier=tier,
                        footage_profile=footage_profile,
                        clean_clip=clean_clip,
                        language=clean_clip.language,
                        diagnostic_patch=current_patch,
                        previous_html=prev_html,
                        exemplar_inspirations=inspirations,
                        cue_headline_overrides=overrides_map,
                        pip_corner=eff_pip_corner,
                        pip_reserved_rect_1080x1920=eff_pip_rect,
                        llm_call=composer_llm_call,
                        fps=self.fps,
                    )
                else:
                    composed_html = _call_with_supported_kwargs(
                        self._compose_html_fn,
                        staged_cue,
                        art_direction,
                        capability_tier=tier,
                        footage_profile=footage_profile,
                        clean_clip=clean_clip,
                        language=clean_clip.language,
                        diagnostic_patch=current_patch,
                        previous_html=prev_html,
                        exemplar_inspirations=inspirations,
                        cue_headline_overrides=overrides_map,
                        pip_corner=eff_pip_corner,
                        pip_reserved_rect_1080x1920=eff_pip_rect,
                        llm_call=composer_llm_call,
                    )
                    if (
                        round_idx > 0
                        and current_patch is not None
                        and prev_html is not None
                        and composed_html == prev_html
                    ):
                        composed_html = apply_deterministic_html_patch(
                            composed_html,
                            current_patch,
                            art_direction=art_direction,
                            stage_mode=effective_mode,
                        )
                        if eff_pip_rect is not None and any(
                            v.code == "PIP_ZONE_OVERLAP" for v in current_patch.hard_violations
                        ):
                            px, py, pw, _ph = eff_pip_rect
                            pip_css_rules = []
                            for pv in current_patch.hard_violations:
                                if pv.code == "PIP_ZONE_OVERLAP" and pv.selector:
                                    if eff_pip_corner == "bottom_left":
                                        pip_css_rules.append(
                                            f"{pv.selector} {{ margin-left: {px + pw + 24}px !important; max-width: {1024 - (px + pw + 24)}px !important; }}"
                                        )
                                    else:
                                        pip_css_rules.append(
                                            f"{pv.selector} {{ max-width: {max(320, px - 84)}px !important; right: auto !important; }}"
                                        )
                            if pip_css_rules:
                                blk = "<style id=\"ac-pip-patch\">\n" + "\n".join(pip_css_rules) + "\n</style>"
                                composed_html = (
                                    composed_html.replace("</head>", f"{blk}</head>", 1)
                                    if "</head>" in composed_html
                                    else blk + composed_html
                                )

                    html_file = cue_dir / f"{safe_cid}_round{round_idx}.html"
                    html_file.write_text(composed_html, encoding="utf-8")
                    est_rect = (
                        resolve_callout_rect_1080x1920(
                            stage_mode=effective_mode,
                            dock_pref=staged_cue.callout_dock,
                            card_height=148 if effective_mode == "editorial_strap" else 236,
                            footage_profile=footage_profile,
                            start=staged_cue.start,
                            end=staged_cue.end,
                        )
                        if effective_mode in ("editorial_strap", "in_frame_callout")
                        else None
                    )
                    candidate_art = RenderedCueArtifact(
                        cue_id=staged_cue.cue_id,
                        stage_mode=effective_mode,
                        start=round(float(staged_cue.start), 3),
                        end=round(float(staged_cue.end), 3),
                        html_code=composed_html,
                        html_path=str(html_file.resolve()),
                        frames_dir_or_mov="",
                        canvas_width=CANVAS_W,
                        canvas_height=CANVAS_H,
                        callout_rect_1080x1920=est_rect,
                        pip_corner=eff_pip_corner,
                        pip_reserved_rect_1080x1920=eff_pip_rect,
                    )

                diag = self._gate_fn(
                    candidate_art,
                    cue=staged_cue,
                    clean_clip=clean_clip,
                    footage_profile=footage_profile,
                    art_direction=art_direction,
                    round_index=round_idx,
                    language=clean_clip.language,
                    max_rounds=self.max_repair_rounds,
                    strip_output_path=cue_dir / f"{safe_cid}_round{round_idx}_critic_strip.png",
                    vlm_critic_fn=vlm_critic_fn,
                    enable_live_vlm=self.enable_live_vlm,
                )
                all_diagnostics.append(diag)
                final_diag_by_cue[staged_cue.cue_id] = diag

                if diag.approved:
                    if not candidate_art.frames_dir_or_mov:
                        final_art = _call_with_supported_kwargs(
                            render_cue_artifact,
                            staged_cue,
                            art_direction,
                            work_dir=persistent_tracks_dir,
                            html_code=candidate_art.html_code,
                            capability_tier=tier,
                            footage_profile=footage_profile,
                            clean_clip=clean_clip,
                            language=clean_clip.language,
                            diagnostic_patch=current_patch,
                            exemplar_inspirations=inspirations,
                            cue_headline_overrides=overrides_map,
                            pip_corner=eff_pip_corner,
                            pip_reserved_rect_1080x1920=eff_pip_rect,
                            fps=self.fps,
                        )
                    else:
                        final_art = candidate_art
                        src_mov = Path(final_art.frames_dir_or_mov)
                        if src_mov.is_file() and src_mov.parent.resolve() != persistent_tracks_dir.resolve():
                            dst_mov = (persistent_tracks_dir / src_mov.name).resolve()
                            shutil.copy2(src_mov, dst_mov)
                            final_art = final_art.model_copy(update={"frames_dir_or_mov": str(dst_mov)})

                    if effective_mode == "canvas_corner_pip" and (
                        getattr(final_art, "pip_corner", "none") == "none"
                        or getattr(final_art, "pip_reserved_rect_1080x1920", None) is None
                    ):
                        final_art = final_art.model_copy(
                            update={
                                "pip_corner": eff_pip_corner,
                                "pip_reserved_rect_1080x1920": eff_pip_rect,
                            }
                        )

                    if final_art.frames_dir_or_mov and Path(final_art.frames_dir_or_mov).exists():
                        transparent_track_paths.append(str(Path(final_art.frames_dir_or_mov).resolve()))
                    approved_artifacts.append(final_art)
                    break

                if should_clean_drop(diag, max_rounds=self.max_repair_rounds):
                    logger.info(
                        "Clean Drop Policy triggered for cue `%s` after %d rounds (score=%.2f)",
                        cue.cue_id,
                        round_idx,
                        diag.total_score,
                    )
                    dropped_cue_ids.append(cue.cue_id)
                    break

                prev_html = candidate_art.html_code
                current_patch = diag

        approved_scores = [
            final_diag_by_cue[a.cue_id].total_score
            for a in approved_artifacts
            if a.cue_id in final_diag_by_cue
        ]
        mean_score = (sum(approved_scores) / len(approved_scores)) if approved_scores else 0.0
        approved_modes = [a.stage_mode for a in approved_artifacts]
        mode_summary = " -> ".join(approved_modes) if approved_modes else "portrait_only"
        trace.append(
            DirectorLiveStep(
                stage="stage5_gate",
                headline=(
                    f"{len(approved_artifacts)} approved (avg {mean_score:.2f}/10), "
                    f"{len(dropped_cue_ids)} clean-dropped"
                ),
                detail=f"Stage flow: {mode_summary} | Exported {len(transparent_track_paths)} RGBA NLE track(s).",
            )
        )

        # 7. Stage 4 Compositor: Single-Pass Viewer-First Atomic FFmpeg Stage Composition
        comp_dir = work_root / "stage4_compositor"
        comp_dir.mkdir(parents=True, exist_ok=True)
        final_mp4_str = str(
            _call_with_supported_kwargs(
                self._compositor_fn,
                clean_clip,
                footage_profile,
                approved_artifacts,
                out_mp4,
                art_direction=art_direction,
                work_dir=comp_dir,
                enable_sfx=enable_sfx,
                burn_captions=burn_captions,
                fps=self.fps,
            )
        )

        sheet_str = ""
        if render_timeline_sheet and self._timeline_sheet_fn is not None:
            target_sheet = (
                Path(timeline_sheet_path).expanduser().resolve()
                if timeline_sheet_path is not None
                else out_mp4.with_name(f"{out_mp4.stem}_12frame_sheet.jpg")
            )
            sheet_str = str(
                _call_with_supported_kwargs(
                    self._timeline_sheet_fn,
                    final_mp4_str,
                    target_sheet,
                    clean_clip=clean_clip,
                    footage_profile=footage_profile,
                    approved_artifacts=approved_artifacts,
                    art_direction=art_direction,
                    clip_label=title or Path(clean_clip.source_video_path).stem,
                    work_dir=work_root / "timeline_sheet",
                )
            )

        _ = (cues_by_id, final_diag_by_cue, repair_records, zero_touch_export)

        return PipelineRunResult(
            clean_clip=clean_clip,
            footage_profile=footage_profile,
            cognitive_plan=effective_plan,
            art_direction=art_direction,
            approved_artifacts=approved_artifacts,
            dropped_cue_ids=dropped_cue_ids,
            diagnostics=all_diagnostics,
            output_mp4_path=final_mp4_str,
            timeline_sheet_path=sheet_str,
            capability_tier=tier,
            live_director_trace=trace,
            transparent_track_paths=transparent_track_paths,
        )

    def run_clip(
        self,
        video_path: str | Path | None = None,
        *,
        options: StudioAutoMotionOptions | None = None,
        srt_path: str | Path | None = None,
        raw_srt_text: str = "",
        clean_clip: CleanClipBundle | None = None,
        output_mp4_path: str | Path | None = None,
        work_dir: str | Path | None = None,
        title: str = "",
        description: str = "",
        language: str = "",
        glossary: list[str] | dict[str, str] | None = None,
        word_timestamps: list[Any] | None = None,
        parent_video_path: str | Path | None = None,
        clip_start_in_parent_sec: float | None = None,
        brand_kit: dict[str, Any] | None = None,
        capability_tier: CapabilityTier | None = None,
        domain_hint: str = "",
        render_timeline_sheet: bool = False,
        timeline_sheet_path: str | Path | None = None,
        allow_strap_on_zero_cues: bool = False,
        zero_touch_export: bool = False,
        burn_captions: bool = True,
        enable_sfx: bool = True,
        llm_call: Callable[..., Any] | None = None,
        composer_llm_call: Callable[[str, str], str] | None = None,
        vlm_critic_fn: Callable[[Path, RenderedCueArtifact], dict[str, float]] | None = None,
    ) -> PipelineRunResult:
        """Execute full AutoMotion v8 pipeline with `StudioAutoMotionOptions` support."""
        if render_timeline_sheet and self._timeline_sheet_fn is None:
            raise ValueError("render_timeline_sheet=True requires a timeline_sheet_fn renderer")
        ux_mode: AutoMotionUXMode = options.mode if options is not None else "adaptive_director"
        style_family: StyleFamilyOverride = (
            options.style_family_override if options is not None else "auto"
        )
        tier: CapabilityTier = (
            capability_tier
            if capability_tier is not None
            else (options.capability_tier if options is not None else self.default_capability_tier)
        )
        merged_brand_kit: dict[str, Any] | None = None
        if brand_kit or (options is not None and options.brand_kit):
            merged_brand_kit = {
                **(options.brand_kit or {} if options is not None else {}),
                **(brand_kit or {}),
            }
            merged_brand_kit.setdefault("ux_mode", ux_mode)

        disabled_ids = list(options.disabled_cue_ids) if options is not None else []
        headline_overrides = dict(options.cue_headline_overrides) if options is not None else {}

        managed_tmp = (
            tempfile.TemporaryDirectory(prefix="automotion_v8_run_")
            if work_dir is None
            else None
        )
        work_root = (
            Path(work_dir).expanduser().resolve()
            if work_dir is not None
            else Path(managed_tmp.name)
        )
        work_root.mkdir(parents=True, exist_ok=True)

        try:
            # 1. Stage 0: Clip & Transcript Integrity
            if clean_clip is None:
                if video_path is None:
                    raise ValueError(
                        "Either `video_path` or `clean_clip` must be provided to AutoMotionV8Engine.run_clip()"
                    )
                s0_dir = work_root / "stage0_integrity"
                s0_dir.mkdir(parents=True, exist_ok=True)
                clean_clip = _call_with_supported_kwargs(
                    self._stage0_fn,
                    video_path=video_path,
                    srt_path=srt_path,
                    work_dir=s0_dir,
                    raw_srt_text=raw_srt_text,
                    title=title,
                    description=description,
                    language=language,
                    glossary=glossary,
                    word_timestamps=word_timestamps,
                    parent_video_path=parent_video_path,
                    clip_start_in_parent_sec=clip_start_in_parent_sec,
                    enable_llm_proofread=self.enable_llm,
                )

            out_mp4 = (
                Path(output_mp4_path).expanduser().resolve()
                if output_mp4_path is not None
                else (work_root / "automotion_v8_output.mp4").resolve()
            )
            out_mp4.parent.mkdir(parents=True, exist_ok=True)
            persistent_tracks_dir = (
                (Path(work_dir).expanduser().resolve() / "nle_alpha_tracks")
                if work_dir is not None
                else (out_mp4.parent / f"{out_mp4.stem}_nle_alpha_tracks")
            )

            # 2. Stage 1: Multimodal Footage & Spatial Profiler
            s1_dir = work_root / "stage1_profiler"
            s1_dir.mkdir(parents=True, exist_ok=True)
            footage_profile = self._stage1_fn(clean_clip, work_dir=s1_dir)

            # 3. Stage 2: Cognitive Gap Analyst (skipped cleanly when ux_mode == "off")
            if ux_mode == "off":
                cognitive_plan = CognitivePlan(
                    clip_summary="AutoMotion disabled via StudioAutoMotionOptions(mode='off').",
                    language=clean_clip.language,
                    cues=[],
                )
            else:
                cognitive_plan = self._stage2_fn(
                    clean_clip,
                    footage_profile,
                    title=title,
                    description=description,
                    capability_tier=tier,
                    enable_llm=self.enable_llm,
                    llm_call=llm_call,
                )

            return self._synthesize_and_render_downstream(
                clean_clip=clean_clip,
                footage_profile=footage_profile,
                cognitive_plan=cognitive_plan,
                out_mp4=out_mp4,
                work_root=work_root,
                persistent_tracks_dir=persistent_tracks_dir,
                tier=tier,
                ux_mode=ux_mode,
                style_family_override=style_family,
                effective_brand_kit=merged_brand_kit,
                disabled_cue_ids=disabled_ids,
                cue_headline_overrides=headline_overrides,
                domain_hint=domain_hint,
                title=title,
                render_timeline_sheet=render_timeline_sheet,
                timeline_sheet_path=timeline_sheet_path,
                allow_strap_on_zero_cues=allow_strap_on_zero_cues,
                zero_touch_export=zero_touch_export,
                burn_captions=burn_captions,
                enable_sfx=enable_sfx,
                composer_llm_call=composer_llm_call,
                vlm_critic_fn=vlm_critic_fn,
                record_ux_telemetry=True,
                reroll_from_spec=None,
            )
        finally:
            if managed_tmp is not None:
                managed_tmp.cleanup()

    run = run_clip

    def reroll_art_style(
        self,
        previous_result: PipelineRunResult,
        new_style_family: StyleFamilyOverride = "darkroom_journalism",
        *,
        output_mp4_path: str | Path | None = None,
        work_dir: str | Path | None = None,
        options: StudioAutoMotionOptions | None = None,
        brand_kit: dict[str, Any] | None = None,
        domain_hint: str = "",
        title: str = "",
        render_timeline_sheet: bool = False,
        timeline_sheet_path: str | Path | None = None,
        allow_strap_on_zero_cues: bool = False,
        burn_captions: bool = True,
        enable_sfx: bool = True,
        composer_llm_call: Callable[[str, str], str] | None = None,
        vlm_critic_fn: Callable[[Path, RenderedCueArtifact], dict[str, float]] | None = None,
    ) -> PipelineRunResult:
        """1-Click Style Reroll: skips Stages 0–2 and re-synthesizes Stages 3–5 in seconds."""
        if render_timeline_sheet and self._timeline_sheet_fn is None:
            raise ValueError("render_timeline_sheet=True requires a timeline_sheet_fn renderer")
        ux_mode: AutoMotionUXMode = options.mode if options is not None else "adaptive_director"
        if ux_mode == "off":
            ux_mode = "adaptive_director"
        tier: CapabilityTier = (
            options.capability_tier if options is not None else previous_result.capability_tier
        )
        merged_brand_kit: dict[str, Any] | None = None
        if brand_kit or (options is not None and options.brand_kit):
            merged_brand_kit = {
                **(options.brand_kit or {} if options is not None else {}),
                **(brand_kit or {}),
            }

        disabled_ids = list(options.disabled_cue_ids) if options is not None else []
        headline_overrides = dict(options.cue_headline_overrides) if options is not None else {}

        prev_mp4 = Path(previous_result.output_mp4_path).expanduser().resolve()
        out_mp4 = (
            Path(output_mp4_path).expanduser().resolve()
            if output_mp4_path is not None
            else prev_mp4.with_name(f"{prev_mp4.stem}_reroll_{new_style_family}.mp4")
        )
        out_mp4.parent.mkdir(parents=True, exist_ok=True)

        managed_tmp = (
            tempfile.TemporaryDirectory(prefix="automotion_v8_reroll_")
            if work_dir is None
            else None
        )
        work_root = (
            Path(work_dir).expanduser().resolve()
            if work_dir is not None
            else Path(managed_tmp.name)
        )
        work_root.mkdir(parents=True, exist_ok=True)
        persistent_tracks_dir = (
            (Path(work_dir).expanduser().resolve() / "nle_alpha_tracks")
            if work_dir is not None
            else (out_mp4.parent / f"{out_mp4.stem}_nle_alpha_tracks")
        )

        try:
            return self._synthesize_and_render_downstream(
                clean_clip=previous_result.clean_clip,
                footage_profile=previous_result.footage_profile,
                cognitive_plan=previous_result.cognitive_plan,
                out_mp4=out_mp4,
                work_root=work_root,
                persistent_tracks_dir=persistent_tracks_dir,
                tier=tier,
                ux_mode=ux_mode,
                style_family_override=new_style_family,
                effective_brand_kit=merged_brand_kit,
                disabled_cue_ids=disabled_ids,
                cue_headline_overrides=headline_overrides,
                domain_hint=domain_hint,
                title=title,
                render_timeline_sheet=render_timeline_sheet,
                timeline_sheet_path=timeline_sheet_path,
                allow_strap_on_zero_cues=allow_strap_on_zero_cues,
                zero_touch_export=False,
                burn_captions=burn_captions,
                enable_sfx=enable_sfx,
                composer_llm_call=composer_llm_call,
                vlm_critic_fn=vlm_critic_fn,
                record_ux_telemetry=bool(disabled_ids or headline_overrides),
                reroll_from_spec=previous_result.art_direction,
            )
        finally:
            if managed_tmp is not None:
                managed_tmp.cleanup()


__all__ = [
    "AutoMotionV8Engine",
    "infer_domain_from_text",
]
