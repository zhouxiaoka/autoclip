"""Top-level run_clip and reroll_art_style execution entrypoints for AutoMotionV8Engine."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from backend.services.studio.automotion.contracts import (
    AutoMotionUXMode,
    CapabilityTier,
    CleanClipBundle,
    CognitivePlan,
    PipelineRunResult,
    RenderedCueArtifact,
    StudioAutoMotionOptions,
    StyleFamilyOverride,
)


def _pl():
    from backend.services.studio.automotion import pipeline as m
    return m


def run_clip(
    engine: Any,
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
    pl = _pl()
    if render_timeline_sheet and engine._timeline_sheet_fn is None:
        raise ValueError("render_timeline_sheet=True requires a timeline_sheet_fn renderer")
    ux_mode: AutoMotionUXMode = options.mode if options is not None else "adaptive_director"
    style_family: StyleFamilyOverride = (
        options.style_family_override if options is not None else "auto"
    )
    tier: CapabilityTier = (
        capability_tier
        if capability_tier is not None
        else (options.capability_tier if options is not None else engine.default_capability_tier)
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
        pl.tempfile.TemporaryDirectory(prefix="automotion_v8_run_")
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
            clean_clip = pl._call_with_supported_kwargs(
                engine._stage0_fn,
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
                enable_llm_proofread=engine.enable_llm,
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
        footage_profile = engine._stage1_fn(clean_clip, work_dir=s1_dir)

        # 3. Stage 2: Cognitive Gap Analyst (skipped cleanly when ux_mode == "off")
        if ux_mode == "off":
            cognitive_plan = CognitivePlan(
                clip_summary="AutoMotion disabled via StudioAutoMotionOptions(mode='off').",
                language=clean_clip.language,
                cues=[],
            )
        else:
            cognitive_plan = engine._stage2_fn(
                clean_clip,
                footage_profile,
                title=title,
                description=description,
                capability_tier=tier,
                enable_llm=engine.enable_llm,
                llm_call=llm_call,
            )

        return engine._synthesize_and_render_downstream(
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


def reroll_art_style(
    engine: Any,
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
    pl = _pl()
    if render_timeline_sheet and engine._timeline_sheet_fn is None:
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
        pl.tempfile.TemporaryDirectory(prefix="automotion_v8_reroll_")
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
        return engine._synthesize_and_render_downstream(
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
