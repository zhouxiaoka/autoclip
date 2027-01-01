"""On-demand OpenCV runtime management, subprocess cv2 probe (#976), and install state machine."""
from __future__ import annotations

import importlib.util
import logging
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

logger = logging.getLogger('backend.services.studio.framing')


def _framing():
    from backend.services.studio import framing

    return framing


def _data_dir() -> Path:
    from backend.services.whisper_runtime import _data_dir as data_dir

    return data_dir()


def get_install_dir() -> Path:
    d = _framing()._data_dir() / "framing-runtime"
    if d.is_dir():
        return d
    if d.exists() or d.is_symlink():
        try:
            d.unlink()
        except OSError:
            pass
    try:
        d.mkdir(parents=True, exist_ok=True)
    except FileExistsError:
        if not d.is_dir():
            raise
    return d


def ensure_on_path() -> None:
    """Put framing-runtime first on sys.path, ahead of whisper-runtime.

    Both runtimes ship their own numpy (opencv and faster-whisper pull different versions).
    If the whisper copy wins, cv2 loads a mixed numpy tree and fails with ImportError
    (PYTHON-FASTAPI-40), so framing always moves itself to the front.
    """
    install_dir = str(_framing().get_install_dir())
    if sys.path[:1] != [install_dir]:
        while install_dir in sys.path:
            sys.path.remove(install_dir)
        sys.path.insert(0, install_dir)


def _purge_modules(before: set[str]) -> None:
    """Drop cv2/numpy modules that this failed attempt added, so a later attempt starts clean.

    Modules that were already loaded stay: other components (faster-whisper, PyAV) hold
    references to that numpy, and re-importing numpy in the same process corrupts it
    (sentinel identity breaks; faster-whisper then dies with RecursionError).
    """
    for name in set(sys.modules) - before:
        if name.split(".", 1)[0] in ("cv2", "numpy"):
            sys.modules.pop(name, None)


def _cv2_major_version(cv2_mod: Any) -> int | None:
    raw = str(getattr(cv2_mod, "__version__", "") or "").strip()
    head = raw.split(".", 1)[0]
    return int(head) if head.isdigit() else None


def is_supported_cv2(cv2_mod: Any) -> bool:
    """True only for OpenCV 4.x (5.0+ shifts PP-HumanSeg ONNX output masks)."""
    major = _cv2_major_version(cv2_mod)
    return major is not None and major <= _framing().MAX_CV2_MAJOR


def _runtime_has_unsupported_cv2_dist() -> str | None:
    """Inspect framing-runtime dist-info metadata for cv2 >= 5.0 even if host cv2 is already imported."""
    f = _framing()
    install_dir = f.get_install_dir()
    for entry in install_dir.glob("opencv_python_headless-*.dist-info"):
        ver = entry.name[len("opencv_python_headless-") : -len(".dist-info")]
        head = ver.split(".", 1)[0]
        if head.isdigit() and int(head) > f.MAX_CV2_MAJOR:
            return ver
    return None


def reset_cv2_cache() -> None:
    f = _framing()
    with f._cv2_lock:
        f._cv2, f._cv2_probe, f._cv2_error = f._UNSET, None, ""


def _cv2_candidate_present(install_dir: Path) -> bool:
    """Fast filesystem/spec check without importing cv2 or dlopen-ing native binaries."""
    f = _framing()
    if install_dir.is_dir():
        if (install_dir / f.IMPORT_NAME).exists():
            return True
        if any(install_dir.glob(f"{f.IMPORT_NAME}*.so")) or any(install_dir.glob(f"{f.IMPORT_NAME}*.pyd")):
            return True
    try:
        return importlib.util.find_spec(f.IMPORT_NAME) is not None
    except (ImportError, ValueError):
        return False


