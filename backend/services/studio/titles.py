"""Portable FFmpeg title templates; no browser/Studio runtime required."""
from backend.core.failure_codes import UserFacingError
import re
import unicodedata
from pathlib import Path
from backend.services.publish_export import _escape_filter_path
from backend.services.studio import devanagari


def text_width(text):
    def width(c):
        if unicodedata.east_asian_width(c) in ('W', 'F'): return 1
        if c.isspace(): return .35
        if c in 'MW@%': return 1
        return .75 if c.isupper() else .62
    return sum(width(c) for c in text)


def wrap_title(text, capacity):
    # Preserve Latin and Hindi word boundaries; CJK and overlong words can wrap per character.
    tokens = re.findall(rf"[a-zA-Z0-9'’]+|{devanagari.WORD}|[^a-zA-Z0-9'’]", text)
    lines, line = [], ''
    for token in tokens:
        if line and text_width(line + token) > capacity:
            lines.append(line.strip()); line = ''
        for c in devanagari.syllables(token):
            if line and text_width(line + c) > capacity:
                lines.append(line.strip()); line = ''
            line += c
    if line.strip(): lines.append(line.strip())
    return [line for line in lines if line]


def title_layout(text, style, w, h):
    text = ' '.join(text.split())
    if style == 'impact' and text.isascii(): text = text.upper()
    size = round(min(w * (.085 if style == 'impact' else .07), h * .105))
    minimum = max(12, round(min(w * .04, h * .06)))
    width = w * (.80 if style == 'impact' else .72)
    while True:
        lines = wrap_title(text, width / size)
        if len(lines) <= 3: break
        size -= 2
        if size < minimum:
            raise UserFacingError('开头文字太长，请缩短后再导出（标题最多三行）')
    return lines, size


def fit_title_layout(text, style, w, h):
    """Like title_layout, but truncates an overlong hook with an ellipsis so rendering never aborts."""
    try:
        return title_layout(text, style, w, h)
    except UserFacingError:
        cleaned = ' '.join(text.split())
        lo, hi = 1, max(1, len(cleaned) - 1)
        best = None
        while lo <= hi:
            mid = (lo + hi) // 2
            candidate = cleaned[:mid].rstrip() + '…'
            try:
                best = title_layout(candidate, style, w, h)
                lo = mid + 1
            except UserFacingError:
                hi = mid - 1
        if best is not None:
            return best
        return [cleaned[:1] + '…'], max(12, round(min(w * .04, h * .06)))


def title_font(text, fallback):
    if text.isascii():
        paths = ['/System/Library/Fonts/Supplemental/Arial Bold.ttf',
                 'C:/Windows/Fonts/arialbd.ttf',
                 '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf']
    else:
        paths = ['C:/Windows/Fonts/msyhbd.ttc',
                 '/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc',
                 '/System/Library/Fonts/STHeiti Medium.ttc']
    found = next((Path(p) for p in paths if Path(p).is_file()), fallback)
    if found is None:
        from backend.services.publish_export import resolve_cjk_font
        found = resolve_cjk_font()
    return found


PLAIN_DEFAULT_HOOK_Y = 0.05


def _interval_overlap(a0: float, a1: float, b0: float, b1: float) -> float:
    return max(0.0, min(a1, b1) - max(a0, b0))


def _estimated_plain_height_frac(hook: str, width: int = 1080, height: int = 1920) -> float:
    """Estimate vertical height fraction of a plain FFmpeg drawtext/Devanagari opening hook."""
    from backend.services.studio.render_parts.hook_safety import format_plain_hook, plain_hook_fontsize

    wrapped = format_plain_hook(hook, width, height)
    lines = wrapped.splitlines() or [hook]
    font_size = plain_hook_fontsize(width, height)
    box_pad = 12  # publish_export._build_filter uses boxborderw=12 / padding=12
    # Single-line plain hooks render at ~1.5x fontsize + box padding (~63-97px on 1080x1920).
    # Multi-line drawtext with bundled CJK font metrics uses a taller line advance (~2.4x fontsize per extra line).
    height_px = round(font_size * (1.5 + 2.4 * (len(lines) - 1))) + box_pad * 2
    return max(0.03, min(0.22, height_px / max(1.0, float(height))))


def _estimated_card_height_frac(
    draft,
    default_frac: float = 0.18,
    *,
    width: int = 1080,
    height: int = 1920,
    hook: str | None = None,
) -> float:
    """Estimate vertical height fraction of a portrait opening hook card/title."""
    text = str(hook if hook is not None else (getattr(draft, 'hook', '') or '')).strip()
    style = str(getattr(draft, 'title_style', 'card') or 'card')
    if not text:
        return default_frac
    try:
        if style == 'plain':
            return _estimated_plain_height_frac(text, width, height)
        lines, size = fit_title_layout(text, style if style in ('card', 'impact') else 'card', width, height)
        gap = round(size * 1.17)
        pad = round(width * 0.04) if style == 'card' else 0
        height_px = gap * len(lines) + pad * 2
        return max(0.10, min(0.26, height_px / max(1.0, float(height))))
    except Exception:  # noqa: BLE001
        return default_frac


