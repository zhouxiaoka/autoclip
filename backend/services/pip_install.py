"""按需组件的 pip 安装：Whisper 运行时和人物识别组件共用。

- 源：沿用 packaging_runtime.pip_index_plan。显式参数 > AUTOCLIP_PIP_INDEX > PIP_INDEX_URL >
  auto（先官方 PyPI，再清华镜像）。
- 快速切镜：当还有备用镜像时，官方源先做 4 秒轻量可达性探测，不通立刻切清华镜像；即便连上后
  下载卡住，官方源静默上限也收紧到 40 秒，且 pip 的 `WARNING: Retrying` 不会刷新静默计时器。
- 时长：官方源最多 15 分钟（后面还有镜像时），镜像 / 唯一的源最多 30 分钟（静默 180 秒停）。
- 只装 wheel；输出里出现要编译的迹象立刻停，没有可用 wheel 单独报出来。
- 进度：解析 pip 的 Collecting / Downloading (大小) / Installing 行，给出百分比和一句阶段说明。
"""
from __future__ import annotations

import importlib.util
import logging
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Callable, Optional

logger = logging.getLogger(__name__)

PIP_FLAGS = [
    "--only-binary=:all:",
    "--disable-pip-version-check",
    # 单个套接字的超时和重试；整条命令的总时长和静默超时在 stream() 里兜底。
    "--timeout", "30",
    "--retries", "3",
]
PIP_OFFICIAL_TIMEOUT_SECONDS = 15 * 60
PIP_MIRROR_TIMEOUT_SECONDS = 30 * 60
PIP_OFFICIAL_STALL_SECONDS = 40
PIP_STALL_SECONDS = 180
PIP_PROBE_TIMEOUT_SECONDS = 4.0
TIMEOUT_EXIT = 124
SOURCE_BUILD_EXIT = 125
NO_WHEEL_EXIT = 126
NETWORK_EXIT = 127
SOURCE_BUILD_MARKERS = (
    "building wheel for",
    "getting requirements to build wheel",
    "preparing metadata (pyproject.toml)",
    "installing build dependencies",
    "running setup.py",
)
# pip could not reach the index (W157-F2). A later "No matching distribution" after one of these
# means "nothing could be fetched", not "no wheel exists".
NETWORK_MARKERS = (
    "could not fetch url",
    "failed to establish a new connection",
    "newconnectionerror",
    "connecttimeouterror",
    "readtimeouterror",
    "connection refused",
    "connectionrefusederror",
    "connection reset",
    "connectionreseterror",
    "connection aborted",
    "connection broken",
    "remotedisconnected",
    "max retries exceeded",
    "timed out",
    "proxyerror",
    "cannot connect to proxy",
    "sslerror",
    "ssl: certificate_verify_failed",
    "temporary failure in name resolution",
    "name or service not known",
    "nodename nor servname provided",
    "getaddrinfo failed",
    "network is unreachable",
    "no route to host",
)
# --only-binary rejected every candidate: genuinely no wheel for this platform.
ONLY_BINARY_MARKERS = (
    "only-binary",
    "no matching distribution found",
    "could not find a version that satisfies",
)
NO_WHEEL_MARKERS = ONLY_BINARY_MARKERS
NETWORK_MESSAGE = "安装失败：网络连不上 pip 源。请检查网络或代理后重试；也可以设置环境变量 PIP_INDEX_URL 指定可用的源。"
SOURCE_NAMES = {"pypi": "官方 PyPI", "mirror": "清华镜像", "custom": "指定的 pip 源"}

Plan = list[tuple[str, Optional[str]]]
Progress = Callable[[int, str], None]


TRUSTED_PIP_INDEX_HOSTS = frozenset({
    "pypi.org",
    "files.pythonhosted.org",
    "pypi.tuna.tsinghua.edu.cn",
    "mirrors.tuna.tsinghua.edu.cn",
    "mirrors.aliyun.com",
    "pypi.mirrors.ustc.edu.cn",
    "mirrors.cloud.tencent.com",
    "repo.huaweicloud.com",
    "mirror.sjtu.edu.cn",
    "mirrors.bfsu.edu.cn",
})


