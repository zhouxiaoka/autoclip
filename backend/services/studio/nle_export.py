"""Native NLE project export (Premiere Pro / DaVinci Resolve / Final Cut Pro / Jianying / CapCut).

Pure Python standard-library implementation (zero third-party dependencies):
1. Builds a single deterministic `NleTimelineIR` from a Studio `Draft` + probed source media + subtitles.
2. Renders all 5 target formats from that exact IR so cut points, re-timed captions, framing transforms,
   and audio mute state stay 100% aligned with Studio Workbench playback and FFmpeg renders.
3. Supports both portable `.zip` downloads (all platforms) and safe desktop writes into a fresh UUID
   subdirectory inside local JianyingPro / CapCut draft folders without touching existing user drafts.
"""
from __future__ import annotations

import io
import json
import math
import os
import re
import sys
import time
import urllib.parse
import uuid
import xml.etree.ElementTree as ET
import zipfile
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
    """Compute (uniform_scale, normalized_horiz_offset_ratio) for cropped framing.

    `normalized_horiz_offset_ratio` is 0.0 at center (`crop_x == 0.5`), negative when panning right
    (showing right side of source), positive when panning left (showing left side of source).
    """
    if layout != 'crop' or frame_mode == 'fit' or source_w <= 0 or source_h <= 0:
        return 1.0, 0.0
    scale_w = canvas_w / source_w
    scale_h = canvas_h / source_h
    cover_scale = max(scale_w, scale_h)
    rendered_w = source_w * cover_scale
    overflow_w = max(0.0, rendered_w - canvas_w)
    if overflow_w <= 1.0:
        return round(cover_scale / min(scale_w, scale_h), 4), 0.0
    # Relative scale compared to fit-to-canvas baseline (1.0 in CapCut/Premiere).
    fit_scale = min(scale_w, scale_h)
    rel_scale = round(cover_scale / max(fit_scale, 1e-6), 4)
    # Shift in pixels from center; positive crop_x > 0.5 moves frame window right => video shifts left (-x).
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
        crop_x = float(first_pt.crop_x) if first_pt is not None else float(sc.crop_x if sc.crop_x is not None else draft.crop_x)
        mode: Literal['crop', 'fit'] = (first_pt.mode if first_pt is not None else 'crop')
        role: Literal['main', 'hook'] = 'hook' if sc.role == 'hook' else 'main'
        base_label = sc.label or f'Scene {idx + 1}'
        label = base_label if role != 'hook' or base_label.startswith('[HOOK]') else f'[HOOK] {base_label}'
        scenes.append(NleSceneItem(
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
        ))
        cursor += dur

    # Subtitles: prefer edited packaging.cues (supports Studio inline typo fixes), else project SRT cues.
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
            fallback_cues, draft.packaging.source_cue_line_limit, draft.packaging.cues,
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

    clip_cues: list[NleCueItem] = []
    if subtitles_enabled and raw_cues:
        from backend.services.studio.caption_text import without_ending_punctuation
        cue_idx = 1
        for src_s, src_e, txt in raw_cues:
            if draft.strip_caption_punctuation:
                txt = '\n'.join(without_ending_punctuation(line) for line in txt.split('\n'))
            for sc in scenes:
                ov_s = max(src_s, sc.source_start)
                ov_e = min(src_e, sc.source_end)
                if ov_e - ov_s > 0.04:
                    clip_cues.append(NleCueItem(
                        index=cue_idx,
                        clip_start=sc.clip_start + (ov_s - sc.source_start),
                        clip_end=sc.clip_start + (ov_e - sc.source_start),
                        text=txt,
                    ))
                    cue_idx += 1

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
        cues=tuple(clip_cues),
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


