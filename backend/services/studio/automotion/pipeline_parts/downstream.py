"""Downstream Stage 3 -> Stage 4 Composer <-> Stage 5 Gate -> Compositor orchestration."""
from __future__ import annotations

import inspect
import re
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
    StyleFamilyOverride,
)


def _pl():
    from backend.services.studio.automotion import pipeline as m
    return m


def synthesize_and_render_downstream(
    engine: Any,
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
    pl = _pl()
    resolved_domain = domain_hint or pl.infer_domain_from_text(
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
    trace = engine._build_upstream_trace(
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
            pl._call_with_supported_kwargs(
                engine._compositor_fn,
                clean_clip,
                footage_profile,
                [],
                out_mp4,
                art_direction=None,
                work_dir=comp_dir,
                enable_sfx=False,
                burn_captions=burn_captions,
                fps=engine.fps,
            )
        )
        sheet_str = ""
        if render_timeline_sheet and engine._timeline_sheet_fn is not None:
            target_sheet = (
                Path(timeline_sheet_path).expanduser().resolve()
                if timeline_sheet_path is not None
                else out_mp4.with_name(f"{out_mp4.stem}_12frame_sheet.jpg")
            )
            sheet_str = str(
                pl._call_with_supported_kwargs(
                    engine._timeline_sheet_fn,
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
        s3_params = inspect.signature(engine._stage3_fn).parameters
        has_var_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in s3_params.values())
        accepts_style_kw = has_var_kw or ("style_family_override" in s3_params)
        accepts_mode_kw = has_var_kw or ("mode" in s3_params or "ux_mode" in s3_params)
    except (TypeError, ValueError):
        accepts_style_kw = False
        accepts_mode_kw = False

    art_direction = pl._call_with_supported_kwargs(
        engine._stage3_fn,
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
    art_direction = pl._apply_style_or_brand_post_overrides(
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
        strap = pl.build_editorial_strap_cue(clean_clip)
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

        for round_idx in range(0, engine.max_repair_rounds + 1):
            if engine._custom_render_cue_fn is not None:
                candidate_art = pl._call_with_supported_kwargs(
                    engine._custom_render_cue_fn,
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
                    fps=engine.fps,
                )
            else:
                composed_html = pl._call_with_supported_kwargs(
                    engine._compose_html_fn,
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
                    composed_html = pl.apply_deterministic_html_patch(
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
                    pl.resolve_callout_rect_1080x1920(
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
                    canvas_width=pl.CANVAS_W,
                    canvas_height=pl.CANVAS_H,
                    callout_rect_1080x1920=est_rect,
                    pip_corner=eff_pip_corner,
                    pip_reserved_rect_1080x1920=eff_pip_rect,
                )

            diag = engine._gate_fn(
                candidate_art,
                cue=staged_cue,
                clean_clip=clean_clip,
                footage_profile=footage_profile,
                art_direction=art_direction,
                round_index=round_idx,
                language=clean_clip.language,
                max_rounds=engine.max_repair_rounds,
                strip_output_path=cue_dir / f"{safe_cid}_round{round_idx}_critic_strip.png",
                vlm_critic_fn=vlm_critic_fn,
                enable_live_vlm=engine.enable_live_vlm,
            )
            all_diagnostics.append(diag)
            final_diag_by_cue[staged_cue.cue_id] = diag

            if diag.approved:
                if not candidate_art.frames_dir_or_mov:
                    final_art = pl._call_with_supported_kwargs(
                        pl.render_cue_artifact,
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
                        fps=engine.fps,
                    )
                else:
                    final_art = candidate_art
                    src_mov = Path(final_art.frames_dir_or_mov)
                    if src_mov.is_file() and src_mov.parent.resolve() != persistent_tracks_dir.resolve():
                        dst_mov = (persistent_tracks_dir / src_mov.name).resolve()
                        pl.shutil.copy2(src_mov, dst_mov)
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

            if pl.should_clean_drop(diag, max_rounds=engine.max_repair_rounds):
                pl.logger.info(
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
        pl._call_with_supported_kwargs(
            engine._compositor_fn,
            clean_clip,
            footage_profile,
            approved_artifacts,
            out_mp4,
            art_direction=art_direction,
            work_dir=comp_dir,
            enable_sfx=enable_sfx,
            burn_captions=burn_captions,
            fps=engine.fps,
        )
    )

    sheet_str = ""
    if render_timeline_sheet and engine._timeline_sheet_fn is not None:
        target_sheet = (
            Path(timeline_sheet_path).expanduser().resolve()
            if timeline_sheet_path is not None
            else out_mp4.with_name(f"{out_mp4.stem}_12frame_sheet.jpg")
        )
        sheet_str = str(
            pl._call_with_supported_kwargs(
                engine._timeline_sheet_fn,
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
