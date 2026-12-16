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


def test_director_preserves_travel_over_time():
    import pytest

    from backend.services.studio.automotion.scene_edit import camera_pose

    long = [Shot(0, 4)]

    def compile_move(**kwargs):
        move = Edit(
            shot=0,
            **why,
            start=(0.1, 0.8),
            end=(0.9, 0.3),
            scale=1.2,
            landing=(0.5, 0.5),
            **kwargs,
        )
        proposal = Board(story="follow", beats=[Beat(shot=0, **why, camera=move)])
        return compile_board(proposal, long, {0})[0].edits[0]

    e = compile_move()
    assert camera_pose(e, 0) == (1, 0, 0)
    assert camera_pose(e, 0.5)[0] == pytest.approx(1.1)
    assert camera_pose(e, 1)[0] == 1.2
    hold = compile_move(travel={"start_scale": 1.4, "depart": 0.15, "arrive": 0.85})
    assert camera_pose(hold, 0.14) == camera_pose(hold, 0)
    assert camera_pose(hold, 0.9) == camera_pose(hold, 1)
    assert camera_pose(hold, 0)[0] > camera_pose(hold, 1)[0]
    for i in range(101):
        z, x, y = camera_pose(hold, i / 100)
        assert 1 - z - 1e-8 <= x <= 0 and 1 - z - 1e-8 <= y <= 0


def test_director_constraints():
    import pytest
    from pydantic import ValidationError

    from backend.services.studio.automotion.scene_edit import Travel, camera_pose

    with pytest.raises(ValidationError):
        Travel(start_scale=1, depart=0.49, arrive=0.51)
    move = camera.model_copy(update={"scale": 1, "travel": Travel(start_scale=1.6)})
    result = compile_board(
        Board(story="pull", beats=[Beat(shot=1, **why, camera=move)]), shots, {1}
    )[0]
    e = result.edits[0]
    assert camera_pose(e, 1) == (1, 0, 0)
    assert 1 < camera_pose(e, 0)[0] < 1.6
