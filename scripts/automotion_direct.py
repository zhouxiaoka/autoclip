"""Direct a single contiguous, unmodified 16:9 CFR selection with its original audio."""

import argparse
import hashlib
import json
from pathlib import Path

from backend.services.studio.automotion.clip_camera import brief
from backend.services.studio.automotion.clip_design import Cue, validate_design
from backend.services.studio.automotion.clip_director import (
    DirectorPlan,
    SourceRow,
    compile_plan,
    context,
    director_brief,
    export,
    timeline,
)


def load_rows(file, model=Cue):
    return [
        model.model_validate(x) for x in json.loads(file.read_text(encoding="utf8"))
    ]


def write(path, value):
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False),
        encoding="utf8",
    )


def request_plan(send, message, validate, output, role, retries):
    """Only retry invalid structure. Never push the model past an editorial veto."""
    for attempt in range(1 + retries):
        raw = send(message, allow_frame_stepdown=False)
        write(output / f"{role}-{attempt}.json", raw)
        try:
            return validate(raw)
        except ValueError:
            if attempt == retries or (isinstance(raw, dict) and raw.get("needs_recut")):
                raise
            # Don't feed provider-controlled output back as new instructions.
            message[0]["text"] += (
                "\nPrevious JSON did not validate. Check required types, object IDs, timing, units, and all budgets. Simplify if necessary."
            )
    raise AssertionError("Invalid retry budget")


def run(args):
    from backend.services.studio.automotion import source_edit as source

    if args.replay and args.source_edit:
        raise ValueError("Replay only uses the saved picture treatment")
    if args.replay and args.retries:
        raise ValueError("Offline replay cannot retry")
    if args.index and not args.original:
        raise ValueError("Provide original with index")
    if (args.original is None) != (args.start is None):
        raise ValueError("Provide both original and start")
    ctx = context(
        args.clip,
        load_rows(args.cues),
        args.original,
        args.start or 0,
        load_rows(args.index, SourceRow) if args.index else [],
    )
    args.output.mkdir(parents=True, exist_ok=False)
    binding = {
        "version": 1,
        "format": "720x1280",
        "context": ctx.model_dump(mode="json"),
    }
    write(args.output / "binding.json", binding)

    def camera(raw):
        return validate_design(raw, ctx.cues, ctx.duration)

    def direction(raw):
        p = DirectorPlan.model_validate(raw)
        compile_plan(ctx, rough, p)
        return p

    if args.replay:
        doc = json.loads(args.replay.read_text(encoding="utf8"))
        if doc["binding"] != binding:
            raise ValueError("Stale director binding")
        rough = camera(doc["rough"])
        plan = direction(doc["direction"])
    else:
        from backend.services.studio import intelligence

        rough = request_plan(
            intelligence.vision_call,
            brief(args.clip, [c.model_dump() for c in ctx.cues], ctx.duration),
            camera,
            args.output,
            "rough",
            args.retries,
        )
        plan = request_plan(
            intelligence.vision_call,
            director_brief(ctx, args.clip, args.original, rough),
            direction,
            args.output,
            "direction",
            args.retries,
        )
    picture = None
    if args.replay and doc.get("picture") is not None:
        picture = source.Picture.model_validate(doc["picture"])
    elif args.source_edit:
        edit = request_plan(
            intelligence.vision_call,
            source.message(ctx, args.clip, plan),
            lambda raw: source.validate(
                source.SourceEdit.model_validate(raw), ctx, plan
            ),
            args.output,
            "edit",
            args.retries,
        )

        edit = source.recover_context(args.clip, ctx, edit)

        def treatment(raw):
            result = source.Picture(
                edit=edit, treatment=source.Treatment.model_validate(raw)
            )
            source.prepare(ctx, rough, plan, result)
            return result

        picture = request_plan(
            intelligence.vision_call,
            source.treatment_message(ctx, args.clip, plan, edit),
            treatment,
            args.output,
            "treatment",
            args.retries,
        )
    final = source.prepare(ctx, rough, plan, picture) if picture else plan
    first = rough.model_dump(mode="json")
    raw = plan.model_dump(mode="json")
    _, film = compile_plan(ctx, rough, final)
    mapping = timeline(ctx, final, film)
    if picture:
        mapping["overrides"] = source.overrides(ctx, picture)
    write(args.output / "timeline.json", mapping)
    path = args.output / "plan.json"
    write(
        path,
        {
            "binding": binding,
            "rough": first,
            "direction": raw,
            "picture": picture.model_dump(mode="json") if picture else None,
        },
    )
    export(
        ctx,
        args.clip,
        args.original,
        rough,
        plan,
        args.output / "clip.mp4",
        picture=picture,
    )
    write(
        args.output / "receipt.json",
        {
            "plan_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "frames": ctx.frames,
            "replay": bool(args.replay),
            "cutaways": [b.cutaway for b in plan.beats if b.cutaway],
            "events": len(final.events),
            "source_edit": bool(picture),
        },
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("clip", "cues", "output"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--original", type=Path)
    parser.add_argument(
        "--start", type=float, help="Selection start in original seconds"
    )
    parser.add_argument("--index", type=Path, help="Original-time transcript rows")
    parser.add_argument(
        "--retries",
        type=int,
        choices=(0, 1, 2),
        default=0,
        help="Additional model calls per invalid planning stage (default 0)",
    )
    parser.add_argument(
        "--source-edit",
        action="store_true",
        help="Two additional visual model passes for real footage composition and photographic layers. Requires --allow-model.",
    )
    choice = parser.add_mutually_exclusive_group(required=True)
    choice.add_argument("--replay", type=Path, help="Bound plan.json, no model calls")
    choice.add_argument(
        "--allow-model",
        action="store_true",
        help="Send clip frames, speech and optional original candidate frames/text to configured vision model in two rounds",
    )
    run(parser.parse_args())
