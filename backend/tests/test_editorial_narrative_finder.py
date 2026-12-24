"""Unit tests for Editorial Clip Engine v2 Layer 2 (prompts, quote_aligner, narrative_finder)."""
from __future__ import annotations

import dataclasses

import pytest

from backend.pipeline.clip_finder import ClipFinderError, WindowSize
from backend.pipeline.editorial_v2.contracts import (
    DiscourseDocument,
    DiscourseRow,
    DiscourseTurn,
    GenreKind,
    NarrativeCandidate,
    TurnRole,
    envelope_for_genre,
    turn_role_to_tag,
)
from backend.pipeline.editorial_v2.narrative_finder import (
    dedupe_aligned_candidates,
    discover_narrative_candidates,
    is_host_preamble_or_intro_only,
    turn_aware_windows,
)
from backend.pipeline.editorial_v2.prompts import (
    CLOSURE_VERIFY_PROMPT,
    build_compact_discovery_prompt,
    build_discovery_prompt,
)
from backend.pipeline.editorial_v2.quote_aligner import align_candidate, align_quote_to_row


def _make_doc(
    specs: list[tuple[float, float, str, int, str, TurnRole, float]],
    *,
    genre: GenreKind = "interview_qa",
    language: str = "zh",
    total_sec: float | None = None,
) -> DiscourseDocument:
    """Build a synthetic ``DiscourseDocument`` from row tuples.

    Each tuple is ``(start, end, text, turn_id, speaker_tag, turn_role, pause_after_sec)``.
    """
    rows: list[DiscourseRow] = []
    turn_buckets: dict[int, list[int]] = {}
    turn_meta: dict[int, tuple[str, TurnRole]] = {}

    for idx, (s, e, text, tid, spk, role, pause) in enumerate(specs):
        is_start = tid not in turn_buckets
        turn_buckets.setdefault(tid, []).append(idx)
        turn_meta[tid] = (spk, role)
        rows.append(
            DiscourseRow(
                row_id=idx,
                raw_srt_index=idx,
                start=s,
                end=e,
                text=text,
                pause_after_sec=pause,
                turn_id=tid,
                is_turn_start=is_start,
                speaker_tag=spk,
                turn_role=turn_role_to_tag(role),
            )
        )

    turns: list[DiscourseTurn] = []
    for tid in sorted(turn_buckets):
        r_ids = turn_buckets[tid]
        spk, role = turn_meta[tid]
        turns.append(
            DiscourseTurn(
                turn_id=tid,
                start_row=r_ids[0],
                end_row=r_ids[-1],
                start=rows[r_ids[0]].start,
                end=rows[r_ids[-1]].end,
                speaker_tag=spk,
                role=role,
                text=" ".join(rows[r].text for r in r_ids),
                has_question=role in ("question_turn", "preamble_question_turn"),
                question_row=r_ids[-1] if role in ("question_turn", "preamble_question_turn") else None,
            )
        )

    dur = total_sec if total_sec is not None else (rows[-1].end if rows else 0.0)
    env = envelope_for_genre(genre, dur)
    return DiscourseDocument(
        genre=genre,
        envelope=env,
        language=language,
        total_sec=dur,
        has_bgm_bed=False,
        bgm_bed_ratio=0.0,
        rows=tuple(rows),
        turns=tuple(turns),
        valleys=(),
        stats={},
    )


# ---------------------------------------------------------------------------
# 1. Dual-tier isomorphic prompts
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "genre",
    [
        "interview_qa",
        "panel_debate",
        "monologue_insight",
        "irl_stream",
        "documentary_narrative",
    ],
)
def test_prompts_dual_tier_for_all_genres(genre: GenreKind) -> None:
    env = envelope_for_genre(genre, 2400.0)
    full = build_discovery_prompt(genre, env, count_lo=4, count_hi=10)
    compact = build_compact_discovery_prompt(genre, env, count_lo=4, count_hi=10)

    for prompt in (full, compact):
        assert "S1" in prompt and "S2" in prompt
        assert "Q-SETUP" in prompt and "INTRO" in prompt and "pXs" in prompt
        assert str(int(env.soft_min_sec)) in prompt
        assert str(int(env.safety_max_sec)) in prompt
        for field in (
            "start_quote",
            "end_quote",
            "arc_type",
            "thesis",
            "payoff_quote",
            "standalone_score",
            "has_substantive_answer",
        ):
            assert field in prompt

    assert "PREAMBLE" in full
    assert len(compact) < len(full)
    assert "shift_to_answer" in CLOSURE_VERIFY_PROMPT


