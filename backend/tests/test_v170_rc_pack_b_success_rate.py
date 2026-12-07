"""Regression tests for v1.7.0 RC Pack B user success-rate fixes.

Covers:
1. Local Ollama / LM Studio unverified context safely falls back to 4K window (no 12K overflow),
   probe timeout raised to 1.5s, localhost normalized to 127.0.0.1, deepseek-r1/qwq thinking disabled.
2. Gemini 3.x/4.x native vision calls carry thinkingLevel='LOW' via gemini_low_thinking_kwargs.
3. One-pass clip_finder adapts clip_job_budget for video duration and touches progress per window.
4. Local SenseVoice ASR pauses clip_job_budget during speech_recognizer execution.
5. Thinking-only streams/responses with valid JSON in reasoning_content recover full outer JSON
   while plain prose reasoning stays empty.
6. Real upstream error bodies: Chinese arrears (欠费) on 400/200/429 -> insufficient_quota (non-retryable),
   Gemini geo-block (400) -> permission_denied (non-retryable), Gemini 400 API key not valid -> invalid_key,
   Ollama 500 OOM -> non-retryable.
7. Small bug fixes: empty scoring -> timeline_empty, empty SRT in step1 -> transcription_empty,
   render scene failure -> frame_extract_failed, manual stage lock contention swallowed,
   whisper_installing / whisper_model_downloading -> subtitle_setup (not whisper_not_installed).
"""
from __future__ import annotations

import io
import json
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from backend.core import (
    job_budget,
    llm_providers,
    llm_stream,
    sentry_setup,
    upstream_errors,
)
from backend.pipeline import clip_finder, failures, step1_outline
from backend.services.studio import intelligence, jobs, render, store


def test_local_window_caps_unverified_ollama_and_lmstudio_at_4k_and_normalizes_localhost(monkeypatch):
    monkeypatch.delenv("OLLAMA_CONTEXT_LENGTH", raising=False)
    assert clip_finder._OLLAMA_PROBE_TIMEOUT_SEC >= 1.5
    assert clip_finder._local_probe_root("http://localhost:11434/v1") == "http://127.0.0.1:11434"

    # Unreachable Ollama falls back to safe 4K window instead of 12,000 chars.
    monkeypatch.setattr(httpx, "get", lambda *a, **k: (_ for _ in ()).throw(httpx.ConnectError("down")))
    w_ollama = clip_finder._local_window_for_settings(
        {"llm_provider_preset": "ollama", "openai_base_url": "http://127.0.0.1:11434/v1", "model_name": "qwen2.5:7b"}
    )
    assert w_ollama.chars <= int((clip_finder._OLLAMA_COLD_DEFAULT_CTX - 1_500) * 1.6)

    # Unreachable LM Studio also falls back to safe 4K window.
    w_lms = clip_finder._local_window_for_settings(
        {"llm_provider_preset": "lmstudio", "openai_base_url": "http://127.0.0.1:1234/v1", "model_name": "qwen2.5-7b"}
    )
    assert w_lms.chars <= int((clip_finder._OLLAMA_COLD_DEFAULT_CTX - 1_500) * 1.6)

    # LM Studio with loaded_context_length=32768 keeps full LOCAL_WINDOW.
    monkeypatch.setattr(
        httpx,
        "get",
        lambda url, **_k: httpx.Response(
            200,
            json={"data": [{"id": "qwen2.5-7b", "state": "loaded", "loaded_context_length": 32768}]},
            request=httpx.Request("GET", url),
        ),
    )
    w_lms_32k = clip_finder._local_window_for_settings(
        {"llm_provider_preset": "lmstudio", "openai_base_url": "http://127.0.0.1:1234/v1", "model_name": "qwen2.5-7b"}
    )
    assert w_lms_32k == clip_finder.LOCAL_WINDOW


def test_local_thinking_disable_covers_deepseek_r1_and_qwq():
    for model in ("deepseek-r1:8b", "qwq:32b", "qwen3:8b", "gemma4:e4b"):
        req = llm_providers._ollama_thinking_chat_kwargs(
            "http://127.0.0.1:11434/v1",
            {"model": model, "messages": [{"role": "user", "content": "hi"}]},
        )
        assert req["extra_body"]["think"] is False
        assert req["extra_body"]["reasoning_effort"] == "none"


