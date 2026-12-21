"""Independent yt-dlp hot-update channel (Wave 1 1-9).

Installs immutable versioned overrides under ``<data_dir>/ytdlp-runtime/releases/<id>``
referenced by an atomic pointer file ``<data_dir>/ytdlp-runtime/active.json`` using the
shared ``pip_install`` mirror-fallback & child_guard machinery.

Design guarantees:
- Atomic staging + isolated subprocess import probe before flipping ``active.json``.
- ``--no-deps --only-binary=:all:`` so only the pure-Python ``yt-dlp`` wheel is
  staged (never mutating ``urllib3`` / ``requests`` / ``certifi``).
- Immutable release directories: updating or resetting while ``yt_dlp`` is already
  imported in ``sys.modules`` never mutates or deletes the active release files on disk,
  preventing broken deferred extractor imports until restart. Stale releases are pruned
  safely on the next startup before ``yt_dlp`` is imported.
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, Optional

from backend.services import pip_install

logger = logging.getLogger(__name__)

YTDLP_PACKAGES = ["--no-deps", "yt-dlp"]
TRUSTED_YTDLP_INDEX_HOSTS = pip_install.TRUSTED_PIP_INDEX_HOSTS
_VERSION_RE = re.compile(r"__version__\s*=\s*['\"]([^'\"]+)['\"]")
_PROBE_TIMEOUT_SECONDS = 15.0
AUTO_UPDATE_COOLDOWN_SECONDS = 24 * 3600


def _data_dir() -> Path:
    try:
        from backend.core.desktop_config import get_desktop_data_dir
        return Path(get_desktop_data_dir())
    except Exception:  # noqa: BLE001
        return Path(os.getenv("AUTOCLIP_DATA_DIR", str(Path.home() / "Library/Application Support/AutoClip")))


def get_install_dir() -> Path:
    return _data_dir() / "ytdlp-runtime"


def _releases_dir() -> Path:
    return get_install_dir() / "releases"


def _pointer_path() -> Path:
    return get_install_dir() / "active.json"


def _auto_check_path() -> Path:
    return get_install_dir() / "last_auto_check.json"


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


def _read_pointer_data() -> dict[str, Any]:
    pointer = _pointer_path()
    if not pointer.is_file():
        return {}
    try:
        data = json.loads(pointer.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_pointer(release_dir: Path, version: str, *, preserve_previous: bool = True) -> None:
    root = get_install_dir()
    root.mkdir(parents=True, exist_ok=True)
    rel = release_dir.relative_to(root).as_posix()
    payload: dict[str, Any] = {"dir": rel, "version": version}
    if preserve_previous:
        existing = _read_pointer_data()
        prev_dir = str(existing.get("dir") or "").strip()
        prev_ver = str(existing.get("version") or "").strip()
        if prev_dir and prev_dir != rel and not existing.get("disabled"):
            payload["previous_dir"] = prev_dir
            if prev_ver:
                payload["previous_version"] = prev_ver
    tmp = root / f"active-{uuid.uuid4().hex[:8]}.tmp"
    try:
        tmp.write_text(
            json.dumps(payload, ensure_ascii=False),
            encoding="utf-8",
        )
        os.replace(tmp, _pointer_path())
    finally:
        tmp.unlink(missing_ok=True)


def _write_disabled_pointer() -> None:
    root = get_install_dir()
    root.mkdir(parents=True, exist_ok=True)
    tmp = root / f"active-{uuid.uuid4().hex[:8]}.tmp"
    try:
        tmp.write_text(json.dumps({"disabled": True}, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, _pointer_path())
    finally:
        tmp.unlink(missing_ok=True)


def _read_last_auto_check() -> dict[str, Any]:
    path = _auto_check_path()
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_last_auto_check(checked_at: float, reason: str) -> None:
    root = get_install_dir()
    root.mkdir(parents=True, exist_ok=True)
    tmp = root / f"auto-check-{uuid.uuid4().hex[:8]}.tmp"
    try:
        tmp.write_text(
            json.dumps({"checked_at": float(checked_at), "reason": str(reason or "")[:120]}, ensure_ascii=False),
            encoding="utf-8",
        )
        os.replace(tmp, _auto_check_path())
    finally:
        tmp.unlink(missing_ok=True)


def active_override_dir() -> Optional[Path]:
    """Path to the currently active immutable yt-dlp release directory, or None."""
    root = get_install_dir()
    pointer = _pointer_path()
    if pointer.is_file():
        try:
            data = json.loads(pointer.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("disabled"):
                return None
            rel = str((data or {}).get("dir") or "").strip()
            if rel:
                candidate = (root / rel).resolve()
                root_resolved = root.resolve()
                if root_resolved in candidate.parents and (candidate / "yt_dlp" / "__init__.py").is_file():
                    return candidate
        except (OSError, ValueError):
            pass
    # Legacy layout support: <data_dir>/ytdlp-runtime/yt_dlp/__init__.py directly.
    if (root / "yt_dlp" / "__init__.py").is_file():
        return root
    return None


def installed_override_version() -> Optional[str]:
    """Version of the hot-updated yt-dlp override on disk, or None if using bundled."""
    override_dir = active_override_dir()
    if override_dir is None:
        return None
    return _read_version_file(override_dir)


def _prune_stale_releases(keep: Optional[Path]) -> None:
    """Delete unreferenced release/staging directories when safe (yt_dlp not yet imported)."""
    if "yt_dlp" in sys.modules:
        return
    keep_resolved = keep.resolve() if keep is not None else None
    releases = _releases_dir()
    if releases.is_dir():
        for entry in list(releases.iterdir()):
            if not entry.is_dir():
                continue
            try:
                if keep_resolved is not None and entry.resolve() == keep_resolved:
                    continue
            except OSError:
                continue
            shutil.rmtree(entry, ignore_errors=True)
    root = get_install_dir()
    if root.is_dir():
        for entry in list(root.iterdir()):
            if entry.is_dir() and entry.name.startswith("staging-"):
                shutil.rmtree(entry, ignore_errors=True)
        if keep is None:
            legacy_pkg = root / "yt_dlp"
            if legacy_pkg.is_dir():
                shutil.rmtree(legacy_pkg, ignore_errors=True)
            # Only drop the disabled marker once legacy yt_dlp is gone, and never fail startup on OSError.
            if not legacy_pkg.exists():
                try:
                    _pointer_path().unlink(missing_ok=True)
                except OSError as exc:
                    logger.debug("跳过清理 yt-dlp 指针文件: %s", exc)


def ensure_on_path() -> bool:
    """Prepend the active hot-updated yt-dlp release dir to sys.path when present."""
    override_dir = active_override_dir()
    _prune_stale_releases(override_dir)
    if override_dir is None:
        return False
    path_str = str(override_dir)
    if path_str in sys.path:
        if sys.path[0] != path_str:
            sys.path.remove(path_str)
            sys.path.insert(0, path_str)
    else:
        sys.path.insert(0, path_str)
    return True


def subprocess_env(base_env: Optional[dict[str, str]] = None) -> dict[str, str]:
    """Return environment dict with PYTHONPATH prepended to active yt-dlp override if present."""
    env = dict(os.environ if base_env is None else base_env)
    override_dir = active_override_dir()
    if override_dir is None:
        return env
    existing = env.get("PYTHONPATH", "")
    parts = [p for p in existing.split(os.pathsep) if p] if existing else []
    override_str = str(override_dir)
    if override_str in parts:
        parts.remove(override_str)
    parts.insert(0, override_str)
    env["PYTHONPATH"] = os.pathsep.join(parts)
    return env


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
    lines = (proc.stdout or "").strip().splitlines()
    return lines[-1].strip() if lines else None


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
    last_auto = _read_last_auto_check()
    if last_auto.get("checked_at"):
        st["auto_update_last_checked_at"] = last_auto["checked_at"]
    return st


def validate_index_url(index_url: str) -> str:
    """Enforce HTTPS + trusted official/CN-mirror allowlist for yt-dlp hot-updates."""
    return pip_install.validate_index_url(index_url, allowed_hosts=TRUSTED_YTDLP_INDEX_HOSTS)


def _validate_staged_tree(staging_dir: Path) -> bool:
    """Verify staged yt-dlp directory has no symlinks or escaping paths before probing/activating."""
    root = staging_dir.resolve()
    if not (root / "yt_dlp" / "__init__.py").is_file() or not (root / "yt_dlp" / "version.py").is_file():
        logger.warning("yt-dlp 热更新目录缺少必要模块文件")
        return False
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        current = Path(dirpath)
        for name in (*dirnames, *filenames):
            entry = current / name
            if entry.is_symlink():
                logger.warning("yt-dlp 热更新目录包含非法符号链接: %s", entry)
                return False
            try:
                resolved = entry.resolve()
            except OSError:
                return False
            if not resolved.is_relative_to(root):
                logger.warning("yt-dlp 热更新目录路径越界: %s", entry)
                return False
    return True


def pip_command(target: str, index_url: Optional[str]) -> list[str]:
    validated = validate_index_url(index_url) if index_url else None
    cmd = pip_install.command(YTDLP_PACKAGES, target, validated)
    if "--only-binary=:all:" not in cmd:
        raise ValueError("yt-dlp hot-update must enforce --only-binary=:all:")
    return cmd


def index_plan(index_url: Optional[str]) -> list[tuple[str, Optional[str]]]:
    raw_plan = pip_install.index_plan(index_url)
    validated: list[tuple[str, Optional[str]]] = []
    for label, url in raw_plan:
        if not url:
            continue
        validated.append((label, validate_index_url(url)))
    if not validated:
        raise ValueError("没有可用的可信 yt-dlp pip 索引源")
    return validated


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
    staging_dir: Optional[Path] = None
    try:
        install_dir = get_install_dir()
        install_dir.mkdir(parents=True, exist_ok=True)
        releases = _releases_dir()
        releases.mkdir(parents=True, exist_ok=True)
        staging_dir = install_dir / f"staging-{int(time.time() * 1000)}-{uuid.uuid4().hex[:6]}"

        def _run_attempt(cmd: list[str], timeout: float, stall: float, label: str) -> int:
            assert staging_dir is not None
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
        if not _validate_staged_tree(staging_dir):
            message = "下载完成，但新版本 yt-dlp 安全校验失败，已保留原版本。"
            _set_state(status="error", progress=0, message=message, error_code="validation")
            _write_install_error(message)
            return
        staged_ver = _probe_staged_version(staging_dir)
        if not staged_ver:
            message = "下载完成，但新版本 yt-dlp 校验失败，已保留原版本。"
            _set_state(status="error", progress=0, message=message, error_code="validation")
            _write_install_error(message)
            return

        safe_ver = re.sub(r"[^A-Za-z0-9._-]+", "_", staged_ver)
        release_dir = releases / f"{safe_ver}-{int(time.time() * 1000)}-{uuid.uuid4().hex[:6]}"
        staging_dir.rename(release_dir)
        staging_dir = None

        was_loaded = "yt_dlp" in sys.modules
        _write_pointer(release_dir, staged_ver)
        if not was_loaded:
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
        if staging_dir is not None and staging_dir.exists():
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


def rollback_to_previous() -> Dict[str, Any]:
    """Atomically roll back to the previous verified release, or reset to bundled if absent."""
    with _state_lock:
        if _state["status"] == "updating":
            return {"success": False, "rolled_back": False, "message": "正在更新中，无法回滚"}
    data = _read_pointer_data()
    prev_rel = str(data.get("previous_dir") or "").strip()
    root = get_install_dir()
    if prev_rel:
        candidate = (root / prev_rel).resolve()
        root_resolved = root.resolve()
        if root_resolved in candidate.parents and (candidate / "yt_dlp" / "__init__.py").is_file():
            probed = _probe_staged_version(candidate)
            if probed:
                was_loaded = "yt_dlp" in sys.modules
                _write_pointer(candidate, probed, preserve_previous=False)
                if not was_loaded:
                    ensure_on_path()
                _clear_install_error()
                msg = (
                    f"已回滚至上一版本 yt-dlp ({probed})，重启 AutoClip 后生效"
                    if was_loaded
                    else f"已回滚至上一版本 yt-dlp ({probed})"
                )
                _set_state(status="idle", progress=0, message=msg, error_code="", restart_required=was_loaded)
                logger.info("yt-dlp 已回滚至上一版本: version=%s", probed)
                return {
                    "success": True,
                    "rolled_back": True,
                    "version": probed,
                    "restart_required": was_loaded,
                    "message": msg,
                }
    res = reset_to_bundled()
    res["rolled_back"] = bool(res.get("success"))
    res["version"] = None
    return res


_auto_update_lock = threading.Lock()


def maybe_auto_update_on_failure(
    reason: str,
    *,
    blocking: bool = False,
    now: Optional[float] = None,
    cooldown_seconds: float = AUTO_UPDATE_COOLDOWN_SECONDS,
    index_url: Optional[str] = None,
) -> Dict[str, Any]:
    """Trigger a daily-throttled yt-dlp hot-update after 403/412/extractor failure.

    Guarantees at most one background check per 24h (configurable via ``cooldown_seconds``),
    never blocks normal download failure responses when ``blocking=False``, and stays
    inert during automated pytest runs unless explicitly opted in.
    """
    if os.getenv("AUTOCLIP_DISABLE_YTDLP_AUTO_UPDATE") == "1":
        return {"triggered": False, "reason": "disabled"}
    if "PYTEST_CURRENT_TEST" in os.environ and os.getenv("AUTOCLIP_ENABLE_YTDLP_AUTO_UPDATE_IN_TESTS") != "1":
        return {"triggered": False, "reason": "test_env"}
    ts = float(time.time() if now is None else now)
    with _auto_update_lock:
        last = _read_last_auto_check()
        last_ts = last.get("checked_at")
        if isinstance(last_ts, (int, float)) and (ts - float(last_ts)) < float(cooldown_seconds):
            return {"triggered": False, "reason": "cooldown", "last_checked_at": float(last_ts)}
        with _state_lock:
            if _state["status"] == "updating":
                return {"triggered": False, "reason": "already_updating"}
        try:
            _write_last_auto_check(ts, reason)
        except OSError as exc:
            logger.debug("写入 yt-dlp 自动检查时间戳失败: %s", exc)
    logger.info("触发 yt-dlp 失败后自动热更新检查 (reason=%s, blocking=%s)", reason, blocking)
    if blocking:
        _do_update(index_url)
        st = get_status()
        return {"triggered": True, "reason": reason, "status": st["status"], "override_version": st["override_version"]}
    started = start_update(index_url)
    return {"triggered": bool(started.get("started")), "reason": reason, "message": started.get("message", "")}


def reset_to_bundled() -> Dict[str, Any]:
    with _state_lock:
        if _state["status"] == "updating":
            return {"success": False, "message": "正在更新中，无法重置"}
    install_dir = get_install_dir()
    was_loaded = "yt_dlp" in sys.modules
    try:
        if was_loaded:
            # Persist explicit disabled marker so even a legacy <runtime>/yt_dlp layout stays disabled
            # until the next startup prunes it cleanly (without breaking deferred imports now).
            _write_disabled_pointer()
        else:
            _pointer_path().unlink(missing_ok=True)
            # Safe to drop from sys.path and clean disk immediately when yt_dlp isn't loaded.
            root_resolved = install_dir.resolve()
            sys.path[:] = [
                p for p in sys.path
                if p != str(install_dir) and not (Path(p).resolve() == root_resolved or root_resolved in Path(p).resolve().parents)
            ]
            if install_dir.exists():
                shutil.rmtree(install_dir, ignore_errors=True)
            if (install_dir / "yt_dlp" / "__init__.py").is_file() or _pointer_path().exists():
                return {"success": False, "message": "下载器文件正被占用，请重启 AutoClip 后重试"}
        _clear_install_error()
        msg = "已恢复内置下载器版本，重启 AutoClip 后生效" if was_loaded else "已恢复内置下载器版本"
        _set_state(status="idle", progress=0, message=msg, error_code="", restart_required=was_loaded)
        return {"success": True, "message": msg, "restart_required": was_loaded}
    except Exception as exc:  # noqa: BLE001
        logger.error("重置 yt-dlp 热更新目录失败: %s", exc)
        return {"success": False, "message": str(exc)}
