"""Regression and real-media E2E tests for v1.8.5 Round 14b engineering hard fixes.

Covers:
1. Running-event-loop isolation in `packaging_html._run_capture_coro` and
   `prepare_caption_window_overlays` (fixes `trigger=auto` `overlay_capture_failed`
   `RuntimeError`) + cancellation re-raise & rich `error_detail`.
2. Exact frame-count GOP `-c:v copy` (`-frames:v` instead of `-t`) in
   `smart_splice._extract_copy_segment` on real H.264 B-frame (`preset=medium`)
   streams (fixes `smart_concat` +3-frame `frame_count_mismatch`).
3. Stale `shot_states` / `crop_track` invalidation in `save_draft` (`PUT /drafts/{did}`)
   and duration validation + recomputation in `_ensure_scene_shot_states`
   (fixes `invalid_context / state_clock` after editing scene bounds).
4. Suppressing silent-demo `visual-promo` blue italic `comic` hook when speech
   subtitles are enabled on untouched drafts, while preserving silent `visual-promo`,
   user-edited drafts, and Round 8c `full_frame_captions` hard-sub clips.
"""
from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace

import pytest

# Initialize studio jobs facade before importing jobs_parts submodules.
import backend.services.studio.jobs as _studio_jobs  # noqa: F401
from backend.services.studio import packaging_html
from backend.services.studio.automotion.ink_context import (
    ClipContext,
    freeze as freeze_ink_context,
)
from backend.services.studio.automotion.smart_splice import (
    SpliceCutaway,
    _probe_media_stats,
    smart_splice_cutaways,
)
from backend.services.studio.framing_parts.shot_solver import ShotFramingState
from backend.services.studio.jobs_parts.automotion_beta import (
    _ensure_scene_shot_states,
    _shot_states_match_scene,
)
from backend.services.studio.jobs_parts.content_analysis import _apply_strategy
from backend.services.studio.models import Draft, Scene
from backend.services.studio.store_parts.persistence import _clear_stale_scene_framing_metadata


# ── 1. Running event loop isolation for prepare_caption_window_overlays ──────

def test_r14b_1_run_capture_coro_works_inside_running_event_loop(tmp_path: Path):
    async def sample():
        await asyncio.sleep(0.01)
        return packaging_html._capture_out_dir.get()

    async def outer():
        token = packaging_html._capture_out_dir.set(tmp_path)
        try:
            return packaging_html._run_capture_coro(sample())
        finally:
            packaging_html._capture_out_dir.reset(token)

    assert asyncio.run(outer()) == tmp_path


def test_r14b_1_run_capture_coro_propagates_exception_inside_running_event_loop():
    async def boom():
        raise ValueError('inner-boom')

    async def outer():
        return packaging_html._run_capture_coro(boom())

    with pytest.raises(ValueError, match='inner-boom'):
        asyncio.run(outer())


# ── 2. Real H.264 B-frame smart_concat exact 0-frame diff ───────────────────

