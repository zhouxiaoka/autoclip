"""
本地后端的来源守卫。

后端没有登录态，任何能发 HTTP 请求到它的页面都能读设置里的 API Key、触发导入和发布。
浏览器里打开的普通网页也能向 127.0.0.1 发请求，所以要在服务端拦：

1. CORS 只对 AutoClip 自己的前端放行，其他网页读不到响应。
2. 所有模式（desktop / web / docker）默认开启 Host 白名单校验，挡住 DNS Rebinding：
   - 桌面模式严格仅允许本地回环 Host（127.0.0.1 / localhost / ::1 / [::1] / testclient）；
   - Web / Docker 模式默认允许本地回环 Host，自动继承 AUTOCLIP_ALLOWED_ORIGINS 中的主机名，
     并支持通过 AUTOCLIP_ALLOWED_HOSTS（逗号分隔）显式追加局域网 IP 或反代域名。
3. 带 Origin 的写请求（POST/PUT/PATCH/DELETE）与 WebSocket 必须来自允许的来源，
   或与已通过白名单校验的 Host / 受信任代理 X-Forwarded-Host 同源。

CLI、curl、Tauri 的 reqwest 不带 Origin，照常放行。
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
from collections.abc import Iterable
from urllib.parse import urlsplit

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

logger = logging.getLogger(__name__)

# Tauri 2：macOS / Linux 为 tauri://localhost，Windows 为 http(s)://tauri.localhost；3000 是 Vite 开发端口
DEFAULT_ALLOWED_ORIGINS = (
    "tauri://localhost",
    "http://tauri.localhost",
    "https://tauri.localhost",
    "http://localhost:3000",
    "http://127.0.0.1:3000",
)

LOCAL_HOSTNAMES = frozenset({"127.0.0.1", "localhost", "::1", "[::1]", "testclient"})
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
# 拒绝前最多读掉多少请求体、等多久（W157-F5）
DRAIN_LIMIT_BYTES = 1024 * 1024
DRAIN_TIMEOUT_SEC = 5.0

_IPV6_HOST_RE = re.compile(r"^\[([0-9a-fA-F:]+)\](?::(\d{1,5}))?$")
_HOST_CHARS_RE = re.compile(r"^[a-z0-9.-]+$")


def allowed_origins() -> list[str]:
    extra = [o.strip().rstrip("/") for o in os.getenv("AUTOCLIP_ALLOWED_ORIGINS", "").split(",") if o.strip()]
    return list(dict.fromkeys([*DEFAULT_ALLOWED_ORIGINS, *extra]))


def _headers(scope: Scope, name: bytes) -> list[str]:
    return [value.decode("latin-1") for key, value in (scope.get("headers") or ()) if key == name]


def _header(scope: Scope, name: bytes) -> str:
    vals = _headers(scope, name)
    return vals[0] if vals else ""


def _parse_hostname(raw_host: str) -> str | None:
    """Strictly parse an HTTP Host / X-Forwarded-Host header into a normalized lowercase hostname.

    Returns ``None`` on malformed inputs (whitespace, userinfo ``@``, paths ``/``, invalid ports,
    wildcards, or trailing junk after IPv6 brackets) so they fail closed.
    """
    if not raw_host:
        return None
    host = raw_host.strip().lower()
    if not host or any(ch.isspace() or ch in "@,/\\;*" for ch in host):
        return None
    if host.startswith("["):
        m = _IPV6_HOST_RE.fullmatch(host)
        if not m:
            return None
        port_s = m.group(2)
        if port_s is not None and not (1 <= int(port_s) <= 65535):
            return None
        return f"[{m.group(1)}]"
    if host.count(":") > 1:
        # Bare IPv6 literal without brackets (e.g., "::1" from env config)
        if re.fullmatch(r"[0-9a-f:]+", host):
            return f"[{host}]"
        return None
    if ":" in host:
        host_part, port_part = host.rsplit(":", 1)
        if not port_part.isdigit() or not (1 <= int(port_part) <= 65535):
            return None
        host = host_part
    if not host or host.startswith(".") or host.endswith(".") or ".." in host:
        return None
    if not _HOST_CHARS_RE.fullmatch(host):
        return None
    return host


def _hostname(host: str) -> str:
    return _parse_hostname(host) or ""


def _origin_hostname(origin: str) -> str | None:
    if not origin:
        return None
    parsed = urlsplit(origin.strip())
    if not parsed.netloc:
        return None
    return _parse_hostname(parsed.netloc)


def allowed_hosts(origins: Iterable[str] = (), *, enforce_local_host: bool = False) -> frozenset[str]:
    """Build the effective Host allowlist.

    Desktop mode (``enforce_local_host=True``) strictly allows loopback hosts only.
    Web/Docker mode allows loopback hosts plus hostnames inherited from ``AUTOCLIP_ALLOWED_ORIGINS``
    and explicitly listed in ``AUTOCLIP_ALLOWED_HOSTS``.
    """
    if enforce_local_host:
        return LOCAL_HOSTNAMES
    hosts: set[str] = set(LOCAL_HOSTNAMES)
    for origin in origins:
        h = _origin_hostname(origin)
        if h:
            hosts.add(h)
    for origin in os.getenv("AUTOCLIP_ALLOWED_ORIGINS", "").split(","):
        h = _origin_hostname(origin)
        if h:
            hosts.add(h)
    for raw in os.getenv("AUTOCLIP_ALLOWED_HOSTS", "").split(","):
        h = _parse_hostname(raw)
        if h:
            hosts.add(h)
    return frozenset(hosts)


def is_same_origin(origin: str, host: str) -> bool:
    """Origin 的 host:port 与请求 Host 一致（Docker 直接访问 :8000 或反代保留 Host 的情况）。"""
    if not origin or not host:
        return False
    parsed = urlsplit(origin)
    return bool(parsed.netloc) and parsed.netloc.lower() == host.strip().lower()


class LocalOriginGuard:
    def __init__(self, app: ASGIApp, origins: Iterable[str], enforce_local_host: bool) -> None:
        self.app = app
        self.origins = {o.lower() for o in origins}
        self.enforce_local_host = enforce_local_host

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return

        host_headers = _headers(scope, b"host")
        if len(host_headers) > 1:
            await self._reject(scope, receive, send, "host_not_allowed")
            return
        host = host_headers[0] if host_headers else ""
        effective_hosts = allowed_hosts(self.origins, enforce_local_host=self.enforce_local_host)
        client = scope.get("client")
        is_in_process_testclient = bool(client and len(client) >= 1 and client[0] == "testclient")
        if host:
            parsed_host = _parse_hostname(host)
            if not parsed_host or (
                parsed_host not in effective_hosts
                and not (is_in_process_testclient and parsed_host == "testserver")
            ):
                await self._reject(scope, receive, send, "host_not_allowed")
                return

        origin = _header(scope, b"origin").rstrip("/").lower()
        method = scope.get("method", "GET").upper()
        cross_site_write = scope["type"] == "http" and method not in SAFE_METHODS
        if origin and (cross_site_write or scope["type"] == "websocket"):
            from backend.core.api_auth import is_loopback_client

            trust_proxy = is_loopback_client(scope) or (os.getenv("AUTOCLIP_TRUST_PROXY") or "").strip() == "1"
            raw_forwarded = _header(scope, b"x-forwarded-host") if trust_proxy else ""
            forwarded_host = raw_forwarded.split(",", 1)[0].strip() if raw_forwarded else ""
            forwarded_allowed = bool(
                forwarded_host
                and (_parse_hostname(forwarded_host) in effective_hosts)
                and is_same_origin(origin, forwarded_host)
            )
            trusted = (
                origin in self.origins
                or is_same_origin(origin, host)
                or forwarded_allowed
            )
            if not trusted:
                await self._reject(scope, receive, send, "origin_not_allowed")
                return

        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        response_started = False

        async def tracked_send(message):
            nonlocal response_started
            if message.get("type") == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, receive, tracked_send)
        except RuntimeError as exc:
            # Starlette FileResponse.__call__ converts pre-header os.stat FileNotFoundError
            # into RuntimeError("File at path ... does not exist.").
            msg = str(exc)
            if not response_started and msg.startswith("File at path ") and msg.endswith(" does not exist."):
                response = JSONResponse(status_code=404, content={"detail": "文件不存在或已移除"})
                await response(scope, receive, send)
                return
            raise
        except FileNotFoundError:
            # Starlette FileResponse._handle_single_range sends 206 headers before
            # opening the file; if the project or export vanished concurrently,
            # terminate cleanly instead of bubbling an unhandled 500 to Sentry.
            if not response_started:
                response = JSONResponse(status_code=404, content={"detail": "文件不存在或已移除"})
                await response(scope, receive, send)
                return
            logger.debug("Streamed file vanished after response headers were sent")
            try:
                await send({"type": "http.response.body", "body": b"", "more_body": False})
            except Exception:  # noqa: BLE001 - client may have disconnected already
                pass

    async def _reject(self, scope: Scope, receive: Receive, send: Send, code: str) -> None:
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})
            return
        # W157-F5：先读完请求体再回 403。客户端带 Connection: close（urllib 默认如此）时，
        # uvicorn 回完就关连接；请求体还没读（或还在路上）时 Windows 会回 RST，
        # 客户端拿不到 403，只看到 ConnectionAbortedError 10053 / 10054。
        await _drain_body(receive)
        response = JSONResponse(
            status_code=403,
            content={"detail": "请求来源不被允许", "error_code": code},
        )
        await response(scope, receive, send)


async def _drain_body(receive: Receive) -> None:
    """读掉请求体（有上限、有超时），让服务端关连接时内核里没有未读数据。"""
    async def drain() -> None:
        total = 0
        while True:
            message = await receive()
            if message.get("type") != "http.request":
                return  # http.disconnect
            total += len(message.get("body", b""))
            if not message.get("more_body", False) or total > DRAIN_LIMIT_BYTES:
                return

    try:
        await asyncio.wait_for(drain(), timeout=DRAIN_TIMEOUT_SEC)
    except asyncio.TimeoutError:
        pass
