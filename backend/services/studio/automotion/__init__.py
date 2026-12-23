"""AutoMotion — Active v11 Motion Graphics & Visual Packaging Engine."""
from __future__ import annotations

from typing import Any

from backend.services.studio.automotion.contracts import (
    ArtDirectionSpec,
    AspectSource,
    CalloutDock,
    CapabilityTier,
    CaptionCue,
    CleanClipBundle,
    CognitiveArchetype,
    CognitiveCue,
    CognitivePlan,
    ColorTemperature,
    DiagnosticPatchSpec,
    FaceTrackSample,
    FootageProfile,
    GateTier,
    LayoutGrammar,
    NoiseAndTexture,
    PipelineRunResult,
    RenderedCueArtifact,
    SpeakerRole,
    SpeakerTurn,
    StageMode,
    TextureKind,
    ViolationItem,
    WordTimestamp,
)

__all__ = [
    "ArtDirectionSpec",
    "AspectSource",
    "AutoMotionV11Engine",
    "CalloutDock",
    "CapabilityTier",
    "CaptionCue",
    "CleanClipBundle",
    "CognitiveArchetype",
    "CognitiveCue",
    "CognitivePlan",
    "ColorTemperature",
    "DiagnosticPatchSpec",
    "FaceTrackSample",
    "FootageProfile",
    "GateTier",
    "LayoutGrammar",
    "NoiseAndTexture",
    "PipelineRunResult",
    "RenderedCueArtifact",
    "SpeakerRole",
    "SpeakerTurn",
    "StageMode",
    "TextureKind",
    "ViolationItem",
    "WordTimestamp",
    "prepare_ink_cutaways",
]


def __getattr__(name: str) -> Any:
    if name == "prepare_ink_cutaways":
        from .ink_bridge import prepare_ink_cutaways

        return prepare_ink_cutaways
    if name == "AutoMotionV11Engine":
        from backend.services.studio.automotion.v11.engine import AutoMotionV11Engine

        return AutoMotionV11Engine
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
