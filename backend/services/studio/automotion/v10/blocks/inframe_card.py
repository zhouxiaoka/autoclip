"""Block 1: `inframe_card` — 16:9 OTS shoulder frosted card / 9:16 crown-safe top floating card."""
from __future__ import annotations

from backend.services.studio.automotion.v10.blocks.fonts import load_font, wrap_text
from backend.services.studio.automotion.v10.registry import (
    BlockContext,
    BlockSpec,
    LayerArtifact,
    VisualBlock,
    register_block,
)


def compute_inframe_card_geometry(
    width: int,
    height: int,
    aspect: str,
    face_cx: float | None,
    face_y: float | None,
    face_h: float | None,
    face_boxes: list[tuple[float, float, float, float]] | None = None,
) -> tuple[int, int, int, int, str]:
    """Pure geometry calculation (testable without Pillow): guarantees zero face/crown occlusion.

    Returns ``ch == 0`` with a ``*_skip_face_conflict`` placement when no
    non-overlapping placement exists across all sampled faces in the window.
    """
    if aspect == "16:9":
        cw = int(width * 0.34)
        ch = int(height * 0.44)
        y = int(height * 0.16)
        left_x = int(width * 0.045)
        right_x = int(width * 0.615)

        def _overlaps_any(cx0: int, cy0: int, cw0: int, ch0: int) -> bool:
            if not face_boxes:
                return False
            cx1, cy1 = cx0 + cw0, cy0 + ch0
            for fx, fy, fw, fh in face_boxes:
                fx0, fy0 = int(fx * width), int(fy * height)
                fx1, fy1 = int((fx + fw) * width), int((fy + fh) * height)
                if max(cx0, fx0) < min(cx1, fx1) and max(cy0, fy0) < min(cy1, fy1):
                    return True
            return False

        prefer_left = face_cx is not None and face_cx > 0.52
        candidates = (
            [(left_x, "ots_left"), (right_x, "ots_right")]
            if prefer_left
            else [(right_x, "ots_right"), (left_x, "ots_left")]
        )
        for cand_x, cand_place in candidates:
            if not _overlaps_any(cand_x, y, cw, ch):
                return cand_x, y, cw, ch, cand_place
        return 0, 0, 0, 0, "ots_skip_face_conflict"

    # 9:16 portrait: Crown-safe Top Floating Card with 0.12*face_h headroom above Haar face box
    cw = int(width * 0.88)
    target_ch = int(height * 0.145)
    min_ch = int(height * 0.085)
    min_top_y = int(height * 0.038)
    x = (width - cw) // 2

    # Compute the strictest crown ceiling across all sampled faces in the window
    crown_ceilings: list[int] = []
    if face_boxes:
        for _fx, fy, _fw, fh in face_boxes:
            crown_ceilings.append(int((fy - 0.12 * fh - 0.03) * height))
    elif face_y is not None and face_h is not None:
        crown_ceilings.append(int((face_y - 0.12 * face_h - 0.03) * height))

    if crown_ceilings:
        crown_top_y = min(crown_ceilings)
        avail_h = crown_top_y - min_top_y
        if avail_h < min_ch:
            return 0, 0, 0, 0, "portrait_skip_face_conflict"
        ch = min(target_ch, avail_h)
        y = max(min_top_y, min(int(height * 0.055), crown_top_y - ch))
    else:
        ch = target_ch
        y = int(height * 0.05)
    return x, y, cw, ch, "portrait_top_crown_safe"


