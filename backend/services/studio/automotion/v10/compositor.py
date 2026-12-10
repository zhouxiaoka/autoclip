"""Layer 4: FFmpeg Compositor for AutoMotion v10 (zero top-level numpy/PIL/cv2 imports)."""
from __future__ import annotations

from pathlib import Path
import subprocess

from backend.services.studio.automotion.v10.audio_sfx import synthesize_micro_foley_wav
from backend.services.studio.automotion.v10.registry import BlockContext, LayerArtifact
from backend.utils.ffmpeg_utils import get_ffmpeg_path


def composite_timeline(
    ctx: BlockContext,
    artifacts: list[LayerArtifact],
    out_mp4: Path,
) -> Path:
    """Composite source video + rendered LayerArtifacts + restrained micro-Foley SFX."""
    W, H = ctx.width, ctx.height
    dur = ctx.signals.duration_sec
    ffmpeg = get_ffmpeg_path()

    inputs = ["-i", str(ctx.source_video)]
    filter_chains: list[str] = []
    cur_label = "[0:v]"
    next_in = 1

    for idx, art in enumerate(artifacts):
        if art.mode == "camera_zoom":
            zw = int(round(W * art.zoom)) // 2 * 2
            zh = int(round(H * art.zoom)) // 2 * 2
            acx = float(art.meta.get("anchor_cx", 0.5))
            acy = float(art.meta.get("anchor_cy", 0.42))
            ox = max(0, min(zw - W, int(round(zw * acx - W / 2))))
            oy = max(0, min(zh - H, int(round(zh * acy - H / 2))))
            z_lbl = f"[z{idx}]"
            out_lbl = f"[v{idx}]"
            filter_chains.append(
                f"{cur_label}split[base{idx}][srcz{idx}];"
                f"[srcz{idx}]scale={zw}:{zh},crop={W}:{H}:{ox}:{oy}{z_lbl};"
                f"[base{idx}]{z_lbl}overlay=0:0:enable='between(t,{art.start:.2f},{art.end:.2f})'{out_lbl}"
            )
            cur_label = out_lbl
        elif art.mode == "replace_video" and art.path and art.path.is_file():
            inputs += ["-i", str(art.path)]
            in_idx = next_in
            next_in += 1
            out_lbl = f"[v{idx}]"
            filter_chains.append(
                f"[{in_idx}:v]setpts=PTS-STARTPTS+{art.start:.2f}/TB[rep{idx}];"
                f"{cur_label}[rep{idx}]overlay=0:0:eof_action=pass:enable='between(t,{art.start:.2f},{art.end:.2f})'{out_lbl}"
            )
            cur_label = out_lbl
        elif art.mode == "overlay_png" and art.path and art.path.is_file():
            inputs += ["-i", str(art.path)]
            in_idx = next_in
            next_in += 1
            out_lbl = f"[v{idx}]"
            filter_chains.append(
                f"{cur_label}[{in_idx}:v]overlay={art.x}:{art.y}:enable='between(t,{art.start:.2f},{art.end:.2f})'{out_lbl}"
            )
            cur_label = out_lbl

    if not filter_chains:
        return ctx.source_video

    sfx_cues = [(a.start, a.sfx_cue) for a in artifacts if a.sfx_cue]
    audio_map = "0:a?"
    if sfx_cues:
        sfx_wav = synthesize_micro_foley_wav(dur, sfx_cues, ctx.work_dir / "micro_foley.wav")
        inputs += ["-i", str(sfx_wav)]
        sfx_idx = next_in
        next_in += 1
        filter_chains.append(
            f"[0:a][{sfx_idx}:a]amix=inputs=2:duration=first:dropout_transition=0[aout]"
        )
        audio_map = "[aout]"

    cmd = [
        ffmpeg, "-v", "error", "-y",
        *inputs,
        "-filter_complex", ";".join(filter_chains),
        "-map", cur_label,
        "-map", audio_map,
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "fast", "-crf", "20",
        "-c:a", "aac", "-b:a", "128k",
        str(out_mp4),
    ]
    subprocess.run(cmd, check=True, timeout=180)
    return out_mp4
