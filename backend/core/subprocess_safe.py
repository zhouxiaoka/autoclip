"""Safe subprocess execution helpers enforcing explicit timeouts and non-interactive stdin.

Prevents silent worker hangs on corrupt media streams or interactive prompts (e.g. ffmpeg
waiting on stdin) and suppresses transient console windows on Windows desktop builds.
"""
from __future__ import annotations

import subprocess
import sys
from collections.abc import Sequence
from typing import Any


def run_subprocess(
    cmd: Sequence[Any],
    *,
    timeout: float,
    stdin: Any = subprocess.DEVNULL,
    check: bool = False,
    **kwargs: Any,
) -> subprocess.CompletedProcess[Any]:
    """Run a subprocess with a mandatory positive timeout and non-interactive stdin by default."""
    if timeout is None or timeout <= 0:
        raise ValueError(f"run_subprocess requires a positive timeout, got {timeout!r}")
    if sys.platform == "win32" and "creationflags" not in kwargs:
        create_no_window = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        if create_no_window:
            kwargs["creationflags"] = create_no_window
    return subprocess.run(cmd, timeout=timeout, stdin=stdin, check=check, **kwargs)