def render_premiere_xml(ir: NleTimelineIR) -> str:
    """Render FCP7 xmeml v4 XML natively imported by Adobe Premiere Pro & DaVinci Resolve."""
    spec = ir.fps_spec
    ntsc_str = 'TRUE' if spec.ntsc else 'FALSE'
    total_frames = _sec_to_frames(ir.total_duration, spec)
    source_frames = _sec_to_frames(ir.source_duration, spec)
    file_id = 'autoclip-source-file-1'
    path_url = _path_to_fcp7_url(ir.source_path)

    xmeml = ET.Element('xmeml', version='4')
    seq = ET.SubElement(xmeml, 'sequence', id=f'seq-{ir.draft_id}')
    ET.SubElement(seq, 'name').text = ir.title
    ET.SubElement(seq, 'duration').text = str(total_frames)

    rate = ET.SubElement(seq, 'rate')
    ET.SubElement(rate, 'timebase').text = str(spec.timebase)
    ET.SubElement(rate, 'ntsc').text = ntsc_str

    tc = ET.SubElement(seq, 'timecode')
    tc_rate = ET.SubElement(tc, 'rate')
    ET.SubElement(tc_rate, 'timebase').text = str(spec.timebase)
    ET.SubElement(tc_rate, 'ntsc').text = ntsc_str
    ET.SubElement(tc, 'string').text = '00:00:00:00'
    ET.SubElement(tc, 'frame').text = '0'
    ET.SubElement(tc, 'displayformat').text = 'NDF'

    # Scene & headline markers on sequence for fast editor navigation
    if ir.title_lines:
        m = ET.SubElement(seq, 'marker')
        ET.SubElement(m, 'name').text = 'Title'
        ET.SubElement(m, 'comment').text = ' / '.join(ir.title_lines)
        ET.SubElement(m, 'in').text = '0'
        ET.SubElement(m, 'out').text = '-1'

    for sc in ir.scenes:
        m = ET.SubElement(seq, 'marker')
        ET.SubElement(m, 'name').text = f'Scene {sc.index + 1}'
        ET.SubElement(m, 'comment').text = sc.label
        ET.SubElement(m, 'in').text = str(_sec_to_frames(sc.clip_start, spec))
        ET.SubElement(m, 'out').text = '-1'

    media = ET.SubElement(seq, 'media')
    video = ET.SubElement(media, 'video')
    vfmt = ET.SubElement(video, 'format')
    vsc = ET.SubElement(vfmt, 'samplecharacteristics')
    vsc_rate = ET.SubElement(vsc, 'rate')
    ET.SubElement(vsc_rate, 'timebase').text = str(spec.timebase)
    ET.SubElement(vsc_rate, 'ntsc').text = ntsc_str
    ET.SubElement(vsc, 'width').text = str(ir.canvas_width)
    ET.SubElement(vsc, 'height').text = str(ir.canvas_height)
    ET.SubElement(vsc, 'pixelaspectratio').text = 'square'

    vtrack = ET.SubElement(video, 'track')
    file_defined = False

    def attach_file_node(parent: ET.Element) -> None:
        nonlocal file_defined
        if file_defined:
            ET.SubElement(parent, 'file', id=file_id)
            return
        file_defined = True
        fnode = ET.SubElement(parent, 'file', id=file_id)
        ET.SubElement(fnode, 'name').text = ir.source_path.name
        ET.SubElement(fnode, 'pathurl').text = path_url
        fr = ET.SubElement(fnode, 'rate')
        ET.SubElement(fr, 'timebase').text = str(spec.timebase)
        ET.SubElement(fr, 'ntsc').text = ntsc_str
        ET.SubElement(fnode, 'duration').text = str(source_frames)
        fmedia = ET.SubElement(fnode, 'media')
        fv = ET.SubElement(fmedia, 'video')
        fvsc = ET.SubElement(fv, 'samplecharacteristics')
        ET.SubElement(fvsc, 'width').text = str(ir.source_width)
        ET.SubElement(fvsc, 'height').text = str(ir.source_height)
        fa = ET.SubElement(fmedia, 'audio')
        fasc = ET.SubElement(fa, 'samplecharacteristics')
        ET.SubElement(fasc, 'depth').text = '16'
        ET.SubElement(fasc, 'samplerate').text = '48000'

    for sc in ir.scenes:
        v_id = f'clipitem-v-{sc.index + 1}'
        a_id = f'clipitem-a-{sc.index + 1}'
        item = ET.SubElement(vtrack, 'clipitem', id=v_id)
        ET.SubElement(item, 'name').text = f'{sc.index + 1}. {sc.label}'
        ET.SubElement(item, 'enabled').text = 'TRUE'
        ET.SubElement(item, 'duration').text = str(source_frames)
        ir_node = ET.SubElement(item, 'rate')
        ET.SubElement(ir_node, 'timebase').text = str(spec.timebase)
        ET.SubElement(ir_node, 'ntsc').text = ntsc_str
        ET.SubElement(item, 'start').text = str(_sec_to_frames(sc.clip_start, spec))
        ET.SubElement(item, 'end').text = str(_sec_to_frames(sc.clip_end, spec))
        ET.SubElement(item, 'in').text = str(_sec_to_frames(sc.source_start, spec))
        ET.SubElement(item, 'out').text = str(_sec_to_frames(sc.source_end, spec))
        attach_file_node(item)

        # Basic Motion scale & horizontal pan for 9:16 portrait crop framing
        rel_scale, shift_ratio = _crop_transform_metrics(
            ir.source_width, ir.source_height, ir.canvas_width, ir.canvas_height,
            ir.layout, sc.frame_mode, sc.crop_x,
        )
        if abs(rel_scale - 1.0) > 0.005 or abs(shift_ratio) > 0.001:
            flt = ET.SubElement(item, 'filter')
            eff = ET.SubElement(flt, 'effect')
            ET.SubElement(eff, 'name').text = 'Basic Motion'
            ET.SubElement(eff, 'effectid').text = 'basic'
            ET.SubElement(eff, 'effectcategory').text = 'motion'
            ET.SubElement(eff, 'effecttype').text = 'motion'
            ET.SubElement(eff, 'mediatype').text = 'video'
            p_scale = ET.SubElement(eff, 'parameter')
            ET.SubElement(p_scale, 'parameterid').text = 'scale'
            ET.SubElement(p_scale, 'name').text = 'Scale'
            ET.SubElement(p_scale, 'value').text = f'{rel_scale * 100:.2f}'
            p_center = ET.SubElement(eff, 'parameter')
            ET.SubElement(p_center, 'parameterid').text = 'center'
            ET.SubElement(p_center, 'name').text = 'Center'
            val = ET.SubElement(p_center, 'value')
            ET.SubElement(val, 'horiz').text = f'{shift_ratio:.4f}'
            ET.SubElement(val, 'vert').text = '0'

        if ir.original_audio:
            link_v = ET.SubElement(item, 'link')
            ET.SubElement(link_v, 'linkclipref').text = v_id
            ET.SubElement(link_v, 'mediatype').text = 'video'
            ET.SubElement(link_v, 'trackindex').text = '1'
            ET.SubElement(link_v, 'clipindex').text = str(sc.index + 1)
            link_a = ET.SubElement(item, 'link')
            ET.SubElement(link_a, 'linkclipref').text = a_id
            ET.SubElement(link_a, 'mediatype').text = 'audio'
            ET.SubElement(link_a, 'trackindex').text = '1'
            ET.SubElement(link_a, 'clipindex').text = str(sc.index + 1)

    audio = ET.SubElement(media, 'audio')
    afmt = ET.SubElement(audio, 'format')
    asc = ET.SubElement(afmt, 'samplecharacteristics')
    ET.SubElement(asc, 'depth').text = '16'
    ET.SubElement(asc, 'samplerate').text = '48000'
    atrack = ET.SubElement(audio, 'track')
    ET.SubElement(atrack, 'enabled').text = 'TRUE' if ir.original_audio else 'FALSE'

    for sc in ir.scenes:
        a_id = f'clipitem-a-{sc.index + 1}'
        v_id = f'clipitem-v-{sc.index + 1}'
        item = ET.SubElement(atrack, 'clipitem', id=a_id)
        ET.SubElement(item, 'name').text = f'{sc.index + 1}. {sc.label}'
        ET.SubElement(item, 'enabled').text = 'TRUE' if ir.original_audio else 'FALSE'
        ET.SubElement(item, 'duration').text = str(source_frames)
        ar = ET.SubElement(item, 'rate')
        ET.SubElement(ar, 'timebase').text = str(spec.timebase)
        ET.SubElement(ar, 'ntsc').text = ntsc_str
        ET.SubElement(item, 'start').text = str(_sec_to_frames(sc.clip_start, spec))
        ET.SubElement(item, 'end').text = str(_sec_to_frames(sc.clip_end, spec))
        ET.SubElement(item, 'in').text = str(_sec_to_frames(sc.source_start, spec))
        ET.SubElement(item, 'out').text = str(_sec_to_frames(sc.source_end, spec))
        attach_file_node(item)
        st = ET.SubElement(item, 'sourcetrack')
        ET.SubElement(st, 'mediatype').text = 'audio'
        ET.SubElement(st, 'trackindex').text = '1'
        if ir.original_audio:
            link_v = ET.SubElement(item, 'link')
            ET.SubElement(link_v, 'linkclipref').text = v_id
            ET.SubElement(link_v, 'mediatype').text = 'video'
            ET.SubElement(link_v, 'trackindex').text = '1'
            ET.SubElement(link_v, 'clipindex').text = str(sc.index + 1)
            link_a = ET.SubElement(item, 'link')
            ET.SubElement(link_a, 'linkclipref').text = a_id
            ET.SubElement(link_a, 'mediatype').text = 'audio'
            ET.SubElement(link_a, 'trackindex').text = '1'
            ET.SubElement(link_a, 'clipindex').text = str(sc.index + 1)

    return _pretty_xml(xmeml, doctype='<!DOCTYPE xmeml>')


