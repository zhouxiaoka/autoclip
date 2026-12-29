"""Turn packaging fields into the setData payload an HTML template reads.

Facade module: core implementation is split by responsibility into
``backend/services/studio/overlay_fill_parts/``.
"""
from __future__ import annotations

from backend.services.platform_strategy import PORTRAIT_SAFE_AREAS
from backend.services.studio.overlay_fill_parts.builder import (
    _without_video_title,
    build_fill,
    paint_fill,
)
from backend.services.studio.overlay_fill_parts.speakers import (
    _CREDIT_STOP,
    _HOST_ROLE_RE,
    _agree_speaker,
    _caps_credit,
    _cue_phrase,
    _cue_speaker_name,
    _deck_line,
    _diarized_name,
    _guest_credit,
    _guest_names,
    _host_parity,
    _issue_line,
    _names_agree,
    _source_line,
    _speaker_with_at,
    _speakers,
    _transcript_rows,
    _turns,
)
from backend.services.studio.overlay_fill_parts.text_wrapping import (
    _BLINK,
    _EN_SCREEN,
    _already_lit,
    _attach_emphasis,
    _clip_units,
    _close_blinks,
    _en_key,
    _en_on_lines,
    _en_screens,
    _en_words,
    _fit_pieces,
    _groups,
    _hard_slices,
    _join_phrases,
    _map_time,
    _mark_accents,
    _merge_isolated_emphasis,
    _no_leading_closer,
    _no_leading_particle,
    _phrases,
    _protected_token,
    _short_topic,
    _timecode,
    _timed_in_cue,
    _whole_word_mark,
    _with_punctuation,
    _wrap_units,
)
from backend.services.studio.overlay_fill_parts.timing import (
    _EDITORIAL_SCREEN,
    _SCREEN_SEC,
    _align_phrase_times,
    _borrow_time,
    _clause_index,
    _clock_rough,
    _en_for_groups,
    _hold_phrases,
    _kept_spans,
    _lay_lines,
    _length_bounds,
    _once_per_clip,
    _place_on_lines,
    _place_rough,
    _source_words,
    _split_long_screens,
    cue_lines,
)
from backend.services.studio.templates import registry as template_registry
from backend.services.studio.templates.spec import CaptionLayoutSpec

SAFE_AREAS = PORTRAIT_SAFE_AREAS
_CANVAS = 1080
_EDITORIAL_FONT = 52
_EDITORIAL_INSET = 60
_STREET_FONT = 64
_NEWS_FONT = 42
_NEWS_INSET = 72
_CINEMA_FONT = 40
_CINEMA_INSET = 80
_MIN_PHRASE_SEC = 0.6
_LEAD = set('的了着过地得吗呢吧啊呀')
_SOURCE_LIMIT = 34
_STREET_SOURCE_LIMIT = 42
_STREET_INSET = {area: 30 for area in SAFE_AREAS}
_PUNCT = '，。、！？：；,.!?'


def _caption_layout(template: str | None) -> CaptionLayoutSpec | None:
    if not template or not template_registry.is_html_template(template):
        return None
    return template_registry.get(template).effective_caption_layout()


