import pytest
from PIL import Image
from pydantic import ValidationError

from backend.services.studio.automotion.director_schema import Design


def scene(**options):
    return Design(
        shots=[
            {
                "in": 0,
                "out": 3,
                "target": [0, 0, 0],
                "camera": [[0, 0, 5], [4, 0, 2]],
                "objects": [
                    {
                        "shape": "box",
                        "size": [1, 1, 1],
                        "pos": [0, 0, 0],
                        "color": "#445566",
                        "finish": "glass",
                    }
                ],
                **options,
            }
        ]
    )


def test_exit_is_bounded_and_preserves_caption_alpha():
    plan = scene(via=[2, 1, 5], exit={"axis": [1, 0], "tiles": [4, 3]}).scene(4)
    from backend.services.studio.automotion.reveal import reveal

    field = plan["shots"][0]["exit"]
    layer = Image.new("RGBA", (288, 512), (10, 20, 30, 255))
    layer.paste((0, 0, 0, 0), (0, 332, 288, 512))
    assert reveal(layer.copy(), field, 0.25).tobytes() == layer.tobytes()
    middle = reveal(layer.copy(), field, 0.86)
    assert middle.getpixel((24, 172))[3] < middle.getpixel((250, 172))[3]
    assert middle.getchannel("A").crop((0, 332, 288, 512)).getbbox() is None
    assert reveal(layer.copy(), field, 1).getchannel("A").getbbox() is None


@pytest.mark.parametrize(
    "invalid",
    [
        {"via": [0, 0, -3]},
        {"via": [-4, 0, -2]},
        {"exit": {"curve": 2}},
        {"exit": {"axis": [0, 0]}},
        {"exit": {"tiles": [2, 1000], "curve": 1}},
        {"exit": {"axis": [1, 0], "tail": 0.99}},
        {"exit": {"curve": 0.4, "shader": "file"}},
    ],
)
def test_invalid_arc_cannot_reach_renderer(invalid):
    with pytest.raises(ValidationError):
        scene(**invalid)


@pytest.mark.parametrize(
    "axis,tiles",
    [([0, 1], [2, 6]), ([-1, 0], [3, 1]), ([0, 0], [2, 2]), ([1, 1], [1, 1])],
)
def test_panel_projection_has_consistent_endpoints(axis, tiles):
    from backend.services.studio.automotion.reveal import reveal

    field = scene(exit={"axis": axis, "curve": 0.5, "tiles": tiles, "tail": 0.4}).scene(
        4
    )["shots"][0]["exit"]
    image = Image.new("RGBA", (180, 320), (117, 167, 205, 255))
    image.paste((0, 0, 0, 0), (0, 215, 180, 320))
    frame = reveal(image.copy(), field, 0.8)
    assert frame.size == image.size
    assert frame.getchannel("A").crop((0, 215, 180, 320)).getbbox() is None
    assert frame.tobytes() != image.tobytes()
    assert reveal(image.copy(), field, 1).getchannel("A").getbbox() is None


def test_only_opening_can_preview_a_later_detail_within_this_clip():
    insert = {
        "in": 0,
        "out": 2,
        "at": 4.5,
        "detail": [0.5, 0.5, 0.4],
        "why": "preview texture",
    }
    design = Design(opening=insert, shots=[])
    assert design.scene(6)["shots"][0]["at"] == 4.5
    with pytest.raises(ValueError):
        design.scene(4)
    with pytest.raises(ValidationError):
        Design(opening={**insert, "in": 1}, shots=[])
    with pytest.raises(ValidationError):
        Design(opening=insert, shots=[{**insert, "in": 1, "at": 1.5}])


def test_single_waypoint_is_unwrapped_and_still_validated():
    assert scene(via=[[3, 2, 4]]).scene(4)["shots"][0]["via"] == [3, 2, 4]
    with pytest.raises(ValidationError):
        scene(via=[[0, 0, -3]])


def continuation(start, **changes):
    return {
        "in": start,
        "out": start + 3,
        "carry": True,
        "eye": [3, 1, 4],
        "why": "uncover the core",
        **changes,
    }


