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
    assert rec["analysis"].index("gemini-3.8-flash") < rec["analysis"].index("gemini-2.5-flash")
    assert "gemini-3.8-flash-tts" not in rec["analysis"]
    assert "gemini-4-live" not in rec["analysis"]
    assert "gemma-4-31b-it" not in rec["analysis"]


def test_gemini_4_404_falls_back_to_3x_flash_chain():
    chain = gemini_fallback_candidates("gemini-4-argon", 404)
    assert chain[0] == "gemini-3.8-flash"
    assert "gemini-3.5-flash-lite" in chain
