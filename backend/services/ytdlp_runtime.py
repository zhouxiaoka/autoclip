"""Independent yt-dlp hot-update channel (Wave 1 1-9).

Installs a user-writable override under ``<data_dir>/ytdlp-runtime`` using the
shared ``pip_install`` mirror-fallback & child_guard machinery, without touching
the signed desktop bundle or overwriting shared Python dependencies.

Design guarantees:
- Atomic staging + isolated subprocess import probe before activation.
- ``--no-deps --only-binary=:all:`` so only the pure-Python ``yt-dlp`` wheel is
  staged (never mutating ``urllib3`` / ``requests`` / ``certifi``).
- Automatic rollback to the previous override (or bundled ``yt-dlp``) if staging,
  verification, or swap fails.
"""
from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict, Optional

from backend.services import pip_install

logger = logging.getLogger(__name__)

YTDLP_PACKAGES = ["--no-deps", "yt-dlp"]
_VERSION_RE = re.compile(r"__version__\s*=\s*['\"]([^'\"]+)['\"]")
_PROBE_TIMEOUT_SECONDS = 15.0


def _data_dir() -> Path:
    try:
        from backend.core.desktop_config import get_desktop_data_dir
        return Path(get_desktop_data_dir())
    except Exception:  # noqa: BLE001
        return Path(os.getenv("AUTOCLIP_DATA_DIR", str(Path.home() / "Library/Application Support/AutoClip")))


def get_install_dir() -> Path:
    return _data_dir() / "ytdlp-runtime"


def _install_error_path() -> Path:
    return _data_dir() / "ytdlp-update-error.txt"


def _read_install_error() -> str:
    try:
        return _install_error_path().read_text(encoding="utf-8").strip()[:500]
    except Exception:  # noqa: BLE001
        return ""


def _write_install_error(message: str) -> None:
    try:
        path = _install_error_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text((message or "更新失败")[:500], encoding="utf-8")
    except Exception as exc:  # noqa: BLE001
        logger.warning("记录 yt-dlp 更新失败原因失败: %s", exc)


def _clear_install_error() -> None:
    try:
        _install_error_path().unlink(missing_ok=True)
    except Exception:  # noqa: BLE001
        pass


def _read_version_file(pkg_root: Path) -> Optional[str]:
    version_py = pkg_root / "yt_dlp" / "version.py"
    try:
        text = version_py.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    match = _VERSION_RE.search(text)
    return match.group(1).strip() if match else None


def installed_override_version() -> Optional[str]:
    """Version of the hot-updated yt-dlp override on disk, or None if using bundled."""
    install_dir = get_install_dir()
    if not (install_dir / "yt_dlp" / "__init__.py").is_file():
        return None
    return _read_version_file(install_dir)


def ensure_on_path() -> bool:
    """Prepend the hot-updated yt-dlp override dir to sys.path when present on disk."""
    install_dir = get_install_dir()
    if not (install_dir / "yt_dlp" / "__init__.py").is_file():
        return False
    path_str = str(install_dir)
    if path_str in sys.path:
        if sys.path[0] != path_str:
            sys.path.remove(path_str)
            sys.path.insert(0, path_str)
    else:
        sys.path.insert(0, path_str)
    return True


def current_version() -> str:
    """Version of the currently active yt_dlp module (without importing if avoidable)."""
    loaded = sys.modules.get("yt_dlp.version")
    if loaded is not None:
        ver = getattr(loaded, "__version__", "")
        if ver:
            return str(ver)
    override = installed_override_version()
    if override:
        return override
    try:
        import yt_dlp.version as yt_ver
        return str(getattr(yt_ver, "__version__", "") or "")
    except Exception:  # noqa: BLE001
        return ""


