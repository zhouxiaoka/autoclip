"""Global API token authentication middleware for non-loopback and token-protected deployments.

Policy:
  - Health checks and non-``/api/`` routes (static SPA assets, docs) pass through.
  - ``OPTIONS`` CORS preflight requests pass through.
  - If ``AUTOCLIP_API_TOKEN`` is configured: every ``/api/*`` request (except health endpoints)
    must supply a matching ``Authorization: Bearer <token>`` or ``X-AutoClip-Token: <token>``
    header (constant-time ``hmac.compare_digest``). Missing/invalid tokens receive ``401``.
  - If ``AUTOCLIP_API_TOKEN`` is unset:
    - Loopback peers (``127.0.0.1``, ``::1``, ``localhost``, ``testclient``, or any loopback IP)
      are allowed seamlessly (desktop app, local CLI, and TestClient suites).
    - Non-loopback peers fail closed with ``403`` unless ``AUTOCLIP_ALLOW_UNAUTHENTICATED_LAN=1``
      is explicitly opted into.
"""
from __future__ import annotations

import hmac
import ipaddress
import os

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost", "testclient"})
_PUBLIC_API_PATHS = frozenset({
    "/api/v1/health",
    "/api/v1/health/",
    "/api/v1/system/health",
})


def _header(scope: Scope, name: bytes) -> str:
    for key, value in scope.get("headers") or ():
        if key == name:
            return value.decode("latin-1").strip()
    return ""


def is_loopback_client(scope: Scope) -> bool:
    """Return True when the direct TCP peer is loopback (or Starlette TestClient)."""
    client = scope.get("client")
    if not client or not isinstance(client, (tuple, list)) or not client[0]:
        return False
    host = str(client[0]).strip().lower().strip("[]")
    if host in _LOOPBACK_HOSTS:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _in_docker_container() -> bool:
    return (os.getenv("AUTOCLIP_IN_DOCKER") or "").strip() == "1" or os.path.exists("/.dockerenv")


def _host_header_is_loopback(scope: Scope) -> bool:
    host = _header(scope, b"host").strip().lower()
    if not host:
        return False
    if host.startswith("["):
        hostname = host.split("]")[0] + "]"
    else:
        hostname = host.rsplit(":", 1)[0] if ":" in host else host
    return hostname in {"127.0.0.1", "localhost", "::1", "[::1]"}


_DOCKER_BRIDGE_NETS = (
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("192.168.0.0/16"),
)


def _is_docker_host_loopback(scope: Scope) -> bool:
    """Allow host-to-container localhost requests forwarded across the Docker bridge."""
    if not _in_docker_container() or not _host_header_is_loopback(scope):
        return False
    client = scope.get("client")
    if not client or not isinstance(client, (tuple, list)) or not client[0]:
        return False
    host = str(client[0]).strip().lower().strip("[]")
    try:
        addr = ipaddress.ip_address(host)
    except ValueError:
        return False
    return addr.version == 4 and any(addr in net for net in _DOCKER_BRIDGE_NETS)


def _extract_presented_token(scope: Scope) -> str:
    auth = _header(scope, b"authorization")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return _header(scope, b"x-autoclip-token")


class ApiTokenAuthMiddleware:
    """Pure ASGI authentication guard protecting all ``/api/*`` endpoints."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return

        path = str(scope.get("path") or "")
        if not path.startswith("/api/") or path in _PUBLIC_API_PATHS:
            await self.app(scope, receive, send)
            return

        if scope["type"] == "http" and str(scope.get("method") or "GET").upper() == "OPTIONS":
            await self.app(scope, receive, send)
            return

        configured_token = (os.getenv("AUTOCLIP_API_TOKEN") or "").strip()
        if configured_token:
            presented = _extract_presented_token(scope)
            if not presented or not hmac.compare_digest(presented, configured_token):
                await self._reject(
                    scope,
                    receive,
                    send,
                    status_code=401,
                    detail="需要有效的 API 访问令牌",
                    error_code="authentication",
                )
                return
            await self.app(scope, receive, send)
            return

        if is_loopback_client(scope) or _is_docker_host_loopback(scope):
            await self.app(scope, receive, send)
            return

        if (os.getenv("AUTOCLIP_ALLOW_UNAUTHENTICATED_LAN") or "").strip() == "1":
            await self.app(scope, receive, send)
            return

        await self._reject(
            scope,
            receive,
            send,
            status_code=403,
            detail="非本机访问需配置 AUTOCLIP_API_TOKEN 环境变量",
            error_code="permission_denied",
        )

    async def _reject(
        self,
        scope: Scope,
        receive: Receive,
        send: Send,
        *,
        status_code: int,
        detail: str,
        error_code: str,
    ) -> None:
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})
            return
        response = JSONResponse(
            status_code=status_code,
            content={"detail": detail, "error_code": error_code},
            headers={"WWW-Authenticate": "Bearer"} if status_code == 401 else None,
        )
        await response(scope, receive, send)
