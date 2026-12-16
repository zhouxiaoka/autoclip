from backend.services.studio.models import Scene
from backend.services.studio.overlay_fill import build_fill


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
