"""Shared authorization for local-only desktop endpoints."""
from __future__ import annotations

import hmac
import ipaddress

from fastapi import Request


def loopback(request: Request) -> bool:
    host = request.client.host if request.client else ""
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def authorized(token: str | None) -> bool:
    from backend.core import launch_token

    expected = launch_token.get()
    return bool(expected) and bool(token) and hmac.compare_digest(token.encode(), expected.encode())


__all__ = ["authorized", "loopback"]
