"""Unit & integration tests for the unified SpeechUnit kernel:
- Customer #0 Case 05: cross-cut subtitle boundary trimming across overlay_fill, draft_lines, slice_srt
- Customer #0 Case 08: English phrase-level caption paging on street / editorial / news / cinema (CJK unchanged)
- Codex P0: ClipBoundaryContract verification & _fit_platform_limit sentence-end capping
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from backend.services.publish_export import slice_srt
from backend.services.studio import jobs, overlay_fill
from backend.services.studio.models import Scene
from backend.services.studio.packaging import draft_lines
from backend.services.studio.speech_unit import (
    trim_cue_to_scenes,
    trim_cue_to_window,
    verify_clip_boundary,
)


# ---------------------------------------------------------------------------
# 1. Customer #0 Case 05: Cross-cut subtitle boundary trimming
# ---------------------------------------------------------------------------

def test_case05_overlay_fill_trims_nate_soares_head_prefix_without_words():
    """Exact Case 05 repro: SRT #155 284.99-286.98 cut at 285.62 must drop 'I'll be like' on HTML overlays."""
    cues = [
        {
            "start": 284.99,
            "end": 286.98,
            "text": "I'll be like I think if we don't change",
        },
        {
            "start": 287.05,
            "end": 289.80,
            "text": "the trajectory right now, we're going to regret it.",
        },
    ]
    scenes = [Scene(id="s1", label="s1", start=285.62, end=290.0)]
    for tpl in ("street", "editorial", "cinema"):
        fill = overlay_fill.build_fill(
            {
                "template": tpl,
                "audience_language": "en",
                "source_language": "en",
                "captions_enabled": True,
                "cues": cues,
                "title_lines": ["Nate Soares"],
            },
            duration=4.38,
            fps=30,
            template=tpl,
            scenes=scenes,
            subtitle_mode="single",
        )
        moments = fill.get("moments") or []
        assert moments, f"{tpl}: expected non-empty moments"
        first_text = " ".join(seg.get("s", "") for seg in (moments[0].get("zh") or [])).strip()
        assert "I'll be like" not in first_text, f"{tpl} leaked pre-cut words: {first_text!r}"
        assert first_text.startswith("I think"), f"{tpl} unexpected first caption: {first_text!r}"


def test_case05_overlay_fill_prefers_word_timestamps_when_present():
    cues = [
        {
            "start": 284.99,
            "end": 286.98,
            "text": "I'll be like I think if we don't change",
            "words": [
                {"word": "I'll", "start": 284.99, "end": 285.20},
                {"word": "be", "start": 285.21, "end": 285.38},
                {"word": "like", "start": 285.39, "end": 285.60},
                {"word": "I", "start": 285.63, "end": 285.75},
                {"word": "think", "start": 285.76, "end": 286.02},
                {"word": "if", "start": 286.03, "end": 286.18},
                {"word": "we", "start": 286.19, "end": 286.35},
                {"word": "don't", "start": 286.36, "end": 286.65},
                {"word": "change", "start": 286.66, "end": 286.98},
            ],
        },
    ]
    scenes = [Scene(id="s1", label="s1", start=285.62, end=290.0)]
    fill = overlay_fill.build_fill(
        {
            "template": "street",
            "audience_language": "en",
            "source_language": "en",
            "captions_enabled": True,
            "cues": cues,
            "title_lines": ["Nate Soares"],
        },
        duration=4.38,
        fps=30,
        template="street",
        scenes=scenes,
        subtitle_mode="single",
    )
    first_text = " ".join(seg.get("s", "") for seg in (fill["moments"][0].get("zh") or [])).strip()
    assert first_text == "I think if we don't change"


