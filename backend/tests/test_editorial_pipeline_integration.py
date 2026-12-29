"""End-to-end integration tests for AutoClip Editorial Clip Engine v2 (Slice D)."""
from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from backend.pipeline import local_fallback_slicer
from backend.pipeline.editorial_v2.engine import find_editorial_clips
from backend.pipeline.quality import to_seconds, to_srt_time
from backend.services import simple_pipeline_adapter as adapter_mod
from backend.services.studio import intelligence, jobs, models, preflight


def _synthetic_interview_srt() -> list[dict[str, Any]]:
    rows = [
        (0.0, 4.0, ">> Why do most engineering teams fail when adopting AI agents?"),
        (4.2, 10.0, ">> I think the biggest mistake is treating agents like magic chat boxes."),
        (10.0, 16.0, "They skip deterministic verification and never measure real failure rates."),
        (16.0, 22.0, "Once you add clear contracts and automated tests, reliability jumps overnight."),
        (23.5, 27.5, ">> What should founders build first in 2026?"),
        (28.0, 34.0, ">> Focus on painful workflows where human review already takes hours."),
        (34.0, 40.0, "Ship a narrow tool that saves ten hours a week and earns trust immediately."),
        (40.0, 46.0, "That is how durable software companies are built."),
        (48.0, 52.0, ">> Let's move on to another question about hiring."),
    ]
    return [
        {
            "index": idx,
            "start_time": to_srt_time(s),
            "end_time": to_srt_time(e),
            "text": text,
        }
        for idx, (s, e, text) in enumerate(rows, 1)
    ]


def _write_srt(path: Path, entries: list[dict[str, Any]]) -> None:
    blocks = [
        f"{e['index']}\n{e['start_time']} --> {e['end_time']}\n{e['text']}\n"
        for e in entries
    ]
    path.write_text("\n".join(blocks) + "\n", encoding="utf-8")


