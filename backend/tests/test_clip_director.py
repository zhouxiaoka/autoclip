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