def render_fcpxml(ir: NleTimelineIR) -> str:
    """Render FCPXML v1.10 natively imported by Final Cut Pro & DaVinci Resolve."""
    spec = ir.fps_spec

    def rat(sec: float) -> str:
        frames = _sec_to_frames(sec, spec)
        return f'{frames * spec.frame_num}/{spec.frame_den}s'

    root = ET.Element('fcpxml', version='1.10')
    res = ET.SubElement(root, 'resources')
    ET.SubElement(res, 'format', {
        'id': 'r1',
        'name': f'FFVideoFormat{ir.canvas_width}x{ir.canvas_height}p{spec.timebase}',
        'frameDuration': f'{spec.frame_num}/{spec.frame_den}s',
        'width': str(ir.canvas_width),
        'height': str(ir.canvas_height),
    })
    asset = ET.SubElement(res, 'asset', {
        'id': 'r2',
        'name': ir.source_path.name,
        'start': '0s',
        'duration': rat(ir.source_duration),
        'hasVideo': '1',
        'hasAudio': '1' if ir.original_audio else '0',
        'format': 'r1',
    })
    ET.SubElement(asset, 'media-rep', {'kind': 'original-media', 'src': _path_to_fcp7_url(ir.source_path)})

    if ir.cues or ir.title_lines:
        ET.SubElement(res, 'effect', {
            'id': 'r3',
            'name': 'Basic Title',
            'uid': '.../Titles.localized/Bumper:Opener.localized/Basic Title.localized/Basic Title.moti',
        })

    lib = ET.SubElement(root, 'library')
    evt = ET.SubElement(lib, 'event', name='AutoClip Export')
    proj = ET.SubElement(evt, 'project', name=ir.title)
    seq = ET.SubElement(proj, 'sequence', {
        'format': 'r1',
        'duration': rat(ir.total_duration),
        'tcStart': '0s',
        'tcFormat': 'NDF',
    })
    spine = ET.SubElement(seq, 'spine')

    for sc in ir.scenes:
        clip = ET.SubElement(spine, 'asset-clip', {
            'ref': 'r2',
            'name': f'{sc.index + 1}. {sc.label}',
            'offset': rat(sc.clip_start),
            'start': rat(sc.source_start),
            'duration': rat(sc.duration),
            'format': 'r1',
            'audioRole': 'dialogue',
        })
        # FCPXML 1.10 orders video adjustments, audio adjustments, connected items, then markers.
        rel_scale, shift_ratio = _crop_transform_metrics(
            ir.source_width, ir.source_height, ir.canvas_width, ir.canvas_height,
            ir.layout, sc.frame_mode, sc.crop_x,
        )
        if abs(rel_scale - 1.0) > 0.005 or abs(shift_ratio) > 0.001:
            ET.SubElement(clip, 'adjust-transform', {
                'position': f'{shift_ratio * 100:.2f} 0',
                'scale': f'{rel_scale:.4f} {rel_scale:.4f}',
            })
        if not ir.original_audio:
            ET.SubElement(clip, 'adjust-volume', amount='-96dB')

        # Attach overlapping cues as connected titles on lane 1
        for cue in ir.cues:
            if cue.clip_start >= sc.clip_start - 0.02 and cue.clip_start < sc.clip_end:
                cue_dur = max(0.1, min(cue.clip_end, sc.clip_end) - cue.clip_start)
                local_offset = sc.source_start + max(0.0, cue.clip_start - sc.clip_start)
                tnode = ET.SubElement(clip, 'title', {
                    'ref': 'r3',
                    'lane': '1',
                    'name': f'Caption {cue.index}',
                    'offset': rat(local_offset),
                    'start': '0s',
                    'duration': rat(cue_dur),
                })
                text_el = ET.SubElement(tnode, 'text')
                ET.SubElement(text_el, 'text-style', ref=f'ts-{cue.index}').text = cue.text
                tsd = ET.SubElement(tnode, 'text-style-def', id=f'ts-{cue.index}')
                ET.SubElement(tsd, 'text-style', {'font': 'PingFang SC', 'fontSize': '54', 'alignment': 'center'})

        ET.SubElement(clip, 'marker', {
            'start': rat(sc.source_start),
            'duration': rat(0.1),
            'value': sc.label,
        })

    return _pretty_xml(root, doctype='<!DOCTYPE fcpxml>')