def test_prompt_includes_platform_rule_when_requested() -> None:
    env = envelope_for_genre("interview_qa", 1800.0)
    with_rule = build_discovery_prompt(
        "interview_qa",
        env,
        count_lo=3,
        count_hi=8,
        platform_min_sec=180.0,
        platform_min_label="YouTube 横屏",
    )
    without_rule = build_discovery_prompt("interview_qa", env, count_lo=3, count_hi=8)
    assert "YouTube 横屏" in with_rule and "180" in with_rule
    assert "平台附加要求" not in without_rule


# ---------------------------------------------------------------------------
# 2. Quote alignment (Traditional->Simplified ZH drift, off-by-1, payoff expansion)
# ---------------------------------------------------------------------------
def test_align_quote_corrects_trad_to_simp_drift_by_3_rows() -> None:
    specs = [
        (0.0, 4.0, "我們今天聊到很多創作上的轉折", 0, "S1", "substantive_speech_turn", 0.1),
        (4.0, 8.0, "其實在那個時期我自己非常焦慮", 0, "S1", "substantive_speech_turn", 0.1),
        (8.0, 12.0, "大家都在等一張更商業的專輯", 0, "S1", "substantive_speech_turn", 0.1),
        (12.0, 16.0, "這就是我們為什麼開始寫這個劇本", 0, "S1", "substantive_speech_turn", 0.1),
        (16.0, 20.0, "因為我想把真實的脆弱留給舞台", 0, "S1", "substantive_speech_turn", 0.1),
        (20.0, 24.0, "哪怕台下只有一個人聽懂也值得", 0, "S1", "substantive_speech_turn", 0.1),
        (24.0, 28.0, "因為下一刻也要來了所以不再回頭", 0, "S1", "substantive_speech_turn", 1.2),
        (29.2, 33.0, "那個是哪一年開始寫這個劇本的", 1, "S2", "question_turn", 0.2),
    ]
    doc = _make_doc(specs, genre="interview_qa", language="zh", total_sec=600.0)

    # LLM drifted start by -3 rows (reported 0 instead of 3) and output Simplified Chinese!
    aligned_start, conf_s, matched_s = align_quote_to_row(
        doc,
        target_row=0,
        quote="这就是我们为什么开始写这个剧本",
        search_radius=8,
        is_end=False,
    )
    assert matched_s is True
    assert conf_s == 1.0
    assert aligned_start == 3

    # LLM drifted end by +1 row (reported 7, leaking next question, instead of 6)
    aligned_end, conf_e, matched_e = align_quote_to_row(
        doc,
        target_row=7,
        quote="因为下一刻也要来了所以不再回头",
        search_radius=8,
        is_end=True,
    )
    assert matched_e is True
    assert conf_e >= 0.90
    assert aligned_end == 6


def test_align_candidate_expands_for_payoff_within_same_turn_only() -> None:
    specs = [
        (0.0, 6.0, "Do you expect the power law to remain?", 0, "S1", "question_turn", 0.5),
        (6.5, 14.0, "I expect usage to increase dramatically for everybody.", 1, "S2", "substantive_speech_turn", 0.1),
        (14.0, 22.0, "Most companies are still thinking way too small about agents.", 1, "S2", "substantive_speech_turn", 0.1),
        (22.0, 30.0, "We are not being that creative in the scale of our ambition.", 1, "S2", "substantive_speech_turn", 1.1),
        (31.1, 37.0, "Another version of this question is about regulation.", 2, "S1", "question_turn", 0.3),
    ]
    doc = _make_doc(specs, genre="panel_debate", language="en", total_sec=600.0)

    # Payoff sits 1 row after LLM's end_row (row 3 vs row 2), inside the same turn (turn 1)
    cand = NarrativeCandidate(
        start_row=0,
        end_row=2,
        start_quote="Do you expect the power law to remain",
        end_quote="thinking way too small about agents",
        arc_type="qa_exchange",
        thesis="AI应用瓶颈是人类想象力",
        payoff_quote="not being that creative in the scale of our ambition",
        standalone_score=0.9,
        title="AI应用瓶颈是什么？",
    )
    aligned = align_candidate(doc, cand)
    assert aligned.aligned_start_row == 0
    assert aligned.aligned_end_row == 3
    assert aligned.payoff_covered is True
    assert "payoff_expanded_end" in aligned.alignment_ops

    # If payoff is in a DIFFERENT turn (turn 2), align_candidate must NOT cross turn boundary
    cand_cross_turn = NarrativeCandidate(
        start_row=0,
        end_row=3,
        start_quote="Do you expect the power law to remain",
        end_quote="scale of our ambition",
        arc_type="qa_exchange",
        thesis="AI应用瓶颈",
        payoff_quote="question is about regulation",
        standalone_score=0.85,
        title="AI应用瓶颈",
    )
    aligned_cross = align_candidate(doc, cand_cross_turn)
    assert aligned_cross.aligned_end_row == 3
    assert aligned_cross.payoff_covered is False


