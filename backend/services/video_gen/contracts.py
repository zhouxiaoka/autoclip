"""Provider-agnostic contracts for pluggable video-generation backends.

Strict portable-Python contract: pure stdlib only (zero numpy/PIL/cv2 imports).
No vendor-specific fields or branches belong in this module.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

VideoAspectRatio = Literal["16:9", "9:16", "1:1", "4:3", "3:4", "21:9", "adaptive"]
VideoTaskState = Literal["queued", "running", "succeeded", "failed", "cancelled"]
MediaRole = Literal[
    "first_frame",
    "last_frame",
    "reference_image",
    "reference_video",
    "reference_audio",
]


class VideoGenError(RuntimeError):
    """Base error for pluggable video-generation providers."""


class VideoProviderNotConfiguredError(VideoGenError):
    """Raised when no configured video provider is available for a request."""


class VideoBudgetExceededError(VideoGenError):
    """Raised when a paid generation call is blocked by budget or opt-in policy."""


class VideoTaskFailedError(VideoGenError):
    """Raised when a remote video generation task terminates with failure/cancellation."""


class VideoTaskTimeoutError(VideoGenError):
    """Raised when polling a remote video generation task exceeds timeout."""


@dataclass(frozen=True)
class MediaInputRef:
    """Normalized multimodal reference input (image, video, or audio)."""

    kind: Literal["image", "video", "audio"]
    source: str  # public HTTP(S) URL, data URI, or provider-native handle
    role: MediaRole = "reference_image"


@dataclass(frozen=True)
class VideoGenCapabilities:
    """Declarative capability flags advertised by a VideoGenProvider."""

    supports_text_to_video: bool = True
    supports_first_frame: bool = False
    supports_last_frame: bool = False
    supports_reference_images: bool = False
    supports_reference_video: bool = False
    supports_reference_audio: bool = False
    supports_audio_toggle: bool = False
    supports_cost_estimate: bool = False
    max_duration_sec: int = 10


@dataclass(frozen=True)
class VideoModelInfo:
    """Metadata describing one model offered by a provider."""

    model_id: str
    provider_id: str
    display_name: str
    resolutions: tuple[str, ...] = ("720p", "1080p")
    min_duration_sec: int = 4
    max_duration_sec: int = 15


@dataclass
class VideoGenRequest:
    """Unified, vendor-neutral video generation request."""

    prompt: str
    model: str | None = None
    duration_sec: int = 5
    ratio: VideoAspectRatio = "16:9"
    resolution: str = "768p"
    generate_audio: bool = False
    fast_mode: bool = False
    media_inputs: list[MediaInputRef] = field(default_factory=list)
    extra_params: dict[str, Any] = field(default_factory=dict)
    idempotency_key: str | None = None

    def __post_init__(self) -> None:
        self.prompt = str(self.prompt or "").strip()
        if not self.prompt:
            raise ValueError("VideoGenRequest.prompt must be non-empty")
        if self.duration_sec < 1:
            raise ValueError("VideoGenRequest.duration_sec must be >= 1")


@dataclass(frozen=True)
class VideoCostEstimate:
    """Optional pre-flight cost estimate returned by a provider."""

    credits: float | None
    currency: str = "credits"
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class VideoTaskHandle:
    """Opaque async job handle returned by ``VideoGenProvider.submit``."""

    provider_id: str
    task_id: str
    model_id: str
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class VideoTaskStatus:
    """Normalized polling snapshot for an async video generation job."""

    provider_id: str
    task_id: str
    state: VideoTaskState
    download_url: str = ""
    error_message: str = ""
    progress: float | None = None
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class VideoArtifact:
    """Delivered local video file produced (or retrieved from cache) by a provider."""

    path: Path
    provider_id: str
    model_id: str
    task_id: str
    duration_sec: float
    ratio: str
    resolution: str
    cached: bool = False
    latency_sec: float = 0.0
    credits_used: float | None = None
