"""Unit tests for Layer 3 closure_verifier and top-level editorial_v2 engine."""
from __future__ import annotations

import dataclasses
import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from backend.pipeline.editorial_v2.closure_verifier import (
    _run_batched_llm_verification,
    _split_sentence_spans,
    resolve_non_overlapping_spans,
    rollback_trailing_leak,
    snap_to_voice_valleys,
    verify_and_close_candidates,
)
from backend.pipeline.editorial_v2.contracts import (
    AlignedCandidate,
    DiscourseDocument,
    DiscourseRow,
    DiscourseTurn,
    EditorialClip,
    GenreKind,
    NarrativeCandidate,
    VerificationVerdict,
    VoiceValley,
    envelope_for_genre,
)
from backend.pipeline.editorial_v2.engine import find_editorial_clips


def _make_doc(
    rows_spec: list[tuple[float, float, str, int, str, str]],
    turns_spec: list[tuple[int, int, int, str, str, int | None]],
    *,
    genre: GenreKind = "panel_debate",
    language: str = "en",
    valleys: list[VoiceValley] | None = None,
    total_sec: float | None = None,
) -> DiscourseDocument:
    """Build a deterministic ``DiscourseDocument`` for unit testing.

    ``rows_spec`` entries: ``(start, end, text, turn_id, speaker_tag, role_tag)``
    ``turns_spec`` entries: ``(turn_id, start_row, end_row, speaker_tag, role, question_row)``
    """
    rows: list[DiscourseRow] = []
    seen_turns: set[int] = set()
    for idx, (s, e, txt, tid, spk, rtag) in enumerate(rows_spec):
        is_start = tid not in seen_turns
        seen_turns.add(tid)
        next_s = rows_spec[idx + 1][0] if idx + 1 < len(rows_spec) else e
        pause = max(0.0, round(next_s - e, 3))
        rows.append(
            DiscourseRow(
                row_id=idx,
                raw_srt_index=idx,
                start=s,
                end=e,
                text=txt,
                pause_after_sec=pause,
                turn_id=tid,
                is_turn_start=is_start,
                speaker_tag=spk,
                turn_role=rtag,
            )
        )

    turns: list[DiscourseTurn] = []
    for tid, sr, er, spk, role, q_row in turns_spec:
        joined = " ".join(rows[r].text for r in range(sr, er + 1))
        turns.append(
            DiscourseTurn(
                turn_id=tid,
                start_row=sr,
                end_row=er,
                start=rows[sr].start,
                end=rows[er].end,
                speaker_tag=spk,
                role=role,  # type: ignore[arg-type]
                text=joined,
                has_question=q_row is not None,
                question_row=q_row,
            )
        )

    tot = total_sec if total_sec is not None else (rows[-1].end if rows else 0.0)
    return DiscourseDocument(
        genre=genre,
        envelope=envelope_for_genre(genre, tot),
        language=language,
        total_sec=tot,
        has_bgm_bed=False,
        bgm_bed_ratio=0.0,
        rows=tuple(rows),
        turns=tuple(turns),
        valleys=tuple(valleys or ()),
        stats={},
    )


def _make_aligned(
    doc: DiscourseDocument,
    start_row: int,
    end_row: int,
    *,
    title: str = "Test Clip",
    thesis: str = "Core thesis",
    payoff_quote: str = "",
    arc_type: str = "qa_exchange",
    score: float = 0.88,
    has_substantive_answer: bool = True,
    needs_answer_shift: bool = False,
) -> AlignedCandidate:
    cand = NarrativeCandidate(
        start_row=start_row,
        end_row=end_row,
        start_quote=doc.rows[start_row].text[:60],
        end_quote=doc.rows[end_row].text[-60:],
        arc_type=arc_type,  # type: ignore[arg-type]
        thesis=thesis,
        payoff_quote=payoff_quote,
        standalone_score=score,
        has_substantive_answer=has_substantive_answer,
        title=title,
        reason=thesis,
    )
    return AlignedCandidate(
        candidate=cand,
        aligned_start_row=start_row,
        aligned_end_row=end_row,
        start_sec=doc.rows[start_row].start,
        end_sec=doc.rows[end_row].end,
        needs_answer_shift=needs_answer_shift,
    )