@pytest.mark.parametrize(
    ("rows", "start", "end", "payoff", "expected_span", "expected_ops"),
    [
        # The first row alone clears the fuzzy threshold but omits the result.
        (["In six months we cut waste by", "half."], 0, 0,
         "In six months we cut waste by half", (0, 1), ("payoff_expanded_end",)),
        (["只有", "努力之后才能获得成功。"], 1, 1,
         "只有努力之后才能获得成功", (0, 1), ("payoff_expanded_start",)),
        # A separate repetition is not a continuation of the fuzzy hit.
        (["In six months we cut waste by", "a third.", "In six months we cut waste by half."], 0, 0,
         "In six months we cut waste by half", (0, 0), ()),
        # Keep the existing match when the full payoff is already in the clip.
        (["We cut waste by half. We cut waste by", "half."], 0, 0,
         "We cut waste by half", (0, 0), ()),
        (["We cut waste by a", "very", "large", "margin", "indeed."], 0, 3,
         "We cut waste by a very large margin indeed", (0, 4), ("payoff_expanded_end",)),
        (["The result of that experiment was much better than we ever expected", "at", "the", "very", "start."], 0, 0,
         "The result of that experiment was much better than we ever expected at the very start", (0, 0), ()),
    ],
    ids=["tail", "head", "separate-repeat", "already-covered", "multiple-rows", "outside-budget"],
)
def test_payoff_prefers_exact_continuation_over_partial_match(
    rows: list[str],
    start: int,
    end: int,
    payoff: str,
    expected_span: tuple[int, int],
    expected_ops: tuple[str, ...],
) -> None:
    doc = _make_doc([
        (i * 4.0, (i + 1) * 4.0, text, 0, "S1", "substantive_speech_turn", 0.1)
        for i, text in enumerate(rows)
    ])
    cand = NarrativeCandidate(
        start_row=start, end_row=end, start_quote=rows[start], end_quote=rows[end],
        payoff_quote=payoff,
    )
    aligned = align_candidate(doc, cand)
    assert (aligned.aligned_start_row, aligned.aligned_end_row) == expected_span
    assert aligned.alignment_ops == expected_ops
    assert aligned.payoff_covered
    if expected_span[1] > end:
        assert aligned.end_char_offset is None
    if expected_span[0] < start:
        assert aligned.start_char_offset == 0


# ---------------------------------------------------------------------------
# 3. Turn-aware windowing
# ---------------------------------------------------------------------------
def test_turn_aware_windows_snaps_to_turn_and_pause_boundaries() -> None:
    specs: list[tuple[float, float, str, int, str, TurnRole, float]] = []
    # Turn 0: rows 0..4 (0..50s), Turn 1: rows 5..9 (50..100s), Turn 2: rows 10..14 (100..150s)
    for t_idx in range(3):
        for j in range(5):
            idx = t_idx * 5 + j
            s = idx * 10.0
            e = s + 9.5
            pause = 1.0 if j == 4 else 0.1
            specs.append((s, e, f"turn {t_idx} sentence {j} with enough words", t_idx, f"S{(t_idx % 2) + 1}", "substantive_speech_turn", pause))
    doc = _make_doc(specs, genre="interview_qa", language="en", total_sec=150.0)

    # Window of 75s would naively cut at row 7 (mid Turn 1); turn_aware_windows should snap to row 4 (end of Turn 0)!
    win = WindowSize(seconds=75.0, overlap=15.0, chars=50_000, kind="local")
    spans = turn_aware_windows(doc, win)
    assert len(spans) >= 2
    first_lo, first_hi = spans[0]
    assert first_lo == 0
    assert first_hi == 4  # snapped cleanly to Turn 0 end instead of cutting Turn 1 at row 7
    assert doc.rows[first_hi + 1].is_turn_start is True
    assert spans[-1][1] == len(doc.rows) - 1


