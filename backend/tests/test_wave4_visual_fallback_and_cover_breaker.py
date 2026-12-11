from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from backend.services import cover_planner
from backend.services.studio import cover_design, intelligence
from backend.services.studio.jobs_parts import content_analysis


def test_decode_json_picks_unambiguous_schema_dict_from_reasoning_prose():
    raw = (
        '<think>Let me think about {"note": "example"} first.</think>\n'
        'Considering {"note": "helper"}, here is the result:\n'
        '{"events": [{"start": 10.0, "end": 25.0, "title": "Goal"}]}'
    )
    parsed = intelligence.decode_json(raw)
    assert parsed == {"events": [{"start": 10.0, "end": 25.0, "title": "Goal"}]}


def test_cover_planner_trips_circuit_breaker_on_429_and_short_circuits_next_call(monkeypatch):
    cover_design.clear_cover_vision_circuit()
    calls = {"count": 0}

    monkeypatch.setattr(intelligence, "source_frame_analysis_allowed", lambda: True)
    monkeypatch.setattr(
        "backend.services.studio.vision_settings.effective",
        lambda: {"base_url": "https://api.example.com/v1", "model": "gemini-3.8-flash", "api_key": "k"},
    )
    monkeypatch.setattr(cover_design, "_thumb", lambda _frame: "data:image/jpeg;base64,AA==")

    def _fail_429(_content, _cfg):
        calls["count"] += 1
        raise intelligence.VisionRequestError("rate_limited", "rate limited", http_status=429)

    monkeypatch.setattr(intelligence, "vision_call", _fail_429)

    candidates = [(b"jpg", 0.5, 0.5, 1.0, 12.0)]
    ctx = {"title": "Test Clip", "aspect": "portrait"}
    first = cover_planner.inspect(candidates, ctx, [])
    assert first["status"] == "vision_unavailable"
    assert first["error_code"] == "rate_limited"
    assert calls["count"] == 1

    # Second call on the same provider/model must short-circuit without hitting vision_call again
    second = cover_planner.inspect(candidates, ctx, [])
    assert second["status"] == "vision_unavailable"
    assert second["error_code"] == "circuit_open"
    assert calls["count"] == 1
    cover_design.clear_cover_vision_circuit()


def test_visual_local_quick_cut_rescues_transient_and_invalid_response_but_not_auth_or_quota(tmp_path: Path, monkeypatch):
    # Transient / Ollama invalid_response / HTTP 500 -> rescuable
    assert content_analysis._should_rescue_visual_with_local_quick_cut(
        intelligence.VisionRequestError("invalid_response", "bad json")
    ) is True
    assert content_analysis._should_rescue_visual_with_local_quick_cut(
        intelligence.VisionRequestError("upstream_unavailable", "server error", http_status=500)
    ) is True

    # Auth / quota / explicit vision_unsupported -> MUST NOT swallow
    assert content_analysis._should_rescue_visual_with_local_quick_cut(
        intelligence.VisionRequestError("authentication", "bad key", http_status=401)
    ) is False
    assert content_analysis._should_rescue_visual_with_local_quick_cut(
        intelligence.VisionRequestError("insufficient_quota", "no balance", http_status=402)
    ) is False
    assert content_analysis._should_rescue_visual_with_local_quick_cut(
        intelligence.VisionRequestError("vision_unsupported", "no vision", http_status=400)
    ) is False

    # Deterministic visual local_quick_cut produces playable bounded drafts
    video = tmp_path / "demo_game.mp4"
    video.write_bytes(b"fake")
    monkeypatch.setattr(intelligence, "_probe", lambda _v: {"duration": 90.0})
    prefs = SimpleNamespace(aspect="portrait")
    drafts = content_analysis._build_visual_local_quick_cut_drafts("proj-1", video, prefs, {})
    assert 2 <= len(drafts) <= 3
    for d in drafts:
        assert d["origin"] == "local_quick_cut"
        assert d["fallback_origin"] == "local_quick_cut"
        assert d["scenes"][0]["end"] > d["scenes"][0]["start"]