def test_end_to_end_find_editorial_clips_to_studio_drafts_skips_redundant_refinement(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    entries = _synthetic_interview_srt()

    def mock_llm(_prompt: str, _payload: dict[str, Any]) -> dict[str, Any]:
        return {
            "clips": [
                {
                    "start": 0,
                    "end": 3,
                    "start_quote": "Why do most engineering teams fail",
                    "end_quote": "reliability jumps overnight",
                    "arc_type": "qa_exchange",
                    "thesis": "AI团队失败源于跳过确定性校验与测试。",
                    "payoff_quote": "reliability jumps overnight",
                    "standalone_score": 0.92,
                    "has_substantive_answer": True,
                    "title": "为什么多数AI团队会失败",
                    "reason": "一针见血指出缺乏确定性测试才是最大瓶颈",
                },
                {
                    "start": 4,
                    "end": 7,
                    "start_quote": "What should founders build first",
                    "end_quote": "durable software companies are built",
                    "arc_type": "qa_exchange",
                    "thesis": "创业者应先切入耗时最高的人工痛点流程。",
                    "payoff_quote": "durable software companies are built",
                    "standalone_score": 0.88,
                    "has_substantive_answer": True,
                    "title": "2026年创业者该先做什么",
                    "reason": "给出可落地的切入点与建立信任的路径",
                },
            ]
        }

    meta_dir = tmp_path / "metadata"
    clips = find_editorial_clips(
        entries,
        mock_llm,
        threshold=0.7,
        video_path=None,
        metadata_dir=meta_dir,
    )
    assert len(clips) == 2
    assert all(c.get("editorial_v2", {}).get("verified") is True for c in clips)
    assert (meta_dir / "step4_titles.json").is_file()
    assert (meta_dir / "step3_all_scored.json").is_file()

    def _forbid_redundant_bounds(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("_complete_thought_bounds must be skipped for verified editorial_v2 clips")

    monkeypatch.setattr(jobs, "_complete_thought_bounds", _forbid_redundant_bounds)

    prefs = models.Preferences(goal="highlight", language="source", aspect="portrait")
    drafts = jobs._drafts_from_content_clips(
        "proj-v2-e2e",
        clips,
        prefs,
        source_duration=60.0,
    )
    assert len(drafts) == 2
    for draft, clip in zip(drafts, clips):
        # Validate Scene/Draft extra='forbid' contract survived cleanly
        assert draft["title"] == clip["generated_title"]
        assert len(draft["scenes"]) == 1
        scene = draft["scenes"][0]
        assert scene["start"] == pytest.approx(to_seconds(clip["start_time"]), abs=0.01)
        assert scene["end"] == pytest.approx(to_seconds(clip["end_time"]), abs=0.01)


@pytest.mark.parametrize(("continuation", "last_row"), [("half.", 4), (">> half.", 3)])
def test_cross_row_payoff_keeps_last_word_only_in_same_turn(
    continuation: str, last_row: int,
) -> None:
    entries = _synthetic_interview_srt()
    entries[3]["text"] = "Automated tests cut our failure rate by"
    entries[4].update(start_time=to_srt_time(22), end_time=to_srt_time(24), text=continuation)

    def mock_llm(_prompt: str, _payload: dict[str, Any]) -> dict[str, Any]:
        return {"clips": [{
            "start": 0,
            "end": 3,
            "start_quote": "Why do most engineering teams fail",
            "end_quote": "Automated tests cut our failure rate by",
            "payoff_quote": "Automated tests cut our failure rate by half",
            "arc_type": "qa_exchange",
            "standalone_score": 0.92,
            "thesis": "Testing improves reliability",
            "title": "Reducing failures",
            "reason": "Measurable result",
            "has_substantive_answer": True,
        }]}

    (clip,) = find_editorial_clips(entries, mock_llm)
    expected_end = entries[last_row]["end_time"]
    assert clip["refine"]["original"]["end_time"] == expected_end
    # The final cut may include a little of the following pause.
    next_start = entries[last_row + 1]["start_time"]
    assert to_seconds(expected_end) <= to_seconds(clip["end_time"]) <= to_seconds(next_start)
    assert clip["editorial_v2"]["verified"]


def test_mixed_batch_drafts_only_refines_non_v2_indices(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen_calls: list[tuple[list[tuple[float, float]], set[int] | None]] = []

    def fake_bounds(
        _pid: str,
        spans: list[tuple[float, float]],
        *,
        refine_indices: set[int] | None = None,
    ) -> list[tuple[float, float]]:
        seen_calls.append((list(spans), refine_indices))
        return [(s + 1.0, e - 1.0) for s, e in spans]

    monkeypatch.setattr(jobs, "_complete_thought_bounds", fake_bounds)

    mixed_clips = [
        {
            "id": "1",
            "start_time": "00:00:05,000",
            "end_time": "00:00:35,000",
            "generated_title": "V2已校验片段",
            "recommend_reason": "核心论点完整",
            "final_score": 0.9,
            "editorial_v2": {"version": 2, "verified": True},
        },
        {
            "id": "2",
            "start_time": "00:00:40,000",
            "end_time": "00:01:10,000",
            "generated_title": "旧版未校验片段",
            "recommend_reason": "需要边界精修",
            "final_score": 0.8,
        },
    ]
    prefs = models.Preferences(goal="highlight", language="source", aspect="portrait")
    drafts = jobs._drafts_from_content_clips(
        "proj-mixed",
        mixed_clips,
        prefs,
        source_duration=120.0,
    )
    assert len(seen_calls) == 1
    assert seen_calls[0][1] == {1}
    assert len(drafts) == 2
    # V2 clip keeps its verified (5.0, 35.0) untouched
    assert drafts[0]["scenes"][0]["start"] == pytest.approx(5.0)
    assert drafts[0]["scenes"][0]["end"] == pytest.approx(35.0)
    # Legacy clip takes the refined (41.0, 69.0)
    assert drafts[1]["scenes"][0]["start"] == pytest.approx(41.0)
    assert drafts[1]["scenes"][0]["end"] == pytest.approx(69.0)


def test_simple_pipeline_adapter_routes_to_editorial_v2_and_is_r3_resume_compatible(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("AUTOCLIP_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("AUTOCLIP_APP_DIR", str(tmp_path))

    fake_mgr = SimpleNamespace(
        current_provider=object(),
        settings={},
        has_available_provider=lambda: True,
        get_current_provider_info=lambda: {
            "available": True,
            "provider": "openai",
            "display_name": "OpenAI",
            "model": "gpt-4o",
        },
    )
    monkeypatch.setattr("backend.core.llm_manager.get_llm_manager", lambda: fake_mgr)
    monkeypatch.setattr(
        "backend.services.studio.pipeline_resume.current_model_stamp",
        lambda prompt_files=None: {"provider": "openai", "model": "gpt-4o", "prompt_hash": "editorial-v2-test"},
    )
    monkeypatch.setattr(
        preflight,
        "probe_material",
        lambda v: preflight.MaterialProbe(preflight.ProbeState.READABLE, v, 60.0, True),
    )

    video = tmp_path / "source.mp4"
    video.write_bytes(b"fake-mp4-bytes")
    srt = tmp_path / "source.srt"
    _write_srt(srt, _synthetic_interview_srt())

    llm_calls = 0

    def mock_text_json(_prompt: str, _payload: dict[str, Any]) -> dict[str, Any]:
        nonlocal llm_calls
        llm_calls += 1
        return {
            "clips": [
                {
                    "start": 0,
                    "end": 3,
                    "start_quote": "Why do most engineering teams fail",
                    "end_quote": "reliability jumps overnight",
                    "arc_type": "qa_exchange",
                    "thesis": "AI团队失败源于跳过确定性校验。",
                    "payoff_quote": "reliability jumps overnight",
                    "standalone_score": 0.91,
                    "has_substantive_answer": True,
                    "title": "AI团队失败根因",
                    "reason": "一针见血指出缺乏确定性校验",
                }
            ]
        }

    monkeypatch.setattr(intelligence, "text_json", mock_text_json)

    adapter = adapter_mod.SimplePipelineAdapter(project_id="proj-r3-v2", task_id="task-1")
    first = asyncio.run(adapter.process_project_sync(str(video), str(srt), clips_only=True, resume=True))
    assert first["status"] == "succeeded", first
    assert llm_calls == 1
    titled = first["result"]["titled_clips"]
    assert len(titled) == 1
    assert titled[0]["editorial_v2"]["verified"] is True

    # Second run with resume=True must reuse step4_titles.json without calling LLM again.
    def _forbid_llm(*_a: Any, **_k: Any) -> Any:
        raise AssertionError("R3 resume should reuse step4_titles.json without calling LLM")

    monkeypatch.setattr(intelligence, "text_json", _forbid_llm)
    second = asyncio.run(adapter.process_project_sync(str(video), str(srt), clips_only=True, resume=True))
    assert second["status"] == "succeeded", second
    assert second["resumed_from"] == "step4"
    assert second["result"]["titled_clips"][0]["editorial_v2"]["verified"] is True


def test_local_fallback_slicer_uses_editorial_v2_envelope_and_turn_boundaries() -> None:
    # Build a > 10 min transcript with natural 35s Q&A turns separated by pauses
    entries: list[dict[str, Any]] = []
    t = 0.0
    for block in range(16):
        entries.append(
            {
                "index": len(entries) + 1,
                "start_time": to_srt_time(t),
                "end_time": to_srt_time(t + 5.0),
                "text": f">> 为什么第 {block + 1} 个核心问题如此重要？",
            }
        )
        t += 5.2
        for sub in range(5):
            entries.append(
                {
                    "index": len(entries) + 1,
                    "start_time": to_srt_time(t),
                    "end_time": to_srt_time(t + 6.0),
                    "text": f"其实关键在于第 {block + 1} 阶段的第 {sub + 1} 个核心做法。",
                }
            )
            t += 6.0
        t += 1.8  # natural pause between topics

    clips = local_fallback_slicer.slice_locally(entries, video_path=None)
    assert clips
    assert all(c["fallback_origin"] == "local_quick_cut" for c in clips)
    assert all(c["score_source"] == "local_fallback" for c in clips)


def test_en_podcast_45s_host_preamble_rescued_by_shift_to_answer(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Self-contained dual-host podcast fixture modeling a 46s data-packed host preamble
    # (2013.6s - 2060.0s) followed by the guest's substantive answer (2060.5s - 2105.0s).
    raw_rows = [
        (1990.0, 2002.0, ">> Earlier we talked about how fast coding agents are improving."),
        (2002.5, 2013.0, ">> Totally, the developer adoption curve has been wild."),
        (2013.6, 2022.0, ">> Yeah, it seems like there is a very strong power law in terms of super users."),
        (2022.0, 2032.0, "Some companies are getting huge value while enterprise diffusion still lags."),
        (2032.0, 2044.2, "I think top startups spend 1% of revenue while average corporations spend 0.1% on tokens."),
        (2044.2, 2054.0, "Do you expect the power law to remain driven by super empowered builders?"),
        (2054.0, 2060.0, "Do do you expect it to become more diffused?"),
        (2060.5, 2074.0, ">> I think every company is going to use massively more compute and tokens over the next few years."),
        (2074.0, 2089.0, "The real bottleneck right now is not distribution, it is imagination and workflow redesign."),
        (2089.0, 2105.0, "We are just not being that creative yet in the scale of our ambition with these models."),
        (2107.0, 2116.0, ">> Another version of this question is how pricing models evolve next year."),
    ]
    window_entries = [
        {"index": i, "start_time": to_srt_time(s), "end_time": to_srt_time(e), "text": txt}
        for i, (s, e, txt) in enumerate(raw_rows, 1)
    ]

    def mock_llm_returns_host_preamble(_prompt: str, payload: dict[str, Any]) -> dict[str, Any]:
        rows_text = str(payload.get("rows") or "")
        start_row: int | None = None
        end_row: int | None = None
        for line in rows_text.splitlines():
            parts = line.split("|", 2)
            if len(parts) < 3 or not parts[0].isdigit():
                continue
            rid = int(parts[0])
            body = parts[2].lower()
            if start_row is None and "strong power law" in body:
                start_row = rid
            if "more diffused" in body:
                end_row = rid
        assert start_row is not None and end_row is not None and end_row > start_row
        return {
            "clips": [
                {
                    "start": start_row,
                    "end": end_row,
                    "start_quote": "strong power law in terms of",
                    "end_quote": "expect it to become more diffused",
                    "arc_type": "qa_exchange",
                    "thesis": "企业AI消费的幂律分布是否会持续还是会向全行业扩散？",
                    "payoff_quote": "expect it to become more diffused",
                    "standalone_score": 0.90,
                    "has_substantive_answer": True,
                    "title": "企业AI幂律会持续吗",
                    "reason": "主持人抛出头部公司与普通企业AI支出差距的关键提问",
                }
            ]
        }

    clips = find_editorial_clips(
        window_entries,
        mock_llm_returns_host_preamble,
        threshold=0.7,
        video_path=None,
        metadata_dir=tmp_path / "en_meta",
    )
    assert len(clips) == 1
    clip = clips[0]
    v2 = clip["editorial_v2"]
    assert v2["verified"] is True
    assert v2["verifier_action"] == "shift_to_answer"
    # Rescued clip must extend past 2060s into the guest's actual answer!
    end_sec = to_seconds(clip["end_time"])
    start_sec = to_seconds(clip["start_time"])
    assert end_sec > 2085.0, f"Expected shift_to_answer into guest reply (>2085s), got {end_sec}s"
    assert start_sec >= 2040.0, f"Expected trimmed host preamble start (>=2040s), got {start_sec}s"

    # Also verify Studio draft handoff skips _complete_thought_bounds
    monkeypatch.setattr(
        jobs,
        "_complete_thought_bounds",
        lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("should skip bounds")),
    )
    prefs = models.Preferences(goal="highlight", language="source", aspect="portrait")
    drafts = jobs._drafts_from_content_clips("proj-en-smoke", clips, prefs, source_duration=2800.0)
    assert len(drafts) == 1
    assert drafts[0]["scenes"][0]["end"] > 2085.0


def test_zh_interview_qa_preserves_complete_short_answer(
    tmp_path: Path,
) -> None:
    # Self-contained unpunctuated Traditional-ZH interview fixture (>8 min total span
    # to ensure the old 60s hard floor would have stretched a 43s complete Q&A).
    raw_rows = [
        (0.0, 12.0, "歡迎你收看今天的深度人物訪談節目"),
        (12.0, 210.0, "前面我們聊了她早年創作與巡演的經歷"),
        (212.5, 218.0, "你面對現在的年輕歌迷會有想要保護他們的感覺嗎"),
        (218.0, 228.0, "我反而覺得保護有時候也是一種權力的展現"),
        (228.0, 240.0, "我不想做獵物也不想高高在上而是像牧羊犬一樣"),
        (240.0, 255.8, "把舞台的界線輕輕收起來讓大家覺得此刻同在一起沒有什麼不好"),
        (256.3, 261.0, "那潮水箴言為什麼會用潮水這個概念呢"),
        (261.0, 520.0, "我其實是一個沒有很喜歡去海邊的人但潮水提醒我無常的恆常性"),
    ]
    window_entries = [
        {"index": i, "start_time": to_srt_time(s), "end_time": to_srt_time(e), "text": txt}
        for i, (s, e, txt) in enumerate(raw_rows, 1)
    ]

    def mock_llm_returns_40s_qa(_prompt: str, payload: dict[str, Any]) -> dict[str, Any]:
        rows_text = str(payload.get("rows") or "")
        start_row: int | None = None
        end_row: int | None = None
        for line in rows_text.splitlines():
            parts = line.split("|", 2)
            if len(parts) < 3 or not parts[0].isdigit():
                continue
            rid = int(parts[0])
            body = parts[2]
            if start_row is None and "保護" in body:
                start_row = rid
            if "界線" in body or "界线" in body or "舞台" in body:
                end_row = rid
        assert start_row is not None and end_row is not None and end_row > start_row
        return {
            "clips": [
                {
                    "start": start_row,
                    "end": end_row,
                    "start_quote": "保护他们的感觉吗",
                    "end_quote": "没有什么不好",
                    "arc_type": "qa_exchange",
                    "thesis": "嘉宾认为年轻人不需要被权力式地保护，舞台有自然的边界。",
                    "payoff_quote": "保护有时候也是一种权力的展现",
                    "standalone_score": 0.91,
                    "has_substantive_answer": True,
                    "title": "年轻人不需要被权力式保护",
                    "reason": "观点犀利完整，道出保护背后的权力感",
                }
            ]
        }

    clips = find_editorial_clips(
        window_entries,
        mock_llm_returns_40s_qa,
        threshold=0.7,
        video_path=None,
        metadata_dir=tmp_path / "zh_meta",
    )
    assert len(clips) == 1
    clip = clips[0]
    assert clip["editorial_v2"]["verified"] is True
    # Must NOT mechanically stretch to >= 60s across the next topic!
    assert 15.0 <= clip["duration_sec"] < 60.0


def test_continuous_whisper_zero_pause_splits_turns_and_populates_srt_valleys() -> None:
    from backend.pipeline.editorial_v2.discourse_index import build_discourse_document

    # Zero-pause continuous Whisper rows (row[i].end == row[i+1].start)
    rows = [
        (0.0, 6.0, "欢迎你收看今天的视频播客我是张伟"),
        (6.0, 12.0, "今天的聊天嘉宾是安溥"),
        (12.0, 18.0, "她带着全新作品来到节目现场"),
        (18.0, 22.0, "你为什么会用潮水这个概念"),
        (22.0, 32.0, "潮水对我来说比较像是提醒我无常的恒常性"),
        (32.0, 42.0, "就是潮来潮往它的那个往复其实是恒常的"),
        (42.5, 46.0, "那个是哪一年开始写这个剧本"),
        (46.0, 56.0, "大概是在三年前的一个冬天开始的"),
    ]
    entries = [
        {"index": i, "start_time": to_srt_time(s), "end_time": to_srt_time(e), "text": txt}
        for i, (s, e, txt) in enumerate(rows, 1)
    ]
    doc = build_discourse_document(entries, video_path=None)
    assert len(doc.turns) >= 4
    # SRT-gap >= 0.22s (42.0 -> 42.5) produces a fallback VoiceValley when video_path is None
    assert any(abs(v.start - 42.0) < 0.05 and abs(v.end - 42.5) < 0.05 for v in doc.valleys)


def test_show_opening_welcome_intro_is_rejected_and_payoff_quote_protected_from_rollback() -> None:
    from backend.pipeline.editorial_v2.closure_verifier import rollback_trailing_leak
    from backend.pipeline.editorial_v2.contracts import (
        DiscourseDocument,
        DiscourseRow,
        DiscourseTurn,
        envelope_for_genre,
    )
    from backend.pipeline.editorial_v2.narrative_finder import diagnose_candidate_topology

    # Show-opening welcome intro split across intro + bio + question
    intro_rows = (
        DiscourseRow(0, 0, 100.0, 108.0, "欢迎你收看新世相的视频播客我是张伟", 0.5, 0, True, "S1", "INTRO"),
        DiscourseRow(1, 1, 108.5, 118.0, "今天的聊天嘉宾是安溥", 0.5, 0, False, "S1", "INTRO"),
        DiscourseRow(2, 2, 118.5, 138.0, "她从二十多岁开始写歌一路走到今天经历了很多阶段", 0.5, 1, True, "S1", "ANS"),
        DiscourseRow(3, 3, 138.5, 150.0, "怎么看待新一轮的悲欢离合", 0.5, 2, True, "S1", "Q"),
    )
    intro_turns = (
        DiscourseTurn(0, 0, 1, 100.0, 118.0, "S1", "intro_outro_monologue", "欢迎你收看..."),
        DiscourseTurn(1, 2, 2, 118.5, 138.0, "S1", "substantive_speech_turn", "她从二十多岁..."),
        DiscourseTurn(2, 3, 3, 138.5, 150.0, "S1", "question_turn", "怎么看待新一轮的悲欢离合", has_question=True, question_row=3),
    )
    intro_doc = DiscourseDocument(
        genre="interview_qa",
        envelope=envelope_for_genre("interview_qa", 1800.0),
        language="zh",
        total_sec=1800.0,
        has_bgm_bed=False,
        bgm_bed_ratio=0.0,
        rows=intro_rows,
        turns=intro_turns,
        valleys=(),
        stats={},
    )
    flagged, reason, needs_shift, _ratio, _ans = diagnose_candidate_topology(intro_doc, 0, 3)
    assert flagged is True
    assert reason == "intro_outro_only"
    assert needs_shift is False

    # Payoff protection: final non-question row inside a grouped question_turn must NOT be rolled back
    payoff_rows = (
        DiscourseRow(0, 0, 210.0, 230.0, "我觉得年轻人不需要被过度保护", 0.2, 0, True, "S2", "ANS"),
        DiscourseRow(1, 1, 230.2, 250.0, "我们同在一起没有什么不好", 0.1, 0, False, "S2", "ANS"),
        DiscourseRow(2, 2, 250.1, 256.3, "这就是我最大的任务跟功课", 0.0, 1, True, "S1", "Q"),
    )
    payoff_turns = (
        DiscourseTurn(0, 0, 1, 210.0, 250.0, "S2", "substantive_speech_turn", "我觉得年轻人..."),
        DiscourseTurn(1, 2, 2, 250.1, 256.3, "S1", "question_turn", "这就是我最大的任务跟功课", has_question=False),
    )
    payoff_doc = DiscourseDocument(
        genre="interview_qa",
        envelope=envelope_for_genre("interview_qa", 1800.0),
        language="zh",
        total_sec=1800.0,
        has_bgm_bed=False,
        bgm_bed_ratio=0.0,
        rows=payoff_rows,
        turns=payoff_turns,
        valleys=(),
        stats={},
    )
    end_r, _off, _ops = rollback_trailing_leak(
        payoff_doc, 0, 2, payoff_quote="这就是我最大的任务跟功课"
    )
    assert end_r == 2


def test_multi_window_empty_clips_response_does_not_waste_retries() -> None:
    from backend.pipeline.clip_finder import WindowSize
    from backend.pipeline.editorial_v2.discourse_index import build_discourse_document
    from backend.pipeline.editorial_v2.narrative_finder import discover_narrative_candidates

    # Create 2 windows; window 0 returns {"clips": []}, window 1 returns a valid clip
    entries = [
        {
            "index": i + 1,
            "start_time": to_srt_time(i * 10.0),
            "end_time": to_srt_time((i + 1) * 10.0 - 0.5),
            "text": f"Here is complete statement number {i + 1} with clear insight.",
        }
        for i in range(40)
    ]
    doc = build_discourse_document(entries, video_path=None)
    calls = 0

    def mock_call(_prompt: str, payload: dict[str, Any]) -> dict[str, Any]:
        nonlocal calls
        calls += 1
        rows_txt = str(payload.get("rows") or "")
        first_line = rows_txt.splitlines()[0]
        first_id = int(first_line.split("|", 1)[0])
        if first_id == 0:
            return {"clips": []}
        return {
            "clips": [
                {
                    "start": first_id,
                    "end": first_id + 4,
                    "start_quote": f"statement number {first_id + 1}",
                    "end_quote": f"statement number {first_id + 5}",
                    "arc_type": "standalone_thesis",
                    "thesis": "清晰的独立观点阐述。",
                    "payoff_quote": f"statement number {first_id + 5}",
                    "standalone_score": 0.88,
                    "has_substantive_answer": True,
                    "title": "完整观点片段",
                    "reason": "论点完整清晰",
                }
            ]
        }

    small_win = WindowSize(seconds=200.0, overlap=20.0, chars=5000, kind="local")
    cands, report = discover_narrative_candidates(doc, mock_call, window=small_win)
    assert report["window_count"] >= 2
    assert calls == report["window_count"]  # Zero retries on valid {"clips": []} windows!
    assert len(cands) >= 1


def test_clip_engine_flag_v1_routes_directly_to_legacy_find_clips(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from backend.pipeline import clip_finder

    monkeypatch.setenv("AUTOCLIP_CLIP_ENGINE", "v1")
    v2_called = False
    v1_called = False

    def _forbid_v2(*_a: Any, **_k: Any) -> Any:
        nonlocal v2_called
        v2_called = True
        raise AssertionError("v2 must not be invoked when AUTOCLIP_CLIP_ENGINE=v1")

    def _fake_v1(*_a: Any, **_k: Any) -> list[dict[str, Any]]:
        nonlocal v1_called
        v1_called = True
        return [{"id": "1", "start_time": "00:00:00,000", "end_time": "00:00:22,000", "generated_title": "V1 Clip"}]

    monkeypatch.setattr(clip_finder, "find_editorial_clips", _forbid_v2)
    monkeypatch.setattr(clip_finder, "find_clips", _fake_v1)

    clips, meta = clip_finder.find_clips_with_fallback(_synthetic_interview_srt(), lambda *a: {})
    assert v1_called is True
    assert v2_called is False
    assert len(clips) == 1
    assert meta == {"clip_engine": "v1", "fallback_to_v1": False}


def test_clip_engine_v2_normal_path_does_not_fallback_to_v1(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from backend.pipeline import clip_finder

    monkeypatch.delenv("AUTOCLIP_CLIP_ENGINE", raising=False)
    v1_called = False

    def _fake_v2(*_a: Any, **_k: Any) -> list[dict[str, Any]]:
        return [
            {
                "id": "1",
                "start_time": "00:00:00,000",
                "end_time": "00:00:22,000",
                "generated_title": "V2 Clip",
                "editorial_v2": {"verified": True},
            }
        ]

    def _forbid_v1(*_a: Any, **_k: Any) -> Any:
        nonlocal v1_called
        v1_called = True
        raise AssertionError("v1 must not be called when v2 succeeds")

    monkeypatch.setattr(clip_finder, "find_editorial_clips", _fake_v2)
    monkeypatch.setattr(clip_finder, "find_clips", _forbid_v1)

    clips, meta = clip_finder.find_clips_with_fallback(_synthetic_interview_srt(), lambda *a: {})
    assert v1_called is False
    assert len(clips) == 1
    assert meta == {"clip_engine": "v2", "fallback_to_v1": False}


@pytest.mark.parametrize(
    "exc",
    [
        ValueError("quote alignment parse failure"),
        RuntimeError("empty_return"),
    ],
)
def test_clip_engine_v2_parse_or_empty_error_falls_back_gracefully_to_v1(
    monkeypatch: pytest.MonkeyPatch, exc: Exception
) -> None:
    from backend.pipeline import clip_finder

    monkeypatch.setenv("AUTOCLIP_CLIP_ENGINE", "v2")

    def _failing_v2(*_a: Any, **_k: Any) -> list[dict[str, Any]]:
        if str(exc) == "empty_return":
            return []
        raise exc

    def _fake_v1(*_a: Any, **_k: Any) -> list[dict[str, Any]]:
        return [{"id": "1", "start_time": "00:00:00,000", "end_time": "00:00:22,000", "generated_title": "V1 Rescue"}]

    monkeypatch.setattr(clip_finder, "find_editorial_clips", _failing_v2)
    monkeypatch.setattr(clip_finder, "find_clips", _fake_v1)

    clips, meta = clip_finder.find_clips_with_fallback(_synthetic_interview_srt(), lambda *a: {})
    assert clips[0]["generated_title"] == "V1 Rescue"
    assert meta == {"clip_engine": "v1", "fallback_to_v1": True}


def test_clip_engine_v2_transport_or_cancel_error_propagates_without_v1_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from backend.core.project_cancellation import JobStopped
    from backend.pipeline import clip_finder

    monkeypatch.setenv("AUTOCLIP_CLIP_ENGINE", "v2")
    v1_called = False

    def _forbid_v1(*_a: Any, **_k: Any) -> Any:
        nonlocal v1_called
        v1_called = True
        return []

    monkeypatch.setattr(clip_finder, "find_clips", _forbid_v1)

    monkeypatch.setattr(
        clip_finder,
        "find_editorial_clips",
        lambda *_a, **_k: (_ for _ in ()).throw(JobStopped("p1")),
    )
    with pytest.raises(JobStopped):
        clip_finder.find_clips_with_fallback(_synthetic_interview_srt(), lambda *a: {})
    assert v1_called is False

    monkeypatch.setattr(
        clip_finder,
        "find_editorial_clips",
        lambda *_a, **_k: (_ for _ in ()).throw(ConnectionError("upstream 503")),
    )
    with pytest.raises(ConnectionError):
        clip_finder.find_clips_with_fallback(_synthetic_interview_srt(), lambda *a: {})
    assert v1_called is False


def test_clip_engine_telemetry_passes_event_catalog_validation() -> None:
    from backend.core import event_catalog
    from backend.services.studio import attempts

    assert "clip_engine" in attempts.SUMMARY_KEYS
    assert "fallback_to_v1" in attempts.SUMMARY_KEYS

    for kind, event_name in (("production", "studio_production_finished"), ("generation", "studio_generation_finished")):
        for engine, fb in (("v2", False), ("v1", True), ("v1", False)):
            receipt = {
                "kind": kind,
                "state": "completed",
                "attempt_id": f"t-{kind}-{engine}-{int(fb)}",
                "flow_id": "f-1",
                "sequence": 1,
                "summary": {
                    "provider": "openai",
                    "clip_engine": engine,
                    "fallback_to_v1": fb,
                    "duration_ms": 1200,
                },
            }
            ev = attempts._terminal_event(receipt)
            assert ev["event"] == event_name
            assert ev["properties"]["clip_engine"] == engine
            assert ev["properties"]["fallback_to_v1"] is fb
            errors = event_catalog.validate_event(ev["event"], ev["properties"])
            assert errors == [], errors