def test_gemini_3x_vision_call_sets_low_thinking_level(monkeypatch):
    seen_payloads: list[dict] = []

    class _FakeResp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    def _fake_urlopen(req, timeout=None):
        seen_payloads.append(json.loads(req.data.decode("utf-8")))
        return _FakeResp(
            b'{"candidates":[{"content":{"parts":[{"text":"{\\"ok\\":true}"}]},"finishReason":"STOP"}]}'
        )

    monkeypatch.setattr("urllib.request.urlopen", _fake_urlopen)
    cfg = {
        "provider": "gemini",
        "api_key": "AIza-test",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "model": "gemini-3.8-flash",
        "model_source": "user",
        "quick_screening": True,
    }
    ans = intelligence.vision_call([{"type": "text", "text": "check"}], config=cfg)
    assert ans == {"ok": True}
    assert seen_payloads[0]["generationConfig"]["thinkingConfig"] == {"thinkingLevel": "LOW"}


def test_clip_finder_adapts_and_touches_job_budget(monkeypatch):
    adapted: list[float] = []
    touched: list[int] = []
    monkeypatch.setattr(job_budget, "adapt_clip_job_for_duration", lambda sec: adapted.append(sec))
    monkeypatch.setattr(job_budget, "touch_clip_job_progress", lambda: touched.append(1))
    monkeypatch.setattr("backend.pipeline.concurrency.workers", lambda *a, **k: 1)

    entries = [
        {"start_time": f"00:00:{i * 5:02d},000", "end_time": f"00:00:{i * 5 + 4:02d},000", "text": f"观点第{i}句"}
        for i in range(10)
    ]

    def _model(_prompt, _data):
        return {"clips": [{"start": 0, "end": 8, "title": "核心亮点", "reason": "完整表达", "score": 0.9}]}

    clips = clip_finder.find_clips(entries, _model, threshold=0.7)
    assert len(clips) >= 1
    assert adapted and adapted[0] >= 40.0
    assert len(touched) >= 1


def test_reasoning_only_stream_recovers_full_outer_json_but_ignores_plain_prose():
    # 1. Complete JSON inside reasoning_content is recovered as full outer JSON object.
    answer = '{"clips": [{"start": 0, "end": 12, "title": "观点", "reason": "亮点", "score": 0.9}]}'
    lines = [
        "data: " + json.dumps({"choices": [{"index": 0, "delta": {"reasoning_content": "让我先分析……结论："}}]}, ensure_ascii=False),
        "data: " + json.dumps({"choices": [{"index": 0, "delta": {"reasoning_content": answer}}]}, ensure_ascii=False),
        "data: " + json.dumps({"choices": [{"index": 0, "delta": {}, "finish_reason": "length"}]}),
        "data: [DONE]",
    ]
    collected = llm_stream.collect_sse(lines)
    assert intelligence.decode_json(collected.content) == json.loads(answer)

    # 2. Non-stream chat JSON with reasoning_content only also recovers valid JSON.
    non_stream = llm_stream.from_chat_json(
        {"choices": [{"finish_reason": "length", "message": {"content": "", "reasoning_content": f"分析：{answer}"}}]}
    )
    assert intelligence.decode_json(non_stream.content) == json.loads(answer)

    # 3. Plain prose reasoning without JSON stays empty (preserves token-bump retry logic).
    prose_only = llm_stream.from_chat_json(
        {"choices": [{"finish_reason": "length", "message": {"content": "", "reasoning_content": "thinking..."}}]}
    )
    assert prose_only.content == ""