def _probe_staged_version(staging_dir: Path) -> Optional[str]:
    """Verify staged yt_dlp imports cleanly inside an isolated child process."""
    kwargs: dict[str, Any] = {
        "capture_output": True,
        "text": True,
        "timeout": _PROBE_TIMEOUT_SECONDS,
        "check": False,
    }
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    cmd = [
        sys.executable,
        "-c",
        "import sys; sys.path.insert(0, sys.argv[1]); import yt_dlp; print(yt_dlp.version.__version__)",
        str(staging_dir),
    ]
    try:
        proc = subprocess.run(cmd, **kwargs)
    except subprocess.TimeoutExpired:
        logger.warning("yt-dlp 热更新校验超时")
        return None
    if proc.returncode != 0:
        logger.warning("yt-dlp 热更新校验失败 (exit=%s): %s", proc.returncode, (proc.stderr or "")[:300])
        return None
    version = (proc.stdout or "").strip().splitlines()
    return version[-1].strip() if version else None


def _atomic_swap(staging_dir: Path, target_dir: Path) -> None:
    """Atomically replace target_dir with staging_dir, rolling back on failure."""
    target_dir.parent.mkdir(parents=True, exist_ok=True)
    backup_dir: Optional[Path] = None
    try:
        if target_dir.exists():
            backup_dir = target_dir.with_name(f"{target_dir.name}.bak-{int(time.time() * 1000)}")
            target_dir.rename(backup_dir)
        staging_dir.rename(target_dir)
    except Exception:
        if backup_dir is not None and backup_dir.exists() and not target_dir.exists():
            try:
                backup_dir.rename(target_dir)
            except OSError:
                pass
        raise
    else:
        if backup_dir is not None and backup_dir.exists():
            shutil.rmtree(backup_dir, ignore_errors=True)


# ---- Update state (for polling / settings UI) ----
_state_lock = threading.Lock()
_state: Dict[str, Any] = {
    "status": "idle",        # idle | updating | updated | error
    "progress": 0,
    "message": "",
    "log_tail": "",
    "error_code": "",
    "restart_required": False,
}


def _set_state(**kw: Any) -> None:
    with _state_lock:
        _state.update(kw)


def get_status() -> Dict[str, Any]:
    with _state_lock:
        st = dict(_state)
    override_ver = installed_override_version()
    if st["status"] != "updating" and st["status"] != "error":
        remembered = _read_install_error()
        if remembered and not override_ver:
            st["status"] = "error"
            st["message"] = remembered
    st["active_version"] = current_version()
    st["override_version"] = override_ver
    st["has_override"] = bool(override_ver)
    return st


def pip_command(target: str, index_url: Optional[str]) -> list[str]:
    return pip_install.command(YTDLP_PACKAGES, target, index_url)


def index_plan(index_url: Optional[str]) -> list[tuple[str, Optional[str]]]:
    return pip_install.index_plan(index_url)


def _stream(cmd: list[str], timeout: float, stall_timeout: float, label: str = "") -> tuple[int, list[str]]:
    progress = pip_install.PipProgress(label)
    if label:
        _set_state(message=f"正在连接{pip_install.SOURCE_NAMES.get(label, label)}…")

    def on_line(line: str, lines: list[str]) -> None:
        step = progress.feed(line)
        if step:
            _set_state(progress=step[0], message=step[1])
        _set_state(log_tail="\n".join(lines[-12:]))

    return pip_install.stream(cmd, timeout, stall_timeout, on_line, owner="ytdlp")


