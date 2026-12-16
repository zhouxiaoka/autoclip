from pathlib import Path

import pytest
from pydantic import ValidationError

from backend.services.studio import jobs
from backend.services.studio.automotion import beta
from backend.services.studio.automotion.director_schema import Design
from backend.services.studio.models import Draft, ImportOptions


def draft(**options):
    return Draft(
        id="d",
        title="test",
        aspect="portrait",
        scenes=[
            {"id": "second", "start": 20, "end": 24},
            {"id": "first", "start": 0, "end": 3},
        ],
        **options,
    )


def test_opt_in_is_strict_and_preserves_legacy_snapshots():
    assert "motion_director" not in draft().model_dump()
    assert "motion_director" not in ImportOptions().model_dump()
    for flag in (True, False):
        opts = ImportOptions(motion_director=flag)
        assert ImportOptions.model_validate(opts.model_dump()).motion_director is flag
        assert (
            Draft.model_validate(
                draft(motion_director=flag).model_dump()
            ).motion_director
            is flag
        )
    with pytest.raises(ValidationError):
        draft(motion_director="false")


def test_scene_reorder_never_sends_unselected_words():
    d = draft(
        packaging={
            "version": 2,
            "template": "editorial",
            "audience_language": "en",
            "cues": [
                {"start": 1, "end": 2, "text": "B"},
                {"start": 3, "end": 8, "text": "private"},
                {"start": 21, "end": 22, "text": "A"},
            ],
        }
    )
    assert beta.speech(d) == [[1, 2, "A"], [5, 6, "B"]]


def shot():
    return {
        "in": 1,
        "out": 3,
        "camera": [[0, 0, 5], [0, 0, 4]],
        "target": [0, 0, 0],
        "objects": [
            {"shape": "box", "size": [1, 1, 1], "pos": [0, 0, 0], "color": "#FFFFFF"}
        ],
    }


@pytest.mark.parametrize(
    "bad",
    [
        {"out": 7},
        {"camera": [[0, 0, 1], [0, 0, -1]]},
        {"script": "evil"},
        {"out": float("nan")},
    ],
)
def test_refuse_bad_scenes(bad):
    with pytest.raises(ValidationError):
        Design(shots=[{**shot(), **bad}])


def test_reject_overlap_oversize_and_late_shots():
    with pytest.raises(ValidationError):
        Design(shots=[shot(), shot()])
    with pytest.raises(ValidationError):
        Design(shots=[{**shot(), "objects": shot()["objects"] * 20}])
    with pytest.raises(ValueError):
        Design(shots=[shot()]).scene(2)


@pytest.mark.parametrize(
    "enabled,clean,expected",
    [(True, False, "fallback"), (True, True, None), (False, False, None)],
)
def test_worker_keeps_template_on_failure_and_skips_labs(
    tmp_path, monkeypatch, enabled, clean, expected
):
    from backend.services import labs_settings
    from backend.services.studio.qa import schedule

    job = {"job_id": "j", "status": "queued"}
    data = {"jobs": [job], "generation": {}}
    target = tmp_path / "output" / "studio" / "j.mp4"
    target.parent.mkdir(parents=True)
    calls = []

    def render(*args, **kwargs):
        target.write_bytes(b"base")
        return {"warnings": []}

    def fail(path, *args):
        calls.append(path)
        raise RuntimeError("unavailable")

    monkeypatch.setattr(jobs.store, "read", lambda *_: data)
    monkeypatch.setattr(jobs.store, "change", lambda _, fn: fn(data))
    monkeypatch.setattr(jobs.store, "directory", lambda _: tmp_path)
    monkeypatch.setattr(jobs.store, "mark_render_finished", lambda *_: None)
    monkeypatch.setattr(jobs, "render_draft", render)
    monkeypatch.setattr(jobs, "source", lambda _: Path("unused"))
    monkeypatch.setattr(jobs, "_design_covers", lambda *_: None)
    monkeypatch.setattr(jobs, "_sync_variant_status", lambda *_: None)
    monkeypatch.setattr(schedule, "schedule_after_render", lambda *_: None)
    monkeypatch.setattr(
        labs_settings, "is_automotion_enabled", lambda: pytest.fail("legacy hook ran")
    )
    monkeypatch.setattr(beta, "decorate", fail)
    jobs._render("p", draft(motion_director=enabled), "j", clean_source=clean)
    assert job["status"] == "completed"
    assert job["result"].get("motion_director_status") == expected
    assert calls == ([target] if expected else [])
    assert target.read_bytes() == b"base"


def test_privacy_and_safe_mode_before_provider(tmp_path, monkeypatch):
    path = tmp_path / "base.mp4"
    path.touch()
    monkeypatch.setattr(beta, "speech", lambda *_: [[0, 5, "caption"]])
    monkeypatch.setattr(
        beta, "_call", lambda *_: pytest.fail("unexpected transmission")
    )
    monkeypatch.setattr(
        beta.intelligence, "source_frame_analysis_allowed", lambda: False
    )
    assert beta.decorate(path, draft(), {}, {}) == "fallback"
    monkeypatch.setattr(
        beta.intelligence, "source_frame_analysis_allowed", lambda: True
    )
    assert beta.decorate(path, draft(), {"autoclip_safe_mode": True}, {}) == "fallback"


