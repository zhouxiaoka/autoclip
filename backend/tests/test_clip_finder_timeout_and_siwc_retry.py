"""Red-first regressions for clip_finder timeout window splitting, sub-window partial survival, and SIWC transport retries."""
from __future__ import annotations

import io

import pytest
import requests


def _entries(count: int = 20):
    return [
        {
            "start_time": f"00:{i // 12:02d}:{(i % 12) * 5:02d},000",
            "end_time": f"00:{i // 12:02d}:{(i % 12) * 5 + 4:02d},000",
            "text": f"这是一段完整口播内容第 {i} 句。",
        }
        for i in range(count)
    ]


def test_clip_finder_splits_window_on_timeout_and_preserves_surviving_half(monkeypatch):
    """A large single window that times out splits in half; if one half survives and the other still fails transiently, surviving clips are kept."""
    from backend.pipeline import clip_finder, concurrency

    monkeypatch.setattr(clip_finder, "_wait_before_retry", lambda *a, **k: None)
    monkeypatch.setattr(clip_finder, "backoff_seconds", lambda *a, **k: 0)
    concurrency.reset_limiter()

    seen_spans: list[tuple[int, int]] = []

    def call_timeout_then_partial(prompt, payload):
        lines = payload["rows"].splitlines()
        first_id = int(lines[0].split("|", 1)[0])
        last_id = int(lines[-1].split("|", 1)[0])
        seen_spans.append((first_id, last_id))
        # Full 20-row window times out; splitting produces (0, 9) and (10, 19).
        if len(lines) > 12:
            raise TimeoutError("read timed out on large window")
        # Left half persistently 503s even after retries; right half succeeds.
        if first_id == 0:
            err = RuntimeError("upstream unavailable")
            err.status_code = 503  # type: ignore[attr-defined]
            raise err
        return {
            "clips": [
                {"start": first_id, "end": min(last_id, first_id + 5), "title": "后半段有效观点", "score": 0.9}
            ]
        }

    clips = clip_finder.find_clips(
        _entries(20), call_timeout_then_partial, threshold=0.5, window=clip_finder.CLOUD_WINDOW
    )
    assert clips
    assert any(c["generated_title"] == "后半段有效观点" for c in clips)
    # Full window should have been split immediately on timeout instead of retried 3 times at full size.
    assert seen_spans.count((0, 19)) == 1
    assert any(span[1] - span[0] < 12 for span in seen_spans[1:])
    concurrency.reset_limiter()


def test_clip_finder_raises_timeout_when_all_split_halves_timeout(monkeypatch):
    """When every split sub-window exhausts timeout retries, the original TimeoutError is still raised."""
    from backend.pipeline import clip_finder, concurrency

    monkeypatch.setattr(clip_finder, "_wait_before_retry", lambda *a, **k: None)
    monkeypatch.setattr(clip_finder, "backoff_seconds", lambda *a, **k: 0)
    concurrency.reset_limiter()

    def always_timeout(prompt, payload):
        raise TimeoutError("persistent timeout")

    with pytest.raises(TimeoutError):
        clip_finder.find_clips(_entries(16), always_timeout, threshold=0.5, window=clip_finder.CLOUD_WINDOW)
    concurrency.reset_limiter()


def _sse_response(lines: list[str], status_code: int = 200, content_type: str = "text/event-stream") -> requests.Response:
    resp = requests.Response()
    resp.status_code = status_code
    resp.headers["Content-Type"] = content_type
    resp.raw = io.BytesIO("".join(lines).encode("utf-8"))
    return resp


