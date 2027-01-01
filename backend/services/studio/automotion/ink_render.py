"""Trusted frame renderer and measured handoff to Studio's layered hook."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import subprocess
import tempfile
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from .director import Direction, Exchange, Rect, require
from .infographic import ASSET, Cut, Result, configured_director, direct

ROOT = Path(__file__).resolve().parents[3] / "assets"
# Palette and font roles of the host template. A model cannot inject styles,
# font files, browser actions, shell arguments, or additional SDKs.
# Background, text and accent follow each template's CSS/SVG. The display
# role uses an installed equivalent when the catalog font is package-private.
THEMES = {
    "editorial": ("#171316", "#F4EFE6", "#F2D98C", "Instrument Serif"),
    "editorial_landscape": ("#0B0D10", "#F7F4EC", "#E6C987", "Instrument Serif"),
    "podcast_dark": ("#251511", "#FFF0CD", "#FFB951", "Anton"),
    "dialogue_turns": ("#14141B", "#FFF8EF", "#FFAB82", "Inter Tight"),
    "the_record": ("#560F22", "#FFF1DB", "#FFB89C", "Instrument Serif"),
    "magazine_issue": ("#000000", "#F5F0E6", "#FDE68A", "Instrument Serif"),
    "street": ("#000000", "#FFFFFF", "#D7FF3A", "Anton"),
    "cinema": ("#19181A", "#ECEAE6", "#A6A29B", "Inter Tight"),
}


# Reserve the native subtitle band even when the host has no explicit
# caption_safe_rect. The measured layer check still rejects title collisions.
_BOTTOM_MARGIN = {
    "editorial_landscape": 0.16,
    "street": 0.32,
    "podcast_dark": 0.34,
    "dialogue_turns": 0.33,
    "the_record": 0.33,
    "magazine_issue": 0.30,
}


def default_design_tokens(template: str) -> dict:
    bg, text, accent, display = THEMES[template]
    data = {
        "template_id": template,
        "tokens_version": "1.0",
        "palette": {"bg_primary": bg, "text_primary": text, "accent": accent},
        "typography": {
            "display_font": display,
            "body_font": "Inter Tight",
            "cjk_fallback": "Noto Sans SC",
        },
        "safe_margins": {
            "top": 0.05,
            "left": 0.065,
            "right": 0.065,
            "bottom": _BOTTOM_MARGIN.get(template, 0.26),
        },
    }
    data["tokens_digest"] = hashlib.sha256(
        json.dumps(data, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return data


def _theme(template, portrait, tokens, safe):
    """Consume the v0.2 sidecar without sending assets or styles to the LLM."""
    if tokens is None:
        tokens = default_design_tokens(template)
    raw = dict(tokens)
    digest = raw.pop("tokens_digest")
    encoded = json.dumps(
        raw,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )
    require(hashlib.sha256(encoded.encode()).hexdigest() == digest, "tokens_digest")
    require(
        raw["tokens_version"] == "1.0" and raw["template_id"] == template,
        "wrong_template",
    )
    palette, fonts = raw["palette"], raw["typography"]
    theme = {
        "ink": palette["bg_primary"],
        "paper": palette["text_primary"],
        "foil": palette["accent"],
        "display": fonts["display_font"],
        "body": "Inter Tight" if fonts["body_font"] == "Inter" else fonts["body_font"],
        "digest": digest,
    }
    require(
        all(
            re.fullmatch(r"#[0-9a-fA-F]{6}", theme[k]) for k in ("ink", "paper", "foil")
        ),
        "color",
    )
    require(
        all(
            theme[k] in ("Instrument Serif", "Inter Tight", "Anton")
            for k in ("display", "body")
        ),
        "font",
    )

    # Tiny labels must remain visible even when a template supplies
    # a very light secondary accent on a light background.
    def luminance(color):
        rgb = [int(color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
        linear = [
            c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb
        ]
        return sum(c * w for c, w in zip(linear, (0.2126, 0.7152, 0.0722))) + 0.05

    def contrast(a, b):
        ratio = luminance(a) / luminance(b)
        return max(ratio, 1 / ratio)

    def tint(color, target, step):
        channels = (int(color[i : i + 2], 16) for i in (1, 3, 5))
        return "#" + "".join(
            f"{round(c + (target - c) * step / 20):02X}" for c in channels
        )

    # Validate the signed v1 palette as supplied. Adjust only the working
    # colors and preserve light/dark polarity, even on midtone backgrounds.
    ink, paper = theme["ink"], theme["paper"]
    for role in ("paper", "foil"):
        require(contrast(ink, theme[role]) >= 3, "low_contrast")
    dark = luminance(ink) < luminance(paper)
    for step in range(1, 21):
        if contrast(theme["ink"], theme["paper"]) >= 7:
            break
        theme["ink"] = tint(ink, 0 if dark else 255, step)
        theme["paper"] = tint(paper, 255 if dark else 0, step)
    if contrast(theme["ink"], theme["foil"]) < 7:
        theme["foil"] = theme["paper"]
    margins = raw["safe_margins"]
    require(
        isinstance(margins, dict)
        and all(
            type(margins[k]) in (int, float) and 0 <= margins[k] <= 0.35
            for k in ("left", "right", "top", "bottom")
        ),
        "margin",
    )
    limit = min(0.74 if portrait else 0.84, 1 - margins.get("bottom", 0))
    if safe is not None:
        limit = min(limit, Rect.model_validate(safe).y)
    top = max(0.05, margins.get("top", 0))
    side = max(0.065, margins.get("left", 0), margins.get("right", 0))
    require(limit - top >= 0.49 and side <= 0.18, "insufficient_stage")
    return dict(theme, limit=limit, top=top, side=side)


@dataclass(frozen=True)
class Prepared:
    status: str
    intervals: tuple = ()
    exchange: Exchange | None = None


def render(cut: Cut, direction: Direction, path: Path, theme: dict):
    from backend.core.optional_deps import safe_import_optional
    from backend.services.studio.chromium_sandbox import install_sync_sandbox
    from backend.utils.ffmpeg_utils import get_ffmpeg_path

    from .v11.html_overlay import _chromium_launch_kwargs

    sync_playwright = safe_import_optional(
        "playwright.sync_api", attr="sync_playwright", reason="automotion_ink"
    )
    require(sync_playwright is not None, "playwright_unavailable")
    ctx = direction.context
    frames = cut.window.end - cut.window.start
    fps = f"{ctx.fps_num}/{ctx.fps_den}"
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
                    "thread": cut.thread,
                    "preview": cut.preview,
                    "count": cut.count,
                },
            )
            for i in range(frames):
                data = page.evaluate("p => window.draw(p)", i / (frames - 1))
                (work / f"{i:04d}.jpg").write_bytes(
                    base64.b64decode(data, validate=True)
                )
            browser.close()
        movie = work / "clip.mp4"
        ffmpeg_bin = get_ffmpeg_path()
        subprocess.run(
            [
                ffmpeg_bin,
                "-y",
                "-v",
                "error",
                "-framerate",
                fps,
                "-i",
                str(work / "%04d.jpg"),
                "-r",
                fps,
                "-fps_mode",
                "cfr",
                "-frames:v",
                str(frames),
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
            stdin=subprocess.DEVNULL,
            check=True,
            timeout=90,
            capture_output=True,
        )
        # Fail-fast verification: ensure the cutaway asset meets the exact frame budget
        # before spending downstream plate/overlay/splice work. If 1-2 frames short, pad tail.
        from .studio_bridge import (
            LayeredFrameClock,
            _available_frames_at_target_fps,
            _probe_media_stats,
            _resolve_ffprobe_bin,
        )

        ffprobe_bin = _resolve_ffprobe_bin(ffmpeg_bin)
        if ffprobe_bin:
            clock = LayeredFrameClock(
                fps_num=ctx.fps_num,
                fps_den=ctx.fps_den,
                frames=frames,
                width=ctx.width,
                height=ctx.height,
            )
            stats = _probe_media_stats(movie, ffprobe_bin=ffprobe_bin)
            avail = _available_frames_at_target_fps(stats, clock) if stats else 0
            if 0 < avail < frames and (frames - avail) <= 2:
                padded = work / "clip_padded.mp4"
                subprocess.run(
                    [
                        ffmpeg_bin,
                        "-y",
                        "-v",
                        "error",
                        "-i",
                        str(movie),
                        "-vf",
                        f"fps={fps},tpad=stop_mode=clone:stop_duration=0.25,trim=end_frame={frames},setpts=PTS-STARTPTS",
                        "-r",
                        fps,
                        "-fps_mode",
                        "cfr",
                        "-frames:v",
                        str(frames),
                        "-c:v",
                        "libx264",
                        "-pix_fmt",
                        "yuv420p",
                        "-preset",
                        "veryfast",
                        "-crf",
                        "15",
                        "-an",
                        str(padded),
                    ],
                    stdin=subprocess.DEVNULL,
                    check=True,
                    timeout=90,
                    capture_output=True,
                )
                padded.replace(movie)
                stats = _probe_media_stats(movie, ffprobe_bin=ffprobe_bin)
                avail = _available_frames_at_target_fps(stats, clock) if stats else 0
            if stats is None or avail < frames:
                raise RuntimeError("cutaway_asset_too_short")
        os.link(movie, path)


def render_overlay(cut: Cut, direction: Direction, path: Path, theme: dict, box: dict):
    """Mode 2: Render a transparent RGBA FFV1 `.mkv` overlay strictly inside `box`."""
    from backend.core.optional_deps import safe_import_optional
    from backend.services.studio.chromium_sandbox import install_sync_sandbox
    from backend.utils.ffmpeg_utils import get_ffmpeg_path

    from .v11.html_overlay import _chromium_launch_kwargs

    sync_playwright = safe_import_optional(
        "playwright.sync_api", attr="sync_playwright", reason="automotion_ink"
    )
    require(sync_playwright is not None, "playwright_unavailable")
    ctx = direction.context
    frames = max(2, cut.window.end - cut.window.start)
    fps = f"{ctx.fps_num}/{ctx.fps_den}"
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
                "async v => {window.draw = await inkOverlay(v)}",
                {
                    "width": ctx.width,
                    "height": ctx.height,
                    "scene": cut.scene.model_dump(),
                    "onsets": list(cut.onsets),
                    "theme": theme,
                    "box": box,
                    "thread": cut.thread,
                    "preview": cut.preview,
                    "count": cut.count,
                },
            )
            for i in range(frames):
                data = page.evaluate("p => window.draw(p)", i / (frames - 1))
                (work / f"{i:04d}.png").write_bytes(
                    base64.b64decode(data, validate=True)
                )
            browser.close()
        movie = work / "overlay.mkv"
        ffmpeg_bin = get_ffmpeg_path()
        subprocess.run(
            [
                ffmpeg_bin,
                "-y",
                "-v",
                "error",
                "-framerate",
                fps,
                "-i",
                str(work / "%04d.png"),
                "-r",
                fps,
                "-fps_mode",
                "cfr",
                "-frames:v",
                str(frames),
                "-c:v",
                "ffv1",
                "-level",
                "3",
                "-pix_fmt",
                "rgba",
                "-an",
                str(movie),
            ],
            stdin=subprocess.DEVNULL,
            check=True,
            timeout=120,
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
    design_tokens=None,
    caption_safe_rect=None,
    enabled=False,
):
    """measure returns contiguous frame spans of actual normalized template slots."""
    if enabled is not True:
        return Prepared("disabled")
    if (
        not isinstance(kit, dict)
        or not isinstance(kit.get("template"), str)
        or (design_tokens is None and kit["template"] not in THEMES)
    ):
        return Prepared("unsupported_template")
    if not isinstance(context, dict) or (
        context.get("width"),
        context.get("height"),
    ) not in ((1920, 1080), (1080, 1920)):
        return Prepared("unsupported_canvas")
    try:
        theme = _theme(
            kit["template"], context["width"] == 1080, design_tokens, caption_safe_rect
        )
        if design_tokens is not None or caption_safe_rect is not None:
            material = json.dumps(
                [context["revision"], theme, caption_safe_rect], sort_keys=True
            )
            context = {
                **context,
                "revision": hashlib.sha256(material.encode()).hexdigest(),
            }
    except (ValueError, TypeError, KeyError, OverflowError):
        return Prepared("invalid_design_tokens")
    result: Result = direct(
        context=context,
        kit=kit,
        approved_refs=approved_refs,
        director=director,
        enabled=True,
    )
    return _materialize(result, theme, measure, folder)


def _materialize(
    result: Result,
    theme: dict,
    measure,
    folder: Path,
    *,
    render_mode: str = "cutaway_fullscreen",
    overlay_boxes: dict | None = None,
    overlay_box_solver=None,
    style_override: dict | None = None,
) -> Prepared:
    """Reuse a validated direction without another provider request."""
    if result.status != "planned":
        return Prepared(result.status)
    direction = result.direction
    try:
        reports = list(measure(direction.model_copy(deep=True)))
        resolved_boxes = dict(overlay_boxes) if isinstance(overlay_boxes, dict) else {}
        if render_mode == "overlay_transparent":
            if callable(overlay_box_solver):
                measured_rects: list[dict] = []
                for row in reports or ():
                    if isinstance(row, dict):
                        occ = row.get("occupied")
                        if isinstance(occ, dict):
                            for rect in occ.get("rects") or ():
                                if isinstance(rect, dict):
                                    measured_rects.append(rect)
                        for key in ("title_bounds", "caption_bounds", "occupied_rects"):
                            for rect in row.get(key) or ():
                                if isinstance(rect, dict):
                                    measured_rects.append(rect)
                solved = overlay_box_solver(measured_rects)
                if isinstance(solved, dict):
                    resolved_boxes["*"] = solved
                else:
                    # Extreme close-up or occupied frame where no safe transparent overlay
                    # zone exists: preserve live speaker (kept_live) rather than cutting to
                    # an opaque full-screen cutaway.
                    return Prepared("unsafe_composition")
            if not resolved_boxes:
                return Prepared("unsafe_composition")
        use_overlay = render_mode == "overlay_transparent" and bool(resolved_boxes)
        active_theme = {**theme, **(style_override or {})} if use_overlay else theme
        effect_bounds = [{"x": 0.0, "y": 0.0, "w": 1.0, "h": theme["limit"]}]
        if use_overlay and resolved_boxes:
            first_box = next(iter(resolved_boxes.values()))
            if isinstance(first_box, dict):
                effect_bounds = [
                    {
                        "x": float(first_box.get("x", 0.06)),
                        "y": float(first_box.get("y", 0.06)),
                        "w": float(first_box.get("w", 0.88)),
                        "h": float(first_box.get("h", 0.24)),
                    }
                ]
        exchange = Exchange(
            **direction.model_dump(),
            checks=[
                {
                    **row,
                    "effect_bounds": effect_bounds,
                }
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
            w = cut.window
            box = None
            if use_overlay and resolved_boxes:
                box = resolved_boxes.get(cut.scene.window) or resolved_boxes.get("*")
            if use_overlay and isinstance(box, dict):
                target = folder / f"ink-ov-{uuid4().hex}.mkv"
                render_overlay(cut, direction, target, active_theme, box)
                intervals.append(
                    CutawayInterval(
                        w.start,
                        w.end,
                        target,
                        w.shot,
                        ASSET,
                        cut.scene.window,
                        overlay_mode=True,
                    )
                )
            else:
                target = folder / f"ink-{uuid4().hex}.mp4"
                render(cut, direction, target, theme)
                intervals.append(
                    CutawayInterval(w.start, w.end, target, w.shot, ASSET, cut.scene.window)
                )
        require(len(intervals) == len(result.cuts), "partial_render")
    except Exception as exc:  # noqa: BLE001 - optional runtime boundary
        for iv in intervals:
            # A locked scratch file must not prevent returning the live plate.
            with suppress(OSError):
                iv.video_path.unlink(missing_ok=True)
        if str(exc) == "cutaway_asset_too_short":
            return Prepared("cutaway_asset_too_short")
        return Prepared("render_failed")
    return Prepared("prepared", tuple(intervals), exchange)
