"""Regression & static security contracts for P0/P1 hardening.

Covers:
  - P0-1: Path traversal & symlink escape containment in projects.py file/clip routes
  - P0-2: Global ApiTokenAuthMiddleware (loopback allow, non-loopback fail-closed, token auth)
  - P1-1: SSRF validation on Style Clone reference_url
  - P1-2: LocalOriginGuard X-Forwarded-Host spoofing defense
  - Static AST contract: zero ``shell=True`` and zero ``.extractall()`` under ``backend/``
"""
from __future__ import annotations

import ast
import asyncio
import json
import socket
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.api.v1 import projects as projects_api
from backend.api.v1.studio_routes import templates as templates_api
from backend.core import api_auth
from backend.core.api_auth import ApiTokenAuthMiddleware
from backend.core.failure_codes import UserFacingError
from backend.core.local_origin_guard import LocalOriginGuard
from backend.services.studio.templates.cloner_parts.media_and_vision import (
    resolve_and_validate_reference_url,
    validate_public_reference_url,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


# ---------------------------------------------------------------------------
# Helpers for raw ASGI scope invocation (allows controlling scope["client"])
# ---------------------------------------------------------------------------

def _asgi_request(
    app,
    *,
    method: str = "GET",
    path: str = "/api/v1/projects",
    headers: dict[str, str] | None = None,
    client: tuple[str, int] = ("127.0.0.1", 54321),
    scope_type: str = "http",
) -> tuple[int, dict[str, str], bytes]:
    raw_headers = [
        (k.lower().encode("latin-1"), v.encode("latin-1"))
        for k, v in (headers or {}).items()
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
        return (close_msg["code"] if close_msg else 0), {}, b""

    start = next(m for m in sent if m["type"] == "http.response.start")
    resp_headers = {
        k.decode("latin-1").lower(): v.decode("latin-1")
        for k, v in start.get("headers", [])
    }
    body = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    return start["status"], resp_headers, body


def _make_ok_asgi_app():
    async def ok_app(scope, receive, send):
        if scope["type"] == "websocket":
            await send({"type": "websocket.accept"})
            return
        await send({
            "type": "http.response.start",
            "status": 200,
            "headers": [(b"content-type", b"application/json")],
        })
        await send({"type": "http.response.body", "body": b'{"ok":true}'})

    return ok_app


# ---------------------------------------------------------------------------
# P0-1: Path traversal & cross-project IDOR in projects.py
# ---------------------------------------------------------------------------

class TestProjectsPathContainment:
    @pytest.mark.parametrize(
        "bad",
        ["", ".", "..", "../settings.json", "a/b", "a\\b", "clip*", "a?b", "a[0]"],
    )
    def test_validate_safe_path_segment_rejects_traversal_and_globs(self, bad):
        with pytest.raises(projects_api.HTTPException) as exc_info:
            projects_api._validate_safe_path_segment(bad, "filename")
        assert exc_info.value.status_code == 400

    def test_resolve_within_blocks_parent_and_symlink_escape(self, tmp_path):
        project_dir = tmp_path / "projects" / "proj1"
        project_dir.mkdir(parents=True)
        secret = tmp_path / "settings.json"
        secret.write_text('{"api_key":"secret"}', encoding="utf-8")

        inside = project_dir / "metadata.json"
        inside.write_text('{"ok":true}', encoding="utf-8")

        escape_link = project_dir / "escape.json"
        escape_link.symlink_to(secret)

        assert projects_api._resolve_within(project_dir, inside) == inside.resolve()
        assert projects_api._resolve_within(project_dir, project_dir / ".." / ".." / "settings.json") is None
        assert projects_api._resolve_within(project_dir, escape_link) is None

    def test_get_project_file_blocks_traversal_and_symlink_but_serves_valid(self, tmp_path, monkeypatch):
        data_dir = tmp_path / "data"
        project_dir = data_dir / "projects" / "proj1"
        project_dir.mkdir(parents=True)
        (data_dir / "settings.json").write_text('{"secret":"nope"}', encoding="utf-8")
        (project_dir / "valid.json").write_text('{"hello":"world"}', encoding="utf-8")
        (project_dir / "escape.json").symlink_to(data_dir / "settings.json")

        monkeypatch.setattr("backend.core.path_utils.get_project_directory", lambda pid: data_dir / "projects" / pid)

        app = FastAPI()
        app.include_router(projects_api.router, prefix="/api/v1/projects")
        app.dependency_overrides[projects_api.get_project_service] = lambda: SimpleNamespace(
            get=lambda pid: SimpleNamespace(id=pid) if pid == "proj1" else None,
            db=MagicMock(),
        )
        client = TestClient(app)

        # Valid file inside project_dir works
        ok = client.get("/api/v1/projects/proj1/files/valid.json")
        assert ok.status_code == 200
        assert ok.json() == {"hello": "world"}

        # Encoded traversal rejected (router or path guard)
        trav = client.get("/api/v1/projects/proj1/files/..%2F..%2Fsettings.json")
        assert trav.status_code in (400, 404)

        # Backslash traversal hits the route directly and must return 400
        trav_bs = client.get("/api/v1/projects/proj1/files/..%5C..%5Csettings.json")
        assert trav_bs.status_code == 400

        # Symlink escape rejected
        sym = client.get("/api/v1/projects/proj1/files/escape.json")
        assert sym.status_code == 404

        # Traversal in project_id rejected
        bad_pid = client.get("/api/v1/projects/..%2Fetc/files/passwd")
        assert bad_pid.status_code in (400, 404)
        bad_pid_bs = client.get("/api/v1/projects/..%5Cetc/files/passwd")
        assert bad_pid_bs.status_code == 400

        # Glob metacharacter in clip_id rejected
        bad_clip = client.get("/api/v1/projects/proj1/clips/clip*")
        assert bad_clip.status_code == 400


# ---------------------------------------------------------------------------
# P0-2: Global ApiTokenAuthMiddleware
# ---------------------------------------------------------------------------

class TestApiTokenAuthMiddleware:
    def test_loopback_allowed_when_token_unset(self, monkeypatch):
        monkeypatch.delenv("AUTOCLIP_API_TOKEN", raising=False)
        monkeypatch.delenv("AUTOCLIP_ALLOW_UNAUTHENTICATED_LAN", raising=False)
        app = ApiTokenAuthMiddleware(_make_ok_asgi_app())

        for peer in [("127.0.0.1", 1234), ("::1", 1234), ("::ffff:127.0.0.1", 1234), ("testclient", 50000)]:
            status, _, _ = _asgi_request(app, path="/api/v1/settings/", client=peer)
            assert status == 200, f"expected loopback {peer} to be allowed"

        # Local reverse proxy forwarding external client via X-Forwarded-For -> 403
        status, _, body = _asgi_request(
            app,
            path="/api/v1/projects",
            headers={"X-Forwarded-For": "203.0.113.10"},
            client=("127.0.0.1", 1234),
        )
        assert status == 403
        assert json.loads(body)["error_code"] == "permission_denied"

    def test_non_loopback_fails_closed_when_token_unset(self, monkeypatch):
        monkeypatch.delenv("AUTOCLIP_API_TOKEN", raising=False)
        monkeypatch.delenv("AUTOCLIP_ALLOW_UNAUTHENTICATED_LAN", raising=False)
        app = ApiTokenAuthMiddleware(_make_ok_asgi_app())

        status, _, body = _asgi_request(app, path="/api/v1/settings/", client=("203.0.113.10", 4321))
        assert status == 403
        assert json.loads(body)["error_code"] == "permission_denied"

        ws_code, _, _ = _asgi_request(
            app, path="/api/v1/ws/updates", client=("203.0.113.10", 4321), scope_type="websocket"
        )
        assert ws_code == 1008

    def test_parse_proc_net_route_gateway(self):
        route_table = (
            "Iface\tDestination\tGateway \tFlags\tRefCnt\tUse\tMetric\tMask\t\tMTU\tWindow\tIRTT\n"
            "eth0\t00000000\t010012AC\t0003\t0\t0\t0\t00000000\t0\t0\t0\n"
            "eth0\t000012AC\t00000000\t0001\t0\t0\t0\t0000FFFF\t0\t0\t0\n"
        )
        assert api_auth._parse_proc_net_route_gateway(route_table) == "172.18.0.1"

    def test_docker_bridge_allows_only_unique_gateway_not_spoofed_host(self, monkeypatch):
        monkeypatch.delenv("AUTOCLIP_API_TOKEN", raising=False)
        monkeypatch.delenv("AUTOCLIP_ALLOW_UNAUTHENTICATED_LAN", raising=False)
        monkeypatch.setenv("AUTOCLIP_IN_DOCKER", "1")
        monkeypatch.setattr(api_auth, "_docker_bridge_gateway_ip", lambda: "172.18.0.1")
        app = ApiTokenAuthMiddleware(_make_ok_asgi_app())

        # Exact Docker default gateway peer -> 200
        status, _, _ = _asgi_request(
            app,
            path="/api/v1/studio/import-queue",
            headers={"Host": "localhost:8000"},
            client=("172.18.0.1", 45072),
        )
        assert status == 200

        # Arbitrary RFC1918 LAN peer spoofing Host: localhost:8000 -> MUST be 403
        for peer_ip in ("192.168.1.50", "10.0.0.8", "172.18.0.99", "203.0.113.10"):
            status, _, body = _asgi_request(
                app,
                path="/api/v1/settings/",
                headers={"Host": "localhost:8000"},
                client=(peer_ip, 45072),
            )
            assert status == 403, f"expected peer {peer_ip} with spoofed Host to be rejected"
            assert json.loads(body)["error_code"] == "permission_denied"

    def test_non_loopback_opt_in_lan_flag(self, monkeypatch):
        monkeypatch.delenv("AUTOCLIP_API_TOKEN", raising=False)
        monkeypatch.setenv("AUTOCLIP_ALLOW_UNAUTHENTICATED_LAN", "1")
        app = ApiTokenAuthMiddleware(_make_ok_asgi_app())

        status, _, _ = _asgi_request(app, path="/api/v1/settings/", client=("192.168.1.50", 4321))
        assert status == 200

    def test_configured_token_enforced_for_all_peers(self, monkeypatch):
        monkeypatch.setenv("AUTOCLIP_API_TOKEN", "s3cr3t-token-value")
        monkeypatch.delenv("AUTOCLIP_ALLOW_UNAUTHENTICATED_LAN", raising=False)
        app = ApiTokenAuthMiddleware(_make_ok_asgi_app())

        # Missing token -> 401 even on loopback
        status, headers, body = _asgi_request(app, path="/api/v1/projects", client=("127.0.0.1", 1234))
        assert status == 401
        assert headers.get("www-authenticate") == "Bearer"
        assert json.loads(body)["error_code"] == "authentication"

        # Wrong token -> 401
        status, _, _ = _asgi_request(
            app,
            path="/api/v1/projects",
            headers={"Authorization": "Bearer wrong"},
            client=("203.0.113.10", 1234),
        )
        assert status == 401

        # Valid Bearer token -> 200
        status, _, _ = _asgi_request(
            app,
            path="/api/v1/projects",
            headers={"Authorization": "Bearer s3cr3t-token-value"},
            client=("203.0.113.10", 1234),
        )
        assert status == 200

        # Valid X-AutoClip-Token -> 200
        status, _, _ = _asgi_request(
            app,
            path="/api/v1/projects",
            headers={"X-AutoClip-Token": "s3cr3t-token-value"},
            client=("203.0.113.10", 1234),
        )
        assert status == 200

    def test_health_static_and_options_exempt(self, monkeypatch):
        monkeypatch.setenv("AUTOCLIP_API_TOKEN", "s3cr3t-token-value")
        app = ApiTokenAuthMiddleware(_make_ok_asgi_app())

        for path in ("/api/v1/health", "/api/v1/health/", "/api/v1/system/health", "/index.html"):
            status, _, _ = _asgi_request(app, path=path, client=("203.0.113.10", 1234))
            assert status == 200

        status, _, _ = _asgi_request(
            app, method="OPTIONS", path="/api/v1/settings/", client=("203.0.113.10", 1234)
        )
        assert status == 200


# ---------------------------------------------------------------------------
# P1-1: SSRF defense on Style Clone reference_url
# ---------------------------------------------------------------------------

class TestStyleCloneSsrfDefense:
    @pytest.mark.parametrize(
        "bad_url",
        [
            "file:///etc/passwd",
            "http://169.254.169.254/latest/meta-data/",
            "http://www.youtube.com/watch?v=abc",
            "https://127.0.0.1/video.mp4",
            "https://10.0.0.1/video.mp4",
            "https://192.168.1.1/video.mp4",
            "https://[::1]/video.mp4",
            "https://localhost/video.mp4",
            "https://user:pass@www.youtube.com/watch?v=abc",
            "https://www.youtube.com:8443/watch?v=abc",
        ],
    )
    def test_validate_public_reference_url_rejects_unsafe_urls(self, bad_url):
        with pytest.raises(UserFacingError):
            validate_public_reference_url(bad_url)

    def test_validate_public_reference_url_rejects_dns_rebinding_to_private_ip(self, monkeypatch):
        def fake_getaddrinfo(host, port, type=0):
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("169.254.169.254", 443))]

        monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)
        with pytest.raises(UserFacingError):
            validate_public_reference_url("https://rebind.attacker.example/v.mp4")

    def test_validate_public_reference_url_accepts_public_https(self, monkeypatch):
        def fake_getaddrinfo(host, port, type=0):
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]

        monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)
        url = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
        assert validate_public_reference_url(url) == url

    def test_resolve_reference_url_blocks_302_redirect_to_cloud_metadata(self, monkeypatch):
        import urllib.error
        import urllib.request
        from email.message import Message

        def fake_getaddrinfo(host, port, type=0):
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]

        class FakeOpener:
            def open(self, req, timeout=5):
                headers = Message()
                headers["Location"] = "http://169.254.169.254/latest/meta-data/"
                raise urllib.error.HTTPError(req.full_url, 302, "Found", headers, None)

        monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)
        monkeypatch.setattr(urllib.request, "build_opener", lambda *a, **k: FakeOpener())

        with pytest.raises(UserFacingError):
            resolve_and_validate_reference_url("https://short.example.com/clip")

    def test_resolve_reference_url_falls_back_on_405_and_follows_safe_redirect(self, monkeypatch):
        import urllib.error
        import urllib.request
        from email.message import Message

        def fake_getaddrinfo(host, port, type=0):
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]

        class FakeResp:
            def __init__(self, status: int, location: str = ""):
                self.status = status
                self.headers = Message()
                if location:
                    self.headers["Location"] = location

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        class FakeOpener:
            def open(self, req, timeout=5):
                if req.full_url == "https://short.example.com/clip" and req.get_method() == "HEAD":
                    raise urllib.error.HTTPError(req.full_url, 405, "Method Not Allowed", Message(), None)
                if req.full_url == "https://short.example.com/clip" and req.get_method() == "GET":
                    headers = Message()
                    headers["Location"] = "https://www.youtube.com/watch?v=safe123"
                    raise urllib.error.HTTPError(req.full_url, 302, "Found", headers, None)
                return FakeResp(200)

        monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)
        monkeypatch.setattr(urllib.request, "build_opener", lambda *a, **k: FakeOpener())

        assert (
            resolve_and_validate_reference_url("https://short.example.com/clip")
            == "https://www.youtube.com/watch?v=safe123"
        )

    def test_clone_route_rejects_file_url_before_spawning_job(self, monkeypatch):
        called = False

        def fail_if_called(**kwargs):
            nonlocal called
            called = True
            return {}

        from backend.services.studio.templates import cloner

        monkeypatch.setattr(cloner, "start_clone_job", fail_if_called)
        app = FastAPI()
        app.include_router(templates_api.router, prefix="/api/v1/studio")
        client = TestClient(app)

        resp = client.post("/api/v1/studio/templates/clone", data={"reference_url": "file:///etc/passwd"})
        assert resp.status_code == 422
        assert called is False


