import pytest

from backend.services.studio.automotion import evidence as ev
from backend.services.studio.automotion.graphics import diagram


def fixture():
    rows = [
        {"index": i, "start": 6 * i, "end": 6 * i + 6, "text": f"wheel mechanism {i}"}
        for i in range(15)
    ]
    beats = [
        {"first": i, "last": i + 1, "anchor": i, "label": "steps", "insight": "wheel"}
        for i in (1, 3)
    ]
    draft, track = ev.discover(
        rows, call=lambda _: {"headline": "wheel", "beats": beats}, draft_id="test"
    )
    found = ev.retrieve(rows, draft, 90)
    mark = {
        "kind": "dot",
        "points": [[30, 60]],
        "size": 12,
        "move": [100, 0],
        "color": "mint",
        "at": 0,
    }
    panels = [
        {"scene": s.id, "reason": "motion", "marks": [mark]} for s in draft.scenes
    ]
    panels[0].update(insert=0, why="wheel")
    return rows, draft, track, found, {"panels": panels}


def test_source_cutaway_and_raster():
    _rows, draft, track, found, obj = fixture()
    art, ins = ev.compile_art(draft, track, found, obj)
    assert ins and all(x["start"] >= 31 or x["start"] + 2.4 <= 5 for x in found)
    assert (
        diagram(art.panels[0], 0.3).tobytes() != diagram(art.panels[0], 0.85).tobytes()
    )


@pytest.mark.parametrize("row", [None, 2, 4, 999])
def test_verify_only_within_spoken_range(monkeypatch, row):
    rows, draft, track, found, obj = fixture()
    _, ins = ev.compile_art(draft, track, found, obj)
    monkeypatch.setattr(ev, "sheets", lambda *_: [])
    keep, _log = ev.align(
        None, rows, draft, track, ins, lambda _: {"row": row, "reason": "contrast"}
    )
    assert bool(keep) == (row == 2)
    if keep:
        assert 6 <= keep[0]["output"] <= 9.6


@pytest.mark.parametrize(
    "change",
    [
        {"insert": 100},
        {"scene": "missing"},
        {"marks": []},
        {"insert": -1},
        {"why": None},
    ],
)
def test_invalid_insert(change):
    _, d, t, f, a = fixture()
    a["panels"][0].update(change)
    with pytest.raises(ValueError):
        ev.compile_art(d, t, f, a)


def test_canvas_escape():
    _, d, t, f, a = fixture()
    a["panels"][0]["marks"][0]["move"] = [700, 0]
    with pytest.raises(ValueError):
        ev.compile_art(d, t, f, a)


def test_repeated_source():
    _, d, t, f, a = fixture()
    f[0]["start"] = d.scenes[0].start
    with pytest.raises(ValueError):
        ev.compile_art(d, t, f, a)


@pytest.mark.parametrize("span,expected", [(1.94, True), (0.7, False)])
def test_short_verified_row(monkeypatch, span, expected):
    rows, d, t, f, a = fixture()
    _, ins = ev.compile_art(d, t, f, a)
    row = next(r for r in rows if r["index"] == 2)
    row["end"] = row["start"] + span
    monkeypatch.setattr(ev, "sheets", lambda *_: [])
    keep, _ = ev.align(
        None, rows, d, t, ins, lambda _: {"row": 2, "reason": "closer view"}
    )
    assert bool(keep) == expected
    if keep:
        e = keep[0]
        assert e["duration"] <= span
        assert e["output"] + e["duration"] <= row["end"] - d.scenes[0].start + 0.001
        assert (
            ins[0]["source"]
            <= e["source"]
            <= ins[0]["source"] + 2.4 - e["duration"] + 0.001
        )