def test_case05_tail_cross_cut_and_tiny_sliver_skipped():
    # Tail cross-cut trims trailing words
    trimmed, lo, hi = trim_cue_to_scenes(
        "We should ship the fix before anyone hits this bug again",
        10.0,
        13.0,
        [Scene(id="s1", label="s1", start=9.0, end=11.8)],
    )
    assert trimmed.startswith("We should ship")
    assert "bug again" not in trimmed
    assert lo == pytest.approx(10.0)
    assert hi == pytest.approx(11.8)

    # Tiny overlap (< 0.12s) returns empty string and is skipped
    sliver = trim_cue_to_window(
        "Previous speaker finishing a sentence",
        9.0,
        10.08,
        10.0,
        20.0,
    )
    assert sliver == ""

    # Non-crossing cue is completely untouched
    untouched, ulo, uhi = trim_cue_to_scenes(
        "Completely inside the scene window",
        12.0,
        14.0,
        [Scene(id="s1", label="s1", start=10.0, end=20.0)],
    )
    assert untouched == "Completely inside the scene window"
    assert (ulo, uhi) == (12.0, 14.0)


def test_case05_draft_lines_and_slice_srt_skip_tiny_head_sliver():
    entries = [
        {
            "start_time": "00:00:08,000",
            "end_time": "00:00:10,080",
            "text": "Previous topic ending right before the cut",
        },
        {
            "start_time": "00:00:10,150",
            "end_time": "00:00:12,500",
            "text": "New topic begins cleanly here.",
        },
    ]
    rows = draft_lines(entries, [{"start": 10.0, "end": 15.0}])
    assert [r["text"] for r in rows] == ["New topic begins cleanly here."]

    srt = slice_srt(entries, start=10.0, end=15.0)
    assert "Previous topic" not in srt
    assert "New topic begins cleanly here." in srt


# ---------------------------------------------------------------------------
# 2. Customer #0 Case 08: Street & multi-template English phrase-level paging
# ---------------------------------------------------------------------------

def _rendered_screens(fill: dict, template: str) -> list[str]:
    """Extract the actual per-screen caption strings shown by the template renderer."""
    out: list[str] = []
    for m in fill.get("moments") or []:
        zh = m.get("zh") or []
        if template == "street":
            # street/template.js renders one phrase item from moment.zh at a time
            for seg in zh:
                s = str(seg.get("s") or "").strip()
                if s:
                    out.append(s)
        else:
            joined = " ".join(str(seg.get("s") or "").strip() for seg in zh if str(seg.get("s") or "").strip()).strip()
            if joined:
                out.append(joined)
    return out


def test_case08_street_english_captions_use_readable_phrase_budget():
    """Exact Case 08 repro: Dario/Nate English transcript on `street` must NOT fragment into 2-3 word flashes."""
    cues = [
        {
            "start": 0.0,
            "end": 5.5,
            "text": "For me, I would say that I have always had this feeling that if you try to give a balanced view,",
        },
        {
            "start": 5.6,
            "end": 10.2,
            "text": "people on both sides assume you are secretly arguing against their position.",
        },
    ]
    scenes = [Scene(id="s1", label="s1", start=0.0, end=10.5)]
    for tpl in ("street", "editorial", "news", "cinema"):
        fill = overlay_fill.build_fill(
            {
                "template": tpl,
                "audience_language": "en",
                "source_language": "en",
                "captions_enabled": True,
                "cues": cues,
                "title_lines": ["Balanced View"],
            },
            duration=10.5,
            fps=30,
            template=tpl,
            scenes=scenes,
            subtitle_mode="single",
        )
        screens = _rendered_screens(fill, tpl)
        assert screens, f"{tpl}: expected non-empty screens"
        word_counts = [len(s.split()) for s in screens]
        # No 1-2 word orphan flashes like "For me"
        assert not any(w <= 2 for w in word_counts), f"{tpl} flashed tiny <=2-word fragment: {screens}"
        # Readable phrase-level budget (~6-10 words per screen, never chopped into 3-word slivers)
        assert max(word_counts) >= 6, f"{tpl} screens too short ({word_counts}): {screens}"
        assert sum(word_counts) / len(word_counts) >= 5.0, f"{tpl} average words/screen too low ({word_counts}): {screens}"
        # Total screens stays compact (<= 6 for 31 words)
        assert len(screens) <= 6, f"{tpl} over-fragmented into {len(screens)} screens: {screens}"