# ---------------------------------------------------------------------------
# 1. shift_to_answer: Rescue 45s Sam-Altman-style host preamble (2013-2058s -> 2044-2115s)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("first, second", [
    ("متى اتخذت هذا القرار؟", "قبل عامين."),
    ("اسی لیے میں نے نوکری چھوڑ دی۔", "یہ مشکل تھا۔"),
    ("इसी वजह से मैंने नौकरी छोड़ी।", "यह मुश्किल था।"),
    ("متى اتخذت هذا القرار؟؟", "قبل عامين."),
    ("لهذا السبب تركت عملي.", "متى حدث؟!"),
    ("真的吗？！", "是的。"),
    ("قال: «متى حدث؟»", "قبل عامين."),
])
def test_sentence_spans_split_at_arabic_urdu_and_hindi_marks(first: str, second: str) -> None:
    assert [span[2] for span in _split_sentence_spans(f"{first} {second}")] == [first, second]


def test_shift_to_answer_rescues_sam_altman_host_preamble() -> None:
    rows_spec = [
        # Turn 0: 45s host preamble + core question at 2044s (2013-2058s)
        (2013.0, 2023.0, "Yeah, Stripe is spending one percent of revenue on tokens.", 0, "S1", "Q-SETUP"),
        (2023.0, 2034.0, "The average Fortune 500 corporation is spending zero point one percent.", 0, "S1", "Q-SETUP"),
        (2034.0, 2044.0, "There is a massive power law across enterprises right now.", 0, "S1", "Q-SETUP"),
        (2044.0, 2051.0, "Do you expect the power law to remain among super users?", 0, "S1", "Q-SETUP"),
        (2051.0, 2058.0, "Or do you expect enterprise AI usage to become more diffused?", 0, "S1", "Q-SETUP"),
        # Turn 1: Guest substantive answer (2060-2115s)
        (2060.0, 2075.0, "I expect usage to increase dramatically for everybody across every industry.", 1, "S2", "ANS"),
        (2075.0, 2095.0, "The biggest bottleneck today is not distribution inequality at all.", 1, "S2", "ANS"),
        (2095.0, 2115.0, "People are not being creative enough in the scale of our ambition with these models.", 1, "S2", "ANS"),
    ]
    turns_spec = [
        (0, 0, 4, "S1", "preamble_question_turn", 3),
        (1, 5, 7, "S2", "substantive_speech_turn", None),
    ]
    doc = _make_doc(rows_spec, turns_spec, genre="panel_debate", total_sec=2800.0)

    # Candidate wrongly captured ONLY the 45s host preamble (rows 0..4, 2013-2058s)
    aligned = _make_aligned(
        doc,
        0,
        4,
        title="Enterprise AI Power Law",
        thesis="Will AI usage stay concentrated in a power law?",
        arc_type="qa_exchange",
        score=0.91,
        has_substantive_answer=False,
        needs_answer_shift=True,
    )

    clips, report = verify_and_close_candidates(doc, [aligned], threshold=0.7)
    assert len(clips) == 1
    clip = clips[0]
    assert clip.verifier_action == "shift_to_answer"
    assert clip.has_substantive_answer is True
    assert clip.start_row == 3  # 2044.0s crisp core question
    assert clip.end_row == 7    # 2115.0s end of guest's complete answer
    assert clip.start_sec == pytest.approx(2044.0, abs=0.5)
    assert clip.end_sec == pytest.approx(2115.0, abs=0.5)
    # Setup before guest starts (2060s) is trimmed to crisp question (~14-16s, not 45s!)
    assert (2060.0 - clip.start_sec) <= 18.0
    assert report["shifted_to_answer"] == 1


# ---------------------------------------------------------------------------
# 2. reject: Host-only preamble with NO following answer + intro monologue + buffer promotion
# ---------------------------------------------------------------------------