def render_edl(ir: NleTimelineIR) -> str:
    """Render standard CMX 3600 EDL cut list (universal NLE interchange)."""
    spec = ir.fps_spec
    tb = spec.timebase
    mode = 'AA/V' if ir.original_audio else 'V   '
    lines = [
        f'TITLE: {ir.title[:64]}',
        'FCM: NON-DROP FRAME',
        '',
    ]
    rec_cursor = 0
    for sc in ir.scenes:
        num = f'{sc.index + 1:03d}'
        s_in_f = _sec_to_frames(sc.source_start, spec)
        s_out_f = max(s_in_f + 1, _sec_to_frames(sc.source_end, spec))
        span_f = s_out_f - s_in_f
        r_in_f = rec_cursor
        r_out_f = rec_cursor + span_f
        rec_cursor = r_out_f
        s_in = _format_edl_frames(s_in_f, tb)
        s_out = _format_edl_frames(s_out_f, tb)
        r_in = _format_edl_frames(r_in_f, tb)
        r_out = _format_edl_frames(r_out_f, tb)
        lines.append(f'{num}  AX       {mode:<4s}  C        {s_in} {s_out} {r_in} {r_out}')
        lines.append(f'* FROM CLIP NAME: {ir.source_path.name}')
        lines.append(f'* COMMENT: {sc.label} (crop_x={sc.crop_x:.2f}, mode={sc.frame_mode})')
        lines.append('')
    return '\n'.join(lines)


