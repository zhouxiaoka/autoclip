"""Provider-scoped LLM admission, dynamic limits, and validation bypass regressions."""
from __future__ import annotations

import threading
import time
from contextlib import ExitStack
from types import SimpleNamespace

import pytest

from backend.core.llm_concurrency import (
    bypass_llm_concurrency,
    effective_limit,
    llm_slot,
    note_rate_limited,
    reset_state,
    set_user_limit,
)
from backend.core.llm_manager import LLMManager
from backend.pipeline import concurrency


@pytest.fixture(autouse=True)
def _clear_concurrency_override(monkeypatch):
    monkeypatch.delenv("AUTOCLIP_LLM_CONCURRENCY", raising=False)


def _route(provider="dashscope", model="qwen-plus", base_url="https://cloud.test/v1"):
    provider_value = SimpleNamespace(
        api_key="sk-private",
        model_name=model,
        base_url=base_url,
        kwargs={},
    )
    return SimpleNamespace(
        provider=provider_value,
        settings={
            "connection_provider": provider,
            "llm_provider": "openai",
            "openai_base_url": base_url,
            "model_name": model,
        },
        info={"provider": provider, "model": model, "base_url": base_url},
        identity={"provider": provider, "config_source": "customized"},
    )


def test_user_setting_is_clamped_by_provider_safety_and_environment(monkeypatch):
    reset_state()
    monkeypatch.delenv("AUTOCLIP_LLM_CONCURRENCY", raising=False)
    set_user_limit(8)
    assert effective_limit("dashscope", "qwen-plus", "https://cloud.test/v1") == 8
    assert effective_limit("gemini", "gemini-3-flash", "https://generativelanguage.googleapis.com") == 1
    assert effective_limit("openai", "gemini-3-flash", "https://gateway.test/v1") == 1
    assert effective_limit("ollama", "qwen3:8b", "http://192.168.1.5:11434/v1") == 1
    assert effective_limit("compatible", "local-model", "http://localhost:1234/v1") == 1

    monkeypatch.setenv("AUTOCLIP_LLM_CONCURRENCY", "8")
    assert effective_limit("dashscope", "qwen-plus", "https://cloud.test/v1") == 8
    assert effective_limit("gemini", "gemini-3-flash", "https://generativelanguage.googleapis.com") == 1
    reset_state()


def test_llm_manager_invocation_runs_at_provider_bucket_limit():
    reset_state()
    set_user_limit(2)
    route = _route()
    active = 0
    peak = 0
    lock = threading.Lock()

    def call(_prompt, _input, **_kwargs):
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(peak, active)
        time.sleep(0.03)
        with lock:
            active -= 1
        return SimpleNamespace(content='{"ok":true}', usage={}, model='qwen-plus', finish_reason='stop')

    route.provider.call = call
    manager = LLMManager.__new__(LLMManager)
    results = concurrency.map_chunks(
        lambda index: manager._invoke_text(
            route, f"prompt-{index}", None, None, {}
        )[0].content,
        range(6),
    )
    assert results == ['{"ok":true}'] * 6
    assert peak == 2
    reset_state()


def test_openai_empty_base_url_uses_the_official_endpoint_bucket(monkeypatch):
    from contextlib import contextmanager

    from backend.core import llm_concurrency
    from backend.core.llm_concurrency import Lease
    from backend.core.llm_providers import OPENAI_OFFICIAL_BASE_URL

    reset_state()
    route = _route(provider="openai", model="gpt-test", base_url="")
    route.info["base_url"] = ""
    route.settings.pop("openai_base_url", None)
    route.provider.base_url = ""
    route.provider.call = lambda *_args, **_kwargs: SimpleNamespace(
        content='{"ok":true}',
        usage={},
        model="gpt-test",
        finish_reason="stop",
    )
    captured = {}

    @contextmanager
    def fake_slot(**kwargs):
        captured.update(kwargs)
        yield Lease(1)

    monkeypatch.setattr(llm_concurrency, "llm_slot", fake_slot)
    manager = LLMManager.__new__(LLMManager)
    response, chosen = manager._invoke_text(
        route,
        "prompt",
        None,
        None,
        {},
        retry_managed=True,
    )
    assert response.content == '{"ok":true}'
    assert chosen == "gpt-test"
    assert captured["base_url"] == OPENAI_OFFICIAL_BASE_URL
    reset_state()


