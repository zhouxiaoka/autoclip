"""Coarse, privacy-safe hardware tier detection for anonymous telemetry and low-spec guards.

Never collects serial numbers, exact CPU/GPU model strings, or machine IDs.
Outputs only discrete buckets (`ram_tier`, `gpu_tier`, `low_spec`) so we can:
  1. Correlate timeout/restart rates with low-RAM / CPU-only laptops in PostHog.
  2. Avoid auto-recommending heavy (>=7B) local Ollama models on <=8GB machines.
  3. Cap automatic first-pass renders to Top 3 clips on <=8GB machines.
"""
from __future__ import annotations

import contextlib
import os
import platform
import re
from functools import lru_cache
from typing import Literal, TypedDict

RamTier = Literal["<=8gb", "16gb", "32gb+", "unknown"]
GpuTier = Literal["apple_silicon", "discrete", "integrated", "cpu_only", "unknown"]


class HardwareProfile(TypedDict):
    ram_tier: RamTier
    gpu_tier: GpuTier
    low_spec: bool


# Match explicit parameter sizes like :7b, -8b, 14b, 32b, 70b, 3.8b, 1.5b
_PARAM_SIZE_RE = re.compile(r"(?:^|[:\-_/])(?:e)?(\d+(?:\.\d+)?)b(?:$|[:\-_/])", re.IGNORECASE)
_COMPACT_TOKENS = ("0.5b", "1b", "1.5b", "1.7b", "2b", "3b", "3.8b", "4b", "mini", "tiny", "nano", "e2b", "e4b")
# Untagged `:latest` (or bare tag) defaults for popular families are 7B–8B+, which OOM on <=8GB RAM.
_HEAVY_UNTAGGED_PREFIXES = ("llama3:", "llama3.1:", "qwen2.5:", "qwen3:", "deepseek", "mistral:", "mixtral:", "gemma2:", "gemma3:", "codellama:")


def _ram_tier_from_bytes(total_bytes: int | None) -> RamTier:
    if not total_bytes or total_bytes <= 0:
        return "unknown"
    gib = total_bytes / (1024 ** 3)
    # 8GB Windows laptops often report 7.6–8.0 GiB; leave headroom up to 9.5 GiB.
    if gib <= 9.5:
        return "<=8gb"
    if gib <= 18.5:
        return "16gb"
    return "32gb+"


def _detect_ram_tier() -> RamTier:
    with contextlib.suppress(Exception):
        import psutil
        return _ram_tier_from_bytes(int(psutil.virtual_memory().total))
    with contextlib.suppress(Exception):
        page_size = os.sysconf("SC_PAGE_SIZE")
        pages = os.sysconf("SC_PHYS_PAGES")
        if page_size > 0 and pages > 0:
            return _ram_tier_from_bytes(int(page_size * pages))
    return "unknown"


def _detect_gpu_tier() -> GpuTier:
    system = platform.system().lower()
    machine = platform.machine().lower()
    if system == "darwin" and machine in ("arm64", "aarch64"):
        return "apple_silicon"
    with contextlib.suppress(Exception):
        from backend.services.studio import video
        enc = str(video.encoder() or "").lower()
        if "nvenc" in enc or "amf" in enc:
            return "discrete"
        if "qsv" in enc or "videotoolbox" in enc or "vaapi" in enc:
            return "integrated"
        if "libx264" in enc:
            return "cpu_only"
    return "unknown"


@lru_cache(maxsize=1)
def _cached_profile() -> HardwareProfile:
    ram_tier = _detect_ram_tier()
    gpu_tier = _detect_gpu_tier()
    return {
        "ram_tier": ram_tier,
        "gpu_tier": gpu_tier,
        "low_spec": ram_tier == "<=8gb",
    }


def detect() -> HardwareProfile:
    """Return coarse hardware profile; honors AUTOCLIP_LOW_SPEC=1|0 for testing/override."""
    base = dict(_cached_profile())
    override = os.getenv("AUTOCLIP_LOW_SPEC", "").strip().lower()
    if override in ("1", "true", "yes", "on"):
        base["low_spec"] = True
    elif override in ("0", "false", "no", "off"):
        base["low_spec"] = False
    return base  # type: ignore[return-value]


def is_low_spec() -> bool:
    return bool(detect()["low_spec"])


def ollama_model_fits_low_spec(model_name: str) -> bool:
    """True when a local Ollama model tag is compact enough (<=4.5B) to run safely on <=8GB RAM."""
    lower = (model_name or "").strip().lower()
    if not lower:
        return False
    match = _PARAM_SIZE_RE.search(lower)
    if match:
        try:
            params_b = float(match.group(1))
            return params_b <= 4.5
        except ValueError:
            pass
    if any(tok in lower for tok in _COMPACT_TOKENS):
        return True
    if lower.endswith(":latest") and any(lower.startswith(prefix) for prefix in _HEAVY_UNTAGGED_PREFIXES):
        return False
    if ":" not in lower and any(lower.startswith(prefix.rstrip(":")) for prefix in _HEAVY_UNTAGGED_PREFIXES):
        return False
    return False