def _probe_cv2_subprocess(install_dir: Path) -> tuple[bool, str]:
    """Verify cv2/numpy importability and major version in a short-lived child process.

    Running ``import cv2`` in an isolated subprocess prevents macOS amfid/syspolicyd first-load
    code-signature scanning of freshly unpacked native ``.so/.dylib`` files from holding the
    main FastAPI/Uvicorn process GIL and starving ``/health`` probes, while warming the OS
    code-signature cache for subsequent worker subprocesses.
    """
    import json

    f = _framing()
    cmd = [sys.executable, "-c", f._CV2_PROBE_CODE, str(install_dir), str(f.MAX_CV2_MAJOR)]
    env = {
        **os.environ,
        "PYTHONUTF8": "1",
        "PYTHONIOENCODING": "utf-8",
        "OPENCV_LOG_LEVEL": "ERROR",
    }
    extra: dict[str, Any] = {}
    if sys.platform == "win32":
        extra["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    try:
        completed = f.subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=f._CV2_PROBE_TIMEOUT_SECONDS,
            check=False,
            env=env,
            **extra,
        )
    except subprocess.TimeoutExpired:
        return False, f"probe_timeout:{int(f._CV2_PROBE_TIMEOUT_SECONDS)}s"
    except OSError as error:
        return False, f"{type(error).__name__}: {error}"[:300]

    stdout = (completed.stdout or "").strip()
    payload: dict[str, Any] = {}
    if stdout:
        for line in reversed(stdout.splitlines()):
            line = line.strip()
            if line.startswith("{") and line.endswith("}"):
                try:
                    parsed = json.loads(line)
                    if isinstance(parsed, dict):
                        payload = parsed
                        break
                except ValueError:
                    pass

    if completed.returncode == 0 and payload.get("ok") is True:
        return True, ""
    if completed.returncode == 2 or (payload and payload.get("ok") is False):
        ver = str(payload.get("version") or "?")
        return False, f"unsupported_cv2_version:{ver}"
    stderr_lines = [ln.strip() for ln in (completed.stderr or "").splitlines() if ln.strip()]
    detail = stderr_lines[-1] if stderr_lines else f"probe_exit:{completed.returncode}"
    return False, detail[:300]


def probe_cv2() -> bool:
    """Subprocess-backed cv2 availability check (cached); never imports cv2 into the main process."""
    f = _framing()
    with f._cv2_lock:
        if f._cv2 is not f._UNSET:
            return f._cv2 is not None
        if f._cv2_probe is not None:
            return f._cv2_probe
        bad_dist = _runtime_has_unsupported_cv2_dist()
        if bad_dist:
            f._cv2_probe, f._cv2_error = False, f"unsupported_cv2_version:{bad_dist}"
            logger.warning("人物识别组件检测到不兼容的 OpenCV %s (>= 5.0)，需自动重装 4.x", bad_dist)
            return False
        install_dir = f.get_install_dir()
        if not _cv2_candidate_present(install_dir):
            return False  # not installed yet: do not cache, an install may follow
        ok, err = f._probe_cv2_subprocess(install_dir)
        f._cv2_probe, f._cv2_error = ok, err
        if not ok:
            if err.startswith("unsupported_cv2_version:"):
                logger.warning("人物识别组件检测到不兼容的 OpenCV %s (>= 5.0)，需自动重装 4.x", err.split(":", 1)[1])
            else:
                logger.warning("人物识别组件无法加载: %s", err)
        return ok


