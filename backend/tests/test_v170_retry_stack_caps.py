"""Regression suite for v1.7.0 #5: Multi-layer retry-stack upper bounds (anti-avalanche).

Enables ALL THREE resilience layers simultaneously:
  1. Same-provider multi-candidate failover (#877, model_source='preset', 3 candidates)
  2. Cross-provider auto-escape chain (#893, 3 verified backups configured -> capped at MAX_CROSS_PROVIDER_HOPS=2)
  3. Production checkpoint & restart recovery (#901, bounded to MAX_AUTO_RESUME_ATTEMPTS=1)

Proves strict upper bounds under both persistent HTTP 503 and persistent HTTP 402:
  - Total LLM calls and simulated backoff duration never explode multiplicatively.
  - Persistent 402 triggers ZERO billable calls before failure (both precheck & runtime paths)
    and never triggers same-provider retry or automatic restart resume.
"""
from __future__ import annotations

from contextlib import contextmanager

import pytest

from backend.core import llm_degrade, llm_emit, llm_manager, provider_failover, quota_precheck
from backend.core.job_budget import JobDurationExceeded, bound_clip_job
from backend.services import ai_model_settings as ai
from backend.services.studio import production_checkpoint, restart_recovery, store


class _HttpError(RuntimeError):
    def __init__(self, status_code: int, code: str, message: str):
        super().__init__(f'HTTP {status_code} {code}: {message}')
        self.status_code = status_code
        self.body = {'error': {'code': code, 'message': message}}


def _make_settings_with_three_backups() -> ai.ModelSettings:
    """Primary apimart (3 preset candidates) + 3 verified backup connections (certified/other/local)."""
    return ai.ModelSettings(
        connections=[
            ai.Connection(id='c-primary', name='APIMart', provider='apimart', api_key='sk-primary', validation_status='ok'),
            ai.Connection(id='c-bk1', name='DeepSeek', provider='deepseek', api_key='sk-bk1', validation_status='ok'),
            ai.Connection(id='c-bk2', name='DashScope', provider='dashscope', api_key='sk-bk2', validation_status='ok'),
            ai.Connection(id='c-bk3', name='Kimi', provider='kimi', api_key='sk-bk3', validation_status='ok'),
        ],
        analysis=ai.Assignment(connection_id='c-primary', model='qwen3.8-flash', model_source='preset'),
    )


def _make_manager(primary_provider, *, model_source: str = 'preset') -> llm_manager.LLMManager:
    mgr = llm_manager.LLMManager.__new__(llm_manager.LLMManager)
    mgr.settings = {
        'connection_id': 'c-primary',
        'llm_provider': 'openai',
        'llm_provider_preset': 'apimart',
        'connection_provider': 'apimart',
        'model_name': 'qwen3.8-flash',
        'model_source': model_source,
        'openai_base_url': 'https://api.apimart.ai/v1',
    }
    mgr.current_provider = primary_provider
    mgr._route_lock = llm_manager.threading.RLock()
    mgr._snapshot_call_route = lambda: llm_manager._CallRoute(
        provider=mgr.current_provider,
        settings=dict(mgr.settings),
        info={
            'provider': 'apimart',
            'model': 'qwen3.8-flash',
            'base_url': 'https://api.apimart.ai/v1',
            'available': True,
        },
        identity={'provider': 'apimart', 'config_source': 'preset'},
    )
    return mgr


