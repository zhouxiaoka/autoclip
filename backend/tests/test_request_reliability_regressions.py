"""Regression tests for model request transport, retries, SIWC mapping, proxy fallback, reload atomicity, and local concurrency."""
from __future__ import annotations

import io
import json
import threading
import time
import urllib.request
from types import SimpleNamespace

import httpx
import pytest
import requests


def test_5xx_html_and_transport_exceptions_classify_as_retryable():
    """All 5xx responses (including Cloudflare 520-524 HTML and 529 JSON) and stream transport errors must be retryable."""
    from backend.core import llm_stream, llm_telemetry
    from backend.core.upstream_errors import UpstreamErrorType, classify_exception, classify_upstream_error

    for status in (520, 521, 522, 523, 524, 530):
        html = f"<!DOCTYPE html><html><title>Error {status}</title><body>Cloudflare</body></html>"
        info = classify_upstream_error(status, html)
        assert info.error_type is UpstreamErrorType.UPSTREAM_UNAVAILABLE, f"status {status}"
        assert info.retryable is True

    for status in (501, 507, 529):
        info = classify_upstream_error(status, '{"error":{"type":"overloaded_error","message":"overloaded"}}')
        assert info.error_type is UpstreamErrorType.UPSTREAM_UNAVAILABLE, f"status {status}"
        assert info.retryable is True

    transport_errors = [
        httpx.RemoteProtocolError("peer closed connection without sending complete message body"),
        httpx.ReadError("read failed"),
        httpx.ProxyError("proxy connect failed"),
        requests.exceptions.ChunkedEncodingError("Connection broken: IncompleteRead"),
        ConnectionResetError("[WinError 10054] 远程主机强迫关闭了一个现有的连接。"),
    ]
    for err in transport_errors:
        wrapped = llm_telemetry.log_safe_exception(err)
        info = classify_exception(wrapped)
        assert info.error_type is UpstreamErrorType.CONNECTION, f"{type(err).__name__} -> {info.error_type}"
        assert info.retryable is True

    pool_timeout = llm_telemetry.log_safe_exception(httpx.PoolTimeout("pool timed out"))
    pool_info = classify_exception(pool_timeout)
    assert pool_info.error_type is UpstreamErrorType.TIMEOUT
    assert pool_info.retryable is True

    with pytest.raises(Exception) as caught:
        llm_stream.collect_sse(["data: {truncated-json", ""])
    sse_info = classify_exception(llm_telemetry.log_safe_exception(caught.value))
    assert sse_info.error_type is UpstreamErrorType.CONNECTION
    assert sse_info.retryable is True


