"""Regression tests for v1.6.9:
1. PYTHON-FASTAPI-1S (1-5): short-highlights-only auto-generation settles as partial without Sentry error.
2. Roadmap 2-3: clip_finder scales LOCAL_WINDOW.chars to Ollama's live /api/ps context_length.
"""
from __future__ import annotations

import httpx

from backend.pipeline import clip_finder
from backend.services.studio import attempts, jobs, store


def test_python_fastapi_1s_short_highlights_only_settles_partial_without_sentry_error(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "get_projects_directory", lambda: tmp_path / "projects")
    pid = "proj_short_highlights_1s"
    (tmp_path / "projects" / pid / "metadata").mkdir(parents=True)

    def seed(data):
        receipt = attempts.open_attempt(data, "generation", run_id="run_1s", now=store.now())
        data["analysis"] = {
            "provider": "deepseek",
            "config_source": "preset",
            "status": "running",
            "phase": "production",
            "run_id": "run_1s",
            "instance": store.INSTANCE,
        }
        data["generation"] = {
            "provider": "deepseek",
            "config_source": "preset",
            "status": "production",
            "attempt_id": receipt["attempt_id"],
            "auto_start": True,
            "requested_platforms": ["douyin"],
            "instance": store.INSTANCE,
        }

    store.change(pid, seed)

    events = [{"id": "ev1", "label": "高光", "start": 10.0, "end": 18.0, "evidence": "kill"}]
    sentry_calls: list[BaseException] = []
    marked: list[tuple[str, str]] = []

    monkeypatch.setattr(jobs, "source", lambda _pid: tmp_path / "unused.mp4")
    monkeypatch.setattr(jobs, "_initial_derive", lambda *_a, **_k: ([], [], events, None))
    monkeypatch.setattr(jobs, "capture_studio_exception", lambda err, *_a, **_k: sentry_calls.append(err))
    monkeypatch.setattr(jobs, "mark_project", lambda p, status, **_k: marked.append((p, status)))

    jobs._auto_generate(pid, {"content_type": "gameplay"})

    after = store.read(pid)
    assert after["generation"]["status"] == "partial"
    assert after["generation"]["error_code"] == "validation"
    assert after["generation"]["failure_stage"] == "production"
    assert after["analysis"]["status"] == "completed"
    assert after["analysis"]["outcome"] == "partial"
    assert after["events"] == events
    assert marked == [(pid, "completed")]
    assert sentry_calls == []
    assert attempts.current(after) is None
    settled = next(a for a in after["attempts"] if a["state"] == "partial")
    terminal = attempts._terminal_event(settled)
    assert terminal["event"] == "studio_generation_finished"
    assert terminal["properties"]["outcome"] == "partial"