def test_physical_history_survives_roundtrip_and_review_cut():
    from backend.services.studio.automotion.beta import _runs

    first = scene().scene(3)["shots"][0]
    first["objects"][0].update(to=[1, 2, 3], grow=[2, 3, 4], turn=[0, 30, 0], delay=0.3)
    beats = [
        first,
        continuation(3, changes=[{"index": 0, "to": [4, 5, 6]}]),
        continuation(6),
    ]
    model = Design(shots=beats)
    assert model == Design.model_validate(model.scene(9))
    shots = model.scene(9)["shots"]
    second = shots[1]["objects"][0]
    assert second["pos"] == [1, 2, 3] and second["size"] == [2, 3, 4]
    assert second["rot"] == [0, 30, 0] and second["delay"] == 0
    assert shots[2]["objects"][0]["pos"] == [4, 5, 6]
    assert len(_runs(shots)) == 1
    assert len(_runs([shots[0], shots[2]])) == 2
    shots[0]["exit"] = {"curve": 1}
    assert len(_runs(shots)) == 2


def test_invalid_continuation_and_work_limits():
    first = scene().scene(3)["shots"][0]
    for changes in [
        [{"index": 1}],
        [{"index": 0}] * 2,
        [{"index": 0, "stop": 0.1, "delay": 0.2}],
    ]:
        with pytest.raises(ValidationError):
            Design(shots=[first, continuation(3, changes=changes)])
    with pytest.raises(ValidationError):
        Design(shots=[continuation(0)])
    with pytest.raises(ValidationError):
        Design(shots=[first, continuation(3, add=first["objects"] * 16)])
    with pytest.raises(ValidationError):
        Design(shots=[first] + [continuation(i * 3) for i in range(1, 11)])
    with pytest.raises(ValidationError):
        Design(
            shots=[first] + [continuation(i * 6, out=i * 6 + 5.5) for i in range(1, 8)]
        )


@pytest.mark.parametrize(
    "shape,params",
    [
        (
            "loft",
            {
                "sections": [
                    [-0.5, 0.8, 0.9, 0, 0],
                    [0, 1, 1, 0, 0],
                    [0.5, 0.65, 0.3, 0.1, 0],
                ],
                "power": 12,
            },
        ),
        (
            "sweep",
            {"path": [[0, 0, 0], [0, 1, 0], [0.2, 1, 0.1], [1, 1, 0]], "radius": 0.03},
        ),
    ],
)
def test_custom_solid_inherits_profile(shape, params):
    import numpy as np

    from backend.services.studio.automotion.profile_mesh import custom_mesh

    first = scene().scene(3)["shots"][0]
    first["objects"][0].update(shape=shape, **params)
    shots = Design(shots=[first, continuation(3)]).scene(6)["shots"]
    a, b = [custom_mesh(s["objects"][0]) for s in shots]
    np.testing.assert_array_equal(a, b)
    assert np.isfinite(a).all()
    assert a.shape[1] == 6 and len(a) % 3 == 0
    np.testing.assert_allclose(np.linalg.norm(a[:, 3:], axis=1), 1, atol=1e-5)


@pytest.mark.parametrize(
    "bad",
    [
        {"shape": "sweep", "path": [[0, 0, 0]] * 2, "radius": 0.01},
        {"shape": "loft", "sections": [[0, 1, 1, 0, 0]] * 2},
        {"shape": "loft", "sections": [[0, 1, 1, 0, 0], [1, -1, 1, 0, 0]]},
        {"shape": "sweep", "path": [[i, 0, 0] for i in range(13)], "radius": 0.01},
        {"shape": "box", "power": 4},
    ],
)
def test_invalid_profiles(bad):
    first = scene().scene(3)["shots"][0]
    first["objects"][0].update(bad)
    with pytest.raises(ValidationError):
        Design(shots=[first])


def test_long_gap_is_repaired_only_inside_remaining_budget(monkeypatch):
    from backend.services.studio.automotion import beta

    shots = scene().scene(3)["shots"]
    assert beta._gap(shots, 14) is None
    assert beta._gap([], 25) is None
    assert beta._gap(shots, 19) == (3, 19, 4, 33)
    monkeypatch.setattr(beta, "_frame", lambda *_: Image.new("RGB", (180, 320)))
    d = scene().scene(3)

    def fill(start):
        extra = {**shots[0], "in": start, "out": start + 3}
        monkeypatch.setattr(beta, "_call", lambda *_: {"shots": [extra]})
        return beta._bridge(None, None, d, [], shots, 19)

    monkeypatch.setattr(beta, "_review", lambda *args: args[2]["shots"])
    assert fill(2) == shots
    assert len(fill(9)) == 2
    monkeypatch.setattr(beta, "_review", lambda *_: [])
    assert fill(9) == shots