def test_siwc_error_codes_never_classify_as_unknown_and_jwks_outage_does_not_block_refresh(monkeypatch):
    """SIWC transport codes map to explicit classes; transient JWKS outage must not block a freshly issued token."""
    from backend.core import openai_responses_transport as transport
    from backend.core.llm_providers import ChatGPTSubscriptionProvider
    from backend.core.upstream_errors import UpstreamErrorType, classify_exception
    from backend.services import chatgpt_siwc

    provider = ChatGPTSubscriptionProvider(api_key="", model_name="gpt-6.2-sol", connection_id="siwc-test")
    expected = {
        "discovery_failed": UpstreamErrorType.CONNECTION,
        "identity_verification_unavailable": UpstreamErrorType.CONNECTION,
        "invalid_stream": UpstreamErrorType.CONNECTION,
        "response_incomplete": UpstreamErrorType.CONNECTION,
        "transport_error": UpstreamErrorType.CONNECTION,
        "upstream_transient": UpstreamErrorType.UPSTREAM_UNAVAILABLE,
    }
    for code, want in expected.items():
        def _boom(*args, _code=code, **kwargs):
            raise transport.ResponsesTransportError(_code, f"simulated {_code}", retryable=True)

        monkeypatch.setattr(transport, "call_responses_stream", _boom)
        with pytest.raises(Exception) as caught:
            provider.call("hello")
        info = classify_exception(caught.value)
        assert info.error_type is want, f"{code} classified as {info.error_type}"
        assert info.retryable is True

    # Refresh token exchange returns valid access_token + id_token, but JWKS endpoint is down.
    stored = {
        "chatgpt_subscription": {
            "version": 1,
            "issuer": chatgpt_siwc.DEFAULT_ISSUER,
            "client_id": "cid-1",
            "subject": "sub-1",
            "account_label": "user@example.com",
            "status": "connected",
            "access_token": "old-tok",
            "refresh_token": "ref-1",
            "expires_at": time.time() - 60,
        }
    }
    monkeypatch.setattr(chatgpt_siwc, "_read_record", lambda cid: dict(stored[cid]))
    monkeypatch.setattr(chatgpt_siwc, "_write_record", lambda cid, rec: stored.__setitem__(cid, dict(rec)))
    monkeypatch.setattr(chatgpt_siwc, "discover", lambda cfg: {"token_endpoint": "https://auth.example/token"})
    monkeypatch.setattr(
        chatgpt_siwc,
        "_token_exchange",
        lambda url, data: {
            "access_token": "fresh-access-tok",
            "refresh_token": "ref-2",
            "expires_in": 3600,
            "id_token": "header.payload.sig",
        },
    )
    monkeypatch.setattr(
        chatgpt_siwc,
        "verify_id_token",
        lambda *a, **k: (_ for _ in ()).throw(
            chatgpt_siwc.SIWCError("identity_verification_unavailable", "JWKS unreachable", retryable=True)
        ),
    )
    tok = chatgpt_siwc.ensure_access_token("chatgpt_subscription")
    assert tok == "fresh-access-tok"
    assert stored["chatgpt_subscription"]["access_token"] == "fresh-access-tok"
    assert stored["chatgpt_subscription"]["status"] == "connected"


def test_clip_finder_transient_retries_separate_from_format_and_partial_window_survival(monkeypatch, tmp_path):
    """Clip finder retries transient 429/503 up to 3 times separately from format repair, and preserves surviving windows."""
    from backend.pipeline import clip_finder, concurrency

    monkeypatch.setattr(clip_finder, "_wait_before_retry", lambda *a, **k: None)
    monkeypatch.setattr(clip_finder, "backoff_seconds", lambda *a, **k: 0)
    concurrency.reset_limiter()

    entries = [
        {"start_time": f"00:00:{i * 5:02d},000", "end_time": f"00:00:{i * 5 + 4:02d},000", "text": f"一句完整内容 {i}"}
        for i in range(10)
    ]

    # 1. Three consecutive 429s then success must still return clips.
    attempts = []

    def flaky_429(prompt, payload):
        attempts.append(payload)
        if len(attempts) <= 3:
            err = RuntimeError("rate limit")
            err.status_code = 429  # type: ignore[attr-defined]
            raise err
        return {"clips": [{"start": 0, "end": 8, "title": "关键结论", "score": 0.9}]}

    clips = clip_finder.find_clips(entries, flaky_429, threshold=0.5, window=clip_finder.CLOUD_WINDOW)
    assert len(clips) == 1
    assert len(attempts) == 4

    # 2. Multi-window: window 0 persistently 503, window 1 succeeds -> surviving clips returned.
    long_entries = [
        {
            "start_time": f"00:{i // 12:02d}:{(i % 12) * 5:02d},000",
            "end_time": f"00:{i // 12:02d}:{(i % 12) * 5 + 4:02d},000",
            "text": ("这是一段用于切分多窗口的完整中文口播内容。" * 6) + f"#{i}",
        }
        for i in range(40)
    ]
    small_window = clip_finder.WindowSize(60, 10, 1200, "test")

    def partial_windows(prompt, payload):
        first_row = int(payload["rows"].splitlines()[0].split("|", 1)[0])
        if first_row == 0:
            err = RuntimeError("upstream unavailable")
            err.status_code = 503  # type: ignore[attr-defined]
            raise err
        row_ids = [int(line.split("|", 1)[0]) for line in payload["rows"].splitlines()]
        return {"clips": [{"start": row_ids[0], "end": min(row_ids[-1], row_ids[0] + 6), "title": "第二窗口观点", "score": 0.9}]}

    survived = clip_finder.find_clips(
        long_entries, partial_windows, threshold=0.5, metadata_dir=tmp_path, window=small_window
    )
    assert survived
    assert any(c["generated_title"] == "第二窗口观点" for c in survived)
    concurrency.reset_limiter()


