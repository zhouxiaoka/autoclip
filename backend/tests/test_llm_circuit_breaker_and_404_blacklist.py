"""TDD regression tests for v1.8.1 LLM per-stage circuit breaker & 404 bad_endpoint blacklist.

Reproduces:
1. Per-chunk N x 3 retry storm when upstream returns persistent 500/unavailable errors.
2. Repeated 404/bad_endpoint hits + redundant failover churn across stages when primary is dead.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from backend.core import job_budget, llm_usage, provider_failover
from backend.core.llm_manager_parts.retry_failover import call_with_retry


class _FakeRoute:
    def __init__(self, *, provider: str = "openai", model: str = "gpt-4o", base_url: str = "https://api.example.com/v1"):
        self.settings = {
            "llm_provider": provider,
            "connection_provider": provider,
            "model_name": model,
            "base_url": base_url,
            "connection_id": "conn-primary",
        }


class _FakeManager:
    def __init__(self, handler, route: _FakeRoute | None = None):
        self._handler = handler
        self._route = route or _FakeRoute()
        self.calls: list[str] = []

    def _snapshot_call_route(self):
        return self._route

    def call(self, prompt, input_data=None, **kwargs):
        self.calls.append(str(kwargs.get("model") or self._route.settings["model_name"]))
        return self._handler(len(self.calls), prompt, input_data, kwargs)


class _Upstream500Error(RuntimeError):
    status_code = 500


class _NotFound404Error(RuntimeError):
    status_code = 404


def test_per_stage_circuit_breaker_stops_retry_storm_after_4_consecutive_failures(monkeypatch):
    """10 consecutive failing chunks must trip the stage breaker after 4 failures instead of 30 calls."""
    monkeypatch.setattr("backend.core.llm_manager_parts.retry_failover.time.sleep", lambda _s: None)
    mgr = _FakeManager(lambda _n, _p, _d, _kw: (_ for _ in ()).throw(_Upstream500Error("500 internal server error")))

    errors: list[Exception] = []
    with job_budget.bound_clip_job(seconds=600), llm_usage.stage("clip_finder"):
        for idx in range(10):
            try:
                call_with_retry(mgr, f"chunk-{idx}", max_retries=3, allow_backup_connections=False)
            except Exception as exc:
                errors.append(exc)

    assert len(errors) == 10
    # 4 failing chunks * 3 retries = 12 outbound calls max; chunks 5..10 short-circuit with 0 calls
    assert len(mgr.calls) <= 12
    assert isinstance(errors[-1], job_budget.LLMCircuitOpenError)


def test_stage_circuit_breaker_resets_on_any_success(monkeypatch):
    """3 failures + 1 success + 3 failures + 1 success must NOT trip the breaker."""
    monkeypatch.setattr("backend.core.llm_manager_parts.retry_failover.time.sleep", lambda _s: None)
    # Chunk 3 and chunk 7 succeed; all others fail with 500
    succeed_prompts = {"chunk-3", "chunk-7"}

    def handler(_n, prompt, _d, _kw):
        if prompt in succeed_prompts:
            return "ok"
        raise _Upstream500Error("500 upstream unavailable")

    mgr = _FakeManager(handler)
    results: list[str] = []
    with job_budget.bound_clip_job(seconds=600), llm_usage.stage("clip_finder"):
        for idx in range(8):
            try:
                results.append(call_with_retry(mgr, f"chunk-{idx}", max_retries=1, allow_backup_connections=False))
            except Exception:
                results.append("err")

    assert results == ["err", "err", "err", "ok", "err", "err", "err", "ok"]


def test_job_hard_call_cap_prevents_runaway_storm(monkeypatch):
    """Total outbound LLM calls in one job must never exceed the configured hard cap."""
    monkeypatch.setattr("backend.core.llm_manager_parts.retry_failover.time.sleep", lambda _s: None)
    monkeypatch.setattr(job_budget, "JOB_LLM_CALL_HARD_CAP", 6)
    mgr = _FakeManager(lambda _n, _p, _d, _kw: "ok")

    with job_budget.bound_clip_job(seconds=600), llm_usage.stage("packaging"):
        for idx in range(6):
            assert call_with_retry(mgr, f"ok-{idx}", max_retries=1, allow_backup_connections=False) == "ok"
        with pytest.raises(job_budget.LLMCircuitOpenError):
            call_with_retry(mgr, "over-cap", max_retries=1, allow_backup_connections=False)
    assert len(mgr.calls) == 6


def test_404_bad_endpoint_primary_blacklisted_across_stages_after_failover(monkeypatch):
    """When primary returns 404 bad_endpoint and backup succeeds, subsequent calls bypass primary directly."""
    monkeypatch.setattr("backend.core.llm_manager_parts.retry_failover.time.sleep", lambda _s: None)
    if hasattr(provider_failover, "clear_bad_endpoint_cache"):
        provider_failover.clear_bad_endpoint_cache()

    primary_hits = 0
    backup_hits = 0
    failover_events: list[tuple[str, str]] = []

    def primary_handler(_n, _p, _d, _kw):
        nonlocal primary_hits
        primary_hits += 1
        raise _NotFound404Error("Error code: 404 - endpoint not found")

    class _FakeBackupProvider:
        base_url = "https://api.deepseek.com/v1"

        def call(self, prompt, input_data=None, **kwargs):
            nonlocal backup_hits
            backup_hits += 1
            return SimpleNamespace(content=f"backup-ok:{prompt}", model="deepseek-chat", usage=None, finish_reason="stop")

        def close(self):
            pass

    backup_conn = SimpleNamespace(
        id="conn-backup",
        provider="deepseek",
        base_url="https://api.deepseek.com/v1",
        api_key="sk-backup-test",
        http_headers=None,
    )
    backup_cand = provider_failover.BackupCandidate(
        connection=backup_conn,
        provider_slug="deepseek",
        model="deepseek-chat",
        tier_rank=0,
    )

    monkeypatch.setattr(provider_failover, "backup_analysis_connections", lambda *_a, **_kw: [backup_cand])
    monkeypatch.setattr(provider_failover, "create_provider_for_backup", lambda _cand: _FakeBackupProvider())
    monkeypatch.setattr(
        provider_failover,
        "emit_provider_failover",
        lambda src, dst, **_kw: failover_events.append((src, dst)),
    )
    monkeypatch.setattr("backend.services.ai_model_settings.load", lambda: SimpleNamespace(connections=[backup_conn]))

    mgr = _FakeManager(primary_handler, route=_FakeRoute(provider="openai", model="bad-model", base_url="https://dead.example/v1"))

    stages = ["clip_finder", "packaging", "post_copy", "cover_frame", "screening"]
    with job_budget.bound_clip_job(seconds=600):
        for st in stages:
            with llm_usage.stage(st):
                out = call_with_retry(mgr, f"req-{st}", max_retries=2, allow_backup_connections=True)
                assert out == f"backup-ok:req-{st}"

    # Primary 404 hit ONLY ONCE; calls 2..5 bypass primary directly to verified backup!
    assert primary_hits == 1
    assert backup_hits == 5
    assert len(failover_events) == 1
