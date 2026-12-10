"""Provider-agnostic VideoGenRouter with deterministic disk caching & budget guardrails."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import logging
import math
from pathlib import Path
import threading
from typing import Any

from backend.core.file_lock import ProcessLock
from backend.services.video_gen.contracts import (
    VideoArtifact,
    VideoBudgetExceededError,
    VideoGenRequest,
)
from backend.services.video_gen.registry import (
    GLOBAL_VIDEO_GEN_REGISTRY,
    VideoGenProvider,
    VideoGenRegistry,
)

logger = logging.getLogger(__name__)
_KEY_LOCKS_GUARD = threading.Lock()
_KEY_LOCKS: dict[str, threading.Lock] = {}


def _thread_lock_for(lock_key: str) -> threading.Lock:
    with _KEY_LOCKS_GUARD:
        lock = _KEY_LOCKS.get(lock_key)
        if lock is None:
            lock = threading.Lock()
            _KEY_LOCKS[lock_key] = lock
        return lock


@dataclass(frozen=True)
class VideoGenBudgetPolicy:
    """Explicit opt-in & per-request cost guardrails (defaults to 0 paid calls)."""

    allow_paid_calls: bool = False
    max_credits_per_request: float | None = None


def compute_video_cache_key(
    provider_id: str,
    model_id: str,
    req: VideoGenRequest,
) -> str:
    """Deterministic SHA-256 cache key so identical prompts never double-spend credits."""
    payload: dict[str, Any] = {
        "provider_id": provider_id,
        "model_id": model_id,
        "prompt": req.prompt,
        "duration_sec": req.duration_sec,
        "ratio": req.ratio,
        "resolution": req.resolution.lower(),
        "generate_audio": bool(req.generate_audio),
        "fast_mode": bool(req.fast_mode),
        "media_inputs": [
            {"kind": m.kind, "role": m.role, "source": m.source}
            for m in req.media_inputs
        ],
        "extra_params": req.extra_params,
    }
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


class VideoGenRouter:
    """Unified multi-provider video generation router (zero vendor-specific logic)."""

    def __init__(
        self,
        *,
        registry: VideoGenRegistry | None = None,
        default_cache_dir: Path | None = None,
    ) -> None:
        self.registry = registry or GLOBAL_VIDEO_GEN_REGISTRY
        self._default_cache_dir = default_cache_dir

    def _resolve_cache_dir(self, cache_dir: Path | None) -> Path:
        if cache_dir is not None:
            return Path(cache_dir)
        if self._default_cache_dir is not None:
            return self._default_cache_dir
        from backend.core.path_utils import get_data_directory

        return get_data_directory() / "cache" / "video_gen"

    def generate_cached(
        self,
        req: VideoGenRequest,
        *,
        provider_id: str | None = None,
        cache_dir: Path | None = None,
        budget: VideoGenBudgetPolicy | None = None,
        poll_interval_sec: float = 4.0,
        timeout_sec: float = 300.0,
    ) -> VideoArtifact:
        """Resolve provider, serve from cache on hit, enforce budget policy, and generate."""
        provider: VideoGenProvider = self.registry.resolve(provider_id)
        model_id = req.model or provider.default_model
        key = compute_video_cache_key(provider.provider_id, model_id, req)
        target_dir = self._resolve_cache_dir(cache_dir)
        dest = target_dir / f"{provider.provider_id}_{key}.mp4"

        def _cached_hit() -> VideoArtifact | None:
            if dest.is_file() and dest.stat().st_size > 0:
                return VideoArtifact(
                    path=dest,
                    provider_id=provider.provider_id,
                    model_id=model_id,
                    task_id=f"cache:{key}",
                    duration_sec=float(req.duration_sec),
                    ratio=req.ratio,
                    resolution=req.resolution,
                    cached=True,
                    latency_sec=0.0,
                    credits_used=0.0,
                )
            return None

        hit = _cached_hit()
        if hit is not None:
            return hit

        policy = budget or VideoGenBudgetPolicy(allow_paid_calls=False)
        if not policy.allow_paid_calls:
            raise VideoBudgetExceededError(
                f"Paid video generation is disabled by budget policy (provider={provider.provider_id})"
            )

        target_dir.mkdir(parents=True, exist_ok=True)
        lock_file = target_dir / f".{provider.provider_id}_{key}.lock"
        tlock = _thread_lock_for(str(lock_file.resolve()))
        with tlock, ProcessLock(lambda: lock_file, timeout=max(30.0, float(timeout_sec))):
            # Re-check cache after acquiring per-key lock so concurrent callers never double-submit
            hit = _cached_hit()
            if hit is not None:
                return hit

            if policy.max_credits_per_request is not None:
                estimate = provider.estimate_cost(req)
                if (
                    estimate is None
                    or estimate.credits is None
                    or not math.isfinite(estimate.credits)
                ):
                    raise VideoBudgetExceededError(
                        f"[{provider.provider_id}] credit estimate unavailable; failing closed under max_credits_per_request={policy.max_credits_per_request}"
                    )
                if estimate.credits > policy.max_credits_per_request:
                    raise VideoBudgetExceededError(
                        f"[{provider.provider_id}] estimated cost {estimate.credits} exceeds max_credits_per_request={policy.max_credits_per_request}"
                    )

            return provider.generate(
                req,
                dest,
                poll_interval_sec=poll_interval_sec,
                timeout_sec=timeout_sec,
            )

    def try_generate_broll(
        self,
        prompt: str,
        *,
        duration_sec: int = 5,
        ratio: str = "16:9",
        resolution: str = "768p",
        provider_id: str | None = None,
        model: str | None = None,
        cache_dir: Path | None = None,
        budget: VideoGenBudgetPolicy | None = None,
    ) -> Path | None:
        """100% fail-safe B-Roll resolver for AutoMotion v10 (returns None on any error)."""
        try:
            req = VideoGenRequest(
                prompt=prompt,
                model=model,
                duration_sec=duration_sec,
                ratio=ratio,  # type: ignore[arg-type]
                resolution=resolution,
                generate_audio=False,
            )
            artifact = self.generate_cached(
                req,
                provider_id=provider_id,
                cache_dir=cache_dir,
                budget=budget,
            )
            return artifact.path
        except Exception as exc:  # noqa: BLE001 - strict fail-safe fallback to pure-local blocks
            logger.warning(
                "VideoGenRouter B-Roll generation skipped (%s: %s); falling back to pure-local blocks",
                type(exc).__name__,
                exc,
            )
            return None