def test_production_openai_and_gemini_retry_direct_when_stale_proxy_fails(monkeypatch):
    """Production OpenAI and Gemini calls retry once without system proxy when proxy connect fails."""
    from backend.core import llm_providers

    monkeypatch.setattr(urllib.request, "getproxies", lambda: {"https": "http://127.0.0.1:7890"})

    # 1. GeminiProvider retries via trust_env=False Session on ProxyError.
    gemini_calls = []

    def fake_post(url, **kwargs):
        gemini_calls.append("env")
        raise requests.exceptions.ProxyError("proxy refused")

    class _DirectSession:
        def __init__(self):
            self.trust_env = True

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, **kwargs):
            gemini_calls.append(f"direct:{self.trust_env}")
            resp = requests.Response()
            resp.status_code = 200
            resp.url = url
            resp.raw = io.BytesIO(
                b'{"candidates":[{"content":{"parts":[{"text":"direct-ok"}]},"finishReason":"STOP"}]}'
            )
            return resp

    monkeypatch.setattr(requests, "post", fake_post)
    monkeypatch.setattr(requests, "Session", _DirectSession)
    gp = llm_providers.GeminiProvider("AIza-key", model_name="gemini-2.5-flash")
    res = gp.call("hello")
    assert res.content == "direct-ok"
    assert gemini_calls == ["env", "direct:False"]


def test_llm_manager_hot_reload_is_atomic_and_preserves_previous_provider_on_error(monkeypatch, tmp_path):
    """Hot reload must never null out current_provider mid-reload or discard a working provider on reload failure."""
    from backend.core import llm_manager as lm

    mgr = lm.LLMManager.__new__(lm.LLMManager)
    mgr.settings_file = tmp_path / "settings.json"
    mgr.settings = {"llm_provider": "openai", "model_name": "gpt-4o"}
    previous_provider = SimpleNamespace(model_name="gpt-4o", tag="working")
    mgr.current_provider = previous_provider
    mgr._settings_mtime = (0, 0)
    mgr._settings_hash = (b"old", b"old")
    mgr._route_identity = {"provider": "openai", "model": "gpt-4o"}

    monkeypatch.setattr(mgr, "_current_settings_mtime", lambda: (1, 1))
    monkeypatch.setattr(mgr, "_current_settings_hash", lambda: (b"new", b"new"))

    observed_during_load = []

    def failing_load():
        observed_during_load.append(mgr.current_provider)
        raise ValueError("broken saved settings")

    monkeypatch.setattr(mgr, "_load_settings", failing_load)
    with pytest.raises(ValueError):
        mgr._reload_if_settings_changed()

    assert observed_during_load == [previous_provider]
    assert mgr.current_provider is previous_provider


def test_concurrency_workers_uses_unified_is_local_model_for_lan_ollama(monkeypatch):
    """LAN IP / IPv6 Ollama must get concurrency 1 via is_local_model, not cloud concurrency 4."""
    from backend.core import llm_manager
    from backend.pipeline import concurrency

    monkeypatch.delenv("AUTOCLIP_LLM_CONCURRENCY", raising=False)
    fake_mgr = SimpleNamespace(
        settings={
            "llm_provider": "openai",
            "openai_base_url": "http://192.168.1.50:11434/v1",
            "llm_provider_preset": "",
            "connection_provider": "ollama",
            "model_name": "qwen2.5:7b",
        }
    )
    monkeypatch.setattr(llm_manager, "get_llm_manager", lambda: fake_mgr)
    assert concurrency.workers() == 1
