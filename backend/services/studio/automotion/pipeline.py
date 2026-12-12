"""Top-Level AutoMotion v8 End-to-End Orchestrator (`AutoMotionV8Engine`).

Facade module: core implementation is split by responsibility into
``backend/services/studio/automotion/pipeline_parts/``.
"""
from __future__ import annotations

import logging
import shutil  # noqa: F401
import tempfile  # noqa: F401
from pathlib import Path
from typing import Any, Callable

from backend.services.studio.automotion.contracts import (
    ArtDirectionSpec,
    AutoMotionUXMode,
    CapabilityTier,
    CleanClipBundle,
    CognitivePlan,
    DiagnosticPatchSpec,
    DirectorLiveStep,
    FootageProfile,
    PipelineRunResult,
    RenderedCueArtifact,
    StudioAutoMotionOptions,
    StyleFamilyOverride,
)
from backend.services.studio.automotion.patch_compiler import (
    MAX_REPAIR_ROUNDS,
    apply_deterministic_html_patch,  # noqa: F401
    should_clean_drop,  # noqa: F401
)
from backend.services.studio.automotion.pipeline_parts.downstream import (
    synthesize_and_render_downstream,
)
from backend.services.studio.automotion.pipeline_parts.presets_and_trace import (
    _DOMAIN_KEYWORDS,  # noqa: F401
    _STYLE_FAMILY_FALLBACK_SPECS,  # noqa: F401
    _apply_style_or_brand_post_overrides,  # noqa: F401
    _call_with_supported_kwargs,  # noqa: F401
    build_upstream_trace,
    infer_domain_from_text,
)
from backend.services.studio.automotion.pipeline_parts.runner import (
    reroll_art_style as _reroll_art_style,
    run_clip as _run_clip,
)
from backend.services.studio.automotion.stage0_integrity import run_stage0_integrity
from backend.services.studio.automotion.stage1_profiler import run_stage1_profiler
from backend.services.studio.automotion.stage2_cognitive import run_stage2_cognitive
from backend.services.studio.automotion.stage3_art_director import (
    ensure_luminance_safe_hex,  # noqa: F401
    run_stage3_art_director,
)
from backend.services.studio.automotion.stage4_composer import (
    CANVAS_H,  # noqa: F401
    CANVAS_W,  # noqa: F401
    build_editorial_strap_cue,  # noqa: F401
    compose_cue_html,
    render_cue_artifact,  # noqa: F401
    resolve_callout_rect_1080x1920,  # noqa: F401
)
from backend.services.studio.automotion.stage4_compositor import (
    composite_viewer_first_film,
)
from backend.services.studio.automotion.stage5_gate import evaluate_cue_gate

logger = logging.getLogger(__name__)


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
        return build_upstream_trace(
            clean_clip,
            footage_profile,
            cognitive_plan,
            ux_mode=ux_mode,
            disabled_count=disabled_count,
            edited_count=edited_count,
        )

    def _synthesize_and_render_downstream(self, **kwargs: Any) -> PipelineRunResult:
        return synthesize_and_render_downstream(self, **kwargs)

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
        return _run_clip(
            self,
            video_path,
            options=options,
            srt_path=srt_path,
            raw_srt_text=raw_srt_text,
            clean_clip=clean_clip,
            output_mp4_path=output_mp4_path,
            work_dir=work_dir,
            title=title,
            description=description,
            language=language,
            glossary=glossary,
            word_timestamps=word_timestamps,
            parent_video_path=parent_video_path,
            clip_start_in_parent_sec=clip_start_in_parent_sec,
            brand_kit=brand_kit,
            capability_tier=capability_tier,
            domain_hint=domain_hint,
            render_timeline_sheet=render_timeline_sheet,
            timeline_sheet_path=timeline_sheet_path,
            allow_strap_on_zero_cues=allow_strap_on_zero_cues,
            zero_touch_export=zero_touch_export,
            burn_captions=burn_captions,
            enable_sfx=enable_sfx,
            llm_call=llm_call,
            composer_llm_call=composer_llm_call,
            vlm_critic_fn=vlm_critic_fn,
        )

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
        return _reroll_art_style(
            self,
            previous_result,
            new_style_family,
            output_mp4_path=output_mp4_path,
            work_dir=work_dir,
            options=options,
            brand_kit=brand_kit,
            domain_hint=domain_hint,
            title=title,
            render_timeline_sheet=render_timeline_sheet,
            timeline_sheet_path=timeline_sheet_path,
            allow_strap_on_zero_cues=allow_strap_on_zero_cues,
            burn_captions=burn_captions,
            enable_sfx=enable_sfx,
            composer_llm_call=composer_llm_call,
            vlm_critic_fn=vlm_critic_fn,
        )


__all__ = [
    "AutoMotionV8Engine",
    "infer_domain_from_text",
]
