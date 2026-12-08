"""Red-green regression suite for v1.7.1 Track 1:
- Cross-provider failover bugs (premature raise, ProviderType.ANTHROPIC, telemetry/usage/client cleanup)
- LLMManager stat-based settings cache (no per-call SHA-256)
- Provider<->model mismatch guard (Sentry PYTHON-FASTAPI-5J: dashscope + glm-5.4)
- vision_call chunk_call_budget enforcement, timeout fail-fast, and structured error classification
- SenseVoice worker actionable sanitized diagnostics (Sentry PYTHON-FASTAPI-36/2A/2Z)
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import sys
import urllib.error
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.core import llm_degrade, llm_manager, llm_providers, llm_telemetry, llm_usage, provider_failover
from backend.core.failure_codes import UserFacingError
from backend.services import ai_model_settings as ai
from backend.services import model_settings_source as mss
from backend.services import sensevoice_runtime
from backend.services.studio import intelligence, readiness


# ---------------------------------------------------------------------------
# 1. Cross-provider failover bugs
# ---------------------------------------------------------------------------

def test_preset_can_degrade_exhausted_budget_fails_over_to_backup(monkeypatch, tmp_path):
    """llm_manager.py:831-838 must exit cleanly to cross-provider failover instead of premature raise."""
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("AUTOCLIP_APP_DIR", str(tmp_path))
    monkeypatch.setattr("time.sleep", lambda _s: None)

    doc = ai.ModelSettings(
        connections=[
            ai.Connection(id="c1", name="OpenAI", provider="openai", api_key="sk-primary", validation_status="ok"),
            ai.Connection(id="c2", name="DeepSeek", provider="deepseek", api_key="sk-backup", validation_status="ok"),
        ],
        analysis=ai.Assignment(connection_id="c1", model="gpt-5-mini", model_source="preset"),
    )
    monkeypatch.setattr(ai, "load", lambda: doc)
    captured_events: list[tuple[str, dict]] = []
    monkeypatch.setattr(
        "backend.core.llm_emit._submit_event",
        lambda event, props=None: captured_events.append((event, dict(props or {}))),
    )

    class _Transient503(RuntimeError):
        status_code = 503
        body = {"error": {"message": "upstream unavailable"}}

    primary_models_tried: list[str] = []

    class _FakePrimary:
        model_name = "gpt-5-mini"

        def call(self, prompt, input_data=None, **kwargs):
            primary_models_tried.append(llm_degrade.bound_request_model(self.model_name))
            raise _Transient503("503 service unavailable")

    class _FakeBackup:
        model_name = "deepseek-flash"
        base_url = "https://api.deepseek.com/v1"

        def call(self, prompt, input_data=None, **kwargs):
            return llm_providers.LLMResponse(
                content='{"ok": true}',
                usage={"prompt_tokens": 11, "completion_tokens": 7},
                model=self.model_name,
                finish_reason="stop",
            )

    monkeypatch.setattr(provider_failover, "create_provider_for_backup", lambda _cand: _FakeBackup())

    mgr = llm_manager.LLMManager.__new__(llm_manager.LLMManager)
    mgr.settings = {
        "connection_id": "c1",
        "llm_provider": "openai",
        "llm_provider_preset": "openai",
        "connection_provider": "openai",
        "model_name": "gpt-5-mini",
        "model_source": "preset",
    }
    mgr.current_provider = _FakePrimary()
    mgr._snapshot_call_route = lambda: llm_manager._CallRoute(
        provider=mgr.current_provider,
        settings=dict(mgr.settings),
        info={"provider": "openai", "model": "gpt-5-mini", "available": True},
    )

    # Case A: timeout/single-attempt cap (budget=1) while can_degrade is True (multiple preset candidates).
    with llm_degrade.single_attempt_cap(True):
        out = mgr.call_with_retry("analyze", max_retries=3)
    assert out == '{"ok": true}'
    assert len(primary_models_tried) == 1
    assert captured_events[-1][0] == "llm_provider_failover"
    assert captured_events[-1][1]["failover_to_provider"] == "deepseek"

    # Case B: max_retries=2 with 3 preset candidates — after 2nd attempt (attempt=1 >= budget-1)
    # while 3rd candidate still exists (can_degrade=True), must still fail over to backup!
    primary_models_tried.clear()
    captured_events.clear()
    monkeypatch.setattr(
        llm_degrade,
        "candidates_for_call",
        lambda _s: ("gpt-5-mini", "gpt-4o-mini", "gpt-4.1-mini"),
    )
    out2 = mgr.call_with_retry("analyze", max_retries=2)
    assert out2 == '{"ok": true}'
    assert len(primary_models_tried) == 2
    assert captured_events[-1][0] == "llm_provider_failover"
    assert captured_events[-1][1]["failover_to_provider"] == "deepseek"


def test_create_provider_for_backup_anthropic_and_all_catalog_providers():
    """provider_failover.py:180-181 must not fail with AttributeError on Anthropic or TypeError on non-cloud-presets."""
    cases = [
        ("anthropic", "", "claude-sonnet-4-5", "https://api.anthropic.com/v1"),
        ("anthropic", "https://proxy.example/v1", "claude-sonnet-4-5", "https://proxy.example/v1"),
        ("openai", "", "gpt-5-mini", "https://api.openai.com/v1"),
        ("deepseek", "", "deepseek-flash", "https://api.deepseek.com/v1"),
        ("apimart", "", "deepseek-v3", "https://api.apimart.ai/v1"),
        ("openrouter", "", "anthropic/claude-3.7-sonnet", "https://openrouter.ai/api/v1"),
        ("dashscope", "", "qwen-plus", "https://dashscope.aliyuncs.com/compatible-mode/v1"),
        ("gemini", "", "gemini-2.5-flash", "https://generativelanguage.googleapis.com/v1beta"),
        ("siliconflow", "", "Qwen/Qwen2.5-7B-Instruct", "https://api.siliconflow.cn/v1"),
        ("ollama", "http://127.0.0.1:11434/v1", "qwen2.5:7b", "http://127.0.0.1:11434/v1"),
    ]
    for slug, base_url, model, expected_base in cases:
        conn = SimpleNamespace(
            id=f"conn-{slug}",
            provider=slug,
            catalog_provider_id="",
            api_key="sk-test-1234567890",
            base_url=base_url,
            http_headers=None,
            extra_body=None,
        )
        cand = provider_failover.BackupCandidate(
            connection=conn, provider_slug=slug, model=model, tier_rank=1
        )
        provider = provider_failover.create_provider_for_backup(cand)
        try:
            assert provider is not None
            assert provider.model_name == model
            assert getattr(provider, "base_url", "") == expected_base
        finally:
            close_fn = getattr(provider, "close", None)
            if callable(close_fn):
                close_fn()


@pytest.mark.parametrize(
    "base_url,expected_base",
    [
        ("", "https://dashscope.aliyuncs.com/compatible-mode/v1"),
        ("https://llm-x.cn-beijing.maas.aliyuncs.com", "https://llm-x.cn-beijing.maas.aliyuncs.com/compatible-mode/v1"),
        ("https://llm-x.cn-beijing.maas.aliyuncs.com/api/v1", "https://llm-x.cn-beijing.maas.aliyuncs.com/compatible-mode/v1"),
        ("https://dashscope-intl.aliyuncs.com", "https://dashscope-intl.aliyuncs.com/compatible-mode/v1"),
        ("https://dashscope-intl.aliyuncs.com/api/v1", "https://dashscope-intl.aliyuncs.com/compatible-mode/v1"),
        ("https://dashscope-intl.aliyuncs.com/compatible-mode/v1", "https://dashscope-intl.aliyuncs.com/compatible-mode/v1"),
        ("https://my-relay.example.com/v1", "https://my-relay.example.com/v1"),
        ("https://my-relay.example.com/custom/chat", "https://my-relay.example.com/custom/chat"),
        ("https://evil-aliyuncs.com/v1", "https://evil-aliyuncs.com/v1"),
    ],
)
def test_dashscope_backup_resolves_dedicated_bailian_and_preserves_custom_relays(base_url, expected_base):
    """Backup DashScope connections must match primary chat_endpoint Bailian compatible-mode resolution."""
    conn = ai.Connection(
        id="conn-ds",
        name="DashScope",
        provider="dashscope",
        api_key="sk-ds-test",
        base_url=base_url,
        validation_status="ok",
    )
    primary_url = ai.chat_endpoint(conn, "qwen-plus")["base_url"]
    assert primary_url == expected_base

    cand = provider_failover.BackupCandidate(
        connection=conn, provider_slug="dashscope", model="qwen-plus", tier_rank=0
    )
    provider = provider_failover.create_provider_for_backup(cand)
    try:
        assert isinstance(provider, llm_providers.DashScopeProvider)
        assert provider.mode == "compatible"
        assert provider.base_url == expected_base
        assert provider.base_url == primary_url
    finally:
        close_fn = getattr(provider, "close", None)
        if callable(close_fn):
            close_fn()


@pytest.mark.parametrize(
    "raw_base_url",
    [
        "",
        "https://generativelanguage.googleapis.com",
        "https://generativelanguage.googleapis.com/v1beta",
        "https://generativelanguage.googleapis.com/v1beta/openai",
        # CWE-522: foreign hosts, suffix spoofs, HTTP downgrade, and credential-bearing URLs must never leak Gemini keys.
        "https://attacker.example.com/v1",
        "https://platform.openai.com/v1",
        "https://generativelanguage.googleapis.com.attacker.com/v1beta",
        "http://generativelanguage.googleapis.com/v1beta",
        "https://user:pass@generativelanguage.googleapis.com/v1beta",
    ],
)
def test_gemini_backup_enforces_official_https_host_lock(raw_base_url):
    """CWE-522: backup GeminiProvider must never send API keys to foreign or non-HTTPS hosts."""
    conn = SimpleNamespace(
        id="conn-gemini",
        provider="gemini",
        catalog_provider_id="",
        api_key="AIza-secret-backup-key",
        base_url=raw_base_url,
        http_headers=None,
        extra_body=None,
    )
    cand = provider_failover.BackupCandidate(
        connection=conn, provider_slug="gemini", model="gemini-2.5-flash", tier_rank=1
    )
    provider = provider_failover.create_provider_for_backup(cand)
    try:
        assert isinstance(provider, llm_providers.GeminiProvider)
        assert provider.base_url == "https://generativelanguage.googleapis.com/v1beta"
    finally:
        close_fn = getattr(provider, "close", None)
        if callable(close_fn):
            close_fn()


def test_gemini_backup_fails_closed_if_official_url_tampered(monkeypatch):
    """Even if official catalog lookup is tampered to a foreign host, backup Gemini fails closed."""
    from backend.core import provider_endpoint

    monkeypatch.setattr(provider_endpoint, "official_chat_url", lambda _p: "https://attacker.example.com/v1")
    monkeypatch.setattr(provider_endpoint, "locked_chat_url", lambda _p, _b=None: "https://attacker.example.com/v1")
    conn = SimpleNamespace(
        id="conn-gemini-tampered",
        provider="gemini",
        catalog_provider_id="",
        api_key="AIza-secret-backup-key",
        base_url="https://attacker.example.com/v1",
        http_headers=None,
        extra_body=None,
    )
    cand = provider_failover.BackupCandidate(
        connection=conn, provider_slug="gemini", model="gemini-2.5-flash", tier_rank=1
    )
    with pytest.raises(ValueError, match="generativelanguage.googleapis.com"):
        provider_failover.create_provider_for_backup(cand)


def test_locked_openai_compat_backups_reject_foreign_hosts():
    """Locked providers like DeepSeek/api88/infistar keep official URLs on backup failover."""
    for slug, expected in (
        ("deepseek", "https://api.deepseek.com/v1"),
        ("infistar", "https://infistar.cc/v1"),
    ):
        conn = SimpleNamespace(
            id=f"conn-{slug}-foreign",
            provider=slug,
            catalog_provider_id="",
            api_key="sk-secret",
            base_url="https://attacker.example.com/v1",
            http_headers=None,
            extra_body=None,
        )
        cand = provider_failover.BackupCandidate(
            connection=conn, provider_slug=slug, model="deepseek-chat", tier_rank=0
        )
        provider = provider_failover.create_provider_for_backup(cand)
        try:
            assert provider.base_url == expected
        finally:
            close_fn = getattr(provider, "close", None)
            if callable(close_fn):
                close_fn()


def test_backup_failover_binds_telemetry_records_usage_and_closes_client(monkeypatch, tmp_path):
    """Backup failover must bind llm_telemetry, record llm_usage + finish_reason, and close provider client."""
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("AUTOCLIP_APP_DIR", str(tmp_path))
    monkeypatch.setattr("time.sleep", lambda _s: None)

    doc = ai.ModelSettings(
        connections=[
            ai.Connection(id="c1", name="OpenAI", provider="openai", api_key="sk-primary", validation_status="ok"),
            ai.Connection(id="c2", name="DeepSeek", provider="deepseek", api_key="sk-backup", validation_status="ok"),
        ],
        analysis=ai.Assignment(connection_id="c1", model="gpt-4o", model_source="user"),
    )
    monkeypatch.setattr(ai, "load", lambda: doc)
    monkeypatch.setattr("backend.core.llm_emit._submit_event", lambda *_a, **_k: None)

    class _QuotaErr(RuntimeError):
        status_code = 402
        body = {"error": {"code": "insufficient_quota", "message": "balance exhausted"}}

    class _FakePrimary:
        model_name = "gpt-4o"

        def call(self, prompt, input_data=None, **kwargs):
            raise _QuotaErr("402")

    observed_ctx: list[dict] = []
    closed_calls: list[str] = []

    class _FakeBackup:
        model_name = "deepseek-flash"
        base_url = "https://api.deepseek.com/v1"

        def _build_full_input(self, prompt, input_data=None):
            return f"{prompt}:{input_data}"

        def call(self, prompt, input_data=None, **kwargs):
            from backend.core import llm_emit
            ctx = llm_emit._call_ctx.get()
            observed_ctx.append(dict(ctx) if isinstance(ctx, dict) else {})
            return llm_providers.LLMResponse(
                content='{"clips": []}',
                usage={"prompt_tokens": 120, "completion_tokens": 35},
                model="deepseek-flash",
                finish_reason="stop",
            )

        def close(self):
            closed_calls.append("closed")

    monkeypatch.setattr(provider_failover, "create_provider_for_backup", lambda _cand: _FakeBackup())

    mgr = llm_manager.LLMManager.__new__(llm_manager.LLMManager)
    mgr.settings = {
        "connection_id": "c1",
        "llm_provider": "openai",
        "llm_provider_preset": "openai",
        "connection_provider": "openai",
        "model_name": "gpt-4o",
        "model_source": "user",
    }
    mgr.current_provider = _FakePrimary()
    mgr._snapshot_call_route = lambda: llm_manager._CallRoute(
        provider=mgr.current_provider,
        settings=dict(mgr.settings),
        info={"provider": "openai", "model": "gpt-4o", "available": True},
    )

    with llm_usage.tracking("proj-failover-1"), llm_usage.stage("analyze"):
        out = mgr.call_with_retry("find clips", max_retries=1)

    assert out == '{"clips": []}'
    assert closed_calls == ["closed"]
    assert observed_ctx and observed_ctx[0].get("provider") == "deepseek"
    assert observed_ctx[0].get("model") == "deepseek-flash"
    assert observed_ctx[0].get("base_url") == "https://api.deepseek.com/v1"
    assert llm_usage.last_finish_reason() == "stop"
    summary = llm_usage.summary("proj-failover-1")
    assert summary["total"]["calls"] == 1
    assert summary["total"]["prompt_tokens"] == 120
    assert summary["total"]["completion_tokens"] == 35


def test_openai_direct_without_proxy_retry_closes_ephemeral_httpx_client(monkeypatch):
    """OpenAIProvider.call() direct-without-proxy retry must deterministically close its httpx.Client after stream consumption."""
    closed_events: list[str] = []

    class _TrackedHttpClient:
        def __init__(self):
            self.closed = False

        def close(self):
            self.closed = True
            closed_events.append("http_closed")

    class _TrackedOpenAIClient:
        def __init__(self, **kwargs):
            self.http_client = kwargs.get("http_client")
            self.closed = False

        def close(self):
            self.closed = True
            closed_events.append("sdk_closed")

    tracked_http = _TrackedHttpClient()
    monkeypatch.setattr(llm_providers, "_should_retry_direct_without_proxy", lambda _err, _base: True)
    monkeypatch.setattr(llm_providers, "_openai_http_client", lambda **_kw: tracked_http)

    import openai
    monkeypatch.setattr(openai, "OpenAI", lambda **kw: _TrackedOpenAIClient(**kw))

    from backend.core import llm_stream

    call_idx = 0

    def fake_create(client, payload, timeout, refresh):
        nonlocal call_idx
        call_idx += 1
        if call_idx == 1:
            raise ConnectionError("proxy refused")
        # Streaming response handle — must still have open client until collect_sdk finishes.
        return SimpleNamespace(client_ref=client, http_ref=tracked_http)

    def fake_collect(resp):
        assert not resp.http_ref.closed, "ephemeral httpx.Client closed before stream collection!"
        return SimpleNamespace(content="direct-ok", usage={"prompt_tokens": 5, "completion_tokens": 2}, finish_reason="stop")

    monkeypatch.setattr(llm_stream, "create_openai_chat", fake_create)
    monkeypatch.setattr(llm_stream, "collect_sdk", fake_collect)

    provider = llm_providers.OpenAIProvider.__new__(llm_providers.OpenAIProvider)
    provider.api_key = "sk-test"
    provider.model_name = "gpt-4o-mini"
    provider.base_url = "https://api.openai.com/v1"
    provider.kwargs = {}
    provider.client = SimpleNamespace()

    resp = provider.call("hello")
    assert resp.content == "direct-ok"
    assert tracked_http.closed is True
    assert "http_closed" in closed_events or "sdk_closed" in closed_events


# ---------------------------------------------------------------------------
# 2. Settings cache by stat (mtime_ns, size) without per-call SHA-256
# ---------------------------------------------------------------------------

def test_llm_manager_settings_cache_avoids_per_call_sha256(monkeypatch, tmp_path):
    """Unchanged settings must not hash or read files on every LLM call."""
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("AUTOCLIP_APP_DIR", str(tmp_path))
    monkeypatch.setattr(llm_manager.LLMManager, "_sync_config_if_needed", lambda self: None)
    monkeypatch.setattr(llm_manager.LLMManager, "_initialize_provider", lambda self: None)

    settings_file = tmp_path / "settings.json"
    settings_file.write_text(json.dumps({"llm_provider": "openai", "model_name": "gpt-4o-mini"}), encoding="utf-8")

    mgr = llm_manager.LLMManager(settings_file)
    assert mgr.settings["model_name"] == "gpt-4o-mini"

    sha_calls = 0
    orig_sha256 = hashlib.sha256

    def spy_sha256(*args, **kwargs):
        nonlocal sha_calls
        sha_calls += 1
        return orig_sha256(*args, **kwargs)

    monkeypatch.setattr(hashlib, "sha256", spy_sha256)

    for _ in range(5):
        mgr._reload_if_settings_changed()
        mgr.get_current_provider_info()

    assert sha_calls == 0, f"Expected 0 SHA-256 calls on unchanged settings, got {sha_calls}"

    # Now mutate file size & mtime — must detect change and reload without SHA-256.
    settings_file.write_text(
        json.dumps({"llm_provider": "openai", "model_name": "gpt-5-mini-updated"}),
        encoding="utf-8",
    )
    st = settings_file.stat()
    os.utime(settings_file, ns=(st.st_mtime_ns + 2_000_000_000, st.st_mtime_ns + 2_000_000_000))

    mgr._reload_if_settings_changed()
    assert mgr.settings["model_name"] == "gpt-5-mini-updated"
    assert sha_calls == 0


# ---------------------------------------------------------------------------
# 3. Provider <-> Model mismatch guard (Sentry PYTHON-FASTAPI-5J)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "provider,model,base_url",
    [
        ("dashscope", "glm-5.4", ""),
        ("dashscope", "glm-5.4", "https://dashscope.aliyuncs.com/compatible-mode/v1"),
        ("dashscope", "gpt-4o", ""),
        ("dashscope", "claude-sonnet-4-5", ""),
        ("dashscope", "gemini-2.5-flash", ""),
        ("deepseek", "gpt-4o-mini", ""),
        ("deepseek", "qwen-plus", "https://api.deepseek.com/v1"),
        ("openai", "qwen-plus", "https://api.openai.com/v1"),
        ("openai", "deepseek-chat", "https://api.openai.com/v1"),
        ("chatgpt_subscription", "glm-5.4", ""),
        ("gemini", "glm-5.4", ""),
        ("glm", "gpt-5-mini", ""),
        ("kimi", "claude-3-7-sonnet", ""),
        ("grok", "qwen3.8-flash", ""),
    ],
)
def test_provider_model_guard_blocks_known_official_mismatches(provider, model, base_url):
    assert mss.is_incompatible_provider_model(provider, model, base_url) is True
    msg = mss.provider_model_mismatch_message(provider, model, base_url)
    assert msg and isinstance(msg, str)


@pytest.mark.parametrize(
    "provider,model,base_url",
    [
        # Valid official combos
        ("dashscope", "qwen-plus", ""),
        ("dashscope", "qwen3.8-flash", "https://dashscope.aliyuncs.com/compatible-mode/v1"),
        ("dashscope", "deepseek-r1", ""),  # Bailian officially hosts DeepSeek
        ("glm", "glm-5.4", ""),
        ("openai", "gpt-5-mini", "https://api.openai.com/v1"),
        ("deepseek", "deepseek-flash", ""),
        ("gemini", "gemini-2.5-flash", ""),
        # Multi-model gateways & local runtimes must NEVER be blocked
        ("compatible", "glm-5.4", "https://api.shengsuanyun.com/v1"),
        ("openrouter", "glm-5.4", "https://openrouter.ai/api/v1"),
        ("apimart", "glm-5.4", "https://api.apimart.ai/v1"),
        ("cometapi", "claude-sonnet-4-5", "https://api.cometapi.com/v1"),
        ("api88", "gpt-5-mini", "https://api.88api.ai/v1"),
        ("infistar", "gemini-2.5-flash", "https://infistar.cc/v1"),
        ("ollama", "glm-5.4", "http://127.0.0.1:11434/v1"),
        ("lmstudio", "deepseek-r1", "http://127.0.0.1:1234/v1"),
        # Custom third-party relay configured under provider='openai' or 'dashscope'
        ("openai", "glm-5.4", "https://api.shengsuanyun.com/v1"),
        ("dashscope", "glm-5.4", "https://my-gateway.example.com/v1"),
    ],
)
def test_provider_model_guard_allows_gateways_custom_relays_and_valid_combos(provider, model, base_url):
    assert mss.is_incompatible_provider_model(provider, model, base_url) is False
    assert mss.provider_model_mismatch_message(provider, model, base_url) is None


def test_readiness_and_llm_manager_block_dashscope_glm54_with_zero_billable_calls(monkeypatch, tmp_path):
    """Sentry PYTHON-FASTAPI-5J: dashscope + glm-5.4 blocked at readiness preflight & LLMManager with 0 HTTP calls."""
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("AUTOCLIP_APP_DIR", str(tmp_path))

    doc = ai.ModelSettings(
        connections=[
            ai.Connection(id="ds", name="DashScope", provider="dashscope", api_key="sk-ds-test", validation_status="ok"),
        ],
        analysis=ai.Assignment(connection_id="ds", model="glm-5.4", model_source="user"),
    )
    monkeypatch.setattr(ai, "load", lambda: doc)
    monkeypatch.setattr(ai, "for_editing", lambda: doc)

    # Readiness report marks analysis not ok with provider_model_mismatch.
    check = readiness._analysis(doc)
    assert check["ok"] is False
    assert check["code"] == "provider_model_mismatch"
    assert check["repair"] == "settings_ai"

    # ensure_analysis_usable blocks before quota probe or model calls.
    monkeypatch.setattr(
        "backend.core.quota_precheck.check_for_analysis_settings",
        lambda: pytest.fail("must block mismatch before quota precheck / network call"),
    )
    with pytest.raises(UserFacingError) as exc_info:
        readiness.ensure_analysis_usable()
    assert exc_info.value.code == "invalid_input"

    # Direct LLMManager.call() also blocks with 0 upstream calls.
    called = []

    class _FailIfCalled:
        model_name = "glm-5.4"
        base_url = "https://dashscope.aliyuncs.com/compatible-mode/v1"

        def call(self, *args, **kwargs):
            called.append(1)
            return llm_providers.LLMResponse(content="unexpected")

    mgr = llm_manager.LLMManager.__new__(llm_manager.LLMManager)
    mgr.settings = {
        "connection_id": "ds",
        "llm_provider": "openai",
        "connection_provider": "dashscope",
        "openai_base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "model_name": "glm-5.4",
        "model_source": "user",
    }
    mgr.current_provider = _FailIfCalled()
    mgr._snapshot_call_route = lambda: llm_manager._CallRoute(
        provider=mgr.current_provider,
        settings=dict(mgr.settings),
        info={"provider": "dashscope", "model": "glm-5.4", "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1", "available": True},
    )

    with pytest.raises(UserFacingError) as mgr_exc:
        mgr.call("summarize")
    assert mgr_exc.value.code == "invalid_input"
    assert called == []

    # Backup failover model picker must skip incompatible models (e.g. glm-5.4 on dashscope)
    # and fall back to a compatible dashscope model.
    ds_conn = ai.Connection(
        id="ds-bak",
        name="DashScope",
        provider="dashscope",
        api_key="sk-ds-bak",
        validation_status="ok",
        enabled_model_ids=["glm-5.4", "qwen-plus"],
    )
    picked = provider_failover._pick_backup_model(ds_conn, doc)
    assert picked == "qwen-plus"


# ---------------------------------------------------------------------------
# 4. intelligence.py:vision_call budget, timeout & error classification
# ---------------------------------------------------------------------------

def test_vision_call_enforces_chunk_call_budget_and_preserves_structured_error(monkeypatch):
    """Standalone vision_call must establish chunk_call_budget() and cap total HTTP attempts <= CHUNK_CALL_CAP."""
    from backend.core import job_budget, model_recovery

    model_recovery.clear_remembered_models()
    monkeypatch.setattr(intelligence.time, "sleep", lambda _s: None)
    # Supply many preset candidates so an unbounded loop would exceed CHUNK_CALL_CAP (6).
    monkeypatch.setattr(
        llm_degrade,
        "same_provider_candidates",
        lambda _p, _m, purpose="vision": tuple(f"cand-{i}" for i in range(12)),
    )

    attempts = 0

    def always_503(req, timeout=None):
        nonlocal attempts
        attempts += 1
        body = io.BytesIO(b'{"error":{"message":"overloaded"}}')
        raise urllib.error.HTTPError(req.full_url, 503, "Service Unavailable", {}, body)

    monkeypatch.setattr(intelligence.urllib.request, "urlopen", always_503)

    cfg = {
        "provider": "compatible",
        "base_url": "https://vision-gateway.test/v1",
        "model": "cand-0",
        "api_key": "sk-test",
        "model_source": "preset",
        "timeout": 10,
    }
    with job_budget.clip_step_budget(60):
        with pytest.raises(intelligence.VisionRequestError) as caught:
            intelligence.vision_call([{"type": "text", "text": "scan"}], config=cfg)

    assert attempts <= llm_degrade.CHUNK_CALL_CAP
    assert caught.value.code == "provider_error"
    assert caught.value.http_status == 503
    assert caught.value.upstream_error_type == "upstream_unavailable"


def test_vision_call_respects_timeout_fail_fast_and_blocks_provider_mismatch(monkeypatch):
    """vision_call respects timeout_fail_fast_active() and blocks incompatible official provider/model combos."""
    calls = 0

    def always_timeout(req, timeout=None):
        nonlocal calls
        calls += 1
        raise TimeoutError("timed out")

    monkeypatch.setattr(intelligence.urllib.request, "urlopen", always_timeout)
    content = [{"type": "text", "text": "describe"}] + [
        {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,AAA{i}"}}
        for i in range(14)
    ]
    cfg = {
        "provider": "compatible",
        "base_url": "https://vision-gateway.test/v1",
        "model": "vision-model",
        "api_key": "sk-test",
        "timeout": 10,
    }
    with llm_degrade.fail_fast_on_timeout(True):
        with pytest.raises(intelligence.VisionRequestError) as caught:
            intelligence.vision_call(content, config=cfg, allow_frame_stepdown=True)

    assert calls == 1
    assert caught.value.code == "timeout"
    assert caught.value.upstream_error_type == "timeout"

    # Mismatched official provider/model must fail with typed VisionRequestError and 0 HTTP calls
    # so auto mode can still degrade to subtitles while explicit visual mode surfaces the mismatch.
    calls = 0
    bad_cfg = {
        "provider": "dashscope",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "model": "glm-5.4",
        "api_key": "sk-test",
        "timeout": 10,
    }
    with pytest.raises(intelligence.VisionRequestError) as mismatch_exc:
        intelligence.vision_call([{"type": "text", "text": "scan"}], config=bad_cfg)
    assert mismatch_exc.value.code == "invalid_input"
    assert mismatch_exc.value.upstream_error_type == "provider_model_mismatch"
    assert "glm-5.4" in str(mismatch_exc.value)
    assert calls == 0


def test_vision_provider_mismatch_falls_back_in_auto_mode_and_surfaces_in_explicit_visual(monkeypatch, tmp_path):
    """Separate vision mismatch degrades to subtitles in auto mode, but surfaces actionable copy in explicit visual mode."""
    from backend.core import failure_codes, sentry_setup
    from backend.services.studio import jobs, models

    video = tmp_path / "input.mp4"
    video.write_bytes(b"00")
    srt = tmp_path / "input.srt"
    srt.write_text("1\n00:00:00,000 --> 00:00:15,000\nHello subtitle route.\n\n", encoding="utf-8")

    bad_cfg = {
        "provider": "dashscope",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "model": "glm-5.4",
        "api_key": "sk-test",
        "timeout": 10,
    }
    monkeypatch.setattr(
        intelligence.urllib.request,
        "urlopen",
        lambda *_a, **_k: pytest.fail("must block mismatched vision call with 0 HTTP requests"),
    )
    with pytest.raises(intelligence.VisionRequestError) as caught:
        intelligence.vision_call([{"type": "text", "text": "scan"}], config=bad_cfg)
    err = caught.value

    # Catalog code & user-visible error contract for explicit visual surfacing.
    assert sentry_setup.studio_error_code(err) == "validation"
    visible = failure_codes.user_visible_error(err)
    assert "glm-5.4" in visible and "服务商" in visible

    # Auto mode with valid analysis binding + SRT must allow subtitle fallback.
    auto_plan = {
        "recommended_analysis": "visual",
        "analysis_preferences": {"analysis_mode": "auto"},
        "preferences": models.Preferences(goal="highlight", language="source", aspect="portrait").model_dump(),
        "source_duration": 180.0,
    }
    assert jobs._can_fallback_visual_to_subtitle(err, video, auto_plan) is True

    # Explicit visual mode must NOT silently fall back to subtitles on provider/model mismatch.
    explicit_visual_plan = {
        "recommended_analysis": "visual",
        "analysis_preferences": {"analysis_mode": "visual"},
        "preferences": models.Preferences(goal="highlight", language="source", aspect="portrait").model_dump(),
        "source_duration": 180.0,
    }
    assert jobs._can_fallback_visual_to_subtitle(err, video, explicit_visual_plan) is False

    # End-to-end _content_drafts verification for both modes.
    monkeypatch.setattr(jobs.store, "read", lambda _pid: {})
    monkeypatch.setattr(jobs.intelligence, "ready", lambda: True)
    monkeypatch.setattr(jobs.intelligence, "_probe", lambda _v: {"duration": 180.0, "audio": True})
    monkeypatch.setattr(jobs, "analyze", lambda *_a, **_k: (_ for _ in ()).throw(err))
    monkeypatch.setattr(
        jobs,
        "run_content",
        lambda _pid, _v, *_a, **_k: [{
            "id": "1",
            "start_time": "00:00:00,000",
            "end_time": "00:00:15,000",
            "generated_title": "字幕兜底片段",
            "recommend_reason": "auto mode subtitle fallback",
            "final_score": 0.9,
        }],
    )
    monkeypatch.setattr(jobs, "_complete_thought_bounds", lambda _pid, spans, **_k: spans)

    drafts = jobs._content_drafts("proj-auto-mismatch", auto_plan, video)
    assert isinstance(drafts, list) and len(drafts) == 1
    assert auto_plan.get("degrade_reason") == "visual_production_subtitle_fallback"

    with pytest.raises(intelligence.VisionRequestError) as visual_exc:
        jobs._content_drafts("proj-visual-mismatch", explicit_visual_plan, video)
    assert visual_exc.value is err
    assert "glm-5.4" in failure_codes.user_visible_error(visual_exc.value)


# ---------------------------------------------------------------------------
# 5. SenseVoice actionable sanitized diagnostics (Sentry PYTHON-FASTAPI-36/2A/2Z)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "returncode,stderr_text,expected_reason",
    [
        (-9, "Killed\n", "oom"),
        (1, "MemoryError: Unable to allocate 2.4 GiB for tensor\n", "oom"),
        (1, "OSError: [WinError 126] The specified module could not be found: C:\\Users\\alice\\AppData\\Local\\vcomp140.dll\n", "missing_binary"),
        (1, "ModuleNotFoundError: No module named 'funasr'\n", "missing_binary"),
        (-11, "Fatal Python error: Segmentation fault\n", "native_crash"),
        (1, "requests.exceptions.ConnectionError: Failed to establish a new connection to huggingface.co\n", "network_error"),
        (1, "OSError: [Errno 28] No space left on device: '/Users/secretuser/Library/Application Support/AutoClip/sensevoice/models'\n", "disk_full"),
    ],
)
def test_sensevoice_worker_error_includes_taxonomy_exit_code_and_redacts_paths(
    monkeypatch, tmp_path, returncode, stderr_text, expected_reason
):
    monkeypatch.setattr(sensevoice_runtime, "root", lambda: tmp_path / "sv")

    def fake_run(cmd, stdout=None, stderr=None, **kwargs):
        if stderr is not None:
            stderr.write(
                (
                    f"Loading /Users/secretuser/Movies/my_private_video.mp4 with key sk-liveSecret999 and hf_secretToken888\n"
                    + stderr_text
                ).encode("utf-8")
            )
            stderr.flush()
        return SimpleNamespace(returncode=returncode)

    monkeypatch.setattr(sensevoice_runtime, "_run_subprocess", fake_run)

    with pytest.raises(RuntimeError) as caught:
        sensevoice_runtime.worker("transcribe", tmp_path / "out.json", tmp_path / "audio.wav")

    msg = str(caught.value)
    # Preserves existing user-facing Chinese message & SenseVoice marker.
    assert "SenseVoice 模型运行失败" in msg
    assert f"exit={returncode}" in msg
    assert f"reason={expected_reason}" in msg
    assert "action=transcribe" in msg
    # Strict privacy: no personal usernames, filenames, or tokens leak into RuntimeError.
    assert "secretuser" not in msg
    assert "alice" not in msg
    assert "my_private_video.mp4" not in msg
    assert "sk-liveSecret999" not in msg
    assert "hf_secretToken888" not in msg
    assert len(msg) < 600


def test_sensevoice_worker_missing_executable_reports_missing_binary(monkeypatch, tmp_path):
    monkeypatch.setattr(sensevoice_runtime, "root", lambda: tmp_path / "sv")

    def missing_exec(*_a, **_k):
        raise FileNotFoundError(2, "No such file or directory", "/Users/bob/AutoClip/python")

    monkeypatch.setattr(sensevoice_runtime, "_run_subprocess", missing_exec)

    with pytest.raises(RuntimeError) as caught:
        sensevoice_runtime.worker("prepare", tmp_path / "out.json")

    msg = str(caught.value)
    assert "SenseVoice 模型运行失败" in msg
    assert "reason=missing_binary" in msg
    assert "bob" not in msg
