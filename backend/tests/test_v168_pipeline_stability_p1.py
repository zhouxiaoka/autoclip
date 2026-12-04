"""Regressions for v1.6.7/v1.6.8 P1 pipeline stability (#799) & #796 portrait blur.

Covers:
1. Visual analysis honoring ``source_window`` on >2h videos (prevents 606ms production/validation crash).
2. Local Ollama thinking-param HTTP 400 caching in OpenAIProvider & strip-and-retry in vision_call,
   plus decode_json tolerating inline scalar bracket citations (e.g. ``[12]``) alongside a single JSON object.
3. DeepSeek free ``/user/balance`` quota precheck (prevents 402 provider_error & repeated paid retries).
4. ``retry_command`` blocking local on-disk videos without SRT when Whisper is not installed (prevents retry loop).
5. ``#796``: already-portrait sources and explicit ``portrait_layout='crop'`` avoiding unexpected blur bars on TikTok.
"""
from __future__ import annotations

import io
import json
import urllib.error
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from backend.core import llm_providers, quota_precheck
from backend.services.studio import framing, game_highlights, intelligence, jobs, store
from backend.services.studio.models import Preferences


# ---------------------------------------------------------------------------
# 1. production / validation: source_window honored by visual analyze()
# ---------------------------------------------------------------------------

def test_visual_analyze_honors_source_window_on_over_2h_video(monkeypatch, tmp_path: Path):
    """A >2h video with source_window={0, 1800} must analyze [0, 1800] instead of raising >7200s UserFacingError."""
    video = tmp_path / "long_stream.mp4"
    video.write_bytes(b"fake")

    monkeypatch.setattr(intelligence, "_probe", lambda _v: {"duration": 9000.0, "width": 1920, "height": 1080})
    sampled_times: list[list[float]] = []

    def fake_sample(_video, times, _folder, **_kwargs):
        sampled_times.append(list(times))
        return [{"type": "text", "text": f"t={t}"} for t in times]

    def fake_vision_call(stage, _content, **_kwargs):
        if stage == "scan":
            return {
                "events": [{
                    "id": "ev-1",
                    "label": "关键瞬间",
                    "start": 120.0,
                    "end": 145.0,
                    "evidence": "清晰动作",
                    "event_type": "other",
                    "watch_score": 85,
                    "selection_reason": "明确动作",
                }]
            }
        return {
            "events": [{
                "id": "ev-1",
                "label": "关键瞬间",
                "start": 121.0,
                "end": 144.0,
                "evidence": "复核确认",
                "event_type": "other",
                "watch_score": 88,
                "selection_reason": "起止清晰",
            }]
        }

    monkeypatch.setattr(intelligence, "sample", fake_sample)
    monkeypatch.setattr(intelligence, "vision_call_at", fake_vision_call)

    prefs = Preferences(goal="highlight", duration=30, aspect="original", language="source")
    events, _coverage = intelligence.analyze(video, prefs, window={"start": 0.0, "end": 1800.0})

    assert len(events) == 1
    assert 0.0 <= events[0].start < events[0].end <= 1800.0
    assert sampled_times, "expected frame sampling"
    assert all(0.0 <= t <= 1800.0 for batch in sampled_times for t in batch)


def test_visual_analyze_gameplay_honors_source_window_on_over_2h_video(monkeypatch, tmp_path: Path):
    """Gameplay visual path on a >2h video with source_window={0, 1800} delegates bounded span to analyze_game_chapters."""
    video = tmp_path / "long_game.mp4"
    video.write_bytes(b"fake")

    monkeypatch.setattr(intelligence, "_probe", lambda _v: {"duration": 9500.0, "width": 1920, "height": 1080})
    captured = {}

    def fake_chapters(vid, prefs, duration, instruction, on_stage, *, window_start=0.0):
        captured["duration"] = duration
        captured["window_start"] = window_start
        return [], {"duration": duration}

    monkeypatch.setattr(game_highlights, "analyze_game_chapters", fake_chapters)

    prefs = Preferences(goal="highlight", duration=30, aspect="original", language="source")
    intelligence.analyze(video, prefs, gameplay=True, window={"start": 300.0, "end": 2100.0})

    assert captured["window_start"] == 300.0
    assert captured["duration"] == 1800.0