@register_block
class InFrameCardBlock(VisualBlock):
    name = "inframe_card"
    supported_aspects = ("16:9", "9:16")
    requires_asr = False
    face_safety_mode = "avoid_face_bbox"
    cost_tier = "free_local"

    def render(self, ctx: BlockContext, spec: BlockSpec) -> LayerArtifact:
        from PIL import Image, ImageDraw, ImageFilter  # noqa: PLC0415 - lazy optional runtime

        W, H = ctx.width, ctx.height
        fb = ctx.signals.face_box_in_window(spec.start, spec.end)
        win_boxes = [
            (b.x, b.y, b.w, b.h)
            for b in ctx.signals.face_boxes_in_window(spec.start, spec.end)
        ]
        x, y, cw, ch, placement = compute_inframe_card_geometry(
            W,
            H,
            ctx.aspect,
            fb.cx if fb else None,
            fb.y if fb else None,
            fb.h if fb else None,
            face_boxes=win_boxes or None,
        )
        if cw <= 0 or ch <= 0:
            return LayerArtifact(
                kind=self.name,
                start=spec.start,
                end=spec.end,
                mode="overlay_png",
                path=None,
                sfx_cue=None,
                meta={"placement": placement, "skipped": True},
            )

        shadow_pad = 16
        canvas = Image.new("RGBA", (cw + 2 * shadow_pad, ch + 2 * shadow_pad), (0, 0, 0, 0))
        sdraw = ImageDraw.Draw(canvas)
        sdraw.rounded_rectangle(
            [shadow_pad + 2, shadow_pad + 6, shadow_pad + cw - 2, shadow_pad + ch + 4],
            radius=20,
            fill=(0, 0, 0, 125),
        )
        canvas = canvas.filter(ImageFilter.GaussianBlur(radius=8))

        draw = ImageDraw.Draw(canvas)
        rx0, ry0 = shadow_pad, shadow_pad
        rx1, ry1 = shadow_pad + cw - 1, shadow_pad + ch - 1

        draw.rounded_rectangle(
            [rx0, ry0, rx1, ry1],
            radius=18,
            fill=(15, 17, 23, 232),
            outline=(255, 245, 225, 64),
            width=2,
        )
        accent = tuple(spec.params.get("accent_rgb", (245, 184, 58)))
        draw.rounded_rectangle(
            [rx0 + 10, ry0 + 16, rx0 + 14, ry1 - 16],
            radius=2,
            fill=(*accent, 215),
        )

        tag = str(spec.params.get("tag") or spec.params.get("kicker") or "KEY INSIGHT")
        title = str(spec.params.get("title") or spec.params.get("headline") or "")
        body = str(spec.params.get("body") or "")

        pad_x = max(24, int(cw * 0.065))
        pad_y = max(16, int(ch * 0.11))
        if ctx.aspect == "9:16":
            tag_sz = max(15, int(ch * 0.105))
            title_sz = max(24, int(ch * 0.185))
            body_sz = max(17, int(ch * 0.125))
        else:
            tag_sz = max(14, int(ch * 0.055))
            title_sz = max(24, int(ch * 0.095))
            body_sz = max(17, int(ch * 0.068))

        tag_font = load_font(tag_sz, bold=True)
        title_font = load_font(title_sz, bold=True)
        body_font = load_font(body_sz, bold=False)

        tw = int(tag_font.getlength(tag)) + 20
        th = tag_sz + 10
        draw.rounded_rectangle(
            [rx0 + pad_x, ry0 + pad_y, rx0 + pad_x + tw, ry0 + pad_y + th],
            radius=6,
            fill=(*accent, 34),
            outline=(*accent, 145),
            width=1,
        )
        draw.text((rx0 + pad_x + 10, ry0 + pad_y + 3), tag, fill=(*accent, 255), font=tag_font)

        cur_y = ry0 + pad_y + th + max(10, int(ch * 0.06))
        max_text_w = cw - pad_x - 20
        content_bottom = ry1 - max(10, int(ch * 0.06))
        title_step = int(title_sz * 1.32)
        for line in wrap_text(title, title_font, max_text_w)[:2]:
            if cur_y + title_sz > content_bottom:
                break
            draw.text((rx0 + pad_x, cur_y), line, fill=(248, 250, 252, 255), font=title_font)
            cur_y += title_step
        cur_y += max(4, int(ch * 0.03))
        body_step = int(body_sz * 1.42)
        for line in wrap_text(body, body_font, max_text_w)[:3]:
            if cur_y + body_sz > content_bottom:
                break
            draw.text((rx0 + pad_x, cur_y), line, fill=(198, 206, 220, 240), font=body_font)
            cur_y += body_step

        out_path = ctx.work_dir / f"inframe_card_{int(spec.start * 100)}.png"
        canvas.save(out_path)
        return LayerArtifact(
            kind=self.name,
            start=spec.start,
            end=spec.end,
            mode="overlay_png",
            path=out_path,
            x=max(0, x - shadow_pad),
            y=max(0, y - shadow_pad),
            w=cw + 2 * shadow_pad,
            h=ch + 2 * shadow_pad,
            sfx_cue="soft_card_pop",
            meta={"placement": placement, "face_cx": fb.cx if fb else None, "face_y": fb.y if fb else None},
        )
