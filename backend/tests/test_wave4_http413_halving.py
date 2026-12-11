"""Wave 4 PR #4 regressions: HTTP 413 payload-too-large must NOT be retried as rate_limited
and must trigger immediate window halving in clip_finder & editorial_v2/narrative_finder.
"""
from __future__ import annotations

import json
import pytest

from backend.core.llm_degrade import should_degrade_to_next
from backend.core.llm_retry import max_attempts_for
from backend.core.upstream_errors import UpstreamErrorType, classify_exception, classify_upstream_error


class _Groq413Error(RuntimeError):
    """Simulates Groq / OpenAI-compatible HTTP 413 carrying code='rate_limit_exceeded'."""

    def __init__(self, requested: int = 14000, limit: int = 8000):
        self.status_code = 413
        self.body = {
            "error": {
                "message": (
                    f"Request too large for model `openai/gpt-oss-120b` on tokens per minute (TPM): "
                    f"Limit {limit}, Requested {requested}. The input or output tokens must be reduced "
                    f"in order to run successfully."
                ),
                "type": "tokens",
                "code": "rate_limit_exceeded",
            }
        }
        super().__init__(f"Error code: 413 - {self.body}")


def test_http_413_with_rate_limit_exceeded_code_is_not_retryable_rate_limited():
    err = _Groq413Error()

    classified_direct = classify_upstream_error(413, err.body)
    assert classified_direct.error_type is not UpstreamErrorType.RATE_LIMITED
    assert classified_direct.retryable is False

    classified_exc = classify_exception(err)
    assert classified_exc.error_type is not UpstreamErrorType.RATE_LIMITED
    assert classified_exc.retryable is False
    assert max_attempts_for(classified_exc.error_type, default=3) == 1


def test_http_413_with_rate_limit_exceeded_code_does_not_degrade_same_oversized_payload():
    err = _Groq413Error()
    assert should_degrade_to_next(err) is False


def test_clip_finder_halves_deeply_on_groq_413_without_rate_limit_retry(monkeypatch):
    from backend.pipeline import clip_finder

    monkeypatch.setattr(clip_finder, "checkpoint", lambda: None)
    monkeypatch.setattr(clip_finder, "_wait_before_retry", lambda *_a, **_kw: None)

    entries = [
        {
            "start_time": clip_finder.to_srt_time(float(i * 5)),
            "end_time": clip_finder.to_srt_time(float(i * 5 + 4)),
            "text": f"line {i} " + ("x" * 120),
        }
        for i in range(64)
    ]
    observed_sizes: list[int] = []

    def call_groq_413(prompt, payload):
        rows_text = payload["rows"]
        row_count = len([ln for ln in rows_text.splitlines() if ln.strip()])
        observed_sizes.append(row_count)
        # Only succeeds once window is split 3 times (64 -> 32 -> 16 -> 8 rows)
        if row_count > 10:
            raise _Groq413Error(requested=row_count * 300, limit=3000)
        first_idx = int(rows_text.splitlines()[0].split("|", 1)[0])
        last_idx = int(rows_text.splitlines()[-1].split("|", 1)[0])
        return json.dumps({
            "clips": [
                {
                    "start_row": first_idx,
                    "end_row": last_idx,
                    "title": f"片段 {first_idx}",
                    "reason": "完整片段",
                    "score": 0.9,
                }
            ]
        }, ensure_ascii=False)

    clips = clip_finder.find_clips(entries, call_groq_413, threshold=0.5, window=clip_finder.CLOUD_WINDOW)
    assert len(clips) >= 1
    # Initial 64-row window must only be attempted ONCE (never retried verbatim as rate_limited)
    assert observed_sizes.count(64) == 1
    assert any(sz <= 10 for sz in observed_sizes)


def test_editorial_v2_narrative_finder_halves_deeply_on_groq_413(monkeypatch):
    from backend.pipeline import clip_finder
    from backend.pipeline.editorial_v2 import narrative_finder
    from backend.pipeline.editorial_v2.discourse_index import build_discourse_document

    monkeypatch.setattr(narrative_finder, "touch_clip_job_progress", lambda: None)
    monkeypatch.setattr(narrative_finder, "_wait_before_retry", lambda *_a, **_kw: None)

    entries = [
        {
            "start_time": clip_finder.to_srt_time(float(i * 5)),
            "end_time": clip_finder.to_srt_time(float(i * 5 + 4.5)),
            "text": f"第{i}句完整观点内容用于测试长窗口切分与缩窗逻辑，阐述核心论据与结论。",
        }
        for i in range(64)
    ]
    doc = build_discourse_document(entries)
    rows = doc.rows

    observed_sizes: list[int] = []

    def call_groq_413(prompt, payload):
        rows_text = payload["rows"]
        lines = [ln for ln in rows_text.splitlines() if ln.strip()]
        row_count = len(lines)
        observed_sizes.append(row_count)
        if row_count > 10:
            raise _Groq413Error(requested=row_count * 300, limit=3000)
        first_idx = int(lines[0].split("|", 1)[0])
        last_idx = int(lines[-1].split("|", 1)[0])
        return json.dumps({
            "clips": [
                {
                    "start_row": first_idx,
                    "end_row": last_idx,
                    "opening_quote": rows[first_idx].text[:10],
                    "closing_quote": rows[last_idx].text[-10:],
                    "title": f"观点 {first_idx}",
                    "premise": "核心论点完整阐述",
                    "arc_type": "argument",
                    "editorial_score": 8.5,
                }
            ]
        }, ensure_ascii=False)

    candidates, _meta = narrative_finder.discover_narrative_candidates(doc, call_groq_413)
    assert len(candidates) >= 1
    assert observed_sizes.count(64) == 1
    assert any(sz <= 10 for sz in observed_sizes)
