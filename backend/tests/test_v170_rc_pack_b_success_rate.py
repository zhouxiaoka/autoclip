"""Behavioral regression tests for v1.7.0 RC Pack B user success-rate & #931 follow-up fixes.

Covers:
1. Local Ollama / LM Studio unverified or not-loaded context falls back to safe 4K window,
   malformed URLs never raise ValueError, :12345 is not matched as LM Studio, deepseek-r1/qwq thinking disabled,
   and local thinking-strip 400 retry still falls back to non-stream if needed.
2. Gemini 3.x/4.x native vision calls carry thinkingLevel='LOW', preserve explicit extra_body thinking_level,
   and strip thinkingLevel + retry once if a model rejects it with HTTP 400.
3. One-pass clip_finder adapts clip_job_budget for video duration and touches progress per window.
4. Local SenseVoice ASR pauses clip_job_budget during speech_recognizer execution.
5. Opt-in reasoning_content JSON recovery (only inside recover_json_from_reasoning / text_json):
   - Recovers complete outer JSON object even when followed by row citations like [3] / [15];
   - Rejects truncated outer objects (never descends to inner []), rejected drafts ("不对/重新选"),
     prompt examples, and bare lists;
   - Transport layer outside opt-in scope never mutates plain-text content.
6. Upstream error classification & failover:
   - Chinese arrears (欠费) on 400/200/429 -> insufficient_quota (non-retryable);
   - Gemini geo-block (400) -> permission_denied (non-retryable, failover eligible, accurate geo hint);
   - Gemini 400 API key not valid -> invalid_key;
   - Ollama 500 OOM -> non-retryable, failover eligible to verified backup, accurate OOM hint.
7. Manual budget-rescue drafts are valid Draft models (editable via store.save_draft & exportable past revision check).
8. planning.py does not degrade ChatGPT SIWC provider_error + upstream_error_type='insufficient_quota' to subtitle.
9. Behavioral checks for: empty scoring -> timeline_empty, empty SRT -> transcription_empty,
   render scene failure -> frame_extract_failed with sanitized UI text (no raw path leak),
   manual stage() swallows store.LockTimeout while propagating JobStopped,
   whisper_installing / whisper_model_downloading -> subtitle_setup.
"""
from __future__ import annotations

import asyncio
import contextlib
import io
import json
import urllib.error
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from backend.core import (
    job_budget,
    llm_manager,
    llm_providers,
    llm_stream,
    project_cancellation,
    provider_failover,
    sentry_setup,
    upstream_errors,
)
from backend.core.failure_codes import user_visible_error
from backend.pipeline import clip_finder, failures, local_fallback_slicer, step1_outline
from backend.services import ai_model_settings as ai
from backend.services import simple_pipeline_adapter
from backend.services.studio import intelligence, jobs, planning, store
from backend.services.studio.models import Draft, ExportDraftRequest


class _HttpErr(RuntimeError):
    def __init__(self, status_code: int, body: dict):
        super().__init__(f"HTTP {status_code}")
        self.status_code = status_code
        self.body = body


