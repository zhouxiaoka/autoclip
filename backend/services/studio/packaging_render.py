"""Render template packaging (ASS) and the interview window layout for one scene.

Each scene is encoded on its own (render.py), so every overlay is expressed on the output
timeline and clipped to the scene: the scene's ASS only carries events visible inside it,
with times relative to the scene start. Colours come from the content palette (mood), not the
product UI; the default palette matches DESIGN.md's accent.
"""
from __future__ import annotations

import re
from pathlib import Path

from backend.services.studio.models import Draft, Packaging, Scene

FONT_DIR = Path(__file__).resolve().parents[2] / 'assets' / 'fonts'
# Static medium face (name ID 1). The variable file's name ID 1 is "Noto Sans SC Thin"
# and its default axis is wght 100, so libass drew every style at the thinnest weight.
# The preferred family "Noto Sans SC" still falls back on CoreText. Pillow title art
# keeps the variable file and sets its own axis.
FONT = 'Noto Sans SC Medium'
W, H = 1080, 1920
WIN_Y, WIN_H = 560, 810
WHITE, SUB, SUB_SOFT, INK, INK_SOFT = '&H00E6EAEC', '&H009BA2A6', '&H00D0D6DA', '&H00191A1A', '&H26191A1A'
# Content palettes (accent, canvas). Content follows its mood, not the product UI: azure is the
# golden default; the canvas stays a near-black tinted toward the accent.
PALETTES = {
    'azure': ('5A8BFF', '1A1A19'), 'amber': ('F2B544', '1B1712'), 'coral': ('FF6F59', '1B1514'),
    'mint': ('46D3A6', '111917'), 'lemon': ('F4DC3C', '141413'), 'rose': ('FF7FA9', '1B1418'),
    'lilac': ('B69CFF', '17151C'),
}


def _ass(rgb: str) -> str:
    return f'&H00{rgb[4:6]}{rgb[2:4]}{rgb[0:2]}'.upper()


def colours(palette: str | None) -> dict[str, str]:
    """ASS and ffmpeg colours for a palette; light accents get dark text on filled pills."""
    accent, canvas = PALETTES.get(palette or 'azure', PALETTES['azure'])
    r, g, b = (int(accent[i:i + 2], 16) for i in (0, 2, 4))
    light = 0.2126 * r + 0.7152 * g + 0.0722 * b > 150
    return {'accent': _ass(accent), 'on_accent': INK if light else WHITE, 'accent_hex': f'0x{accent}', 'bg': f'0x{canvas}'}


BG, ACCENT_HEX, ACCENT = colours(None)['bg'], colours(None)['accent_hex'], colours(None)['accent']
NAMEPLATE_SEC = 3.2


def timeline(scenes: list[Scene]) -> list[tuple[float, float, float]]:
    """(source_start, source_end, output_offset) per scene, using the renderer's frame-aligned durations."""
    from backend.services.studio.audio import scene_duration
    rows, offset = [], 0.0
    for scene in scenes:
        rows.append((scene.start, scene.end, offset))
        offset += scene_duration(scene)
    return rows


def to_output(t: float, rows) -> float | None:
    for start, end, offset in rows:
        if start <= t < end:
            return offset + t - start
    return None


def _ts(seconds: float) -> str:
    seconds = max(0.0, seconds)
    h, rest = divmod(seconds, 3600)
    m, s = divmod(rest, 60)
    return f'{int(h)}:{int(m):02d}:{s:05.2f}'


def _esc(text: str) -> str:
    return text.replace('\\', '＼').replace('{', '（').replace('}', '）').replace('\n', ' ')


def _esc_lines(text: str) -> str:
    """Escape user text but keep the layout's explicit ASS line breaks."""
    return '\\N'.join(_esc(part) for part in text.split('\\N'))


def _limit(font_size: int, usable_width: int = 920) -> float:
    """Line width budget (CJK characters) for a font size inside the frame margins."""
    return usable_width / font_size


_ASS_PROTECTED_RE = re.compile(r'(\{[^}]*\}|\\[Nnh])')
_WORD_CHAR_RE = re.compile(r'\w')
_ASCII_ALNUM_RE = re.compile(r'[A-Za-z0-9]')


def _emphasize(
    text: str,
    phrases: list[str],
    accent: str = ACCENT,
    *,
    ignore_case: bool = False,
    word_boundary: bool = False,
    ascii_edges: bool = False,
) -> str:
    """Colour phrases in ``accent`` inside an ASS-escaped caption without touching override tags or escapes."""
    escaped: list[str] = []
    seen: set[str] = set()
    for phrase in phrases:
        if not phrase:
            continue
        safe = _esc(phrase)
        if not safe:
            continue
        key = safe.lower() if ignore_case else safe
        if key not in seen:
            seen.add(key)
            escaped.append(safe)
    if not escaped:
        return text
    escaped.sort(key=lambda item: (-len(item), item))
    if word_boundary:
        edge_re, edge_class = _WORD_CHAR_RE, r'\w'
    elif ascii_edges:
        edge_re, edge_class = _ASCII_ALNUM_RE, '[A-Za-z0-9]'
    else:
        edge_re, edge_class = None, ''
    flags = re.IGNORECASE if ignore_case else 0
    parts = _ASS_PROTECTED_RE.split(text)
    spans_by_part: dict[int, list[tuple[int, int]]] = {}
    for item in escaped:
        if edge_re is not None:
            prefix = f'(?<!{edge_class})' if edge_re.match(item[0]) else ''
            suffix = f'(?!{edge_class})' if edge_re.match(item[-1]) else ''
            pattern = re.compile(f'{prefix}{re.escape(item)}{suffix}', flags)
        else:
            pattern = re.compile(re.escape(item), flags)
        for idx in range(0, len(parts), 2):
            segment = parts[idx]
            if not segment:
                continue
            occupied = spans_by_part.get(idx, ())
            pos = 0
            while (match := pattern.search(segment, pos)) is not None:
                start, end = match.span()
                if any(start < occ_end and occ_start < end for occ_start, occ_end in occupied):
                    pos = start + 1
                    continue
                spans_by_part.setdefault(idx, []).append((start, end))
                break
            else:
                continue
            break
    for idx, spans in spans_by_part.items():
        segment = parts[idx]
        spans.sort()
        out: list[str] = []
        cursor = 0
        for start, end in spans:
            if start > cursor:
                out.append(segment[cursor:start])
            out.append(f'{{\\c{accent}}}{segment[start:end]}{{\\c{WHITE}}}')
            cursor = end
        if cursor < len(segment):
            out.append(segment[cursor:])
        parts[idx] = ''.join(out)
    return ''.join(parts)