# ---------------------------------------------------------------------------
# 4. Level-1 Preamble / Intro / Noise Filter
# ---------------------------------------------------------------------------
def test_intro_outro_rejected_and_preamble_flagged_for_answer_shift() -> None:
    specs = [
        # Turn 0: 45s show intro monologue (rows 0..2)
        (0.0, 15.0, "欢迎你收看本期深度访谈节目，我是主持人张伟。", 0, "S1", "intro_outro_monologue", 0.2),
        (15.0, 30.0, "今天的聊天嘉宾是大家非常熟悉的独立音乐人。", 0, "S1", "intro_outro_monologue", 0.2),
        (30.0, 45.0, "在正式开始之前记得点赞关注我们的频道。", 0, "S1", "intro_outro_monologue", 1.2),
        # Turn 1: 40s host preamble ending in question (rows 3..5)
        (46.2, 60.0, "最近行业里大家都在讨论流媒体算法对创作者的冲击。", 1, "S1", "preamble_question_turn", 0.2),
        (60.0, 74.0, "头部百分之一的创作者拿走了绝大部分曝光和分成。", 1, "S1", "preamble_question_turn", 0.2),
        (74.0, 86.2, "你怎么看这种马太效应，创作者应该怎么突围？", 1, "S1", "preamble_question_turn", 0.9),
        # Turn 2: 35s substantive guest answer (rows 6..8)
        (87.1, 100.0, "我觉得算法只是放大器，真正稀缺的是不可替代的表达。", 2, "S2", "substantive_speech_turn", 0.2),
        (100.0, 112.0, "当你把作品当成流量筹码时，你就已经输给算法了。", 2, "S2", "substantive_speech_turn", 0.2),
        (112.0, 122.1, "守住自己的创作节奏才是最长的护城河。", 2, "S2", "substantive_speech_turn", 1.5),
        # Turn 3: trailing question at end of video with NO following answer (rows 9..10)
        (123.6, 136.0, "我们最后还有一个关于明年巡演计划的彩蛋问题。", 3, "S1", "preamble_question_turn", 0.2),
        (136.0, 148.0, "明年你会去哪些城市办专场演出呢？", 3, "S1", "preamble_question_turn", 0.0),
    ]
    doc = _make_doc(specs, genre="interview_qa", language="zh", total_sec=600.0)

    # Pure intro -> flagged as intro_outro_only
    flagged_intro, reason_intro = is_host_preamble_or_intro_only(doc, 0, 2)
    assert flagged_intro is True
    assert reason_intro == "intro_outro_only"

    # Host preamble followed by real substantive answer -> preamble_needs_answer_shift
    flagged_pre, reason_pre = is_host_preamble_or_intro_only(doc, 3, 5)
    assert flagged_pre is True
    assert reason_pre == "preamble_needs_answer_shift"

    # Full Q&A (rows 5..8) -> NOT flagged!
    flagged_qa, reason_qa = is_host_preamble_or_intro_only(doc, 5, 8)
    assert flagged_qa is False
    assert reason_qa == ""

    # End-of-video preamble with no following substantive answer -> preamble_or_question_only
    flagged_end, reason_end = is_host_preamble_or_intro_only(doc, 9, 10)
    assert flagged_end is True
    assert reason_end == "preamble_or_question_only"

    # Run discover_narrative_candidates with mocked LLM returning all 4 spans
    def fake_call(_prompt: str, _payload: dict) -> dict:
        return {
            "clips": [
                {
                    "start": 0,
                    "end": 2,
                    "start_quote": "欢迎你收看本期深度访谈节目",
                    "end_quote": "记得点赞关注我们的频道",
                    "arc_type": "standalone_thesis",
                    "thesis": "开场欢迎",
                    "payoff_quote": "欢迎你收看",
                    "title": "深度访谈开场",
                    "reason": "主持人开场介绍嘉宾",
                    "standalone_score": 0.75,
                    "has_substantive_answer": True,
                },
                {
                    "start": 3,
                    "end": 5,
                    "start_quote": "最近行业里大家都在讨论流媒体算法",
                    "end_quote": "创作者应该怎么突围",
                    "arc_type": "qa_exchange",
                    "thesis": "流媒体马太效应提问",
                    "payoff_quote": "你怎么看这种马太效应",
                    "title": "流媒体马太效应如何突围？",
                    "reason": "犀利数据切入行业痛点",
                    "standalone_score": 0.84,
                    "has_substantive_answer": False,
                },
                {
                    "start": 5,
                    "end": 8,
                    "start_quote": "你怎么看这种马太效应",
                    "end_quote": "守住自己的创作节奏才是最长的护城河",
                    "arc_type": "qa_exchange",
                    "thesis": "创作者对抗算法的护城河是不可替代的表达",
                    "payoff_quote": "守住自己的创作节奏才是最长的护城河",
                    "title": "算法时代创作者如何突围？",
                    "reason": "一针见血点破算法与创作本质",
                    "standalone_score": 0.92,
                    "has_substantive_answer": True,
                },
                {
                    "start": 9,
                    "end": 10,
                    "start_quote": "我们最后还有一个关于明年巡演",
                    "end_quote": "明年你会去哪些城市办专场演出呢",
                    "arc_type": "qa_exchange",
                    "thesis": "明年巡演计划提问",
                    "payoff_quote": "哪些城市办专场演出",
                    "title": "明年巡演去哪些城市？",
                    "reason": "彩蛋提问",
                    "standalone_score": 0.72,
                    "has_substantive_answer": False,
                },
            ]
        }

    candidates, report = discover_narrative_candidates(
        doc,
        fake_call,
        window=WindowSize(3600.0, 240.0, 70_000, "cloud"),
    )

    # Intro (0..2) and unanswered end preamble (9..10) must be rejected;
    # Preamble (3..5) flagged needs_answer_shift=True; Q&A (5..8) kept clean!
    assert report["rejected_preamble_count"] == 2
    assert report["flagged_answer_shift_count"] == 1
    assert len(candidates) == 2

    by_start = {c.aligned_start_row: c for c in candidates}
    assert 0 not in by_start
    assert 9 not in by_start
    assert by_start[3].needs_answer_shift is True
    assert "flagged_needs_answer_shift" in by_start[3].alignment_ops
    assert by_start[5].needs_answer_shift is False
    assert by_start[5].payoff_covered is True