def render_jianying_draft(
    ir: NleTimelineIR,
    target_app: Literal['jianying', 'capcut'] = 'jianying',
    draft_id: str | None = None,
    draft_fold_path: str = '',
    draft_root_path: str = '',
) -> dict[str, str]:
    """Generate Jianying Pro / CapCut Desktop `draft_content.json` and `draft_meta_info.json`."""
    uid = (draft_id or str(uuid.uuid4())).upper()
    now_us = int(time.time() * 1_000_000)
    total_us = _sec_to_us(ir.total_duration)
    source_us = _sec_to_us(ir.source_duration)
    video_mat_id = str(uuid.uuid4()).upper()

    is_mac = sys.platform == 'darwin'
    os_name = 'mac' if is_mac else 'windows'
    app_id = 3704 if target_app == 'jianying' else 359289
    ratio = '9:16' if ir.aspect == 'portrait' else '16:9' if ir.aspect == 'landscape' else 'original'

    video_segments: list[dict[str, Any]] = []
    for sc in ir.scenes:
        rel_scale, shift_ratio = _crop_transform_metrics(
            ir.source_width, ir.source_height, ir.canvas_width, ir.canvas_height,
            ir.layout, sc.frame_mode, sc.crop_x,
        )
        # CapCut/Jianying transform.x is normalized in [-1, 1] relative to half-canvas width.
        tx = round(shift_ratio * 2.0, 4)
        video_segments.append({
            'id': str(uuid.uuid4()).upper(),
            'material_id': video_mat_id,
            'source_timerange': {
                'start': _sec_to_us(sc.source_start),
                'duration': _sec_to_us(sc.duration),
            },
            'target_timerange': {
                'start': _sec_to_us(sc.clip_start),
                'duration': _sec_to_us(sc.duration),
            },
            'clip': {
                'alpha': 1.0,
                'flip': {'horizontal': False, 'vertical': False},
                'rotation': 0.0,
                'scale': {'x': rel_scale, 'y': rel_scale},
                'transform': {'x': tx, 'y': 0.0},
            },
            'volume': 1.0 if ir.original_audio else 0.0,
            'speed': 1.0,
            'visible': True,
            'extra_material_refs': [],
        })

    text_materials: list[dict[str, Any]] = []
    subtitle_segments: list[dict[str, Any]] = []
    for cue in ir.cues:
        mat_id = str(uuid.uuid4()).upper()
        rich_content = json.dumps({
            'text': cue.text,
            'styles': [{
                'fill': {'content': {'solid': {'color': [1.0, 1.0, 1.0]}}},
                'font': {'id': '', 'path': ''},
                'size': 8.0,
                'range': [0, len(cue.text)],
            }],
        }, ensure_ascii=False)
        text_materials.append({
            'id': mat_id,
            'type': 'subtitle',
            'content': rich_content,
            'alignment': 1,
            'font_size': 8.0,
            'text_color': '#FFFFFF',
            'text_alpha': 1.0,
            'border_color': '#000000',
            'border_width': 0.08,
        })
        subtitle_segments.append({
            'id': str(uuid.uuid4()).upper(),
            'material_id': mat_id,
            'target_timerange': {
                'start': _sec_to_us(cue.clip_start),
                'duration': _sec_to_us(max(0.1, cue.clip_end - cue.clip_start)),
            },
            'clip': {
                'alpha': 1.0,
                'flip': {'horizontal': False, 'vertical': False},
                'rotation': 0.0,
                'scale': {'x': 1.0, 'y': 1.0},
                'transform': {'x': 0.0, 'y': -0.72},
            },
            'visible': True,
            'extra_material_refs': [],
        })

    title_segments: list[dict[str, Any]] = []
    if ir.title_lines:
        title_text = '\n'.join(ir.title_lines)
        t_mat_id = str(uuid.uuid4()).upper()
        rich_title = json.dumps({
            'text': title_text,
            'styles': [{
                'fill': {'content': {'solid': {'color': [1.0, 0.9, 0.25]}}},
                'font': {'id': '', 'path': ''},
                'size': 11.0,
                'range': [0, len(title_text)],
            }],
        }, ensure_ascii=False)
        text_materials.append({
            'id': t_mat_id,
            'type': 'text',
            'content': rich_title,
            'alignment': 1,
            'font_size': 11.0,
            'text_color': '#FFE640',
            'text_alpha': 1.0,
        })
        title_segments.append({
            'id': str(uuid.uuid4()).upper(),
            'material_id': t_mat_id,
            'target_timerange': {
                'start': 0,
                'duration': min(total_us, _sec_to_us(max(3.5, ir.total_duration))),
            },
            'clip': {
                'alpha': 1.0,
                'flip': {'horizontal': False, 'vertical': False},
                'rotation': 0.0,
                'scale': {'x': 1.0, 'y': 1.0},
                'transform': {'x': 0.0, 'y': 0.68},
            },
            'visible': True,
            'extra_material_refs': [],
        })

    tracks: list[dict[str, Any]] = [
        {
            'id': str(uuid.uuid4()).upper(),
            'type': 'video',
            'attribute': 0,
            'flag': 0,
            'segments': video_segments,
        },
    ]
    if subtitle_segments:
        tracks.append({
            'id': str(uuid.uuid4()).upper(),
            'type': 'text',
            'attribute': 0,
            'flag': 0,
            'segments': subtitle_segments,
        })
    if title_segments:
        tracks.append({
            'id': str(uuid.uuid4()).upper(),
            'type': 'text',
            'attribute': 0,
            'flag': 0,
            'segments': title_segments,
        })

    draft_content = {
        'id': uid,
        'version': 360000,
        'new_version': '110.0.0',
        'name': ir.title,
        'duration': total_us,
        'fps': round(ir.fps_spec.fps, 3),
        'canvas_config': {
            'width': ir.canvas_width,
            'height': ir.canvas_height,
            'ratio': ratio,
        },
        'platform': {
            'app_id': app_id,
            'app_source': 'lv' if target_app == 'jianying' else 'cc',
            'app_version': '5.9.0',
            'os': os_name,
        },
        'materials': {
            'videos': [{
                'id': video_mat_id,
                'type': 'video',
                'path': str(ir.source_path.resolve()),
                'material_name': ir.source_path.name,
                'width': ir.source_width,
                'height': ir.source_height,
                'duration': source_us,
                'has_audio': ir.original_audio,
            }],
            'texts': text_materials,
            'audios': [],
            'canvases': [],
            'effects': [],
            'stickers': [],
            'transitions': [],
        },
        'tracks': tracks,
    }

    draft_meta = {
        'draft_id': uid,
        'draft_name': ir.title,
        'draft_fold_path': draft_fold_path,
        'draft_root_path': draft_root_path,
        'draft_timeline_materials_size_': 0,
        'draft_type': '',
        'tm_draft_create': now_us,
        'tm_draft_modified': now_us,
        'tm_duration': total_us,
        'draft_materials': [
            {
                'type': 0,
                'value': [{
                    'file_Path': str(ir.source_path.resolve()),
                    'duration': source_us,
                    'width': ir.source_width,
                    'height': ir.source_height,
                    'metetype': 'video',
                    'extra_info': ir.source_path.name,
                }],
            },
        ],
    }

    return {
        'draft_content.json': json.dumps(draft_content, ensure_ascii=False, indent=2) + '\n',
        'draft_meta_info.json': json.dumps(draft_meta, ensure_ascii=False, indent=2) + '\n',
    }