def _header(
    look: dict[str, str] | None = None,
    width: int = W,
    height: int = H,
    *,
    primary_font: str = FONT,
    secondary_font: str = FONT,
    caption_appearance=None,
) -> str:
    from backend.services.studio.caption_appearance import resolve_caption_appearance

    look = look or colours(None)
    ACCENT, ON_ACCENT = look['accent'], look['on_accent']  # noqa: N806 - keeps the style table readable
    app = resolve_caption_appearance(caption_appearance)
    cap_font = app.ass_font_override or primary_font
    cap_primary = WHITE if app.is_default else app.ass_primary
    cap_outline = '&H00000000' if app.is_default else app.ass_outline_colour
    cap_back = '&H80000000' if app.is_default else app.ass_back_colour
    cap_border = 1 if app.is_default else app.ass_border_style
    cap_outline_w_l = 12 if cap_border == 3 else 4
    cap_outline_w_p = 14 if cap_border == 3 else 5
    cap_shadow = 0 if cap_border == 3 else 1
    sz_scale = app.size_scale
    if width >= height:
        scale = height / 1080.0
        sc = lambda px: max(12, round(px * scale))
        csc = lambda px: max(12, round(px * scale * sz_scale))
        margin_x = max(48, round(width * 0.05))
        return f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Title,{primary_font},{sc(88)},{WHITE},{WHITE},{INK},{INK},1,0,0,0,100,100,3,0,1,0,0,8,{margin_x},{margin_x},0,1
Style: TitleAccent,{primary_font},{sc(88)},{ACCENT},{ACCENT},{INK},{INK},1,0,0,0,100,100,3,0,1,0,0,8,{margin_x},{margin_x},0,1
Style: Caption,{cap_font},{csc(54)},{cap_primary},{cap_primary},{cap_outline},{cap_back},1,0,0,0,100,100,1,0,{cap_border},{cap_outline_w_l},{cap_shadow},2,{margin_x},{margin_x},0,1
Style: Original,{secondary_font},{csc(32)},{SUB},{SUB},{INK},{INK},0,0,0,0,100,100,0,0,1,0,0,8,{margin_x},{margin_x},0,1
Style: Secondary,{secondary_font},{csc(40)},{SUB_SOFT},{SUB_SOFT},&H00000000,&H80000000,0,0,0,0,100,100,0,0,1,3,1,8,{margin_x},{margin_x},0,1
Style: Words,{cap_font},{csc(64)},{cap_primary},{cap_primary},{cap_outline},{cap_back},1,0,0,0,100,100,0,0,{cap_border},{max(5, cap_outline_w_l)},{cap_shadow},2,{margin_x},{margin_x},0,1
Style: Hook,{primary_font},{sc(56)},{WHITE},{WHITE},{INK},{INK},1,0,0,0,100,100,0,0,3,18,0,8,{margin_x},{margin_x},0,1
Style: Tag,{primary_font},{sc(44)},{ACCENT},{ACCENT},&H00000000,&H80000000,1,1,0,0,100,100,2,0,1,4,2,5,{margin_x},{margin_x},0,1
Style: PlateName,{primary_font},{sc(40)},{WHITE},{WHITE},{INK_SOFT},{INK_SOFT},1,0,0,0,100,100,0,0,3,12,0,7,0,0,0,1
Style: PlateRole,{primary_font},{sc(28)},{SUB},{SUB},{INK_SOFT},{INK_SOFT},0,0,0,0,100,100,0,0,3,10,0,7,0,0,0,1
Style: PlateBar,{primary_font},10,{ACCENT},{ACCENT},{ACCENT},{ACCENT},0,0,0,0,100,100,0,0,1,0,0,7,0,0,0,1
Style: CaptionBox,{cap_font},{csc(50)},{cap_primary},{cap_primary},{INK_SOFT},{INK_SOFT},1,0,0,0,100,100,1,0,3,12,0,2,{margin_x},{margin_x},0,1
Style: TagPill,{primary_font},{sc(40)},{ON_ACCENT},{ON_ACCENT},{ACCENT},{ACCENT},1,0,0,0,100,100,2,0,3,12,0,5,{margin_x},{margin_x},0,1
Style: Cine,{cap_font},{csc(56)},{cap_primary},{cap_primary},{cap_outline},&H00000000,1,0,0,0,100,100,2,0,{cap_border},{cap_outline_w_l if cap_border == 3 else 0},0,2,{margin_x},{margin_x},0,1
Style: CineGlow,{cap_font},{csc(56)},{ACCENT},{ACCENT},{ACCENT},&H00000000,1,0,0,0,100,100,2,0,1,3,0,2,{margin_x},{margin_x},0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    psc = lambda px: max(12, round(px * sz_scale))
    return f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Title,{primary_font},112,{WHITE},{WHITE},{INK},{INK},1,0,0,0,100,100,3,0,1,0,0,8,40,40,0,1