def test_case08_chinese_street_and_editorial_pacing_unchanged():
    cues = [
        {
            "start": 0.0,
            "end": 4.5,
            "text": "我们不需要把车彻底停下来，而是需要装上方向盘和刹车系统。",
        },
    ]
    scenes = [Scene(id="s1", label="s1", start=0.0, end=4.8)]
    for tpl, min_screens in (("editorial", 3), ("street", 2)):
        fill = overlay_fill.build_fill(
            {
                "template": tpl,
                "audience_language": "zh",
                "source_language": "zh",
                "captions_enabled": True,
                "cues": cues,
                "title_lines": ["AI 治理"],
            },
            duration=4.8,
            fps=30,
            template=tpl,
            scenes=scenes,
            subtitle_mode="single",
        )
        screens = _rendered_screens(fill, tpl)
        assert len(screens) >= min_screens, f"{tpl} Chinese pacing regressed: {screens}"


# ---------------------------------------------------------------------------
# 3. Codex P0: ClipBoundaryContract & _fit_platform_limit
# ---------------------------------------------------------------------------

def test_verify_clip_boundary_contract_states():
    rows = [
        (0.0, 4.0, "First complete sentence ends here."),
        (4.2, 8.5, "Second thought begins and continues"),
        (8.6, 12.0, "until it finishes cleanly here."),
        (12.5, 16.0, "Third sentence opens a new point."),
    ]

    # 1. Pre-verified editorial_v2 cut stays exact with zero drift
    pre = verify_clip_boundary(4.2, 12.0, rows, pre_verified=True)
    assert pre.status == "verified"
    assert pre.reason == "pre_verified"
    assert (pre.start, pre.end) == (4.2, 12.0)

    # 2. Intact boundaries stay exact and verified
    intact = verify_clip_boundary(4.2, 12.0, rows)
    assert intact.status == "verified"
    assert (intact.start, intact.end) == (4.2, 12.0)

    # 3. Broken mid-sentence end snaps locally to sentence boundary (with optional breath pad before next row)
    broken = verify_clip_boundary(4.2, 8.5, rows)
    assert broken.status == "adjusted"
    assert 12.0 <= broken.end <= 12.5

    # 4. Missing transcript evidence degrades explicitly to unverified (never blocks)
    unver = verify_clip_boundary(10.0, 45.0, [])
    assert unver.status == "unverified"
    assert unver.reason == "insufficient_transcript_evidence"
    assert (unver.start, unver.end) == (10.0, 45.0)


def test_fit_platform_limit_prefers_complete_sentence_end(monkeypatch):
    """YouTube Shorts 60s cap must cut at the last complete sentence (55.0s), not a mid-clause row (58.8s)."""
    entries = [
        {"start_time": "00:00:00,000", "end_time": "00:00:55,000", "text": "Here is the complete argument."},
        {"start_time": "00:00:55,200", "end_time": "00:00:58,800", "text": "And another thing I want to mention is"},
        {"start_time": "00:00:58,900", "end_time": "00:01:04,000", "text": "something that finishes after sixty seconds."},
    ]
    from backend.services import publish_export

    monkeypatch.setattr(publish_export, "_load_srt_entries", lambda _pid: entries)
    draft = {"id": "d1", "scenes": [{"start": 0.0, "end": 64.0}]}
    strategy = SimpleNamespace(max_duration_sec=60)
    trimmed, cap = jobs._fit_platform_limit("proj-shorts", draft, strategy)
    assert cap == 60
    assert trimmed["scenes"][0]["end"] == pytest.approx(55.0, abs=0.05)
