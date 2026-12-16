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
