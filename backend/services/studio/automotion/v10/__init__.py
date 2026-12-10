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
from backend.services.studio.automotion.v10.semantic_director import (
    ConcreteBrollProposal,
    LightingProfile,
    SpokenMetric,
    build_grounded_data_motion_spec,
    extract_spoken_metrics,
    has_banned_abstract_cliche,
    infer_lighting_profile,
    propose_semantic_broll,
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
    "GLOBAL_BLOCK_REGISTRY",
    "AsrCue",
    "AudioPeak",
    "AutoMotionOrchestrator",
    "AutoMotionV10Engine",
    "AutoMotionV10RunResult",
    "BlockContext",
    "BlockRegistry",
    "BlockSpec",
    "CameraCut",
    "ConcreteBrollProposal",
    "FaceBox",
    "GenreProfile",
    "LayerArtifact",
    "LightingProfile",
    "OrchestrationPlan",
    "ProfileRegistry",
    "SoftRange",
    "SpokenMetric",
    "TimelineSignals",
    "VisualBlock",
    "VisualEvent",
    "build_grounded_data_motion_spec",
    "extract_spoken_metrics",
    "has_banned_abstract_cliche",
    "infer_lighting_profile",
    "propose_semantic_broll",
    "register_block",
]
