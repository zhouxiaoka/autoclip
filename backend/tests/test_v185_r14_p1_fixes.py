"""Regression & real-FFmpeg E2E tests for Grok Round 14 P1 fixes (v1.8.5):
- P1-1: visual-promo / visual-highlight default subtitles ON even when framing='speaker' (or None),
        while preserving burned_subtitles / full_frame_captions, silent clips, and user opt-outs.
- P1-2A: infographic `_standalone` allows years/decimals/ratios (`2025`, `3.5`, `10:1`, `1,000`),
         Tier 1 trims dangling trailing connectors, Tier 2 injects offending label & previous JSON.
- P1-2B: `_extract_source_cues` ignores non-overlapping packaging cues & falls back to SRT;
         `ink_bridge` splits `no_cues` from `disabled`.
- P1-2C: landscape `group` roundtable shots with speech unlock cutaway windows on `editorial_landscape`.
- P1-2D: real FFmpeg E2E Smart Splice on both 9:16 (1080x1920) and 16:9 (1920x1080) with 1.8s outro.
"""
from __future__ import annotations

from dataclasses import asdict
import json
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.services.studio import jobs as _studio_jobs  # noqa: F401 - initialize facade first
from backend.services.studio.automotion import infographic as am
from backend.services.studio.automotion.ink_bridge import prepare_ink_cutaways
from backend.services.studio.automotion.smart_splice import SpliceCutaway, smart_splice_cutaways
from backend.services.studio.framing_parts.shot_solver import ShotFramingState
from backend.services.studio.jobs_parts.automotion_beta import (
    _extract_source_cues,
    _resolve_variant_template_id,
)
from backend.services.studio.jobs_parts.content_analysis import _apply_strategy
from backend.services.studio.models import Scene


# ── P1-1: speaker framing + visual-promo default subtitles ───────────────────

def test_p1_1_speaker_visual_promo_enables_subtitles_when_speech_srt_exists():
    """clean_head.mp4 (framing='speaker', origin='visual-promo') with valid SRT enables subtitles by default."""
    draft = {
        'id': 'draft-clean-head-1',
        'title': '玩法挑战版',
        'hook': '试试这个流程',
        'scenes': [{'id': 's1', 'start': 0.0, 'end': 10.0}],
        'language': 'zh',
        'aspect': 'portrait',
        'layout': 'crop',
        'subtitles': False,
        'origin': 'visual-promo',
        'packaging': {
            'template': 'interview_zh',
            'audience_language': 'zh',
            'title_lines': ['玩法挑战版'],
            'cues': [{'start': 0.5, 'end': 4.0, 'text': '今天聊聊怎么把流程跑通'}],
            'captions_enabled': False,
        },
    }
    out = _apply_strategy(
        draft,
        'douyin',
        burned_subtitles=False,
        output_captions=True,
        framing='speaker',
        has_speech_subtitles=True,
    )
    assert out.subtitles is True
    assert out.packaging is not None and out.packaging.captions_enabled is True

    # framing=None also enables subtitles for untouched visual-highlight with speech
    out_none = _apply_strategy(
        {**draft, 'origin': 'visual-highlight'},
        'douyin',
        burned_subtitles=False,
        output_captions=True,
        framing=None,
        has_speech_subtitles=True,
    )
    assert out_none.subtitles is True

    # Burned subtitles / full_frame_captions still strictly stays subtitles=False
    out_burned = _apply_strategy(
        draft,
        'douyin',
        burned_subtitles=True,
        output_captions=True,
        framing='full_frame_captions',
        has_speech_subtitles=True,
    )
    assert out_burned.subtitles is False

    # Pure silent clip stays subtitles=False
    out_silent = _apply_strategy(
        draft,
        'douyin',
        burned_subtitles=False,
        output_captions=True,
        framing='speaker',
        has_speech_subtitles=False,
    )
    assert out_silent.subtitles is False


# ── P1-2A: incomplete_label + Tier 1 trim + Tier 2 feedback-aware repair ─────

def test_p1_2a_standalone_accepts_years_decimals_ratios_and_rejects_list_markers():
    for ok_label in ('2025', '1999', '3.5', '10:1', '1,000', '98%', 'Cursor IDE'):
        am._standalone(ok_label)
    for bad_label in ('1', '2', 'step 1', '第1步', '这个', 'this', 'scale to'):
        with pytest.raises(ValueError, match='incomplete_label'):
            am._standalone(bad_label)


