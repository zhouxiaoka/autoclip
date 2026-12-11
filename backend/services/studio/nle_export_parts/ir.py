"""NLE intermediate representation (IR), timecode math, crop transform metrics, and SRT rendering."""
from __future__ import annotations

import math
import re
import urllib.parse
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Sequence
from xml.dom import minidom

from backend.core.failure_codes import UserFacingError
from backend.services.studio.models import Draft

NleFormat = Literal['premiere_xml', 'fcpxml', 'edl', 'jianying', 'capcut']
NLE_FORMATS: tuple[NleFormat, ...] = ('premiere_xml', 'jianying', 'capcut', 'fcpxml', 'edl')

_SAFE_FILENAME_RE = re.compile(r'[^0-9A-Za-z\u4e00-\u9fff._ -]+')
_ARTIFACT_ID_RE = re.compile(r'^[a-zA-Z0-9_-]{8,80}$')


@dataclass(frozen=True)
class FrameRateSpec:
    fps: float
    timebase: int
    ntsc: bool
    frame_num: int
    frame_den: int


@dataclass(frozen=True)
class NleSceneItem:
    index: int
    scene_id: str
    label: str
    source_start: float
    source_end: float
    clip_start: float
    clip_end: float
    crop_x: float
    frame_mode: Literal['crop', 'fit']
    role: Literal['main', 'hook'] = 'main'

    @property
    def duration(self) -> float:
        return max(0.1, self.source_end - self.source_start)


@dataclass(frozen=True)
class NleCueItem:
    index: int
    clip_start: float
    clip_end: float
    text: str


@dataclass(frozen=True)
class NleTimelineIR:
    project_id: str
    draft_id: str
    revision: int
    title: str
    source_path: Path
    source_width: int
    source_height: int
    source_duration: float
    canvas_width: int
    canvas_height: int
    aspect: Literal['original', 'portrait', 'landscape']
    layout: str
    fps_spec: FrameRateSpec
    original_audio: bool
    subtitles_enabled: bool
    title_lines: tuple[str, ...] = field(default_factory=tuple)
    scenes: tuple[NleSceneItem, ...] = field(default_factory=tuple)
    cues: tuple[NleCueItem, ...] = field(default_factory=tuple)

    @property
    def total_duration(self) -> float:
        return self.scenes[-1].clip_end if self.scenes else 0.0


_STANDARD_FPS: tuple[tuple[float, FrameRateSpec], ...] = (
    (24000 / 1001, FrameRateSpec(fps=24000 / 1001, timebase=24, ntsc=True, frame_num=1001, frame_den=24000)),
    (24.0, FrameRateSpec(fps=24.0, timebase=24, ntsc=False, frame_num=100, frame_den=2400)),
    (25.0, FrameRateSpec(fps=25.0, timebase=25, ntsc=False, frame_num=100, frame_den=2500)),
    (30000 / 1001, FrameRateSpec(fps=30000 / 1001, timebase=30, ntsc=True, frame_num=1001, frame_den=30000)),
    (30.0, FrameRateSpec(fps=30.0, timebase=30, ntsc=False, frame_num=100, frame_den=3000)),
    (50.0, FrameRateSpec(fps=50.0, timebase=50, ntsc=False, frame_num=100, frame_den=5000)),
    (60000 / 1001, FrameRateSpec(fps=60000 / 1001, timebase=60, ntsc=True, frame_num=1001, frame_den=60000)),
    (60.0, FrameRateSpec(fps=60.0, timebase=60, ntsc=False, frame_num=100, frame_den=6000)),
)


def resolve_frame_rate(fps: float | None) -> FrameRateSpec:
    """Map probed float FPS onto the nearest broadcast/NLE rational timebase + NTSC flag."""
    value = float(fps or 30.0)
    if not math.isfinite(value) or value <= 1.0:
        value = 30.0
    nearest_fps, nearest_spec = min(_STANDARD_FPS, key=lambda item: abs(value - item[0]))
    if abs(value - nearest_fps) <= 0.05:
        return nearest_spec
    rounded = max(12, min(120, int(round(value))))
    return FrameRateSpec(fps=float(rounded), timebase=rounded, ntsc=False, frame_num=100, frame_den=rounded * 100)


def _sec_to_frames(sec: float, spec: FrameRateSpec) -> int:
    return max(0, int(round(max(0.0, sec) * spec.fps)))


def _sec_to_us(sec: float) -> int:
    return max(0, int(round(max(0.0, sec) * 1_000_000)))


def _format_edl_frames(total_frames: int, timebase: int) -> str:
    tb = max(1, int(timebase))
    total = max(0, int(total_frames))
    frames = total % tb
    total_sec = total // tb
    seconds = total_sec % 60
    total_min = total_sec // 60
    minutes = total_min % 60
    hours = total_min // 60
    return f'{hours:02d}:{minutes:02d}:{seconds:02d}:{frames:02d}'