def test_reject_unanswered_host_and_intro_promotes_buffer() -> None:
    rows_spec = [
        # Turn 0: Pure intro monologue (100-158s)
        (100.0, 130.0, "Welcome back to the show, I am your host and today's guest is amazing.", 0, "S1", "INTRO"),
        (130.0, 158.0, "Don't forget to hit that like and subscribe button before we start.", 0, "S1", "INTRO"),
        # Turn 1: Host-only preamble with NO following answer (200-245s) -> followed by outro
        (200.0, 225.0, "There is a huge trend in AI hardware right now with GPU clusters.", 1, "S1", "Q-SETUP"),
        (225.0, 245.0, "How do you see custom silicon evolving over the next five years?", 1, "S1", "Q-SETUP"),
        # Turn 2: Outro (no answer!)
        (246.0, 265.0, "Thanks for watching, see you all in the next episode.", 2, "S1", "INTRO"),
        # Turn 3: Real substantive buffer candidate (400-445s)
        (400.0, 422.0, "The real secret to building durable software is ruthless simplicity.", 3, "S2", "ANS"),
        (422.0, 445.0, "Every abstraction layer you skip compounds your engineering velocity.", 3, "S2", "ANS"),
    ]
    turns_spec = [
        (0, 0, 1, "S1", "intro_outro_monologue", None),
        (1, 2, 3, "S1", "preamble_question_turn", 3),
        (2, 4, 4, "S1", "intro_outro_monologue", None),
        (3, 5, 6, "S2", "substantive_speech_turn", None),
    ]
    doc = _make_doc(rows_spec, turns_spec, genre="interview_qa", total_sec=1200.0)

    c_intro = _make_aligned(doc, 0, 1, title="Show Welcome", score=0.95, arc_type="standalone_thesis")
    c_host_only = _make_aligned(doc, 2, 3, title="Unanswered Silicon Question", score=0.92, arc_type="qa_exchange")
    c_buffer = _make_aligned(
        doc,
        5,
        6,
        title="Ruthless Simplicity",
        thesis="Simplicity compounds engineering velocity.",
        payoff_quote="compounds your engineering velocity",
        score=0.78,
        arc_type="standalone_thesis",
    )

    clips, report = verify_and_close_candidates(doc, [c_intro, c_host_only, c_buffer], max_clips=1, threshold=0.7)
    assert len(clips) == 1
    assert clips[0].title == "Ruthless Simplicity"
    assert clips[0].verifier_action == "keep_or_polish"
    assert report["rejected"] == 2


# ---------------------------------------------------------------------------
# 3. rollback_trailing_leak: Unpunctuated ZH multi-row question & inner-row EN topic pivot
# ---------------------------------------------------------------------------

def test_rollback_unpunctuated_zh_multirow_question() -> None:
    rows_spec = [
        (350.0, 362.0, "其实我们每个人都要学会面对生命的流动性", 0, "S2", "ANS"),
        (362.0, 375.0, "不要害怕这一刻的告别和失去", 0, "S2", "ANS"),
        (375.0, 387.86, "因为下一刻也要来了", 0, "S2", "ANS"),
        # Unpunctuated Whisper ZH question split across 2 rows with 0.00s gap (even in same turn!)
        (387.86, 389.5, "那个是哪一年", 0, "S2", "ANS"),
        (389.5, 391.2, "开始写这个剧", 0, "S2", "ANS"),
    ]
    turns_spec = [
        (0, 0, 4, "S2", "substantive_speech_turn", None),
    ]
    doc = _make_doc(rows_spec, turns_spec, genre="interview_qa", language="zh", total_sec=2700.0)

    end_row, end_off, ops = rollback_trailing_leak(doc, 0, 4, payoff_quote="因为下一刻也要来了")
    assert end_row == 2
    assert end_off is None
    assert doc.rows[end_row].text == "因为下一刻也要来了"
    assert "rollback_multirow_question" in ops

    aligned = _make_aligned(
        doc,
        0,
        4,
        title="接受生命的流动性",
        thesis="不必害怕告别，因为下一刻也要来了",
        payoff_quote="因为下一刻也要来了",
        arc_type="standalone_thesis",
        score=0.89,
    )
    clips, report = verify_and_close_candidates(doc, [aligned], threshold=0.7)
    assert len(clips) == 1
    assert clips[0].verifier_action == "rollback_trailing_leak"
    assert clips[0].end_row == 2
    assert clips[0].end_sec == pytest.approx(387.86, abs=0.3)
    assert report["rolled_back"] == 1


