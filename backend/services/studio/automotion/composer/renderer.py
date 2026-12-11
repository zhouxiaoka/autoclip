"""Hardened offline Headless Chromium sandbox and lossless RGBA .mov frame renderer."""
from __future__ import annotations

import atexit
import hashlib
import io
import logging
import subprocess
import urllib.parse
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from PIL import Image

from backend.services.studio.automotion.composer.tokens import (
    CANVAS_H,
    CANVAS_W,
    FONTS_DIR,
    SDK_JS_DIR,
    SYS_SUPPLEMENTAL_FONTS,
    _resolve_font_css_and_allowlist,
)
from backend.utils.ffmpeg_utils import get_ffmpeg_path

logger = logging.getLogger(__name__)

def _allowed_file_uris(extra_paths: list[Path] | None = None) -> set[str]:
    _, font_paths = _resolve_font_css_and_allowlist()
    allowed: set[str] = {p.resolve().as_uri() for p in font_paths if p.is_file()}
    for p in extra_paths or []:
        try:
            rp = Path(p).resolve()
            if rp.is_file():
                allowed.add(rp.as_uri())
        except Exception as exc:  # noqa: BLE001
            logger.debug("renderer allowlist URI skipped (%s)", type(exc).__name__)
            continue
    return allowed


def is_offline_sandbox_url_allowed(url: str, allowed_uris: set[str]) -> bool:
    u = str(url or "").strip()
    if u == "about:blank":
        return True
    if u.startswith(("data:image/", "data:font/", "data:application/font", "data:application/octet-stream;base64,")):
        return True
    if u.startswith("file://"):
        try:
            parsed = urllib.parse.urlsplit(u)
            if parsed.netloc not in ("", "localhost"):
                return False
            resolved = Path(urllib.parse.unquote(parsed.path)).resolve().as_uri()
            return resolved in allowed_uris
        except Exception as exc:  # noqa: BLE001
            logger.debug("renderer sandbox URL parse failed (%s)", type(exc).__name__)
            return False
    return False


def launch_offline_chromium(playwright_instance: Any) -> Any:
    """Launch headless Chromium cleanly falling back to channel='chrome' if headless shell is absent."""
    try:
        return playwright_instance.chromium.launch(headless=True)
    except Exception as exc:  # noqa: BLE001
        logger.debug("bundled Chromium launch failed (%s); falling back to channel=chrome", type(exc).__name__)
        return playwright_instance.chromium.launch(headless=True, channel="chrome")


def create_offline_renderer_context(
    browser: Any,
    *,
    allowed_file_paths: list[Path] | None = None,
    blocked_requests: list[str] | None = None,
) -> Any:
    """Create route-blocked offline Playwright BrowserContext permitting only data: and allowlisted file:// URIs."""
    allowed = _allowed_file_uris(allowed_file_paths)
    ctx = browser.new_context(
        viewport={"width": CANVAS_W, "height": CANVAS_H},
        device_scale_factor=1,
        bypass_csp=False,
        offline=True,
    )

    def _route_guard(route: Any) -> None:
        req_url = route.request.url
        if is_offline_sandbox_url_allowed(req_url, allowed):
            route.continue_()
        else:
            if blocked_requests is not None:
                blocked_requests.append(req_url)
            logger.warning("AutoMotion v8 offline sandbox blocked request: %s", req_url[:160])
            route.abort("blockedbyclient")

    ctx.route("**/*", _route_guard)
    return ctx


class _DedicatedRenderWorker:
    """Single-thread Playwright worker isolating Sync API from main-thread asyncio/greenlet loops."""

    def __init__(self) -> None:
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ac-v8-chromium")
        self._pw: Any = None
        self._browser: Any = None

    def _ensure_browser_in_worker(self) -> Any:
        if self._browser is not None:
            try:
                if self._browser.is_connected():
                    return self._browser
            except Exception:  # noqa: BLE001
                self._browser = None
        from playwright.sync_api import sync_playwright

        if self._pw is None:
            self._pw = sync_playwright().start()
        self._browser = launch_offline_chromium(self._pw)
        return self._browser

    def run(self, fn: Callable[[Any], Any]) -> Any:
        def _task() -> Any:
            browser = self._ensure_browser_in_worker()
            return fn(browser)

        return self._executor.submit(_task).result()

    def close(self) -> None:
        def _shutdown() -> None:
            if self._browser is not None:
                try:
                    self._browser.close()
                except Exception:  # noqa: BLE001
                    pass
                self._browser = None
            if self._pw is not None:
                try:
                    self._pw.stop()
                except Exception:  # noqa: BLE001
                    pass
                self._pw = None

        try:
            self._executor.submit(_shutdown).result(timeout=5)
        except Exception as exc:  # noqa: BLE001
            logger.debug("render worker shutdown timed out (%s)", type(exc).__name__)
        self._executor.shutdown(wait=False)


