import pytest

from backend.services.studio.automotion.short_story import plan_short
from backend.services.studio.models import Draft


def plan(first=2, last=5, anchor=4):
    rows = [
        {"index": i, "start": i * 8, "end": i * 8 + 8, "text": f"row {i}"}
        for i in range(12)
    ]
    proposal = {
        "headline": "One decision",
        "beats": [
            {
                "first": first,
                "last": 3,
                "anchor": 3,
                "label": "setup",
                "insight": "question",
            },
            {
                "first": 4,
                "last": last,
                "anchor": anchor,
                "label": "answer",
                "insight": "reply",
            },
        ],
    }
    return rows, proposal


def test_across_candidate_end():
    rows, proposal = plan()
    rows[4]["start"] -= 0.1

    def call(data):
        assert "row 10" not in data[0]["text"]
        return proposal

    draft, track = plan_short(rows, 16, 40, call=call, draft_id="test")
    assert Draft.model_validate_json(draft.model_dump_json()) == draft
    assert draft.scenes[0].end == draft.scenes[1].start == 32
    assert draft.scenes[1].end == 48 and draft.scenes[1].evidence == "row 4 row 5"
    assert track[1]["anchor_start"] == 16 and track[1]["anchor_end"] == 24
    assert track[1]["end"] == 32


@pytest.mark.parametrize(
    "change", [{"first": 3}, {"last": 10}, {"anchor": 3}, {"last": 2}]
)
def test_refuse_invalid_ranges(change):
    rows, p = plan()
    p["beats"][1].update(change)
    with pytest.raises(ValueError):
        plan_short(rows, 16, 40, call=lambda _: p, draft_id="x")


def test_missing_row_no_request():
    rows, _ = plan()
    rows.pop(3)
    with pytest.raises(ValueError):
        plan_short(rows, 16, 40, call=lambda _: pytest.fail("sent"), draft_id="x")


def test_stays_on_topic_window():
    rows, p = plan()
    with pytest.raises(ValueError):
        plan_short(rows, 28, 33, call=lambda _: p, draft_id="x")


def test_duration_limit_is_inclusive():
    rows, p = plan(last=7)
    _, track = plan_short(rows, 16, 40, call=lambda _: p, draft_id="x")
    assert track[-1]["end"] == 48
    rows[7]["end"] += 0.1
    rows[8]["start"] += 0.1
    with pytest.raises(ValueError, match="Duration"):
        plan_short(rows, 16, 41, call=lambda _: p, draft_id="x")