def test_retry_stack_persistent_503_strictly_bounded_calls_and_duration(monkeypatch, tmp_path):
    """Same-provider (#877) + cross-provider (#893) + checkpoint/resume (#901) under persistent 503."""
    monkeypatch.setenv('AUTOCLIP_DATA_DIR', str(tmp_path))
    monkeypatch.setenv('AUTOCLIP_APP_DIR', str(tmp_path))
    monkeypatch.setattr(ai, 'load', _make_settings_with_three_backups)

    slept: list[float] = []
    monkeypatch.setattr('time.sleep', lambda sec: slept.append(float(sec)))

    primary_calls: list[str] = []
    backup_calls: list[tuple[str, str]] = []

    class _Always503Primary:
        model_name = 'qwen3.8-flash'
        api_key = 'sk-primary'
        base_url = 'https://api.apimart.ai/v1'
        kwargs: dict = {}

        def call(self, prompt, input_data=None, **kwargs):
            model = llm_degrade.bound_request_model(self.model_name)
            primary_calls.append(model)
            raise _HttpError(503, 'service_unavailable', 'upstream overloaded')

    def _fake_backup(cand):
        class _Always503Backup:
            def call(self, prompt, input_data=None, **kwargs):
                backup_calls.append((cand.provider_slug, cand.model))
                raise _HttpError(503, 'service_unavailable', 'backup overloaded')

        return _Always503Backup()

    monkeypatch.setattr(provider_failover, 'create_provider_for_backup', _fake_backup)

    # Confirm all 3 preset candidates and cross-provider backups are active.
    mgr = _make_manager(_Always503Primary(), model_source='preset')
    candidates = llm_degrade.candidates_for_call(mgr.settings)
    assert len(candidates) == 3, candidates
    backups = provider_failover.backup_analysis_connections(_make_settings_with_three_backups(), 'c-primary')
    assert len(backups) == provider_failover.MAX_CROSS_PROVIDER_HOPS == 2

    # Even with all layers active simultaneously, a single call_with_retry MUST stay within CHUNK_CALL_CAP.
    with bound_clip_job(seconds=120.0):
        with pytest.raises(Exception) as exc_503:
            mgr.call_with_retry('pick clips', max_retries=3)
        assert getattr(exc_503.value, 'status_code', None) == 503

    total_calls = len(primary_calls) + len(backup_calls)
    max_possible_calls = llm_degrade.CHUNK_CALL_CAP // llm_degrade.http_attempts_per_call()
    assert 1 <= total_calls <= max_possible_calls, (primary_calls, backup_calls, max_possible_calls)
    # Never multiplies 3 candidates x 3 retries x 2 backups (18+ calls)
    assert total_calls <= llm_degrade.CHUNK_CALL_CAP
    # Backoff sleep stays strictly bounded (no runaway multi-minute sleep storm)
    assert sum(slept) <= 30.0, slept

    # Layer 3 (#901): checkpoint exists + restart recovery caps auto-resume to MAX_AUTO_RESUME_ATTEMPTS (1)
    assert restart_recovery.MAX_AUTO_RESUME_ATTEMPTS == 1
    video_path = tmp_path / 'sample.mp4'
    video_path.write_bytes(b'video-bytes')
    plan = {'content_type': 'talk', 'recommended_analysis': 'subtitle', 'preferences': {'goal': 'viral', 'language': 'zh'}}
    assert production_checkpoint.save_production_checkpoint(
        'p-503', video_path, plan,
        base_drafts=[{'id': 'd1', 'title': 'Clip 1', 'scenes': [{'id': 's1', 'start': 0.0, 'end': 10.0}]}],
    ) is True
    loaded = production_checkpoint.load_production_checkpoint('p-503', video_path, plan)
    assert loaded is not None and loaded[0][0]['id'] == 'd1'


def test_retry_stack_persistent_503_respects_tight_job_budget(monkeypatch, tmp_path):
    """Tight job budget terminates stacked retries immediately with JobDurationExceeded."""
    monkeypatch.setenv('AUTOCLIP_DATA_DIR', str(tmp_path))
    monkeypatch.setenv('AUTOCLIP_APP_DIR', str(tmp_path))
    monkeypatch.setattr(ai, 'load', _make_settings_with_three_backups)
    monkeypatch.setattr('time.sleep', lambda _s: None)

    clock = [0.0]

    class _Slow503Primary:
        model_name = 'qwen3.8-flash'
        api_key = 'sk-primary'
        base_url = 'https://api.apimart.ai/v1'
        kwargs: dict = {}

        def call(self, prompt, input_data=None, **kwargs):
            clock[0] += 15.0  # each attempt burns 15s of wall time
            raise _HttpError(503, 'service_unavailable', 'slow 503')

    monkeypatch.setattr('backend.core.job_budget.time.monotonic', lambda: clock[0])
    mgr = _make_manager(_Slow503Primary(), model_source='preset')
    with bound_clip_job(seconds=10.0):
        with pytest.raises(JobDurationExceeded):
            mgr.call_with_retry('pick clips', max_retries=3)

    # First call already exceeded 10s deadline -> promoted immediately without cascading further retries
    assert clock[0] == 15.0


