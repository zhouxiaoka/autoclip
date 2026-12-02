"""Regression tests for context/truncation window splitting, content-filter skipping, Gemini fallback memory, legacy 4-step relaxation, and visual resilience."""
from __future__ import annotations

import io
from pathlib import Path
from types import SimpleNamespace

import pytest
import requests


def test_clip_finder_splits_window_on_413_context_length_and_skips_content_filter(monkeypatch):
    """HTTP 413 / context-length errors split the window in half; content moderation skips the flagged window."""
    from backend.pipeline import clip_finder, concurrency

    monkeypatch.setattr(clip_finder, "_wait_before_retry", lambda *a, **k: None)
    monkeypatch.setattr(clip_finder, "backoff_seconds", lambda *a, **k: 0)
    concurrency.reset_limiter()

    entries = [
        {
            "start_time": f"00:{i // 12:02d}:{(i % 12) * 5:02d},000",
            "end_time": f"00:{i // 12:02d}:{(i % 12) * 5 + 4:02d},000",
            "text": f"这是一段完整口播内容第 {i} 句。",
        }
        for i in range(20)
    ]

    seen_row_counts = []

    def call_413(prompt, payload):
        lines = payload["rows"].splitlines()
        seen_row_counts.append(len(lines))
        if len(lines) > 12:
            err = RuntimeError("Request Entity Too Large")
            err.status_code = 413  # type: ignore[attr-defined]
            err.body = {"error": {"message": "maximum context length exceeded"}}  # type: ignore[attr-defined]
            raise err
        first_id = int(lines[0].split("|", 1)[0])
        last_id = int(lines[-1].split("|", 1)[0])
        return {"clips": [{"start": first_id, "end": min(last_id, first_id + 5), "title": f"片段{first_id}", "score": 0.9}]}

    clips = clip_finder.find_clips(entries, call_413, threshold=0.5, window=clip_finder.CLOUD_WINDOW)
    assert len(clips) >= 2
    assert seen_row_counts[0] == 20
    assert any(n <= 10 for n in seen_row_counts[1:])

    # Multi-window content moderation: window 0 blocked by data_inspection_failed, window 1 succeeds.
    small_window = clip_finder.WindowSize(50, 5, 600, "test")
    long_entries = [
        {
            "start_time": f"00:{i // 12:02d}:{(i % 12) * 5:02d},000",
            "end_time": f"00:{i // 12:02d}:{(i % 12) * 5 + 4:02d},000",
            "text": ("这是一段用于切分多窗口的完整中文口播内容。" * 5) + f"#{i}",
        }
        for i in range(24)
    ]

    def call_moderated(prompt, payload):
        lines = payload["rows"].splitlines()
        first_id = int(lines[0].split("|", 1)[0])
        if first_id == 0:
            err = RuntimeError("data_inspection_failed")
            err.status_code = 400  # type: ignore[attr-defined]
            err.body = {"error": {"code": "data_inspection_failed", "message": "Input data may contain inappropriate content."}}  # type: ignore[attr-defined]
            raise err
        last_id = int(lines[-1].split("|", 1)[0])
        return {"clips": [{"start": first_id, "end": min(last_id, first_id + 5), "title": "安全窗口观点", "score": 0.9}]}

    survived = clip_finder.find_clips(long_entries, call_moderated, threshold=0.5, window=small_window)
    assert survived
    assert any(c["generated_title"] == "安全窗口观点" for c in survived)
    concurrency.reset_limiter()


def test_output_truncation_splits_window_and_html_200_classifies_bad_endpoint(monkeypatch):
    """finish_reason=length on invalid JSON splits the clip_finder window; HTTP 200 HTML classifies as BAD_ENDPOINT."""
    from backend.core import llm_stream, llm_usage
    from backend.core.failure_attribution import ModelResponseInvalid
    from backend.core.upstream_errors import UpstreamErrorType, classify_exception
    from backend.pipeline import clip_finder, concurrency

    # 1. HTTP 200 HTML body must classify as BAD_ENDPOINT, not unknown.
    fake_html_resp = SimpleNamespace(
        headers={"Content-Type": "text/html; charset=utf-8"},
        text="<!DOCTYPE html><html><title>Login</title><body>Portal</body></html>",
        status_code=200,
    )
    with pytest.raises(Exception) as caught:
        llm_stream._collect_requests(fake_html_resp)
    info = classify_exception(caught.value)
    assert info.error_type is UpstreamErrorType.BAD_ENDPOINT

    # 2. Truncated output (finish_reason='length') splits the window in clip_finder.
    monkeypatch.setattr(clip_finder, "_wait_before_retry", lambda *a, **k: None)
    concurrency.reset_limiter()
    entries = [
        {
            "start_time": f"00:{i // 12:02d}:{(i % 12) * 5:02d},000",
            "end_time": f"00:{i // 12:02d}:{(i % 12) * 5 + 4:02d},000",
            "text": f"台词 {i}",
        }
        for i in range(16)
    ]
    sizes = []

    def truncated_call(prompt, payload):
        lines = payload["rows"].splitlines()
        sizes.append(len(lines))
        if len(lines) > 10:
            llm_usage.set_last_finish_reason("length")
            raise ModelResponseInvalid("truncated JSON")
        llm_usage.set_last_finish_reason("stop")
        first_id = int(lines[0].split("|", 1)[0])
        last_id = int(lines[-1].split("|", 1)[0])
        return {"clips": [{"start": first_id, "end": min(last_id, first_id + 4), "title": f"截断拆分{first_id}", "score": 0.9}]}

    clips = clip_finder.find_clips(entries, truncated_call, threshold=0.5, window=clip_finder.CLOUD_WINDOW)
    assert len(clips) >= 2
    assert sizes[0] == 16 and any(n <= 8 for n in sizes[1:])
    concurrency.reset_limiter()


