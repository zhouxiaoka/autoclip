"""TDD regression tests for cross-cut subtitle boundary word trimming (Bad Case #3).

Verifies that when a clip cut starts or ends mid-cue, words spoken outside the
cut window do not leak into exported SRT (`slice_srt`) or Studio packaging
(`draft_lines`).
"""
from __future__ import annotations

from backend.services.publish_export import slice_srt
from backend.services.studio.packaging import draft_lines


def _nate_soares_entry() -> dict:
    """Exact Customer #0 Bad Case #3 repro cue from the Nate Soares interview."""
    return {
        "start_time": "00:04:44,990",
        "end_time": "00:04:46,980",
        "text": "I'll be like I think if we don't change",
    }


def test_slice_srt_trims_head_prefix_leak_nate_soares():
    entries = [_nate_soares_entry()]
    # Cut starts at 285.62s (0.63s / 31.7% into the 1.99s cue)
    srt = slice_srt(entries, start=285.62, end=290.0)
    assert "I'll be like" not in srt
    assert "I think if we don't change" in srt


def test_slice_srt_with_line_limit_trims_head_prefix_leak():
    entries = [_nate_soares_entry()]
    srt = slice_srt(entries, start=285.62, end=290.0, line_limit=24)
    assert "I'll be like" not in srt
    assert "I think" in srt


def test_draft_lines_trims_head_prefix_leak_nate_soares():
    entries = [_nate_soares_entry()]
    scenes = [{"start": 285.62, "end": 290.0}]
    rows = draft_lines(entries, scenes)
    assert len(rows) == 1
    assert rows[0]["text"].startswith("I think")
    assert "I'll be like" not in rows[0]["text"]
    assert abs(rows[0]["start"] - 285.62) < 1e-6


def test_tail_cross_cut_trims_trailing_words_at_word_boundary():
    entries = [
        {
            "start_time": "00:00:10,000",
            "end_time": "00:00:13,000",
            "text": "We should ship the fix before anyone hits this bug again",
        }
    ]
    # Cut ends at 11.80s (1.20s / 40% cut from tail)
    srt = slice_srt(entries, start=9.0, end=11.80)
    rows = draft_lines(entries, [{"start": 9.0, "end": 11.80}])
    assert "bug again" not in srt
    assert "We should ship" in srt
    assert len(rows) == 1
    assert rows[0]["text"].startswith("We should ship")
    assert "bug again" not in rows[0]["text"]


def test_word_level_timestamps_filter_precisely():
    entry = {
        "start_time": "00:04:44,990",
        "end_time": "00:04:46,980",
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
    }
    srt = slice_srt([entry], start=285.62, end=290.0)
    rows = draft_lines([entry], [{"start": 285.62, "end": 290.0}])
    assert "I'll be like" not in srt
    assert "I think if we don't change" in srt
    assert len(rows) == 1
    assert rows[0]["text"] == "I think if we don't change"


def test_sub_threshold_head_and_tail_cuts_leave_text_untouched():
    entry = {
        "start_time": "00:00:10,000",
        "end_time": "00:00:13,000",
        "text": "Keep this whole sentence intact without trimming",
    }
    # Head cut = 0.20s (< 0.25s), tail cut = 0.30s (< 0.35s)
    srt = slice_srt([entry], start=10.20, end=12.70)
    rows = draft_lines([entry], [{"start": 10.20, "end": 12.70}])
    assert "Keep this whole sentence intact without trimming" in srt
    assert len(rows) == 1
    assert rows[0]["text"] == "Keep this whole sentence intact without trimming"


def test_cjk_cross_cut_trims_cleanly_without_orphan_punctuation():
    entry = {
        "start_time": "00:00:20,000",
        "end_time": "00:00:24,000",
        "text": "其实我一直觉得，这个问题没有那么简单，我们必须认真对待。",
    }
    # Cut starts at 21.2s (1.2s / 30% cut from head, near the first comma)
    srt = slice_srt([entry], start=21.2, end=25.0)
    rows = draft_lines([entry], [{"start": 21.2, "end": 25.0}])
    assert "其实我一直" not in srt
    assert "我们必须认真对待" in srt
    assert len(rows) == 1
    assert not rows[0]["text"].startswith(("，", "。", "、", ","))
    assert "我们必须认真对待" in rows[0]["text"]


def test_short_two_word_cue_preserved_without_word_timestamps():
    entry = {
        "start_time": "00:00:00,000",
        "end_time": "00:00:01,000",
        "text": "Manual caption",
    }
    srt = slice_srt([entry], start=0.0, end=0.4)
    rows = draft_lines([entry], [{"start": 0.0, "end": 0.4}])
    assert "Manual caption" in srt
    assert len(rows) == 1
    assert rows[0]["text"] == "Manual caption"