def test_managed_openai_429_uses_same_official_and_empty_credential_bucket(monkeypatch):
    from backend.core import llm_degrade
    from backend.core.llm_concurrency import effective_limit
    from backend.core.llm_manager_parts.invocation import rate_limit_bucket
    from backend.core.llm_providers import OPENAI_OFFICIAL_BASE_URL

    reset_state()
    monkeypatch.setenv("AUTOCLIP_LLM_CONCURRENCY", "4")
    monkeypatch.setattr("time.sleep", lambda _seconds: None)
    monkeypatch.setattr(llm_degrade, "candidates_for_call", lambda _settings: ("gpt-test",))
    route = SimpleNamespace(
        provider=SimpleNamespace(
            _configured_api_key="",
            api_key="visual-key",
            model_name="gpt-test",
            base_url="",
            kwargs={},
        ),
        settings={"model_source": "preset", "model_name": "gpt-test"},
        info={"provider": "openai", "model": "gpt-test", "base_url": ""},
        identity={"provider": "openai"},
    )
    manager = LLMManager.__new__(LLMManager)
    manager._snapshot_call_route = lambda: route
    calls = []

    def first_rate_limited(_prompt, _data=None, **_kwargs):
        calls.append(1)
        if len(calls) == 1:
            error = RuntimeError("rate limit")
            error.status_code = 429
            raise error
        return '{"ok":true}'

    manager.call = first_rate_limited
    assert manager.call_with_retry("prompt") == '{"ok":true}'

    provider, model, base_url, credential = rate_limit_bucket(route, "gpt-test")
    assert (provider, model, base_url, credential) == (
        "openai",
        "gpt-test",
        OPENAI_OFFICIAL_BASE_URL,
        "",
    )
    assert effective_limit(
        "openai",
        "gpt-test",
        OPENAI_OFFICIAL_BASE_URL,
        credential="",
    ) == 2
    assert effective_limit(
        "openai",
        "gpt-test",
        OPENAI_OFFICIAL_BASE_URL,
        credential="visual-key",
    ) == 4
    reset_state()


def test_rate_limit_is_recorded_before_slot_release(monkeypatch):
    from contextlib import contextmanager

    from backend.core import llm_concurrency
    from backend.core.llm_concurrency import Lease

    events = []
    route = _route()

    def rate_limited(*_args, **_kwargs):
        events.append("rate_limit")
        return 2

    def provider_call(*_args, **_kwargs):
        error = RuntimeError("rate limit")
        error.status_code = 429
        raise error

    @contextmanager
    def slot(**_kwargs):
        events.append("enter")
        try:
            yield Lease(1)
        finally:
            events.append("exit")

    monkeypatch.setattr(llm_concurrency, "llm_slot", slot)
    monkeypatch.setattr(llm_concurrency, "note_rate_limited", rate_limited)
    route.provider.call = provider_call
    with pytest.raises(Exception, match="rate limit"):
        LLMManager.__new__(LLMManager)._invoke_text(
            route,
            "prompt",
            None,
            None,
            {},
            retry_managed=True,
        )
    assert events == ["enter", "rate_limit", "exit"]