def test_gemini_404_fallback_is_remembered_for_subsequent_calls(monkeypatch):
    """After Gemini 2.5 Flash 404 falls back to 3.8 Flash, the next call skips 2.5 Flash without another 404."""
    from backend.core import model_recovery
    from backend.core.llm_providers import GeminiProvider

    model_recovery.clear_remembered_models()
    seen_urls = []

    def fake_post(url, **kwargs):
        seen_urls.append(url)
        resp = requests.Response()
        resp.url = url
        if "gemini-2.5-flash" in url:
            resp.status_code = 404
            resp.raw = io.BytesIO(b'{"error":{"status":"NOT_FOUND","message":"models/gemini-2.5-flash is not found"}}')
        else:
            resp.status_code = 200
            resp.raw = io.BytesIO(b'{"candidates":[{"content":{"parts":[{"text":"ok"}]},"finishReason":"STOP"}]}')
        return resp

    monkeypatch.setattr(requests, "post", fake_post)
    provider = GeminiProvider("AIza-mem-key", model_name="gemini-2.5-flash")
    r1 = provider.call("first")
    r2 = provider.call("second")
    assert r1.content == "ok" and r2.content == "ok"
    assert len(seen_urls) == 3  # Call 1: 2.5 (404) -> 3.8 (200); Call 2: 3.8 (200) directly!
    assert "gemini-3.8-flash" in seen_urls[2]


def test_step2_timeline_relaxes_min_clip_sec_instead_of_returning_zero_clips(tmp_path):
    """Legacy 4-step TimelineExtractor relaxes min_clip_sec to SHORT_MIN_CLIP_SEC when all extracted clips are ~30s."""
    from backend.pipeline.step2_timeline import TimelineExtractor

    # Long video (20 min) where standard min_clip_sec is 60s, but LLM returned a 30s clip.
    srt_entries = [
        {"index": 1, "start_time": "00:00:00,000", "end_time": "00:00:30,000", "text": "第一段精彩内容。"},
        {"index": 2, "start_time": "00:05:00,000", "end_time": "00:05:30,000", "text": "第二段精彩内容。"},
        {"index": 3, "start_time": "00:20:00,000", "end_time": "00:20:10,000", "text": "结尾。"},
    ]
    outlines = [
        {"title": "主题一", "chunk_index": 0, "subtopics": ["要点1"]},
        {"title": "主题二", "chunk_index": 0, "subtopics": ["要点2"]},
    ]

    class _FakeLLM:
        def call_with_retry(self, *a, **k):
            return (
                '[{"outline": "主题一", "start_time": "00:00:00,000", "end_time": "00:00:30,000"},'
                ' {"outline": "主题二", "start_time": "00:05:00,000", "end_time": "00:05:30,000"}]'
            )

        def parse_json_response(self, raw):
            import json
            return json.loads(raw)

    chunks_dir = tmp_path / "step1_srt_chunks"
    chunks_dir.mkdir()
    (chunks_dir / "chunk_0.json").write_text(
        __import__("json").dumps(srt_entries),
        encoding="utf-8",
    )
    extractor = TimelineExtractor(metadata_dir=tmp_path, prompt_files=None)
    extractor.llm_client = _FakeLLM()
    extractor.timeline_prompt = "extract"
    result = extractor.extract_timeline(outlines)
    assert len(result) == 2


def test_visual_route_drops_single_oob_candidate_and_keeps_scan_when_refine_times_out(monkeypatch, tmp_path):
    """select_highlights keeps valid candidates if 1 of 5 is out-of-bounds; analyze keeps scan events when refine times out."""
    from backend.services.studio import intelligence
    from backend.services.studio.models import Preferences

    raw = [
        {"id": "e1", "label": "好镜头1", "start": 1.0, "end": 10.0, "event_type": "gameplay", "watch_score": 90},
        {"id": "e2", "label": "好镜头2", "start": 12.0, "end": 22.0, "event_type": "gameplay", "watch_score": 80},
        {"id": "e3", "label": "越界镜头", "start": 25.0, "end": 99.0, "event_type": "gameplay", "watch_score": 70},
    ]
    scenes, _audit = intelligence.select_highlights(raw, duration=30.0)
    assert [s.id for s in scenes] == ["e1", "e2"]

    video = tmp_path / "game.mp4"
    video.write_bytes(b"fake")
    monkeypatch.setattr(intelligence, "_probe", lambda _v: {"duration": 30.0})
    monkeypatch.setattr(intelligence, "sample", lambda *a, **k: [{"type": "text", "text": "frame"}])

    def fake_vision_call_at(phase, content):
        if phase == "scan":
            return {"events": raw}
        raise intelligence.VisionRequestError("timeout", "refine timed out")

    monkeypatch.setattr(intelligence, "vision_call_at", fake_vision_call_at)
    events, meta = intelligence.analyze(video, Preferences(goal="highlight", duration=30))
    assert [e.id for e in events] == ["e1", "e2"]
    assert meta["refined_event_id"] is None
