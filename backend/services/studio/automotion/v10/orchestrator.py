"""Minimalist Zero-Branch Orchestrator for AutoMotion v10."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from backend.services.studio.automotion.v10.profile import GenreProfile
from backend.services.studio.automotion.v10.registry import (
    GLOBAL_BLOCK_REGISTRY,
    BlockContext,
    BlockRegistry,
    BlockSpec,
    LayerArtifact,
)
from backend.services.studio.automotion.v10.signals import TimelineSignals


@dataclass
class OrchestrationPlan:
    profile_id: str
    accepted_specs: list[BlockSpec]
    guardrail_log: list[dict[str, Any]]
    broll_share: float
    sfx_budget_used: int


class AutoMotionOrchestrator:
    """Profile-driven, plugin-based timeline orchestrator (zero genre if/else)."""

    def __init__(self, registry: BlockRegistry | None = None):
        self.registry = registry or GLOBAL_BLOCK_REGISTRY

    def plan(
        self,
        profile: GenreProfile,
        signals: TimelineSignals,
        proposed_specs: list[BlockSpec],
        *,
        aspect: str = "16:9",
    ) -> OrchestrationPlan:
        accepted: list[BlockSpec] = []
        log: list[dict[str, Any]] = []
        broll_sec = 0.0
        broll_cap = (
            profile.single_camera_broll_cap
            if signals.is_single_camera_static
            else profile.broll_max_share
        )
        max_broll_sec = signals.duration_sec * broll_cap
        max_interventions = max(1, int(round(profile.max_interventions_per_45s * (signals.duration_sec / 45.0))))

        for raw in sorted(proposed_specs, key=lambda s: s.start):
            if len(accepted) >= max_interventions:
                log.append({"kind": raw.kind, "start": raw.start, "action": "dropped_max_interventions"})
                continue

            block = self.registry.get(raw.kind)
            if aspect not in block.supported_aspects:
                log.append({"kind": raw.kind, "start": raw.start, "action": "dropped_aspect_unsupported"})
                continue

            start, end = raw.start, min(raw.end, signals.duration_sec)
            if profile.cut_timing_mode == "pause_snap":
                snapped = signals.nearest_pause(start, max_dist_sec=0.45)
                if snapped is not None and snapped < end - 0.8:
                    start = snapped
            elif profile.cut_timing_mode == "j_l_cut_breath":
                lead_sec = profile.j_cut_lead_range_ms.midpoint / 1000.0
                start = max(0.2, start - lead_sec)

            if end - start < 0.8:
                continue

            if accepted and start < accepted[-1].end + 0.4:
                log.append({"kind": raw.kind, "start": round(start, 2), "action": "dropped_overlap"})
                continue

            # Hard Guardrail 1: Face-First Sacred Window
            if (
                profile.face_first_sacred_enabled
                and raw.kind != "clean_face_cut"
                and signals.overlaps_sacred_window(start, end)
            ):
                accepted.append(
                    BlockSpec(
                        kind="clean_face_cut",
                        start=round(start, 2),
                        end=round(end, 2),
                        params={"zoom": 1.07},
                    )
                )
                log.append({
                    "kind": raw.kind,
                    "start": round(start, 2),
                    "action": "downgraded_to_clean_face_cut_sacred_window",
                })
                continue

            # Hard Guardrail 2: Genre B-Roll gate, single-camera throttling & missing B-Roll asset guard
            if raw.kind == "dynamic_broll":
                if not profile.allow_generative_broll or max_broll_sec <= 0.0:
                    log.append({"kind": raw.kind, "start": round(start, 2), "action": "skipped_profile_broll_disabled"})
                    continue
                broll_path = raw.params.get("broll_path")
                if not broll_path:
                    log.append({"kind": raw.kind, "start": round(start, 2), "action": "skipped_no_broll_source"})
                    continue
                if broll_sec + (end - start) > max_broll_sec:
                    log.append({
                        "kind": raw.kind,
                        "start": round(start, 2),
                        "action": "throttled_broll_cap",
                        "is_single_camera_static": signals.is_single_camera_static,
                        "cap_share": broll_cap,
                    })
                    continue
                broll_sec += (end - start)

            accepted.append(
                BlockSpec(
                    kind=raw.kind,
                    start=round(start, 2),
                    end=round(end, 2),
                    params=dict(raw.params),
                )
            )

        return OrchestrationPlan(
            profile_id=profile.id,
            accepted_specs=accepted,
            guardrail_log=log,
            broll_share=round(broll_sec / max(1.0, signals.duration_sec), 3),
            sfx_budget_used=0,
        )

    def render_artifacts(
        self,
        ctx: BlockContext,
        plan: OrchestrationPlan,
    ) -> list[LayerArtifact]:
        artifacts: list[LayerArtifact] = []
        sfx_used = 0
        max_sfx = min(5, ctx.profile.max_sfx_per_45s)

        for spec in plan.accepted_specs:
            block = self.registry.get(spec.kind)
            artifact = block.render(ctx, spec)
            if artifact.sfx_cue:
                if sfx_used < max_sfx:
                    sfx_used += 1
                else:
                    artifact.sfx_cue = None
            artifacts.append(artifact)

        plan.sfx_budget_used = sfx_used
        return artifacts