def test_upstream_error_classification_for_arrears_geoblock_invalid_key_and_oom():
    # Chinese arrears on 429 / 400 / 200 -> INSUFFICIENT_QUOTA, non-retryable.
    for status in (429, 400, 200):
        c = upstream_errors.classify_upstream_error(status, {"error": {"message": "您的账户已欠费，请充值"}})
        assert c.error_type is upstream_errors.UpstreamErrorType.INSUFFICIENT_QUOTA
        assert c.retryable is False

    # Gemini geo-block 400 -> PERMISSION_DENIED, non-retryable.
    geo = upstream_errors.classify_upstream_error(
        400,
        {"error": {"code": 400, "message": "User location is not supported for the API use.", "status": "FAILED_PRECONDITION"}},
    )
    assert geo.error_type is upstream_errors.UpstreamErrorType.PERMISSION_DENIED
    assert geo.retryable is False

    # Gemini API key not valid 400 -> INVALID_KEY, non-retryable.
    bad_key = upstream_errors.classify_upstream_error(
        400,
        {"error": {"code": 400, "message": "API key not valid. Please pass a valid API key.", "status": "INVALID_ARGUMENT"}},
    )
    assert bad_key.error_type is upstream_errors.UpstreamErrorType.INVALID_KEY
    assert bad_key.retryable is False

    # Ollama OOM 500 -> non-retryable (no wasted retry storm).
    oom = upstream_errors.classify_upstream_error(
        500,
        {"error": {"message": "model requires more system memory (9.3 GiB) than is available (5.1 GiB)"}},
    )
    assert oom.retryable is False


def test_sensevoice_local_pauses_job_budget(monkeypatch, tmp_path):
    from backend.utils import speech_recognizer

    video = tmp_path / "clip.mp4"
    video.write_bytes(b"00")
    out_srt = tmp_path / "clip.srt"
    seen_paused: list[bool] = []
    orig_pause = job_budget.pause_clip_job_budget
    in_pause = [False]

    import contextlib

    @contextlib.contextmanager
    def _spy_pause():
        in_pause[0] = True
        try:
            with orig_pause():
                yield
        finally:
            in_pause[0] = False

    monkeypatch.setattr(job_budget, "pause_clip_job_budget", _spy_pause)
    monkeypatch.setattr("backend.pipeline.media_precheck.has_audio", lambda _p: True)
    monkeypatch.setattr(
        "backend.services.ai_model_settings.load",
        lambda: SimpleNamespace(transcription=SimpleNamespace(provider="sensevoice_local", model="SenseVoiceSmall")),
    )
    monkeypatch.setattr("backend.services.sensevoice_runtime.status", lambda: {"status": "ready"})

    def _fake_transcribe(src, dst, lang, timeout):
        seen_paused.append(in_pause[0])
        Path(dst).write_text("1\n00:00:00,000 --> 00:00:02,000\nhello\n", encoding="utf-8")
        return Path(dst)

    monkeypatch.setattr("backend.services.sensevoice_runtime.transcribe", _fake_transcribe)
    res = speech_recognizer.generate_subtitle_for_video(video, output_path=out_srt)
    assert res == out_srt
    assert seen_paused == [True]


def test_small_error_code_and_waiting_state_fixes(monkeypatch, tmp_path):
    # 1. Whisper waiting states map to subtitle_setup (not whisper_not_installed).
    for wait_code in ("whisper_installing", "whisper_model_downloading"):
        err = failures.transcription_not_ready_failure({"code": wait_code})
        assert err.code == "subtitle_setup"

    # 2. Empty SRT in step1_outline carries code='transcription_empty'.
    empty_srt = tmp_path / "empty.srt"
    empty_srt.write_text("", encoding="utf-8")
    ext = step1_outline.OutlineExtractor(metadata_dir=tmp_path)
    with pytest.raises(failures.PipelineFailure) as exc_info:
        ext.extract_outline(empty_srt)
    assert exc_info.value.code == "transcription_empty"

    # 3. Render scene failure maps to frame_extract_failed.
    assert sentry_setup.studio_error_code(RuntimeError("渲染镜头失败：OOM")) == "frame_extract_failed"
    assert "UserFacingError('渲染镜头失败：'" in Path(render.__file__).read_text(encoding="utf-8")

    # 4. Manual _produce_selected stage() swallows transient LockTimeout without aborting.
    jobs_src = Path(jobs.__file__).read_text(encoding="utf-8")
    assert "Skipped manual production stage update" in jobs_src

    # 5. Frontend useQuickConnect checks saved?.ok rather than !!saved.
    qc_src = Path("frontend/src/features/settings/useQuickConnect.ts").read_text(encoding="utf-8")
    assert "Boolean(saved?.ok)" in qc_src