# ---------------------------------------------------------------------------
# 5. Complete 3-5 minute story preservation (No-Hard-Duration-Scissors)
# ---------------------------------------------------------------------------
def test_preserves_complete_4_minute_story_intact() -> None:
    # Build a 240-second (4-minute) complete story across 24 rows (10s each)
    specs = [
        (
            i * 10.0,
            (i + 1) * 10.0 - 0.2,
            f"这是完整深度故事的第{i}段核心讲述内容",
            0,
            "S1",
            "substantive_speech_turn",
            0.2 if i < 23 else 1.5,
        )
        for i in range(24)
    ]
    doc = _make_doc(specs, genre="monologue_insight", language="zh", total_sec=1800.0)

    def fake_call(_prompt: str, _payload: dict) -> dict:
        return {
            "clips": [
                {
                    "start": 0,
                    "end": 23,
                    "start_quote": "这是完整深度故事的第0段",
                    "end_quote": "第23段核心讲述内容",
                    "arc_type": "story_anecdote",
                    "thesis": "一个需要4分钟才能讲透的完整创业复盘故事",
                    "payoff_quote": "第23段核心讲述内容",
                    "title": "四年创业踩坑全复盘",
                    "reason": "起承转合极其完整，绝不能半路截断",
                    "standalone_score": 0.94,
                    "has_substantive_answer": True,
                }
            ]
        }

    candidates, _report = discover_narrative_candidates(
        doc,
        fake_call,
        window=WindowSize(3600.0, 240.0, 70_000, "cloud"),
    )
    assert len(candidates) == 1
    assert candidates[0].aligned_start_row == 0
    assert candidates[0].aligned_end_row == 23
    assert candidates[0].duration >= 239.0


