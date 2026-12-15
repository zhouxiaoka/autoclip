import numpy as np
from PIL import Image

from backend.services.studio.automotion.depth import accept, focus, portrait


def mask():
    m = np.zeros((320, 180), np.uint8)
    m[32:, 60:120] = 255
    return m


def test_enter_after_cut():
    frame, event, masks = {}, {}, {}
    accept(frame, event, [np.zeros_like(mask())] * 5 + [mask()] * 52, 80, masks)
    assert event["portrait"]
    assert frame["depth"]["first"] == 85
    assert frame["depth"]["last"] == 137
    assert sorted(masks) == list(range(85, 137))
    assert set(frame["depth"]["offsets"]) == {65}


def test_lost_masks_are_not_interpolated():
    for bad in (
        np.zeros_like(mask()),
        np.full_like(mask(), 255),
        np.roll(mask(), 60, axis=0),
    ):
        frame, event, masks = {}, {}, {}
        accept(frame, event, [mask()] * 32 + [bad] + [mask()] * 32, 100, masks)
        assert not masks and not frame and not event


def test_portrait_restores_foreground_over_type():
    im = Image.new("RGB", (720, 1280), "#305580")
    title = {"hero": "ALPHA", "context": "A title"}
    result = portrait(im, mask(), title, 0, 0.5, 1)
    assert (
        result.crop((280, 160, 440, 225)).tobytes()
        == im.crop((280, 160, 440, 225)).tobytes()
    )
    assert result.getpixel((70, 100)) != im.getpixel((70, 100))
    assert portrait(im, mask(), title, 0, 0, 0).tobytes() == im.tobytes()


def test_focus_tracks_point_only_inside_zoom():
    im = Image.new("RGB", (720, 1280), "#305580")
    event = {"points": [[0.5, 0.5]] * 50, "label": "edge", "start": 0, "end": 2}
    assert focus(im, event, 0.2) is im
    assert focus(im, event, 2) is im
    result = focus(im, event, 1)
    assert result.getpixel((360, 640)) == im.getpixel((360, 640))
    assert result.tobytes() != im.tobytes()
