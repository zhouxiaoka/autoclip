import pytest

from backend.services.studio.automotion.clip_package import package
from backend.services.studio.automotion.free_scene import Film, Review, checked_tree


def sample():
    return {
        "intent": "orbit",
        "events": [
            {
                "reason": "orbit",
                "start": 1,
                "end": 3,
                "svg": "<circle id='p' r='20' fill='#123456'/>",
                "moves": [{"id": "p", "at": 0, "duration": 1, "x": 30}],
            }
        ],
    }


@pytest.mark.parametrize(
    "fragment",
    [
        "<script/>",
        "<image href='https://example.org'/>",
        "<g onload='f()'/>",
        "<!DOCTYPE g>",
        "<g style='display:none'/>",
        "<path fill='url(#missing)'/>",
        "<path d='M 1e999,0'/>",
        "<g id='a'/><g id='a'/>",
        "<g/>" * 151,
        "<g>" * 13 + "</g>" * 13,
        "<foreignObject/>",
        "<g><text>1",
    ],
)
def test_untrusted(fragment):
    with pytest.raises(ValueError):
        checked_tree(fragment)


@pytest.mark.parametrize(
    "change",
    [
        {"id": "ghost"},
        {"ease": "f()"},
        {"opacity": float("nan")},
        {"duration": 3},
        {"at": -1},
        {"onUpdate": "code"},
    ],
)
def test_moves(change):
    raw = sample()
    raw["events"][0]["moves"][0].update(change)
    with pytest.raises(ValueError):
        Film.model_validate(raw)


def test_film():
    raw = sample()
    film = Film.model_validate(raw).check([], 3)
    assert Review(reason="distracts", drop=[0]).apply(film).events == []
    assert len(film.events) == 1
    for drop in ([1], [0, 0]):
        with pytest.raises(ValueError):
            Review(reason="invalid", drop=drop).apply(film)
    with pytest.raises(ValueError):
        film.check([], 2)
    raw["events"] *= 2
    with pytest.raises(ValueError):
        Film.model_validate(raw).check([], 4)
    raw = sample()
    raw["events"][0]["svg"] += "<text>999</text>"
    with pytest.raises(ValueError):
        Film.model_validate(raw).check([], 4)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"free_design": True, "free_replay": True},
        {"review_free": True},
        {"free_design": True, "finish_with_model": True},
    ],
)
def test_modes(kwargs):
    with pytest.raises(ValueError):
        package(None, None, None, replay=True, **kwargs)
