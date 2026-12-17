"""Security Pillar 4 redline tests: Chromium/Playwright HTML rendering sandbox."""
from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.services.studio.chromium_sandbox import (
    BUNDLED_AUTOMOTION_SDK_ROOT,
    install_async_sandbox,
    install_sync_sandbox,
    is_allowed_sandbox_url,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


class TestChromiumSandboxUrlPolicy:
    def test_allows_inline_and_in_root_file_urls(self, tmp_path):
        work_dir = tmp_path / "tpl"
        shared_dir = tmp_path / "_shared"
        (work_dir / "assets").mkdir(parents=True)
        shared_dir.mkdir(parents=True)
        html_file = work_dir / "index.html"
        html_file.write_text("<html></html>", encoding="utf-8")
        asset_file = work_dir / "assets" / "bg.png"
        asset_file.write_bytes(b"png")
        sdk_file = shared_dir / "ac-template-sdk.js"
        sdk_file.write_text("// sdk", encoding="utf-8")

        roots = [work_dir, shared_dir]
        assert is_allowed_sandbox_url("about:blank", roots) is True
        assert is_allowed_sandbox_url("data:image/png;base64,AAAA", roots) is True
        assert is_allowed_sandbox_url("blob:null/1234-5678", roots) is True
        assert is_allowed_sandbox_url(html_file.as_uri(), roots) is True
        assert is_allowed_sandbox_url(asset_file.as_uri(), roots) is True
        assert is_allowed_sandbox_url(sdk_file.as_uri(), roots) is True

    @pytest.mark.parametrize(
        "blocked_url",
        [
            "",
            "http://evil.example/exfil?secret=1",
            "https://evil.example/beacon.js",
            "https://169.254.169.254/latest/meta-data/",
            "http://127.0.0.1:8000/api/v1/settings/",
            "ws://127.0.0.1:8000/api/v1/ws",
            "wss://evil.example/socket",
            "ftp://evil.example/file",
            "chrome://settings",
            "file:///etc/passwd",
            "file://attacker.example/share/evil.js",
        ],
    )
    def test_blocks_external_network_and_out_of_root_urls(self, tmp_path, blocked_url):
        work_dir = tmp_path / "tpl"
        work_dir.mkdir()
        assert is_allowed_sandbox_url(blocked_url, [work_dir]) is False

    def test_blocks_parent_traversal_and_symlink_escape(self, tmp_path):
        work_dir = tmp_path / "tpl"
        work_dir.mkdir()
        secret = tmp_path / "settings.json"
        secret.write_text('{"api_key":"secret"}', encoding="utf-8")
        escape_link = work_dir / "leak.json"
        escape_link.symlink_to(secret)

        traversal_uri = f"{work_dir.as_uri()}/../settings.json"
        assert is_allowed_sandbox_url(traversal_uri, [work_dir]) is False
        assert is_allowed_sandbox_url(escape_link.as_uri(), [work_dir]) is False


class TestChromiumSandboxRouteGuards:
    def test_install_sync_sandbox_aborts_egress_and_continues_local(self, tmp_path):
        work_dir = tmp_path / "tpl"
        work_dir.mkdir()
        local_html = work_dir / "index.html"
        local_html.write_text("<html></html>", encoding="utf-8")

        registered: dict[str, object] = {}
        ws_registered: dict[str, object] = {}

        class FakePage:
            def route(self, pattern, handler):
                registered[pattern] = handler

            def route_web_socket(self, pattern, handler):
                ws_registered[pattern] = handler

        install_sync_sandbox(FakePage(), [work_dir, BUNDLED_AUTOMOTION_SDK_ROOT])
        assert "**/*" in registered
        assert "**/*" in ws_registered
        handler = registered["**/*"]
        ws_handler = ws_registered["**/*"]

        events: list[tuple[str, str]] = []

        class FakeRoute:
            def __init__(self, url: str):
                self.request = SimpleNamespace(url=url)

            def continue_(self):
                events.append(("continue", self.request.url))

            def abort(self, reason="failed"):
                events.append((f"abort:{reason}", self.request.url))

        class FakeWs:
            def __init__(self, url: str):
                self.url = url
                self.closed = False

            def close(self):
                self.closed = True

        bundled_font = (REPO_ROOT / "backend" / "assets" / "fonts" / "NotoSansSC.ttf").resolve()
        bundled_gsap = (REPO_ROOT / "backend" / "assets" / "automotion_sdk" / "gsap.min.js").resolve()
        backend_code = (REPO_ROOT / "backend" / "api" / "v1" / "settings.py").resolve()

        handler(FakeRoute(local_html.as_uri()))
        handler(FakeRoute(bundled_font.as_uri()))
        handler(FakeRoute(bundled_gsap.as_uri()))
        handler(FakeRoute(backend_code.as_uri()))
        handler(FakeRoute("https://evil.example/steal"))
        handler(FakeRoute("file:///etc/passwd"))

        assert events == [
            ("continue", local_html.as_uri()),
            ("continue", bundled_font.as_uri()),
            ("continue", bundled_gsap.as_uri()),
            ("abort:blockedbyclient", backend_code.as_uri()),
            ("abort:blockedbyclient", "https://evil.example/steal"),
            ("abort:blockedbyclient", "file:///etc/passwd"),
        ]

        ws = FakeWs("wss://evil.example/exfil")
        ws_handler(ws)
        assert ws.closed is True

    def test_install_async_sandbox_aborts_egress_and_continues_local(self, tmp_path):
        work_dir = tmp_path / "tpl"
        work_dir.mkdir()
        local_html = work_dir / "index.html"
        local_html.write_text("<html></html>", encoding="utf-8")

        registered: dict[str, object] = {}
        ws_registered: dict[str, object] = {}

        class FakeAsyncPage:
            async def route(self, pattern, handler):
                registered[pattern] = handler

            async def route_web_socket(self, pattern, handler):
                ws_registered[pattern] = handler

        asyncio.run(install_async_sandbox(FakeAsyncPage(), [work_dir]))
        assert "**/*" in registered
        assert "**/*" in ws_registered
        handler = registered["**/*"]
        ws_handler = ws_registered["**/*"]

        events: list[tuple[str, str]] = []

        class FakeAsyncRoute:
            def __init__(self, url: str):
                self.request = SimpleNamespace(url=url)

            async def continue_(self):
                events.append(("continue", self.request.url))

            async def abort(self, reason="failed"):
                events.append((f"abort:{reason}", self.request.url))

        class FakeAsyncWs:
            def __init__(self, url: str):
                self.url = url
                self.closed = False

            async def close(self):
                self.closed = True

        async def _run():
            await handler(FakeAsyncRoute(local_html.as_uri()))
            await handler(FakeAsyncRoute("https://169.254.169.254/latest/meta-data/"))
            ws = FakeAsyncWs("wss://evil.example/exfil")
            await ws_handler(ws)
            assert ws.closed is True

        asyncio.run(_run())
        assert events == [
            ("continue", local_html.as_uri()),
            ("abort:blockedbyclient", "https://169.254.169.254/latest/meta-data/"),
        ]

    def test_prefers_browser_context_over_single_page_for_popup_coverage(self, tmp_path):
        work_dir = tmp_path / "tpl"
        work_dir.mkdir()
        ctx_routes: list[str] = []
        ctx_ws_routes: list[str] = []
        page_routes: list[str] = []

        class FakeContext:
            def route(self, pattern, handler):
                ctx_routes.append(pattern)

            def route_web_socket(self, pattern, handler):
                ctx_ws_routes.append(pattern)

        class FakePageWithContext:
            context = FakeContext()

            def route(self, pattern, handler):
                page_routes.append(pattern)

        install_sync_sandbox(FakePageWithContext(), [work_dir])
        assert ctx_routes == ["**/*"]
        assert ctx_ws_routes == ["**/*"]
        assert page_routes == []


class TestChromiumSandboxWiringContract:
    @pytest.mark.parametrize(
        "rel_path,expected_fn",
        [
            ("backend/services/studio/packaging_html.py", "install_async_sandbox"),
            ("backend/services/studio/automotion/v11/html_overlay.py", "install_sync_sandbox"),
            ("backend/services/studio/motion_pipeline.py", "install_sync_sandbox"),
        ],
    )
    def test_playwright_renderers_install_sandbox_before_goto(self, rel_path, expected_fn):
        text = (REPO_ROOT / rel_path).read_text(encoding="utf-8")
        sandbox_pos = text.find(expected_fn)
        goto_pos = text.find("page.goto(")
        assert sandbox_pos != -1, f"{rel_path} must call {expected_fn}"
        assert goto_pos != -1 and sandbox_pos < goto_pos, (
            f"{rel_path} must install {expected_fn} before page.goto()"
        )