def test_backup_credential_uses_saved_connection_without_sentinel_collision():
    from backend.core.llm_concurrency import effective_limit
    from backend.core.llm_manager_parts.retry_failover import backup_credential

    reset_state()
    set_user_limit(4)
    backup = SimpleNamespace(
        connection=SimpleNamespace(api_key="saved-backup-key"),
        provider=SimpleNamespace(api_key="local"),
    )
    assert backup_credential(backup) == "saved-backup-key"
    assert note_rate_limited(
        "openai",
        "backup-model",
        "https://backup.example/v1",
        credential=backup_credential(backup),
        wave_epoch=1,
    ) == 2
    assert effective_limit(
        "openai",
        "backup-model",
        "https://backup.example/v1",
        credential="saved-backup-key",
    ) == 2
    assert effective_limit(
        "openai",
        "backup-model",
        "https://backup.example/v1",
        credential="local",
    ) == 4
    reset_state()


def test_credential_fingerprint_separates_header_authenticated_accounts():
    from backend.core.llm_concurrency import credential_identity

    reset_state()
    set_user_limit(4)
    account_a = credential_identity("", {"X-Account": "a"})
    account_b = credential_identity("", {"X-Account": "b"})
    assert account_a != account_b
    note_rate_limited(
        "compatible",
        "gateway-model",
        "https://gateway.example/v1",
        credential=account_a,
        wave_epoch=1,
    )
    assert effective_limit(
        "compatible",
        "gateway-model",
        "https://gateway.example/v1",
        credential=account_a,
    ) == 2
    assert effective_limit(
        "compatible",
        "gateway-model",
        "https://gateway.example/v1",
        credential=account_b,
    ) == 4
    reset_state()


def test_admission_endpoint_uses_selected_native_provider():
    from backend.core.llm_manager_parts.invocation import rate_limit_bucket

    route = SimpleNamespace(
        provider=SimpleNamespace(
            _configured_api_key="dash-key",
            api_key="dash-key",
            base_url="",
            kwargs={},
        ),
        settings={
            "llm_provider": "dashscope",
            "openai_base_url": "http://localhost:11434/v1",
            "dashscope_base_url": "",
        },
        info={"provider": "dashscope", "backend_provider": "dashscope"},
    )
    provider, _model, base_url, _credential = rate_limit_bucket(route, "qwen-plus")
    assert provider == "dashscope"
    assert base_url == ""


def test_official_gemini_paths_share_one_bucket():
    reset_state()
    set_user_limit(4)
    route = ("gemini", "gemini-test", "https://generativelanguage.googleapis.com")
    assert note_rate_limited(
        "gemini",
        "gemini-test",
        "https://generativelanguage.googleapis.com/v1beta/openai/",
        wave_epoch=1,
    ) == 1
    assert effective_limit(*route, credential="") == 1
    reset_state()


def test_increasing_limit_wakes_waiters_without_finishing_inflight():
    reset_state()
    set_user_limit(1)
    entered = [threading.Event(), threading.Event()]
    release = [threading.Event(), threading.Event()]

    def worker(index):
        with llm_slot(provider="dashscope", model="qwen-plus", base_url="https://cloud.test/v1"):
            entered[index].set()
            release[index].wait(2)

    first = threading.Thread(target=worker, args=(0,))
    second = threading.Thread(target=worker, args=(1,))
    first.start()
    assert entered[0].wait(1)
    second.start()
    assert not entered[1].wait(0.1)
    set_user_limit(3)
    assert entered[1].wait(1)
    release[0].set()
    release[1].set()
    first.join(2)
    second.join(2)
    reset_state()


def test_lowering_limit_keeps_inflight_and_blocks_new_requests():
    reset_state()
    set_user_limit(2)
    entered = [threading.Event(), threading.Event(), threading.Event()]
    release = [threading.Event(), threading.Event(), threading.Event()]

    def worker(index):
        with llm_slot(provider="dashscope", model="qwen-plus", base_url="https://cloud.test/v1"):
            entered[index].set()
            release[index].wait(2)

    threads = [threading.Thread(target=worker, args=(index,)) for index in range(3)]
    threads[0].start()
    threads[1].start()
    assert entered[0].wait(1) and entered[1].wait(1)
    set_user_limit(1)
    threads[2].start()
    assert not entered[2].wait(0.1)
    release[0].set()
    assert not entered[2].wait(0.1)
    release[1].set()
    assert entered[2].wait(1)
    release[2].set()
    for thread in threads:
        thread.join(2)
    reset_state()


