"""Block 5: `clean_face_cut` — Pure face punch-in (1.05x-1.10x) + Face-First Sacred Window guardrail."""
from __future__ import annotations

from backend.services.studio.automotion.v10.registry import (
    BlockContext,
    BlockSpec,
    LayerArtifact,
    VisualBlock,
    register_block,
)


@register_block
class CleanFaceCutBlock(VisualBlock):
    name = "clean_face_cut"
    supported_aspects = ("16:9", "9:16")
    requires_asr = False
    face_safety_mode = "sacred_face_only"
    cost_tier = "free_local"

    def render(self, ctx: BlockContext, spec: BlockSpec) -> LayerArtifact:
        zoom = float(spec.params.get("zoom", 1.07))
        zoom = max(1.04, min(1.12, zoom))
        fb = ctx.signals.face_box_in_window(spec.start, spec.end)
        cx = fb.cx if fb else 0.5
        cy = fb.cy if fb else 0.42
        return LayerArtifact(
            kind=self.name,
            start=spec.start,
            end=spec.end,
            mode="camera_zoom",
            zoom=zoom,
            sfx_cue=None,
            meta={"anchor_cx": round(cx, 3), "anchor_cy": round(cy, 3), "sacred_face": True},
        )