def validate_index_url(url: str, *, allowed_hosts: frozenset[str] | None = None) -> str:
    """Validate that a pip index URL uses HTTPS and (when requested) belongs to an allowlisted host."""
    cleaned = (url or "").strip()
    if not cleaned:
        raise ValueError("pip 索引地址不能为空")
    parsed = urllib.parse.urlparse(cleaned)
    if parsed.scheme.lower() != "https" or not parsed.netloc:
        raise ValueError(f"仅允许 HTTPS pip 索引源: {cleaned}")
    if parsed.username or parsed.password:
        raise ValueError("pip 索引源不允许携带凭据")
    host = (parsed.hostname or "").strip().lower()
    if not host:
        raise ValueError(f"无效的 pip 索引主机名: {cleaned}")
    if allowed_hosts is not None and host not in allowed_hosts:
        raise ValueError(f"pip 索引源不在可信白名单内: {host}")
    return cleaned


def index_plan(index_url: Optional[str] = None) -> Plan:
    from backend.services.packaging_runtime import pip_index_plan
    return list(pip_index_plan(index_url))


def has_pip_module() -> bool:
    """Return True when `sys.executable -m pip` is importable in the current Python environment."""
    try:
        return importlib.util.find_spec("pip") is not None
    except (ImportError, ValueError):
        return False


def uv_binary() -> Optional[str]:
    """Locate `uv` on PATH for `uv pip install` fallback when `pip` is absent (e.g. `uvx`)."""
    return shutil.which("uv")


def build_install_command(
    packages: list[str],
    target: str,
    *,
    index_url: Optional[str] = None,
    extra_index_urls: tuple[str, ...] = (),
    find_links: Optional[str] = None,
    only_binary: Optional[str] = ":all:",
    upgrade: bool = True,
    timeout: int = 30,
    retries: int = 3,
    validate_index: bool = True,
) -> list[str]:
    """Build a `--target` wheel install command using `python -m pip` or `uv pip` fallback.

    Environments created by `uvx` omit the `pip` module (`No module named pip`).
    When `pip` is unavailable and `uv` is on PATH, falls back to
    `uv pip install --python <sys.executable> --target <target> ...` and omits
    pip-only flags (`--disable-pip-version-check`, `--timeout`, `--retries`).
    """
    use_uv = not has_pip_module() and bool(uv_binary())
    if use_uv:
        cmd = [str(uv_binary()), "pip", "install", "--python", sys.executable]
        if upgrade:
            cmd.append("--upgrade")
        if only_binary:
            cmd += [f"--only-binary={only_binary}"] if only_binary == ":all:" else ["--only-binary", only_binary]
    else:
        cmd = [sys.executable, "-m", "pip", "install"]
        if upgrade:
            cmd.append("--upgrade")
        if only_binary:
            cmd += [f"--only-binary={only_binary}"] if only_binary == ":all:" else ["--only-binary", only_binary]
        cmd += [
            "--disable-pip-version-check",
            "--timeout", str(timeout),
            "--retries", str(retries),
        ]
    if find_links:
        cmd += ["--find-links", str(find_links)]
    cmd += ["--target", str(target), *packages]
    if index_url:
        resolved = validate_index_url(index_url) if validate_index else index_url
        cmd += ["--index-url", resolved]
    extras = [extra for extra in extra_index_urls if extra]
    if use_uv and extras:
        # uv defaults to --index-strategy first-index; match pip's multi-index resolution
        # when combining PyPI/mirror with extra indexes (e.g. PyTorch CPU wheels on Windows/Linux).
        cmd += ["--index-strategy", "unsafe-best-match"]
    for extra in extras:
        cmd += ["--extra-index-url", extra]
    return cmd


def command(packages: list[str], target: str, index_url: Optional[str]) -> list[str]:
    return build_install_command(
        packages,
        target,
        index_url=index_url,
        only_binary=":all:",
        upgrade=True,
        timeout=30,
        retries=3,
        validate_index=True,
    )


def budget(label: str, plan_size: int) -> float:
    return PIP_OFFICIAL_TIMEOUT_SECONDS if label == "pypi" and plan_size > 1 else PIP_MIRROR_TIMEOUT_SECONDS


def stall_budget(label: str, plan_size: int) -> float:
    return PIP_OFFICIAL_STALL_SECONDS if label == "pypi" and plan_size > 1 else PIP_STALL_SECONDS


