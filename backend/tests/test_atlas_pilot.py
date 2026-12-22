"""Exercise the Studio boundary with the shared 0.1 fixture."""

import json
from copy import deepcopy
from pathlib import Path

import pytest

from backend.services.studio.automotion import atlas_pilot as pilot
from backend.services.studio.automotion import orbital_atlas as atlas


@pytest.fixture
def request_args(tmp_path, monkeypatch):
    path = Path(__file__).parent / "fixtures/automotion/cutaway.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    ctx = data["context"]
    ctx["cues"][0].update(start=30, end=180, text="Airspeed over the wing")
    ctx["shots"][0]["protected_regions"][0].update(x=0.35, w=0.25)
    refs = {atlas.ASSETS["flow"]}
    kit = pilot.bind_atlas_assets(
        data["kit"], installed_digest=data["kit"]["digest"], approved_refs=refs
    )
    row = data["checks"][0]
    row["end"] = 195
    row.pop("effect_bounds")
    monkeypatch.setattr(
        atlas, "render_insert", lambda *args: pytest.fail("unexpected render")
    )
    return {
        "context": ctx,
        "kit": kit,
        "approved_refs": refs,
        "destination": tmp_path / "silent.mp4",
        "measure": lambda _: [row],
    }


def test_pilot_preserves_original_sidecar_and_requires_registered_assets(request_args):
    kit = request_args["kit"]
    original = deepcopy(kit)
    binding = {
        "installed_digest": kit["digest"],
        "approved_refs": set(atlas.ASSETS.values()),
    }
    extended = pilot.bind_atlas_assets(kit, **binding)
    assert kit == original
    assert len(extended["assets"]) == 4
    assert extended == pilot.bind_atlas_assets(extended, **binding)
    with pytest.raises(ValueError, match="stale_package"):
        pilot.bind_atlas_assets(kit, installed_digest="0" * 64, approved_refs=set())
    kit["assets"][-1]["ref"] = "other"
    with pytest.raises(ValueError, match="ambiguous_atlas_asset"):
        pilot.bind_atlas_assets(kit, **binding)


def test_disabled_and_unregistered_do_not_measure_or_render(request_args):
    request_args["measure"] = lambda _: pytest.fail("unexpected measure")
    assert pilot.prepare_atlas(**request_args).reason == "disabled"
    request_args["approved_refs"] = set()
    assert not pilot.prepare_atlas(**request_args, enabled=True).intervals


def test_pilot_compiles_live_cutaway_live_and_does_not_claim_success(
    request_args, monkeypatch
):
    rendered = []
    monkeypatch.setattr(
        atlas, "render_insert", lambda obj, dst: rendered.append((obj, dst))
    )
    result = pilot.prepare_atlas(enabled=True, **request_args)
    assert result.reason == "prepared"
    assert result.exchange.receipt is None
    assert [(a.mode, a.start, a.end) for a in result.exchange.plan.actions] == [
        ("live", 0, 30),
        ("cutaway", 30, 195),
        ("live", 195, 210),
    ]
    (interval,) = result.intervals
    assert (interval.start_frame, interval.end_frame) == (30, 195)
    assert interval.video_path == rendered[0][1]
    assert interval.asset_ref == rendered[0][0].ref


@pytest.mark.parametrize(
    "patch",
    [
        {"manual": True},
        {"protection_known": False},
        {"narrative_role": "demo"},
        {"primary_subject": "chart"},
        {"narrative_role": "reaction"},
    ],
)
def test_protected_shots_stay_live(request_args, patch):
    request_args["context"]["shots"][0].update(patch)
    assert not pilot.prepare_atlas(enabled=True, **request_args).intervals


@pytest.mark.parametrize(
    "failure", ["collision", "unknown_occupancy", "missing_checks", "check_range"]
)
def test_reject_bad_measurements_before_capture(request_args, failure):
    row = request_args["measure"](None)[0]
    if failure == "collision":
        row["occupied"]["rects"][0].update(y=0.3)
        row["effect_bounds"] = [{"x": 0.8, "y": 0.8, "w": 0.1, "h": 0.1}]
    elif failure == "unknown_occupancy":
        row["occupied"]["has_rendered_layers"] = False
    elif failure == "check_range":
        row["start"] += 1
    else:
        request_args["measure"] = lambda _: []
    result = pilot.prepare_atlas(enabled=True, **request_args)
    assert result.reason == failure and not result.intervals


def test_measurement_failure_keeps_primary_export(request_args):
    def failed(_):
        raise TimeoutError("offline browser could not finish")

    request_args["measure"] = failed
    assert not pilot.prepare_atlas(enabled=True, **request_args).intervals


def test_unavailable_renderer_keeps_primary_export(request_args, monkeypatch):
    def fail(*args):
        raise RuntimeError("no browser")

    monkeypatch.setattr(atlas, "render_insert", fail)
    result = pilot.prepare_atlas(enabled=True, **request_args)
    assert result.reason == "atlas_render_failed" and not result.intervals


def test_browser_driver_error_is_scoped_to_optional_measurement(request_args):
    class DriverError(Exception):
        pass

    def broken(_):
        raise DriverError

    request_args["measure"] = broken
    result = pilot.prepare_atlas(enabled=True, **request_args)
    assert result.reason == "measurement_failed" and not result.intervals


def test_multi_shot_plan_keeps_a_protected_intro(request_args, monkeypatch):
    ctx = request_args["context"]
    shot = ctx["shots"][0]
    intro = {**shot, "end": 20, "id": "intro", "narrative_role": "demo"}
    shot["start"] = 20
    ctx["shots"].insert(0, intro)
    monkeypatch.setattr(atlas, "render_insert", lambda *_: None)
    result = pilot.prepare_atlas(enabled=True, **request_args)
    assert [(a.shot, a.start, a.end) for a in result.exchange.plan.actions] == [
        ("intro", 0, 20),
        ("s1", 20, 30),
        ("s1", 30, 195),
        ("s1", 195, 210),
    ]