def test_ollama_context_length_scales_local_window_safely(monkeypatch):
    import backend.core.llm_manager as llm_manager

    class _Mgr:
        def __init__(self, settings):
            self.settings = settings

        def get_current_provider_info(self):
            return {"available": True}

    settings = {
        "llm_provider": "openai",
        "llm_provider_preset": "ollama",
        "openai_base_url": "http://127.0.0.1:11434/v1",
        "model_name": "qwen2.5:7b",
    }
    monkeypatch.setattr(llm_manager, "get_llm_manager", lambda: _Mgr(settings))
    monkeypatch.delenv("OLLAMA_CONTEXT_LENGTH", raising=False)

    # 1. Default 4096 Ollama context -> shrinks LOCAL_WINDOW.chars safely below 4K token budget
    monkeypatch.setattr(
        httpx,
        "get",
        lambda url, **_k: httpx.Response(
            200,
            json={"models": [{"name": "qwen2.5:7b", "context_length": 4096}]},
            request=httpx.Request("GET", url),
        ),
    )
    w_4k = clip_finder.window_size()
    assert w_4k.kind == "local"
    assert 3_000 <= w_4k.chars <= 5_000

    # 2. 8192 Ollama context -> intermediate window
    monkeypatch.setattr(
        httpx,
        "get",
        lambda url, **_k: httpx.Response(
            200,
            json={"models": [{"name": "qwen2.5:7b", "context_length": 8192}]},
            request=httpx.Request("GET", url),
        ),
    )
    w_8k = clip_finder.window_size()
    assert w_8k.kind == "local"
    assert w_4k.chars < w_8k.chars < clip_finder.LOCAL_WINDOW.chars

    # 3. 32768 Ollama context -> preserves full LOCAL_WINDOW (12,000 chars)
    monkeypatch.setattr(
        httpx,
        "get",
        lambda url, **_k: httpx.Response(
            200,
            json={"models": [{"name": "qwen2.5:7b", "context_length": 32768}]},
            request=httpx.Request("GET", url),
        ),
    )
    assert clip_finder.window_size() == clip_finder.LOCAL_WINDOW

    # 4. Omitted tag resolves to :latest, not arbitrary prefix (e.g. qwen2.5 != qwen2.5:7b)
    settings_untagged = {**settings, "model_name": "qwen2.5"}
    monkeypatch.setattr(llm_manager, "get_llm_manager", lambda: _Mgr(settings_untagged))
    monkeypatch.setattr(
        httpx,
        "get",
        lambda url, **_k: httpx.Response(
            200,
            json={
                "models": [
                    {"name": "qwen2.5:7b", "context_length": 32768},
                    {"name": "qwen2.5:latest", "context_length": 4096},
                ]
            },
            request=httpx.Request("GET", url),
        ),
    )
    assert clip_finder.window_size().chars == w_4k.chars
    # Registry host:port with omitted tag still appends :latest cleanly
    assert clip_finder._normalize_ollama_model_name("registry.example:5000/team/model") == "registry.example:5000/team/model:latest"

    # 5. Unrelated loaded model must NOT override configured model or OLLAMA_CONTEXT_LENGTH
    monkeypatch.setattr(llm_manager, "get_llm_manager", lambda: _Mgr(settings))
    monkeypatch.setenv("OLLAMA_CONTEXT_LENGTH", "2048")
    monkeypatch.setattr(
        httpx,
        "get",
        lambda url, **_k: httpx.Response(
            200,
            json={"models": [{"name": "llama3:latest", "context_length": 32768}]},
            request=httpx.Request("GET", url),
        ),
    )
    monkeypatch.setattr(
        httpx,
        "post",
        lambda url, **_k: httpx.Response(
            200,
            json={"parameters": "", "model_info": {"qwen2.context_length": 32768}},
            request=httpx.Request("POST", url),
        ),
    )
    w_2k = clip_finder.window_size()
    assert 800 <= w_2k.chars <= 1_000
    assert w_2k.overlap < 10.0
    dense_rows = [{"start": i * 3.0, "end": (i + 1) * 3.0, "text": "x" * 60} for i in range(700)]
    dense_spans = clip_finder.windows(dense_rows, w_2k)
    assert len(dense_spans) < 80
    monkeypatch.delenv("OLLAMA_CONTEXT_LENGTH", raising=False)

    # 6. Cold model with /api/show PARAMETER num_ctx 16384 keeps full LOCAL_WINDOW; without num_ctx uses cold default 4096
    monkeypatch.setattr(
        httpx,
        "get",
        lambda url, **_k: httpx.Response(200, json={"models": []}, request=httpx.Request("GET", url)),
    )
    monkeypatch.setattr(
        httpx,
        "post",
        lambda url, **_k: httpx.Response(
            200,
            json={"parameters": "num_ctx 16384\ntemperature 0.7"},
            request=httpx.Request("POST", url),
        ),
    )
    assert clip_finder.window_size() == clip_finder.LOCAL_WINDOW
    monkeypatch.setattr(
        httpx,
        "post",
        lambda url, **_k: httpx.Response(
            200,
            json={"parameters": "temperature 0.7", "model_info": {"qwen2.context_length": 32768}},
            request=httpx.Request("POST", url),
        ),
    )
    assert clip_finder.window_size().chars == w_4k.chars

    # 7. Unreachable /api/ps -> safely caps at Ollama cold default 4096 rather than assuming 16K
    def offline(*_a, **_k):
        raise httpx.ConnectError("offline")

    monkeypatch.setattr(httpx, "get", offline)
    assert clip_finder.window_size().chars == w_4k.chars