Style: TitleAccent,{primary_font},112,{ACCENT},{ACCENT},{INK},{INK},1,0,0,0,100,100,3,0,1,0,0,8,40,40,0,1
Style: Caption,{cap_font},{psc(62)},{cap_primary},{cap_primary},{cap_outline},{cap_back},1,0,0,0,100,100,1,0,{cap_border},{cap_outline_w_p},{cap_shadow},2,48,48,0,1
Style: Original,{secondary_font},{psc(36)},{SUB},{SUB},{INK},{INK},0,0,0,0,100,100,0,0,1,0,0,8,64,64,0,1
Style: Secondary,{secondary_font},{psc(46)},{SUB_SOFT},{SUB_SOFT},&H00000000,&H80000000,0,0,0,0,100,100,0,0,1,3,1,8,56,56,0,1
Style: Words,{cap_font},{psc(82)},{cap_primary},{cap_primary},{cap_outline},{cap_back},1,0,0,0,100,100,0,0,{cap_border},{max(6, cap_outline_w_p)},{cap_shadow},2,60,60,0,1
Style: Hook,{primary_font},66,{WHITE},{WHITE},{INK},{INK},1,0,0,0,100,100,0,0,3,22,0,8,60,60,0,1
Style: Tag,{primary_font},60,{ACCENT},{ACCENT},&H00000000,&H80000000,1,1,0,0,100,100,2,0,1,5,2,5,40,40,0,1
Style: PlateName,{primary_font},46,{WHITE},{WHITE},{INK_SOFT},{INK_SOFT},1,0,0,0,100,100,0,0,3,14,0,7,0,0,0,1
Style: PlateRole,{primary_font},32,{SUB},{SUB},{INK_SOFT},{INK_SOFT},0,0,0,0,100,100,0,0,3,12,0,7,0,0,0,1
Style: PlateBar,{primary_font},10,{ACCENT},{ACCENT},{ACCENT},{ACCENT},0,0,0,0,100,100,0,0,1,0,0,7,0,0,0,1
Style: CaptionBox,{cap_font},{psc(58)},{cap_primary},{cap_primary},{INK_SOFT},{INK_SOFT},1,0,0,0,100,100,1,0,3,14,0,2,48,48,0,1
Style: TagPill,{primary_font},48,{ON_ACCENT},{ON_ACCENT},{ACCENT},{ACCENT},1,0,0,0,100,100,2,0,3,14,0,5,40,40,0,1
Style: Cine,{cap_font},{psc(64)},{cap_primary},{cap_primary},{cap_outline},&H00000000,1,0,0,0,100,100,2,0,{cap_border},{cap_outline_w_p if cap_border == 3 else 0},0,2,60,60,0,1
Style: CineGlow,{cap_font},{psc(64)},{ACCENT},{ACCENT},{ACCENT},&H00000000,1,0,0,0,100,100,2,0,1,3,0,2,60,60,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


class _Scene:
    """Collect events for one scene window [offset, offset + length) on the output timeline."""

    def __init__(self, offset: float, length: float):
        self.offset, self.length, self.lines = offset, length, []

    def add(self, layer: int, start: float, end: float, style: str, text: str, *, carry: bool = True) -> None:
        # Animated one-shots (nameplates, tags) must not restart in the next scene: keep them in
        # the scene where they begin. Pinned or continuous layers (title, captions) carry over.
        if not carry and not (self.offset <= start < self.offset + self.length):
            return
        s, e = max(start, self.offset), min(end, self.offset + self.length)
        if e - s < 0.04:
            return
        self.lines.append(f'Dialogue: {layer},{_ts(s - self.offset)},{_ts(e - self.offset)},{style},,0,0,0,,{text}')


def _norm_token(text: str) -> str:
    return ''.join(re.findall(r'[^\W_]+', text or '')).casefold()


def _cue_word_timing(cue_text: str, start: float, end: float, word_timing) -> list[dict] | None:
    """Return ASR word timings aligned to ``cue_text`` within ``[start, end]``, or None if unavailable/mismatched."""
    if not word_timing:
        return None
    segments = word_timing.get('segments') if isinstance(word_timing, dict) else word_timing
    if not isinstance(segments, list) or not segments:
        return None
    raw_words: list[dict] = []
    for seg in segments:
        if not isinstance(seg, dict):
            continue
        if isinstance(seg.get('words'), list):
            seg_start = float(seg.get('start', 0.0))
            seg_end = float(seg.get('end', 0.0))
            if seg_end <= start - 0.05 or seg_start >= end + 0.05:
                continue
            for item in seg['words']:
                if not isinstance(item, dict) or not str(item.get('text') or '').strip():
                    continue
                w0, w1 = float(item.get('start', 0.0)), float(item.get('end', 0.0))
                if w1 > start - 0.05 and w0 < end + 0.05:
                    raw_words.append(item)
        elif str(seg.get('text') or '').strip() and 'start' in seg and 'end' in seg:
            w0, w1 = float(seg['start']), float(seg['end'])
            if w1 > start - 0.05 and w0 < end + 0.05:
                raw_words.append(seg)
    if not raw_words:
        return None

    cue_tokens = cue_text.split()
    if not cue_tokens:
        return None
    cue_norms = [_norm_token(tok) for tok in cue_tokens]

    def _merge_subwords(items: list[dict]) -> list[dict]:
        merged: list[dict] = []
        for item in items:
            raw = str(item.get('text') or '')
            if not raw.strip():
                continue
            w0, w1 = float(item['start']), float(item['end'])
            if merged and not raw[0].isspace():
                merged[-1] = {
                    'text': merged[-1]['text'] + raw,
                    'start': merged[-1]['start'],
                    'end': max(merged[-1]['end'], w1),
                }
            else:
                merged.append({'text': raw.strip(), 'start': w0, 'end': w1})
        return merged

    def _find_match(candidates: list[dict]) -> list[dict] | None:
        n = len(cue_norms)
        if len(candidates) < n:
            return None
        cand_norms = [_norm_token(str(item.get('text') or '')) for item in candidates]
        for idx in range(len(candidates) - n + 1):
            if cand_norms[idx:idx + n] == cue_norms:
                matched = []
                last = start
                for tok, item in zip(cue_tokens, candidates[idx:idx + n]):
                    w0 = min(max(float(item['start']), last), end)
                    w1 = min(max(float(item['end']), w0), end)
                    if w1 <= w0:
                        w1 = min(w0 + 0.01, end)
                    if w1 <= w0:
                        return None
                    matched.append({'text': tok, 'start': w0, 'end': w1})
                    last = w1
                return matched
        return None

    return _find_match(raw_words) or _find_match(_merge_subwords(raw_words))