def _sample_clip(*, aspect: str = 'portrait', people_count: str = 'solo', template_id: str = 'editorial') -> dict:
    w, h = (1080, 1920) if aspect == 'portrait' else (1920, 1080)
    return {
        'base': {
            'revision': 'r14-test-rev',
            'aspect': aspect,
            'width': w,
            'height': h,
            'fps_num': 30,
            'fps_den': 1,
            'frames': 600,  # 20s
            'stage': 'layered',
            'capabilities': ['live', 'cutaway'],
            'plate_ref': 'plate_r14',
            'matte_ref': None,
            'caption_owner': 'html_template',
            'caption_enabled': True,
            'motion_allowed': True,
            'locked_template': template_id,
            'timing': 'cue',
        },
        'scenes': [
            Scene(
                id='s1',
                start=0.0,
                end=20.0,
                shot_states=[
                    asdict(
                        ShotFramingState(
                            people_count,
                            'medium',
                            'establishing' if aspect == 'landscape' else 'speaking',
                            'high' if people_count == 'solo' else 'medium',
                            0.0,
                            20.0,
                        )
                    )
                ],
            )
        ],
        'source_cues': [
            {'start': 0.5, 'end': 3.2, 'text': 'Opening lead sentence.'},
            {'start': 3.5, 'end': 5.2, 'text': 'In 2025 teams scale to 10x output quickly.'},
            {'start': 5.3, 'end': 8.5, 'text': 'Reliability beats cleverness when shipping agents.'},
            {'start': 10.0, 'end': 15.5, 'text': 'Latency dropped from 3.5 seconds to 0.4 seconds.'},
        ],
        'template_id': template_id,
        'template_digest': 'a' * 64,
        'language': 'en',
        'clip_title': 'R14 Test',
        'llm_policy': {'max_calls': 2, 'timeout_s': 20.0, 'allow_cloud_llm': True},
    }


def test_p1_2a_tier1_trims_trailing_connector_and_tier2_passes_offending_label():
    # Tier 1: trailing connector "scale to" trimmed to "scale" on first call (no retry needed)
    clip = _sample_clip()
    calls_t1 = []

    def llm_t1(prompt, data, *, timeout_s=20.0):
        calls_t1.append(prompt)
        w_id = next(iter(data['windows']))
        return {
            'scenes': [
                {
                    'window': w_id,
                    'kind': 'contrast',
                    'relation': 'pair',
                    'axis': 'horizontal',
                    'sweep': 'inward',
                    'curvature': 0.1,
                    'emphasis': 1,
                    'reason': 'Contrast',
                    'beats': [
                        {'cue': 'q1', 'label': 'scale to'},
                        {'cue': 'q2', 'label': 'Reliability'},
                    ],
                }
            ]
        }

    prep1 = prepare_ink_cutaways(clip, None, llm_t1)
    assert prep1.receipt.status == 'enhanced'
    assert prep1.receipt.repair_attempted is True
    assert prep1.receipt.repair_succeeded is True
    assert len(calls_t1) == 1

    # Tier 2: unfixable label "this" fails call #1 -> call #2 receives offending label + previous JSON and succeeds
    prompts_t2: list[str] = []

    def llm_t2(prompt, data, *, timeout_s=20.0):
        prompts_t2.append(prompt)
        w_id = next(iter(data['windows']))
        if len(prompts_t2) == 1:
            return {
                'scenes': [
                    {
                        'window': w_id,
                        'kind': 'contrast',
                        'relation': 'pair',
                        'emphasis': 1,
                        'beats': [
                            {'cue': 'q1', 'label': 'this'},
                            {'cue': 'q2', 'label': 'Reliability'},
                        ],
                    }
                ]
            }
        return {
            'scenes': [
                {
                    'window': w_id,
                    'kind': 'contrast',
                    'relation': 'pair',
                    'axis': 'horizontal',
                    'sweep': 'inward',
                    'curvature': 0.1,
                    'emphasis': 1,
                    'reason': 'Contrast',
                    'beats': [
                        {'cue': 'q1', 'label': '10x output'},
                        {'cue': 'q2', 'label': 'Reliability'},
                    ],
                }
            ]
        }

    prep2 = prepare_ink_cutaways(clip, None, llm_t2)
    assert prep2.receipt.status == 'enhanced'
    assert prep2.receipt.repair_attempted is True
    assert prep2.receipt.repair_succeeded is True
    assert len(prompts_t2) == 2
    assert "Offending label: 'this'" in prompts_t2[1]
    assert 'Previous rejected JSON:' in prompts_t2[1]


# ── P1-2B: _extract_source_cues overlap guard & no_cues split from disabled ──

