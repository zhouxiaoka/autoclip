"""Regression tests for version-aware latest-model selection from live /models."""
from __future__ import annotations

from backend.core.llm_providers import gemini_fallback_candidates
from backend.core.provider_model_fetch import recommended_by_purpose


def test_openai_live_models_promote_newest_general_generation_ahead_of_static_candidates():
    live = [
        "gpt-4o-mini",
        "gpt-5-mini",
        "gpt-5.4-mini",
        "gpt-5.4-2026-03-05",
        "gpt-6-luna",
        "gpt-6-astra-healthcare",
        "gpt-6.1-sol",
        "gpt-6.2-astra",
        "gpt-6.2-sol",
        "gpt-image-2",
        "gpt-image-2.5-flare",
        "gpt-image-2.6-flare",
        "gpt-image-2.6-sunburst",
        "gpt-realtime-2.1",
        "tts-1",
    ]
    rec = recommended_by_purpose("openai", live)
    assert rec["analysis"][0] == "gpt-6.2-sol"
    assert "gpt-6.2-astra" in rec["analysis"][:3]
    assert "gpt-6-luna" in rec["analysis"]
    # Healthcare, dated snapshots, realtime, and TTS must never pollute automatic analysis picks.
    assert "gpt-6-astra-healthcare" not in rec["analysis"]
    assert "gpt-5.4-2026-03-05" not in rec["analysis"]
    assert "gpt-realtime-2.1" not in rec["analysis"]
    assert "tts-1" not in rec["analysis"]
    # Image slot also promotes newer gpt-image-2.6-* ahead of 2.5/2.
    assert rec["image"][0].startswith("gpt-image-2.6-")


def test_gemini_live_models_promote_gemini_4_and_38_ahead_of_retired_25_flash():
    live = [
        "gemini-2.5-flash",
        "gemini-3.5-flash-lite",
        "gemini-3.8-flash",
        "gemini-3.8-flash-tts",
        "gemini-4-argon",
        "gemini-4-carbon",
        "gemini-4-hydrogen",
        "gemini-4-neon",
        "gemini-4-live",
        "gemma-4-31b-it",
    ]
    rec = recommended_by_purpose("gemini", live)
    assert rec["analysis"][0].startswith("gemini-4-")
    assert "gemini-4-hydrogen" in rec["analysis"][:3]
    assert "gemini-3.8-flash" in rec["analysis"]
    assert "gemini-2.5-flash" not in rec["analysis"]
    assert rec["analysis"].index("gemini-3.8-flash") < rec["analysis"].index("gemini-3.5-flash-lite")
    assert "gemini-3.8-flash-tts" not in rec["analysis"]
    assert "gemini-4-live" not in rec["analysis"]
    assert "gemma-4-31b-it" not in rec["analysis"]


def test_gemini_4_404_falls_back_to_3x_flash_chain():
    chain = gemini_fallback_candidates("gemini-4-argon", 404)
    assert chain[0] == "gemini-3.8-flash"
    assert "gemini-3.5-flash-lite" in chain


def test_compact_dated_snapshots_and_cross_family_models_are_not_falsely_promoted():
    openai_rec = recommended_by_purpose(
        "openai",
        ["gpt-6-luna", "gpt-7", "gpt-7-20261201", "gpt-image-2.5", "gpt-image-3", "gpt-image-3-20261201"],
    )
    assert openai_rec["analysis"][0] == "gpt-7"
    assert "gpt-7-20261201" not in openai_rec["analysis"]
    assert openai_rec["image"][0] == "gpt-image-3"
    assert "gpt-image-3-20261201" not in openai_rec["image"]

    # Multi-family aggregators must only compare versions within the same curated family.
    apimart_rec = recommended_by_purpose(
        "apimart",
        ["qwen3.8-flash", "gemini-3.8-flash", "deepseek-v4-flash", "gpt-4o", "claude-haiku-5-5"],
    )
    assert apimart_rec["vision"] == ["qwen3.8-flash", "gemini-3.8-flash"]


def test_claude_tier_first_models_promote_newer_releases():
    from backend.core.provider_model_fetch import _strictly_newer_live_models

    newer = _strictly_newer_live_models(
        ["claude-sonnet-4-5", "claude-sonnet-4-6", "claude-opus-4-8", "claude-opus-4-8-20261201"],
        ["claude-sonnet-4-5"],
        purpose="analysis",
    )
    assert newer == ["claude-opus-4-8", "claude-sonnet-4-6"]


def test_vision_promotion_skips_text_only_models():
    rec = recommended_by_purpose(
        "dashscope",
        ["qwen3.8-flash", "qwen4-max", "qwen4-vl-plus"],
        capabilities={"qwen4-max": "text", "qwen4-vl-plus": "multimodal"},
    )
    assert "qwen4-max" not in rec["vision"]
    assert rec["vision"][0] == "qwen4-vl-plus"


def test_gemini_vision_call_keeps_untried_404_fallbacks_across_503_outside_clip_job(monkeypatch):
    import io
    import json
    import urllib.error
    import urllib.request

    from backend.services.studio import intelligence

    attempted: list[str] = []

    class _FakeResp(io.BytesIO):
        headers = {"Content-Type": "application/json"}

        def __init__(self, text: str):
            super().__init__(
                json.dumps({"candidates": [{"content": {"parts": [{"text": text}]}}]}).encode("utf-8")
            )

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    def _fake_urlopen(req, timeout=None):
        url = req.full_url
        model = url.split("/models/", 1)[1].split(":", 1)[0]
        attempted.append(model)
        if model == "gemini-4-argon":
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, io.BytesIO(b'{"error":{"message":"not found"}}'))
        if model == "gemini-3.8-flash":
            raise urllib.error.HTTPError(url, 503, "Unavailable", {}, io.BytesIO(b'{"error":{"message":"overloaded"}}'))
        return _FakeResp('{"ok": true}')

    monkeypatch.setattr(urllib.request, "urlopen", _fake_urlopen)
    monkeypatch.setattr("backend.core.job_budget.clip_job_active", lambda: False)
    result = intelligence.vision_call(
        [{"type": "text", "text": "describe"}],
        config={
            "provider": "gemini",
            "api_key": "test-key",
            "base_url": "https://generativelanguage.googleapis.com/v1beta",
            "model": "gemini-4-argon",
            "model_source": "user",
        },
    )
    assert result["ok"] is True
    assert attempted == ["gemini-4-argon", "gemini-3.8-flash", "gemini-3.5-flash-lite"]