def _format_edl_tc(sec: float, spec: FrameRateSpec) -> str:
    return _format_edl_frames(_sec_to_frames(sec, spec), spec.timebase)


def _format_srt_tc(sec: float) -> str:
    ms_total = max(0, int(round(max(0.0, sec) * 1000)))
    ms = ms_total % 1000
    s_total = ms_total // 1000
    s = s_total % 60
    m_total = s_total // 60
    m = m_total % 60
    h = m_total // 60
    return f'{h:02d}:{m:02d}:{s:02d},{ms:03d}'


def _path_to_fcp7_url(path: Path) -> str:
    """Build FCP7/Premiere/Resolve compatible `file://localhost/...` URL for macOS & Windows."""
    resolved = path.resolve()
    posix = resolved.as_posix()
    if not posix.startswith('/'):
        posix = '/' + posix
    encoded = urllib.parse.quote(posix, safe='/')
    return f'file://localhost{encoded}'


def sanitize_filename(name: str, fallback: str = 'autoclip-nle') -> str:
    cleaned = _SAFE_FILENAME_RE.sub('_', (name or '').strip()).strip(' ._')
    if not cleaned:
        return fallback
    return cleaned[:64]


def _effective_canvas(aspect: str, source_w: int, source_h: int) -> tuple[int, int]:
    if aspect == 'portrait':
        return 1080, 1920
    if aspect == 'landscape':
        return 1920, 1080
    return max(2, source_w), max(2, source_h)


def _crop_transform_metrics(
    source_w: int,
    source_h: int,
    canvas_w: int,
    canvas_h: int,
    layout: str,
    frame_mode: str,
    crop_x: float,
) -> tuple[float, float]:
    """Compute (uniform_scale, normalized_horiz_offset_ratio) for cropped framing."""
    if layout != 'crop' or frame_mode == 'fit' or source_w <= 0 or source_h <= 0:
        return 1.0, 0.0
    scale_w = canvas_w / source_w
    scale_h = canvas_h / source_h
    cover_scale = max(scale_w, scale_h)
    rendered_w = source_w * cover_scale
    overflow_w = max(0.0, rendered_w - canvas_w)
    if overflow_w <= 1.0:
        return round(cover_scale / min(scale_w, scale_h), 4), 0.0
    fit_scale = min(scale_w, scale_h)
    rel_scale = round(cover_scale / max(fit_scale, 1e-6), 4)
    shift_px = (0.5 - max(0.0, min(1.0, crop_x))) * overflow_w
    shift_ratio = round(shift_px / max(canvas_w, 1), 4)
    return rel_scale, shift_ratio


