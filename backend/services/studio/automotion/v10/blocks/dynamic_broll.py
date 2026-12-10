"""Block 4: `dynamic_broll` — Configurable B-Roll with Adaptive Luma Matching & 35mm Grain."""
from __future__ import annotations

from pathlib import Path
import subprocess

from backend.services.studio.automotion.v10.registry import (
    BlockContext,
    BlockSpec,
    LayerArtifact,
    VisualBlock,
    register_block,
)
from backend.utils.ffmpeg_utils import get_ffmpeg_path


@register_block
class DynamicBRollBlock(VisualBlock):
    name = "dynamic_broll"
    supported_aspects = ("16:9", "9:16")
    requires_asr = False
    face_safety_mode = "full_frame_replace"
    cost_tier = "paid_gen"

    def render(self, ctx: BlockContext, spec: BlockSpec) -> LayerArtifact:
        raw_path = spec.params.get("broll_path")
        if not raw_path:
            raise FileNotFoundError("dynamic_broll requires a configured broll_path")
        broll_src = Path(str(raw_path))
        if not broll_src.is_file():
            raise FileNotFoundError(f"Configured B-Roll file not found: {broll_src.name}")

        W, H = ctx.width, ctx.height
        dur = spec.duration
        broll_seek = float(spec.params.get("broll_seek_sec", 0.0))

        luma_delta = 0.0
        eq_brightness = 0.0
        bright_daylight = ctx.signals.source_mean_luma >= 135.0
        if bright_daylight:
            # Bright natural-light source (e.g. whiteboard/daylight studio): keep B-Roll bright & airy,
            # never apply darkroom dimming or heavy vignette that causes jarring black cuts.
            eq_brightness = 0.02
        elif ctx.profile.adaptive_luma_enabled:
            if ctx.signals.source_mean_luma > ctx.profile.broll_darken_when_source_luma_above:
                luma_delta = ctx.profile.broll_target_luma_delta
                eq_brightness = max(-0.18, min(0.0, luma_delta / 255.0))

        out_mp4 = ctx.work_dir / f"broll_{int(spec.start * 100)}.mp4"
        # Full-bleed scale+crop guarantees zero top/bottom or pillarbox black borders
        vf_parts = [
            f"scale={W}:{H}:force_original_aspect_ratio=increase",
            f"crop={W}:{H}",
            f"eq=brightness={eq_brightness:.3f}:contrast=1.04:saturation={'1.00' if bright_daylight else '0.94'}",
            "noise=alls=4:allf=t",
            *([] if bright_daylight else ["vignette=PI/7"]),
            "setsar=1",
        ]
        subprocess.run(
            [
                get_ffmpeg_path(), "-v", "error", "-y",
                "-stream_loop", "-1",
                "-ss", f"{broll_seek:.2f}",
                "-t", f"{dur:.2f}",
                "-i", str(broll_src),
                "-an",
                "-vf", ",".join(vf_parts),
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
            luma_delta=luma_delta,
            sfx_cue="subtle_air_shift",
            meta={
                "source_mean_luma": ctx.signals.source_mean_luma,
                "applied_luma_delta": luma_delta,
                "film_grain_35mm": True,
            },
        )