def test_content_drafts_visual_passes_source_window(monkeypatch, tmp_path: Path):
    video = tmp_path / "input.mp4"
    video.write_bytes(b"x")

    captured = {}
    monkeypatch.setattr(intelligence, "ready", lambda: True)
    monkeypatch.setattr(intelligence, "_probe", lambda _v: {"duration": 9000.0})

    def fake_analyze(vid, prefs, **kwargs):
        captured.update(kwargs)
        from backend.services.studio.models import Scene
        return [Scene(id="s1", start=10.0, end=35.0, label="高光")], {}

    monkeypatch.setattr(jobs, "analyze", fake_analyze)
    monkeypatch.setattr(
        jobs,
        "make_drafts",
        lambda events, *_a, **_k: [{"id": "d1", "title": "高光", "scenes": [{"id": "s1", "start": 10.0, "end": 35.0}]}],
    )

    plan = {
        "recommended_analysis": "visual",
        "content_type": "gameplay",
        "preferences": {"goal": "highlight", "language": "source", "aspect": "original", "duration": 30},
        "overrides": {"source_window": {"start": 0.0, "end": 1800.0}},
    }
    drafts, _events, _cov = jobs._content_drafts("p-win", plan, video, platforms=["tiktok"])
    assert len(drafts) == 1
    assert captured.get("window") == {"start": 0.0, "end": 1800.0}


# ---------------------------------------------------------------------------
# 2. Ollama 400 thinking-param cache + vision_call strip-retry + decode_json
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def _reset_caches():
    llm_providers.clear_thinking_param_rejection_cache()
    quota_precheck.clear_cache()
    yield
    llm_providers.clear_thinking_param_rejection_cache()
    quota_precheck.clear_cache()


def test_ollama_thinking_param_400_is_cached_across_calls(monkeypatch):
    """After a local Ollama endpoint rejects think/reasoning_effort with HTTP 400 once, later calls skip them."""
    base = "http://127.0.0.1:11434/v1"
    sent_payloads: list[dict] = []

    class FakeBadRequest(Exception):
        status_code = 400

    def fake_create(_client, payload, *_args, **_kwargs):
        sent_payloads.append(dict(payload))
        extra = payload.get("extra_body") or {}
        if "think" in extra or "reasoning_effort" in extra:
            raise FakeBadRequest("Error code: 400 - unsupported parameter reasoning_effort")
        chunk = SimpleNamespace(
            choices=[SimpleNamespace(delta=SimpleNamespace(content='{"ok": true}'), finish_reason="stop")],
            usage=None,
        )
        return iter([chunk])

    monkeypatch.setattr("backend.core.llm_stream.create_openai_chat", fake_create)
    monkeypatch.setattr("backend.core.llm_degrade.consume_chunk_call", lambda: True)

    provider = llm_providers.OpenAIProvider(api_key="ollama", model_name="qwen3.5:4b", base_url=base)
    out1 = provider.call("p1")
    out2 = provider.call("p2")

    assert out1.content == '{"ok": true}'
    assert out2.content == '{"ok": true}'
    # Call 1 tried with thinking params (400) -> retried stripped (200).
    # Call 2 must skip thinking params outright -> total 3 requests, NOT 4!
    assert len(sent_payloads) == 3
    assert "think" not in (sent_payloads[2].get("extra_body") or {})
    assert "reasoning_effort" not in (sent_payloads[2].get("extra_body") or {})


