"""Pluggable multi-provider video generation kernel (zero vendor lock-in, pure stdlib)."""
from __future__ import annotations

from backend.services.video_gen.contracts import (
    MediaInputRef,
    VideoArtifact,
    VideoAspectRatio,
    VideoBudgetExceededError,
    VideoCostEstimate,
    VideoGenCapabilities,
    VideoGenError,
    VideoGenRequest,
    VideoModelInfo,
    VideoProviderNotConfiguredError,
    VideoTaskFailedError,
    VideoTaskHandle,
    VideoTaskState,
    VideoTaskStatus,
    VideoTaskTimeoutError,
)
from backend.services.video_gen.registry import (
    GLOBAL_VIDEO_GEN_REGISTRY,
    VideoGenProvider,
    VideoGenRegistry,
    register_video_provider,
)
from backend.services.video_gen.router import (
    VideoGenBudgetPolicy,
    VideoGenRouter,
    compute_video_cache_key,
)

__all__ = [
    "GLOBAL_VIDEO_GEN_REGISTRY",
    "MediaInputRef",
    "VideoArtifact",
    "VideoAspectRatio",
    "VideoBudgetExceededError",
    "VideoCostEstimate",
    "VideoGenBudgetPolicy",
    "VideoGenCapabilities",
    "VideoGenError",
    "VideoGenProvider",
    "VideoGenRegistry",
    "VideoGenRequest",
    "VideoGenRouter",
    "VideoModelInfo",
    "VideoProviderNotConfiguredError",
    "VideoTaskFailedError",
    "VideoTaskHandle",
    "VideoTaskState",
    "VideoTaskStatus",
    "VideoTaskTimeoutError",
    "compute_video_cache_key",
    "register_video_provider",
]