def test_siwc_retries_invalid_stream_and_response_incomplete_and_408(monkeypatch):
    """call_responses_stream retries retryable invalid_stream, empty response_incomplete, HTTP 408, and ConnectTimeout."""
    from backend.core import openai_responses_transport as transport

    monkeypatch.setattr(transport.time, "sleep", lambda _s: None)

    # 1. invalid_stream (malformed JSON) then success
    attempts = {"n": 0}

    def fake_post_invalid(url, headers, payload, timeout):
        attempts["n"] += 1
        if attempts["n"] == 1:
            return _sse_response(["data: {broken-json\n\n"])
        return _sse_response([
            'data: {"type":"response.output_text.delta","delta":"OK"}\n\n',
            'data: {"type":"response.completed","response":{"model":"gpt-5","status":"completed"}}\n\n',
        ])

    monkeypatch.setattr(transport, "_post_stream", fake_post_invalid)
    res = transport.call_responses_stream(
        api_base="https://example.test/v1",
        model="gpt-5",
        input_messages=[{"role": "user", "content": "hi"}],
        token_provider=lambda _f: "tok",
    )
    assert res.content == "OK"
    assert attempts["n"] == 2

    # 2. empty response.incomplete then success
    attempts["n"] = 0

    def fake_post_incomplete(url, headers, payload, timeout):
        attempts["n"] += 1
        if attempts["n"] == 1:
            return _sse_response([
                'data: {"type":"response.incomplete","response":{"status":"incomplete","incomplete_details":{"reason":"content_filter"}}}\n\n'
            ])
        return _sse_response([
            'data: {"type":"response.output_text.delta","delta":"DONE"}\n\n',
            'data: {"type":"response.completed","response":{"model":"gpt-5","status":"completed"}}\n\n',
        ])

    monkeypatch.setattr(transport, "_post_stream", fake_post_incomplete)
    res = transport.call_responses_stream(
        api_base="https://example.test/v1",
        model="gpt-5",
        input_messages=[{"role": "user", "content": "hi"}],
        token_provider=lambda _f: "tok",
    )
    assert res.content == "DONE"
    assert attempts["n"] == 2

    # 3. HTTP 408 then success
    attempts["n"] = 0

    def fake_post_408(url, headers, payload, timeout):
        attempts["n"] += 1
        if attempts["n"] == 1:
            return _sse_response(['{"error":{"message":"request timeout"}}'], status_code=408, content_type="application/json")
        return _sse_response([
            'data: {"type":"response.output_text.delta","delta":"RECOVERED"}\n\n',
            'data: {"type":"response.completed","response":{"model":"gpt-5","status":"completed"}}\n\n',
        ])

    monkeypatch.setattr(transport, "_post_stream", fake_post_408)
    res = transport.call_responses_stream(
        api_base="https://example.test/v1",
        model="gpt-5",
        input_messages=[{"role": "user", "content": "hi"}],
        token_provider=lambda _f: "tok",
    )
    assert res.content == "RECOVERED"
    assert attempts["n"] == 2

    # 4. ConnectTimeout then success
    attempts["n"] = 0

    def fake_post_connect_timeout(url, headers, payload, timeout):
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise requests.exceptions.ConnectTimeout("connect timed out")
        return _sse_response([
            'data: {"type":"response.output_text.delta","delta":"CONNECTED"}\n\n',
            'data: {"type":"response.completed","response":{"model":"gpt-5","status":"completed"}}\n\n',
        ])

    monkeypatch.setattr(transport, "_post_stream", fake_post_connect_timeout)
    res = transport.call_responses_stream(
        api_base="https://example.test/v1",
        model="gpt-5",
        input_messages=[{"role": "user", "content": "hi"}],
        token_provider=lambda _f: "tok",
    )
    assert res.content == "CONNECTED"
    assert attempts["n"] == 2


def test_siwc_max_output_tokens_incomplete_returns_length_finish_reason(monkeypatch):
    """When SIWC hits max_output_tokens after emitting text, return finish_reason='length' so callers can split instead of failing."""
    from backend.core import openai_responses_transport as transport

    def fake_post(url, headers, payload, timeout):
        return _sse_response([
            'data: {"type":"response.output_text.delta","delta":"{\\"clips\\":[{\\"start\\":0"}\n\n',
            'data: {"type":"response.incomplete","response":{"model":"gpt-5","status":"incomplete","incomplete_details":{"reason":"max_output_tokens"},"usage":{"input_tokens":100,"output_tokens":4096}}}\n\n',
        ])

    monkeypatch.setattr(transport, "_post_stream", fake_post)
    res = transport.call_responses_stream(
        api_base="https://example.test/v1",
        model="gpt-5",
        input_messages=[{"role": "user", "content": "hi"}],
        token_provider=lambda _f: "tok",
    )
    assert res.finish_reason == "length"
    assert res.content.startswith('{"clips":')
    assert res.usage == {"prompt_tokens": 100, "input_tokens": 100, "completion_tokens": 4096, "output_tokens": 4096}
