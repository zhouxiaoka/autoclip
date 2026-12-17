"""Playwright/Chromium network & local-file sandbox for Studio HTML template rendering.

Every Playwright page that renders template HTML (bundled, cloned, or externally
imported) MUST install this route guard before ``page.goto(...)`` so untrusted
template markup/scripts cannot:
  - Exfiltrate data or perform SSRF via ``http://``, ``https://``, ``ws://``, ``wss://``;
  - Read arbitrary local files (e.g. ``file:///etc/passwd`` or ``settings.json``)
    outside the explicitly allowed rendering root directories.

Allowed URLs:
  - ``about:blank``
  - ``data:...`` and ``blob:...`` (inline data URIs / canvas blobs)
  - ``file://...`` ONLY when the resolved canonical path stays inside ``allowed_roots``
    (blocks ``..`` traversal and symlinks escaping the sandbox roots).
"""
from __future__ import annotations

import logging
import os
from collections.abc import Iterable
from pathlib import Path
from urllib.parse import unquote, urlparse

logger = logging.getLogger(__name__)

_ALLOWED_INLINE_SCHEMES = frozenset({"data", "blob"})
# AutoClip's bundled read-only asset directories used by HTML templates and overlays.
BUNDLED_FONTS_ROOT = (Path(__file__).resolve().parents[2] / "assets" / "fonts").resolve()
BUNDLED_AUTOMOTION_SDK_ROOT = (Path(__file__).resolve().parents[2] / "assets" / "automotion_sdk").resolve()


def _file_url_to_path(url: str) -> Path | None:
    parsed = urlparse(url)
    if parsed.scheme.lower() != "file":
        return None
    # Reject remote UNC / non-local file hosts (e.g. file://attacker.example/share)
    if parsed.netloc and parsed.netloc.lower() != "localhost":
        return None
    raw_path = unquote(parsed.path or "")
    if not raw_path:
        return None
    # On Windows, file:///C:/foo has a leading '/' before the drive letter.
    if os.name == "nt" and len(raw_path) >= 3 and raw_path[0] == "/" and raw_path[2] == ":":
        raw_path = raw_path[1:]
    try:
        return Path(raw_path).resolve()
    except (OSError, ValueError):
        return None


def _normalize_roots(allowed_roots: Iterable[Path]) -> tuple[Path, ...]:
    roots: list[Path] = []
    for root in allowed_roots:
        try:
            resolved = Path(root).resolve()
        except (OSError, ValueError):
            continue
        if resolved not in roots:
            roots.append(resolved)
    return tuple(roots)


def is_allowed_sandbox_url(url: str, allowed_roots: Iterable[Path]) -> bool:
    """Return True iff *url* is permitted inside the Chromium rendering sandbox."""
    if not isinstance(url, str):
        return False
    cleaned = url.strip()
    if not cleaned:
        return False
    lower = cleaned.lower()
    if lower == "about:blank":
        return True
    parsed = urlparse(cleaned)
    scheme = (parsed.scheme or "").lower()
    if scheme in _ALLOWED_INLINE_SCHEMES:
        return True
    if scheme != "file":
        return False
    target = _file_url_to_path(cleaned)
    if target is None:
        return False
    for root in _normalize_roots(allowed_roots):
        if target.is_relative_to(root):
            return True
    return False


def _sandbox_target(page):
    """Prefer BrowserContext so route guards cover main page, iframes, and window.open() popups."""
    ctx = getattr(page, "context", None)
    return ctx if (ctx is not None and hasattr(ctx, "route")) else page


async def install_async_sandbox(page, allowed_roots: Iterable[Path]) -> None:
    """Attach an async ``route('**/*', ...)`` + WebSocket sandbox guard (BrowserContext-scoped when available)."""
    roots = _normalize_roots((*allowed_roots, BUNDLED_FONTS_ROOT))
    target = _sandbox_target(page)

    async def _guard(route) -> None:
        url = str(getattr(route.request, "url", "") or "")
        if is_allowed_sandbox_url(url, roots):
            await route.continue_()
        else:
            logger.warning("Chromium sandbox blocked request: %s", url[:160])
            await route.abort("blockedbyclient")

    await target.route("**/*", _guard)
    if hasattr(target, "route_web_socket"):
        async def _ws_guard(ws) -> None:
            url = str(getattr(ws, "url", "") or "")
            logger.warning("Chromium sandbox blocked WebSocket: %s", url[:160])
            await ws.close()

        await target.route_web_socket("**/*", _ws_guard)


def install_sync_sandbox(page, allowed_roots: Iterable[Path]) -> None:
    """Attach a sync ``route('**/*', ...)`` + WebSocket sandbox guard (BrowserContext-scoped when available)."""
    roots = _normalize_roots((*allowed_roots, BUNDLED_FONTS_ROOT))
    target = _sandbox_target(page)

    def _guard(route) -> None:
        url = str(getattr(route.request, "url", "") or "")
        if is_allowed_sandbox_url(url, roots):
            route.continue_()
        else:
            logger.warning("Chromium sandbox blocked request: %s", url[:160])
            route.abort("blockedbyclient")

    target.route("**/*", _guard)
    if hasattr(target, "route_web_socket"):
        def _ws_guard(ws) -> None:
            url = str(getattr(ws, "url", "") or "")
            logger.warning("Chromium sandbox blocked WebSocket: %s", url[:160])
            ws.close()

        target.route_web_socket("**/*", _ws_guard)