@pytest.mark.parametrize("question, answer, kept", [
    ("متى اتخذت هذا القرار؟", "قبل عامين.", True),
    ("آپ نے یہ فیصلہ کب کیا؟", "دو سال پہلے۔", True),
    ("When did you decide that?", "Two years ago.", True),
    ("متى اتخذت هذا القرار؟", "قبل عامين كنت", False),  # the answer goes on after the clip
    ("When did you decide that?", "Two years ago I was", False),
    ("«متى اتخذت هذا القرار؟»", "«قبل عامين.»", True),
])
def test_rollback_keeps_a_question_with_its_short_finished_answer(question: str, answer: str, kept: bool) -> None:
    doc = _make_doc(
        [
            (0.0, 30.0, "I worked there for many years.", 0, "S1", "ANS"),
            (30.0, 32.0, question, 1, "S2", "Q"),
            (32.0, 35.0, answer, 2, "S1", "ANS"),
        ],
        [
            (0, 0, 0, "S1", "substantive_speech_turn", None),
            (1, 1, 1, "S2", "question_turn", 1),
            (2, 2, 2, "S1", "substantive_speech_turn", None),
        ],
    )
    end_row, _, ops = rollback_trailing_leak(doc, 0, 2)
    assert (end_row, "rollback_multirow_question" in ops) == ((2, False) if kept else (0, True))


@pytest.mark.parametrize("question, answer, included, kept", [
    ("When did you decide that?", "Two years ago I was tired of it.", "Two years ago", False),
    ("When did you decide that?", "Two years ago. I was tired of it.", "Two years ago.", True),
    ("متى اتخذت هذا القرار؟", "قبل عامين كنت متعبا.", "قبل عامين", False),
    ("متى اتخذت هذا القرار؟", "قبل عامين. كنت متعبا.", "قبل عامين.", True),
])
def test_rollback_checks_only_the_part_of_the_answer_in_the_clip(
    question: str, answer: str, included: str, kept: bool
) -> None:
    doc = _make_doc(
        [
            (0.0, 30.0, "I worked there for many years.", 0, "S1", "ANS"),
            (30.0, 32.0, question, 1, "S2", "Q"),
            (32.0, 35.0, answer, 2, "S1", "ANS"),
        ],
        [
            (0, 0, 0, "S1", "substantive_speech_turn", None),
            (1, 1, 1, "S2", "question_turn", 1),
            (2, 2, 2, "S1", "substantive_speech_turn", None),
        ],
    )
    end_row, end_offset, _ = rollback_trailing_leak(doc, 0, 2, end_char_offset=len(included))
    assert (end_row, end_offset) == ((2, len(included)) if kept else (0, None))