def test_preserve_when_older_editor_omits_flag(monkeypatch):
    from backend.services.studio.store_parts import persistence

    original = draft(motion_director=True).model_dump()
    data = {"drafts": [original]}
    store = persistence._store()
    monkeypatch.setattr(store, "change", lambda pid, fn: fn(data))
    persistence.save_draft("p", draft())
    assert data["drafts"][0]["motion_director"] is True
    persistence.save_draft("p", draft(motion_director=False, revision=2))
    assert data["drafts"][0]["motion_director"] is False


def test_model_consent_rechecked_before_each_call(monkeypatch):
    from PIL import Image

    calls = []
    allowed = iter([True, False])
    monkeypatch.setattr(
        beta.intelligence, "source_frame_analysis_allowed", lambda: next(allowed)
    )
    monkeypatch.setattr(
        beta.intelligence, "vision_call", lambda *args, **kwargs: calls.append(1)
    )
    im = Image.new("RGB", (12, 12))
    beta._call("first", im)
    with pytest.raises(PermissionError):
        beta._call("second", im)
    assert calls == [1]


def test_vetoes_do_not_replace_or_duplicate_insert_indices(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from PIL import Image

    model = Design(shots=[shot()]).scene(5)
    monkeypatch.setattr(beta, "_frame", lambda *args: Image.new("RGB", (180, 320)))
    monkeypatch.setattr(beta, "_picture", lambda *args: Image.new("RGBA", (180, 320)))
    engine = SimpleNamespace(h=320)
    for indices in ([], [0], [1], [-1], [0, 0]):
        monkeypatch.setattr(beta, "_call", lambda *args, keep=indices: {"keep": keep})
        if indices in ([], [0]):
            assert len(beta._review(tmp_path, engine, model, [])) == len(indices)
        else:
            with pytest.raises(ValueError):
                beta._review(tmp_path, engine, model, [])


def test_detail_plan_and_opening_sampling():
    shot_data = {
        "in": 0,
        "out": 2,
        "why": "Show grain",
        "detail": [0.25, 0.5, 0.4],
        "at": 0.5,
    }
    assert Design(shots=[shot_data]).scene(5)["shots"][0]["at"] == 0.5
    for delta in [
        {"at": 3},
        {"detail": [0, 0, 0]},
        {"detail": [0.1, 0.8, 0.4]},
        {"objects": []},
    ]:
        with pytest.raises(ValidationError):
            Design(shots=[{**shot_data, **delta}])
    with pytest.raises(ValidationError):
        Design(shots=[shot_data, shot()])
    for duration in (6, 32, 120):
        times = beta._sample_times(duration)
        assert len(times) == 12 and times == sorted(set(times))
        assert times[0] < 0.5 and times[2] < 3 and times[-1] < duration


def test_detail_push_preserves_caption_band():
    from PIL import Image, ImageDraw

    im = Image.new("RGB", (360, 640), "black")
    ImageDraw.Draw(im).rectangle((78, 308, 102, 332), fill="orange")
    spec = {"in": 0, "out": 2, "detail": [0.25, 0.5, 0.4], "at": 0.5}
    first, last = [beta._detail(im, spec, t) for t in (0, 1.95)]
    assert last.getpixel((180, 320))[0] > 200
    assert (
        first.getchannel("R").histogram()[255] < last.getchannel("R").histogram()[255]
    )
    assert last.getchannel("A").crop((0, 430, 360, 640)).getbbox() is None


def test_detail_uses_exact_advertised_sample_and_only_records_approved(
    tmp_path, monkeypatch
):
    import json
    import sys
    from types import SimpleNamespace

    from PIL import Image

    path = tmp_path / "base.mp4"
    path.touch()
    monkeypatch.setattr(beta, "speech", lambda *_: [[0, 31.82, "grain"]])
    monkeypatch.setattr(
        beta.intelligence, "source_frame_analysis_allowed", lambda: True
    )
    monkeypatch.setattr(beta, "_probe", lambda *_: (1080, 1920, 31.82, 764, 1))
    monkeypatch.setitem(
        sys.modules,
        beta.__package__ + ".geometry_stage",
        SimpleNamespace(Engine=lambda _: SimpleNamespace(h=768, close=lambda: None)),
    )
    monkeypatch.setattr(beta, "_frame", lambda *args: Image.new("RGB", (180, 320)))
    monkeypatch.setattr(beta, "_render", lambda *args: None)

    def answer(prompt, image):
        if prompt.startswith("Review"):
            assert image.size == (1080, 640)
            return {"keep": [1]}
        times, _ = json.loads(prompt.split("embedded in either. ")[1])
        assert times[3] == round(beta._sample_times(31.82)[3], 3)
        return {
            "shots": [
                {
                    "in": t - 0.2,
                    "out": t + 1.1,
                    "why": "texture",
                    "at": t,
                    "detail": [0.5, 0.5, 0.3],
                }
                for t in (times[1], times[3])
            ]
        }

    monkeypatch.setattr(beta, "_call", answer)
    result = {}
    assert beta.decorate(path, draft(), {}, result) == "applied"
    assert len(result["motion_intervals"]) == 1
    assert result["motion_intervals"][0][0] > 3