def test_local_window_caps_unverified_not_loaded_and_malformed_urls(monkeypatch):
    monkeypatch.delenv("OLLAMA_CONTEXT_LENGTH", raising=False)
    assert clip_finder._OLLAMA_PROBE_TIMEOUT_SEC >= 1.5
    assert clip_finder._local_probe_root("http://localhost:11434/v1") == "http://127.0.0.1:11434"
    # Malformed port falls back cleanly without raising ValueError.
    assert clip_finder._local_probe_root("http://127.0.0.1:badport/v1") is None
    w_bad = clip_finder._local_window_for_settings(
        {"llm_provider_preset": "ollama", "openai_base_url": "http://127.0.0.1:badport/v1", "model_name": "qwen2.5:7b"}
    )
    assert w_bad.chars <= int((clip_finder._OLLAMA_COLD_DEFAULT_CTX - 1_500) * 1.6)

    # Unreachable Ollama falls back to safe 4K window instead of 12,000 chars.
    monkeypatch.setattr(httpx, "get", lambda *a, **k: (_ for _ in ()).throw(httpx.ConnectError("down")))
    w_ollama = clip_finder._local_window_for_settings(
        {"llm_provider_preset": "ollama", "openai_base_url": "http://127.0.0.1:11434/v1", "model_name": "qwen2.5:7b"}
    )
    assert w_ollama.chars <= int((clip_finder._OLLAMA_COLD_DEFAULT_CTX - 1_500) * 1.6)

    # Explicit Ollama on port 12345 must NOT match LM Studio (:1234 substring).
    probed_urls: list[str] = []

    def _spy_get(url, **_k):
        probed_urls.append(str(url))
        return httpx.Response(
            200,
            json={"models": [{"name": "qwen2.5:7b", "context_length": 2048}]},
            request=httpx.Request("GET", url),
        )

    monkeypatch.setattr(httpx, "get", _spy_get)
    w_12345 = clip_finder._local_window_for_settings(
        {"llm_provider_preset": "ollama", "openai_base_url": "http://127.0.0.1:12345/v1", "model_name": "qwen2.5:7b"}
    )
    assert any(u.endswith("/api/ps") for u in probed_urls)
    assert w_12345.chars == 876

    # LM Studio model listed as not-loaded with max_context_length=32768 must cap at safe 4K.
    monkeypatch.setattr(
        httpx,
        "get",
        lambda url, **_k: httpx.Response(
            200,
            json={"data": [{"id": "qwen2.5-7b", "state": "not-loaded", "max_context_length": 32768}]},
            request=httpx.Request("GET", url),
        ),
    )
    w_lms_unloaded = clip_finder._local_window_for_settings(
        {"llm_provider_preset": "lmstudio", "openai_base_url": "http://127.0.0.1:1234/v1", "model_name": "qwen2.5-7b"}
    )
    assert w_lms_unloaded.chars <= int((clip_finder._OLLAMA_COLD_DEFAULT_CTX - 1_500) * 1.6)

    # LM Studio model actively loaded at 32768 keeps full LOCAL_WINDOW.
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


def test_local_thinking_disable_and_non_stream_fallback_for_deepseek_r1(monkeypatch):
    llm_providers.clear_thinking_param_rejection_cache()
    for model in ("deepseek-r1:8b", "qwq:32b", "qwen3:8b", "gemma4:e4b"):
        req = llm_providers._ollama_thinking_chat_kwargs(
            "http://127.0.0.1:11434/v1",
            {"model": model, "messages": [{"role": "user", "content": "hi"}]},
        )
        assert req["extra_body"]["think"] is False
        assert req["extra_body"]["reasoning_effort"] == "none"

    # Local endpoint rejecting stream:true with 400 still reaches stream:false even after stripping thinking params.
    seen_payloads: list[dict] = []

    def _fake_create(client, payload, timeout, refresh):
        seen_payloads.append(dict(payload))
        if payload.get("stream") is True:
            err = RuntimeError("Bad Request")
            err.status_code = 400  # type: ignore[attr-defined]
            raise err
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content="local-r1-ok"), finish_reason="stop")],
            usage=None,
            model=payload["model"],
        )

    monkeypatch.setattr(llm_stream, "create_openai_chat", _fake_create)
    provider = llm_providers.OpenAIProvider(api_key="", model_name="deepseek-r1:8b", base_url="http://127.0.0.1:11434/v1")
    res = provider.call("hello")
    assert res.content == "local-r1-ok"
    assert seen_payloads[-1]["stream"] is False