def load_cv2() -> Any | None:
    """Import cv2 once; None when the on-demand component is missing, broken, or >= 5.0. Never raises."""
    f = _framing()
    with f._state_lock:
        if f._state["status"] == "installing" and f._install_owner_tid != threading.get_ident():
            return None
    with f._cv2_lock:
        if f._cv2 is not f._UNSET:
            return f._cv2
        bad_dist = _runtime_has_unsupported_cv2_dist()
        if bad_dist:
            f._cv2, f._cv2_error = None, f"unsupported_cv2_version:{bad_dist}"
            logger.warning("人物识别组件检测到不兼容的 OpenCV %s (>= 5.0)，需自动重装 4.x", bad_dist)
            return None
        ensure_on_path()
        os.environ.setdefault("OPENCV_LOG_LEVEL", "ERROR")  # the DNN backend prints a harmless warning per detector
        before = set(sys.modules)
        try:
            if importlib.util.find_spec(f.IMPORT_NAME) is None:
                return None  # not installed yet: do not cache, an install may follow
            import cv2  # installed on demand
            import numpy  # noqa: F401  # cv2 needs a working numpy; fail here, not mid-detection
            if not is_supported_cv2(cv2):
                ver = str(getattr(cv2, "__version__", "?"))
                _purge_modules(before)
                for mod_name in [n for n in sys.modules if n == "cv2" or n.startswith("cv2.")]:
                    sys.modules.pop(mod_name, None)
                f._cv2, f._cv2_error = None, f"unsupported_cv2_version:{ver}"
                logger.warning("人物识别组件检测到不兼容的 OpenCV %s (>= 5.0)，需自动重装 4.x", ver)
                return None
            try:
                cv2.setNumThreads(min(2, max(1, (os.cpu_count() or 2) // 2)))
            except Exception:  # noqa: BLE001 - best-effort thread cap; never fail cv2 load
                pass
            f._cv2, f._cv2_error = cv2, ""
        except Exception as error:  # noqa: BLE001 - ImportError, OSError from a broken wheel, ...
            _purge_modules(before)
            f._cv2, f._cv2_error = None, f"{type(error).__name__}: {error}"[:300]
            logger.warning("人物识别组件无法加载: %s", f._cv2_error)
        return f._cv2


def unavailable_reason() -> str:
    """User-facing reason for a 409: broken install gets a reinstall hint."""
    f = _framing()
    if (f._cv2 is None or f._cv2_probe is False) and f._cv2_error:
        return "人物识别组件加载失败，请在设置中重新安装人物识别组件"
    return "人物识别组件未安装"


def is_installed() -> bool:
    """True only when cv2 imports cleanly (< 5.0) and the YuNet model is present.

    Probes cv2 inside a short-lived subprocess so macOS amfid/syspolicyd code-signature
    scanning never blocks the main Uvicorn process GIL.
    """
    f = _framing()
    if not f.MODEL.exists():
        return False
    with f._state_lock:
        if f._state["status"] == "installing" and f._install_owner_tid != threading.get_ident():
            return False
    try:
        if f.load_cv2 is not f._LOAD_CV2_ORIG:
            return f.load_cv2() is not None
        return probe_cv2()
    except (ImportError, ValueError):
        return False


def _set_state(**kw) -> None:
    f = _framing()
    with f._state_lock:
        f._state.update(kw)


def get_status() -> dict[str, Any]:
    f = _framing()
    with f._state_lock:
        state = dict(f._state)
    if state["status"] in ("unknown", "installed", "not_installed"):
        state["status"] = "installed" if f.is_installed() else "not_installed"
    state["size_mb"] = 45
    if state["status"] != "installed":
        if f._cv2_error.startswith("unsupported_cv2_version:"):
            state["needs_reinstall"] = True
            state["message"] = "检测到不兼容的 OpenCV 5.x，需自动重装 4.x 组件"
        left = f.cooldown_remaining()
        if left:
            state["cooldown_seconds"] = int(left)
    return state


def _failure_path() -> Path:
    return _framing()._data_dir() / "framing-install-failure.json"


def _remember_failure(message: str) -> None:
    try:
        import json
        _failure_path().write_text(json.dumps({"at": time.time(), "message": message}, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def _clear_failure() -> None:
    try:
        _failure_path().unlink(missing_ok=True)
    except OSError:
        pass


def cooldown_remaining(now: float | None = None) -> float:
    """自动安装还要等多少秒（0 表示可以装）。记录写在数据目录，重启后仍然有效。"""
    f = _framing()
    try:
        import json
        at = float(json.loads(_failure_path().read_text(encoding="utf-8")).get("at", 0))
    except (OSError, ValueError, TypeError, AttributeError):
        return 0.0
    left = at + f.AUTO_RETRY_COOLDOWN_SECONDS - (time.time() if now is None else now)
    return max(0.0, left)


def _run(cmd: list[str], timeout: float, stall: float, label: str) -> int:
    f = _framing()
    from backend.services import pip_install
    progress = pip_install.PipProgress(label)

    def on_line(line: str, _lines: list[str]) -> None:
        step = progress.feed(line)
        if step:
            f._set_state(progress=step[0], message=step[1])

    f._set_state(message=f"正在连接{pip_install.SOURCE_NAMES.get(label, label)}…")
    return pip_install.stream(cmd, timeout, stall, on_line, owner="framing")[0]


def _fail(message: str) -> None:
    _remember_failure(message)
    _framing()._set_state(status="error", message=message)


def _do_install(index_url: str | None) -> None:
    """Runs on the one thread start_install() claimed; never two at once (see start_install)."""
    f = _framing()
    from backend.services import pip_install
    with f._state_lock:
        f._install_owner_tid = threading.get_ident()
    try:
        # Fresh target dir instead of --upgrade: pip --target leaves stale numpy files behind
        # and a mixed tree is exactly what broke cv2 in PYTHON-FASTAPI-40.
        try:
            f.shutil.rmtree(f.get_install_dir())
        except OSError as error:
            # Windows: a running process still holds cv2*.pyd. Not a code fault; say so and stop.
            logger.warning("人物识别组件旧文件清理失败，已跳过本次安装: %s", error)
            _fail(f"无法清理旧的人物识别组件，请重启后重试: {error}")
            return
        reset_cv2_cache()
        f._set_state(status="installing", progress=5, message="正在准备人物识别组件…", error_code="")
        try:
            # Same sources, budgets and stall detection as the Whisper runtime (#339):
            # PyPI first, then the Tsinghua mirror; PIP_INDEX_URL pins one index.
            code, failures = pip_install.run_plan(
                pip_install.index_plan(index_url),
                lambda url: pip_install.command(f.PACKAGES, str(f.get_install_dir()), url),
                _run,
                on_switch=lambda _old, new, _why: f._set_state(message=f"官方源没有响应，改用{pip_install.SOURCE_NAMES.get(new, new)}…"),
                what="人物识别组件",
            )
            reset_cv2_cache()
            if code == 0 and f.is_installed():
                _clear_failure()
                f._set_state(status="installed", progress=100, message="安装完成")
                logger.info("人物识别组件安装完成")
                return
            if code == pip_install.CANCEL_EXIT:  # user/shutdown cancel: no cooldown
                f._set_state(status="not_installed", progress=0, message="安装已取消")
                logger.info("人物识别组件安装已取消")
                return
            message = pip_install.failure_message(code, failures, "人物识别组件") if code else "安装结束，但人物识别组件仍不可用"
            f._set_state(error_code=pip_install.error_code(code, failures) if code else "not_usable")
            # Network trouble is expected here: one warning with the reason, no traceback.
            logger.warning("人物识别组件安装失败（%s），竖屏成片先用完整画面；%d 分钟内不再自动重试",
                           "; ".join(failures) or message, f.AUTO_RETRY_COOLDOWN_SECONDS // 60)
            _fail(message)
        except (OSError, subprocess.SubprocessError, ValueError) as error:
            logger.warning("人物识别组件安装没有完成: %s: %s", type(error).__name__, error)
            _fail(f"安装异常: {error}")
    finally:
        with f._state_lock:
            if f._install_owner_tid == threading.get_ident():
                f._install_owner_tid = None


def start_install(index_url: str | None = None, *, manual: bool = False) -> dict[str, Any]:
    """manual=True：设置页的“安装 / 重新安装”，不看冷却。竖屏任务的自动安装用默认值。"""
    f = _framing()
    if f.is_installed():
        f._set_state(status="installed", progress=100, message="已安装")
        return {"started": False, "message": "已安装"}
    if not manual and not f._cv2_error.startswith("unsupported_cv2_version:"):
        left = f.cooldown_remaining()
        if left > 0:
            logger.info("人物识别组件上次自动安装失败，%d 分钟内不再自动重试；本次竖屏用完整画面", int(left // 60) + 1)
            return {"started": False, "message": "上次安装失败，稍后再自动重试", "cooldown_seconds": int(left)}
    # Claim the install under the lock before the thread starts. Every vertical job calls this;
    # without the claim two threads both cleared framing-runtime while the other's pip wrote into it.
    with f._state_lock:
        if f._state["status"] == "installing":
            return {"started": False, "message": "正在安装中"}
        f._state.update(status="installing", progress=0, message="正在准备人物识别组件…")
    if manual:
        _clear_failure()
    threading.Thread(target=f._do_install, args=(index_url,), name="framing-install", daemon=True).start()
    return {"started": True, "message": "已开始安装"}


def cancel_install() -> bool:
    """Stop a running install (kills pip). The install thread then records "安装已取消"."""
    from backend.services import pip_install

    return pip_install.cancel("framing") > 0
