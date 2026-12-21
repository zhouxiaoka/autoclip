"""TDD security regressions for GitHub #1312 (Web & Docker DNS Rebinding bypass, CVSS 7.1).

Reproduces the exact PoC before fix and verifies full containment after fix:
- mode="web" & Docker enforce Host allowlist on GET, PUT, POST, DELETE, and WebSocket.
- Attacker rebinding `attacker.example:8000` -> `127.0.0.1` gets 403 `host_not_allowed` on
  GET /api/v1/settings/, GET /api/v1/projects/, PUT /api/v1/settings/,
  POST /api/v1/settings/paths/data-directory, and WebSocket.
- Malformed / spoofed Host headers (`localhost.attacker.com`, `127.0.0.1@attacker.com`,
  duplicate Host headers) are strictly rejected.
- Legitimate loopback (`127.0.0.1`, `localhost`, `[::1]`), `AUTOCLIP_ALLOWED_ORIGINS` host
  inheritance, and explicit `AUTOCLIP_ALLOWED_HOSTS` work seamlessly in web/docker mode.
- Desktop mode (`enforce_local_host=True`) strictly allows loopback only even if
  `AUTOCLIP_ALLOWED_HOSTS` is set.
- `X-Forwarded-Host` with `trust_proxy` must also match allowed hosts.
"""
from __future__ import annotations

import asyncio
import json

import pytest

from backend.core.local_origin_guard import LocalOriginGuard


def _ok_app():
    async def app(scope, receive, send):
        if scope["type"] == "websocket":
            await send({"type": "websocket.accept"})
            return
        await send({
            "type": "http.response.start",
            "status": 200,
            "headers": [(b"content-type", b"application/json")],
        })
        await send({"type": "http.response.body", "body": b'{"ok":true}'})

    return app


def _asgi_call(
    app,
    *,
    method: str = "GET",
    path: str = "/api/v1/settings/",
    headers: list[tuple[str, str]] | None = None,
    client: tuple[str, int] = ("127.0.0.1", 54321),
    scope_type: str = "http",
) -> tuple[int, bytes]:
    raw_headers = [
        (k.lower().encode("latin-1"), v.encode("latin-1"))
        for k, v in (headers or [])
    ]
    scope = {
        "type": scope_type,
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "ws" if scope_type == "websocket" else "http",
        "path": path,
        "raw_path": path.encode("latin-1"),
        "query_string": b"",
        "headers": raw_headers,
        "client": client,
        "server": ("127.0.0.1", 8000),
    }
    sent: list[dict] = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: dict):
        sent.append(message)

    asyncio.run(app(scope, receive, send))
    if scope_type == "websocket":
        close_msg = next((m for m in sent if m["type"] == "websocket.close"), None)
        return (close_msg["code"] if close_msg else 0), b""
    start = next(m for m in sent if m["type"] == "http.response.start")
    body = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    return start["status"], body


@pytest.mark.parametrize(
    "method,path",
    [
        ("GET", "/api/v1/settings/"),
        ("GET", "/api/v1/projects/"),
        ("PUT", "/api/v1/settings/"),
        ("POST", "/api/v1/settings/paths/data-directory"),
    ],
)
def test_1312_web_mode_blocks_dns_rebinding_http_poc(monkeypatch, method, path):
    monkeypatch.delenv("AUTOCLIP_ALLOWED_HOSTS", raising=False)
    monkeypatch.delenv("AUTOCLIP_ALLOWED_ORIGINS", raising=False)
    app = LocalOriginGuard(_ok_app(), origins=("http://localhost:3000",), enforce_local_host=False)

    status, body = _asgi_call(
        app,
        method=method,
        path=path,
        headers=[
            ("Host", "attacker.example:8000"),
            ("Origin", "http://attacker.example:8000"),
        ],
    )
    assert status == 403
    assert json.loads(body)["error_code"] == "host_not_allowed"


def test_1312_web_mode_blocks_dns_rebinding_websocket(monkeypatch):
    monkeypatch.delenv("AUTOCLIP_ALLOWED_HOSTS", raising=False)
    monkeypatch.delenv("AUTOCLIP_ALLOWED_ORIGINS", raising=False)
    app = LocalOriginGuard(_ok_app(), origins=("http://localhost:3000",), enforce_local_host=False)

    close_code, _ = _asgi_call(
        app,
        path="/ws/progress",
        scope_type="websocket",
        headers=[
            ("Host", "attacker.example:8000"),
            ("Origin", "http://attacker.example:8000"),
        ],
    )
    assert close_code == 1008


@pytest.mark.parametrize(
    "bad_host",
    [
        "localhost.attacker.com:8000",
        "127.0.0.1@attacker.com:8000",
        "127.0.0.1:8000/evil",
        "127.0.0.1:notaport",
        "localhost attacker.com",
        "[::1].attacker.com:8000",
    ],
)
def test_1312_rejects_malformed_and_spoofed_host_headers(monkeypatch, bad_host):
    monkeypatch.delenv("AUTOCLIP_ALLOWED_HOSTS", raising=False)
    app = LocalOriginGuard(_ok_app(), origins=("http://localhost:3000",), enforce_local_host=False)

    status, body = _asgi_call(app, headers=[("Host", bad_host)])
    assert status == 403
    assert json.loads(body)["error_code"] == "host_not_allowed"


def test_1312_rejects_duplicate_host_headers(monkeypatch):
    monkeypatch.delenv("AUTOCLIP_ALLOWED_HOSTS", raising=False)
    app = LocalOriginGuard(_ok_app(), origins=("http://localhost:3000",), enforce_local_host=False)

    status, body = _asgi_call(
        app,
        headers=[("Host", "127.0.0.1:8000"), ("Host", "attacker.example:8000")],
    )
    assert status == 403
    assert json.loads(body)["error_code"] == "host_not_allowed"


