from backend.services.studio.automotion.board import (
    Beat,
    Board,
    compile_board,
    direct_board,
    subtract,
)
from backend.services.studio.automotion.direction import Shot
from backend.services.studio.automotion.scene_edit import Edit, Pair

shots = [Shot(0, 3), Shot(3, 6), Shot(6, 9)]
why = {"evidence": "rim", "purpose": "trace"}
camera = Edit(
    shot=1,
    **why,
    start=(0.3, 0.4),
    end=(0.4, 0.6),
    scale=1.3,
    landing=(0.5, 0.5),
    join="up",
)
pair = Pair(prior=0, current=2, prior_y=0.3, current_y=0.6, share=0.4, reason="compare")
drawing = {
    "material": "pigment",
    "layers": [
        {
            "path": [[0, 0], [0.1, 0], [0, 0.1]],
            "ink": "#AABBAA",
            "width": 0,
            "keys": [[u, 0.4, 0.4, 1, 0, 1, 1] for u in (0.1, 0.9)],
        }
    ],
}
board = Board(
    story="assemble",
    beats=[
        Beat(shot=0, **why, drawing=drawing),
        Beat(shot=1, **why, camera=camera),
        Beat(shot=2, **why, compare=pair),
    ],
)


def test_one_timeline():
    reel, score = compile_board(board, shots, {0, 1, 2})
    assert reel.edits[0].join == "cut"
    assert reel.pairs == [pair]
    assert score.passages[0].layers[0].keys[-1][0] == 2.7
    reel, score = subtract(reel, score, {0, 2})
    assert not score.passages and not reel.pairs and reel.edits[0].join == "cut"


def test_unseen_and_protected():
    reel, score = compile_board(board, shots, {1, 2})
    assert not reel.pairs and not score.passages and reel.edits[0].join == "cut"
    reel, score = compile_board(board, shots, {0, 1, 2}, cuts=[1], reserved=[(4, 5)])
    assert not reel.edits and not reel.pairs and not score.passages


def test_conflicts_and_wrong_id():
    bad = Board(
        story="x",
        beats=[
            Beat(shot=0, camera=camera, **why),
            Beat(shot=1, camera=camera, drawing=drawing, **why),
        ],
    )
    reel, score = compile_board(bad, shots, {0, 1})
    assert not reel.edits and not score.passages


def test_burned_never_sends():
    director, report = direct_board(
        None,
        shots,
        [],
        burned=True,
        cuts=[],
        reserved=[],
        call=lambda _: 1 / 0,
        proof=True,
    )
    assert not director.active and report["verdict"] is None


def test_review_can_only_remove_existing_edits(monkeypatch):
    import pytest

    from backend.services.studio.automotion import board as api
    from backend.services.studio.automotion import scene_edit

    monkeypatch.setattr(scene_edit, "shot_sheets", lambda *_: ([], [[0], [1], [2]]))
    requested = Board(story="link", beats=board.beats[1:])

    def run(i):
        monkeypatch.setattr(
            api,
            "review",
            lambda *_: api.Verdict(reject=[api.Rejection(shot=i, reason="occluded")]),
        )
        return direct_board(
            None,
            shots,
            [],
            burned=False,
            cuts=[],
            reserved=[],
            call=lambda _: requested.model_dump(),
            proof=True,
        )

    director, report = run(2)
    assert report["before"] == [1, 2] and director.active == {1}
    with pytest.raises(ValueError, match="unknown edit"):
        run(0)