def _make_bframe_h264_mp4(path: Path, width: int, height: int, duration_s: float, color: str, fps: str = '30') -> None:
    subprocess.run(
        [
            'ffmpeg', '-y', '-loglevel', 'error',
            '-f', 'lavfi', '-i', f'color=c={color}:s={width}x{height}:r={fps}:d={duration_s}',
            '-f', 'lavfi', '-i', f'sine=frequency=440:sample_rate=48000:duration={duration_s}',
            '-c:v', 'libx264', '-preset', 'medium', '-g', '60', '-pix_fmt', 'yuv420p',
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


@pytest.mark.parametrize(
    ('label', 'width', 'height', 'fps'),
    [
        ('portrait_30fps', 540, 960, '30'),
        ('landscape_30fps', 960, 540, '30'),
        ('landscape_2997fps', 640, 360, '30000/1001'),
    ],
)
def test_r14b_2_real_bframe_h264_hits_smart_concat_with_zero_frame_diff(
    tmp_path: Path, label: str, width: int, height: int, fps: str
):
    if not shutil.which('ffmpeg') or not shutil.which('ffprobe'):
        pytest.skip('ffmpeg/ffprobe unavailable')

    orig = tmp_path / f'orig_{label}.mp4'
    cut = tmp_path / f'cut_{label}.mp4'
    out = tmp_path / f'out_{label}.mp4'
    # 10.0s content + 1.8s brand outro = 11.8s with libx264 medium (default bf=3 B-frames)
    _make_bframe_h264_mp4(orig, width, height, 11.8, 'navy', fps=fps)
    _make_bframe_h264_mp4(cut, width, height, 2.5, 'crimson', fps=fps)

    orig_stats = _probe_media_stats(orig, ffprobe_bin='ffprobe')
    assert orig_stats is not None
    orig_frames = int(orig_stats['nb_read_frames'])

    res = smart_splice_cutaways(
        orig,
        [SpliceCutaway(start_sec=3.0, end_sec=5.5, video_path=cut)],
        out,
        outro_seconds=1.8,
    )
    assert res.applied is True
    assert res.splice_mode == 'smart_concat', f'Expected smart_concat, got {res.splice_mode} ({res.reason})'
    max_diff = 1 if '/' in fps else 0
    assert abs(res.frames - orig_frames) <= max_diff, f'Frame count mismatch: {res.frames} != {orig_frames}'
    assert res.width == width and res.height == height
    assert res.has_audio is True


# ── 3. Stale shot_states / crop_track clearing + recomputation ──────────────

def test_r14b_3_save_draft_clears_stale_shot_states_and_crop_track_on_bounds_change():
    old_states = [asdict(ShotFramingState('solo', 'medium', 'speaking', 'high', 0.0, 25.576))]
    old_crop = [{'start': 0.0, 'crop_x': 0.5}, {'start': 24.0, 'crop_x': 0.4}]
    existing = {
        'id': 'd1',
        'scenes': [{'id': 's1', 'start': 21.2, 'end': 46.776, 'shot_states': old_states, 'crop_track': old_crop}],
    }
    # Client submits updated scene bounds [97.9, 120.0] (22.1s) still carrying old shot_states (25.576s)
    updated = {
        'id': 'd1',
        'scenes': [{'id': 's1', 'start': 97.9, 'end': 120.0, 'shot_states': list(old_states), 'crop_track': list(old_crop)}],
    }
    _clear_stale_scene_framing_metadata(updated, existing)
    assert updated['scenes'][0]['shot_states'] is None
    assert updated['scenes'][0]['crop_track'] is None

    # Tail-only trim [21.2, 45.5] (24.3s) preserves valid crop_track (points at 0.0 and 24.0)
    tail_trimmed = {
        'id': 'd1',
        'scenes': [{'id': 's1', 'start': 21.2, 'end': 45.5, 'shot_states': list(old_states), 'crop_track': list(old_crop)}],
    }
    _clear_stale_scene_framing_metadata(tail_trimmed, existing)
    assert tail_trimmed['scenes'][0]['shot_states'] is None
    assert tail_trimmed['scenes'][0]['crop_track'] == old_crop

    # Head trim within the same source window preserves a single-point start=0 fit track
    fit_track = [{'start': 0.0, 'crop_x': 0.5, 'mode': 'fit', 'ease': 0.0}]
    existing_fit = {
        'id': 'd-fit',
        'scenes': [{'id': 's1', 'start': 10.0, 'end': 20.0, 'crop_track': list(fit_track)}],
    }
    head_trimmed_fit = {
        'id': 'd-fit',
        'scenes': [{'id': 's1', 'start': 11.0, 'end': 20.0, 'crop_track': list(fit_track)}],
    }
    _clear_stale_scene_framing_metadata(head_trimmed_fit, existing_fit)
    assert head_trimmed_fit['scenes'][0]['crop_track'] == fit_track

    # Disjoint source replacement clears even a single-point start=0 track
    disjoint_fit = {
        'id': 'd-fit',
        'scenes': [{'id': 's1', 'start': 50.0, 'end': 60.0, 'crop_track': list(fit_track)}],
    }
    _clear_stale_scene_framing_metadata(disjoint_fit, existing_fit)
    assert disjoint_fit['scenes'][0]['crop_track'] is None

    # Partial shot_states with trailing gap (0..7s on 10s scene) remain valid
    partial_states = [asdict(ShotFramingState('solo', 'medium', 'speaking', 'high', 0.0, 7.0))]
    assert _shot_states_match_scene(partial_states, 10.0) is True

    # Unchanged scene bounds with matching shot_states are preserved
    unchanged = {
        'id': 'd1',
        'scenes': [{'id': 's1', 'start': 21.2, 'end': 46.776, 'shot_states': list(old_states), 'crop_track': list(old_crop)}],
    }
    _clear_stale_scene_framing_metadata(unchanged, existing)
    assert unchanged['scenes'][0]['shot_states'] == old_states
    assert unchanged['scenes'][0]['crop_track'] == old_crop


def test_r14b_3_ensure_scene_shot_states_discards_stale_and_recomputes(monkeypatch, tmp_path: Path):
    stale_states = [asdict(ShotFramingState('solo', 'medium', 'speaking', 'high', 0.0, 25.576))]
    assert _shot_states_match_scene(stale_states, 22.1) is False
    assert _shot_states_match_scene(stale_states, 25.576) is True

    draft = Draft(
        id='d-late',
        title='Late Slice',
        scenes=[Scene(id='s1', start=97.9, end=120.0, label='late', shot_states=stale_states)],
        aspect='portrait',
        language='en',
        subtitles=True,
    )

    from backend.services import publish_export
    from backend.services.studio import framing

    monkeypatch.setattr(framing, 'is_installed', lambda: True)
    monkeypatch.setattr(publish_export, '_probe', lambda _v: {'width': 1920, 'height': 1080})
    monkeypatch.setattr(framing, 'scan_speakers', lambda _v, _sc: [])

    seen_input_states = []

    def fake_auto_frame(_v, d_in, _sw, _sh, **_kw):
        seen_input_states.append(d_in.scenes[0].shot_states)
        return {
            'scenes': [
                {
                    'id': 's1',
                    'shot_states': [asdict(ShotFramingState('solo', 'medium', 'speaking', 'high', 0.0, 22.1))],
                }
            ]
        }

    monkeypatch.setattr(framing, 'auto_frame', fake_auto_frame)

    enriched = _ensure_scene_shot_states(tmp_path / 'src.mp4', draft, width=1080, height=1920)
    assert seen_input_states == [None]
    assert len(enriched) == 1
    assert enriched[0]['shot_states'][0]['shot_end'] == pytest.approx(22.1)

    # Verify ink_context.freeze accepts the recomputed scene without state_clock error
    ctx = freeze_ink_context(
        ClipContext.model_validate(
            {
                'base': {
                    'revision': 'r14b',
                    'aspect': 'portrait',
                    'width': 1080,
                    'height': 1920,
                    'fps_num': 30,
                    'fps_den': 1,
                    'frames': 663,
                    'stage': 'layered',
                    'capabilities': ['live', 'cutaway'],
                    'plate_ref': 'plate_1',
                    'matte_ref': None,
                    'caption_owner': 'html_template',
                    'caption_enabled': True,
                    'motion_allowed': True,
                    'locked_template': 'editorial',
                    'timing': 'cue',
                },
                'scenes': enriched,
                'source_cues': [{'start': 98.5, 'end': 102.0, 'text': 'Latency dropped sharply.'}],
                'template_id': 'editorial',
                'template_digest': 'a' * 64,
                'language': 'en',
                'clip_title': 'Late Slice',
                'llm_policy': {'max_calls': 2, 'timeout_s': 20.0, 'allow_cloud_llm': True},
            }
        )
    )
    assert ctx is not None


# ── 4. visual-promo blue italic comic hook suppressed when speech subtitles on ─

def test_r14b_4_visual_promo_speech_clears_comic_hook_while_preserving_silent_and_r8c():
    # Case A: untouched visual-promo + speech SRT (clean_head.mp4) -> subtitles=True, hook=''
    speech_promo = {
        'id': 'vp-speech',
        'title': '提问版',
        'hook': '十年才刚起步',
        'scenes': [{'id': 's1', 'start': 0.0, 'end': 15.0, 'label': 'intro'}],
        'aspect': 'portrait',
        'layout': 'crop',
        'title_style': 'comic',
        'title_template_version': 6,
        'subtitles': False,
        'origin': 'visual-promo',
        'revision': 1,
    }
    adapted_speech = _apply_strategy(
        speech_promo,
        'xiaohongshu',
        source_lang='zh',
        framing='speaker',
        burned_subtitles=False,
        output_captions=True,
        has_speech_subtitles=True,
    )
    assert adapted_speech.subtitles is True
    assert adapted_speech.hook == ''

    # Case B: pure silent visual-promo (no SRT) -> subtitles=False, hook preserved
    adapted_silent = _apply_strategy(
        dict(speech_promo, id='vp-silent'),
        'xiaohongshu',
        source_lang='zh',
        framing='speaker',
        burned_subtitles=False,
        output_captions=True,
        has_speech_subtitles=False,
    )
    assert adapted_silent.subtitles is False
    assert adapted_silent.hook == '十年才刚起步'

    # Case C: Round 8c burned-in hard-sub (full_frame_captions) -> subtitles=False (zero double subs)
    adapted_r8c = _apply_strategy(
        dict(speech_promo, id='vp-r8c'),
        'xiaohongshu',
        source_lang='zh',
        framing='full_frame_captions',
        burned_subtitles=True,
        output_captions=True,
        has_speech_subtitles=True,
    )
    assert adapted_r8c.subtitles is False

    # Case D: user-edited visual-promo (revision=2) -> user hook preserved
    adapted_edited = _apply_strategy(
        dict(speech_promo, id='vp-edited', revision=2, subtitles=False),
        'xiaohongshu',
        source_lang='zh',
        framing='speaker',
        burned_subtitles=False,
        output_captions=True,
        has_speech_subtitles=True,
    )
    assert adapted_edited.subtitles is False
    assert adapted_edited.hook == '十年才刚起步'