def _do_update(index_url: Optional[str]) -> None:
    _set_state(status="updating", progress=5, message="正在准备更新下载器…", log_tail="", error_code="")
    install_dir = get_install_dir()
    install_dir.parent.mkdir(parents=True, exist_ok=True)
    staging_dir = install_dir.with_name(f"{install_dir.name}.staging-{int(time.time() * 1000)}")
    try:
        def _run_attempt(cmd: list[str], timeout: float, stall: float, label: str) -> int:
            if staging_dir.exists():
                shutil.rmtree(staging_dir, ignore_errors=True)
            staging_dir.mkdir(parents=True, exist_ok=True)
            return _stream(cmd, timeout, stall, label=label)[0]

        code, failures = pip_install.run_plan(
            index_plan(index_url),
            lambda url: pip_command(str(staging_dir), url),
            _run_attempt,
            on_switch=lambda _old, new, _why: _set_state(
                message=f"官方源下载失败，改用{pip_install.SOURCE_NAMES.get(new, new)}…"
            ),
            what="yt-dlp 下载器",
        )
        if code == pip_install.CANCEL_EXIT:
            _set_state(status="idle", progress=0, message="更新已取消")
            logger.info("yt-dlp 热更新已取消")
            return
        if code != 0:
            message = pip_install.failure_message(code, failures, " yt-dlp ")
            _set_state(
                status="error",
                progress=0,
                message=message,
                error_code=pip_install.error_code(code, failures),
            )
            _write_install_error(message)
            logger.error("yt-dlp 热更新失败: %s", "; ".join(failures) or message)
            return

        _set_state(progress=92, message="正在校验新版本下载器…")
        staged_ver = _probe_staged_version(staging_dir)
        if not staged_ver:
            message = "下载完成，但新版本 yt-dlp 校验失败，已保留原版本。"
            _set_state(status="error", progress=0, message=message, error_code="not_usable")
            _write_install_error(message)
            return

        was_loaded = "yt_dlp" in sys.modules
        _atomic_swap(staging_dir, install_dir)
        ensure_on_path()
        _clear_install_error()
        msg = (
            f"yt-dlp 已更新至 {staged_ver}，重启 AutoClip 后生效"
            if was_loaded
            else f"yt-dlp 已更新至 {staged_ver}"
        )
        _set_state(
            status="updated",
            progress=100,
            message=msg,
            error_code="",
            restart_required=was_loaded,
        )
        logger.info("yt-dlp 热更新成功: version=%s restart_required=%s", staged_ver, was_loaded)
    except Exception as exc:  # noqa: BLE001
        logger.error("yt-dlp 热更新异常: %s", exc, exc_info=True)
        message = f"更新异常: {exc}"
        _write_install_error(message)
        _set_state(status="error", progress=0, message=message, error_code="unexpected")
    finally:
        if staging_dir.exists():
            shutil.rmtree(staging_dir, ignore_errors=True)


def start_update(index_url: Optional[str] = None) -> Dict[str, Any]:
    with _state_lock:
        if _state["status"] == "updating":
            return {"started": False, "message": "正在更新中"}
        _state.update(status="updating", progress=0, message="正在准备更新下载器…", log_tail="", error_code="")
    threading.Thread(target=_do_update, args=(index_url,), name="ytdlp-update", daemon=True).start()
    return {"started": True, "message": "已开始更新下载器"}


def cancel_update() -> bool:
    return pip_install.cancel("ytdlp") > 0


def reset_to_bundled() -> Dict[str, Any]:
    with _state_lock:
        if _state["status"] == "updating":
            return {"success": False, "message": "正在更新中，无法重置"}
    install_dir = get_install_dir()
    try:
        if install_dir.exists():
            shutil.rmtree(install_dir, ignore_errors=True)
        if (install_dir / "yt_dlp" / "__init__.py").is_file():
            return {"success": False, "message": "下载器文件正被占用，请重启 AutoClip 后重试"}
        path_str = str(install_dir)
        while path_str in sys.path:
            sys.path.remove(path_str)
        _clear_install_error()
        _set_state(status="idle", progress=0, message="已恢复内置下载器版本", error_code="", restart_required=("yt_dlp" in sys.modules))
        return {"success": True, "message": "已恢复内置下载器版本"}
    except Exception as exc:  # noqa: BLE001
        logger.error("重置 yt-dlp 热更新目录失败: %s", exc)
        return {"success": False, "message": str(exc)}