# ---------------------------------------------------------------------------
# 6. Multi-window deduplication & resilience
# ---------------------------------------------------------------------------
def test_multi_window_deduplication_and_partial_failure_resilience() -> None:
    specs: list[tuple[float, float, str, int, str, TurnRole, float]] = []
    for i in range(18):
        tid = i // 3
        s = i * 10.0
        e = s + 9.5
        pause = 1.0 if i % 3 == 2 else 0.1
        specs.append(
            (
                s,
                e,
                f"Turn {tid} sentence {i} substantive insight about building reliable systems.",
                tid,
                f"S{(tid % 2) + 1}",
                "substantive_speech_turn",
                pause,
            )
        )
    doc = _make_doc(specs, genre="interview_qa", language="en", total_sec=180.0)

    # Small window creates >= 2 overlapping windows
    win = WindowSize(seconds=90.0, overlap=35.0, chars=50_000, kind="local")
    spans = turn_aware_windows(doc, win)
    assert len(spans) >= 2

    def fake_call(_prompt: str, payload: dict) -> dict:
        rows_text = payload["rows"]
        # Both windows see rows 6..8 (overlap region); return slightly different scores to test dedupe
        first_line_id = int(rows_text.splitlines()[0].split("|", 1)[0])
        if first_line_id == 0:
            return {
                "clips": [
                    {
                        "start": 0,
                        "end": 2,
                        "start_quote": "Turn 0 sentence 0",
                        "end_quote": "Turn 0 sentence 2",
                        "arc_type": "standalone_thesis",
                        "thesis": "可靠性工程第一原则",
                        "payoff_quote": "Turn 0 sentence 2",
                        "title": "系统可靠性第一原则",
                        "reason": "观点清晰",
                        "standalone_score": 0.85,
                        "has_substantive_answer": True,
                    },
                    {
                        "start": 6,
                        "end": 8,
                        "start_quote": "Turn 2 sentence 6",
                        "end_quote": "Turn 2 sentence 8",
                        "arc_type": "standalone_thesis",
                        "thesis": "重叠区间核心洞察",
                        "payoff_quote": "Turn 2 sentence 8",
                        "title": "重叠高光（低分副本）",
                        "reason": "窗口1命中",
                        "standalone_score": 0.78,
                        "has_substantive_answer": True,
                    },
                ]
            }
        # Second window returns higher-scored duplicate of 6..8 plus unique 12..14
        return {
            "clips": [
                {
                    "start": 6,
                    "end": 8,
                    "start_quote": "Turn 2 sentence 6",
                    "end_quote": "Turn 2 sentence 8",
                    "arc_type": "standalone_thesis",
                    "thesis": "重叠区间核心洞察",
                    "payoff_quote": "Turn 2 sentence 8",
                    "title": "重叠高光（高分胜出）",
                    "reason": "窗口2高分命中",
                    "standalone_score": 0.91,
                    "has_substantive_answer": True,
                },
                {
                    "start": 12,
                    "end": 14,
                    "start_quote": "Turn 4 sentence 12",
                    "end_quote": "Turn 4 sentence 14",
                    "arc_type": "standalone_thesis",
                    "thesis": "结尾核心结论",
                    "payoff_quote": "Turn 4 sentence 14",
                    "title": "系统设计的终极权衡",
                    "reason": "收束有力",
                    "standalone_score": 0.88,
                    "has_substantive_answer": True,
                },
            ]
        }

    candidates, report = discover_narrative_candidates(doc, fake_call, window=win)
    assert report["window_count"] >= 2
    assert len(candidates) == 3
    assert [c.aligned_start_row for c in candidates] == [0, 6, 12]
    # Overlapping 6..8 kept the 0.91 version
    assert candidates[1].candidate.standalone_score == 0.91
    assert candidates[1].candidate.title == "重叠高光（高分胜出）"


