"""Access-control guard for sensitive configuration endpoints (/api/v1/settings/*).

Policy (GitHub #1240):
- When ``AUTOCLIP_API_TOKEN`` is set: every request must present a matching token via
  ``Authorization: Bearer <token>`` or ``X-AutoClip-Token: <token>`` (constant-time comparison).
  Missing or mismatched tokens return HTTP 401.
- When ``AUTOCLIP_API_TOKEN`` is unset: only loopback requests (``127.0.0.1``, ``::1``,
  ``::ffff:127.0.0.1``, ``localhost``, or in-process ASGI ``testclient`` without non-loopback
  forwarding headers) are permitted. Non-loopback requests return HTTP 403.
"""
from __future__ import annotations

import hmac
import ipaddress
import logging
import os

from fastapi import HTTPException, Request

logger = logging.getLogger(__name__)


def configured_api_token() -> str:
    return (os.getenv("AUTOCLIP_API_TOKEN") or "").strip()


def is_loopback_host(host: str | None) -> bool:
    if not host:
        return False
    cleaned = host.strip().lower()
    if cleaned.startswith("[") and cleaned.endswith("]"):
        cleaned = cleaned[1:-1]
    if "%" in cleaned:
        cleaned = cleaned.split("%", 1)[0]
    if cleaned in {"localhost", "127.0.0.1", "::1"}:
        return True
    try:
        addr = ipaddress.ip_address(cleaned)
        if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
            return addr.ipv4_mapped.is_loopback
        return addr.is_loopback
    except ValueError:
        return False


def _request_is_loopback(request: Request) -> bool:
    # If a local reverse proxy forwards external traffic, the leftmost X-Forwarded-For hop
    # reveals the remote client and must NOT be treated as loopback.
    xff = (request.headers.get("x-forwarded-for") or "").strip()
    if xff:
        first_hop = xff.split(",", 1)[0].strip()
        if first_hop and not is_loopback_host(first_hop):
            return False

    x_real_ip = (request.headers.get("x-real-ip") or "").strip()
    if x_real_ip and not is_loopback_host(x_real_ip):
        return False

    client_host = request.client.host if request.client else ""
    if client_host == "testclient":
        return True
    return is_loopback_host(client_host)


def _extract_request_token(request: Request) -> str:
    auth = (request.headers.get("authorization") or "").strip()
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return (request.headers.get("x-autoclip-token") or "").strip()


def require_settings_access(request: Request) -> None:
    """FastAPI dependency enforcing token auth or loopback-only access on /api/v1/settings/*."""
    expected = configured_api_token()
    if expected:
        provided = _extract_request_token(request)
        if not provided or not hmac.compare_digest(provided.encode("utf-8"), expected.encode("utf-8")):
            raise HTTPException(
                status_code=401,
                detail="未授权：请提供有效的 AUTOCLIP_API_TOKEN（Authorization: Bearer 或 X-AutoClip-Token）",
                headers={"WWW-Authenticate": "Bearer"},
            )
        return

    if not _request_is_loopback(request):
        raise HTTPException(
            status_code=403,
            detail="禁止从非本机地址访问设置接口：请在服务端设置 AUTOCLIP_API_TOKEN 环境变量后重试",
        )


def warn_if_non_loopback_without_token(host: str | None = None) -> bool:
    """Log a clear startup warning if bound to a non-loopback host without AUTOCLIP_API_TOKEN."""
    bind_host = (host or os.getenv("AUTOCLIP_HOST") or os.getenv("AUTOCLIP_BIND_HOST") or "").strip()
    if not bind_host or is_loopback_host(bind_host):
        return False
    if configured_api_token():
        return False
    logger.warning(
        "SECURITY WARNING: AutoClip is bound to non-loopback host '%s' without AUTOCLIP_API_TOKEN. "
        "Non-loopback requests to /api/v1/settings/* will be rejected with HTTP 403. "
        "Set AUTOCLIP_API_TOKEN if remote configuration access is required.",
        bind_host,
    )
    return True