def test_retry_backoff_outside_slot_does_not_block_other_requests():
    reset_state()
    set_user_limit(1)
    sent = threading.Event()
    sleeping = threading.Event()
    next_acquired = threading.Event()
    release_backoff = threading.Event()

    def retrying():
        with llm_slot(provider="dashscope", model="qwen-plus", base_url="https://cloud.test/v1"):
            sent.set()
        sleeping.set()
        release_backoff.wait(2)

    def next_call():
        assert sent.wait(1)
        with llm_slot(provider="dashscope", model="qwen-plus", base_url="https://cloud.test/v1"):
            next_acquired.set()

    first = threading.Thread(target=retrying)
    second = threading.Thread(target=next_call)
    first.start()
    second.start()
    assert sleeping.wait(1)
    assert next_acquired.wait(1)
    assert not release_backoff.is_set()
    release_backoff.set()
    first.join(2)
    second.join(2)
    reset_state()


def test_rate_limit_is_isolated_by_provider_bucket():
    reset_state()
    set_user_limit(4)
    a = ("dashscope", "qwen-plus", "https://a.test/v1")
    b = ("openai", "gpt-test", "https://b.test/v1")
    note_rate_limited(*a, wave_epoch=0)
    note_rate_limited(*a, wave_epoch=1)
    assert effective_limit(*a) == 1
    assert effective_limit(*b) == 4
    assert concurrency.effective_workers(
        provider=a[0], model=a[1], base_url=a[2]
    ) == 1
    reset_state()


def test_same_wave_rate_limits_coalesce_then_new_wave_and_cooldown_recover(monkeypatch):
    import backend.core.llm_concurrency as gate

    clock = {'now': 100.0}
    monkeypatch.setattr(gate, '_monotonic', lambda: clock['now'])
    reset_state()
    set_user_limit(4)
    route = {
        'provider': 'dashscope',
        'model': 'qwen-plus',
        'base_url': 'https://cloud.test/v1',
    }

    with ExitStack() as stack:
        leases = [
            stack.enter_context(llm_slot(**route))
            for _ in range(4)
        ]
        assert len({lease.epoch for lease in leases}) == 1
        first_wave = leases[0].epoch
        results = [
            gate.note_rate_limited(**route, wave_epoch=lease.epoch)
            for lease in leases
        ]
        assert results == [2, 2, 2, 2]
        assert gate.effective_limit(**route) == 2

    clock['now'] = 101.0
    with llm_slot(**route) as next_wave:
        assert next_wave.epoch > first_wave
        assert gate.note_rate_limited(**route, wave_epoch=next_wave.epoch) == 1
    assert gate.note_rate_limited(**route, wave_epoch=next_wave.epoch) == 1
    assert gate.effective_limit(**route) == 1

    clock['now'] += gate.RATE_LIMIT_RECOVERY_SEC - 1
    assert gate.note_rate_limited(**route, wave_epoch=next_wave.epoch) == 1
    assert gate.note_rate_limited(**route, wave_epoch=first_wave) == 1
    assert gate.effective_limit(**route) == 1
    clock['now'] += 1
    assert gate.effective_limit(**route) == 2
    clock['now'] += gate.RATE_LIMIT_RECOVERY_SEC
    assert gate.effective_limit(**route) == 3
    clock['now'] += gate.RATE_LIMIT_RECOVERY_SEC
    assert gate.effective_limit(**route) == 4
    reset_state()


