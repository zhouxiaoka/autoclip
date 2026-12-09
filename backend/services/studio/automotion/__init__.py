"""AutoMotion v8 — Content-Adaptive Visual Journalism & Self-Iterating Motion Engine."""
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
    "AutoMotionV8Engine",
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
]


def __getattr__(name: str) -> Any:
    if name == "AutoMotionV8Engine":
        from backend.services.studio.automotion.pipeline import AutoMotionV8Engine

        return AutoMotionV8Engine
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
