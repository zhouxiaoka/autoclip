"""Layer 2: Pluggable `VisualBlock` Registry with unified `render(ctx, spec) -> LayerArtifact` contract."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from backend.services.studio.automotion.v10.profile import GenreProfile
from backend.services.studio.automotion.v10.signals import TimelineSignals

AspectMode = Literal["16:9", "9:16", "1:1"]
FaceSafetyMode = Literal["avoid_face_bbox", "sacred_face_only", "full_frame_replace"]
CostTier = Literal["free_local", "free_stock", "paid_gen"]
ArtifactMode = Literal["overlay_png", "overlay_video", "replace_video", "camera_zoom"]


@dataclass
class BlockContext:
    width: int
    height: int
    aspect: AspectMode
    fps: float
    signals: TimelineSignals
    profile: GenreProfile
    source_video: Path
    work_dir: Path


@dataclass
class BlockSpec:
    kind: str
    start: float
    end: float
    params: dict[str, Any] = field(default_factory=dict)
    j_cut_lead_sec: float = 0.0
    l_cut_lag_sec: float = 0.0

    @property
    def duration(self) -> float:
        return max(0.1, self.end - self.start)


@dataclass
class LayerArtifact:
    kind: str
    start: float
    end: float
    mode: ArtifactMode
    path: Path | None = None
    x: int = 0
    y: int = 0
    w: int = 0
    h: int = 0
    zoom: float = 1.0
    luma_delta: float = 0.0
    sfx_cue: str | None = None
    meta: dict[str, Any] = field(default_factory=dict)


class VisualBlock(ABC):
    """Unified plugin contract for every orthogonal visual building block."""

    name: str = ""
    supported_aspects: tuple[AspectMode, ...] = ("16:9", "9:16")
    requires_asr: bool = False
    face_safety_mode: FaceSafetyMode = "avoid_face_bbox"
    cost_tier: CostTier = "free_local"

    def supports(self, ctx: BlockContext) -> bool:
        if ctx.aspect not in self.supported_aspects:
            return False
        if self.requires_asr and not ctx.signals.asr_cues:
            return False
        return True

    @abstractmethod
    def render(self, ctx: BlockContext, spec: BlockSpec) -> LayerArtifact:
        """Render a deterministic visual layer artifact for the given time window."""


class BlockRegistry:
    """Plugin registry for orthogonal visual blocks (zero orchestrator if/else)."""

    def __init__(self) -> None:
        self._blocks: dict[str, VisualBlock] = {}

    def register(self, block: VisualBlock) -> VisualBlock:
        if not block.name:
            raise ValueError("VisualBlock.name must be non-empty")
        self._blocks[block.name] = block
        return block

    def get(self, name: str) -> VisualBlock:
        if name not in self._blocks:
            raise KeyError(f"Unknown VisualBlock '{name}'. Registered: {sorted(self._blocks)}")
        return self._blocks[name]

    def list_metadata(self) -> list[dict[str, Any]]:
        return [
            {
                "name": b.name,
                "supported_aspects": list(b.supported_aspects),
                "requires_asr": b.requires_asr,
                "face_safety_mode": b.face_safety_mode,
                "cost_tier": b.cost_tier,
            }
            for b in self._blocks.values()
        ]


GLOBAL_BLOCK_REGISTRY = BlockRegistry()


def register_block(cls: type[VisualBlock]) -> type[VisualBlock]:
    GLOBAL_BLOCK_REGISTRY.register(cls())
    return cls