_RENDER_WORKER = _DedicatedRenderWorker()
atexit.register(_RENDER_WORKER.close)


def render_html_frames_to_mov(
    html_code: str,
    duration_sec: float,
    output_mov_path: Path | str,
    *,
    fps: int = 30,
    allowed_file_paths: list[Path] | None = None,
    blocked_requests_out: list[str] | None = None,
    render_stats_out: dict[str, Any] | None = None,
) -> tuple[Path, tuple[int, int, int, int] | None]:
    """Render deterministic window.__AC_SEEK__(t) frames with state-hash deduplication into RGBA .mov."""
    out_mov = Path(output_mov_path)
    out_mov.parent.mkdir(parents=True, exist_ok=True)
    n_frames = max(2, int(round(max(0.2, float(duration_sec)) * int(fps))))

    proc = subprocess.Popen(
        [
            get_ffmpeg_path(),
            "-y",
            "-loglevel",
            "error",
            "-f",
            "image2pipe",
            "-vcodec",
            "png",
            "-r",
            str(int(fps)),
            "-i",
            "-",
            "-c:v",
            "copy",
            str(out_mov),
        ],
        stdin=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert proc.stdin is not None

    state_cache: dict[str, bytes] = {}
    counts = {"unique": 0, "dedup": 0}
    measured_holder: list[tuple[int, int, int, int] | None] = [None]
    stderr_bytes = b""
    render_exc: BaseException | None = None

    def _capture_on_worker(browser: Any) -> None:
        assert proc.stdin is not None
        ctx = create_offline_renderer_context(
            browser,
            allowed_file_paths=allowed_file_paths,
            blocked_requests=blocked_requests_out,
        )
        try:
            page = ctx.new_page()
            page.set_content(html_code, wait_until="domcontentloaded")
            try:
                page.evaluate("() => document.fonts && document.fonts.ready ? document.fonts.ready.then(() => true) : true")
            except Exception:  # noqa: BLE001
                pass

            mid_fi = min(n_frames - 1, max(1, n_frames // 2))
            for fi in range(n_frames):
                t_s = round(fi / float(fps), 4)
                raw_sig = page.evaluate(
                    """(t) => {
                        if (typeof window.__AC_SEEK__ === 'function') {
                            window.__AC_SEEK__(t);
                        }
                        if (typeof window.__AC_STATE_KEY__ === 'function') {
                            return window.__AC_STATE_KEY__();
                        }
                        return document.body ? document.body.innerHTML : String(t);
                    }""",
                    t_s,
                )
                state_hash = hashlib.sha256(str(raw_sig).encode("utf-8")).hexdigest()
                cached_png = state_cache.get(state_hash)
                if cached_png is not None:
                    png_bytes = cached_png
                    counts["dedup"] += 1
                else:
                    png_bytes = page.screenshot(type="png", omit_background=True)
                    if len(state_cache) < 96:
                        state_cache[state_hash] = png_bytes
                    counts["unique"] += 1

                if fi == mid_fi:
                    box = page.evaluate(
                        """() => {
                            var el = document.getElementById('ac-placard') || document.getElementById('ac-kinetic') || document.getElementById('ac-canvas');
                            if (!el) return null;
                            var r = el.getBoundingClientRect();
                            return [Math.round(r.left), Math.round(r.top), Math.round(r.width), Math.round(r.height)];
                        }"""
                    )
                    if isinstance(box, list) and len(box) == 4:
                        measured_holder[0] = (int(box[0]), int(box[1]), int(box[2]), int(box[3]))

                proc.stdin.write(png_bytes)
        finally:
            ctx.close()

    try:
        _RENDER_WORKER.run(_capture_on_worker)
    except BaseException as exc:
        render_exc = exc
        raise
    finally:
        try:
            proc.stdin.close()
        except Exception as exc:  # noqa: BLE001
            logger.debug("ffmpeg stdin close skipped (%s)", type(exc).__name__)
        if proc.stderr is not None:
            stderr_bytes = proc.stderr.read()
            proc.stderr.close()
        ret = proc.wait(timeout=180)
        if render_exc is None and ret != 0:
            raise RuntimeError(
                f"FFmpeg RGBA .mov mux failed (exit={ret}): {stderr_bytes.decode('utf-8', errors='replace')}"
            )

    if render_stats_out is not None:
        render_stats_out.update(
            {
                "total_frames": n_frames,
                "unique_rendered_frames": counts["unique"],
                "dedup_reused_frames": counts["dedup"],
                "dedup_ratio": round(counts["dedup"] / float(max(1, n_frames)), 4),
            }
        )
    return out_mov, measured_holder[0]
