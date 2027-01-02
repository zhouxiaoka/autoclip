"""Regression suite for Axe 3B: 'Never Come Home Empty-Handed' ultimate fallback chain."""
from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest

from backend.core.failure_attribution import ModelResponseInvalid
from backend.pipeline import clip_finder, local_fallback_slicer
from backend.pipeline.failures import PipelineFailure, empty_timeline_failure
from backend.pipeline.quality import to_srt_time
from backend.services.studio import jobs, models


def _build_srt_entries(count: int = 80, step_sec: float = 4.0) -> list[dict]:
    entries = []
    t = 0.0
    for i in range(count):
        # Insert natural 1.8s pause every 15 cues and hook punctuation on selected blocks.
        if i > 0 and i % 15 == 0:
            t += 1.8
        hook = '为什么这个核心关键点决定成败？' if (i // 15) == 2 else f'今天分享第 {i + 1} 个实用技巧。'
        entries.append({
            'index': i + 1,
            'start_time': to_srt_time(t),
            'end_time': to_srt_time(t + step_sec - 0.2),
            'text': hook,
        })
        t += step_sec
    return entries


def _write_srt(path, entries):
    blocks = [f"{e['index']}\n{e['start_time']} --> {e['end_time']}\n{e['text']}\n" for e in entries]
    path.write_text('\n'.join(blocks) + '\n', encoding='utf-8')


def test_local_fallback_slicer_produces_tagged_clips_with_audio_energy(monkeypatch, tmp_path):
    entries = _build_srt_entries(80, step_sec=4.0)
    # Mock FFmpeg RMS timeline giving higher energy to the middle segment.
    monkeypatch.setattr(
        local_fallback_slicer,
        '_probe_audio_rms_timeline',
        lambda _video: [(float(sec), -10.0 if 100 <= sec <= 220 else -28.0) for sec in range(0, 360, 5)],
    )
    clips = local_fallback_slicer.slice_locally(entries, video_path=tmp_path / 'fake.mp4', metadata_dir=tmp_path)
    assert clips
    assert all(c['score_source'] == 'local_fallback' for c in clips)
    assert all(c['fallback_origin'] == 'local_quick_cut' for c in clips)
    assert all(c['generated_title'] and c['start_time'] and c['end_time'] for c in clips)
    assert (tmp_path / 'step4_titles.json').is_file()
    saved = json.loads((tmp_path / 'step4_titles.json').read_text(encoding='utf-8'))
    assert len(saved) == len(clips)


@pytest.mark.parametrize('mark', ['.', '؟', '۔', '।', '॥'])
def test_local_fallback_segments_prefer_a_row_that_ends_a_sentence(mark):
    rows = [{'start': i * 4.0, 'end': i * 4.0 + 4.0, 'text': 'word'} for i in range(20)]
    rows[8]['text'] = f'word{mark}'  # one row before the target length, which has no sentence end
    segments = local_fallback_slicer._segment_rows(rows, min_sec=20, target_lo=30, target_hi=50, max_sec=60)
    assert segments[0] == (0, 8)


def test_local_fallback_slicer_handles_short_video_without_ffmpeg():
    entries = _build_srt_entries(6, step_sec=4.0)
    clips = local_fallback_slicer.slice_locally(entries, video_path=None)
    assert len(clips) == 1
    assert clips[0]['fallback_origin'] == 'local_quick_cut'
    assert clips[0]['start_time'] == entries[0]['start_time']


def test_clip_finder_switches_to_minimal_prompt_on_format_retry():
    seen_prompts: list[str] = []

    def flaky_model(prompt, data):
        seen_prompts.append(prompt)
        if len(seen_prompts) == 1:
            return {'garbage': 'not clips'}
        return {'clips': [{'start': 0, 'end': 25, 'title': '极简重试成功', 'reason': '亮点清晰', 'score': 0.85}]}

    entries = _build_srt_entries(40, step_sec=4.0)
    clips = clip_finder.find_clips(entries, flaky_model, threshold=0.7)
    assert len(seen_prompts) == 2
    assert len(seen_prompts[1]) < len(seen_prompts[0])
    assert clips[0]['generated_title'] == '极简重试成功'


def test_adapter_clips_only_rescues_llm_invalid_response_with_local_slicer(monkeypatch, tmp_path):
    from backend.services import simple_pipeline_adapter as mod

    monkeypatch.setenv('AUTOCLIP_DATA_DIR', str(tmp_path))
    monkeypatch.setenv('AUTOCLIP_APP_DIR', str(tmp_path))
    fake_mgr = SimpleNamespace(
        current_provider=object(),
        has_available_provider=lambda: True,
        get_current_provider_info=lambda: {'available': True, 'display_name': 'Ollama', 'model': 'qwen2.5:3b'},
    )
    monkeypatch.setattr('backend.core.llm_manager.get_llm_manager', lambda: fake_mgr)

    video = tmp_path / 'in.mp4'
    video.write_bytes(b'00')
    srt = tmp_path / 'in.srt'
    _write_srt(srt, _build_srt_entries(50, step_sec=4.0))

    monkeypatch.setattr(mod.SimplePipelineAdapter, '_find_clips_in_one_pass', lambda *a, **k: None)
    monkeypatch.setattr(mod, 'run_step1_outline', lambda *a, **k: [{'title': 't1'}])
    monkeypatch.setattr(mod, 'run_step2_timeline', lambda *a, **k: (_ for _ in ()).throw(empty_timeline_failure(1)))
    monkeypatch.setattr(local_fallback_slicer, '_probe_audio_rms_timeline', lambda _v: [])

    adapter = mod.SimplePipelineAdapter(project_id='p-fallback', task_id='t1')
    result = asyncio.run(adapter.process_project_sync(str(video), str(srt), clips_only=True))
    assert result['status'] == 'succeeded', result
    clips = result['result']['titled_clips']
    assert clips and all(c['fallback_origin'] == 'local_quick_cut' for c in clips)


def test_adapter_never_masks_auth_or_quota_errors_with_local_slicer(monkeypatch, tmp_path):
    from backend.services import simple_pipeline_adapter as mod

    monkeypatch.setenv('AUTOCLIP_DATA_DIR', str(tmp_path))
    monkeypatch.setenv('AUTOCLIP_APP_DIR', str(tmp_path))
    fake_mgr = SimpleNamespace(
        current_provider=object(),
        has_available_provider=lambda: True,
        get_current_provider_info=lambda: {'available': True, 'display_name': 'OpenAI', 'model': 'gpt-4o'},
    )
    monkeypatch.setattr('backend.core.llm_manager.get_llm_manager', lambda: fake_mgr)

    video = tmp_path / 'in.mp4'
    video.write_bytes(b'00')
    srt = tmp_path / 'in.srt'
    _write_srt(srt, _build_srt_entries(40, step_sec=4.0))

    monkeypatch.setattr(mod.SimplePipelineAdapter, '_find_clips_in_one_pass', lambda *a, **k: None)
    monkeypatch.setattr(
        mod,
        'run_step1_outline',
        lambda *a, **k: (_ for _ in ()).throw(PipelineFailure('OUTLINE', '余额不足', code='insufficient_quota')),
    )

    adapter = mod.SimplePipelineAdapter(project_id='p-quota', task_id='t2')
    result = asyncio.run(adapter.process_project_sync(str(video), str(srt), clips_only=True))
    assert result['status'] == 'failed'
    assert result['error_code'] == 'insufficient_quota'


def test_content_drafts_degrades_visual_failure_to_subtitle_route_and_propagates_fallback_badge(monkeypatch, tmp_path):
    video = tmp_path / 'input.mp4'
    video.write_bytes(b'00')
    srt = tmp_path / 'input.srt'
    _write_srt(srt, _build_srt_entries(30, step_sec=4.0))

    monkeypatch.setattr(jobs.store, 'read', lambda _pid: {})
    monkeypatch.setattr(jobs.intelligence, 'ready', lambda: True)
    monkeypatch.setattr(jobs.intelligence, '_probe', lambda _v: {'duration': 180.0, 'audio': True})
    monkeypatch.setattr(jobs, 'analyze', lambda *a, **k: (_ for _ in ()).throw(ModelResponseInvalid('视觉模型返回的候选格式无效')))
    monkeypatch.setattr(
        jobs,
        'run_content',
        lambda _pid, _v, *a, **k: [{
            'id': '1',
            'start_time': '00:00:05,000',
            'end_time': '00:01:15,000',
            'generated_title': '快速保底切片',
            'recommend_reason': '本地保底',
            'final_score': 0.78,
            'score_source': 'local_fallback',
            'fallback_origin': 'local_quick_cut',
        }],
    )
    monkeypatch.setattr(jobs, '_complete_thought_bounds', lambda _pid, spans, **k: spans)

    plan = {
        'recommended_analysis': 'visual',
        'preferences': models.Preferences(goal='highlight', language='source', aspect='portrait').model_dump(),
        'source_duration': 180.0,
    }
    drafts = jobs._content_drafts('proj-vis-fb', plan, video)
    assert isinstance(drafts, list) and len(drafts) == 1
    assert drafts[0]['fallback_origin'] == 'local_quick_cut'
    assert plan.get('degrade_reason') == 'visual_production_subtitle_fallback'


def test_visual_to_subtitle_fallback_blocks_auth_errors_and_silent_videos(monkeypatch, tmp_path):
    video = tmp_path / 'input.mp4'
    video.write_bytes(b'00')
    monkeypatch.setattr(jobs.intelligence, '_probe', lambda _v: {'duration': 120.0, 'audio': False})

    # Silent video without SRT -> cannot degrade to subtitle.
    assert jobs._can_fallback_visual_to_subtitle(ModelResponseInvalid('bad json'), video, {}) is False

    # Even with SRT, HTTP 401 auth error must NEVER degrade silently.
    (tmp_path / 'input.srt').write_text('1\n00:00:01,000 --> 00:00:03,000\nHi\n\n', encoding='utf-8')
    auth_err = jobs.VisionRequestError('invalid_key', '密钥无效', http_status=401)
    assert jobs._can_fallback_visual_to_subtitle(auth_err, video, {}) is False