def _words(cue_text: str, start: float, end: float, timed: list[dict] | None):
    """(start, end, word) on the cue's own clock; ASR word times when present, else by length."""
    if timed:
        return [(w['start'], w['end'], w['text'].strip()) for w in timed if w.get('text', '').strip()]
    tokens = cue_text.split()
    weights = [len(t) + 1 for t in tokens]
    total, cursor, out = sum(weights) or 1, start, []
    for token, weight in zip(tokens, weights):
        span = (end - start) * weight / total
        out.append((cursor, cursor + span, token))
        cursor += span
    return out


def _chunks(words, max_words=3, max_chars=18):
    chunks, current = [], []
    for word in words:
        chars = sum(len(w[2]) + 1 for w in current) + len(word[2])
        if current and (len(current) >= max_words or chars > max_chars or current[-1][2][-1:] in '.?!,;:'):
            chunks.append(current)
            current = []
        current.append(word)
    return chunks + ([current] if current else [])


def _nameplate(scene: _Scene, at: float, name: str, role: str, y: int, *, scale: float = 1.0) -> None:
    end = at + NAMEPLATE_SEC
    if scale == 1.0:
        off_x, bar_x, text_x, top_off, role_off, bar_w, bar_h = -640, 56, 72, 14, 66, 8, (118 if role else 70)
    else:
        off_x = -max(1, round(640 * scale))
        bar_x = max(1, round(56 * scale))
        text_x = max(bar_x + 2, round(72 * scale))
        top_off = round(14 * scale)
        role_off = max(1, round(66 * scale))
        bar_w = max(1, round(8 * scale))
        bar_h = max(1, round((118 if role else 70) * scale))
    slide = lambda row, delay: f'{{\\an7\\move({off_x},{row},{text_x},{row},{delay},{delay + 300})\\fad(0,260)}}'
    scene.add(5, at, end, 'PlateBar', f'{{\\an7\\move({off_x},{y - top_off},{bar_x},{y - top_off},0,300)\\fad(0,260)\\p1}}m 0 0 l {bar_w} 0 {bar_w} {bar_h} 0 {bar_h}{{\\p0}}', carry=False)
    scene.add(5, at, end, 'PlateName', slide(y, 0) + _esc(name), carry=False)
    if role:
        scene.add(5, at, end, 'PlateRole', slide(y + role_off, 80) + _esc(role), carry=False)