def test_1312_allows_loopback_inherited_origins_and_explicit_allowed_hosts(monkeypatch):
    monkeypatch.delenv("AUTOCLIP_ALLOWED_HOSTS", raising=False)
    monkeypatch.delenv("AUTOCLIP_ALLOWED_ORIGINS", raising=False)
    app = LocalOriginGuard(_ok_app(), origins=("http://localhost:3000",), enforce_local_host=False)

    for ok_host in ("127.0.0.1:8000", "localhost:8000", "[::1]:8000", "LOCALHOST:3000"):
        status, _ = _asgi_call(app, headers=[("Host", ok_host)])
        assert status == 200, ok_host

    # Inherited from AUTOCLIP_ALLOWED_ORIGINS
    monkeypatch.setenv("AUTOCLIP_ALLOWED_ORIGINS", "https://clip.my-nas.internal:8443")
    status, _ = _asgi_call(
        app,
        method="POST",
        path="/api/v1/settings/",
        headers=[
            ("Host", "clip.my-nas.internal:8443"),
            ("Origin", "https://clip.my-nas.internal:8443"),
        ],
    )
    assert status == 200

    # Explicit AUTOCLIP_ALLOWED_HOSTS
    monkeypatch.delenv("AUTOCLIP_ALLOWED_ORIGINS", raising=False)
    monkeypatch.setenv("AUTOCLIP_ALLOWED_HOSTS", "192.168.1.20, autoclip.lan")
    status, _ = _asgi_call(
        app,
        method="POST",
        path="/api/v1/settings/",
        headers=[
            ("Host", "192.168.1.20:8000"),
            ("Origin", "http://192.168.1.20:8000"),
        ],
    )
    assert status == 200


def test_1312_desktop_mode_never_weakened_by_allowed_hosts(monkeypatch):
    monkeypatch.setenv("AUTOCLIP_ALLOWED_HOSTS", "attacker.example, 192.168.1.20")
    app = LocalOriginGuard(_ok_app(), origins=("tauri://localhost",), enforce_local_host=True)

    status, body = _asgi_call(app, headers=[("Host", "192.168.1.20:8000")])
    assert status == 403
    assert json.loads(body)["error_code"] == "host_not_allowed"

    status, _ = _asgi_call(app, headers=[("Host", "127.0.0.1:51234")])
    assert status == 200


def test_1312_forwarded_host_must_also_match_allowed_hosts_when_trust_proxy(monkeypatch):
    monkeypatch.setenv("AUTOCLIP_TRUST_PROXY", "1")
    monkeypatch.delenv("AUTOCLIP_ALLOWED_HOSTS", raising=False)
    monkeypatch.delenv("AUTOCLIP_ALLOWED_ORIGINS", raising=False)
    app = LocalOriginGuard(_ok_app(), origins=("http://localhost:3000",), enforce_local_host=False)

    # Even with loopback Host + trust_proxy=1, an unallowlisted X-Forwarded-Host must NOT authorize Origin
    status, body = _asgi_call(
        app,
        method="POST",
        path="/api/v1/settings/",
        headers=[
            ("Host", "127.0.0.1:8000"),
            ("Origin", "https://evil.example"),
            ("X-Forwarded-Host", "evil.example"),
        ],
    )
    assert status == 403
    assert json.loads(body)["error_code"] == "origin_not_allowed"

    # Once allowlisted via AUTOCLIP_ALLOWED_HOSTS, trusted proxy X-Forwarded-Host succeeds
    monkeypatch.setenv("AUTOCLIP_ALLOWED_HOSTS", "clip.example.com")
    status, _ = _asgi_call(
        app,
        method="POST",
        path="/api/v1/settings/",
        headers=[
            ("Host", "127.0.0.1:8000"),
            ("Origin", "https://clip.example.com"),
            ("X-Forwarded-Host", "clip.example.com"),
        ],
    )
    assert status == 200


def test_1312_testserver_host_rejected_for_real_tcp_peers_allowed_only_for_in_process_testclient(monkeypatch):
    monkeypatch.delenv("AUTOCLIP_ALLOWED_HOSTS", raising=False)
    monkeypatch.delenv("AUTOCLIP_ALLOWED_ORIGINS", raising=False)
    app = LocalOriginGuard(_ok_app(), origins=("http://localhost:3000",), enforce_local_host=False)

    # Real TCP loopback peer sending Host: testserver MUST be rejected (never widen real network allowlist)
    status, body = _asgi_call(app, headers=[("Host", "testserver")], client=("127.0.0.1", 5555))
    assert status == 403
    assert json.loads(body)["error_code"] == "host_not_allowed"

    # Real external TCP peer sending Host: testserver MUST be rejected
    status, body = _asgi_call(app, headers=[("Host", "testserver")], client=("203.0.113.10", 4444))
    assert status == 403
    assert json.loads(body)["error_code"] == "host_not_allowed"

    # In-process Starlette TestClient (client=("testclient", 50000)) sending default Host: testserver is allowed
    status, _ = _asgi_call(app, headers=[("Host", "testserver")], client=("testclient", 50000))
    assert status == 200

    # In-process TestClient sending an unallowlisted attacker Host is still strictly rejected
    status, body = _asgi_call(app, headers=[("Host", "attacker.example:8000")], client=("testclient", 50000))
    assert status == 403
    assert json.loads(body)["error_code"] == "host_not_allowed"