def test_vision_call_strips_ollama_thinking_params_on_400_and_caches(monkeypatch):
    """vision_call must strip think/reasoning_effort on local HTTP 400, retry once, and cache the rejection."""
    base = "http://127.0.0.1:11434/v1"
    seen_bodies: list[dict] = []

    class FakeResp:
        headers = {"Content-Type": "application/json"}

        def __init__(self, data: dict):
            self._buf = io.BytesIO(json.dumps(data).encode("utf-8"))

        def read(self, size: int = -1):
            return self._buf.read(size)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    def fake_urlopen(req, timeout=None):
        body = json.loads(req.data.decode("utf-8"))
        seen_bodies.append(body)
        if "think" in body or "reasoning_effort" in body:
            err_body = io.BytesIO(b'{"error":{"message":"invalid option reasoning_effort"}}')
            raise urllib.error.HTTPError(req.full_url, 400, "Bad Request", hdrs=None, fp=err_body)
        return FakeResp({
            "choices": [{"message": {"content": '{"events": []}'}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5},
        })

    monkeypatch.setattr(intelligence.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr("backend.core.llm_degrade.consume_chunk_call", lambda: True)
    monkeypatch.setattr("backend.core.llm_telemetry.emit_vision_request", lambda *a, **k: None)

    cfg = {"base_url": base, "api_key": "", "model": "qwen3.5:4b", "provider": "ollama"}
    res1 = intelligence.vision_call([{"type": "text", "text": "scan"}], config=cfg)
    res2 = intelligence.vision_call([{"type": "text", "text": "scan2"}], config=cfg)

    assert res1 == {"events": []}
    assert res2 == {"events": []}
    assert len(seen_bodies) == 3
    assert "think" not in seen_bodies[1] and "reasoning_effort" not in seen_bodies[1]
    assert "think" not in seen_bodies[2] and "reasoning_effort" not in seen_bodies[2]


def test_decode_json_ignores_scalar_bracket_citations_in_prose():
    """Prose citing frame numbers like [12] alongside one JSON object must parse instead of raising Multiple JSON."""
    raw = 'Looking at frame [12] and [14, 15], the play finishes cleanly.\n{"events": [{"start": 10, "end": 20}]}'
    assert intelligence.decode_json(raw) == {"events": [{"start": 10, "end": 20}]}

    # Competing JSON objects MUST still raise ValueError (strict contract preserved).
    with pytest.raises(ValueError, match="Multiple JSON"):
        intelligence.decode_json('{"events": []}\n{"events": []}')


# ---------------------------------------------------------------------------
# 3. DeepSeek /user/balance quota precheck
# ---------------------------------------------------------------------------

def test_deepseek_preset_declares_balance_billing_probe():
    assert quota_precheck._preset_billing_probe("deepseek") == "deepseek_balance"


def test_deepseek_balance_probe_exhausted_ok_and_fail_open(monkeypatch):
    quota_precheck.clear_cache()
    urls: list[str] = []

    def _http(payload):
        resp = MagicMock()
        resp.read.return_value = json.dumps(payload).encode("utf-8")
        resp.__enter__.return_value = resp
        resp.__exit__.return_value = False
        return resp

    def exhausted_open(req, timeout=None):
        urls.append(req.full_url)
        return _http({
            "is_available": False,
            "balance_infos": [{"currency": "CNY", "total_balance": "0.00"}],
        })

    monkeypatch.setattr(quota_precheck.urllib.request, "urlopen", exhausted_open)
    assert quota_precheck.check_quota(
        provider="deepseek", base_url="https://api.deepseek.com/v1", api_key="sk-ds-empty",
    ) == "exhausted"
    assert urls[-1] == "https://api.deepseek.com/user/balance"

    # Cached hit should not re-issue HTTP call
    assert quota_precheck.check_quota(
        provider="deepseek", base_url="https://api.deepseek.com/v1", api_key="sk-ds-empty",
    ) == "exhausted"
    assert len(urls) == 1

    quota_precheck.clear_cache()
    monkeypatch.setattr(
        quota_precheck.urllib.request,
        "urlopen",
        lambda req, timeout=None: _http({"is_available": True, "balance_infos": [{"currency": "CNY", "total_balance": "12.50"}]}),
    )
    assert quota_precheck.check_quota(
        provider="deepseek", base_url="https://api.deepseek.com", api_key="sk-ds-funded",
    ) == "ok"

    quota_precheck.clear_cache()
    def boom(req, timeout=None):
        raise TimeoutError("slow")
    monkeypatch.setattr(quota_precheck.urllib.request, "urlopen", boom)
    assert quota_precheck.check_quota(
        provider="deepseek", base_url="https://api.deepseek.com", api_key="sk-ds-timeout",
    ) == "unavailable"
    quota_precheck.clear_cache()


# ---------------------------------------------------------------------------
# 4. Windows whisper_not_installed retry pre-gate
# ---------------------------------------------------------------------------

def test_retry_command_blocks_on_disk_video_without_srt_when_whisper_missing(monkeypatch, tmp_path: Path):
    """When a downloaded YouTube video has no SRT and Whisper is missing, /retry must fail 422 before spawning a doomed attempt."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from backend.api.v1 import studio as studio_api
    from backend.services.studio import preflight, readiness

    video = tmp_path / "input.mp4"
    video.write_bytes(b"mp4")

    fake_project = SimpleNamespace(
        id="proj-yt-no-srt",
        processing_config={"smart_import": {"goal": "auto", "auto_start": True}},
        project_metadata={"source_url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ"},
    )
    monkeypatch.setattr(studio_api, "project_or_404", lambda _pid, _db: fake_project)
    monkeypatch.setattr(jobs, "source", lambda _pid: video)
    monkeypatch.setattr(store, "recover", lambda _pid: {"generation": {"status": "failed"}, "output_variants": []})
    monkeypatch.setattr(jobs, "resumable_failed_variants", lambda _state: [])

    def raise_whisper(_inputs, **_kwargs):
        raise readiness.TranscriptionNotReady("whisper_not_installed")

    monkeypatch.setattr(preflight, "check", raise_whisper)
    inspected = []
    monkeypatch.setattr(jobs, "inspect_project", lambda *a, **k: inspected.append((a, k)))

    app = FastAPI()
    app.include_router(studio_api.router, prefix="/api/v1/studio")
    app.dependency_overrides[studio_api.get_db] = lambda: None
    client = TestClient(app)

    resp = client.post("/api/v1/studio/proj-yt-no-srt/retry", json={"scope": "project", "idempotency_key": "retry-key-0001"})
    assert resp.status_code == 422
    detail = resp.json().get("detail") or {}
    assert detail.get("code") == "whisper_not_installed"
    assert inspected == [], "retry must not launch a doomed background inspect_project attempt"


# ---------------------------------------------------------------------------
# 5. #796: classic/tiktok unexpected background blur
# ---------------------------------------------------------------------------

def test_already_portrait_source_without_face_keeps_crop_not_blur(monkeypatch):
    """#796: an already-portrait source (e.g. 9:16 or 3:4) on tiktok must stay 'crop', not add blur bars."""
    monkeypatch.setattr(framing, "is_installed", lambda: False)
    monkeypatch.setattr(framing, "get_status", lambda: {"status": "not_installed"})
    monkeypatch.setattr(jobs, "_project_strategy", lambda _pid, sid: jobs._project_strategy_raw(sid) if hasattr(jobs, "_project_strategy_raw") else __import__("backend.services.platform_strategy", fromlist=["platform_strategy"]).platform_strategy(sid))
    monkeypatch.setattr("backend.services.publish_export._probe", lambda _v: {"width": 900, "height": 1200, "duration": 30.0})

    draft_val = {
        "id": "d1",
        "title": "Clip",
        "scenes": [{"id": "s1", "start": 0.0, "end": 15.0, "label": "S1"}],
    }
    value, framed = jobs._apply_framing("p-796", draft_val, "tiktok", "portrait.mp4", False, {})
    assert value["layout"] == "crop"
    assert framed == "full_frame_pending"


def test_explicit_portrait_layout_crop_overrides_blur_fallback(monkeypatch):
    """#796: explicit portrait_layout='crop' in project generation/plan must not force blur on no-face landscape."""
    monkeypatch.setattr(framing, "is_installed", lambda: False)
    monkeypatch.setattr(framing, "get_status", lambda: {"status": "not_installed"})
    monkeypatch.setattr("backend.services.publish_export._probe", lambda _v: {"width": 1920, "height": 1080, "duration": 30.0})
    monkeypatch.setattr(
        store,
        "read",
        lambda _pid: {"generation": {"portrait_layout": "crop", "portrait_style": "auto"}},
    )

    draft_val = {
        "id": "d2",
        "title": "Clip",
        "scenes": [{"id": "s1", "start": 0.0, "end": 15.0, "label": "S1"}],
    }
    value, framed = jobs._apply_framing("p-796-crop", draft_val, "tiktok", "landscape.mp4", False, {})
    assert value["layout"] == "crop"
    assert framed == "full_frame_pending"
