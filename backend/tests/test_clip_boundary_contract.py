"""TDD regression suite for v1.8.2 Phase 1B PR 2A: ClipBoundaryContract.

Covers all 6 required architectural scenarios:
1. Verified editorial_v2 clip with clean sentence boundaries -> zero drift, zero extra LLM calls.
2. Verified editorial_v2 clip whose plain-SRT end lands mid-sentence -> locally repaired to sentence end without LLM.
3. Plain SRT leading fragment trim + trailing sentence finish without blindly adding +2s into next sentence.
4. _fit_platform_limit() truncation re-checks boundary at sentence end instead of chopping mid-sentence.
5. Hard constraints (source_window / source_duration / neighbor_limits) never violated.
6. Insufficient evidence (no punctuation / no words / no silence) explicitly marked `boundary_evidence == "unverified"`.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from backend.services.studio import jobs, models
from backend.services.studio.boundary_contract import (
    recheck_trimmed_boundary,
    verify_and_repair_boundary,
)


def _srt_entry(start_s: float, end_s: float, text: str, words=None) -> dict:
    def _fmt(sec: float) -> str:
        ms = int(round(sec * 1000))
        h, ms = divmod(ms, 3_600_000)
        m, ms = divmod(ms, 60_000)
        s, ms = divmod(ms, 1000)
        return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"

    row = {"start_time": _fmt(start_s), "end_time": _fmt(end_s), "text": text}
    if words is not None:
        row["words"] = words
    return row


# ---------------------------------------------------------------------------
# 1. Verified editorial_v2 clean boundary -> zero drift, zero LLM calls
# ---------------------------------------------------------------------------

def test_1_editorial_v2_verified_clean_cut_has_zero_drift_and_no_llm_call(monkeypatch):
    entries = [
        _srt_entry(0.0, 5.0, "Intro before clip."),
        _srt_entry(5.0, 18.0, "Here is the complete first idea."),
        _srt_entry(18.0, 35.0, "And here is the clean closing conclusion."),
        _srt_entry(35.5, 42.0, "Next unrelated topic starts here."),
    ]
    monkeypatch.setattr("backend.services.publish_export._load_srt_entries", lambda _pid: entries)
    monkeypatch.setattr(
        jobs,
        "_complete_thought_bounds",
        lambda *_a, **_kw: (_ for _ in ()).throw(AssertionError("must not call _complete_thought_bounds")),
    )
    clips = [
        {
            "id": "c1",
            "start_time": "00:00:05,000",
            "end_time": "00:00:35,000",
            "generated_title": "Clean V2 Clip",
            "recommend_reason": "Complete thought",
            "final_score": 0.92,
            "editorial_v2": {"version": 2, "verified": True},
        }
    ]
    prefs = models.Preferences(goal="highlight", language="source", aspect="portrait")
    drafts = jobs._drafts_from_content_clips("p-v2-clean", clips, prefs, source_duration=60.0)
    assert len(drafts) == 1
    scene = drafts[0]["scenes"][0]
    assert scene["start"] == pytest.approx(5.0)
    assert scene["end"] == pytest.approx(35.0)
    assert drafts[0].get("boundary_evidence") == "verified_editorial"


# ---------------------------------------------------------------------------
# 2. Verified editorial_v2 with plain-SRT mid-sentence tail -> locally repaired
# ---------------------------------------------------------------------------

def test_2_editorial_v2_mid_sentence_plain_srt_tail_repaired_without_llm(monkeypatch):
    """Even when editorial_v2 marks verified=True, a plain-SRT mid-sentence cutoff is caught & extended to sentence end."""
    entries = [
        _srt_entry(5.0, 18.0, "We built this system from scratch."),
        _srt_entry(18.0, 29.0, "The real lesson is that you must never"),
        _srt_entry(29.0, 31.4, "ship without verifying the final sentence."),
        _srt_entry(31.8, 40.0, "Now let's move on to a completely new subject."),
    ]
    monkeypatch.setattr("backend.services.publish_export._load_srt_entries", lambda _pid: entries)
    monkeypatch.setattr(
        jobs,
        "_complete_thought_bounds",
        lambda *_a, **_kw: (_ for _ in ()).throw(AssertionError("must not call _complete_thought_bounds")),
    )
    clips = [
        {
            "id": "c2",
            "start_time": "00:00:05,000",
            "end_time": "00:00:29,000",
            "generated_title": "Mid-sentence V2 Clip",
            "recommend_reason": "Good point",
            "final_score": 0.90,
            "editorial_v2": {"version": 2, "verified": True},
        }
    ]
    prefs = models.Preferences(goal="highlight", language="source", aspect="portrait")
    drafts = jobs._drafts_from_content_clips("p-v2-mid", clips, prefs, source_duration=60.0)
    assert len(drafts) == 1
    scene = drafts[0]["scenes"][0]
    assert scene["start"] == pytest.approx(5.0)
    # Extended cleanly to 31.4s (sentence end), NOT left at 29.0s and NOT dragged into 31.8s!
    assert scene["end"] == pytest.approx(31.4, abs=0.05)
    assert scene["end"] < 31.8
    assert drafts[0].get("boundary_evidence") in ("srt_sentence", "audio_silence")


# ---------------------------------------------------------------------------
# 3. Plain SRT leading fragment trim + no blind +2s dragging next sentence
# ---------------------------------------------------------------------------

def test_3_plain_srt_leading_fragment_trimmed_and_tail_stops_before_next_sentence():
    entries = [
        _srt_entry(10.0, 12.4, "so that was the old problem. Here is the new insight."),
        _srt_entry(12.4, 15.0, "It changes everything we knew about caching"),
        _srt_entry(15.0, 16.5, "in distributed systems."),
        _srt_entry(16.7, 20.0, ">> Now tell me about your childhood."),
    ]
    # Start lands mid-cue at 10.6s (inside the old fragment); end stops mid-sentence at 15.0s
    res = verify_and_repair_boundary(
        10.6,
        15.0,
        entries,
        silences=[(16.52, 16.68)],
        source_duration=30.0,
    )
    # Start advances past "so that was the old problem." to "Here is the new insight."
    assert res.start > 11.0 and res.start < 12.4
    # End finishes at "in distributed systems." (~16.5-16.65), NEVER dragging into 16.7s next speaker!
    assert 16.45 <= res.end <= 16.68
    assert "leading_fragment" in res.defects
    assert "trailing_mid_sentence" in res.defects
    assert res.evidence in ("srt_sentence", "audio_silence")


# ---------------------------------------------------------------------------
# 4. _fit_platform_limit() re-checks trimmed boundary at sentence end
# ---------------------------------------------------------------------------

def test_4_fit_platform_limit_snaps_trimmed_end_to_sentence_end(monkeypatch):
    entries = [
        _srt_entry(0.0, 20.0, "First complete thought here."),
        _srt_entry(20.0, 42.0, "Second complete thought ends cleanly."),
        _srt_entry(42.0, 56.0, "Third sentence starts here and keeps going without"),
        _srt_entry(56.0, 65.0, "finishing until sixty five seconds."),
    ]
    monkeypatch.setattr("backend.services.publish_export._load_srt_entries", lambda _pid: entries)
    draft = {
        "id": "d1",
        "title": "Long clip",
        "scenes": [{"id": "s1", "start": 0.0, "end": 65.0}],
    }
    strategy = SimpleNamespace(max_duration_sec=59.0)
    trimmed_draft, limit = jobs._fit_platform_limit("p-limit", draft, strategy)
    assert limit == 59.0
    # Old code snapped to 56.0 (mid-sentence "without"); new contract snaps to 42.0 (sentence end)!
    assert trimmed_draft["scenes"][0]["end"] == pytest.approx(42.0)
    assert trimmed_draft.get("boundary_evidence") == "srt_sentence"


# ---------------------------------------------------------------------------
# 5. Hard constraints (source_window / source_duration) never violated
# ---------------------------------------------------------------------------

def test_5_hard_source_window_constraint_never_violated():
    entries = [
        _srt_entry(10.0, 18.0, "This sentence starts inside window and continues"),
        _srt_entry(18.0, 24.0, "past the user source window boundary."),
    ]
    res = verify_and_repair_boundary(
        10.0,
        18.0,
        entries,
        source_duration=30.0,
        source_window=(10.0, 20.0),
    )
    assert res.start >= 10.0
    assert res.end <= 20.0


# ---------------------------------------------------------------------------
# 6. Insufficient evidence honestly marked `unverified` (never fake-passed)
# ---------------------------------------------------------------------------

def test_6_insufficient_evidence_marked_unverified_without_blocking():
    # Unpunctuated ASR with no pauses and no silences
    entries = [
        _srt_entry(0.0, 5.0, "just some unpunctuated words running continuously"),
        _srt_entry(5.0, 10.0, "into the next line without any pause or punctuation"),
    ]
    res = verify_and_repair_boundary(0.0, 5.0, entries, silences=None, source_duration=20.0)
    assert res.evidence == "unverified"
    assert res.end == pytest.approx(5.0)
    assert "no_evidence" in res.defects

    # Also test recheck_trimmed_boundary when forced to chop mid-unpunctuated-run
    trimmed = recheck_trimmed_boundary(0.0, 4.0, entries)
    assert trimmed.end <= 4.0
    assert trimmed.evidence == "unverified"