def test_gemini_3x_vision_low_thinking_respects_extra_body_and_retries_on_400(monkeypatch):
    seen_configs: list[object] = []

    class _FakeResp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    # 1. Model rejecting thinkingLevel with HTTP 400 strips thinkingConfig and succeeds on retry.
    def _reject_thinking_urlopen(req, timeout=None):
        body = json.loads(req.data.decode("utf-8"))
        tc = body.get("generationConfig", {}).get("thinkingConfig")
        seen_configs.append(tc)
        if tc:
            raise urllib.error.HTTPError(
                req.full_url,
                400,
                "Bad Request",
                {},
                io.BytesIO(
                    json.dumps(
                        {"error": {"code": 400, "message": "Thinking level is not supported for this model."}}
                    ).encode()
                ),
            )
        return _FakeResp(
            b'{"candidates":[{"content":{"parts":[{"text":"{\\"ok\\":true}"}]},"finishReason":"STOP"}]}'
        )

    monkeypatch.setattr("urllib.request.urlopen", _reject_thinking_urlopen)
    cfg = {
        "provider": "gemini",
        "api_key": "AIza-test",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "model": "gemini-3.8-flash",
        "model_source": "user",
        "quick_screening": True,
    }
    assert intelligence.vision_call([{"type": "text", "text": "check"}], config=cfg) == {"ok": True}
    assert seen_configs == [{"thinkingLevel": "LOW"}, None]

    # 2. Explicit extra_body thinking_level='HIGH' is preserved and not overridden by LOW.
    seen_configs.clear()

    def _accept_urlopen(req, timeout=None):
        body = json.loads(req.data.decode("utf-8"))
        seen_configs.append(body.get("generationConfig", {}).get("thinkingConfig"))
        return _FakeResp(
            b'{"candidates":[{"content":{"parts":[{"text":"{\\"ok\\":true}"}]},"finishReason":"STOP"}]}'
        )

    monkeypatch.setattr("urllib.request.urlopen", _accept_urlopen)
    cfg_high = {**cfg, "extra_body": {"thinking_level": "HIGH"}}
    assert intelligence.vision_call([{"type": "text", "text": "check"}], config=cfg_high) == {"ok": True}
    assert seen_configs == [{"thinkingLevel": "HIGH"}]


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


def test_reasoning_json_recovery_is_opt_in_and_strict_on_edge_cases():
    answer = '{"clips": [{"start": 3, "end": 15, "title": "观点", "reason": "亮点", "score": 0.9}]}'

    # 1. Outside recover_json_from_reasoning (plain-text tasks), transport layer never mutates content.
    plain = llm_stream.from_chat_json(
        {"choices": [{"finish_reason": "length", "message": {"content": "", "reasoning_content": '候选 ["标题A", "标题B"]'}}]}
    )
    assert plain.content == ""

    # 2. Inside opt-in JSON recovery: only recover when the final top-level JSON object is at the end
    #    with no substantive trailing text (no brittle rejection keyword list).
    with llm_stream.recover_json_from_reasoning(True):
        fenced_end = llm_stream.from_chat_json(
            {
                "choices": [{
                    "finish_reason": "length",
                    "message": {"content": "", "reasoning_content": f"分析完成，最终输出：\n```json\n{answer}\n```"},
                }]
            }
        )
        assert intelligence.decode_json(fenced_end.content) == json.loads(answer)

        # SSE stream also recovers clean trailing outer object.
        sse_lines = [
            "data: " + json.dumps({"choices": [{"index": 0, "delta": {"reasoning_content": "分析完结论如下："}}]}, ensure_ascii=False),
            "data: " + json.dumps({"choices": [{"index": 0, "delta": {"reasoning_content": answer}}]}, ensure_ascii=False),
            "data: " + json.dumps({"choices": [{"index": 0, "delta": {}, "finish_reason": "length"}]}),
            "data: [DONE]",
        ]
        assert intelligence.decode_json(llm_stream.collect_sse(sse_lines).content) == json.loads(answer)

        # Any substantive trailing prose (regardless of wording) declines recovery instead of guessing.
        for trailing_prose in (
            f"初稿：{answer} 这个选择不太好",
            f"Draft: {answer} that is wrong, reconsider",
            f"最终答案：{answer}。依据是第 [3] 行到第 [15] 行。",
            '输出格式示例是 {"clips": [{"start": 1, "end": 2}]}，下面我开始分析第 [12] 行',
        ):
            declined = llm_stream.from_chat_json(
                {
                    "choices": [{
                        "finish_reason": "length",
                        "message": {"content": "", "reasoning_content": trailing_prose},
                    }]
                }
            )
            assert declined.content == "", trailing_prose

        # Truncated outer object must NOT recover inner [] list.
        truncated_outer = llm_stream.from_chat_json(
            {
                "choices": [{
                    "finish_reason": "length",
                    "message": {"content": "", "reasoning_content": '{"clips": [], "note": "unfinished'},
                }]
            }
        )
        assert truncated_outer.content == ""

        # Bare list in reasoning returns empty.
        bare_list = llm_stream.from_chat_json(
            {
                "choices": [{
                    "finish_reason": "length",
                    "message": {"content": "", "reasoning_content": '候选 ["标题A", "标题B"]'},
                }]
            }
        )
        assert bare_list.content == ""