def scene_ass(packaging: Packaging, scenes: list[Scene], index: int, word_timing: dict | list[dict] | None = None, *, titles_only: bool = False, layout: str | None = None, width: int = W, height: int = H, strip_caption_punctuation: bool = False, subtitle_mode: str | None = None, caption_appearance=None) -> str:
    """ASS document for scene `index`; times are relative to that scene's start.

    Every caption screen is at most two lines (see caption_layout). Styles only change looks and
    motion, never the layout contract: captions at the window edge, nameplate lower-left.
    The cover owns the title. Interview used to pin ``title_lines`` for the whole clip; podcast,
    cinematic and classic styles used a 2.8s opening card. Neither is burned.
    `titles_only` is that empty title layer with the caption rows left out.
    """
    from backend.services.studio.bilingual_srt import cue_secondary_text, format_rtl_line, preferred_font_for
    from backend.services.studio.caption_appearance import resolve_caption_appearance
    from backend.services.studio.caption_layout import display_text, strip_speaker_prefix, timed_screens, width as text_width
    from backend.services.studio.caption_text import strip_timed_ending, without_ending_punctuation
    rows = timeline(scenes)
    offset = rows[index][2]
    length = rows[index][1] - rows[index][0]
    out = _Scene(offset, length)
    source_scene = scenes[index]
    non_portrait = width >= height
    play_h = height if non_portrait else H
    cx = width // 2 if non_portrait else 540
    usable_w = max(200, width - 2 * max(48, round(width * 0.05))) if non_portrait else 920
    scale = height / 1080.0 if non_portrait else 1.0
    app = resolve_caption_appearance(caption_appearance)
    sz_scale = app.size_scale
    pos_delta_y = round(play_h * app.position_offset_frac)
    def _shift_y(base_y: int) -> int:
        if pos_delta_y == 0:
            return base_y
        return max(int(play_h * 0.12), min(int(play_h * 0.94), base_y + pos_delta_y))
    primary_font = preferred_font_for(packaging.audience_language, FONT)
    secondary_font = preferred_font_for(packaging.source_language, FONT)
    bilingual_active = subtitle_mode == 'bilingual'
    single_forced = subtitle_mode == 'single'
    def add_caption(layer, start, end, style, text):
        # Caption pages/words keep the cue's source clock. Edits and reordered scenes select
        # only their overlapping text instead of replaying it or dropping a boundary cue.
        start, end = max(start, source_scene.start), min(end, source_scene.end)
        if end > start:
            out.add(layer, offset + start - source_scene.start, offset + end - source_scene.start, style, text)
    interview = packaging.template == 'interview_zh'
    style = packaging.style or ('classic' if interview else 'pop')
    look = colours(packaging.palette)
    accent = look['accent']
    tag_texts = [t.text for t in packaging.tags] if packaging.tags_enabled else []

    if titles_only:
        return _header(look, width=width, height=height, primary_font=primary_font, secondary_font=secondary_font, caption_appearance=caption_appearance) + '\n'.join(out.lines) + '\n'

    active_cues = sorted(
        (c for c in (packaging.cues if packaging.captions_enabled else []) if c.end > source_scene.start and c.start < source_scene.end),
        key=lambda c: (c.start, c.end),
    )
    prev_end: float | None = None
    for cue_idx, cue in enumerate(active_cues):
        start = max(cue.start, prev_end) if prev_end is not None else cue.start
        end = cue.end
        if cue_idx + 1 < len(active_cues):
            next_start = active_cues[cue_idx + 1].start
            if next_start > start and end > next_start:
                end = next_start
        if end <= start:
            continue
        prev_end = end
        spoken = display_text(cue.text)
        raw_secondary = display_text(cue_secondary_text(cue))
        same_language_source = packaging.source_cue_line_limit and packaging.source_language == packaging.audience_language
        if single_forced or raw_secondary == spoken or (packaging.burned_captions and interview) or (same_language_source and not bilingual_active):
            original_line = ''
        else:
            original_line = raw_secondary
        if interview and packaging.audience_language == 'zh' and not packaging.speaker_prefix:
            spoken = strip_speaker_prefix(spoken, cue.speaker)
        if not spoken and not original_line:
            continue
        spoken_fmt = format_rtl_line(spoken, packaging.audience_language)
        orig_fmt = format_rtl_line(original_line, packaging.source_language) if original_line else ''
        if interview:
            caption_style = 'CaptionBox' if style == 'boxed' else 'Caption'
            secondary_style = 'Secondary' if bilingual_active else 'Original'
            if non_portrait:
                size = max(12, round((50 if style == 'boxed' else 54) * scale * sz_scale))
                orig_size = max(12, round(size * 0.75)) if bilingual_active else max(12, round(32 * scale * sz_scale))
                anchor = '\\an2'
                y = _shift_y(round(height * (0.86 if orig_fmt else 0.91)))
                orig_y = _shift_y(round(height * 0.88))
            else:
                size = max(12, round((58 if style == 'boxed' else 62) * sz_scale))
                orig_size = max(12, round(size * 0.75)) if bilingual_active else max(12, round(36 * sz_scale))
                full_bleed = layout == 'crop'
                # Burned captions sit at the bottom of the picture: put ours under the window instead.
                # On full-bleed 9:16 crop clips, keep captions inside the portrait safe area (y <= 1560).
                if full_bleed:
                    anchor, y = ('\\an2', _shift_y(1420))
                    orig_y = _shift_y(1440)
                else:
                    anchor, y = ('\\an8', _shift_y(WIN_Y + WIN_H + 30)) if packaging.burned_captions else ('\\an2', _shift_y(WIN_Y + WIN_H - 22))
                    orig_y = _shift_y(WIN_Y + WIN_H + 34)
            for s, e, text, original in timed_screens(spoken_fmt, start, end, _limit(size, usable_w), orig_fmt, _limit(orig_size, usable_w)):
                if strip_caption_punctuation:
                    text = without_ending_punctuation(text)
                    original = without_ending_punctuation(original)
                body = _esc_lines(text)
                if style == 'spotlight':
                    body = _emphasize(body, tag_texts, accent)
                    motion = f'\\move({cx},{y + 24},{cx},{y},0,180)\\fad(120,60)'
                else:
                    motion = f'\\pos({cx},{y})\\fad(60,60)' if style == 'classic' else f'\\pos({cx},{y})\\fad(90,90)'
                add_caption(2, s, e, caption_style, f'{{{anchor}{motion}}}{body}')
                if original:
                    fs_override = f'\\fs{orig_size}' if bilingual_active else ''
                    add_caption(1, s, e, secondary_style, f'{{\\an8{fs_override}\\pos({cx},{orig_y})\\fad(60,60)}}{_esc_lines(original)}')
            continue
        highlights = {h.text.lower() for h in packaging.highlights if cue.start <= h.at < cue.end}
        non_karaoke_langs = ('zh', 'zh-Hant', 'ja', 'ko', 'fa', 'ar', 'hi', 'th')
        if style == 'boxed' or packaging.audience_language in non_karaoke_langs:
            if non_portrait:
                caption_style, base_size = {'boxed': ('CaptionBox', 50), 'cinematic': ('Cine', 56)}.get(style, ('Words', 64))
                size = max(12, round(base_size * scale * sz_scale))
                y = _shift_y(round(height * (0.86 if (bilingual_active and orig_fmt) else 0.89)))
                orig_y = _shift_y(round(height * 0.88))
            else:
                caption_style, base_p_size = {'boxed': ('CaptionBox', 58), 'cinematic': ('Cine', 64)}.get(style, ('Words', 82))
                size = max(12, round(base_p_size * sz_scale))
                y = _shift_y(1420)
                orig_y = _shift_y(1442)
            orig_size = max(12, round(size * 0.75))
            bilingual_sec = orig_fmt if bilingual_active else ''
            for s, e, text, original in timed_screens(spoken_fmt, start, end, _limit(size, usable_w) / 0.95, bilingual_sec, _limit(orig_size, usable_w)):
                body = _esc_lines(without_ending_punctuation(text) if strip_caption_punctuation else text)
                if highlights:
                    if packaging.audience_language in non_karaoke_langs:
                        body = _emphasize(body, list(highlights), accent, ignore_case=True, ascii_edges=True)
                    else:
                        body = _emphasize(body, list(highlights), accent, ignore_case=True, word_boundary=True)
                add_caption(2, s, e, caption_style, f'{{\\an2\\pos({cx},{y})\\fad(90,90)}}{body}')
                if original:
                    if strip_caption_punctuation:
                        original = without_ending_punctuation(original)
                    add_caption(1, s, e, 'Secondary', f'{{\\an8\\fs{orig_size}\\pos({cx},{orig_y})\\fad(60,60)}}{_esc_lines(original)}')
            continue
        timed = _cue_word_timing(spoken, start, end, word_timing)
        words = _words(spoken, start, end, timed)
        if style == 'cinematic':
            # One calm line of 2–5 words at a time; single-word flashes read as jittery.
            phrases = _chunks(words, max_words=5, max_chars=26)
            cine_cap = max(12, round(56 * scale * sz_scale)) if non_portrait else max(12, round(64 * sz_scale))
            cine_y = _shift_y(round(height * 0.86) if non_portrait else 1320)
            for n, phrase in enumerate(phrases):
                p0 = phrase[0][0]
                next_p0 = phrases[n + 1][0][0] if n + 1 < len(phrases) else end
                p1 = min(next_p0, max(phrase[-1][1], p0 + .4)) if next_p0 > p0 else phrase[-1][1]
                if p1 <= p0:
                    continue
                text = ' '.join(token for _, _, token in phrase)
                text = _esc(without_ending_punctuation(text) if strip_caption_punctuation else text)
                size = min(cine_cap, int(usable_w / max(text_width(text), 1)))
                add_caption(1, p0, p1, 'CineGlow', f'{{\\an2\\fs{size}\\pos({cx},{cine_y})\\blur8\\alpha&H70&\\fad(160,120)}}{text}')
                add_caption(2, p0, p1, 'Cine', f'{{\\an2\\fs{size}\\pos({cx},{cine_y})\\fad(160,120)}}{text}')
            if bilingual_active and orig_fmt:
                orig_size = max(12, round(cine_cap * 0.75))
                orig_y = _shift_y(round(height * 0.88) if non_portrait else 1344)
                for s, e, _, original in timed_screens(spoken_fmt, start, end, _limit(cine_cap, usable_w), orig_fmt, _limit(orig_size, usable_w)):
                    if original:
                        if strip_caption_punctuation:
                            original = without_ending_punctuation(original)
                        add_caption(1, s, e, 'Secondary', f'{{\\an8\\fs{orig_size}\\pos({cx},{orig_y})\\fad(60,60)}}{_esc_lines(original)}')
            continue
        words_cap = max(12, round(64 * scale * sz_scale)) if non_portrait else max(12, round(82 * sz_scale))
        words_y = _shift_y(round(height * (0.86 if (bilingual_active and orig_fmt) else 0.89)) if non_portrait else 1400)
        chunks = _chunks(words)
        for chunk_idx, chunk in enumerate(chunks):
            next_chunk_start = chunks[chunk_idx + 1][0][0] if chunk_idx + 1 < len(chunks) else end
            chunk_end = min(chunk[-1][1] + .05, next_chunk_start, end)
            size = min(words_cap, int(usable_w / max(text_width(' '.join(word[2] for word in chunk)), 1)))
            display_chunk = [(token, t0, t1) for t0, t1, token in chunk]
            if strip_caption_punctuation:
                display_chunk = strip_timed_ending(display_chunk)
            for j, (w0, _, _) in enumerate(chunk):
                parts = []
                for k, (token, _, _) in enumerate(display_chunk):
                    if not token:
                        continue
                    active = k == j or token.strip('.,?!;:').lower() in highlights
                    parts.append(f'{{\\c{accent}}}{_esc(token)}{{\\c{WHITE}}}' if active else _esc(token))
                stop = min(chunk[j + 1][0], chunk_end) if j + 1 < len(chunk) else chunk_end
                if stop <= w0:
                    continue
                pop = '{\\fscx86\\fscy86\\t(0,110,\\fscx100\\fscy100)}' if j == 0 else ''
                add_caption(2, w0, stop, 'Words', f'{{\\an2\\fs{size}\\pos({cx},{words_y})}}{pop}' + ' '.join(parts))
        if bilingual_active and orig_fmt:
            orig_size = max(12, round(words_cap * 0.75))
            orig_y = _shift_y(round(height * 0.88) if non_portrait else 1424)
            for s, e, _, original in timed_screens(spoken_fmt, start, end, _limit(words_cap, usable_w), orig_fmt, _limit(orig_size, usable_w)):
                if original:
                    if strip_caption_punctuation:
                        original = without_ending_punctuation(original)
                    add_caption(1, s, e, 'Secondary', f'{{\\an8\\fs{orig_size}\\pos({cx},{orig_y})\\fad(60,60)}}{_esc_lines(original)}')

    # Both preserved source captions and our two-line captions use the lower
    # picture. Keep decorations below the caption/original lanes in every
    # interview window; on full-bleed 9:16 crop clips, keep nameplate/tags inside
    # the safe zone above the bottom platform UI dead-zone.
    full_bleed_interview = interview and layout == 'crop'
    # Keep nameplate and accent TagPill well above the 2-line CaptionBox (bottom-aligned at y=1420,
    # reaching up to ~y=1265 on portrait 1080x1920) so opening badges never collide with subtitles.
    if non_portrait:
        plate_y = round(height * 0.68)
    else:
        plate_y = 1040 if (not interview or full_bleed_interview) else WIN_Y + WIN_H + 370
    for speaker in packaging.speakers:
        at = to_output(speaker.at, rows)
        if at is not None:
            _nameplate(out, at, speaker.name, speaker.role, plate_y, scale=scale if non_portrait else 1.0)

    if interview and packaging.tags_enabled and style != 'spotlight':
        if non_portrait:
            tag_y = round(height * 0.16)
        else:
            tag_y = 1150 if full_bleed_interview else WIN_Y + WIN_H + 260
        for tag in packaging.tags:
            at = to_output(tag.at, rows)
            if at is None:
                continue
            if style == 'boxed':
                out.add(4, at, at + 1.8, 'TagPill', f'{{\\an5\\pos({cx},{tag_y})\\fscx80\\fscy80\\t(0,160,\\fscx100\\fscy100)\\fad(120,200)}}{_esc(tag.text)}', carry=False)
                continue
            motion = '\\fscx50\\fscy50\\t(0,140,\\fscx112\\fscy112)\\t(140,260,\\fscx100\\fscy100)\\fad(0,240)'
            out.add(4, at, at + 1.8, 'Tag', f'{{\\an5\\pos({cx},{tag_y}){motion}}}{_esc(tag.text)}', carry=False)
    return _header(look, width=width, height=height, primary_font=primary_font, secondary_font=secondary_font, caption_appearance=caption_appearance) + '\n'.join(out.lines) + '\n'


