"""Provider-scoped LLM admission, dynamic limits, and validation bypass regressions."""
from __future__ import annotations

import threading
import time
from contextlib import ExitStack
from types import SimpleNamespace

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

    def retrying():
        with llm_slot(provider="dashscope", model="qwen-plus", base_url="https://cloud.test/v1"):
            sent.set()
        sleeping.set()
        next_acquired.wait(1)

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
        assert {lease.epoch for lease in leases} == {0}
        results = [
            gate.note_rate_limited(**route, wave_epoch=lease.epoch)
            for lease in leases
        ]
        assert results == [2, 2, 2, 2]
        assert gate.effective_limit(**route) == 2

    clock['now'] = 101.0
    with llm_slot(**route) as next_wave:
        assert next_wave.epoch == 1
        assert gate.note_rate_limited(**route, wave_epoch=next_wave.epoch) == 1
    assert gate.effective_limit(**route) == 1

    clock['now'] += gate.RATE_LIMIT_RECOVERY_SEC
    assert gate.effective_limit(**route) == 2
    clock['now'] += gate.RATE_LIMIT_RECOVERY_SEC
    assert gate.effective_limit(**route) == 3
    clock['now'] += gate.RATE_LIMIT_RECOVERY_SEC
    assert gate.effective_limit(**route) == 4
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
