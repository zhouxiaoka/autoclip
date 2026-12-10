"""Pluggable ``VideoGenProvider`` ABC and ``VideoGenRegistry`` (zero vendor branches)."""
from __future__ import annotations

from abc import ABC, abstractmethod
import os
from pathlib import Path
import time
import uuid
from typing import Any

from backend.services.video_gen.contracts import (
    VideoArtifact,
    VideoCostEstimate,
    VideoGenCapabilities,
    VideoGenRequest,
    VideoModelInfo,
    VideoProviderNotConfiguredError,
    VideoTaskFailedError,
    VideoTaskHandle,
    VideoTaskStatus,
    VideoTaskTimeoutError,
)


class VideoGenProvider(ABC):
    """Unified adapter contract for any external or local video-generation backend.

    Adding a new provider (e.g. Metaso, Dreamina, Kling, Veo, Runway) requires only
    subclassing ``VideoGenProvider`` and registering it via ``@register_video_provider``.
    """

    provider_id: str = ""
    display_name: str = ""
    default_model: str = ""
    priority: int = 100  # lower value = higher auto-selection priority
    capabilities: VideoGenCapabilities = VideoGenCapabilities()

    @abstractmethod
    def is_configured(self) -> bool:
        """Return True when required credentials/runtime for this provider are present."""

    @abstractmethod
    def list_models(self) -> list[VideoModelInfo]:
        """Return models available from this provider."""

    def estimate_cost(self, req: VideoGenRequest) -> VideoCostEstimate | None:
        """Optional pre-flight cost estimate; return None when unsupported."""
        del req
        return None

    def get_balance(self) -> float | None:
        """Optional current account credit balance; return None when unsupported."""
        return None

    @abstractmethod
    def submit(self, req: VideoGenRequest) -> VideoTaskHandle:
        """Submit an async video generation job and return its handle."""

    @abstractmethod
    def poll(self, handle: VideoTaskHandle) -> VideoTaskStatus:
        """Poll a submitted task once and return normalized state."""

    @abstractmethod
    def download(self, status: VideoTaskStatus, dest: Path) -> Path:
        """Download the completed video bytes into ``dest``."""

    def generate(
        self,
        req: VideoGenRequest,
        dest: Path,
        *,
        poll_interval_sec: float = 4.0,
        timeout_sec: float = 300.0,
    ) -> VideoArtifact:
        """Template workflow: submit -> poll -> atomic download -> VideoArtifact."""
        t0 = time.monotonic()
        bal_before = self._safe_balance()
        handle = self.submit(req)
        deadline = t0 + max(1.0, float(timeout_sec))
        status: VideoTaskStatus | None = None

        while True:
            status = self.poll(handle)
            if status.state == "succeeded":
                break
            if status.state in ("failed", "cancelled"):
                raise VideoTaskFailedError(
                    f"[{self.provider_id}] task {handle.task_id} {status.state}: {status.error_message or 'unknown error'}"
                )
            if time.monotonic() >= deadline:
                raise VideoTaskTimeoutError(
                    f"[{self.provider_id}] task {handle.task_id} timed out after {timeout_sec:.1f}s"
                )
            time.sleep(max(0.05, float(poll_interval_sec)))

        dest_path = Path(dest)
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        part_path = dest_path.with_name(f"{dest_path.stem}.{uuid.uuid4().hex}.part.mp4")
        try:
            written = self.download(status, part_path)
            if not written.is_file() or written.stat().st_size <= 0:
                raise VideoTaskFailedError(f"[{self.provider_id}] downloaded empty artifact for {handle.task_id}")
            os.replace(written, dest_path)
        finally:
            if part_path.exists():
                part_path.unlink(missing_ok=True)

        bal_after = self._safe_balance()
        credits_used = (
            round(bal_before - bal_after, 4)
            if (bal_before is not None and bal_after is not None and bal_before >= bal_after)
            else None
        )
        return VideoArtifact(
            path=dest_path,
            provider_id=self.provider_id,
            model_id=handle.model_id,
            task_id=handle.task_id,
            duration_sec=float(req.duration_sec),
            ratio=req.ratio,
            resolution=req.resolution,
            cached=False,
            latency_sec=round(time.monotonic() - t0, 2),
            credits_used=credits_used,
        )

    def _safe_balance(self) -> float | None:
        try:
            return self.get_balance()
        except Exception:  # noqa: BLE001 - balance telemetry is best-effort
            return None

    def describe(self) -> dict[str, Any]:
        return {
            "provider_id": self.provider_id,
            "display_name": self.display_name,
            "default_model": self.default_model,
            "priority": self.priority,
            "configured": self.is_configured(),
            "capabilities": {
                "supports_text_to_video": self.capabilities.supports_text_to_video,
                "supports_first_frame": self.capabilities.supports_first_frame,
                "supports_last_frame": self.capabilities.supports_last_frame,
                "supports_reference_images": self.capabilities.supports_reference_images,
                "supports_reference_video": self.capabilities.supports_reference_video,
                "supports_reference_audio": self.capabilities.supports_reference_audio,
                "supports_audio_toggle": self.capabilities.supports_audio_toggle,
                "supports_cost_estimate": self.capabilities.supports_cost_estimate,
                "max_duration_sec": self.capabilities.max_duration_sec,
            },
        }


class VideoGenRegistry:
    """Extensible plugin registry for video-generation providers."""

    def __init__(self) -> None:
        self._providers: dict[str, VideoGenProvider] = {}

    def register(self, provider: VideoGenProvider) -> VideoGenProvider:
        if not provider.provider_id:
            raise ValueError("VideoGenProvider.provider_id must be non-empty")
        self._providers[provider.provider_id] = provider
        return provider

    def get(self, provider_id: str) -> VideoGenProvider:
        if provider_id not in self._providers:
            raise KeyError(
                f"Unknown video provider '{provider_id}'. Registered: {sorted(self._providers)}"
            )
        return self._providers[provider_id]

    def list_providers(self) -> list[VideoGenProvider]:
        return sorted(self._providers.values(), key=lambda p: (p.priority, p.provider_id))

    def list_configured(self) -> list[VideoGenProvider]:
        return [p for p in self.list_providers() if p.is_configured()]

    def list_metadata(self) -> list[dict[str, Any]]:
        return [p.describe() for p in self.list_providers()]

    def resolve(self, provider_id: str | None = None) -> VideoGenProvider:
        """Resolve an explicit provider or auto-select the highest-priority configured one."""
        if provider_id and provider_id != "auto":
            provider = self.get(provider_id)
            if not provider.is_configured():
                raise VideoProviderNotConfiguredError(
                    f"Video provider '{provider_id}' is registered but not configured"
                )
            return provider
        configured = self.list_configured()
        if not configured:
            raise VideoProviderNotConfiguredError(
                "No video-generation provider is currently configured"
            )
        return configured[0]


GLOBAL_VIDEO_GEN_REGISTRY = VideoGenRegistry()


def register_video_provider(cls: type[VideoGenProvider]) -> type[VideoGenProvider]:
    GLOBAL_VIDEO_GEN_REGISTRY.register(cls())
    return cls