def test_drain_and_rate_limit_share_one_monotonic_wave_sequence():
    import backend.core.llm_concurrency as gate

    reset_state()
    set_user_limit(4)
    route = {'provider': 'dashscope', 'model': 'qwen-plus', 'base_url': 'https://cloud.test/v1'}

    with gate.llm_slot(**route):
        pass

    with gate.llm_slot(**route) as first_429_wave:
        first_epoch = first_429_wave.epoch
    assert gate.note_rate_limited(**route, wave_epoch=first_epoch) == 2

    with gate.llm_slot(**route) as second_429_wave:
        second_epoch = second_429_wave.epoch
    assert second_epoch > first_epoch
    assert gate.note_rate_limited(**route, wave_epoch=second_epoch) == 1
    reset_state()


def test_settings_update_does_not_wait_for_gate_while_policy_reads(monkeypatch):
    import backend.core.llm_concurrency as gate

    reset_state()
    reading = threading.Event()
    release_read = threading.Event()
    real_requested = gate.requested_limit

    def slow_requested():
        reading.set()
        release_read.wait(2)
        return real_requested()

    monkeypatch.setattr(gate, 'requested_limit', slow_requested)
    slot_done = threading.Event()

    def acquire_slot():
        with llm_slot(provider='dashscope', model='qwen-plus', base_url='https://cloud.test/v1'):
            slot_done.set()

    slot = threading.Thread(target=acquire_slot)
    slot.start()
    assert reading.wait(1)
    update_done = threading.Event()

    def update_limit():
        gate.set_user_limit(3, revision=2)
        update_done.set()

    update = threading.Thread(target=update_limit)
    update.start()
    assert update_done.wait(1)
    release_read.set()
    assert slot_done.wait(1)
    slot.join(2)
    update.join(2)
    reset_state()


def test_waiter_revalidates_new_limit_before_lease_grant(monkeypatch):
    import backend.core.llm_concurrency as gate

    reset_state()
    set_user_limit(4)
    route = {'provider': 'dashscope', 'model': 'qwen-plus', 'base_url': 'https://cloud.test/v1'}
    holder_entered = threading.Event()
    release_holder = threading.Event()

    def holder():
        with llm_slot(**route):
            holder_entered.set()
            release_holder.wait(2)

    owner = threading.Thread(target=holder)
    owner.start()
    assert holder_entered.wait(1)
    policy_read = threading.Event()
    release_read = threading.Event()
    real_requested = gate.requested_limit

    def slow_requested():
        policy_read.set()
        release_read.wait(2)
        return real_requested()

    monkeypatch.setattr(gate, 'requested_limit', slow_requested)
    waiter_entered = threading.Event()

    def waiter():
        with llm_slot(**route):
            waiter_entered.set()

    guest = threading.Thread(target=waiter)
    guest.start()
    assert policy_read.wait(1)
    set_user_limit(1, revision=2)
    release_read.set()
    assert not waiter_entered.wait(0.2)
    release_holder.set()
    assert waiter_entered.wait(1)
    owner.join(2)
    guest.join(2)
    reset_state()


def test_stale_revision_cannot_roll_back_concurrency():
    reset_state()
    set_user_limit(2, revision=5)
    set_user_limit(4, revision=4)
    assert effective_limit('dashscope', 'qwen-plus', 'https://cloud.test/v1') == 2
    set_user_limit(4, revision=6)
    assert effective_limit('dashscope', 'qwen-plus', 'https://cloud.test/v1') == 4
    reset_state()