def _index_url_from_cmd(cmd: list[str]) -> Optional[str]:
    for idx, arg in enumerate(cmd):
        if arg == "--index-url" and idx + 1 < len(cmd):
            return cmd[idx + 1]
        if arg.startswith("--index-url="):
            return arg.split("=", 1)[1]
    return None


def probe_index(url: str, timeout: float = PIP_PROBE_TIMEOUT_SECONDS) -> bool:
    """Fast reachability check for a fallback-eligible pip index (respects proxy env vars)."""
    text = (url or "").strip()
    if not text.startswith(("http://", "https://")):
        return True
    req = urllib.request.Request(text, method="HEAD", headers={"User-Agent": "AutoClip-pip-probe"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status = getattr(resp, "status", 200)
            return 200 <= status < 500
    except urllib.error.HTTPError as err:
        # 401/403/405 mean the host is reachable; let pip itself handle auth or GET.
        return 400 <= err.code < 500
    except (urllib.error.URLError, TimeoutError, OSError):
        return False


_COLLECT = re.compile(r"^collecting\s+(\S+)", re.I)
_DOWNLOAD = re.compile(r"^downloading\s+(\S+)(?:\s+\(([\d.]+)\s*([kMG]?B)\))?", re.I)
_UNITS = {"b": 1 / 1024 / 1024, "kb": 1 / 1024, "mb": 1.0, "gb": 1024.0}


class PipProgress:
    """pip 输出 → (百分比, 阶段说明)。

    5–10 准备；10–30 解析依赖（每个 Collecting 推一点）；30–85 下载（按已下载包数 /
    已发现包数，大小写进说明）；85–95 安装；98 完成。只增不减。
    """

    def __init__(self, source: str = "", start: int = 5) -> None:
        self.source = SOURCE_NAMES.get(source, source)
        self.percent = start
        self.collected = 0
        self.downloaded = 0
        self.megabytes = 0.0

    def _where(self) -> str:
        return f"从{self.source}" if self.source else ""

    def _paren(self) -> str:
        return f"（{self.source}）" if self.source else ""

    def feed(self, line: str) -> Optional[tuple[int, str]]:
        text = line.strip()
        low = text.lower()
        message = None
        percent = self.percent
        match = _DOWNLOAD.match(text)
        if _COLLECT.match(text):
            self.collected += 1
            percent = max(percent, min(30, 10 + 2 * self.collected))
            message = f"正在{self._where()}解析依赖（{self.collected} 个包）…"
        elif match:
            self.downloaded += 1
            size = ""
            if match.group(2):
                mb = float(match.group(2)) * _UNITS.get(match.group(3).lower(), 1.0)
                self.megabytes += mb
                size = f"（{mb:.1f} MB）" if mb >= 0.1 else ""
            total = max(self.collected, self.downloaded, 1)
            percent = max(percent, 30 + int(55 * min(1.0, self.downloaded / total)))
            name = match.group(1).rsplit("/", 1)[-1].split("-", 1)[0]
            message = f"正在{self._where()}下载 {name}{size}… 已下载 {self.downloaded}/{total} 个包，共 {self.megabytes:.1f} MB"
        elif low.startswith("installing collected packages"):
            percent = max(percent, 88)
            message = f"正在安装依赖{self._paren()}…"
        elif low.startswith("successfully installed"):
            percent = max(percent, 98)
            message = f"正在完成安装{self._paren()}…"
        if message is None:
            return None
        self.percent = min(98, percent)
        return self.percent, message


_CREATE_NO_WINDOW = 0x08000000
_CREATE_NEW_PROCESS_GROUP = 0x00000200


def spawn_kwargs(env: Optional[dict] = None) -> dict:
    """How pip is started. Same isolation as ffmpeg / the QA worker on Windows.

    - stdin=DEVNULL: pip never reads the backend's stdin (the desktop shell's handle).
    - one merged stdout pipe, drained by a single reader thread: no two-pipe deadlock.
    - Windows: CREATE_NO_WINDOW (no console window in the desktop session) and
      CREATE_NEW_PROCESS_GROUP (console Ctrl events aimed at pip never reach the backend,
      and the backend's never reach pip). POSIX: its own session for the same reason.
    """
    import os
    kwargs: dict = dict(
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace", bufsize=1, close_fds=True,
        env=env or {**os.environ, "PYTHONIOENCODING": "utf-8", "PIP_PROGRESS_BAR": "off"},
    )
    if os.name == "nt":
        kwargs["creationflags"] = (int(getattr(subprocess, "CREATE_NO_WINDOW", _CREATE_NO_WINDOW))
                                   | int(getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", _CREATE_NEW_PROCESS_GROUP)))
    from backend.services import child_guard
    kwargs.update(child_guard.popen_kwargs())  # POSIX: own session (+ Linux pdeathsig)
    return kwargs


CANCEL_EXIT = 130
_cancelled: set[str] = set()
_cancel_lock = threading.Lock()


def cancel(owner: str) -> int:
    """Stop `owner`'s running pip (install cancelled). Returns how many processes were killed."""
    from backend.services import child_guard
    with _cancel_lock:
        _cancelled.add(owner)
    return child_guard.kill(owner)


def _take_cancel(owner: str) -> bool:
    with _cancel_lock:
        if owner in _cancelled:
            _cancelled.discard(owner)
            return True
        return False


def _stop(proc: subprocess.Popen) -> None:
    if proc.poll() is None:
        proc.kill()
    try:
        proc.wait(timeout=5)
    except Exception:
        pass
    # Do not close proc.stdout here: the reader thread may hold its lock; killing pip closes
    # the write end, so the reader sees EOF and exits on its own.


def stream(cmd: list[str], timeout: float, stall_timeout: float,
           on_line: Optional[Callable[[str, list[str]], None]] = None, env: Optional[dict] = None,
           owner: str = "pip") -> tuple[int, list[str]]:
    """跑一次 pip。返回 (退出码, 最后几行)。超时 124，开始编译 125，没有可用 wheel 126，取消 130。"""
    from backend.services import child_guard
    logger.info("pip: %s", " ".join(cmd))
    _take_cancel(owner)  # a cancel only applies to the run that was live at the time
    if stall_timeout <= PIP_OFFICIAL_STALL_SECONDS:
        index_url = _index_url_from_cmd(cmd)
        if index_url and not probe_index(index_url):
            if _take_cancel(owner):
                return CANCEL_EXIT, []
            logger.warning("pip 源快速探测不通，跳过本次尝试: %s", index_url)
            return NETWORK_EXIT, [f"Could not fetch URL {index_url}: preflight probe failed"]
    proc = child_guard.track(subprocess.Popen(cmd, **spawn_kwargs(env)), owner)
    try:
        code, lines = _pump(proc, timeout, stall_timeout, on_line)
    finally:
        if proc.poll() is None:
            _stop(proc)
        child_guard.untrack(proc)
    if _take_cancel(owner):
        return CANCEL_EXIT, lines
    return code, lines


def _pump(proc: subprocess.Popen, timeout: float, stall_timeout: float,
          on_line: Optional[Callable[[str, list[str]], None]]) -> tuple[int, list[str]]:
    assert proc.stdout is not None
    out: "queue.Queue[Optional[str]]" = queue.Queue()

    def _read() -> None:
        try:
            for line in iter(proc.stdout.readline, ""):
                out.put(line)
        except Exception:
            pass
        finally:
            out.put(None)

    threading.Thread(target=_read, name="pip-output", daemon=True).start()
    started = last = time.monotonic()
    lines: list[str] = []
    no_wheel = False
    network = False
    while True:
        now = time.monotonic()
        wait = min(started + timeout - now, last + stall_timeout - now)
        if wait <= 0:
            _stop(proc)
            return TIMEOUT_EXIT, lines
        try:
            item = out.get(timeout=wait)
        except queue.Empty:
            _stop(proc)
            return TIMEOUT_EXIT, lines
        if item is None:
            break
        line = item.rstrip()
        if not line:
            continue
        lines.append(line)
        lines[:] = lines[-40:]
        low = line.lower()
        # pip's retry warnings are not forward progress; resetting `last` on them lets a
        # blackholed official index burn several minutes before stall_timeout triggers fallback.
        if not low.startswith("warning: retrying"):
            last = time.monotonic()
        if any(marker in low for marker in SOURCE_BUILD_MARKERS):
            logger.warning("pip 要从源码编译，已停止: %s", line[:200])
            _stop(proc)
            return SOURCE_BUILD_EXIT, lines
        if any(marker in low for marker in NETWORK_MARKERS):
            network = True
        elif any(marker in low for marker in NO_WHEEL_MARKERS):
            no_wheel = True
        if on_line:
            on_line(line, lines)
    code = proc.wait()
    if code != 0:
        return classify(code, lines, network=network, no_wheel=no_wheel), lines
    return code, lines


def classify(code: int, lines: list[str], *, network: Optional[bool] = None,
             no_wheel: Optional[bool] = None) -> int:
    """Exit code -> NETWORK_EXIT / NO_WHEEL_EXIT / code. Network errors win over "no matching
    distribution": when nothing could be fetched pip reports that too."""
    if code == 0:
        return 0
    lows = [line.lower() for line in lines]
    if network is None:
        network = any(m in low for low in lows for m in NETWORK_MARKERS)
    if no_wheel is None:
        no_wheel = any(m in low for low in lows for m in NO_WHEEL_MARKERS)
    if network:
        return NETWORK_EXIT
    if no_wheel:
        return NO_WHEEL_EXIT
    return code


def reason(code: int) -> str:
    return {TIMEOUT_EXIT: "超时", SOURCE_BUILD_EXIT: "需要源码编译", NO_WHEEL_EXIT: "没有可用 wheel",
            CANCEL_EXIT: "已取消", NETWORK_EXIT: "网络不通"}.get(code, f"退出码 {code}")


def run_plan(plan: Plan, command_for: Callable[[Optional[str]], list[str]],
             run: Callable[[list[str], float, float, str], int],
             on_switch: Optional[Callable[[str, str, str], None]] = None, what: str = "组件") -> tuple[int, list[str]]:
    """按 plan 逐个源尝试，返回 (最后的退出码, ["pypi: 超时", ...])。

    `run(cmd, timeout, stall, label)` 跑一次并返回退出码。官方源报“没有可用 wheel”时仍试镜像；
    镜像也没有就停。
    """
    failures: list[str] = []
    code = 1
    for i, (label, url) in enumerate(plan):
        if i:
            logger.warning("%s 从 %s 安装失败（%s），改用 %s", what, plan[i - 1][0], failures[-1], label)
            if on_switch:
                on_switch(plan[i - 1][0], label, failures[-1])
        code = run(command_for(url), budget(label, len(plan)), stall_budget(label, len(plan)), label)
        if code == 0:
            return 0, failures
        failures.append(f"{label}: {reason(code)}")
        if code == CANCEL_EXIT or (code == NO_WHEEL_EXIT and label != "pypi"):
            break
    return code, failures


def error_code(code: int, failures: list[str]) -> str:
    """Stable code for the UI (translated there): pip_network | pip_no_wheel | pip_source_build |
    pip_timeout | pip_cancelled | pip_failed."""
    if code == CANCEL_EXIT:
        return "pip_cancelled"
    if code == NETWORK_EXIT or (code == TIMEOUT_EXIT and any(f.endswith("网络不通") for f in failures)):
        return "pip_network"
    if code == NO_WHEEL_EXIT:
        return "pip_no_wheel"
    if code == SOURCE_BUILD_EXIT:
        return "pip_source_build"
    if code == TIMEOUT_EXIT:
        return "pip_timeout"
    return "pip_failed"


def failure_message(code: int, failures: list[str], what: str) -> str:
    if code == CANCEL_EXIT:
        return "安装已取消"
    if error_code(code, failures) == "pip_network":
        return NETWORK_MESSAGE
    if code == NO_WHEEL_EXIT:
        return f"安装失败：当前系统没有可用的{what}预编译包。请把 AutoClip 更新到最新版。"
    if code == SOURCE_BUILD_EXIT:
        return "安装失败：没有拿到预编译包，已停止从源码编译。请检查网络后重试。"
    if len(failures) > 1:
        return "安装失败：官方 PyPI 和国内镜像都没有装好。请检查网络后重试。"
    if code == TIMEOUT_EXIT:
        return "安装失败：下载超时。请检查网络后重试。"
    return f"安装失败（pip 退出码 {code}）"