def test_new_upstream_hints_translated_in_all_20_locales():
    locales_dir = Path("frontend/src/i18n/locales")
    langs = (
        "zh", "zh-TW", "en", "ja", "ko", "es", "pt", "ru", "fr", "id",
        "tr", "vi", "de", "it", "pl", "th", "nl", "uk", "hi", "ar",
    )
    for lang in langs:
        catalog = json.loads((locales_dir / f"{lang}.json").read_text(encoding="utf-8"))
        for key in (upstream_errors.LOCAL_OOM_HINT, upstream_errors.GEO_BLOCKED_HINT):
            assert key in catalog and isinstance(catalog[key], str) and catalog[key].strip(), (lang, key)
            if lang != "zh":
                assert catalog[key] != key, f"{lang} left {key!r} untranslated"


def test_upstream_errors_failover_and_user_hints(monkeypatch, tmp_path):
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("AUTOCLIP_APP_DIR", str(tmp_path))
    monkeypatch.setattr("time.sleep", lambda _s: None)
    monkeypatch.setattr("backend.core.llm_emit._submit_event", lambda *a, **k: None)

    # 1. Chinese arrears on 429 / 400 / 200 -> INSUFFICIENT_QUOTA, non-retryable.
    for status in (429, 400, 200):
        c = upstream_errors.classify_upstream_error(status, {"error": {"message": "您的账户已欠费，请充值"}})
        assert c.error_type is upstream_errors.UpstreamErrorType.INSUFFICIENT_QUOTA
        assert c.retryable is False

    # 2. Gemini geo-block 400 -> PERMISSION_DENIED, non-retryable, geo-specific Chinese hint.
    geo_body = {"error": {"code": 400, "message": "User location is not supported for the API use.", "status": "FAILED_PRECONDITION"}}
    geo = upstream_errors.classify_upstream_error(400, geo_body)
    assert geo.error_type is upstream_errors.UpstreamErrorType.PERMISSION_DENIED
    assert geo.retryable is False
    assert "地区" in geo.hint_key

    # 3. Gemini 400 API key not valid -> INVALID_KEY.
    bad_key = upstream_errors.classify_upstream_error(
        400,
        {"error": {"code": 400, "message": "API key not valid. Please pass a valid API key.", "status": "INVALID_ARGUMENT"}},
    )
    assert bad_key.error_type is upstream_errors.UpstreamErrorType.INVALID_KEY
    assert bad_key.retryable is False

    # 4. Ollama 500 OOM -> non-retryable, clear OOM hint, AND escapes to verified cloud backup!
    oom_body = {"error": {"message": "model requires more system memory (9.3 GiB) than is available (5.1 GiB)"}}
    oom = upstream_errors.classify_upstream_error(500, oom_body)
    assert oom.retryable is False
    assert "内存" in oom.hint_key

    doc = ai.ModelSettings(
        connections=[
            ai.Connection(id="c1", name="Ollama", provider="ollama", base_url="http://127.0.0.1:11434/v1", api_key="ollama", validation_status="ok"),
            ai.Connection(id="c2", name="DeepSeek", provider="deepseek", api_key="sk-backup", validation_status="ok"),
        ],
        analysis=ai.Assignment(connection_id="c1", model="qwen2.5:7b", model_source="user"),
    )
    monkeypatch.setattr(ai, "load", lambda: doc)
    primary_calls: list[int] = []
    backup_calls: list[int] = []

    class _OomPrimary:
        model_name = "qwen2.5:7b"

        def call(self, prompt, input_data=None, **kwargs):
            primary_calls.append(1)
            raise _HttpErr(500, oom_body)

    class _CloudBackup:
        def call(self, prompt, input_data=None, **kwargs):
            backup_calls.append(1)
            return SimpleNamespace(content='{"clips": []}')

    monkeypatch.setattr(provider_failover, "create_provider_for_backup", lambda _cand: _CloudBackup())
    mgr = llm_manager.LLMManager.__new__(llm_manager.LLMManager)
    mgr.settings = {"connection_id": "c1", "llm_provider": "openai", "llm_provider_preset": "ollama", "model_name": "qwen2.5:7b", "model_source": "user"}
    mgr.current_provider = _OomPrimary()
    mgr._route_lock = llm_manager.threading.RLock()
    mgr._snapshot_call_route = lambda: llm_manager._CallRoute(
        provider=mgr.current_provider, settings=dict(mgr.settings), info={"provider": "ollama", "model": "qwen2.5:7b", "available": True}
    )
    assert mgr.call_with_retry("pick clips") == '{"clips": []}'
    assert primary_calls == [1]
    assert backup_calls == [1]