def _import_guide_text(ir: NleTimelineIR, fmt: NleFormat) -> str:
    return (
        f'AutoClip NLE Export — {ir.title}\n'
        f'Format: {fmt}\n'
        f'Canvas: {ir.canvas_width}x{ir.canvas_height} @ {ir.fps_spec.fps:.3f} fps\n'
        f'Scenes: {len(ir.scenes)} | Captions: {len(ir.cues)}\n'
        f'Linked Source Media: {ir.source_path.resolve()}\n\n'
        '--- English ---\n'
        '- Premiere Pro / DaVinci Resolve: File -> Import -> Timeline / Project -> select timeline.xml, then drag subtitles.srt onto the caption track.\n'
        '- Final Cut Pro: File -> Import -> XML -> select timeline.fcpxml.\n'
        '- Jianying Pro / CapCut (5.x plain JSON drafts): extract the draft folder into your Jianying/CapCut draft directory and relaunch the app. If a newer 6.x version restricts plain JSON drafts, import the included timeline.xml + subtitles.srt instead.\n\n'
        '--- 中文 ---\n'
        '- Premiere Pro / 达芬奇：文件 -> 导入 -> 选择 timeline.xml，再将同目录 subtitles.srt 拖入字幕轨。\n'
        '- Final Cut Pro：文件 -> 导入 -> XML -> 选择 timeline.fcpxml。\n'
        '- 剪映专业版 / CapCut：将整个草稿文件夹解压放入剪映草稿目录后重启剪映即可打开（如新版剪映 6.x 对明文草稿有限制，可用同包附带的 timeline.xml + subtitles.srt 兜底）。\n'
    )