# ---------------------------------------------------------------------------
# P1-2: LocalOriginGuard X-Forwarded-Host spoofing defense
# ---------------------------------------------------------------------------

class TestLocalOriginGuardForwardedHost:
    def test_rejects_spoofed_forwarded_host_from_non_loopback_peer(self, monkeypatch):
        monkeypatch.delenv("AUTOCLIP_TRUST_PROXY", raising=False)
        monkeypatch.setenv("AUTOCLIP_ALLOWED_HOSTS", "autoclip.internal")
        app = LocalOriginGuard(_make_ok_asgi_app(), origins=("http://localhost:3000",), enforce_local_host=False)

        status, _, body = _asgi_request(
            app,
            method="POST",
            path="/api/v1/settings/",
            headers={
                "Host": "autoclip.internal:8000",
                "Origin": "https://evil.example",
                "X-Forwarded-Host": "evil.example",
            },
            client=("203.0.113.10", 4444),
        )
        assert status == 403
        assert json.loads(body)["error_code"] == "origin_not_allowed"

    def test_allows_forwarded_host_from_loopback_proxy(self, monkeypatch):
        monkeypatch.delenv("AUTOCLIP_TRUST_PROXY", raising=False)
        monkeypatch.setenv("AUTOCLIP_ALLOWED_HOSTS", "clip.example.com")
        app = LocalOriginGuard(_make_ok_asgi_app(), origins=("http://localhost:3000",), enforce_local_host=False)

        status, _, _ = _asgi_request(
            app,
            method="POST",
            path="/api/v1/settings/",
            headers={
                "Host": "127.0.0.1:8000",
                "Origin": "https://clip.example.com",
                "X-Forwarded-Host": "clip.example.com",
            },
            client=("127.0.0.1", 5555),
        )
        assert status == 200

    def test_allows_forwarded_host_when_trust_proxy_enabled(self, monkeypatch):
        monkeypatch.setenv("AUTOCLIP_TRUST_PROXY", "1")
        monkeypatch.setenv("AUTOCLIP_ALLOWED_HOSTS", "autoclip,clip.example.com")
        app = LocalOriginGuard(_make_ok_asgi_app(), origins=("http://localhost:3000",), enforce_local_host=False)

        status, _, _ = _asgi_request(
            app,
            method="POST",
            path="/api/v1/settings/",
            headers={
                "Host": "autoclip:8000",
                "Origin": "https://clip.example.com",
                "X-Forwarded-Host": "clip.example.com",
            },
            client=("10.0.0.5", 5555),
        )
        assert status == 200


# ---------------------------------------------------------------------------
# Static AST security contract
# ---------------------------------------------------------------------------

class TestStaticSecurityAstContract:
    def test_no_shell_true_or_extractall_in_backend_runtime(self):
        backend_dir = REPO_ROOT / "backend"
        shell_true_hits: list[str] = []
        extractall_hits: list[str] = []

        for py_file in sorted(backend_dir.rglob("*.py")):
            rel = py_file.relative_to(REPO_ROOT).as_posix()
            if rel.startswith("backend/tests/"):
                continue
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=rel)
            for node in ast.walk(tree):
                if isinstance(node, ast.Call):
                    for kw in node.keywords:
                        if kw.arg == "shell" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                            shell_true_hits.append(f"{rel}:{node.lineno}")
                    if isinstance(node.func, ast.Attribute) and node.func.attr == "extractall":
                        extractall_hits.append(f"{rel}:{node.lineno}")

        assert shell_true_hits == [], f"Forbidden shell=True calls found: {shell_true_hits}"
        assert extractall_hits == [], f"Forbidden .extractall() calls found: {extractall_hits}"