def safe_portrait_hook_y(
    draft,
    scene,
    *,
    default_y: float = 0.12,
    card_height_frac: float | None = None,
    subtitle_safe_top: float = 0.75,
    width: int = 1080,
    height: int = 1920,
    hook: str | None = None,
) -> float:
    """Compute a portrait opening-hook Y ratio that avoids both the speaker's face/forehead
    and the bottom subtitle band.

    Applies uniformly to ``title_art.STYLES``, ``template_filters`` (``card``/``impact``),
    and ``plain`` drawtext when ``draft.title_y`` is still at its untouched default (``0.12``).
    For ``plain`` hooks, evaluates clearance from their actual built-in Y (``0.05``) and plain
    text bounds, keeping ``raw_y`` (``0.12``) whenever ``0.05`` is already clear or no safer
    below-face placement exists.
    Accounts for forehead/hair above YuNet's brow-to-chin ``face_band`` via ``head_top = max(0, f_top - 0.10)``.
    """
    raw_y = float(getattr(draft, 'title_y', default_y) if getattr(draft, 'title_y', None) is not None else default_y)
    if getattr(draft, 'aspect', None) != 'portrait' or abs(raw_y - default_y) >= 1e-4:
        return raw_y
    track = getattr(scene, 'crop_track', None) or []
    opening_bands = []
    clear_bottoms = []
    for pt in track:
        band = pt.get('face_band') if isinstance(pt, dict) else getattr(pt, 'face_band', None)
        clear = pt.get('clear_y') if isinstance(pt, dict) else getattr(pt, 'clear_y', None)
        start = pt.get('start', 0.0) if isinstance(pt, dict) else getattr(pt, 'start', 0.0)
        if float(start or 0.0) < 4.0:
            if band and len(band) >= 2:
                opening_bands.append((float(band[0]), float(band[1])))
            if clear and len(clear) >= 2 and float(clear[1]) < 0.99:
                clear_bottoms.append(float(clear[1]))
    if not opening_bands:
        return raw_y
    style = str(getattr(draft, 'title_style', 'card') or 'card')
    start_y = PLAIN_DEFAULT_HOOK_Y if style == 'plain' else default_y
    card_h = (
        float(card_height_frac)
        if card_height_frac is not None
        else _estimated_card_height_frac(draft, width=width, height=height, hook=hook)
    )
    sub_top = min([subtitle_safe_top, *(cb - 0.015 for cb in clear_bottoms)]) if clear_bottoms else subtitle_safe_top
    f_top = min(b[0] for b in opening_bands)
    f_bot = max(b[1] for b in opening_bands)
    head_top = max(0.0, f_top - 0.10)
    if start_y < f_bot and (start_y + card_h) > head_top:
        if head_top >= card_h + 0.06:
            return max(0.04, round(head_top - card_h - 0.02, 4))
        # Place below the face while strictly staying above the bottom subtitle safe top,
        # but only if the below-face placement reduces overlap with the face/head.
        max_below_y = max(0.48, round(sub_top - card_h - 0.015, 4))
        desired_below_y = round(f_bot + 0.03, 4)
        below_y = min(max_below_y, max(0.52, desired_below_y))
        start_face_ov = _interval_overlap(start_y, start_y + card_h, f_top, f_bot)
        below_face_ov = _interval_overlap(below_y, below_y + card_h, f_top, f_bot)
        start_head_ov = _interval_overlap(start_y, start_y + card_h, head_top, f_bot)
        below_head_ov = _interval_overlap(below_y, below_y + card_h, head_top, f_bot)
        if below_face_ov < start_face_ov - 1e-6 or (
            abs(below_face_ov - start_face_ov) <= 1e-6 and below_head_ov < start_head_ov - 1e-6
        ):
            return below_y
    return raw_y


def template_filters(hook, style, w, h, folder, fallback, last, duration, *, y_ratio: float = 0.12):
    lines, size = fit_title_layout(hook, style, w, h)
    font = title_font(hook, fallback)
    end = min(4, duration)
    enable = f"between(t,0,{end})"
    parts = []
    y = round(h * y_ratio)
    gap = round(size * 1.17)
    if style == 'card':
        pad = round(w * .04)
        height = gap * len(lines) + pad * 2
        parts.append(f"[{last}]drawbox=x=iw*0.08:y={y}:w=iw*0.84:h={height}:color=0x142231@0.9:t=fill:enable='{enable}',drawbox=x=iw*0.08:y={y}:w={max(2,round(w*.008))}:h={height}:color=0x56ecbb:t=fill:enable='{enable}'[titlecard]")
        last = 'titlecard'; y += pad
    for index, line in enumerate(lines):
        path = folder / f'title-line-{index}.txt'
        path.write_text(line, encoding='utf-8')
        output = f'title{index}'
        x = '(w-text_w)/2' if style == 'impact' else 'w*0.12'
        color = '0xffec47' if style == 'impact' else 'white'
        stroke = max(1, round(size * .055)) if style == 'impact' else 0
        shadow = max(1, round(size * .045)) if style == 'impact' else 0
        if devanagari.has_devanagari(line):
            art = path.with_suffix('.png')
            margin = devanagari.save_title([line], size, art, fill=color.replace('0x', '#'), stroke=stroke,
                                           stroke_fill='#10141c', shadow=shadow)
            x = '(W-w)/2' if style == 'impact' else f'W*0.12-{margin}'
            parts.append(f"movie=filename={_escape_filter_path(art)}[{output}art];[{last}][{output}art]overlay=x={x}:y={y+index*gap-margin}:enable='{enable}'[{output}]")
            last = output
            continue
        parts.append(f"[{last}]drawtext=fontfile={_escape_filter_path(font)}:textfile={_escape_filter_path(path)}:expansion=none:fontsize={size}:fontcolor={color}:x={x}:y={y+index*gap}:borderw={stroke}:bordercolor=0x10141c:shadowy={shadow}:shadowcolor=0x10141c:enable='{enable}'[{output}]")
        last = output
    return parts, last
