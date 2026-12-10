"""Block 3: `data_motion` — Darkroom Depth Plate + Amber-Gold Bars & Trend Curve."""
from __future__ import annotations

import subprocess
from typing import Any

from backend.services.studio.automotion.v10.blocks.fonts import load_font
from backend.services.studio.automotion.v10.registry import (
    BlockContext,
    BlockSpec,
    LayerArtifact,
    VisualBlock,
    register_block,
)
from backend.utils.ffmpeg_utils import get_ffmpeg_path


def _ease_out_cubic(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return 1.0 - (1.0 - t) ** 3


def _build_darkroom_plate(w: int, h: int) -> Any:
    import numpy as np  # noqa: PLC0415 - lazy optional runtime
    from PIL import Image  # noqa: PLC0415 - lazy optional runtime

    yy, xx = np.mgrid[0:h, 0:w]
    nx = (xx - w * 0.45) / (w * 0.65)
    ny = (yy - h * 0.30) / (h * 0.65)
    dist = np.sqrt(nx ** 2 + ny ** 2)
    base_glow = np.exp(-1.4 * (dist ** 2))[:, :, None]

    bg = np.zeros((h, w, 3), dtype=np.float32)
    bg[:, :, 0] = 11.0 + 22.0 * base_glow[:, :, 0]
    bg[:, :, 1] = 13.0 + 24.0 * base_glow[:, :, 0]
    bg[:, :, 2] = 19.0 + 30.0 * base_glow[:, :, 0]

    gx = (xx - w * 0.25) / (w * 0.38)
    gy = (yy - h * 0.28) / (h * 0.26)
    amber = np.exp(-2.2 * (gx ** 2 + gy ** 2))
    bg[:, :, 0] += 36.0 * amber
    bg[:, :, 1] += 22.0 * amber
    bg[:, :, 2] += 4.0 * amber

    rng = np.random.default_rng(77)
    grain = rng.normal(0.0, 2.8, size=(h, w, 1)).astype(np.float32)
    arr = np.clip(bg + grain, 0, 255).astype(np.uint8)
    return Image.fromarray(arr)


@register_block
class DataMotionBlock(VisualBlock):
    name = "data_motion"
    supported_aspects = ("16:9", "9:16")
    requires_asr = False
    face_safety_mode = "full_frame_replace"
    cost_tier = "free_local"

    def render(self, ctx: BlockContext, spec: BlockSpec) -> LayerArtifact:
        from PIL import ImageDraw  # noqa: PLC0415 - lazy optional runtime

        W, H = ctx.width, ctx.height
        dur = spec.duration
        fps_anim = 24
        n_frames = max(12, int(round(dur * fps_anim)))

        kicker = str(spec.params.get("kicker") or "KEY TELEMETRY")
        title = str(spec.params.get("title") or "KEY METRIC")
        raw_metric_val = spec.params.get("metric_value")
        metric_target: float | None = float(raw_metric_val) if raw_metric_val is not None else None
        metric_prefix = str(spec.params.get("metric_prefix") or "")
        metric_suffix = str(
            spec.params.get("metric_suffix") if spec.params.get("metric_suffix") is not None else "%"
        )
        hero_display = str(spec.params.get("hero_display") or "").strip()
        subtitle = str(spec.params.get("subtitle") or "")
        footnote = str(spec.params.get("footnote") or spec.params.get("footer") or "")
        bars = spec.params.get("bars") or []

        base_plate = _build_darkroom_plate(W, H)
        frames_dir = ctx.work_dir / f"data_frames_{int(spec.start * 100)}"
        frames_dir.mkdir(parents=True, exist_ok=True)

        m_dim = min(W, H)
        kicker_font = load_font(max(16, int(m_dim * 0.025)), bold=True)
        title_font = load_font(max(24, int(m_dim * 0.042)), bold=True)
        big_font = load_font(max(64, int(m_dim * 0.145)), bold=True)
        sub_font = load_font(max(20, int(m_dim * 0.032)), bold=False)
        bar_font = load_font(max(18, int(m_dim * 0.030)), bold=True)
        foot_font = load_font(max(15, int(m_dim * 0.022)), bold=False)

        pad_x = int(W * 0.09)
        usable_w = W - 2 * pad_x

        for i in range(n_frames):
            t = i / max(1, n_frames - 1)
            eased = _ease_out_cubic(min(1.0, t / 0.58))
            img = base_plate.copy()
            draw = ImageDraw.Draw(img, "RGBA")

            grid_step = max(56, W // 11)
            for gx in range(pad_x, W - pad_x + 1, grid_step):
                draw.line([(gx, int(H * 0.12)), (gx, int(H * 0.86))], fill=(255, 255, 255, 10), width=1)
            for gy in range(int(H * 0.14), int(H * 0.86), grid_step):
                draw.line([(pad_x, gy), (W - pad_x, gy)], fill=(255, 255, 255, 10), width=1)

            y = int(H * (0.16 if ctx.aspect == "9:16" else 0.13))
            kw = int(kicker_font.getlength(kicker)) + 22
            kh = max(24, int(m_dim * 0.038))
            draw.rounded_rectangle([pad_x, y, pad_x + kw, y + kh], radius=6, fill=(245, 184, 58, 32), outline=(245, 184, 58, 130), width=1)
            draw.text((pad_x + 11, y + 4), kicker, fill=(245, 184, 58, 255), font=kicker_font)
            y += kh + int(H * 0.024)

            draw.text((pad_x, y), title, fill=(235, 240, 248, 255), font=title_font)
            y += int(m_dim * 0.062)

            if hero_display:
                draw.text((pad_x, y), hero_display, fill=(245, 184, 58, 255), font=big_font)
                y += int(m_dim * 0.175)
            elif metric_target is not None:
                cur_val = metric_target * eased
                val_str = (
                    f"{metric_prefix}{cur_val:.0f}{metric_suffix}"
                    if abs(metric_target - round(metric_target)) < 0.01
                    else f"{metric_prefix}{cur_val:.1f}{metric_suffix}"
                )
                draw.text((pad_x, y), val_str, fill=(245, 184, 58, 255), font=big_font)
                y += int(m_dim * 0.175)

            if subtitle:
                draw.text((pad_x, y), subtitle, fill=(184, 194, 210, 240), font=sub_font)
                y += int(m_dim * 0.07)

            if bars:
                max_v = max(1e-6, max(abs(float(b["value"])) for b in bars))
                bar_h = max(24, int(H * (0.032 if ctx.aspect == "9:16" else 0.042)))
                draw.line([(pad_x, y - 8), (pad_x + usable_w, y - 8)], fill=(255, 255, 255, 36), width=1)
                y += 10

                curve_pts = []
                for b in bars[:4]:
                    lbl = str(b["label"])
                    v = float(b["value"])
                    disp = str(b.get("display") or f"{v:g}")
                    hl = bool(b.get("highlight"))
                    draw.text((pad_x, y), lbl, fill=(228, 234, 244, 255), font=bar_font)
                    dw = int(bar_font.getlength(disp))
                    draw.text(
                        (pad_x + usable_w - dw, y),
                        disp,
                        fill=(245, 184, 58, 255) if hl else (164, 174, 190, 240),
                        font=bar_font,
                    )
                    y += int(bar_h * 0.98)
                    draw.rounded_rectangle([pad_x, y, pad_x + usable_w, y + bar_h], radius=8, fill=(255, 255, 255, 16))
                    fill_w = max(14, int(usable_w * (v / max_v) * eased))
                    col = (245, 184, 58, 245) if hl else (104, 122, 152, 200)
                    draw.rounded_rectangle([pad_x, y, pad_x + fill_w, y + bar_h], radius=8, fill=col)
                    if hl:
                        draw.rounded_rectangle([pad_x + fill_w - 6, y + 3, pad_x + fill_w - 2, y + bar_h - 3], radius=2, fill=(255, 244, 210, 230))
                    curve_pts.append((pad_x + fill_w, y + bar_h // 2))
                    y += int(bar_h * 1.48)

                if len(curve_pts) >= 2:
                    draw.line(curve_pts, fill=(245, 184, 58, 120), width=2)
                    for px, py in curve_pts:
                        draw.ellipse([px - 4, py - 4, px + 4, py + 4], fill=(255, 236, 179, 230))

            if footnote:
                foot_y = int(H * 0.88)
                draw.line([(pad_x, foot_y - 10), (pad_x + usable_w, foot_y - 10)], fill=(255, 255, 255, 24), width=1)
                draw.text((pad_x, foot_y), footnote, fill=(130, 140, 156, 220), font=foot_font)

            img.save(frames_dir / f"f_{i:04d}.png")

        out_mp4 = ctx.work_dir / f"data_motion_{int(spec.start * 100)}.mp4"
        subprocess.run(
            [
                get_ffmpeg_path(), "-v", "error", "-y",
                "-framerate", str(fps_anim),
                "-i", str(frames_dir / "f_%04d.png"),
                "-r", str(ctx.fps),
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "fast",
                str(out_mp4),
            ],
            check=True,
            timeout=60,
        )
        return LayerArtifact(
            kind=self.name,
            start=spec.start,
            end=spec.end,
            mode="replace_video",
            path=out_mp4,
            w=W,
            h=H,
            sfx_cue="soft_tick_swell",
            meta={
                "title": title,
                "metric": hero_display or (f"{metric_prefix}{metric_target}{metric_suffix}" if metric_target is not None else ""),
            },
        )
