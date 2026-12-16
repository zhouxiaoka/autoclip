import pytest

from backend.services.studio.automotion.clip_design import Cue, Design
from backend.services.studio.automotion.clip_director import (
    Beat,
    ClipContext,
    DirectorPlan,
    Passage,
    compile_plan,
    export,
)


def sample():
    ctx = ClipContext(
        clip_hash="abc",
        original_hash=None,
        start=0,
        frames=100,
        fps=25,
        cues=[Cue(start=0, end=4, text="5 kg")],
        options={},
    )
    rough = Design(
        title=["title"],
        deck="",
        rationale="",
        framing="wide",
        center=0.5,
        ink="#123456",
        accent="#123456",
        caption_font="sans",
        scenes=[],
    )
    beat = Beat(
        start=0,
        reason="locate",
        focus="seed",
        handoff="land",
        path=[[0, 0.5, 0.5, 1], [1, 0.5, 0.5, 1]],
        caption_y=0.8,
    )
    event = Passage(
        start=0,
        end=2,
        reason="where",
        show=["seed"],
        moves=[{"id": "seed", "at": 0, "duration": 1, "x": 60}],
    )
    plan = DirectorPlan(
        question="where",
        answer="here",
        limitation="scale",
        needs_recut=False,
        beats=[beat],
        objects={"seed": "<circle cx='80' cy='80' r='20' fill='#FFFFFF'/>"},
        events=[
            event,
            event.model_copy(update={"start": 2, "end": 4, "carry": ["seed"]}),
        ],
        native=[],
    )
    return ctx, rough, plan


def test_carry_compiles_a_seekable_snapshot():
    ctx, r, p = sample()
    design, film = compile_plan(ctx, r, p)
    first, second = film.events
    assert design.shots[0].start == 0
    assert first.continuing and second.linked
    assert not first.initial and second.initial == {"seed": {"x": 60}}
    assert first.svg == second.svg
    with pytest.raises(ValueError, match="introduction"):
        compile_plan(ctx, r, p.model_copy(update={"events": [p.events[1]]}))


def test_reintroduction_and_abstention():
    ctx, r, p = sample()
    p.events[1] = p.events[1].model_copy(update={"carry": []})
    assert not compile_plan(ctx, r, p)[1].events[1].initial
    assert not compile_plan(ctx, r, p.model_copy(update={"events": []}))[1].events


def test_stale_clip(tmp_path):
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"modified")
    ctx, r, p = sample()
    with pytest.raises(ValueError, match="Stale"):
        export(ctx, clip, None, r, p, None)


@pytest.mark.parametrize(
    "patch",
    [
        {"needs_recut": True},
        {"objects": {"seed": "<text>5 km</text>"}},
        {"objects": {"seed": "<script/>"}},
        {"native": [(1, 2)]},
        {"objects": {}},
    ],
)
def test_reject_unsafe_or_unsupported(patch):
    ctx, r, p = sample()
    with pytest.raises(ValueError):
        compile_plan(ctx, r, p.model_copy(update=patch))


def test_no_external_cutaway():
    ctx, r, p = sample()
    p.beats[0] = p.beats[0].model_copy(update={"cutaway": "r0"})
    with pytest.raises(ValueError, match="cutaway"):
        compile_plan(ctx, r, p)


def test_shared_gradient_checked_in_composed_frame():
    ctx, r, p = sample()
    objects = {
        "palette": "<defs><linearGradient id='paint'><stop offset='0' stop-color='#FFEEDD'/></linearGradient></defs>",
        "seed": "<circle fill='url(#paint)' r='4'/>",
    }
    p = p.model_copy(update={"objects": objects})
    with pytest.raises(ValueError, match="gradient"):
        compile_plan(ctx, r, p)
    for event in p.events:
        if "palette" not in event.show:
            event.show.insert(0, "palette")
    assert len(compile_plan(ctx, r, p)[1].events) == 2