def test_p1_2b_extract_source_cues_falls_back_when_packaging_cues_do_not_overlap(monkeypatch):
    """Non-overlapping packaging.cues on a late clip slice [97.9, 120.0] must fall back to SRT, not yield empty cues."""
    from backend.services import publish_export

    monkeypatch.setattr(
        publish_export,
        '_load_srt_entries',
        lambda _pid: [
            {'start_time': '00:01:38,500', 'end_time': '00:01:44,000', 'text': 'Later slice speech cue.'},
        ],
    )
    draft = SimpleNamespace(
        scenes=[SimpleNamespace(start=97.9, end=120.0)],
        packaging=SimpleNamespace(
            cues=[SimpleNamespace(start=0.5, end=3.5, text='Relative timestamp outside scene')]
        ),
    )
    cues = _extract_source_cues('proj-r14', draft)
    assert len(cues) == 1
    assert cues[0]['text'] == 'Later slice speech cue.'
    assert 98.0 <= cues[0]['start'] <= 99.0


def test_p1_2b_empty_cues_reports_no_cues_instead_of_disabled():
    clip = _sample_clip()
    clip['source_cues'] = []
    prep = prepare_ink_cutaways(clip, None, lambda *a, **kw: {'scenes': []})
    assert prep.receipt.status == 'kept_live'
    assert prep.receipt.reason == 'no_cues'
    assert prep.receipt.detail_reason == 'no_overlapping_cues'


# ── P1-2C: landscape group roundtable unlock + template mapping ──────────────

def test_p1_2c_landscape_group_roundtable_unlocks_enhanced_window():
    assert _resolve_variant_template_id({'html_template': 'roundtable_air_16x9'}, None, 'landscape') == 'editorial_landscape'
    assert _resolve_variant_template_id({'html_template': 'silicon_briefing_16x9'}, None, 'landscape') == 'editorial_landscape'

    clip = _sample_clip(aspect='landscape', people_count='group', template_id='editorial_landscape')

    def llm_ok(prompt, data, *, timeout_s=20.0):
        w_id = next(iter(data['windows']))
        return {
            'scenes': [
                {
                    'window': w_id,
                    'kind': 'contrast',
                    'relation': 'pair',
                    'axis': 'horizontal',
                    'sweep': 'inward',
                    'curvature': 0.1,
                    'emphasis': 1,
                    'reason': 'Contrast',
                    'beats': [
                        {'cue': 'q1', 'label': '10x output'},
                        {'cue': 'q2', 'label': 'Reliability'},
                    ],
                }
            ]
        }

    prep = prepare_ink_cutaways(clip, None, llm_ok)
    assert prep.receipt.status == 'enhanced'
    assert prep.receipt.template_id == 'editorial_landscape'
    assert len(prep.windows) == 1


# ── P1-2D: real FFmpeg E2E Smart Splice on 9:16 and 16:9 with 1.8s outro ────

def _make_h264_aac_clip(path: Path, width: int, height: int, duration_s: float, color: str) -> None:
    subprocess.run(
        [
            'ffmpeg', '-y', '-loglevel', 'error',
            '-f', 'lavfi', '-i', f'color=c={color}:s={width}x{height}:r=30:d={duration_s}',
            '-f', 'lavfi', '-i', f'sine=frequency=440:sample_rate=48000:duration={duration_s}',
            '-c:v', 'libx264', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p', '-g', '30',
            '-c:a', 'aac', '-ac', '2', '-ar', '48000',
            '-shortest', str(path),
        ],
        check=True,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding='utf-8',
        errors='replace',
    )


def _ffprobe_info(path: Path) -> dict:
    proc = subprocess.run(
        [
            'ffprobe', '-v', 'error',
            '-show_entries', 'stream=codec_type,width,height,sample_aspect_ratio,channels',
            '-show_entries', 'format=duration',
            '-of', 'json', str(path),
        ],
        check=True,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding='utf-8',
        errors='replace',
    )
    return json.loads(proc.stdout)


@pytest.mark.parametrize(('aspect', 'width', 'height'), [('portrait', 1080, 1920), ('landscape', 1920, 1080)])
def test_p1_2d_real_ffmpeg_smart_splice_preserves_resolution_sar_audio_and_outro(tmp_path: Path, aspect: str, width: int, height: int):
    if not shutil.which('ffmpeg') or not shutil.which('ffprobe'):
        pytest.skip('ffmpeg/ffprobe unavailable')

    orig = tmp_path / f'orig_{aspect}.mp4'
    cutaway = tmp_path / f'cutaway_{aspect}.mp4'
    out = tmp_path / f'enhanced_{aspect}.mp4'
    # 10.0s content + 1.8s brand outro = 11.8s total
    _make_h264_aac_clip(orig, width, height, 11.8, 'navy')
    _make_h264_aac_clip(cutaway, width, height, 3.0, 'crimson')

    res = smart_splice_cutaways(
        orig,
        [SpliceCutaway(start_sec=3.0, end_sec=6.0, video_path=cutaway)],
        out,
        outro_seconds=1.8,
    )
    assert res.applied is True
    assert res.splice_mode == 'smart_concat'
    assert out.is_file() and out.stat().st_size > 0

    info = _ffprobe_info(out)
    v_streams = [s for s in info['streams'] if s.get('codec_type') == 'video']
    a_streams = [s for s in info['streams'] if s.get('codec_type') == 'audio']
    assert len(v_streams) == 1
    assert v_streams[0]['width'] == width and v_streams[0]['height'] == height
    assert v_streams[0].get('sample_aspect_ratio') in ('1:1', None)
    assert len(a_streams) == 1 and a_streams[0]['channels'] == 2
    out_dur = float(info['format']['duration'])
    assert abs(out_dur - 11.8) <= 0.25, f'Expected ~11.8s (including 1.8s outro), got {out_dur}'


