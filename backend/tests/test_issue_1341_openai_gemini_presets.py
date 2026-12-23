"""Regression tests for GitHub Issue #1341:
OpenAI / ChatGPT Subscription / Gemini presets must not default to or recommend
retired 404/400 models (gpt-5, gpt-5-mini, gpt-5-nano, gpt-image-1, dall-e-3,
gemini-2.5-flash), and provider_model_fetch quality tiers must rank active
gpt-6* / gpt-5.6* / gemini-3* / gpt-image-2* / gpt-transcribe models highest.
"""
from __future__ import annotations

import json
from pathlib import Path

from backend.core import asr_model_catalog, model_catalog, provider_model_fetch

PRESETS_PATH = Path(__file__).resolve().parents[1] / "presets" / "provider_presets.json"
RETIRED_OPENAI_CHAT = {"gpt-5", "gpt-5-mini", "gpt-5-nano"}
RETIRED_OPENAI_IMAGE = {"gpt-image-1", "dall-e-3"}
RETIRED_GEMINI = {"gemini-2.5-flash"}


def _presets() -> dict:
    return json.loads(PRESETS_PATH.read_text(encoding="utf-8"))["providers"]


def test_issue_1341_openai_preset_uses_active_models_only():
    openai = _presets()["openai"]
    assert openai["default_model"] == "gpt-6-luna"
    assert model_catalog.default_model_for("openai") == "gpt-6-luna"
    assert openai["default_model"] not in RETIRED_OPENAI_CHAT
    assert openai["default_model"] in openai["catalog"]
    assert openai["candidates"]["analysis"][0] == openai["default_model"]
    assert openai["candidates"]["vision"][0] == openai["default_model"]

    assert not (set(openai["catalog"]) & RETIRED_OPENAI_CHAT)
    assert not (set(openai["candidates"]["analysis"]) & RETIRED_OPENAI_CHAT)
    assert not (set(openai["candidates"]["vision"]) & RETIRED_OPENAI_CHAT)

    assert openai["catalog_image"][0] == "gpt-image-2.5-flare"
    assert openai["candidates"]["image"][0] == "gpt-image-2.5-flare"
    assert not (set(openai["catalog_image"]) & RETIRED_OPENAI_IMAGE)
    assert not (set(openai["candidates"]["image"]) & RETIRED_OPENAI_IMAGE)

    assert openai["candidates"]["asr"][:2] == ["gpt-transcribe", "gpt-live-transcribe"]
    assert "whisper-1" in openai["candidates"]["asr"]


def test_issue_1341_openai_asr_models_routed_in_asr_catalog():
    assert asr_model_catalog.adapter("openai", "gpt-transcribe") == "openai"
    assert asr_model_catalog.adapter("openai", "gpt-live-transcribe") == "openai"
    assert asr_model_catalog.adapter("openai", "whisper-1") == "openai"
    assert asr_model_catalog.metadata("openai", "gpt-transcribe")["asr_supported"] is True
    assert asr_model_catalog.metadata("openai", "gpt-live-transcribe")["asr_supported"] is True


def test_issue_1341_chatgpt_subscription_and_gemini_presets_drop_retired_models():
    providers = _presets()
    chatgpt = providers["chatgpt_subscription"]
    assert chatgpt["default_model"] not in RETIRED_OPENAI_CHAT
    assert chatgpt["default_model"] in chatgpt["catalog"]
    assert not (set(chatgpt["catalog"]) & RETIRED_OPENAI_CHAT)
    assert not (set(chatgpt["candidates"]["analysis"]) & RETIRED_OPENAI_CHAT)

    gemini = providers["gemini"]
    assert gemini["default_model"] == "gemini-3.8-flash"
    assert not (set(gemini["catalog"]) & RETIRED_GEMINI)
    assert not (set(gemini["candidates"]["analysis"]) & RETIRED_GEMINI)
    assert not (set(gemini["candidates"]["vision"]) & RETIRED_GEMINI)
    assert "gemini-3.5-flash-lite" in gemini["candidates"]["analysis"]
    assert "gemini-3.5-flash-lite" in gemini["candidates"]["vision"]


def test_issue_1341_provider_model_fetch_ranks_active_generations_above_legacy():
    ranked_analysis = provider_model_fetch.rank_live_models_by_quality(
        ["gpt-4o", "gpt-4.1", "gpt-5-mini", "gpt-6-luna", "gpt-5.6-terra"],
        "analysis",
    )
    assert ranked_analysis[0] in {"gpt-6-luna", "gpt-5.6-terra"}
    assert ranked_analysis.index("gpt-6-luna") < ranked_analysis.index("gpt-4o")
    assert ranked_analysis.index("gpt-5.6-terra") < ranked_analysis.index("gpt-4.1")
    assert ranked_analysis.index("gpt-6-luna") < ranked_analysis.index("gpt-5-mini")

    ranked_gemini = provider_model_fetch.rank_live_models_by_quality(
        ["gemini-2.5-flash", "gemini-3.8-flash", "gemini-3.5-flash-lite"],
        "analysis",
    )
    assert ranked_gemini[0] in {"gemini-3.8-flash", "gemini-3.5-flash-lite"}
    assert ranked_gemini.index("gemini-3.8-flash") < ranked_gemini.index("gemini-2.5-flash")

    ranked_image = provider_model_fetch.rank_live_models_by_quality(
        ["dall-e-3", "gpt-image-1", "gpt-image-2.5-flare"],
        "image",
    )
    assert ranked_image[0] == "gpt-image-2.5-flare"

    ranked_asr = provider_model_fetch.rank_live_models_by_quality(
        ["whisper-1", "gpt-4o-mini-transcribe", "gpt-transcribe"],
        "asr",
    )
    assert ranked_asr[0] == "gpt-transcribe"