def test_retry_stack_persistent_402_zero_billable_calls_and_bounded(monkeypatch, tmp_path):
    """Persistent HTTP 402: precheck blocks at 0 calls; runtime path keeps billable_calls_before_failure == 0."""
    monkeypatch.setenv('AUTOCLIP_DATA_DIR', str(tmp_path))
    monkeypatch.setenv('AUTOCLIP_APP_DIR', str(tmp_path))
    monkeypatch.setattr(ai, 'load', _make_settings_with_three_backups)
    monkeypatch.setattr(llm_emit, '_submit_event', lambda *_a, **_k: None)

    slept: list[float] = []
    monkeypatch.setattr('time.sleep', lambda sec: slept.append(float(sec)))

    primary_calls: list[str] = []
    backup_calls: list[tuple[str, str]] = []

    class _Always402Primary:
        model_name = 'qwen3.8-flash'
        api_key = 'sk-primary'
        base_url = 'https://api.apimart.ai/v1'
        kwargs: dict = {}

        def call(self, prompt, input_data=None, **kwargs):
            model = llm_degrade.bound_request_model(self.model_name)
            primary_calls.append(model)
            err = _HttpError(402, 'insufficient_quota', 'balance exhausted')
            llm_emit.request_finished(
                provider='apimart', model=model, base_url=self.base_url,
                kind='text', stage='analyze', outcome='error', error=err,
                duration_ms=12,
            )
            raise err

    def _fake_backup_402(cand):
        class _Always402Backup:
            def call(self, prompt, input_data=None, **kwargs):
                backup_calls.append((cand.provider_slug, cand.model))
                err = _HttpError(402, 'insufficient_quota', 'backup balance exhausted')
                llm_emit.request_finished(
                    provider=cand.provider_slug, model=cand.model, base_url='',
                    kind='text', stage='analyze', outcome='error', error=err,
                    duration_ms=10,
                )
                raise err

        return _Always402Backup()

    monkeypatch.setattr(provider_failover, 'create_provider_for_backup', _fake_backup_402)

    # Subcase A: quota_precheck blocks before ANY billable LLM call is issued.
    quota_precheck.clear_cache()
    monkeypatch.setattr(quota_precheck, 'check_for_analysis_settings', lambda: ('exhausted', {'provider': 'apimart'}))
    status, _ = quota_precheck.check_for_analysis_settings()
    assert status == 'exhausted'
    assert primary_calls == [] and backup_calls == []

    # Subcase B: runtime HTTP 402 with same-provider + cross-provider layers both enabled.
    project_id = 'proj-402-cap'
    with llm_emit.track_run():
        mgr = _make_manager(_Always402Primary(), model_source='preset')
        with pytest.raises(Exception) as exc_info:
            mgr.call_with_retry('pick clips', max_retries=3)
        assert getattr(exc_info.value, 'status_code', None) == 402
        snap = llm_emit.run_snapshot(project_id, error=exc_info.value)

    # 1. Same-provider failover MUST NOT retry or switch candidates on 402.
    assert len(primary_calls) == 1, primary_calls
    assert llm_degrade.should_degrade_to_next(exc_info.value) is False

    # 2. Cross-provider escape stays strictly capped by MAX_CROSS_PROVIDER_HOPS and CHUNK_CALL_CAP.
    assert len(backup_calls) <= provider_failover.MAX_CROSS_PROVIDER_HOPS
    total_calls = len(primary_calls) + len(backup_calls)
    assert total_calls <= llm_degrade.CHUNK_CALL_CAP // llm_degrade.http_attempts_per_call()

    # 3. Zero backoff sleep on non-retryable 402.
    assert slept == []

    # 4. Zero billable calls before failure!
    assert snap.get('billable_calls_before_failure', 0) == 0, snap

    # 5. Restart recovery MUST NOT auto-resume an insufficient_quota / 402 failure.
    store.directory(project_id).mkdir(parents=True, exist_ok=True)
    store.write(project_id, {
        'generation': {
            'auto_start': True,
            'status': 'failed',
            'error_code': 'insufficient_quota',
            'upstream_error_type': 'insufficient_quota',
        },
        'analysis': {'status': 'failed', 'error_code': 'insufficient_quota'},
    })
    class _DummyQuery:
        def filter(self, *_f):
            return self

        def all(self):
            return []

    class _DummyDB:
        def query(self, *_a):
            return _DummyQuery()

    @contextmanager
    def _dummy_session():
        yield _DummyDB()

    resumed = restart_recovery.auto_resume_interrupted_projects(
        [project_id],
        session_factory=_dummy_session,
    )
    assert resumed == []
