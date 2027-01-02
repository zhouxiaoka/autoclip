"""Unit tests for Editorial Clip Engine v2 Layer 1 (contracts, rules, discourse index)."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from backend.pipeline.editorial_v2.contracts import (
    EditorialClip,
    envelope_for_genre,
)
from backend.pipeline.editorial_v2.discourse_index import (
    build_discourse_document,
    build_voice_valley_index,
    format_discourse_rows,
    normalize_srt_rows,
)
from backend.pipeline.editorial_v2.discourse_rules import (
    is_backchannel_utterance,
    is_dangling_eof_clause,
    is_intro_outro_monologue,
    is_question_clause,
    is_topic_pivot_opener,
    normalize_for_quote_match,
    strip_inline_noise_tags,
)
from backend.pipeline.quality import to_srt_time


def _entry(start: float, end: float, text: str) -> dict[str, str]:
    return {
        "start_time": to_srt_time(start),
        "end_time": to_srt_time(end),
        "text": text,
    }


# ---------------------------------------------------------------------------
# 1. Soft-elastic duration envelopes (No-Hard-Duration-Scissors Policy)
# ---------------------------------------------------------------------------
def test_envelope_for_genre_soft_elastic_policy():
    env_qa = envelope_for_genre("interview_qa", 2700.0)
    assert env_qa.soft_min_sec == 15.0
    assert env_qa.sweet_spot_sec == (40.0, 210.0)
    assert env_qa.safety_max_sec == 480.0

    env_panel = envelope_for_genre("panel_debate", 2800.0)
    assert env_panel.soft_min_sec == 15.0
    assert env_panel.sweet_spot_sec == (45.0, 240.0)
    assert env_panel.safety_max_sec == 480.0

    env_mono = envelope_for_genre("monologue_insight", 1500.0)
    assert env_mono.soft_min_sec == 15.0
    assert env_mono.sweet_spot_sec == (35.0, 180.0)
    assert env_mono.safety_max_sec == 480.0

    env_irl = envelope_for_genre("irl_stream", 18000.0)
    assert env_irl.soft_min_sec == 15.0
    assert env_irl.sweet_spot_sec == (25.0, 120.0)
    assert env_irl.safety_max_sec == 360.0

    env_doc = envelope_for_genre("documentary_narrative", 2400.0)
    assert env_doc.soft_min_sec == 15.0
    assert env_doc.sweet_spot_sec == (40.0, 210.0)
    assert env_doc.safety_max_sec == 480.0

    # Short source (< 8 min / 480s) drops soft_min to 10s
    env_short = envelope_for_genre("interview_qa", 300.0)
    assert env_short.soft_min_sec == 10.0
    assert env_short.safety_max_sec == 480.0


def test_editorial_clip_legacy_dict_contract():
    clip = EditorialClip(
        clip_id="1",
        start_sec=2044.21,
        end_sec=2083.31,
        start_row=1095,
        end_row=1114,
        title="Will the AI power law persist?",
        reason="Explains why ambition scale matters more than token concentration.",
        thesis="Enterprise AI usage will rise broadly as ambition scales.",
        payoff_quote="scale of our ambition with what we can do",
        start_quote="Do you expect the power law to remain",
        end_quote="what we can do with these models",
        arc_type="qa_exchange",
        genre="panel_debate",
        standalone_score=0.91,
        has_substantive_answer=True,
        verifier_action="shift_to_answer",
        original_start_sec=2013.61,
        original_end_sec=2058.50,
        ops=("shift_to_answer", "valley_snap"),
    )
    payload = clip.to_legacy_dict()
    assert payload["id"] == "1"
    assert payload["start_time"] == "00:34:04,210"
    assert payload["end_time"] == "00:34:43,310"
    assert payload["final_score"] == 0.91
    assert payload["refine"]["ops"] == ["shift_to_answer", "valley_snap"]
    assert payload["editorial_v2"]["version"] == 2
    assert payload["editorial_v2"]["verified"] is True
    assert payload["editorial_v2"]["verifier_action"] == "shift_to_answer"


# ---------------------------------------------------------------------------
# 2. Unified bilingual discourse rules
# ---------------------------------------------------------------------------
def test_discourse_rules_questions_and_rhetorical_exclusions():
    # Genuine questions (punctuated & unpunctuated ZH/EN/JA)
    assert is_question_clause("Do you expect the power law to remain?")
    assert is_question_clause("on tokens. Do you expect the power law to remain")
    assert is_question_clause("那个是哪一年")
    assert is_question_clause("为什么会用潮水这个概念")
    assert is_question_clause("你怎么看这个趋势")
    assert is_question_clause("これは本当ですか")
    assert is_question_clause("متى اتخذت هذا القرار؟")
    assert is_question_clause("اسی لیے میں نے نوکری چھوڑ دی۔ What did you do next")
    assert is_question_clause("इसी वजह से मैंने नौकरी छोड़ी। What did you do next")
    assert not is_question_clause("متى اتخذت هذا القرار؟ قبل عامين.")

    # Self-rhetorical tags mid-monologue MUST NOT trigger question detection
    assert not is_question_clause("And that changes everything, right?")
    assert not is_question_clause("We built it from scratch, you know?")
    assert not is_question_clause("其实大家都很努力，对吧？")
    assert not is_question_clause("这件事本来就很难，是不是呢")
    # Declarative "that's why" should not trigger unpunctuated ZH question
    assert not is_question_clause("这就是为什么我们坚持做开源")


def test_discourse_rules_pivots_dangling_backchannel_intro_and_quotes():
    assert is_topic_pivot_opener("Another version of this for the US is healthcare.")
    assert is_topic_pivot_opener("Moving on to our next topic on infrastructure.")
    assert is_topic_pivot_opener("接下来我们聊聊下一个问题")
    assert is_topic_pivot_opener("换个话题说说你的新作品")
    assert not is_topic_pivot_opener("The results were surprising across all regions.")

    assert is_dangling_eof_clause("We were going to build the")
    assert is_dangling_eof_clause("And it really depends on...")
    assert is_dangling_eof_clause("因为那个时候我们")
    assert is_dangling_eof_clause("那是一个非常特别的")
    assert not is_dangling_eof_clause("That completely changed how we work.")
    assert not is_dangling_eof_clause("我觉得这个决定是对的。")

    assert is_backchannel_utterance(">> Yeah.", 0.4)
    assert is_backchannel_utterance(">> Right.", 0.8)
    assert is_backchannel_utterance("嗯", 0.5)
    assert is_backchannel_utterance("是的", 1.2)
    assert not is_backchannel_utterance(">> Yeah.", 2.4)
    assert not is_backchannel_utterance("That is a fundamental shift in architecture.", 1.5)

    assert is_intro_outro_monologue("Welcome back to the podcast, today's guest is Sam.")
    assert is_intro_outro_monologue("欢迎你收看今天的节目，大家好我是张伟，今天的聊天嘉宾是安溥。")
    assert is_intro_outro_monologue("Hit that like and sub button before we start!")
    assert not is_intro_outro_monologue("We measured a 10x improvement in inference speed.")

    clean, has_music, has_laughter = strip_inline_noise_tags("[Music] Hello everyone [laughter] welcome!")
    assert clean == "Hello everyone welcome!"
    assert has_music is True
    assert has_laughter is True

    # Traditional -> Simplified + punctuation/whitespace normalization
    assert normalize_for_quote_match("潮水箴言，為什麼會用「這個」概念？") == normalize_for_quote_match(
        "潮水箴言为什么会用这个概念"
    )
    assert normalize_for_quote_match("It's a MIRACLE!") == "itsamiracle"


# ---------------------------------------------------------------------------
# 3. Rolling caption overlap deduplication
# ---------------------------------------------------------------------------
def test_normalize_srt_rows_deduplicates_rolling_captions_and_preserves_raw_index():
    raw_entries = [
        _entry(0.0, 2.5, "Hello world"),
        _entry(2.5, 2.55, "Hello world"),  # <= 80ms duplicate transition frame
        _entry(2.55, 5.0, "Hello world and welcome to the show"),  # cumulative growth
        _entry(4.8, 7.2, "[Music] Today we discuss AI systems."),  # rolling timestamp overlap
        _entry(7.2, 9.0, "Today we discuss AI systems.\nAnd why scale matters."),  # rolling 2-line carry-over
    ]
    rows = normalize_srt_rows(raw_entries)
    assert len(rows) == 4
    assert rows[0]["raw_srt_index"] == 0
    assert rows[0]["text"] == "Hello world"
    assert rows[1]["raw_srt_index"] == 2
    assert rows[1]["text"] == "and welcome to the show"
    # Timestamp overlap between row 1 (end 5.0) and row 2 (start 4.8) must be clamped
    assert rows[1]["end"] <= rows[2]["start"]
    assert rows[2]["raw_srt_index"] == 3
    assert rows[2]["text"] == "Today we discuss AI systems."
    assert rows[2]["has_music_tag"] is True
    assert rows[3]["raw_srt_index"] == 4
    assert rows[3]["text"] == "And why scale matters."


# ---------------------------------------------------------------------------
# 4. BGM-adaptive voice-band valley detection (real synthetic wav via ffmpeg)
# ---------------------------------------------------------------------------
def test_build_voice_valley_index_graceful_fallback_without_media(tmp_path: Path):
    valleys, bgm_ratio, pcm = build_voice_valley_index(None)
    assert valleys == []
    assert bgm_ratio == 0.0
    assert pcm is None

    valleys2, bgm_ratio2, pcm2 = build_voice_valley_index(tmp_path / "does_not_exist.mp4")
    assert valleys2 == []
    assert bgm_ratio2 == 0.0
    assert pcm2 is None


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg binary required")
def test_build_voice_valley_index_detects_valleys_under_bgm(tmp_path: Path):
    """Generate a 10s wav: speech bursts (600Hz sine at -8dB) over continuous pink-noise BGM (-30dB).

    Speech bursts at 0.0-3.0s and 4.5-8.5s leave a 1.5s valley at 3.0-4.5s and a 1.5s tail at 8.5-10.0s.
    """
    wav_path = tmp_path / "speech_over_bgm.wav"
    filter_complex = (
        "anoisesrc=color=pink:duration=10:amplitude=0.035[bgm];"
        "sine=frequency=600:duration=10,"
        "volume='if(lt(t,3.0)+between(t,4.5,8.5),0.40,0.0)':eval=frame[speech];"
        "[bgm][speech]amix=inputs=2:normalize=0"
    )
    proc = subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            "-filter_complex",
            filter_complex,
            "-ar",
            "16000",
            "-ac",
            "1",
            str(wav_path),
        ],
        capture_output=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr.decode("utf-8", errors="replace")

    valleys, bgm_ratio, pcm = build_voice_valley_index(wav_path)
    assert pcm is not None and len(pcm) > 100_000
    assert bgm_ratio >= 0.5
    # Verify the 3.0s-4.5s valley was found despite continuous BGM
    matched = [v for v in valleys if v.start <= 3.3 and v.end >= 4.2 and v.duration >= 1.0]
    assert matched, f"Expected valley around 3.0-4.5s under BGM, got {valleys}"


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg binary required")
def test_acoustic_6d_turn_clustering_separates_two_distinct_voices(tmp_path: Path):
    """Two alternating synthetic voices (110Hz vs 270Hz) with 0.6s valleys and zero >> markers."""
    wav_path = tmp_path / "two_voices.wav"
    # Speaker A: 110Hz + 220Hz harmonic (0-3s, 7.2-10.2s)
    # Speaker B: 270Hz + 1620Hz harmonic (3.6-6.6s, 10.8-13.8s)
    filter_complex = (
        "sine=frequency=110:duration=14,volume='if(between(t,0,3)+between(t,7.2,10.2),0.35,0)':eval=frame[a1];"
        "sine=frequency=330:duration=14,volume='if(between(t,0,3)+between(t,7.2,10.2),0.20,0)':eval=frame[a2];"
        "sine=frequency=270:duration=14,volume='if(between(t,3.6,6.6)+between(t,10.8,13.8),0.35,0)':eval=frame[b1];"
        "sine=frequency=1620:duration=14,volume='if(between(t,3.6,6.6)+between(t,10.8,13.8),0.20,0)':eval=frame[b2];"
        "[a1][a2][b1][b2]amix=inputs=4:normalize=0"
    )
    proc = subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            "-filter_complex",
            filter_complex,
            "-ar",
            "16000",
            "-ac",
            "1",
            str(wav_path),
        ],
        capture_output=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr.decode("utf-8", errors="replace")

    entries = [
        _entry(0.0, 3.0, "First speaker explains the architecture."),
        _entry(3.6, 6.6, "Second speaker responds with another perspective."),
        _entry(7.2, 10.2, "First speaker elaborates on the design details."),
        _entry(10.8, 13.8, "Second speaker adds the closing takeaway."),
    ]
    doc = build_discourse_document(entries, video_path=wav_path)
    assert len(doc.turns) >= 4
    speakers = [t.speaker_tag for t in doc.turns[:4]]
    assert speakers[0] in ("S1", "S2")
    assert speakers[0] != speakers[1]
    assert speakers[0] == speakers[2]
    assert speakers[1] == speakers[3]


# ---------------------------------------------------------------------------
# 5. Backchannel folding & 45s host preamble_question_turn detection
# ---------------------------------------------------------------------------
def test_backchannel_folding_preserves_macro_turn():
    entries = [
        _entry(0.0, 4.0, ">> I think AI will completely reshape medical diagnostics."),
        _entry(4.1, 4.5, ">> Yeah."),
        _entry(4.6, 9.5, ">> Especially in regions where specialist access is scarce."),
        _entry(9.6, 10.1, ">> Right."),
        _entry(10.2, 15.0, ">> Patients can get accurate triage in seconds."),
        _entry(15.6, 19.0, ">> Do you expect regulation to slow that down?"),
        _entry(19.5, 28.0, ">> Not when clinical outcomes are measurably better."),
    ]
    doc = build_discourse_document(entries)
    # Rows 0..4 should all belong to turn 0 (with rows 1 and 3 marked as backchannels)
    assert [r.turn_id for r in doc.rows[:5]] == [0, 0, 0, 0, 0]
    assert doc.rows[1].is_backchannel is True
    assert doc.rows[3].is_backchannel is True
    assert doc.turns[0].backchannel_count == 2
    assert doc.turns[0].role == "substantive_speech_turn"
    assert doc.turns[1].role == "question_turn"
    assert doc.turns[2].role == "substantive_speech_turn"


def test_preamble_question_turn_on_45s_host_setup_and_compact_formatting():
    entries = [
        # 46s host preamble setup ending in a double question (Sam Altman podcast shape)
        _entry(100.0, 110.0, ">> It seems like there is a very strong power law in enterprise usage."),
        _entry(110.0, 120.0, "The top companies are spending one percent of revenue on tokens."),
        _entry(120.0, 130.5, "Meanwhile the average corporation is spending less than zero point one percent."),
        _entry(130.5, 139.0, "Do you expect the power law to remain concentrated among super users?"),
        _entry(139.0, 146.0, "Do you expect it to become more diffused across every company?"),
        # Guest substantive answer after 1.1s pause
        _entry(147.1, 160.0, ">> I expect usage to increase dramatically for everybody over the next two years."),
        _entry(160.0, 175.0, "The real bottleneck is not distribution, it is the scale of our ambition."),
    ]
    doc = build_discourse_document(entries)
    assert len(doc.turns) == 2
    preamble_turn = doc.turns[0]
    answer_turn = doc.turns[1]

    assert preamble_turn.role == "preamble_question_turn"
    assert preamble_turn.has_question is True
    assert preamble_turn.question_row == 3
    assert answer_turn.role == "substantive_speech_turn"

    formatted = format_discourse_rows(doc)
    lines = formatted.splitlines()
    assert "[T0 S1 Q-SETUP]" in lines[0]
    assert "[p1.1s]" in lines[4]
    assert "[T1 S2 ANS]" in lines[5]
    # Continuation rows must not repeat the turn header
    assert "[T0" not in lines[1]


# ---------------------------------------------------------------------------
# 6. Five-genre classification (interview_qa, panel_debate, irl_stream, etc.)
# ---------------------------------------------------------------------------
def test_genre_classification_interview_qa():
    entries = [
        _entry(0.0, 6.0, ">> Why did you choose this musical direction?"),
        _entry(6.5, 42.0, ">> I wanted the album to feel honest and stripped down, without heavy studio polish."),
        _entry(43.0, 49.0, ">> How did touring change your perspective on the audience?"),
        _entry(49.5, 92.0, ">> Every city brings a different emotional rhythm, and you learn to listen back."),
        _entry(93.0, 99.0, ">> What are you working on next?"),
        _entry(99.5, 140.0, ">> We are writing a small acoustic series focused on storytelling."),
    ]
    doc = build_discourse_document(entries)
    assert doc.genre == "interview_qa"
    assert doc.envelope.safety_max_sec == 480.0


def test_genre_classification_panel_debate():
    # Two long host preambles + frequent backchannels + multi-host debate structure
    entries = [
        _entry(0.0, 12.0, ">> Look at the capital expenditure numbers across hyperscalers this quarter."),
        _entry(12.0, 24.0, "They are committing hundreds of billions into cluster infrastructure."),
        _entry(24.0, 32.0, "Do you think inference demand will justify that spend?"),
        _entry(33.0, 48.0, ">> Demand is already outstripping supply in every vertical we track."),
        _entry(48.2, 48.7, ">> Yeah."),
        _entry(48.8, 65.0, ">> We see enterprises doubling workloads every six months."),
        _entry(66.0, 78.0, ">> On the other hand, open weights models are compressing margins rapidly."),
        _entry(78.0, 90.0, "Developers can now run strong reasoning models on a single workstation."),
        _entry(90.0, 98.0, "How do frontier labs defend their moat in that world?"),
        _entry(99.0, 125.0, ">> By compounding research velocity and product integration."),
        _entry(125.2, 125.6, ">> Right."),
        _entry(125.8, 145.0, ">> Reliability and tool use matter far more than raw benchmark scores."),
    ]
    doc = build_discourse_document(entries)
    assert doc.genre == "panel_debate"
    assert doc.stats["preamble_question_count"] >= 2.0


def test_genre_classification_irl_stream():
    entries = []
    t = 0.0
    lines = [
        ">> Yo chat look at this street!",
        ">> Bro this crowd is insane!",
        ">> W chat we made it to Shanghai!",
        ">> Hold on y'all wait a second!",
        ">> Chat clip that right now!",
        ">> Bro where is the food stall?",
        ">> Yo let's go chat!",
        ">> Hit that sub button y'all!",
        ">> Bro this is crazy!",
        ">> W stream today chat!",
    ]
    for text in lines:
        entries.append(_entry(t, t + 2.2, text))
        t += 3.8  # 1.6s gaps + rapid short turns
    doc = build_discourse_document(entries)
    assert doc.genre == "irl_stream"
    assert doc.envelope.safety_max_sec == 360.0
    assert doc.envelope.sweet_spot_sec == (25.0, min(120.0, round(doc.total_sec, 1)))


def test_genre_classification_monologue_insight():
    entries = [
        _entry(0.0, 25.0, "Today we will break down how database write-ahead logs guarantee durability."),
        _entry(26.5, 55.0, "Every mutation is appended sequentially before touching the main B-tree pages."),
        _entry(56.5, 90.0, "If power fails mid-transaction, replay restores the exact committed state."),
        _entry(91.5, 130.0, "This single design pattern underpins almost every modern storage engine."),
    ]
    doc = build_discourse_document(entries)
    assert doc.genre == "monologue_insight"
    assert doc.language == "en"