STREET_WINDOW = (1080, 1920)
PORTRAIT_FRAME = (1080, 1920)


def _recast_crop(crop_x: float, source_w: int, source_h: int) -> float:
    """Same speaker centre, expressed for STREET_WINDOW (full 9:16 since #751)."""
    from backend.services.studio.framing import crop_x_for_center, window_fraction
    if source_w < 2 or source_h < 2:
        return crop_x
    old = window_fraction(source_w, source_h, *PORTRAIT_FRAME)
    new = window_fraction(source_w, source_h, *STREET_WINDOW)
    center = 0.5 if old >= 1 else old / 2 + crop_x * (1 - old)
    return crop_x_for_center(center, new)


def street_punches(draft: Draft, index: int, zoom=None) -> tuple[float, list[tuple[float, float]]]:
    """(scale, scene-local spans) where the street window is punched in.

    The preview's jump-cut feel: every new sentence flips between the two ``base.zoom.step``
    framings (1.00 and 1.22), so about half of the sentence starts punch in, hard, on the
    frame the sentence starts. ``base.zoom.intro`` holds the punched framing over the
    first second. Spans are seconds from the start of scene ``index``.
    """
    from backend.services.studio.audio import scene_duration
    if zoom is None:
        try:
            from backend.services.studio.templates.registry import get
            zoom = get('street').base.zoom
        except Exception:
            return 1.0, []
    steps = [float(item) for item in (getattr(zoom, 'step', None) or [])]
    if getattr(zoom, 'mode', '') != 'step' or len(steps) < 2 or max(steps) <= min(steps):
        return 1.0, []
    scale = max(steps) / min(steps)
    if not draft.scenes or not 0 <= index < len(draft.scenes):
        return scale, []
    rows = timeline(draft.scenes)
    starts = []
    cues = (draft.packaging.cues if draft.packaging else []) or []
    for cue in cues:
        at = to_output(float(cue.start), rows)
        if at is not None:
            starts.append(round(at, 3))
    starts = sorted(set(starts))
    intro = getattr(zoom, 'intro', None)
    intro_end = float(intro.dur) if intro is not None else 0.0
    offset, length = rows[index][2], scene_duration(draft.scenes[index])
    points = sorted({0.0, length, *[s - offset for s in starts if 0 < s - offset < length],
                     *([intro_end - offset] if 0 < intro_end - offset < length else [])})
    spans = []
    for lo, hi in zip(points, points[1:]):
        mid = offset + (lo + hi) / 2
        punched = mid < intro_end or sum(1 for s in starts if s <= mid) % 2 == 1
        if not punched or hi - lo < 1e-3:
            continue
        if spans and abs(spans[-1][1] - lo) < 1e-6:
            spans[-1] = (spans[-1][0], hi)
        else:
            spans.append((lo, hi))
    return scale, [(round(lo, 3), round(hi, 3)) for lo, hi in spans]