def package_nle_archive(ir: NleTimelineIR, fmt: NleFormat) -> tuple[str, bytes]:
    """Package the requested NLE format + clip-synced SRT + guide into an immutable ZIP payload."""
    base = sanitize_filename(ir.title)
    srt_text = render_clip_srt(ir)
    guide = _import_guide_text(ir, fmt)

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
        if fmt == 'premiere_xml':
            zf.writestr('timeline.xml', render_premiere_xml(ir).encode('utf-8'))
            if srt_text:
                zf.writestr('subtitles.srt', srt_text.encode('utf-8'))
            zf.writestr('IMPORT_GUIDE.txt', guide.encode('utf-8'))
            filename = f'{base}-premiere-resolve.zip'
        elif fmt == 'fcpxml':
            zf.writestr('timeline.fcpxml', render_fcpxml(ir).encode('utf-8'))
            if srt_text:
                zf.writestr('subtitles.srt', srt_text.encode('utf-8'))
            zf.writestr('IMPORT_GUIDE.txt', guide.encode('utf-8'))
            filename = f'{base}-fcpxml.zip'
        elif fmt == 'edl':
            zf.writestr('timeline.edl', render_edl(ir).encode('utf-8'))
            if srt_text:
                zf.writestr('subtitles.srt', srt_text.encode('utf-8'))
            zf.writestr('IMPORT_GUIDE.txt', guide.encode('utf-8'))
            filename = f'{base}-edl.zip'
        elif fmt in ('jianying', 'capcut'):
            folder = f'{base}-AutoClip'
            files = render_jianying_draft(ir, target_app=fmt)
            for rel, content in files.items():
                zf.writestr(f'{folder}/{rel}', content.encode('utf-8'))
            if srt_text:
                zf.writestr(f'{folder}/subtitles.srt', srt_text.encode('utf-8'))
            # Include FCP7 XML fallback inside ZIP for newer Jianying 6.x versions
            zf.writestr(f'{folder}/timeline.xml', render_premiere_xml(ir).encode('utf-8'))
            zf.writestr(f'{folder}/IMPORT_GUIDE.txt', guide.encode('utf-8'))
            filename = f'{base}-{fmt}-draft.zip'
        else:
            raise UserFacingError(f'不支持的工程导出格式: {fmt}')

    return filename, buf.getvalue()


