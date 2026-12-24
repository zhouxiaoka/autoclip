"""Tests for editorial_v2 first 2-3s Hook-first scoring and Chinese natural headlines (P1-5)."""
from __future__ import annotations

from dataclasses import replace

import pytest

from backend.pipeline.editorial_v2.contracts import (
    DiscourseDocument,
    DiscourseRow,
    EditorialClip,
    GenreEnvelope,
)
from backend.pipeline.editorial_v2.hook_scorer import (
    apply_hook_first_ranking,
    hook_priority_score,
    polish_zh_headline,
    score_opening_hook,
)
from backend.pipeline.editorial_v2.prompts import (
    CLOSURE_VERIFY_PROMPT,
    build_compact_discovery_prompt,
    build_discovery_prompt,
)


def _make_doc(rows: list[tuple[float, float, str]], *, language: str = "zh") -> DiscourseDocument:
    d_rows = tuple(
        DiscourseRow(
            row_id=i,
            raw_srt_index=i + 1,
            start=s,
            end=e,
            text=t,
            pause_after_sec=0.3,
            turn_id=0,
            is_turn_start=(i == 0),
            speaker_tag="S1",
            turn_role="ANS",
        )
        for i, (s, e, t) in enumerate(rows)
    )
    return DiscourseDocument(
        rows=d_rows,
        turns=(),
        valleys=(),
        genre="interview_qa",
        envelope=GenreEnvelope(
            genre="interview_qa",
            soft_min_sec=18.0,
            sweet_spot_sec=(35.0, 90.0),
            safety_max_sec=300.0,
            topics_hint=(2, 5),
        ),
        language=language,
        total_sec=rows[-1][1] if rows else 0.0,
        has_bgm_bed=False,
        bgm_bed_ratio=0.0,
        stats={},
    )


def _make_clip(
    clip_id: str,
    start_row: int,
    end_row: int,
    start_sec: float,
    end_sec: float,
    *,
    title: str = "原始标题",
    score: float = 0.80,
) -> EditorialClip:
    return EditorialClip(
        clip_id=clip_id,
        start_sec=start_sec,
        end_sec=end_sec,
        start_row=start_row,
        end_row=end_row,
        title=title,
        reason="完整观点",
        thesis="核心论点",
        payoff_quote="结尾金句",
        start_quote="",
        end_quote="",
        arc_type="standalone_insight",
        genre="interview",
        standalone_score=score,
        has_substantive_answer=True,
        verifier_action="keep_or_polish",
        verified=True,
        score_source="llm",
        selected_by="threshold",
        chunk_index=0,
        original_start_sec=start_sec,
        original_end_sec=end_sec,
    )


def test_hook_first_boosts_strong_opening_and_penalizes_dead_filler():
    doc = _make_doc(
        [
            (0.0, 2.5, "嗯，大家好，今天我们来聊聊这个话题。"),
            (2.5, 30.0, "后面展开讲了一段常规内容。"),
            (40.0, 42.5, "为什么 90% 的 AI 产品活不过三个月？其实最大的误区是没找到真实痛点。"),
            (42.5, 75.0, "这里给出完整的数据与复盘结论。"),
        ]
    )
    weak = _make_clip("1", 0, 1, 0.0, 30.0, title="关于AI产品的深度探讨", score=0.82)
    strong = _make_clip("2", 2, 3, 40.0, 75.0, title="深度解析：为什么90%的AI产品活不过3个月", score=0.80)

    d_weak, ops_weak = score_opening_hook(doc, weak)
    d_strong, ops_strong = score_opening_hook(doc, strong)
    assert d_weak < 0
    assert "weak_opening_penalty" in ops_weak
    assert d_strong > 0
    assert "hook_first_boost" in ops_strong

    ranked = apply_hook_first_ranking(doc, [weak, strong])
    # Strong first-3s hook rises to #1 ahead of weak filler opening without distorting calibrated standalone_score.
    assert ranked[0].clip_id == "2"
    assert ranked[1].clip_id == "1"
    assert hook_priority_score(doc, ranked[0]) > hook_priority_score(doc, ranked[1])
    assert ranked[0].standalone_score == pytest.approx(0.80)
    assert ranked[1].standalone_score == pytest.approx(0.82)
    assert ranked[1].title == "AI产品"
    assert ranked[0].title == "为什么90%的AI产品活不过3个月"
    assert "zh_headline_polished" in ranked[0].ops


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("关于大模型创业的深度探讨", "大模型创业"),
        ("深度解析：Agent 为什么在 2026 年爆发", "Agent 为什么在 2026 年爆发"),
        ("探索人类注意力的奥秘", "人类注意力"),
        ("嘉宾分享了关于团队管理的核心方法", "团队管理的核心方法"),
        ("Why 90% of agents fail in production", "Why 90% of agents fail in production"),
    ],
)
def test_polish_zh_headline_removes_translationese_and_keeps_english_untouched(raw, expected):
    lang = "en" if raw.isascii() else "zh"
    assert polish_zh_headline(raw, language=lang) == expected


def test_prompts_include_hook_first_and_natural_zh_title_guidance():
    env = GenreEnvelope(
        genre="interview_qa",
        soft_min_sec=18.0,
        sweet_spot_sec=(35.0, 90.0),
        safety_max_sec=300.0,
        topics_hint=(2, 5),
    )
    compact = build_compact_discovery_prompt("interview_qa", env, count_lo=2, count_hi=4)
    assert "Hook-First" in compact
    assert "翻译腔" in compact
    assert "前 2-3 秒" in CLOSURE_VERIFY_PROMPT
    full = build_discovery_prompt("interview_qa", env, count_lo=2, count_hi=4)
    assert full  # format string intact