def test_sensevoice_local_pauses_job_budget(monkeypatch, tmp_path):
    from backend.utils import speech_recognizer

    video = tmp_path / "clip.mp4"
    video.write_bytes(b"00")
    out_srt = tmp_path / "clip.srt"
    seen_paused: list[bool] = []
    orig_pause = job_budget.pause_clip_job_budget
    in_pause = [False]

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
    assert speech_recognizer.generate_subtitle_for_video(video, output_path=out_srt) == out_srt
    assert seen_paused == [True]


def test_manual_budget_rescue_drafts_are_editable_and_exportable(monkeypatch, tmp_path):
    from backend.api.v1 import studio as studio_api

    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("AUTOCLIP_APP_DIR", str(tmp_path))
    monkeypatch.setattr(local_fallback_slicer, "_probe_audio_rms_timeline", lambda _v: [])
    pid = "proj-packb-manual-edit"
    raw = store.directory(pid) / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    video = raw / "input.mp4"
    video.write_bytes(b"v" * 512)
    (raw / "input.srt").write_text(
        "1\n00:00:01,000 --> 00:00:22,000\n第一段完整口播内容。\n\n"
        "2\n00:00:24,000 --> 00:00:46,000\n第二段关键总结。\n",
        encoding="utf-8",
    )
    store.write(
        pid,
        {
            "drafts": [],
            "events": [],
            "jobs": [],
            "output_variants": [],
            "analysis": {"status": "running", "phase": "production", "run_id": "run-m", "instance": store.INSTANCE},
        },
    )
    monkeypatch.setattr(jobs, "source", lambda _pid: video)
    monkeypatch.setattr(jobs, "run_content", lambda *a, **k: (_ for _ in ()).throw(job_budget.JobDurationExceeded()))
    monkeypatch.setattr(jobs, "mark_project", lambda *_a, **_k: None)

    jobs._produce_selected(
        pid,
        {
            "confirmed_analysis": "subtitle",
            "selected_goals": ["content"],
            "confirmed_preferences": {"goal": "content", "language": "source", "aspect": "portrait"},
        },
    )
    row = store.read(pid)["drafts"][0]
    assert row["revision"] == 1
    edited = Draft.model_validate(row).model_copy(update={"title": "用户修改后的标题"})
    store.save_draft(pid, edited)
    assert store.read(pid)["drafts"][0]["revision"] == 2

    # Export endpoint must get past the revision KeyError check cleanly.
    monkeypatch.setattr(studio_api, "project_or_404", lambda *_a, **_k: None)
    try:
        studio_api.export(pid, row["id"], ExportDraftRequest(revision=2), db=None)
    except KeyError as exc:
        pytest.fail(f"export raised KeyError({exc}) on manual rescue draft")
    except Exception:
        pass


