"""Lightweight memory-pressure guard for local Windows/macOS dual-load protection."""
from __future__ import annotations

import os
import subprocess
import sys

LOW_AVAILABLE_RAM_MB = 3072  # 3 GiB free RAM floor before throttling local workers


def available_memory_mb() -> int | None:
    """Return currently available system RAM in MiB, or None if unavailable (fail-open)."""
    try:
        import psutil
        return int(psutil.virtual_memory().available // (1024 * 1024))
    except Exception:  # noqa: BLE001
        return None


def total_memory_mb() -> int | None:
    """Return total installed system RAM in MiB, or None if unavailable."""
    try:
        import psutil
        return int(psutil.virtual_memory().total // (1024 * 1024))
    except Exception:  # noqa: BLE001
        return None


def is_memory_constrained(*, threshold_mb: int = LOW_AVAILABLE_RAM_MB) -> bool:
    """True when available system RAM is below threshold_mb (e.g. Windows Whisper + Ollama)."""
    avail = available_memory_mb()
    if avail is not None and avail < threshold_mb:
        return True
    # Conservative guard for <=8 GiB Windows laptops running local models
    if sys.platform == "win32":
        total = total_memory_mb()
        if total is not None and total <= 8192:
            return True
    return False


def _macos_performance_core_count() -> int | None:
    """Return Apple Silicon performance-core count, or None when unavailable.

    ``os.cpu_count()`` on Apple Silicon also counts efficiency cores; Whisper's
    CTranslate2 CPU path benefits from the performance-core count as a ceiling.
    """
    if sys.platform != "darwin":
        return None
    try:
        out = subprocess.check_output(
            ["sysctl", "-n", "hw.perflevel0.physicalcpu"],
            text=True,
            encoding="utf-8",
            stdin=subprocess.DEVNULL,
            timeout=2,
            stderr=subprocess.DEVNULL,
        ).strip()
        count = int(out)
        return count if count > 0 else None
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def recommended_whisper_cpu_threads() -> int:
    """Choose safe Whisper CPU thread count.

    Clamp to 1 under memory pressure to avoid OOM. ``AUTOCLIP_WHISPER_CPU_THREADS``
    lets users tune the value without a new release; otherwise use Apple Silicon
    performance cores on macOS and a small ceiling elsewhere.
    """
    if is_memory_constrained():
        return 1
    override = os.getenv("AUTOCLIP_WHISPER_CPU_THREADS", "").strip()
    if override:
        try:
            threads = int(override)
        except ValueError:
            threads = 0
        if threads > 0:
            return threads
    cpu_count = os.cpu_count() or 1
    if sys.platform == "darwin":
        perf_cores = _macos_performance_core_count()
        if perf_cores:
            return max(1, min(perf_cores, cpu_count))
    return max(1, min(4, cpu_count))
