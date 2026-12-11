"""Jianying Pro / CapCut Desktop JSON draft renderer."""
from __future__ import annotations

import json
import sys
import time
import uuid
from typing import Any, Literal

from .ir import NleTimelineIR, _crop_transform_metrics, _sec_to_us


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
            ir.source_width,
            ir.source_height,
            ir.canvas_width,
            ir.canvas_height,
            ir.layout,
            sc.frame_mode,
            sc.crop_x,
        )
        tx = round(shift_ratio * 2.0, 4)
        video_segments.append(
            {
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
            }
        )

    text_materials: list[dict[str, Any]] = []
    subtitle_segments: list[dict[str, Any]] = []
    for cue in ir.cues:
        mat_id = str(uuid.uuid4()).upper()
        rich_content = json.dumps(
            {
                'text': cue.text,
                'styles': [
                    {
                        'fill': {'content': {'solid': {'color': [1.0, 1.0, 1.0]}}},
                        'font': {'id': '', 'path': ''},
                        'size': 8.0,
                        'range': [0, len(cue.text)],
                    }
                ],
            },
            ensure_ascii=False,
        )
        text_materials.append(
            {
                'id': mat_id,
                'type': 'subtitle',
                'content': rich_content,
                'alignment': 1,
                'font_size': 8.0,
                'text_color': '#FFFFFF',
                'text_alpha': 1.0,
                'border_color': '#000000',
                'border_width': 0.08,
            }
        )
        subtitle_segments.append(
            {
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
            }
        )

    title_segments: list[dict[str, Any]] = []
    if ir.title_lines:
        title_text = '\n'.join(ir.title_lines)
        t_mat_id = str(uuid.uuid4()).upper()
        rich_title = json.dumps(
            {
                'text': title_text,
                'styles': [
                    {
                        'fill': {'content': {'solid': {'color': [1.0, 0.9, 0.25]}}},
                        'font': {'id': '', 'path': ''},
                        'size': 11.0,
                        'range': [0, len(title_text)],
                    }
                ],
            },
            ensure_ascii=False,
        )
        text_materials.append(
            {
                'id': t_mat_id,
                'type': 'text',
                'content': rich_title,
                'alignment': 1,
                'font_size': 11.0,
                'text_color': '#FFE640',
                'text_alpha': 1.0,
            }
        )
        title_segments.append(
            {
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
            }
        )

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
        tracks.append(
            {
                'id': str(uuid.uuid4()).upper(),
                'type': 'text',
                'attribute': 0,
                'flag': 0,
                'segments': subtitle_segments,
            }
        )
    if title_segments:
        tracks.append(
            {
                'id': str(uuid.uuid4()).upper(),
                'type': 'text',
                'attribute': 0,
                'flag': 0,
                'segments': title_segments,
            }
        )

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
            'videos': [
                {
                    'id': video_mat_id,
                    'type': 'video',
                    'path': str(ir.source_path.resolve()),
                    'material_name': ir.source_path.name,
                    'width': ir.source_width,
                    'height': ir.source_height,
                    'duration': source_us,
                    'has_audio': ir.original_audio,
                }
            ],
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
                'value': [
                    {
                        'file_Path': str(ir.source_path.resolve()),
                        'duration': source_us,
                        'width': ir.source_width,
                        'height': ir.source_height,
                        'metetype': 'video',
                        'extra_info': ir.source_path.name,
                    }
                ],
            },
        ],
    }

    return {
        'draft_content.json': json.dumps(draft_content, ensure_ascii=False, indent=2) + '\n',
        'draft_meta_info.json': json.dumps(draft_meta, ensure_ascii=False, indent=2) + '\n',
    }
