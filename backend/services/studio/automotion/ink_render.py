"""Trusted frame renderer and measured handoff to Studio's layered hook."""

from __future__ import annotations

import base64
import os
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from .director import Direction, Exchange, require
from .infographic import ASSET, Cut, Result, configured_director, direct

ROOT = Path(__file__).resolve().parents[3] / "assets"
# Palette and font roles of the host template. A model cannot inject styles,
# font files, browser actions, shell arguments, or additional SDKs.
THEMES = {
    "editorial_landscape": {
        "paper": "#F7F4EC",
        "ink": "#0B0D10",
        "foil": "#E6C987",
        "display": "Instrument Serif",
        "body": "Inter Tight",
    }
}


@dataclass(frozen=True)
class Prepared:
    status: str
    intervals: tuple = ()
    exchange: Exchange | None = None


def render(cut: Cut, direction: Direction, path: Path):
    from playwright.sync_api import sync_playwright

    from backend.services.studio.chromium_sandbox import install_sync_sandbox
    from backend.utils.ffmpeg_utils import get_ffmpeg_path

    from .v11.html_overlay import _chromium_launch_kwargs

    ctx = direction.context
    frames = cut.window.end - cut.window.start
    fps = f"{ctx.fps_num}/{ctx.fps_den}"
    theme = THEMES[direction.kit.template]
    fonts = ROOT / "fonts"
    script = (ROOT / "automotion_sdk" / "ac_ink.js").read_text(encoding="utf8")
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        work = Path(tmp)
        html = work / "index.html"
        html.write_text(
            '<!doctype html><meta charset="utf-8"><link rel="stylesheet" href="'
            + (fonts / "preview" / "faces.css").as_uri()
            + '"><style>@font-face{font-family:SC;src:url("'
            + (fonts / "NotoSansSC.ttf").as_uri()
            + '")}</style>',
            encoding="utf8",
        )
        with sync_playwright() as p:
            browser = p.chromium.launch(**_chromium_launch_kwargs())
            page = browser.new_page()
            install_sync_sandbox(page, [work, fonts])
            page.goto(html.as_uri())
            page.add_script_tag(content=script)
            page.evaluate(
                "async v => {window.draw = await inkFilm(v)}",
                {
                    "width": ctx.width,
                    "height": ctx.height,
                    "scene": cut.scene.model_dump(),
                    "onsets": list(cut.onsets),
                    "theme": theme,
                },
            )
            for i in range(frames):
                data = page.evaluate("p => window.draw(p)", i / (frames - 1))
                (work / f"{i:04d}.jpg").write_bytes(
                    base64.b64decode(data, validate=True)
                )
            browser.close()
        movie = work / "clip.mp4"
        subprocess.run(
            [
                get_ffmpeg_path(),
                "-v",
                "error",
                "-framerate",
                fps,
                "-i",
                str(work / "%04d.jpg"),
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-preset",
                "veryfast",
                "-crf",
                "15",
                "-an",
                str(movie),
            ],
            check=True,
            timeout=90,
            capture_output=True,
        )
        os.link(movie, path)


def prepare(
    *,
    context,
    kit,
    approved_refs,
    director=configured_director,
    measure,
    folder: Path,
    enabled=False,
):
    """measure returns contiguous frame spans of actual normalized template slots."""
    if enabled is not True:
        return Prepared("disabled")
    if not isinstance(kit, dict) or kit.get("template") not in tuple(THEMES):
        return Prepared("unsupported_template")
    if not isinstance(context, dict) or (
        context.get("width"),
        context.get("height"),
    ) != (1920, 1080):
        return Prepared("unsupported_canvas")
    result: Result = direct(
        context=context,
        kit=kit,
        approved_refs=approved_refs,
        director=director,
        enabled=True,
    )
    if result.status != "planned":
        return Prepared(result.status)
    direction = result.direction
    try:
        reports = measure(direction.model_copy(deep=True))
        exchange = Exchange(
            **direction.model_dump(),
            checks=[
                {**row, "effect_bounds": [{"x": 0.0, "y": 0.0, "w": 1.0, "h": 0.84}]}
                for row in reports
            ],
            receipt=None,
        )
    except Exception:  # noqa: BLE001 - optional runtime boundary
        return Prepared("unsafe_composition")
    intervals = []
    try:
        from .studio_bridge import CutawayInterval

        folder.mkdir(parents=True, exist_ok=True)
        for cut in result.cuts:
            target = folder / f"ink-{uuid4().hex}.mp4"
            render(cut, direction, target)
            w = cut.window
            intervals.append(
                CutawayInterval(w.start, w.end, target, w.shot, ASSET, cut.scene.window)
            )
        require(len(intervals) == len(result.cuts), "partial_render")
    except Exception:  # noqa: BLE001 - optional runtime boundary
        for iv in intervals:
            iv.video_path.unlink(missing_ok=True)
        return Prepared("render_failed")
    return Prepared("prepared", tuple(intervals), exchange)
