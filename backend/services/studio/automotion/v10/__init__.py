"""AutoMotion v10: 4-Layer Extensible Minimalist Plugin Kernel.

Strict portable-Python contract: zero top-level ``numpy``, ``PIL``, or ``cv2``
imports anywhere in this package; optional media dependencies are lazily loaded
inside runtime methods so portable Python fails safe cleanly.
"""
from __future__ import annotations

from backend.services.studio.automotion.v10.engine import (
    AutoMotionV10Engine,
    AutoMotionV10RunResult,
)
from backend.services.studio.automotion.v10.orchestrator import (
    AutoMotionOrchestrator,
    OrchestrationPlan,
)
from backend.services.studio.automotion.v10.profile import (
    GenreProfile,
    ProfileRegistry,
    SoftRange,
)
from backend.services.studio.automotion.v10.registry import (
    GLOBAL_BLOCK_REGISTRY,
    BlockContext,
    BlockRegistry,
    BlockSpec,
    LayerArtifact,
    VisualBlock,
    register_block,
)
from backend.services.studio.automotion.v10.signals import (
    AsrCue,
    AudioPeak,
    CameraCut,
    FaceBox,
    TimelineSignals,
    VisualEvent,
)

__all__ = [
    "AsrCue",
    "AudioPeak",
    "AutoMotionOrchestrator",
    "AutoMotionV10Engine",
    "AutoMotionV10RunResult",
    "BlockContext",
    "BlockRegistry",
    "BlockSpec",
    "CameraCut",
    "FaceBox",
    "GLOBAL_BLOCK_REGISTRY",
    "GenreProfile",
    "LayerArtifact",
    "OrchestrationPlan",
    "ProfileRegistry",
    "SoftRange",
    "TimelineSignals",
    "VisualBlock",
    "VisualEvent",
    "register_block",
]
