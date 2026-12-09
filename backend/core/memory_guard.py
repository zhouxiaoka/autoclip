"""Lightweight memory-pressure guard for local Windows/macOS dual-load protection."""
from __future__ import annotations

import os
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


def recommended_whisper_cpu_threads() -> int:
    """Choose safe Whisper CPU thread count: clamp to 1 under memory pressure to avoid OOM."""
    if is_memory_constrained():
        return 1
    return min(2, os.cpu_count() or 1)