def _punch_chain(scale: float, spans: list[tuple[float, float]], face_y: float, width: int, height: int) -> str:
    """``[win]`` -> ``[punched]``: the same window cropped ``scale`` times tighter, around the face line."""
    enable = '+'.join(f'between(t,{lo:.3f},{max(lo, hi - 0.001):.3f})' for lo, hi in spans)
    return (f"[win]split=2[wa][wb];"
            f"[wb]crop=w='2*trunc(iw/{scale:.4f}/2)':h='2*trunc(ih/{scale:.4f}/2)':x='(iw-ow)/2':y='(ih-oh)*{face_y:.3f}',"
            f"scale={width}:{height}:flags=bicubic,setsar=1[wz];"
            f"[wa][wz]overlay=0:0:enable='{enable}'[punched]")


def street_picture(draft: Draft, scene: Scene, source_w: int, source_h: int, index: int | None = None) -> tuple[str, str]:
    """Cover-crop the tracked speaker across the full 1080×1920 frame without black lower padding.

    Issue #751: padding the bottom third with solid black made Douyin/vertical clips look broken.
    The street overlay now uses a translucent bottom gradient scrim for caption contrast while
    preserving full-bleed 9:16 footage and the template's 1.00 <-> 1.22 step punch-ins.
    """
    fallback = scene.crop_x if scene.crop_x is not None else draft.crop_x
    points = []
    for point in scene.crop_track or []:
        points.append(point.model_copy(update={'crop_x': _recast_crop(point.crop_x, source_w, source_h)}))
    recast = scene.model_copy(update={
        'crop_x': _recast_crop(fallback if fallback is not None else 0.5, source_w, source_h),
        'crop_track': points or None,
    })
    graph, label = picture_only(draft, recast, *STREET_WINDOW)
    if graph.endswith('[base]'):
        if index is not None:
            scale, spans = street_punches(draft, index)
            if spans:
                face_y = 0.40
                try:
                    from backend.services.studio.templates.registry import get
                    face_y = float(get('street').base.face_y)
                except Exception:
                    pass
                graph = graph[:-6] + '[win];' + _punch_chain(scale, spans, face_y, *STREET_WINDOW)
                return graph + ';[punched]setsar=1[base]', 'base'
        graph = graph[:-6] + '[win];[win]setsar=1[base]'
        return graph, 'base'
    return graph, label


