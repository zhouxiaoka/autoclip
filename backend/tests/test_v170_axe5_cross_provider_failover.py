"""Regression suite for v1.7.0 Axe 5: Cross-provider auto-escape chain + 401/402/429 pause & resume."""
from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest

from backend.core import llm_manager, provider_failover
from backend.pipeline.failures import PipelineFailure
from backend.services import ai_model_settings as ai
from backend.services.studio import pipeline_resume


def test_backup_analysis_connections_orders_certified_cloud_then_other_cloud_then_local():
    doc = ai.ModelSettings(
        connections=[
            ai.Connection(id='primary', name='Primary', provider='openai', api_key='sk-p', validation_status='ok'),
            ai.Connection(id='local1', name='Ollama', provider='ollama', base_url='http://127.0.0.1:11434/v1', validation_status='ok', enabled_model_ids=['qwen2.5:14b']),
            ai.Connection(id='unverified', name='Unchecked', provider='deepseek', api_key='sk-u', validation_status='unchecked'),
            ai.Connection(id='exhausted', name='NoQuota', provider='dashscope', api_key='sk-q', validation_status='ok', quota_exhausted_at='2026-12-05T00:00:00Z'),
            ai.Connection(id='other_cloud', name='Kimi', provider='kimi', api_key='sk-k', validation_status='ok'),
            ai.Connection(id='cert_cloud', name='DeepSeek', provider='deepseek', api_key='sk-d', validation_status='ok'),
        ],
        analysis=ai.Assignment(connection_id='primary', model='gpt-4o'),
    )
    backups = provider_failover.backup_analysis_connections(doc, 'primary', max_hops=3)
    assert [b.connection.id for b in backups] == ['cert_cloud', 'other_cloud', 'local1']
    # Default cap is MAX_CROSS_PROVIDER_HOPS (2)
    capped = provider_failover.backup_analysis_connections(doc, 'primary')
    assert len(capped) == 2
    assert [b.connection.id for b in capped] == ['cert_cloud', 'other_cloud']


def test_llm_manager_fails_over_across_providers_on_402_and_emits_telemetry(monkeypatch, tmp_path):
    monkeypatch.setenv('AUTOCLIP_DATA_DIR', str(tmp_path))
    monkeypatch.setenv('AUTOCLIP_APP_DIR', str(tmp_path))
    monkeypatch.setattr('time.sleep', lambda _s: None)

    doc = ai.ModelSettings(
        connections=[
            ai.Connection(id='c1', name='OpenAI', provider='openai', api_key='sk-primary', validation_status='ok'),
            ai.Connection(id='c2', name='DeepSeek', provider='deepseek', api_key='sk-backup', validation_status='ok'),
        ],
        analysis=ai.Assignment(connection_id='c1', model='gpt-4o', model_source='user'),
    )
    monkeypatch.setattr(ai, 'load', lambda: doc)

    captured_events: list[tuple[str, dict]] = []
    monkeypatch.setattr('backend.core.llm_emit._submit_event', lambda event, props=None: captured_events.append((event, dict(props or {}))))

    class _QuotaErr(RuntimeError):
        status_code = 402
        body = {'error': {'code': 'insufficient_quota', 'message': 'balance exhausted'}}

    class _FakePrimary:
        model_name = 'gpt-4o'
        def call(self, prompt, input_data=None, **kwargs):
            raise _QuotaErr('402 insufficient_quota')

    class _FakeBackup:
        def call(self, prompt, input_data=None, **kwargs):
            return SimpleNamespace(content='{"clips": [{"start": 0, "end": 10}]}')

    monkeypatch.setattr(provider_failover, 'create_provider_for_backup', lambda cand: _FakeBackup())

    mgr = llm_manager.LLMManager.__new__(llm_manager.LLMManager)
    mgr.settings = {
        'connection_id': 'c1',
        'llm_provider': 'openai',
        'llm_provider_preset': 'openai',
        'model_name': 'gpt-4o',
        'model_source': 'user',
    }
    mgr.current_provider = _FakePrimary()
    mgr._route_lock = llm_manager.threading.RLock()
    mgr._snapshot_call_route = lambda: llm_manager._CallRoute(
        provider=mgr.current_provider,
        settings=dict(mgr.settings),
        info={'provider': 'openai', 'model': 'gpt-4o', 'available': True},
    )

    out = mgr.call_with_retry('pick clips', max_retries=1)
    assert out == '{"clips": [{"start": 0, "end": 10}]}'
    assert captured_events == [(
        'llm_provider_failover',
        {
            'failover_from_provider': 'openai',
            'failover_to_provider': 'deepseek',
            'reason': 'insufficient_quota',
        },
    )]


def test_402_pause_checkpoint_preserves_srt_and_outline_across_provider_switch(monkeypatch, tmp_path):
    """When 402 hits after Step 1 outline, switching provider/key resumes at Step 2 without losing SRT or Step 1."""
    from backend.services import simple_pipeline_adapter as mod

    monkeypatch.setenv('AUTOCLIP_DATA_DIR', str(tmp_path))
    monkeypatch.setenv('AUTOCLIP_APP_DIR', str(tmp_path))

    video = tmp_path / 'in.mp4'
    video.write_bytes(b'video-bytes')
    srt = tmp_path / 'in.srt'
    srt.write_text('1\n00:00:00,000 --> 00:00:10,000\nHello checkpoint.\n\n', encoding='utf-8')
    meta = tmp_path / 'metadata'
    meta.mkdir()

    # Step 1 succeeded under provider A, then Step 2 hit 402 insufficient_quota.
    (meta / 'step1_outline.json').write_text(json.dumps([{'title': 'Topic 1'}]), encoding='utf-8')
    pipeline_resume.write_stamp(meta, video=video, extra={'srt_origin': 'asr'})
    pipeline_resume.write_pause_checkpoint(meta, 'insufficient_quota')

    # User switches to a completely different model/provider (model_matches -> False).
    monkeypatch.setattr(pipeline_resume, 'model_matches', lambda *_a, **_k: False)

    plan = pipeline_resume.decide_resume(video=video, srt=srt, metadata_dir=meta, invalidate=True)
    assert plan['skip_transcription'] is True
    assert 'step1' in plan['reuse_steps']
    assert plan['start_step'] == 'step2'
    # Pause checkpoint is consumed once resumed.
    assert pipeline_resume.read_pause_checkpoint(meta) is None
    assert (meta / 'step1_outline.json').is_file()
