from backend.services.studio.framing_parts.speaker_tracking import frame_observed
from backend.services.studio.models import Scene
from backend.services.studio.overlay_fill import build_fill


def pair(i, a, b):
    return {
        "offset": i + 0.3,
        "t": i + 0.3,
        "turned": [],
        "wide": [],
        "frontal": [
            {
                "x": x,
                "motion": m,
                "w": 0.09,
                "score": 0.94,
                "area": 2000,
                "top": 0.24,
                "bottom": 0.46,
            }
            for x, m in [(0.26, a), (0.72, b)]
        ],
    }


def shot(pattern):
    samples = [pair(i, *p) for i, p in enumerate(pattern)]
    return frame_observed(samples, 0, len(samples), 0.316, [], {}, 0.26)


def test_hold_visible_host_through_ambiguous_motion():
    talk, both = (24, 2), (18, 16)
    track = shot([both, talk, talk, both, both, talk, talk, both, both])
    assert len(track) == 1 and track[0]["mode"] == "crop"
    assert track[0]["crop_x"] < 0.3


def test_confirmed_turn_overrides_scene_dominance():
    track = shot([(20, 2)] * 5 + [(1, 25)] * 3)
    assert len(track) == 2 and track[-1]["crop_x"] > 0.6


def test_no_evidence_keeps_two_shot():
    assert shot([(12, 12)] * 6)[0]["mode"] == "fit"


def test_scene_clock_and_manual_override():
    auto = Scene(
        id="a",
        start=44,
        end=49,
        framing_source="auto",
        crop_track=[
            {"start": 0, "crop_x": 0.4, "face_band": [0.23, 0.52]},
            {"start": 3, "crop_x": 0.5, "mode": "fit"},
        ],
    )
    manual = auto.model_copy(update={"framing_adjusted": True})
    fill = build_fill({}, 10, scenes=[manual, auto])
    assert fill["composition"] == [
        {"t0": 5, "t1": 8, "mode": "crop", "band": [0.23, 0.52]},
        {"t0": 8, "t1": 10, "mode": "fit", "band": None},
    ]


def test_pan_does_not_cross_empty_space():
    track = shot([(20, 2)] * 5 + [(1, 25)] * 3)
    assert not track[-1].get("ease")


def test_title_plate_needs_repeatable_edges_and_ink(tmp_path):
    from PIL import Image, ImageDraw

    from backend.services.studio.templates.cloner_parts.rhythm import heading_outline
    from backend.services.studio.templates.cloner_parts.style_document import TextLayer

    layer = TextLayer(role="title", y=0.4, size=80, color="#000000")
    frames = []
    for i in range(3):
        frame = tmp_path / f"{i}.png"
        image = Image.new("RGB", (270, 480), "#F7EF99" if i == 0 else "#424242")
        draw = ImageDraw.Draw(image)
        draw.rectangle((30, 167, 240, 216), fill="#F7EF99")
        for x in range(56, 210, 12):
            draw.rectangle((x, 186, x + 4, 198), fill="black")
        image.save(frame)
        frames.append(frame)
    assert heading_outline(layer, frames[:2]).plate is None
    assert heading_outline(layer, frames).plate == "#F7EF99"


def test_band_rejected_outside_canvas():
    import pytest
    from pydantic import ValidationError

    from backend.services.studio.models import CropPoint

    for band in [(0.4, 0.3), (-0.1, 0.8), (0, 2)]:
        with pytest.raises(ValidationError):
            CropPoint(start=0, crop_x=0.2, face_band=band)


def test_partial_observation_breaks_hold_before_pair():
    rows = [{"offset": 0, "t": 0, "turned": []}, pair(1, 12, 12)]
    track = frame_observed(rows, 0, 2, 0.316, [], {})
    assert track[0]["mode"] == "fit"