def build_nle_ir(
    project_id: str,
    draft: Draft,
    source_path: Path,
    probe_info: dict[str, Any] | None = None,
    fallback_cues: Sequence[tuple[float, float, str]] = (),
) -> NleTimelineIR:
    """Build deterministic NLE Intermediate Representation from a validated Studio Draft."""
    if not draft.scenes:
        raise UserFacingError('草稿没有可导出的镜头')

    info = probe_info or {}
    source_w = int(info.get('width') or 1920)
    source_h = int(info.get('height') or 1080)
    rotation = int(info.get('rotation') or 0)
    if abs(rotation) in (90, 270):
        source_w, source_h = source_h, source_w
    fps_spec = resolve_frame_rate(info.get('fps'))
    max_scene_end = max(s.end for s in draft.scenes)
    source_duration = max(float(info.get('duration') or 0.0), max_scene_end)
    canvas_w, canvas_h = _effective_canvas(draft.aspect, source_w, source_h)

    scenes: list[NleSceneItem] = []
    cursor = 0.0
    for idx, sc in enumerate(draft.scenes):
        dur = max(0.1, float(sc.end) - float(sc.start))
        first_pt = sc.crop_track[0] if sc.crop_track else None
        crop_x = (
            float(first_pt.crop_x)
            if first_pt is not None
            else float(sc.crop_x if sc.crop_x is not None else draft.crop_x)
        )
        mode: Literal['crop', 'fit'] = first_pt.mode if first_pt is not None else 'crop'
        role: Literal['main', 'hook'] = 'hook' if sc.role == 'hook' else 'main'
        base_label = sc.label or f'Scene {idx + 1}'
        label = base_label if role != 'hook' or base_label.startswith('[HOOK]') else f'[HOOK] {base_label}'
        scenes.append(
            NleSceneItem(
                index=idx,
                scene_id=sc.id,
                label=label,
                source_start=float(sc.start),
                source_end=float(sc.end),
                clip_start=cursor,
                clip_end=cursor + dur,
                crop_x=max(0.0, min(1.0, crop_x)),
                frame_mode=mode,
                role=role,
            )
        )
        cursor += dur

    subtitles_enabled = (
        draft.packaging.captions_enabled is not False
        if draft.packaging is not None
        else bool(draft.subtitles)
    )
    bilingual = getattr(draft, 'subtitle_mode', 'single') == 'bilingual'
    raw_cues: list[tuple[float, float, str]] = []
    if draft.packaging and draft.packaging.source_cue_line_limit:
        from backend.services.studio.bilingual_srt import cue_secondary_text
        from backend.services.studio.caption_layout import source_captions_with_edits

        for cue in source_captions_with_edits(
            fallback_cues, draft.packaging.source_cue_line_limit, draft.packaging.cues
        ):
            txt = (cue.text or '').strip()
            sec = cue_secondary_text(cue) if bilingual else ''
            combined = f'{txt}\n{sec}' if (sec and sec != txt) else txt
            if combined and cue.end > cue.start:
                raw_cues.append((cue.start, cue.end, combined))
    elif draft.packaging and draft.packaging.cues:
        from backend.services.studio.bilingual_srt import cue_secondary_text

        for c in draft.packaging.cues:
            txt = (c.text or '').strip()
            sec = cue_secondary_text(c) if bilingual else ''
            combined = f'{txt}\n{sec}' if (sec and sec != txt) else txt
            if combined and c.end > c.start:
                raw_cues.append((float(c.start), float(c.end), combined))
    elif not (draft.packaging and draft.packaging.burned_captions):
        for s, e, txt in fallback_cues:
            cleaned = (txt or '').strip()
            if cleaned and e > s:
                raw_cues.append((float(s), float(e), cleaned))

    clip_cue_spans: list[tuple[float, float, str]] = []
    if subtitles_enabled and raw_cues:
        from backend.services.studio.caption_text import without_ending_punctuation

        for src_s, src_e, txt in raw_cues:
            if draft.strip_caption_punctuation:
                txt = '\n'.join(without_ending_punctuation(line) for line in txt.split('\n'))
            for sc in scenes:
                ov_s = max(src_s, sc.source_start)
                ov_e = min(src_e, sc.source_end)
                if ov_e - ov_s > 0.04:
                    clip_cue_spans.append((
                        sc.clip_start + (ov_s - sc.source_start),
                        sc.clip_start + (ov_e - sc.source_start),
                        txt,
                    ))

    clip_cue_spans.sort(key=lambda span: span[0])
    clip_cues = tuple(
        NleCueItem(index=index, clip_start=start, clip_end=end, text=text)
        for index, (start, end, text) in enumerate(clip_cue_spans, start=1)
    )

    title_lines: list[str] = []
    if draft.packaging and draft.packaging.title_enabled is not False:
        title_lines = [line.strip() for line in draft.packaging.title_lines if line and line.strip()]
    elif not draft.packaging and draft.hook and draft.hook.strip():
        title_lines = [line.strip() for line in draft.hook.splitlines() if line.strip()][:2]

    return NleTimelineIR(
        project_id=project_id,
        draft_id=draft.id,
        revision=draft.revision,
        title=draft.title.strip() or 'AutoClip Sequence',
        source_path=source_path,
        source_width=source_w,
        source_height=source_h,
        source_duration=source_duration,
        canvas_width=canvas_w,
        canvas_height=canvas_h,
        aspect=draft.aspect,
        layout=draft.layout,
        fps_spec=fps_spec,
        original_audio=bool(draft.original_audio),
        subtitles_enabled=subtitles_enabled,
        title_lines=tuple(title_lines),
        scenes=tuple(scenes),
        cues=clip_cues,
    )


def render_clip_srt(ir: NleTimelineIR) -> str:
    """Render clip-local re-timed SRT matching exact cut points and inline subtitle edits."""
    if not ir.cues:
        return ''
    blocks = [
        f'{cue.index}\n{_format_srt_tc(cue.clip_start)} --> {_format_srt_tc(cue.clip_end)}\n{cue.text}\n'
        for cue in ir.cues
    ]
    return '\n'.join(blocks)


def _pretty_xml(root: ET.Element, doctype: str | None = None) -> str:
    raw = ET.tostring(root, encoding='utf-8')
    parsed = minidom.parseString(raw)
    pretty = parsed.toprettyxml(indent='  ', encoding='UTF-8').decode('utf-8')
    if doctype:
        lines = pretty.splitlines()
        if lines and lines[0].startswith('<?xml'):
            lines.insert(1, doctype)
            return '\n'.join(lines) + '\n'
    return pretty
