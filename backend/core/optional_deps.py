"""Safe loader for optional native C-extension dependencies.

Portable Windows/macOS runtimes can fail to import native wheels (`numpy`, `cv2`,
`webrtcvad`, `playwright`, `faster_whisper`, etc.) with `OSError`, `RuntimeError`,
or `AttributeError` rather than `ImportError` (e.g., broken DLL / OpenBLAS / amfid
checks, or a partially initialized module left in `sys.modules`).

Always use `safe_import_optional()` instead of bare `try: import <ext> except ImportError:`
on optional native paths so degraded environments fall back cleanly without crashing
the clipping pipeline.
"""
from __future__ import annotations

import builtins
import logging
import threading
from typing import Any

logger = logging.getLogger(__name__)

NATIVE_OPTIONAL_MODULES = frozenset({
    "numpy",
    "cv2",
    "webrtcvad",
    "playwright",
    "faster_whisper",
    "onnxruntime",
    "torch",
    "scipy",
})

OPTIONAL_IMPORT_ERRORS = (ImportError, OSError, RuntimeError, AttributeError)

_warned_lock = threading.Lock()
_warned_failures: set[tuple[str, str]] = set()


def _log_once(module_name: str, exc: BaseException, reason: str) -> None:
    key = (module_name, type(exc).__name__)
    with _warned_lock:
        if key in _warned_failures:
            return
        _warned_failures.add(key)
    ctx = f" ({reason})" if reason else ""
    if isinstance(exc, ImportError):
        logger.debug("Optional native module %s unavailable%s: %s", module_name, ctx, exc)
    else:
        logger.warning(
            "Optional native module %s failed to initialize%s (%s: %s); degrading gracefully",
            module_name,
            ctx,
            type(exc).__name__,
            exc,
        )


def safe_import_optional(
    module_name: str,
    *,
    attr: str | None = None,
    reason: str = "",
) -> Any | None:
    """Import an optional native module (or one of its attributes), returning None on load/init failure.

    Does not cache failures so on-demand runtime installers (e.g. OpenCV / Playwright / Whisper)
    become available immediately after installation without restarting the backend.
    """
    try:
        mod = builtins.__import__(module_name, fromlist=["_"])
        if attr is not None:
            return getattr(mod, attr)
        return mod
    except OPTIONAL_IMPORT_ERRORS as exc:
        _log_once(module_name, exc, reason)
        return None


def reset_optional_import_warnings() -> None:
    """Test helper: clear once-per-process warning deduplication state."""
    with _warned_lock:
        _warned_failures.clear()