def test_discover_survives_single_window_parse_failure_when_other_succeeds() -> None:
    specs = [
        (i * 10.0, i * 10.0 + 9.5, f"Turn {i // 3} line {i} substantive insight.", i // 3, "S1", "substantive_speech_turn", 1.0 if i % 3 == 2 else 0.1)
        for i in range(18)
    ]
    doc = _make_doc(specs, genre="monologue_insight", language="en", total_sec=180.0)
    win = WindowSize(seconds=90.0, overlap=30.0, chars=50_000, kind="local")

    def partial_fail_call(_prompt: str, payload: dict) -> dict:
        first_line_id = int(payload["rows"].splitlines()[0].split("|", 1)[0])
        if first_line_id == 0:
            return {"broken": "no clips"}
        return {
            "clips": [
                {
                    "start": first_line_id,
                    "end": min(first_line_id + 2, len(doc.rows) - 1),
                    "start_quote": f"line {first_line_id}",
                    "end_quote": f"line {min(first_line_id + 2, len(doc.rows) - 1)}",
                    "arc_type": "standalone_thesis",
                    "thesis": "有效窗口观点",
                    "payoff_quote": f"line {min(first_line_id + 2, len(doc.rows) - 1)}",
                    "title": "有效窗口核心观点",
                    "reason": "窗口二成功返回",
                    "standalone_score": 0.86,
                    "has_substantive_answer": True,
                }
            ]
        }

    candidates, report = discover_narrative_candidates(doc, partial_fail_call, window=win)
    assert report["failed_windows"] == 1
    assert len(candidates) >= 1


def test_discover_raises_clip_finder_error_when_all_windows_fail() -> None:
    specs = [
        (0.0, 12.0, "Substantive point one.", 0, "S1", "substantive_speech_turn", 0.2),
        (12.2, 24.0, "Substantive point two.", 0, "S1", "substantive_speech_turn", 1.0),
    ]
    doc = _make_doc(specs, genre="monologue_insight", language="en", total_sec=24.0)

    def bad_call(_prompt: str, _payload: dict) -> dict:
        return {"not_clips": []}

    with pytest.raises(ClipFinderError):
        discover_narrative_candidates(
            doc,
            bad_call,
            window=WindowSize(3600.0, 240.0, 70_000, "cloud"),
        )


def test_dedupe_aligned_candidates_direct() -> None:
    specs = [
        (0.0, 20.0, "Alpha statement.", 0, "S1", "substantive_speech_turn", 0.2),
        (20.2, 40.0, "Beta statement.", 0, "S1", "substantive_speech_turn", 0.2),
    ]
    doc = _make_doc(specs, genre="monologue_insight", language="en", total_sec=40.0)
    a1 = align_candidate(doc, NarrativeCandidate(start_row=0, end_row=1, standalone_score=0.75, title="Low"))
    a2 = align_candidate(doc, NarrativeCandidate(start_row=0, end_row=1, standalone_score=0.92, title="High"))
    deduped = dedupe_aligned_candidates([a1, a2])
    assert len(deduped) == 1
    assert deduped[0].candidate.title == "High"


def test_malformed_narrative_shard_is_a_cache_miss(tmp_path, monkeypatch) -> None:
    from backend.pipeline import shard_cache

    specs = [
        (0.0, 12.0, "A complete answer stays inside this row.", 0, "S1", "substantive_speech_turn", 0.2),
    ]
    doc = _make_doc(specs, genre="monologue_insight", language="en", total_sec=12.0)
    malformed = NarrativeCandidate(start_row=-1, end_row=0, standalone_score=0.9)
    malformed_payload = [dataclasses.asdict(malformed)]

    def fake_load(_metadata_dir, _key, *, validate=None):
        with pytest.raises(ValueError):
            validate(malformed_payload)
        return None

    monkeypatch.setattr(shard_cache, "load", fake_load)
    monkeypatch.setattr(shard_cache, "store", lambda *_args, **_kwargs: True)
    calls = []

    def fake_call(_prompt, _payload):
        calls.append(1)
        return {
            "clips": [{
                "start": 0,
                "end": 0,
                "start_quote": "A complete answer",
                "end_quote": "inside this row.",
                "arc_type": "standalone_thesis",
                "thesis": "A complete answer",
                "payoff_quote": "inside this row.",
                "title": "Complete answer",
                "reason": "The answer closes in one row.",
                "standalone_score": 0.9,
                "has_substantive_answer": True,
            }]
        }

    candidates, _report = discover_narrative_candidates(
        doc,
        fake_call,
        metadata_dir=tmp_path,
        window=WindowSize(3600.0, 240.0, 70_000, "cloud"),
    )
    assert calls == [1]
    assert candidates