def _candidate_draft_roots() -> dict[Literal['jianying', 'capcut'], list[Path]]:
    home = Path.home()
    if sys.platform == 'darwin':
        return {
            'jianying': [
                home / 'Movies' / 'JianyingPro' / 'User Data' / 'Projects' / 'com.lveditor.draft',
            ],
            'capcut': [
                home / 'Movies' / 'CapCut' / 'User Data' / 'Projects' / 'com.lveditor.draft',
            ],
        }
    if os.name == 'nt':
        local_app = Path(os.environ.get('LOCALAPPDATA') or (home / 'AppData' / 'Local'))
        return {
            'jianying': [
                local_app / 'JianyingPro' / 'User Data' / 'Projects' / 'com.lveditor.draft',
            ],
            'capcut': [
                local_app / 'CapCut' / 'User Data' / 'Projects' / 'com.lveditor.draft',
            ],
        }
    return {'jianying': [], 'capcut': []}


def _safe_is_dir(path: Path) -> bool:
    try:
        return path.is_dir()
    except OSError:
        return False


def detect_local_nle_draft_dirs() -> dict[str, dict[str, Any]]:
    """Detect local JianyingPro / CapCut Desktop draft directories on desktop machines."""
    out: dict[str, dict[str, Any]] = {}
    for app_key, candidates in _candidate_draft_roots().items():
        found = next((p for p in candidates if _safe_is_dir(p)), None)
        out[app_key] = {
            'detected': found is not None,
            'path': str(found) if found else '',
        }
    return out


def write_local_jianying_draft(
    ir: NleTimelineIR,
    target_app: Literal['jianying', 'capcut'],
    allowed_root: Path | None = None,
) -> Path:
    """Write a fresh UUID draft folder inside the detected local Jianying/CapCut draft directory.

    Never overwrites existing drafts and strictly rejects any path traversal outside the draft root.
    """
    if allowed_root is not None:
        root = allowed_root.resolve()
    else:
        detected = detect_local_nle_draft_dirs().get(target_app, {})
        if not detected.get('detected') or not detected.get('path'):
            raise UserFacingError('未检测到本机剪映或 CapCut 草稿目录，请改用「下载草稿 ZIP」')
        root = Path(detected['path']).resolve()

    if not root.is_dir():
        raise UserFacingError('草稿目录不存在，请改用「下载草稿 ZIP」')

    draft_uuid = str(uuid.uuid4()).upper()
    slug = sanitize_filename(ir.title, fallback='AutoClip')[:32]
    folder_name = f'{slug}_{draft_uuid[:8]}'
    dest = (root / folder_name).resolve()

    # Strict containment check: dest must be a direct child of root.
    if dest.parent != root:
        raise UserFacingError('无效的草稿输出路径')
    if dest.exists():
        raise UserFacingError('目标草稿目录已存在，请重试')

    dest.mkdir(parents=False, exist_ok=False)
    files = render_jianying_draft(
        ir,
        target_app=target_app,
        draft_id=draft_uuid,
        draft_fold_path=str(dest),
        draft_root_path=str(root),
    )
    for rel, content in files.items():
        (dest / rel).write_text(content, encoding='utf-8')
    srt_text = render_clip_srt(ir)
    if srt_text:
        (dest / 'subtitles.srt').write_text(srt_text, encoding='utf-8')
    return dest


def validate_artifact_id(artifact_id: str) -> str:
    if not _ARTIFACT_ID_RE.fullmatch(artifact_id or ''):
        raise UserFacingError('无效的导出文件标识')
    return artifact_id