def test_waiter_observes_cancellation_between_poll_intervals(monkeypatch):
    from backend.core.project_cancellation import JobStopped
    import backend.core.project_cancellation as cancellation

    reset_state()
    set_user_limit(1)
    entered = threading.Event()
    release = threading.Event()
    route = {'provider': 'dashscope', 'model': 'qwen-plus', 'base_url': 'https://cloud.test/v1'}

    def holder():
        with llm_slot(**route):
            entered.set()
            release.wait(2)

    stop = {'error': None}

    def waiter():
        try:
            with llm_slot(**route):
                pass
        except Exception as error:
            stop['error'] = error

    first = threading.Thread(target=holder)
    first.start()
    assert entered.wait(1)
    monkeypatch.setattr(cancellation, 'checkpoint', lambda: (_ for _ in ()).throw(JobStopped('cancelled')))
    second = threading.Thread(target=waiter)
    second.start()
    second.join(2)
    assert isinstance(stop['error'], JobStopped)
    release.set()
    first.join(2)
    reset_state()


def test_waiter_observes_expired_job_budget_between_poll_intervals(monkeypatch):
    from backend.core.job_budget import JobDurationExceeded
    import backend.core.job_budget as job_budget

    reset_state()
    set_user_limit(1)
    entered = threading.Event()
    release = threading.Event()
    budget_checked = threading.Event()
    route = {'provider': 'dashscope', 'model': 'qwen-plus', 'base_url': 'https://cloud.test/v1'}

    def holder():
        with llm_slot(**route):
            entered.set()
            release.wait(2)

    stop = {'error': None}

    def waiter():
        try:
            with llm_slot(**route):
                pass
        except Exception as error:
            stop['error'] = error

    first = threading.Thread(target=holder)
    first.start()
    assert entered.wait(1)

    def expired_budget():
        budget_checked.set()
        raise JobDurationExceeded()

    monkeypatch.setattr(job_budget, 'ensure_clip_job_budget', expired_budget)
    second = threading.Thread(target=waiter)
    second.start()
    assert budget_checked.wait(2)
    second.join(2)
    assert isinstance(stop['error'], JobDurationExceeded)
    assert not release.is_set()
    release.set()
    first.join(2)
    reset_state()


def test_acquired_lease_is_released_when_stop_arrives_before_delivery(monkeypatch):
    from backend.core.project_cancellation import JobStopped
    import backend.core.project_cancellation as cancellation

    reset_state()
    set_user_limit(1)
    route = {'provider': 'dashscope', 'model': 'qwen-plus', 'base_url': 'https://cloud.test/v1'}
    calls = {'count': 0}

    def checkpoint():
        calls['count'] += 1
        if calls['count'] == 1:
            raise JobStopped("stopped before delivery")

    monkeypatch.setattr(cancellation, 'checkpoint', checkpoint)
    with pytest.raises(JobStopped):
        with llm_slot(**route):
            pytest.fail("cancelled lease must not be delivered")
    with llm_slot(**route):
        pass
    reset_state()


def test_bypassed_429_does_not_mutate_production_bucket():
    reset_state()
    set_user_limit(4)
    route = {'provider': 'dashscope', 'model': 'qwen-plus', 'base_url': 'https://cloud.test/v1'}
    with bypass_llm_concurrency():
        assert note_rate_limited(**route, wave_epoch=1) == 4
    assert effective_limit(**route) == 4
    assert note_rate_limited(**route, wave_epoch=1) == 2
    reset_state()


def test_validation_probe_bypass_ignores_inference_limit():
    reset_state()
    set_user_limit(1)
    entered = threading.Event()
    release = threading.Event()

    def business_call():
        with llm_slot(provider="dashscope", model="qwen-plus", base_url="https://cloud.test/v1"):
            entered.set()
            release.wait(2)

    thread = threading.Thread(target=business_call)
    thread.start()
    assert entered.wait(1)
    probe_done = threading.Event()

    def validation_probe():
        with bypass_llm_concurrency():
            with llm_slot(provider="dashscope", model="qwen-plus", base_url="https://cloud.test/v1"):
                probe_done.set()

    probe = threading.Thread(target=validation_probe)
    probe.start()
    assert probe_done.wait(1)
    assert not release.is_set()
    probe.join(2)
    release.set()
    thread.join(2)
    reset_state()