def test_rollback_inner_row_topic_pivot_with_valley_snap(monkeypatch: pytest.MonkeyPatch) -> None:
    # Ensure ZERO ffmpeg subprocess calls during snapping
    def _forbid_subprocess(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("subprocess.run must never be called during valley snapping")

    monkeypatch.setattr(subprocess, "run", _forbid_subprocess)

    pivot_row_text = "It totally is a miracle. Another version of this for the US is healthcare."
    rows_spec = [
        (2666.0, 2678.0, "In rural Mexico, patients had zero access to specialist doctors.", 0, "S2", "ANS"),
        (2678.0, 2690.0, "Now an AI diagnostic assistant guides local nurses in real time.", 0, "S2", "ANS"),
        (2690.0, 2698.0, pivot_row_text, 0, "S2", "ANS"),
    ]
    turns_spec = [(0, 0, 2, "S2", "substantive_speech_turn", None)]
    # Acoustic valley sits right between "It totally is a miracle." (~2692.6s) and "Another version..."
    valleys = [
        VoiceValley(start=2665.4, end=2666.0, floor_rms=0.002, contrast_ratio=4.5),
        VoiceValley(start=2692.5, end=2693.1, floor_rms=0.002, contrast_ratio=5.2),
    ]
    doc = _make_doc(rows_spec, turns_spec, genre="panel_debate", valleys=valleys, total_sec=2800.0)

    aligned = _make_aligned(
        doc,
        0,
        2,
        title="AI Medical Miracle in Mexico",
        thesis="AI brings specialist diagnosis to rural Mexico.",
        payoff_quote="It totally is a miracle",
        arc_type="story_anecdote",
        score=0.90,
    )
    clips, report = verify_and_close_candidates(doc, [aligned], threshold=0.7)
    assert len(clips) == 1
    clip = clips[0]
    assert clip.verifier_action == "rollback_trailing_leak"
    assert "rollback_inner_pivot" in clip.ops
    assert "inner_row_valley_snap" in clip.ops
    assert "head_valley_snap" in clip.ops
    # Head snapped to valley.end - 0.08 = 2665.92
    assert clip.start_sec == pytest.approx(2665.92, abs=0.02)
    # Tail snapped to valley.start + min(0.26, 0.55 * 0.6) = 2692.5 + 0.26 = 2692.76
    assert clip.end_sec == pytest.approx(2692.76, abs=0.02)
    assert "Another version" not in clip.end_quote
    assert report["rolled_back"] == 1


# ---------------------------------------------------------------------------
# 4. No-Hard-Duration-Scissors: Preserve 260s (4.3 min) deep interview answer intact!
# ---------------------------------------------------------------------------

def test_preserves_260s_complete_deep_interview_answer_without_chopping() -> None:
    rows_spec: list[tuple[float, float, str, int, str, str]] = []
    # Host crisp question (100-110s)
    rows_spec.append((100.0, 110.0, "How did that ten-year creative crisis reshape your music?", 0, "S1", "Q"))
    # Guest complete 250s answer (110-360s) -> total 260s!
    t = 110.0
    for i in range(25):
        rows_spec.append((t, t + 10.0, f"Deep autobiographical reflection segment {i + 1} with full detail.", 1, "S2", "ANS"))
        t += 10.0

    turns_spec = [
        (0, 0, 0, "S1", "question_turn", 0),
        (1, 1, 25, "S2", "substantive_speech_turn", None),
    ]
    doc = _make_doc(rows_spec, turns_spec, genre="interview_qa", total_sec=2700.0)

    aligned = _make_aligned(
        doc,
        0,
        25,
        title="Ten-Year Creative Crisis",
        thesis="A complete 4.3-minute deep story of artistic rebirth.",
        payoff_quote="Deep autobiographical reflection segment 25",
        arc_type="story_anecdote",
        score=0.94,
    )
    clips, _report = verify_and_close_candidates(doc, [aligned], threshold=0.7)
    assert len(clips) == 1
    assert clips[0].duration_sec == pytest.approx(260.0, abs=0.5)
    assert clips[0].start_row == 0
    assert clips[0].end_row == 25
    assert "safety_max_trim" not in clips[0].ops


# ---------------------------------------------------------------------------
# 5. Batched LLM Verification (up to 4 per batch) + Payoff-Quote Guard
# ---------------------------------------------------------------------------

def test_batched_llm_verification_and_payoff_guard() -> None:
    rows_spec: list[tuple[float, float, str, int, str, str]] = []
    turns_spec: list[tuple[int, int, int, str, str, int | None]] = []
    # Build 6 non-overlapping 30s substantive segments (each 3 rows x 10s)
    for seg in range(6):
        base_t = seg * 60.0
        base_r = seg * 3
        rows_spec.append((base_t, base_t + 10.0, f"Opening thought for insight {seg}.", seg, "S1", "ANS"))
        rows_spec.append((base_t + 10.0, base_t + 20.0, f"Key golden payoff quote number {seg}.", seg, "S1", "ANS"))
        rows_spec.append((base_t + 20.0, base_t + 30.0, f"Clean closing takeaway for insight {seg}.", seg, "S1", "ANS"))
        turns_spec.append((seg, base_r, base_r + 2, "S1", "substantive_speech_turn", None))

    doc = _make_doc(rows_spec, turns_spec, genre="monologue_insight", total_sec=600.0)
    candidates = [
        _make_aligned(
            doc,
            seg * 3,
            seg * 3 + 2,
            title=f"Insight {seg}",
            thesis=f"Thesis {seg}",
            payoff_quote=f"Key golden payoff quote number {seg}",
            arc_type="standalone_thesis",
            score=0.90 - seg * 0.02,
        )
        for seg in range(6)
    ]

    batches_seen: list[int] = []

    def fake_llm(prompt: str, payload: dict[str, Any]) -> str:
        cands = payload["candidates"]
        batches_seen.append(len(cands))
        verdicts = []
        for item in cands:
            cid = item["candidate_id"]
            sr = item["start_row"]
            er = item["end_row"]
            # Check context was provided
            assert "|" in item["context"]
            if sr == 0:
                # Try an illegal shift that drops payoff_quote (row 1) -> must be blocked by guard!
                verdicts.append({"candidate_id": cid, "action": "keep_or_polish", "start_row": 2, "end_row": 2})
            elif sr == 15:
                # Reject last candidate via LLM
                verdicts.append({"candidate_id": cid, "action": "reject", "reason": "redundant"})
            else:
                verdicts.append({"candidate_id": cid, "action": "keep_or_polish", "start_row": sr, "end_row": er})
        return json.dumps({"verdicts": verdicts})

    clips, report = verify_and_close_candidates(doc, candidates, call=fake_llm, threshold=0.7)
    # 6 candidates -> 2 batches of [4, 2] covering 100% of candidates
    assert batches_seen == [4, 2]
    assert report["llm_batches"] == 2
    assert len(clips) == 5  # 6th candidate rejected by LLM
    # First candidate's illegal shift was rejected by payoff_quote guard -> original rows [0..2] preserved
    assert clips[0].start_row == 0
    assert clips[0].end_row == 2


# ---------------------------------------------------------------------------
# 6. O(log N) Valley Snapping + Priority-Ordered Global Non-Overlap Solver
# ---------------------------------------------------------------------------

def test_valley_snapping_and_global_non_overlap_solver() -> None:
    rows_spec = [
        (10.0, 25.0, "First clip core thesis and payoff alpha.", 0, "S1", "ANS"),
        (25.0, 40.0, "First clip clean conclusion alpha.", 0, "S1", "ANS"),
        (40.0, 55.0, "Second clip opening overlap edge.", 1, "S1", "ANS"),
        (55.0, 75.0, "Second clip core thesis and payoff beta.", 1, "S1", "ANS"),
        (75.0, 95.0, "Second clip clean conclusion beta.", 1, "S1", "ANS"),
    ]
    turns_spec = [
        (0, 0, 1, "S1", "substantive_speech_turn", None),
        (1, 2, 4, "S1", "substantive_speech_turn", None),
    ]
    valleys = [
        VoiceValley(start=9.4, end=10.0, floor_rms=0.001, contrast_ratio=4.0),
        VoiceValley(start=40.0, end=40.6, floor_rms=0.001, contrast_ratio=4.5),
        VoiceValley(start=95.0, end=95.8, floor_rms=0.001, contrast_ratio=4.2),
    ]
    doc = _make_doc(rows_spec, turns_spec, genre="monologue_insight", valleys=valleys, total_sec=600.0)

    # Test direct snap_to_voice_valleys
    s_snap, e_snap, ops = snap_to_voice_valleys(doc, 10.0, 40.0, start_row=0, end_row=1)
    assert s_snap == pytest.approx(9.92, abs=0.01)  # 10.0 - 0.08
    assert e_snap == pytest.approx(40.26, abs=0.01)  # 40.0 + min(0.26, 0.55*0.6)
    assert "head_valley_snap" in ops
    assert "valley_snap" in ops

    # Build 3 clips:
    # 1. High-score clip A: [10.0, 45.0] (score 0.95)
    # 2. Duplicate clip A_dup: [12.0, 44.0] (score 0.80, > 35% overlap -> must be DROPPED)
    # 3. Minor-overlap clip B: [38.0, 95.0] (score 0.85, overlap=7s / 35s = 0.20 <= 0.35 -> must be SHRUNK to >= 45.0)
    clip_a = EditorialClip(
        clip_id="1", start_sec=10.0, end_sec=45.0, start_row=0, end_row=2,
        title="Clip A", reason="A", thesis="A", payoff_quote="payoff alpha",
        start_quote="", end_quote="", arc_type="standalone_thesis", genre="monologue_insight",
        standalone_score=0.95, has_substantive_answer=True, verifier_action="keep_or_polish",
    )
    clip_dup = EditorialClip(
        clip_id="2", start_sec=12.0, end_sec=44.0, start_row=0, end_row=2,
        title="Clip A Dup", reason="Dup", thesis="Dup", payoff_quote="payoff alpha",
        start_quote="", end_quote="", arc_type="standalone_thesis", genre="monologue_insight",
        standalone_score=0.80, has_substantive_answer=True, verifier_action="keep_or_polish",
    )
    clip_b = EditorialClip(
        clip_id="3", start_sec=38.0, end_sec=95.0, start_row=1, end_row=4,
        title="Clip B", reason="B", thesis="B", payoff_quote="payoff beta",
        start_quote="", end_quote="", arc_type="standalone_thesis", genre="monologue_insight",
        standalone_score=0.85, has_substantive_answer=True, verifier_action="keep_or_polish",
    )

    resolved, stats = resolve_non_overlapping_spans(doc, [clip_a, clip_dup, clip_b])
    assert len(resolved) == 2
    assert stats["overlap_dropped"] == 1
    assert stats["overlap_shrunk"] == 1
    # Strict chronological non-overlap invariant: clip[0].end_sec <= clip[1].start_sec
    assert resolved[0].title == "Clip A"
    assert resolved[1].title == "Clip B"
    assert resolved[0].end_sec <= resolved[1].start_sec
    assert "overlap_shrink" in resolved[1].ops


# ---------------------------------------------------------------------------
# 7. engine.find_editorial_clips + step4_titles.json backward-compatible serialization
# ---------------------------------------------------------------------------

def test_engine_find_editorial_clips_serialization_and_artifacts(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    srt_entries = [
        {"start_time": "00:00:05,000", "end_time": "00:00:15,000", "text": ">> Why does focus matter so much for founders?"},
        {"start_time": "00:00:16,000", "end_time": "00:00:32,000", "text": ">> Focus is the only lever that beats bigger teams."},
        {"start_time": "00:00:32,000", "end_time": "00:00:48,000", "text": "When you say no to ten good ideas, the one great idea wins."},
    ]

    def fake_discover(doc: DiscourseDocument, call: Any, **kwargs: Any) -> tuple[list[AlignedCandidate], dict[str, Any]]:
        cand = NarrativeCandidate(
            start_row=0,
            end_row=2,
            start_quote="Why does focus matter",
            end_quote="the one great idea wins",
            arc_type="qa_exchange",
            thesis="Saying no to ten good ideas lets the one great idea win.",
            payoff_quote="the one great idea wins",
            standalone_score=0.93,
            has_substantive_answer=True,
            title="Focus Beats Bigger Teams",
            reason="Clear Q&A on founder focus.",
        )
        aligned = AlignedCandidate(
            candidate=cand,
            aligned_start_row=0,
            aligned_end_row=2,
            start_sec=doc.rows[0].start,
            end_sec=doc.rows[2].end,
        )
        return [aligned], {"windows": 1, "raw_candidates": 1, "llm_calls": 1}

    monkeypatch.setattr("backend.pipeline.editorial_v2.engine._discover_candidates", fake_discover)

    meta_dir = tmp_path / "metadata"
    result = find_editorial_clips(
        srt_entries,
        call=lambda p, d: {},
        threshold=0.7,
        metadata_dir=meta_dir,
    )

    assert len(result) == 1
    clip = result[0]
    # 100% backward-compatible top-level step4_titles.json keys
    expected_top_keys = {
        "id", "start_time", "end_time", "duration_sec", "outline", "content",
        "chunk_index", "final_score", "recommend_reason", "generated_title",
        "score_source", "selected_by", "refine", "editorial_v2",
    }
    assert expected_top_keys.issubset(set(clip.keys()))
    assert clip["id"] == "1"
    assert clip["generated_title"] == "Focus Beats Bigger Teams"
    assert clip["final_score"] == pytest.approx(0.93, abs=1e-4)
    assert clip["selected_by"] == "threshold"
    assert "original" in clip["refine"] and "ops" in clip["refine"]

    # Nested editorial_v2 contract
    ev2 = clip["editorial_v2"]
    assert ev2["version"] == 2
    assert ev2["verified"] is True
    assert ev2["arc_type"] == "qa_exchange"
    assert ev2["thesis"] == "Saying no to ten good ideas lets the one great idea win."
    assert ev2["payoff_quote"] == "the one great idea wins"
    assert ev2["has_substantive_answer"] is True
    assert ev2["verifier_action"] == "keep_or_polish"

    # Verify artifacts saved to metadata_dir
    assert (meta_dir / "step3_all_scored.json").is_file()
    assert (meta_dir / "step4_titles.json").is_file()
    assert (meta_dir / "quality_report.json").is_file()
    assert (meta_dir / "duration_profile.json").is_file()

    saved_step4 = json.loads((meta_dir / "step4_titles.json").read_text(encoding="utf-8"))
    assert len(saved_step4) == 1
    assert saved_step4[0]["editorial_v2"]["verified"] is True

    saved_report = json.loads((meta_dir / "quality_report.json").read_text(encoding="utf-8"))
    assert saved_report["editorial_v2"]["version"] == 2
    assert saved_report["editorial_v2"]["run_report"]["final_clip_count"] == 1


def test_malformed_closure_verifier_shard_is_a_cache_miss(tmp_path, monkeypatch) -> None:
    from backend.pipeline import shard_cache

    doc = _make_doc(
        [
            (0.0, 10.0, "Question?", 0, "S1", "Q-SETUP"),
            (10.0, 30.0, "A complete answer closes the question.", 1, "S2", "ANS"),
        ],
        [
            (0, 0, 0, "S1", "question_turn", 0),
            (1, 1, 1, "S2", "substantive_speech_turn", None),
        ],
        total_sec=30.0,
    )
    aligned = _make_aligned(doc, 1, 1, payoff_quote="A complete answer")
    verdict = VerificationVerdict(
        action="keep_or_polish",
        start_row=1,
        end_row=1,
        start_sec=10.0,
        end_sec=30.0,
        thesis="A complete answer",
        payoff_quote="A complete answer",
        start_quote="A complete answer",
        end_quote="closes the question.",
        standalone_score=0.9,
        has_substantive_answer=True,
        reason="Deterministic fixture verdict.",
    )
    malformed = dataclasses.asdict(verdict)
    malformed["start_row"] = -1

    def fake_load(_metadata_dir, _key, *, validate=None):
        with pytest.raises(ValueError):
            validate([malformed])
        return None

    monkeypatch.setattr(shard_cache, "load", fake_load)
    monkeypatch.setattr(shard_cache, "store", lambda *_args, **_kwargs: True)
    calls = []

    def fake_call(_prompt, _payload):
        calls.append(1)
        return json.dumps([])

    updated, batches_run = _run_batched_llm_verification(
        doc,
        [(aligned, verdict)],
        fake_call,
        metadata_dir=tmp_path,
    )
    assert calls == [1]
    assert batches_run == 1
    assert updated == [verdict]