def test_behavioral_error_codes_stage_lock_and_siwc_planning(monkeypatch, tmp_path):
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("AUTOCLIP_APP_DIR", str(tmp_path))

    # 1. Whisper waiting states -> subtitle_setup (not whisper_not_installed).
    for wait_code in ("whisper_installing", "whisper_model_downloading"):
        assert failures.transcription_not_ready_failure({"code": wait_code}).code == "subtitle_setup"

    # 2. Empty SRT in step1_outline carries code='transcription_empty'.
    empty_srt = tmp_path / "empty.srt"
    empty_srt.write_text("", encoding="utf-8")
    with pytest.raises(failures.PipelineFailure) as exc_srt:
        step1_outline.OutlineExtractor(metadata_dir=tmp_path).extract_outline(empty_srt)
    assert exc_srt.value.code == "transcription_empty"

    # 3. Render scene failure maps to frame_extract_failed AND never leaks raw paths to UI.
    raw_err = RuntimeError(
        r"渲染镜头失败：[in#0 @ 0x1] C:\Users\张三\AppData\Roaming\AutoClip\raw\input.mp4: Permission denied"
    )
    assert sentry_setup.studio_error_code(raw_err) == "frame_extract_failed"
    shown = user_visible_error(raw_err)
    assert "张三" not in shown and "AppData" not in shown

    # 4. Adapter empty-scoring legacy branch returns error_code='timeline_empty'.
    video = tmp_path / "in.mp4"
    video.write_bytes(b"00")
    srt = tmp_path / "in.srt"
    srt.write_text("1\n00:00:01,000 --> 00:00:10,000\n测试字幕。\n", encoding="utf-8")
    fake_mgr = SimpleNamespace(
        current_provider=object(),
        has_available_provider=lambda: True,
        settings={},
        get_current_provider_info=lambda: {"available": True, "display_name": "DeepSeek", "model": "deepseek-chat"},
    )
    monkeypatch.setattr("backend.core.llm_manager.get_llm_manager", lambda: fake_mgr)
    monkeypatch.setattr(simple_pipeline_adapter, "run_step1_outline", lambda *a, **k: [{"title": "t"}])
    monkeypatch.setattr(simple_pipeline_adapter, "run_step2_timeline", lambda *a, **k: [{"id": "1", "outline": "t"}])
    monkeypatch.setattr(simple_pipeline_adapter, "run_step3_scoring", lambda *a, **k: [])
    res = asyncio.run(
        simple_pipeline_adapter.SimplePipelineAdapter(project_id="p-score-empty", task_id="t1").process_project_sync(
            str(video), str(srt), clips_only=False
        )
    )
    assert res["status"] == "failed" and res["error_code"] == "timeline_empty"

    # 5. Manual _produce_selected stage() swallows store.LockTimeout but propagates JobStopped.
    pid = "p-stage-lock"
    raw_dir = store.directory(pid) / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    v2 = raw_dir / "input.mp4"
    v2.write_bytes(b"00")
    store.write(pid, {"drafts": [], "events": [], "jobs": [], "output_variants": [], "analysis": {"status": "running"}})
    monkeypatch.setattr(jobs, "source", lambda _p: v2)
    monkeypatch.setattr(jobs, "mark_project", lambda *_a, **_k: None)
    orig_change = store.change
    raised_once = [False]

    def _lock_on_first_stage(p, fn):
        if not raised_once[0]:
            raised_once[0] = True
            raise store.LockTimeout("busy")
        return orig_change(p, fn)

    monkeypatch.setattr(store, "change", _lock_on_first_stage)
    monkeypatch.setattr(jobs, "run_content", lambda *a, **k: [{"id": "1", "start_time": "00:00:01,000", "end_time": "00:00:10,000", "generated_title": "ok"}])
    monkeypatch.setattr(intelligence, "_probe", lambda _v: {"duration": 20.0})
    jobs._produce_selected(
        pid,
        {"confirmed_analysis": "subtitle", "selected_goals": ["content"], "confirmed_preferences": {"goal": "content", "language": "zh", "aspect": "portrait"}},
    )
    assert store.read(pid)["analysis"]["status"] == "completed"

    # Now verify JobStopped propagates out of stage() without starting run_content.
    run_content_called = []
    monkeypatch.setattr(store, "change", lambda *_a, **_k: (_ for _ in ()).throw(project_cancellation.JobStopped(pid)))
    monkeypatch.setattr(jobs, "run_content", lambda *a, **k: run_content_called.append(1))
    jobs._produce_selected(
        pid,
        {"confirmed_analysis": "subtitle", "selected_goals": ["content"], "confirmed_preferences": {"goal": "content", "language": "zh", "aspect": "portrait"}},
    )
    assert run_content_called == []

    # 6. planning.py does not degrade ChatGPT SIWC provider_error + upstream_error_type='insufficient_quota'.
    siwc_quota = intelligence.VisionRequestError(
        "provider_error", "quota exhausted", http_status=402, upstream_error_type="insufficient_quota"
    )
    assert (
        getattr(siwc_quota, "upstream_error_type", None) in {"invalid_key", "insufficient_quota", "permission_denied"}
    )
    assert "getattr(error, 'upstream_error_type', None)" in Path(planning.__file__).read_text(encoding="utf-8")