def test_source_binding_and_bounds(tmp_path):
    import cv2
    import numpy as np

    from backend.services.studio.automotion.clip_director import SourceRow, context

    def make(name, fill):
        path = tmp_path / name
        encoder = cv2.VideoWriter(
            str(path), cv2.VideoWriter_fourcc(*"MJPG"), 10, (160, 90)
        )
        for _ in range(100 if name != "clip.avi" else 40):
            encoder.write(np.full((90, 160, 3), fill, dtype=np.uint8))
        encoder.release()
        return path

    clip = make("clip.avi", 10)
    original = make("source.avi", 10)
    speech = [Cue(start=0, end=4, text="sample")]
    with pytest.raises(ValueError, match="mismatch"):
        context(clip, speech, make("wrong.avi", 200), 0)
    with pytest.raises(ValueError, match="outside"):
        context(clip, speech, original, 9)
    rows = [SourceRow(start=s, end=s + 1, text="sample") for s in [0, 2, 5, 8]]
    assert [
        o.start for o in context(clip, speech, original, 0, rows).options.values()
    ] == [5]


def test_never_retry_editorial_veto(tmp_path):
    from scripts.automotion_direct import request_plan

    calls = []

    def send(messages, **kwargs):
        calls.append(True)
        return {"needs_recut": True}

    def veto(raw):
        raise ValueError("missing end")

    with pytest.raises(ValueError, match="missing end"):
        request_plan(send, [{"text": "instruction"}], veto, tmp_path, "direction", 2)
    assert len(calls) == 1


def test_retry_budget(tmp_path):
    from scripts.automotion_direct import request_plan

    def send(messages, **kwargs):
        return {"text": "bad instructions"}

    def fail(raw):
        raise ValueError(raw["text"])

    messages = [{"text": "instruction"}]
    with pytest.raises(ValueError):
        request_plan(send, messages, fail, tmp_path, "direction", 1)
    assert len(list(tmp_path.glob("*.json"))) == 2
    assert "bad instructions" not in messages[0]["text"]


def test_frame_occurrences_preserve_audio_and_visual_mapping():
    from backend.services.studio.automotion.clip_director import Candidate, timeline

    ctx, r, p = sample()
    ctx = ctx.model_copy(
        update={
            "start": 21,
            "options": {"r0": Candidate(start=80, description="same object")},
        }
    )
    p.beats.append(p.beats[0].model_copy(update={"start": 1.01, "cutaway": "r0"}))
    mapping = timeline(ctx, p, compile_plan(ctx, r, p)[1])
    a, b = mapping["beats"]
    assert a["frames"] == [0, 26] and b["frames"] == [26, 100]
    assert b["audio_clip_frame"] == 26
    assert b["visual_source_seconds"] == pytest.approx(80.03)
    assert b["art"] == [0, 1]
    assert mapping["events"][1]["initial"] == {"seed": {"x": 60}}


def example_picture():
    from backend.services.studio.automotion.source_edit import Picture

    return Picture.model_validate(
        {
            "edit": {
                "first_look": "detail",
                "drop": [0, 1],
                "inserts": [
                    {
                        "start": 0,
                        "end": 1,
                        "source": 2,
                        "reason": "reveal",
                        "caption_y": 0.8,
                        "path": [[0, 0.5, 0.5, 0.68], [1, 0.5, 0.5, 1]],
                    }
                ],
            },
            "treatment": {
                "purpose": "lift",
                "anchor": [0.5, 0.5],
                "planes": [
                    {
                        "polygon": [[0, 0], [0.8, 0], [0.5, 0.8]],
                        "zoom": 1.2,
                        "dx": 0.1,
                        "dy": 0,
                        "delay": 0.1,
                    }
                ],
                "background": [],
            },
        }
    )


def test_preview_uses_clip_time_but_never_retimes_audio(tmp_path):
    import cv2
    import numpy as np

    from backend.services.studio.automotion.source_edit import (
        overrides,
        prepare,
        projector,
    )

    ctx, r, p = sample()
    pic = example_picture()
    approved = prepare(ctx, r, p, pic)
    assert not approved.events and len(p.events) == 2
    assert overrides(ctx, pic)[0]["audio_clip_frame"] == 0
    assert overrides(ctx, pic)[0]["visual_clip_frame"] == 50
    path = tmp_path / "source.avi"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), 25, (160, 90))
    for i in range(100):
        writer.write(np.full((90, 160, 3), 200 if i >= 50 else 0, np.uint8))
    writer.release()
    with projector(path, ctx, pic) as project:
        blank = np.zeros((90, 160, 3), np.uint8)
        assert project(blank, 0)[0].mean() > 75
        assert project(blank, 1) is None
        assert project(blank, 0)[0].mean() > 75


