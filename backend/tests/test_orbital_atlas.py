"""Unit tests for Studio's offline landscape cutaway master."""

import pytest

from backend.services.studio.automotion import orbital_atlas as atlas

CLOCK = {"width": 1920, "height": 1080, "fps_num": 30, "fps_den": 1, "frames": 900}


def cue(start, text):
    return {"id": f"cue_{start}", "start": start, "end": start + 90, "text": text}


@pytest.mark.parametrize(
    ("anchor", "explanation", "topic"),
    [
        ("airspeed", "wind across the wing", "flow"),
        ("Laser beams", "meet at right angles", "optics"),
        ("Body waves", "unlike surface waves", "seismic"),
    ],
)
def test_registered_atlas_asset(anchor, explanation, topic):
    cues = [cue(150, explanation), cue(60, anchor)]
    insert = atlas.propose(cues, start=0, end=900)
    assert insert == atlas.AtlasInsert(topic, 60, 240, "cue_60")
    asset = next(item for item in atlas.assets() if item["ref"] == insert.ref)
    action = insert.action("shot", asset["id"])
    assert (
        atlas.resolve_insert(action, registered_ref=asset["ref"], clock=CLOCK) == insert
    )
    html = atlas.atlas_html(insert)
    assert (
        "window.seekTo" in html and "https://" not in html and "<script src" not in html
    )
    assert all(
        0 <= b["x"] < b["x"] + b["w"] <= 1 and b["y"] + b["h"] < 0.8
        for b in atlas.effect_bounds()
    )


def test_no_cross_shot_or_remote_evidence():
    for cues in [
        [cue(0, "Airspeed.")],
        [cue(0, "Airspeed"), cue(300, "wings")],
        [cue(0, "laser"), cue(90, "right angles")],
        [cue(0, "A personal story.")],
    ]:
        assert atlas.propose(cues, start=0, end=800) is None
    assert (
        atlas.propose([cue(0, "airspeed"), cue(90, "wing")], start=0, end=120) is None
    )


def test_reject_unknown_ref_or_canvas():
    insert = atlas.AtlasInsert("flow", 90, 240, "q1")
    action = insert.action("shot", "atlas_flow")
    for ref, clock in [
        (atlas.ASSETS["seismic"], CLOCK),
        ("https://example.invalid", CLOCK),
        (insert.ref, {**CLOCK, "fps_den": 0}),
        (insert.ref, {**CLOCK, "width": 1080}),
        (insert.ref, {**CLOCK, "frames": 239}),
    ]:
        with pytest.raises(ValueError):
            atlas.resolve_insert(action, registered_ref=ref, clock=clock)


def test_missing_renderer_cannot_overwrite_existing_video(monkeypatch, tmp_path):
    insert = atlas.AtlasInsert("flow", 90, 240, "q1")
    path = tmp_path / "output.mp4"
    monkeypatch.setattr(atlas, "_render_movie", lambda *args, **kwargs: None)
    with pytest.raises(RuntimeError, match="atlas_capture_failed"):
        atlas.render_insert(insert, path)
    assert not list(tmp_path.iterdir())
    path.write_bytes(b"live")
    with pytest.raises(FileExistsError):
        atlas.render_insert(insert, path)
    assert path.read_bytes() == b"live"


def test_completed_capture_does_not_clobber_concurrent_export(monkeypatch, tmp_path):
    insert = atlas.AtlasInsert("flow", 90, 240, "q1")
    destination = tmp_path / "cut.mp4"

    def race(_page, temp, *_args, **_kwargs):
        temp.write_bytes(b"atlas")
        destination.write_bytes(b"other")
        return temp

    monkeypatch.setattr(atlas, "_render_movie", race)
    with pytest.raises(FileExistsError):
        atlas.render_insert(insert, destination)
    assert destination.read_bytes() == b"other"
