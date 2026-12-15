import pytest
from PIL import Image

from backend.services.studio.automotion.staging import (
    Decision,
    Direction,
    Framing,
    compile_stage,
    composite,
    geometry,
)


def compile_one(approved=(), **kwargs):
    d = Decision.model_validate(
        {
            "scene": "talk",
            "observation": "speaker",
            "gain": "timeline",
            "use": "diagram",
            "confidence": 0.9,
            "start": 1,
            "end": 6,
        }
        | kwargs
    )
    direction = Direction(
        framing=[Framing(shot=0, span=(0.23, 0.62), baked=True)], decisions=[d]
    )
    return compile_stage(
        [[0, 9]], direction, [{"start": 0, "end": 9, "scene_id": "talk"}], approved
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"confidence": 0.5},
        {"start": -1},
        {"end": 9.1},
        {"end": 2},
        {"use": "insert"},
        {"use": "original"},
        {"gain": " "},
    ],
)
def test_uncertain_or_invalid_intervention_keeps_source(changes):
    assert not compile_one(**changes)["events"]


def test_baked_dialogue_and_outside_window():
    plate = Image.new("RGB", (720, 404), "tan")
    plan = compile_one()
    assert plan["events"][0]["start"] == 1
    assert (
        composite(plate, plan, None, 7, ["duplicate"], []).tobytes()
        == composite(plate, plan, None, 7, [], []).tobytes()
    )


def test_insert_reuses_verified_interval_and_pixels_only():
    stage = compile_one(
        [{"scene": "talk", "output": 3.2, "duration": 2.4}], use="insert"
    )
    assert stage["events"][0]["start"] == 3.2
    plate = Image.new("RGB", (720, 404), "red")
    blue = Image.new("RGB", (720, 404), "blue").tobytes()
    img = composite(plate, stage, None, 3.2, [], [(3.2, blue)])
    assert img.getpixel((360, 640)) == (0, 0, 255)


@pytest.mark.parametrize("span", [(0.1, 0.35), (0.9, 0.96), (0, 1), (0.44, 0.53)])
def test_reflow_protects_subject(span):
    for progress in [0, 0.25, 0.5, 0.75, 1]:
        for above in [True, False]:
            x, z, y, h = geometry({"left": span[0], "right": span[1]}, progress, above)
            assert 0 <= x <= round(span[0] * 720) < round(span[1] * 720) <= z <= 720
            assert 0 <= y < y + h <= 1280