def caption_line_limit(template: str, safe_area: str = 'xiaohongshu') -> int | None:
    """CJK-width capacity of one caption line, or None when the cue is not paged."""
    del safe_area  # kept in signature for callers; inset is declared in template.yaml
    layout = _caption_layout(template)
    if layout is None:
        return None
    canvas_w = _CANVAS
    try:
        spec = template_registry.get(template)
        if spec and getattr(spec, 'canvas', None) and spec.canvas.overlay_px:
            canvas_w = int(spec.canvas.overlay_px[0]) or _CANVAS
    except template_registry.TemplateRegistryError:
        pass
    return max(1, (canvas_w - 2 * layout.inset_px) // layout.font_px)


def _get(packaging, name, default):
    if packaging is None:
        return default
    if isinstance(packaging, dict):
        return packaging.get(name, default)
    return getattr(packaging, name, default)


def _frames(seconds: float, fps: int) -> int:
    return max(0, int(round(float(seconds) * fps)))


def _clip_frames(out_start: float, out_end: float, total: int, fps: int) -> tuple[int, int] | None:
    start = _frames(out_start, fps)
    end = _frames(out_end, fps)
    if end <= start:
        end = start + 1
    if start >= total:
        return None
    end = min(end, total)
    if end <= start:
        return None
    return start, end


def _frame_counts(span: int, weights: list[float]) -> list[int]:
    """Integer lengths that sum to `span`. Each screen gets at least one frame."""
    count = len(weights)
    extra_budget = span - count
    total = sum(weights) or float(count)
    raw = [extra_budget * weight / total for weight in weights]
    extra = [int(part) for part in raw]
    left = extra_budget - sum(extra)
    order = sorted(range(count), key=lambda i: (raw[i] - extra[i], weights[i], -i), reverse=True)
    for index in order[:left]:
        extra[index] += 1
    return [1 + part for part in extra]


def build_overlay_fill(
    packaging,
    duration: float,
    *,
    template: str | None = None,
    fps: int = 30,
    safe_area: str = 'xiaohongshu',
    scenes=None,
    word_timing=None,
    transcript=None,
    creator_pack_overrides: dict | None = None,
    strip_caption_punctuation: bool = False,
    subtitle_mode: str | None = None,
    caption_appearance=None,
    canvas_size: tuple[int, int] | None = None,
    paint: bool = True,
) -> dict:
    """Single authoritative V3 fill entrypoint shared by Desktop, CLI, and Zero-Key pipelines.

    Guarantees identical `screens[]`, `moments`, `title_lines`, `hook`, and `scene_geometry`
    across all three render entrypoints.
    """
    fill = build_fill(
        packaging,
        duration,
        fps=fps,
        safe_area=safe_area,
        scenes=scenes,
        template=template,
        word_timing=word_timing,
        transcript=transcript,
        creator_pack_overrides=creator_pack_overrides,
        strip_caption_punctuation=strip_caption_punctuation,
        subtitle_mode=subtitle_mode,
        caption_appearance=caption_appearance,
    )
    if paint:
        fill = paint_fill(fill, packaging, template)
    if canvas_size is not None and len(canvas_size) == 2 and canvas_size[0] > 0 and canvas_size[1] > 0:
        cw, ch = int(canvas_size[0]), int(canvas_size[1])
        fill = {
            **fill,
            'canvas': {'width': cw, 'height': ch},
            'aspect': 'landscape' if cw > ch else 'portrait',
        }
        if isinstance(fill.get('scene_geometry'), dict):
            fill['scene_geometry'] = {**fill['scene_geometry'], 'canvas': [cw, ch]}
    return fill


__all__ = [
    'SAFE_AREAS',
    'build_overlay_fill',
    '_BLINK',
    '_CANVAS',
    '_CINEMA_FONT',
    '_CINEMA_INSET',
    '_CREDIT_STOP',
    '_EDITORIAL_FONT',
    '_EDITORIAL_INSET',
    '_EDITORIAL_SCREEN',
    '_EN_SCREEN',
    '_HOST_ROLE_RE',
    '_LEAD',
    '_MIN_PHRASE_SEC',
    '_NEWS_FONT',
    '_NEWS_INSET',
    '_PUNCT',
    '_SCREEN_SEC',
    '_SOURCE_LIMIT',
    '_STREET_FONT',
    '_STREET_INSET',
    '_STREET_SOURCE_LIMIT',
    '_agree_speaker',
    '_align_phrase_times',
    '_already_lit',
    '_attach_emphasis',
    '_borrow_time',
    '_caps_credit',
    '_caption_layout',
    '_clause_index',
    '_clip_frames',
    '_clip_units',
    '_clock_rough',
    '_close_blinks',
    '_cue_phrase',
    '_cue_speaker_name',
    '_deck_line',
    '_diarized_name',
    '_en_for_groups',
    '_en_key',
    '_en_on_lines',
    '_en_screens',
    '_en_words',
    '_fit_pieces',
    '_frame_counts',
    '_frames',
    '_get',
    '_groups',
    '_guest_credit',
    '_guest_names',
    '_hard_slices',
    '_hold_phrases',
    '_host_parity',
    '_issue_line',
    '_join_phrases',
    '_kept_spans',
    '_lay_lines',
    '_length_bounds',
    '_map_time',
    '_mark_accents',
    '_merge_isolated_emphasis',
    '_names_agree',
    '_no_leading_closer',
    '_no_leading_particle',
    '_once_per_clip',
    '_phrases',
    '_place_on_lines',
    '_place_rough',
    '_protected_token',
    '_short_topic',
    '_source_line',
    '_source_words',
    '_speaker_with_at',
    '_speakers',
    '_split_long_screens',
    '_timecode',
    '_timed_in_cue',
    '_transcript_rows',
    '_turns',
    '_whole_word_mark',
    '_with_punctuation',
    '_without_video_title',
    '_wrap_units',
    'build_fill',
    'caption_line_limit',
    'cue_lines',
    'paint_fill',
]
