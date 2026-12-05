"""Red-first regressions for Step 1 outline and Step 2 timeline timeout/context-length chunk splitting."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from backend.pipeline import step1_outline, step2_timeline
from backend.pipeline.failures import PipelineFailure


def _make_long_srt(count: int = 16) -> str:
    blocks = []
    for idx in range(1, count + 1):
        start_s = (idx - 1) * 10
        end_s = idx * 10
        sh, sm, ss = start_s // 3600, (start_s % 3600) // 60, start_s % 60
        eh, em, es = end_s // 3600, (end_s % 3600) // 60, end_s % 60
        line = f"第{idx}段访谈内容详细讨论了人工智能工程化落地的核心经验与真实案例分析。" * 3
        blocks.append(f"{idx}\n{sh:02d}:{sm:02d}:{ss:02d},000 --> {eh:02d}:{em:02d}:{es:02d},000\n{line}\n")
    return "\n".join(blocks)


def _http_error(status: int, message: str) -> Exception:
    exc = RuntimeError(message)
    exc.status_code = status
    return exc


def test_step1_splits_large_chunk_on_timeout_and_recovers_both_halves(tmp_path, monkeypatch):
    prompt = tmp_path / "outline.txt"
    prompt.write_text("提取大纲", encoding="utf-8")
    seen_lengths: list[int] = []

    class SplitLLM:
        def call_with_retry(self, _prompt, input_data=None, **_kw):
            text = (input_data or {}).get("text", "")
            seen_lengths.append(len(text))
            if len(text) >= 1000:
                raise TimeoutError("read timeout on oversized chunk")
            if "第1段" in text:
                return json.dumps([{"title": "上半场核心观点", "subtopics": ["案例一"]}], ensure_ascii=False)
            return json.dumps([{"title": "下半场核心观点", "subtopics": ["案例二"]}], ensure_ascii=False)

    monkeypatch.setattr(step1_outline, "LLMClient", lambda: SplitLLM())
    extractor = step1_outline.OutlineExtractor(metadata_dir=tmp_path / "meta", prompt_files={"outline": prompt})
    srt = tmp_path / "long.srt"
    srt.write_text(_make_long_srt(16), encoding="utf-8")

    outlines = extractor.extract_outline(srt)
    titles = [o["title"] for o in outlines]
    assert titles == ["上半场核心观点", "下半场核心观点"]
    assert len(seen_lengths) == 3
    assert seen_lengths[0] >= 1000
    assert seen_lengths[1] < seen_lengths[0] and seen_lengths[2] < seen_lengths[0]


def test_step1_splits_large_chunk_on_context_too_long_and_keeps_surviving_half(tmp_path, monkeypatch):
    prompt = tmp_path / "outline.txt"
    prompt.write_text("提取大纲", encoding="utf-8")

    class HalfSurvivesLLM:
        def call_with_retry(self, _prompt, input_data=None, **_kw):
            text = (input_data or {}).get("text", "")
            if len(text) >= 1000:
                raise _http_error(413, "maximum context length exceeded")
            if "第1段" in text:
                return json.dumps([{"title": "幸存前半话题", "subtopics": ["要点"]}], ensure_ascii=False)
            raise TimeoutError("second half timed out")

    monkeypatch.setattr(step1_outline, "LLMClient", lambda: HalfSurvivesLLM())
    extractor = step1_outline.OutlineExtractor(metadata_dir=tmp_path / "meta", prompt_files={"outline": prompt})
    srt = tmp_path / "long.srt"
    srt.write_text(_make_long_srt(16), encoding="utf-8")

    outlines = extractor.extract_outline(srt)
    assert [o["title"] for o in outlines] == ["幸存前半话题"]


def test_step1_does_not_split_auth_error_on_large_chunk(tmp_path, monkeypatch):
    prompt = tmp_path / "outline.txt"
    prompt.write_text("提取大纲", encoding="utf-8")
    calls = 0

    class AuthFailLLM:
        def call_with_retry(self, _prompt, input_data=None, **_kw):
            nonlocal calls
            calls += 1
            raise _http_error(401, "invalid_api_key")

    monkeypatch.setattr(step1_outline, "LLMClient", lambda: AuthFailLLM())
    extractor = step1_outline.OutlineExtractor(metadata_dir=tmp_path / "meta", prompt_files={"outline": prompt})
    srt = tmp_path / "long.srt"
    srt.write_text(_make_long_srt(16), encoding="utf-8")

    with pytest.raises(PipelineFailure) as caught:
        extractor.extract_outline(srt)
    assert calls == 1
    assert caught.value.upstream_error_type == "invalid_key"


def _make_step2_fixture(tmp_path: Path, entry_count: int = 16):
    prompt = tmp_path / "timeline.txt"
    prompt.write_text("提取时间线", encoding="utf-8")
    meta = tmp_path / "meta"
    meta.mkdir(parents=True, exist_ok=True)
    srt_chunks = meta / "step1_srt_chunks"
    srt_chunks.mkdir(parents=True, exist_ok=True)
    entries = []
    for idx in range(1, entry_count + 1):
        s = (idx - 1) * 10
        e = idx * 10
        entries.append({
            "index": idx,
            "start_time": f"00:{s // 60:02d}:{s % 60:02d},000",
            "end_time": f"00:{e // 60:02d}:{e % 60:02d},000",
            "text": f"第{idx}句详细讲解系统架构与高并发容错设计方案和落地实践。" * 2,
        })
    (srt_chunks / "chunk_0.json").write_text(json.dumps(entries, ensure_ascii=False), encoding="utf-8")
    outlines = [
        {"title": "架构设计", "subtopics": ["容错"], "chunk_index": 0},
        {"title": "落地实践", "subtopics": ["高并发"], "chunk_index": 0},
    ]
    extractor = step2_timeline.TimelineExtractor(metadata_dir=meta, prompt_files={"timeline": prompt})
    return extractor, outlines


def test_step2_splits_large_srt_chunk_on_timeout_and_deduplicates(tmp_path):
    extractor, outlines = _make_step2_fixture(tmp_path, entry_count=16)
    seen_lengths: list[int] = []

    def fake_call(_prompt, input_data=None, **_kw):
        srt_text = (input_data or {}).get("srt_text", "")
        seen_lengths.append(len(srt_text))
        if len(srt_text) >= 1200:
            raise TimeoutError("read timed out")
        if "第1句" in srt_text:
            return json.dumps([
                {"outline": "架构设计", "start_time": "00:00:00,000", "end_time": "00:00:50,000", "content": ["容错"]},
                {"outline": "边界话题", "start_time": "00:01:00,000", "end_time": "00:01:30,000", "content": ["重叠"]},
            ], ensure_ascii=False)
        return json.dumps([
            {"outline": "边界话题", "start_time": "00:01:00,000", "end_time": "00:01:30,000", "content": ["重叠"]},
            {"outline": "落地实践", "start_time": "00:01:30,000", "end_time": "00:02:30,000", "content": ["高并发"]},
        ], ensure_ascii=False)

    extractor.llm_client.call_with_retry = fake_call
    result = extractor.extract_timeline(outlines)
    assert [item["outline"] for item in result] == ["架构设计", "边界话题", "落地实践"]
    assert len(seen_lengths) == 3
    assert extractor.extraction_report["chunks"][0]["outcome"] == "parsed"


def test_step2_splits_large_srt_chunk_on_context_too_long_and_keeps_surviving_half(tmp_path):
    extractor, outlines = _make_step2_fixture(tmp_path, entry_count=16)

    def fake_call(_prompt, input_data=None, **_kw):
        srt_text = (input_data or {}).get("srt_text", "")
        if len(srt_text) >= 1200:
            raise _http_error(413, "context_length_exceeded")
        if "第1句" in srt_text:
            return json.dumps([
                {"outline": "架构设计", "start_time": "00:00:00,000", "end_time": "00:00:50,000", "content": ["容错"]},
            ], ensure_ascii=False)
        raise TimeoutError("second half timed out")

    extractor.llm_client.call_with_retry = fake_call
    result = extractor.extract_timeline(outlines)
    assert [item["outline"] for item in result] == ["架构设计"]
    assert extractor.extraction_report["chunks"][0]["outcome"] == "parsed"


def test_step2_does_not_split_auth_error_on_large_chunk(tmp_path):
    extractor, outlines = _make_step2_fixture(tmp_path, entry_count=16)
    calls = 0

    def fake_call(_prompt, input_data=None, **_kw):
        nonlocal calls
        calls += 1
        raise _http_error(401, "invalid_api_key")

    extractor.llm_client.call_with_retry = fake_call
    result = extractor.extract_timeline(outlines)
    assert result == []
    assert calls == 1
    assert extractor.extraction_report["chunks"][0]["outcome"] == "call_failed"
    assert extractor.extraction_report["chunks"][0]["upstream_error_type"] == "invalid_key"


def test_is_splittable_rejects_permanent_401_even_with_context_length_text():
    exc = _http_error(401, "invalid_api_key; maximum context length is 8192")
    assert step1_outline.is_splittable_chunk_error(exc) is False


def test_step1_timeout_split_runs_within_real_llm_manager_chunk_budget(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from backend.core.llm_manager import LLMManager

    monkeypatch.setattr("time.sleep", lambda _s: None)
    prompt = tmp_path / "outline.txt"
    prompt.write_text("提取大纲", encoding="utf-8")

    manager = LLMManager.__new__(LLMManager)
    manager._reload_if_settings_changed = lambda: None
    manager._snapshot_call_route = lambda: SimpleNamespace(settings={"model_source": "user"})
    seen_lengths: list[int] = []

    def fake_call(_prompt, input_data=None, **_kw):
        text = (input_data or {}).get("text", "")
        seen_lengths.append(len(text))
        if len(text) >= 1000:
            raise TimeoutError("parent timeout")
        if "第1段" in text:
            return json.dumps([{"title": "预算内前半", "subtopics": ["一"]}], ensure_ascii=False)
        return json.dumps([{"title": "预算内后半", "subtopics": ["二"]}], ensure_ascii=False)

    manager.call = fake_call
    monkeypatch.setattr(step1_outline, "LLMClient", lambda: SimpleNamespace(call_with_retry=manager.call_with_retry))

    extractor = step1_outline.OutlineExtractor(metadata_dir=tmp_path / "meta", prompt_files={"outline": prompt})
    srt = tmp_path / "long.srt"
    srt.write_text(_make_long_srt(16), encoding="utf-8")

    outlines = extractor.extract_outline(srt)
    assert [o["title"] for o in outlines] == ["预算内前半", "预算内后半"]
    assert len(seen_lengths) == 3


def test_step2_truncated_json_finish_reason_length_triggers_split(tmp_path):
    from backend.core import llm_usage

    extractor, outlines = _make_step2_fixture(tmp_path, entry_count=16)
    seen_lengths: list[int] = []

    def fake_call(_prompt, input_data=None, **_kw):
        srt_text = (input_data or {}).get("srt_text", "")
        seen_lengths.append(len(srt_text))
        if len(srt_text) >= 1200:
            llm_usage.set_last_finish_reason("length")
            return '[{"outline": "架构设计", "start_time": "00:00:00,000"'  # truncated invalid JSON
        llm_usage.set_last_finish_reason("stop")
        if "第1句" in srt_text:
            return json.dumps([
                {"outline": "架构设计", "start_time": "00:00:00,000", "end_time": "00:00:50,000", "content": ["容错"]},
            ], ensure_ascii=False)
        return json.dumps([
            {"outline": "落地实践", "start_time": "00:01:30,000", "end_time": "00:02:30,000", "content": ["高并发"]},
        ], ensure_ascii=False)

    extractor.llm_client.call_with_retry = fake_call
    result = extractor.extract_timeline(outlines)
    assert [item["outline"] for item in result] == ["架构设计", "落地实践"]
    assert len(seen_lengths) == 3
    assert extractor.extraction_report["chunks"][0]["outcome"] == "parsed"


def test_step1_splittable_chunk_preserves_candidate_progression_on_rate_limit(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from backend.core import llm_degrade
    from backend.core.llm_manager import LLMManager

    monkeypatch.setattr("time.sleep", lambda _s: None)
    monkeypatch.setattr(llm_degrade, "candidates_for_call", lambda _s: ("m1", "m2", "m3"))
    prompt = tmp_path / "outline.txt"
    prompt.write_text("提取大纲", encoding="utf-8")

    manager = LLMManager.__new__(LLMManager)
    manager._reload_if_settings_changed = lambda: None
    manager._snapshot_call_route = lambda: SimpleNamespace(settings={"model_source": "preset"})
    visited: list[str] = []

    def fake_call(_prompt, input_data=None, *, model=None, **_kw):
        visited.append(str(model))
        if model in {"m1", "m2"}:
            err = RuntimeError("rate_limit_exceeded")
            err.status_code = 429
            err.code = "rate_limit_exceeded"
            raise err
        return json.dumps([{"title": "第三候选成功", "subtopics": ["恢复"]}], ensure_ascii=False)

    manager.call = fake_call
    monkeypatch.setattr(step1_outline, "LLMClient", lambda: SimpleNamespace(call_with_retry=manager.call_with_retry))

    extractor = step1_outline.OutlineExtractor(metadata_dir=tmp_path / "meta", prompt_files={"outline": prompt})
    srt = tmp_path / "long.srt"
    srt.write_text(_make_long_srt(16), encoding="utf-8")

    outlines = extractor.extract_outline(srt)
    assert visited == ["m1", "m2", "m3"]
    assert [o["title"] for o in outlines] == ["第三候选成功"]


def test_step1_left_half_503_does_not_starve_right_half_under_chunk_cap(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from backend.core.llm_manager import LLMManager

    monkeypatch.setattr("time.sleep", lambda _s: None)
    prompt = tmp_path / "outline.txt"
    prompt.write_text("提取大纲", encoding="utf-8")

    manager = LLMManager.__new__(LLMManager)
    manager._reload_if_settings_changed = lambda: None
    manager._snapshot_call_route = lambda: SimpleNamespace(settings={"model_source": "user"})

    def fake_call(_prompt, input_data=None, **_kw):
        text = (input_data or {}).get("text", "")
        if len(text) >= 1000:
            raise TimeoutError("parent timeout")
        if "第1段" in text:
            err = RuntimeError("service_unavailable")
            err.status_code = 503
            raise err
        return json.dumps([{"title": "右半块存活", "subtopics": ["保底"]}], ensure_ascii=False)

    manager.call = fake_call
    monkeypatch.setattr(step1_outline, "LLMClient", lambda: SimpleNamespace(call_with_retry=manager.call_with_retry))

    extractor = step1_outline.OutlineExtractor(metadata_dir=tmp_path / "meta", prompt_files={"outline": prompt})
    srt = tmp_path / "long.srt"
    srt.write_text(_make_long_srt(16), encoding="utf-8")

    outlines = extractor.extract_outline(srt)
    assert [o["title"] for o in outlines] == ["右半块存活"]


def test_step2_empty_truncated_response_triggers_split(tmp_path):
    from backend.core import llm_usage

    extractor, outlines = _make_step2_fixture(tmp_path, entry_count=16)

    def fake_call(_prompt, input_data=None, **_kw):
        srt_text = (input_data or {}).get("srt_text", "")
        if len(srt_text) >= 1200:
            llm_usage.set_last_finish_reason("length")
            return ""
        llm_usage.set_last_finish_reason("stop")
        if "第1句" in srt_text:
            return json.dumps([
                {"outline": "架构设计", "start_time": "00:00:00,000", "end_time": "00:00:50,000", "content": ["容错"]},
            ], ensure_ascii=False)
        return json.dumps([
            {"outline": "落地实践", "start_time": "00:01:30,000", "end_time": "00:02:30,000", "content": ["高并发"]},
        ], ensure_ascii=False)

    extractor.llm_client.call_with_retry = fake_call
    result = extractor.extract_timeline(outlines)
    assert [item["outline"] for item in result] == ["架构设计", "落地实践"]
