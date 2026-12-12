"""FCP7 Premiere/Resolve XML, FCPXML v1.10, and CMX 3600 EDL renderers."""
from __future__ import annotations

import xml.etree.ElementTree as ET

from ..caption_layout import page_lines
from .ir import (
    NleTimelineIR,
    _crop_transform_metrics,
    _format_edl_frames,
    _path_to_fcp7_url,
    _pretty_xml,
    _sec_to_frames,
)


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

        rel_scale, shift_ratio = _crop_transform_metrics(
            ir.source_width,
            ir.source_height,
            ir.canvas_width,
            ir.canvas_height,
            ir.layout,
            sc.frame_mode,
            sc.crop_x,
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
    # Basic Title is unwrapped point text in a 1080-high Motion template. Scale
    # by aspect, not pixel resolution, and leave room for proportional glyphs.
    font_size = 54
    line_limit = max(1.0, 0.85 * 1080 * ir.canvas_width / ir.canvas_height / font_size)

    def rat(sec: float) -> str:
        frames = _sec_to_frames(sec, spec)
        return f'{frames * spec.frame_num}/{spec.frame_den}s'

    root = ET.Element('fcpxml', version='1.10')
    res = ET.SubElement(root, 'resources')
    ET.SubElement(
        res,
        'format',
        {
            'id': 'r1',
            'name': f'FFVideoFormat{ir.canvas_width}x{ir.canvas_height}p{spec.timebase}',
            'frameDuration': f'{spec.frame_num}/{spec.frame_den}s',
            'width': str(ir.canvas_width),
            'height': str(ir.canvas_height),
        },
    )
    asset = ET.SubElement(
        res,
        'asset',
        {
            'id': 'r2',
            'name': ir.source_path.name,
            'start': '0s',
            'duration': rat(ir.source_duration),
            'hasVideo': '1',
            'hasAudio': '1' if ir.original_audio else '0',
            'format': 'r1',
        },
    )
    ET.SubElement(asset, 'media-rep', {'kind': 'original-media', 'src': _path_to_fcp7_url(ir.source_path)})

    if ir.cues or ir.title_lines:
        ET.SubElement(
            res,
            'effect',
            {
                'id': 'r3',
                'name': 'Basic Title',
                'uid': '.../Titles.localized/Bumper:Opener.localized/Basic Title.localized/Basic Title.moti',
            },
        )

    lib = ET.SubElement(root, 'library')
    evt = ET.SubElement(lib, 'event', name='AutoClip Export')
    proj = ET.SubElement(evt, 'project', name=ir.title)
    seq = ET.SubElement(
        proj,
        'sequence',
        {
            'format': 'r1',
            'duration': rat(ir.total_duration),
            'tcStart': '0s',
            'tcFormat': 'NDF',
        },
    )
    spine = ET.SubElement(seq, 'spine')

    for sc in ir.scenes:
        clip = ET.SubElement(
            spine,
            'asset-clip',
            {
                'ref': 'r2',
                'name': f'{sc.index + 1}. {sc.label}',
                'offset': rat(sc.clip_start),
                'start': rat(sc.source_start),
                'duration': rat(sc.duration),
                'format': 'r1',
                'audioRole': 'dialogue',
            },
        )
        rel_scale, shift_ratio = _crop_transform_metrics(
            ir.source_width,
            ir.source_height,
            ir.canvas_width,
            ir.canvas_height,
            ir.layout,
            sc.frame_mode,
            sc.crop_x,
        )
        if abs(rel_scale - 1.0) > 0.005 or abs(shift_ratio) > 0.001:
            ET.SubElement(
                clip,
                'adjust-transform',
                {
                    'position': f'{shift_ratio * 100:.2f} 0',
                    'scale': f'{rel_scale:.4f} {rel_scale:.4f}',
                },
            )
        if not ir.original_audio:
            ET.SubElement(clip, 'adjust-volume', amount='-96dB')

        for cue in ir.cues:
            if cue.clip_start >= sc.clip_start - 0.02 and cue.clip_start < sc.clip_end:
                cue_dur = max(0.1, min(cue.clip_end, sc.clip_end) - cue.clip_start)
                local_offset = sc.source_start + max(0.0, cue.clip_start - sc.clip_start)
                tnode = ET.SubElement(
                    clip,
                    'title',
                    {
                        'ref': 'r3',
                        'lane': '1',
                        'name': f'Caption {cue.index}',
                        'offset': rat(local_offset),
                        'start': '0s',
                        'duration': rat(cue_dur),
                    },
                )
                text_el = ET.SubElement(tnode, 'text')
                # Preserve explicit (e.g. bilingual) breaks and the original SRT.
                wrapped = '\n'.join('\n'.join(page_lines(line, line_limit)) for line in cue.text.split('\n'))
                ET.SubElement(text_el, 'text-style', ref=f'ts-{cue.index}').text = wrapped
                tsd = ET.SubElement(tnode, 'text-style-def', id=f'ts-{cue.index}')
                ET.SubElement(tsd, 'text-style', {'font': 'PingFang SC', 'fontSize': str(font_size), 'alignment': 'center'})

        ET.SubElement(
            clip,
            'marker',
            {
                'start': rat(sc.source_start),
                'duration': rat(0.1),
                'value': sc.label,
            },
        )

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
