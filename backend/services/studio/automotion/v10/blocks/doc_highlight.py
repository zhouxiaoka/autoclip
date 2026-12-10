"""Block 2: `doc_highlight` — Vox / NYT Editorial Archival Paper + 12fps Brush Highlighter."""
from __future__ import annotations

import subprocess

from backend.services.studio.automotion.v10.blocks.fonts import load_font, wrap_text
from backend.services.studio.automotion.v10.registry import (
    BlockContext,
    BlockSpec,
    LayerArtifact,
    VisualBlock,
    register_block,
)
from backend.utils.ffmpeg_utils import get_ffmpeg_path


@register_block
class DocHighlightBlock(VisualBlock):
    name = "doc_highlight"
    supported_aspects = ("16:9", "9:16")
    requires_asr = False
    face_safety_mode = "full_frame_replace"
    cost_tier = "free_local"

    def render(self, ctx: BlockContext, spec: BlockSpec) -> LayerArtifact:
        import numpy as np  # noqa: PLC0415 - lazy optional runtime
        from PIL import Image, ImageDraw  # noqa: PLC0415 - lazy optional runtime

        W, H = ctx.width, ctx.height
        dur = spec.duration
        fps_anim = 12
        n_frames = max(6, int(round(dur * fps_anim)))

        source_label = str(spec.params.get("source") or spec.params.get("header") or "EDITORIAL BRIEF")
        headline = str(spec.params.get("headline") or "").strip()
        quote = str(spec.params.get("quote") or "")
        highlight = str(spec.params.get("highlight") or "")
        footnote = str(spec.params.get("footnote") or "")

        bw, bh = int(W * 1.08), int(H * 1.08)
        yy, xx = np.mgrid[0:bh, 0:bw]
        nx = (xx - bw * 0.5) / (bw * 0.5)
        ny = (yy - bh * 0.5) / (bh * 0.5)
        rad = np.sqrt(nx ** 2 + ny ** 2)
        vig = np.clip(1.0 - 0.16 * (rad ** 2), 0.78, 1.0)[:, :, None]

        rng = np.random.default_rng(108)
        paper_base = np.array([244, 239, 229], dtype=np.float32) * vig
        grain = rng.normal(0.0, 4.2, size=(bh, bw, 1)).astype(np.float32)
        fibers = rng.normal(0.0, 1.5, size=(bh, 1, 1)).astype(np.float32)
        arr = np.clip(paper_base + grain + fibers, 0, 255).astype(np.uint8)
        base_sheet = Image.fromarray(arr)

        frames_dir = ctx.work_dir / f"doc_frames_{int(spec.start * 100)}"
        frames_dir.mkdir(parents=True, exist_ok=True)

        pad_x = int(bw * 0.095)
        card_w = bw - 2 * pad_x

        if ctx.aspect == "9:16":
            meta_sz = max(20, int(bw * 0.029))
            head_sz = max(42, int(bw * 0.062))
            body_sz = max(31, int(bw * 0.045))
            foot_sz = max(18, int(bw * 0.025))
        else:
            meta_sz = max(20, int(bh * 0.028))
            head_sz = max(44, int(bh * 0.062))
            body_sz = max(30, int(bh * 0.042))
            foot_sz = max(17, int(bh * 0.024))

        meta_font = load_font(meta_sz, bold=True)
        head_font = load_font(head_sz, bold=True)
        body_font = load_font(body_sz, bold=False)
        foot_font = load_font(foot_sz, bold=False)

        head_lines = wrap_text(headline, head_font, card_w)[:2] if headline else []
        body_lines = wrap_text(quote, body_font, card_w)[:5]
        hl_tokens = [tok.strip() for tok in highlight.split() if len(tok.strip()) >= 3] if highlight else []

        for i in range(n_frames):
            progress = i / max(1, n_frames - 1)
            hl_prog = min(1.0, max(0.0, (progress - 0.10) / 0.42))
            img = base_sheet.copy()
            draw = ImageDraw.Draw(img, "RGBA")

            y = int(bh * (0.22 if ctx.aspect == "9:16" else 0.17))
            draw.rectangle([pad_x, y - 22, pad_x + card_w, y - 18], fill=(24, 24, 28, 235))
            draw.rectangle([pad_x, y - 14, pad_x + card_w, y - 12], fill=(24, 24, 28, 120))
            draw.text((pad_x, y), source_label, fill=(118, 108, 96, 255), font=meta_font)
            y += int(meta_sz * 1.9)

            for line in head_lines:
                draw.text((pad_x, y), line, fill=(18, 20, 24, 255), font=head_font)
                y += int(head_sz * 1.32)

            y += int(head_sz * 0.25)
            draw.rectangle([pad_x, y, pad_x + int(card_w * 0.28), y + 3], fill=(217, 146, 28, 220))
            y += int(body_sz * 0.95)

            matched_any = False
            for idx_line, line in enumerate(body_lines):
                is_hl = (
                    (highlight and (highlight in line or (len(highlight) >= 4 and highlight[:4] in line) or (len(highlight) >= 4 and highlight[-4:] in line)))
                    or (hl_tokens and sum(1 for tk in hl_tokens if tk in line) >= min(2, len(hl_tokens)))
                )
                if is_hl:
                    matched_any = True
                if (is_hl or (not matched_any and idx_line == len(body_lines) - 1)) and hl_prog > 0:
                    lw = int(body_font.getlength(line) * hl_prog)
                    lh = int(body_sz * 1.24)
                    draw.rounded_rectangle(
                        [pad_x - 8, y - 2, pad_x + lw + 10, y + lh],
                        radius=6,
                        fill=(248, 191, 44, 160),
                    )
                draw.text((pad_x, y), line, fill=(28, 30, 35, 255), font=body_font)
                y += int(body_sz * 1.56)

            if footnote:
                foot_y = int(bh * 0.80)
                draw.rectangle([pad_x, foot_y - 12, pad_x + card_w, foot_y - 11], fill=(24, 24, 28, 60))
                draw.text((pad_x, foot_y), footnote, fill=(120, 114, 106, 235), font=foot_font)

            zoom = 1.0 + 0.045 * progress
            crop_w = int(W / zoom)
            crop_h = int(H / zoom)
            cx, cy = bw // 2, bh // 2
            cropped = img.crop((cx - crop_w // 2, cy - crop_h // 2, cx + crop_w // 2, cy + crop_h // 2))
            cropped = cropped.resize((W, H), Image.Resampling.LANCZOS)
            cropped.save(frames_dir / f"f_{i:04d}.png")

        out_mp4 = ctx.work_dir / f"doc_highlight_{int(spec.start * 100)}.mp4"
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
            sfx_cue="paper_highlight",
            meta={"fps_cadence": fps_anim, "headline": headline},
        )