def test_light_and_registration():
    import numpy as np
    from PIL import Image

    from backend.services.studio.automotion.source_edit import integrate, opening

    t = example_picture().treatment
    frame = np.zeros((1280, 720, 3), np.uint8)
    frame[200:700, 100:500] = 220
    assert not np.array_equal(opening(frame, t, 0), frame)
    assert np.array_equal(opening(frame, t, 1), frame)
    original = frame.copy()
    layer = Image.new("RGBA", (720, 1280), (180, 140, 110, 210))
    result = integrate(layer, frame, False)
    assert np.array_equal(frame, original)
    assert np.asarray(result)[:, :, 3].min() == 210
    integrate(layer, frame, True)
    assert not np.array_equal(frame, original)


@pytest.mark.parametrize(
    "kind", ["native", "overlap", "future", "early", "missing", "orphan", "background"]
)
def test_refuse_invalid_picture_edits(kind):
    from backend.services.studio.automotion.source_edit import prepare

    ctx, r, p = sample()
    picture = example_picture()
    edit = picture.edit
    if kind == "native":
        p.native.append((0, 0.5))
    if kind == "overlap":
        edit.inserts.append(edit.inserts[0])
    if kind in ("future", "early"):
        edit.inserts[0] = edit.inserts[0].model_copy(
            update={"source": 3.8 if kind == "future" else 0.2}
        )
    if kind == "missing":
        edit.inserts.clear()
    if kind == "orphan":
        edit.drop.remove(1)
    if kind == "background":
        picture.treatment.background.append("unknown")
    with pytest.raises(ValueError):
        prepare(ctx, r, p, picture)


def test_first_crop_recovers_missing_context(tmp_path):
    import cv2
    import numpy as np

    from backend.services.studio.automotion.source_edit import recover_context

    ctx, _, _ = sample()
    frame = np.full((360, 640, 3), 125, np.uint8)
    frame[:58, ::8] = 255
    frame[-58:, ::8] = 0
    path = tmp_path / "detail.avi"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), 25, (640, 360))
    for _ in range(100):
        writer.write(frame)
    writer.release()
    edit = example_picture().edit
    recovered = recover_context(path, ctx, edit)
    assert recovered.inserts[0].path[0][-1] == 1
    assert edit.inserts[0].path[0][-1] == 0.68
    assert recovered.inserts[0].path[-1] == edit.inserts[0].path[-1]


def test_saved_picture_replays_without_model(tmp_path, monkeypatch):
    import json
    from types import SimpleNamespace

    from scripts import automotion_direct as cli

    ctx, rough, plan = sample()
    picture = example_picture()
    doc = {
        "binding": {
            "version": 1,
            "format": "720x1280",
            "context": ctx.model_dump(mode="json"),
        },
        "rough": rough.model_dump(mode="json"),
        "direction": plan.model_dump(mode="json"),
        "picture": picture.model_dump(mode="json"),
    }
    path = tmp_path / "saved.json"
    path.write_text(json.dumps(doc))
    cues = tmp_path / "cues.json"
    cues.write_text(json.dumps(doc["binding"]["context"]["cues"]))
    args = SimpleNamespace(
        replay=path,
        source_edit=False,
        retries=0,
        index=None,
        original=None,
        start=None,
        cues=cues,
        output=tmp_path / "result",
        clip=tmp_path / "clip.mp4",
    )
    seen = []
    monkeypatch.setattr(cli, "context", lambda *a: ctx)
    monkeypatch.setattr(cli, "export", lambda *a, picture: seen.append(picture))
    cli.run(args)
    assert seen == [picture]
    assert (
        json.loads((args.output / "timeline.json").read_text())["overrides"][0][
            "visual_clip_frame"
        ]
        == 50
    )
    args.source_edit = True
    with pytest.raises(ValueError, match="Replay"):
        cli.run(args)