# ── CodeRabbit PR #1504 follow-up regressions ─────────────────────────────────

def test_cr_large_ordinals_rejected_and_bare_decimals_require_unit_boundary():
    from backend.services.studio.automotion.infographic import _check_quote, _is_standalone_text

    for marker in ('100th', '101st', '100步'):
        assert _is_standalone_text(marker) is False
    for metric in ('2025', '1,000', '3.5', '10:1'):
        assert _is_standalone_text(metric) is True

    # Bare decimal/comma numbers before a unit must still fail with missing_unit.
    with pytest.raises(ValueError, match='missing_unit'):
        _check_quote('3.5', 'latency is 3.5 seconds.', '', 'Latency is 3.5 seconds.')
    with pytest.raises(ValueError, match='missing_unit'):
        _check_quote('1,000', 'reached 1,000 users today.', '', 'Reached 1,000 users today.')
    # Dimensionless bare decimal followed by punctuation passes.
    _check_quote('3.5', 'score is 3.5.', '', 'Score is 3.5.')


def test_cr_repair_ignores_stale_failure_context_with_different_code(monkeypatch):
    from backend.services.studio.automotion import infographic as am_info

    prompts_seen: list[str] = []
    call_idx = {'n': 0}

    def llm_fn(prompt, data, *, timeout_s=20.0):
        prompts_seen.append(prompt)
        call_idx['n'] += 1
        w_id = next(iter(data['windows']))
        if call_idx['n'] == 1:
            # Seed a stale incomplete_label context, then return a scene that fails missing_quote.
            am_info._record_failure('incomplete_label', 'STALE_LABEL')
            return {
                'scenes': [
                    {
                        'window': w_id,
                        'kind': 'contrast',
                        'relation': 'pair',
                        'axis': 'horizontal',
                        'sweep': 'inward',
                        'curvature': 0.1,
                        'emphasis': 1,
                        'reason': 'Contrast',
                        'beats': [
                            {'cue': 'q1', 'label': 'Not In Transcript'},
                            {'cue': 'q2', 'label': 'Reliability'},
                        ],
                    }
                ]
            }
        return {
            'scenes': [
                {
                    'window': w_id,
                    'kind': 'contrast',
                    'relation': 'pair',
                    'axis': 'horizontal',
                    'sweep': 'inward',
                    'curvature': 0.1,
                    'emphasis': 1,
                    'reason': 'Contrast',
                    'beats': [
                        {'cue': 'q1', 'label': '10x output'},
                        {'cue': 'q2', 'label': 'Reliability'},
                    ],
                }
            ]
        }

    clip = _sample_clip()
    prep = prepare_ink_cutaways(clip, None, llm_fn)
    assert prep.receipt.status == 'enhanced'
    assert len(prompts_seen) == 2
    assert 'STALE_LABEL' not in prompts_seen[1]


def test_cr_extract_source_cues_skips_invalid_srt_and_trims_to_scene(monkeypatch):
    from backend.services import publish_export

    monkeypatch.setattr(
        publish_export,
        '_load_srt_entries',
        lambda _pid: [
            {'start_time': 'not-a-timestamp', 'end_time': '00:01:40,000', 'text': 'Bad row'},
            {'start_time': '00:01:36,000', 'end_time': '00:01:42,000', 'text': 'Before boundary inside scene text'},
        ],
    )
    draft = SimpleNamespace(
        scenes=[SimpleNamespace(start=98.0, end=120.0)],
        packaging=None,
    )
    cues = _extract_source_cues('proj-r14', draft)
    assert len(cues) == 1
    assert cues[0]['start'] == pytest.approx(98.0)
    assert cues[0]['end'] == pytest.approx(102.0)
    assert cues[0]['text']
    assert len(cues[0]['text']) < len('Before boundary inside scene text')
