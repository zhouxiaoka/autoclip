"""SFX synthesis, rounded alpha masks/decor, SRT fallback, ASS subtitles, and Pillow caption fallback."""
from __future__ import annotations

import io
import re
import wave
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from backend.services.studio.automotion.contracts import (
    ArtDirectionSpec,
    CaptionCue,
    RenderedCueArtifact,
)


def _s4():
    from backend.services.studio.automotion import stage4_compositor as m
    return m


def _write_tactile_sfx_wav(wav_path: Path, sample_rate: int = 48000) -> Path:
    """Synthesize a -18dB (peak ~0.125) warm editorial paper/film transition micro-SFX."""
    dur = 0.18
    n = int(round(dur * sample_rate))
    t = np.linspace(0.0, dur, n, endpoint=False, dtype=np.float64)
    rng = np.random.default_rng(808)
    # Soft warm low-mid thump + subtle filtered paper rustle, strictly capped at -18.06 dBFS (0.125)
    sweep = np.sin(2.0 * np.pi * (170.0 + 190.0 * (t / dur)) * t) * np.exp(-19.0 * t)
    rustle_raw = rng.normal(0.0, 1.0, size=n)
    kernel = np.ones(7, dtype=np.float64) / 7.0
    rustle = np.convolve(rustle_raw, kernel, mode="same") * np.exp(-26.0 * t)
    env = np.sin(np.pi * np.clip(t / dur, 0.0, 1.0)) ** 0.65
    sig = (0.76 * sweep + 0.24 * rustle) * env
    peak = float(np.max(np.abs(sig))) or 1.0
    sig = (sig / peak) * 0.125  # -18.06 dBFS peak
    pcm = np.clip(np.round(sig * 32767.0), -32767, 32767).astype(np.int16)
    stereo = np.column_stack([pcm, pcm]).ravel()
    with wave.open(str(wav_path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(stereo.tobytes())
    return wav_path


def _write_speaker_window_mask(mask_path: Path) -> Path:
    s4 = _s4()
    mk = Image.new("L", (s4.SPLIT_SPEAKER_W, s4.SPLIT_SPEAKER_H), 0)
    ImageDraw.Draw(mk).rounded_rectangle(
        [0, 0, s4.SPLIT_SPEAKER_W - 1, s4.SPLIT_SPEAKER_H - 1],
        radius=6,
        fill=255,
    )
    mk.save(mask_path)
    return mask_path


def _write_wide_cinema_mask(mask_path: Path) -> Path:
    """Write 1008x568 grayscale mask with exact 1008x567 active 16:9 rounded window + 1px transparent bottom pad."""
    s4 = _s4()
    mk = Image.new("L", (s4.WIDE_CINEMA_W, s4._WIDE_CINEMA_STREAM_H), 0)
    ImageDraw.Draw(mk).rounded_rectangle(
        [0, 0, s4.WIDE_CINEMA_W - 1, s4.WIDE_CINEMA_H - 1],
        radius=6,
        fill=255,
    )
    mk.save(mask_path)
    return mask_path


def _hex_to_rgb_safe(hex_str: str | None, fallback: tuple[int, int, int]) -> tuple[int, int, int]:
    h = str(hex_str or "").strip().lstrip("#")
    if len(h) == 3:
        h = "".join(ch * 2 for ch in h)
    if len(h) != 6:
        return fallback
    try:
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
    except ValueError:
        return fallback


def _srgb_rel_lum(rgb: tuple[int, int, int]) -> float:
    def _c(v: int) -> float:
        s = v / 255.0
        return s / 12.92 if s <= 0.04045 else ((s + 0.055) / 1.055) ** 2.4

    return 0.2126 * _c(rgb[0]) + 0.7152 * _c(rgb[1]) + 0.0722 * _c(rgb[2])


def _is_artifact_light_surface(art: RenderedCueArtifact, art_direction: ArtDirectionSpec | None) -> bool:
    """Detect whether a full_canvas_vo / canvas_corner_pip artifact uses a light editorial paper surface."""
    s4 = _s4()
    m = re.search(
        r"\.ac-(?:full-vo|corner-pip)-sheet\s*\{[^}]*background-color\s*:\s*(#[0-9a-fA-F]{3,6})",
        art.html_code or "",
        flags=re.DOTALL,
    )
    if not m:
        m = re.search(r"--ac-bg\s*:\s*(#[0-9a-fA-F]{3,6})", art.html_code or "")
    if m:
        return s4._srgb_rel_lum(s4._hex_to_rgb_safe(m.group(1), (24, 21, 19))) > 0.42
    return bool(art_direction is not None and art_direction.is_light_surface)


def _write_corner_pip_mask_and_decor(
    tmp_dir: Path,
    pw: int,
    ph: int,
    art_direction: ArtDirectionSpec | None,
    is_light_canvas: bool,
) -> tuple[Path, Path]:
    """Write 4x anti-aliased rounded PiP alpha mask + combined outer soft shadow & 3px surface-matched border PNG."""
    s4 = _s4()
    tag = f"{pw}x{ph}_{'light' if is_light_canvas else 'dark'}"
    mask_path = tmp_dir / f"corner_pip_mask_{tag}.png"
    decor_path = tmp_dir / f"corner_pip_decor_{tag}.png"
    if mask_path.is_file() and decor_path.is_file():
        return mask_path, decor_path

    ss = 4
    radius = 18
    hi_mask = Image.new("L", (pw * ss, ph * ss), 0)
    ImageDraw.Draw(hi_mask).rounded_rectangle(
        [0, 0, pw * ss - 1, ph * ss - 1],
        radius=radius * ss,
        fill=255,
    )
    lo_mask = hi_mask.resize((pw, ph), Image.Resampling.LANCZOS)
    lo_mask.save(mask_path)

    pad = s4._PIP_SHADOW_PAD
    dw, dh = pw + pad * 2, ph + pad * 2

    # 1. Outer soft drop shadow (punched out inside speaker frame so speaker pixels stay 100% untinted)
    sh_alpha = Image.new("L", (dw, dh), 0)
    ImageDraw.Draw(sh_alpha).rounded_rectangle(
        [pad, pad + 3, pad + pw - 1, pad + ph + 2],
        radius=radius,
        fill=88 if is_light_canvas else 148,
    )
    sh_blur = sh_alpha.filter(ImageFilter.GaussianBlur(radius=5.5))
    sh_arr = np.asarray(sh_blur, dtype=np.float32)
    inner_arr = np.zeros((dh, dw), dtype=np.float32)
    inner_arr[pad : pad + ph, pad : pad + pw] = np.asarray(lo_mask, dtype=np.float32) / 255.0
    outer_only_alpha = np.clip(sh_arr * (1.0 - inner_arr), 0.0, 255.0).astype(np.uint8)

    decor_rgba = np.zeros((dh, dw, 4), dtype=np.uint8)
    decor_rgba[..., 0] = 16
    decor_rgba[..., 1] = 14
    decor_rgba[..., 2] = 12
    decor_rgba[..., 3] = outer_only_alpha
    decor_img = Image.fromarray(decor_rgba, mode="RGBA")

    # 2. 4x supersampled 3px anti-aliased surface-matched editorial border + 1px accent inner rule
    if art_direction is not None:
        border_rgb = (
            s4._hex_to_rgb_safe(art_direction.ink_primary_hex, (28, 36, 42))
            if is_light_canvas
            else s4._hex_to_rgb_safe(art_direction.ink_primary_hex, (242, 236, 225))
        )
        accent_rgb = s4._hex_to_rgb_safe(art_direction.accent_hex, (200, 75, 49))
    else:
        border_rgb = (32, 38, 44) if is_light_canvas else (242, 236, 225)
        accent_rgb = (196, 74, 48)

    hi_border = Image.new("RGBA", (dw * ss, dh * ss), (0, 0, 0, 0))
    b_draw = ImageDraw.Draw(hi_border)
    x0, y0 = pad * ss, pad * ss
    x1, y1 = (pad + pw) * ss - 1, (pad + ph) * ss - 1
    b_draw.rounded_rectangle(
        [x0, y0, x1, y1],
        radius=radius * ss,
        outline=(*border_rgb, 232 if is_light_canvas else 210),
        width=3 * ss,
    )
    b_draw.rounded_rectangle(
        [x0 - 2, y0 - 2, x1 + 2, y1 + 2],
        radius=radius * ss + 2,
        outline=(*accent_rgb, 180),
        width=max(2, ss),
    )
    lo_border = hi_border.resize((dw, dh), Image.Resampling.LANCZOS)
    decor_img = Image.alpha_composite(decor_img, lo_border)
    decor_img.save(decor_path)
    return mask_path, decor_path


def _parse_srt_fallback(srt_path: Path | str) -> list[CaptionCue]:
    p = Path(srt_path) if srt_path else None
    if p is None or not p.is_file():
        return []
    raw = p.read_text(encoding="utf-8", errors="replace").strip()
    if not raw:
        return []
    blocks = re.split(r"\r?\n\r?\n+", raw)
    cues: list[CaptionCue] = []
    ts_re = re.compile(
        r"(\d{1,2}):(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*(\d{1,2}):(\d{2}):(\d{2})[,.](\d{3})"
    )
    for idx, blk in enumerate(blocks, start=1):
        lines = [ln.strip() for ln in blk.splitlines() if ln.strip()]
        if len(lines) < 2:
            continue
        m = ts_re.search(lines[0])
        text_start = 1
        if m is None and len(lines) >= 2:
            m = ts_re.search(lines[1])
            text_start = 2
        if m is None:
            continue
        g = [int(x) for x in m.groups()]
        s_sec = g[0] * 3600 + g[1] * 60 + g[2] + g[3] / 1000.0
        e_sec = g[4] * 3600 + g[5] * 60 + g[6] + g[7] / 1000.0
        txt = " ".join(lines[text_start:]).strip()
        if txt and e_sec > s_sec:
            cues.append(CaptionCue(index=idx, start=round(s_sec, 3), end=round(e_sec, 3), text=txt))
    return cues


def _format_ass_ts(sec: float) -> str:
    s = max(0.0, float(sec))
    h = int(s // 3600)
    s -= h * 3600
    m = int(s // 60)
    s -= m * 60
    cs = int(round(s * 100))
    whole = cs // 100
    rem_cs = cs % 100
    if whole >= 60:
        m += 1
        whole -= 60
    return f"{h}:{m:02d}:{whole:02d}.{rem_cs:02d}"


def _rgb_to_ass_bgr(rgb: tuple[int, int, int], alpha: int = 0) -> str:
    r, g, b = [max(0, min(255, int(c))) for c in rgb]
    a = max(0, min(255, int(alpha)))
    return f"&H{a:02X}{b:02X}{g:02X}{r:02X}"


def _split_caption_span_by_light_windows(
    st: float,
    en: float,
    light_windows: list[tuple[float, float]],
) -> list[tuple[float, float, bool]]:
    """Split caption interval [st, en] into sub-spans tagged with is_light_paper."""
    if not light_windows:
        return [(st, en, False)]
    cuts = {st, en}
    for ls, le in light_windows:
        if st < ls < en:
            cuts.add(ls)
        if st < le < en:
            cuts.add(le)
    pts = sorted(cuts)
    out: list[tuple[float, float, bool]] = []
    for a, b in zip(pts, pts[1:]):
        if b - a < 0.02:
            continue
        mid = (a + b) * 0.5
        in_light = any(ls <= mid < le for ls, le in light_windows)
        if out and out[-1][2] == in_light and abs(out[-1][1] - a) < 1e-4:
            out[-1] = (out[-1][0], b, in_light)
        else:
            out.append((a, b, in_light))
    return out or [(st, en, False)]


def _resolve_ass_font_family() -> str:
    s4 = _s4()
    try:
        from backend.services import publish_export

        f_path = publish_export.resolve_cjk_font()
        if f_path is not None:
            return publish_export.cjk_font_family(f_path)
    except Exception as exc:  # noqa: BLE001
        s4.logger.debug("compositor CJK font lookup skipped (%s)", type(exc).__name__)
    return "PingFang SC"


def _write_viewer_first_ass(
    captions: list[CaptionCue],
    ass_path: Path,
    duration_sec: float,
    *,
    light_paper_windows: list[tuple[float, float]] | None = None,
    art_direction: ArtDirectionSpec | None = None,
) -> Path | None:
    """Write 1080x1920 Golden-Band ASS subtitles (MarginV=420, y_bottom=1500, 68px CJK / 62px EN bold)."""
    s4 = _s4()
    valid = [c for c in captions if str(c.text or "").strip() and float(c.end) > float(c.start)]
    if not valid:
        return None

    font_family = s4._resolve_ass_font_family()
    paper_ink_rgb = (16, 22, 27)  # #10161B deep obsidian print ink
    paper_halo_rgb = (250, 243, 232)
    if art_direction is not None and art_direction.is_light_surface:
        cand_ink = s4._hex_to_rgb_safe(art_direction.ink_primary_hex, paper_ink_rgb)
        if s4._srgb_rel_lum(cand_ink) < 0.06:
            paper_ink_rgb = cand_ink
        cand_bg = s4._hex_to_rgb_safe(art_direction.surface_bg_hex, paper_halo_rgb)
        if s4._srgb_rel_lum(cand_bg) > 0.45:
            paper_halo_rgb = cand_bg

    paper_primary = s4._rgb_to_ass_bgr(paper_ink_rgb, 0)
    paper_outline = s4._rgb_to_ass_bgr(paper_halo_rgb, 0)
    mv = s4.GOLDEN_CAPTION_MARGIN_V

    # PlayResX=1080, PlayResY=1920, Alignment=2 (bottom-center), MarginV=420 -> y_bottom=1500 (y ~ 1400..1505)
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: ViewerShort,{font_family},{s4.GOLDEN_CAPTION_CJK_PX},&H00FFFFFF,&H00FFFFFF,&H00151311,&HFF000000,-1,0,0,0,100,100,0.6,0,1,4.2,0.0,2,56,56,{mv},1
Style: ViewerShortEn,{font_family},{s4.GOLDEN_CAPTION_EN_PX},&H00FFFFFF,&H00FFFFFF,&H00151311,&HFF000000,-1,0,0,0,100,100,0.4,0,1,4.2,0.0,2,56,56,{mv},1
Style: ViewerPaperInk,{font_family},{s4.GOLDEN_CAPTION_CJK_PX},{paper_primary},{paper_primary},{paper_outline},&HFF000000,-1,0,0,0,100,100,0.6,0,1,5.2,0.0,2,56,56,{mv},1
Style: ViewerPaperInkEn,{font_family},{s4.GOLDEN_CAPTION_EN_PX},{paper_primary},{paper_primary},{paper_outline},&HFF000000,-1,0,0,0,100,100,0.4,0,1,5.0,0.0,2,56,56,{mv},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events: list[str] = []
    sorted_cues = sorted(valid, key=lambda c: float(c.start))
    lw = list(light_paper_windows or [])
    for i, c in enumerate(sorted_cues):
        st = max(0.0, float(c.start))
        en = min(duration_sec, float(c.end))
        # Bridge micro-gaps (< 0.22s) between consecutive spoken short lines so caption stream feels unbroken
        if i + 1 < len(sorted_cues):
            nxt_st = float(sorted_cues[i + 1].start)
            if 0.0 < (nxt_st - en) <= 0.22:
                en = nxt_st
        if en <= st + 0.02:
            continue
        safe_txt = (
            str(c.text)
            .replace("\\", "")
            .replace("{", "(")
            .replace("}", ")")
            .replace("\r\n", "\\N")
            .replace("\n", "\\N")
            .strip()
        )
        is_cjk_line = bool(s4._CJK_CAPTION_RE.search(safe_txt))
        for sub_s, sub_e, is_light_seg in s4._split_caption_span_by_light_windows(st, en, lw):
            if is_light_seg:
                style_name = "ViewerPaperInk" if is_cjk_line else "ViewerPaperInkEn"
            else:
                style_name = "ViewerShort" if is_cjk_line else "ViewerShortEn"
            events.append(
                f"Dialogue: 0,{s4._format_ass_ts(sub_s)},{s4._format_ass_ts(sub_e)},{style_name},,0,0,0,,{safe_txt}"
            )

    if not events:
        return None
    ass_path.write_text(header + "\n".join(events) + "\n", encoding="utf-8")
    return ass_path


def _render_pillow_caption_mov_fallback(
    captions: list[CaptionCue],
    duration_sec: float,
    fps: int,
    out_mov: Path,
    *,
    light_paper_windows: list[tuple[float, float]] | None = None,
    art_direction: ArtDirectionSpec | None = None,
) -> Path | None:
    """Fallback burned caption RGBA .mov positioned at Golden Band (y_bottom = 1500, 68px/62px bold)."""
    s4 = _s4()
    valid = [c for c in captions if str(c.text or "").strip() and float(c.end) > float(c.start)]
    if not valid:
        return None
    noto_path = next(
        (
            (s4.FONTS_DIR / fname).resolve()
            for fname in ("NotoSansSC-Bold.ttf", "NotoSansSC-Medium.ttf", "NotoSansSC.ttf")
            if (s4.FONTS_DIR / fname).is_file()
        ),
        None,
    )
    font_cjk = ImageFont.truetype(str(noto_path), s4.GOLDEN_CAPTION_CJK_PX) if noto_path is not None else ImageFont.load_default()
    font_en = ImageFont.truetype(str(noto_path), s4.GOLDEN_CAPTION_EN_PX) if noto_path is not None else ImageFont.load_default()
    n_frames = max(2, int(round(duration_sec * fps)))
    lw = list(light_paper_windows or [])

    paper_ink = (16, 22, 27)
    paper_halo = (250, 243, 232)
    if art_direction is not None and art_direction.is_light_surface:
        cand_bg = s4._hex_to_rgb_safe(art_direction.surface_bg_hex, paper_halo)
        if s4._srgb_rel_lum(cand_bg) > 0.45:
            paper_halo = cand_bg

    band_h = s4._GOLDEN_CAPTION_BAND_H  # Overlaid at y = _GOLDEN_CAPTION_BAND_Y (1340..1580), y_bottom = 1500 -> local y_bot = 160
    cache: dict[tuple[str, bool], bytes] = {}
    empty_buf = io.BytesIO()
    Image.new("RGBA", (s4.CANVAS_W, band_h), (0, 0, 0, 0)).save(empty_buf, format="PNG")
    cache[("", False)] = empty_buf.getvalue()
    cache[("", True)] = empty_buf.getvalue()

    proc = s4.subprocess.Popen(
        [
            s4.get_ffmpeg_path(),
            "-y",
            "-loglevel",
            "error",
            "-f",
            "image2pipe",
            "-vcodec",
            "png",
            "-r",
            str(fps),
            "-i",
            "-",
            "-c:v",
            "copy",
            str(out_mov),
        ],
        stdin=s4.subprocess.PIPE,
    )
    assert proc.stdin is not None
    try:
        for fi in range(n_frames):
            t_s = fi / float(fps)
            active_txt = ""
            for c in valid:
                if float(c.start) <= t_s < float(c.end):
                    active_txt = str(c.text).strip()
                    break
            in_light = any(ls <= t_s < le for ls, le in lw)
            ckey = (active_txt, in_light)
            if ckey not in cache:
                band = Image.new("RGBA", (s4.CANVAS_W, band_h), (0, 0, 0, 0))
                dr = ImageDraw.Draw(band)
                use_font = font_cjk if s4._CJK_CAPTION_RE.search(active_txt) else font_en
                bbox = dr.textbbox((0, 0), active_txt, font=use_font, stroke_width=4)
                tw = bbox[2] - bbox[0]
                th = bbox[3] - bbox[1]
                tx = max(48, (s4.CANVAS_W - tw) // 2)
                ty = max(18, 160 - th)
                fill_rgba = (*paper_ink, 255) if in_light else (255, 255, 255, 255)
                stroke_rgba = (*paper_halo, 252) if in_light else (17, 19, 21, 255)
                dr.text(
                    (tx, ty),
                    active_txt,
                    font=use_font,
                    fill=fill_rgba,
                    stroke_width=4,
                    stroke_fill=stroke_rgba,
                )
                b_io = io.BytesIO()
                band.save(b_io, format="PNG")
                cache[ckey] = b_io.getvalue()
            proc.stdin.write(cache[ckey])
    finally:
        proc.stdin.close()
        proc.wait(timeout=120)
    return out_mov


def _escape_ffmpeg_filter_path(path: Path) -> str:
    return (
        str(path.resolve())
        .replace("\\", r"\\")
        .replace(":", r"\:")
        .replace("'", r"\'")
        .replace("[", r"\[")
        .replace("]", r"\]")
    )