def picture_only(
    draft: Draft,
    scene: Scene,
    w: int,
    h: int,
    *,
    src_w: int | None = None,
    src_h: int | None = None,
) -> tuple[str, str]:
    """The base picture without ASS. The HTML overlay is a later input."""
    from backend.services.publish_export import _layout_filters
    from backend.services.studio.framing import layout_filter, on_cut_frames
    if draft.layout == 'crop':
        # The template outputs change crop on the cut frame itself; classic keeps its exact graph.
        chain = layout_filter(on_cut_frames(scene), draft.crop_x, w, h)
    else:
        eff_layout = draft.layout if draft.layout in ('blur', 'fit') else 'fit'
        zoom_info = {'zoom': 1.0, 'center_x': 0.5}
        if h > w and not getattr(draft, 'preserve_full_frame', False):
            from backend.services.studio.framing_parts.shot_solver import compute_safe_duo_wide_zoom
            zoom_info = compute_safe_duo_wide_zoom(
                scene, layout=eff_layout, w=w, h=h, src_w=src_w, src_h=src_h,
            )
        chain = ';'.join(
            _layout_filters(
                eff_layout,
                w,
                h,
                zoom=float(zoom_info.get('zoom', 1.0)),
                center_x=float(zoom_info.get('center_x', 0.5)),
            )
        )
    if chain.endswith('[base]'):
        # Scale/pad can retain a fractional SAR after rounding to even pixels.
        # The HTML overlay and output canvas both use square pixel coordinates.
        prefix = chain[:-6]
        sar_suffix = '' if prefix.endswith(',setsar=1') else ',setsar=1'
        chain = prefix + f'{sar_suffix},setpts=PTS-STARTPTS[base]'
    return chain, 'base'


def scene_video_graph(draft: Draft, scene: Scene, index: int, ass_path: Path, w: int, h: int) -> tuple[str, str]:
    """(filter graph, output label) drawing the template layout plus the ASS overlay for one scene.

    `window` = warm near-black canvas with a 4:3 window that follows the speaker (whole frame
    when there is no track) and a thin progress line; other layouts reuse the existing chains.
    """
    from backend.services.publish_export import _escape_filter_path, _layout_filters
    from backend.services.studio.audio import scene_duration
    from backend.services.studio.framing import crop_expression, fit_spans, layout_filter
    rows = timeline(draft.scenes)
    total = rows[-1][2] + scene_duration(draft.scenes[-1])
    offset, length = rows[index][2], scene_duration(scene)
    ass = f"ass={_escape_filter_path(ass_path)}:fontsdir={_escape_filter_path(FONT_DIR)}"
    look = colours(draft.packaging.palette if draft.packaging else None)
    BG, ACCENT_HEX = look['bg'], look['accent_hex']  # noqa: N806
    if draft.layout == 'window' and h > w:
        fitted = (f"scale={W}:{WIN_H}:force_original_aspect_ratio=decrease,"
                  f"pad={W}:{WIN_H}:(ow-iw)/2:(oh-ih)/2:color={BG},setsar=1")
        if scene.crop_track or scene.crop_x is not None:
            x = crop_expression(scene, draft.crop_x)
            cropped = (f"crop=w='min(iw,ih*4/3)':h='min(ih,iw*3/4)':x='(iw-ow)*({x})':y='(ih-oh)/2',"
                       f"scale={W}:{WIN_H},setsar=1")
            spans = fit_spans(scene)
            if spans:
                # Follow the shot mode as well as its speaker centre: quote cards
                # and slides need their edges, while talking shots stay cropped.
                enable = '+'.join(f'gte(t,{start})*lt(t,{end})' for start, end in spans)
                window = (f"[0:v]split=2[crop][fit];[crop]{cropped}[cropped];"
                          f"[fit]{fitted}[fitted];"
                          f"[cropped][fitted]overlay=0:0:enable='{enable}':shortest=1[win]")
            else:
                window = f"[0:v]{cropped}[win]"
        else:
            window = f"[0:v]{fitted}[win]"
        graph = (f"{window};color=c={BG}:s={W}x{H}:r=30:d={length:.3f}[bg];[bg][win]overlay=0:{WIN_Y}:shortest=1[canvas];"
                 f"color=c={ACCENT_HEX}:s={W}x6:r=30:d={length:.3f}[bar];"
                 f"[canvas][bar]overlay=x='-w+w*(t+{offset:.3f})/{total:.3f}':y={WIN_Y + WIN_H}:shortest=1[framed];"
                 f"[framed]{ass}[packaged]")
        return graph, 'packaged'
    if draft.layout == 'crop':
        base = layout_filter(scene, draft.crop_x, w, h)
    else:
        base = ';'.join(_layout_filters(draft.layout if draft.layout in ('blur', 'fit') else 'fit', w, h))
    grade = 'eq=saturation=0.72:brightness=-0.03,vignette=PI/5,' if draft.packaging and draft.packaging.style == 'cinematic' else ''
    return f"{base};[base]{grade}{ass}[packaged]", 'packaged'
