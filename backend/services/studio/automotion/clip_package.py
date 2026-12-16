"""Package one selected 16:9 clip. Explicit cloud opt-in or offline design replay."""

import itertools
import json
import subprocess

from ._native import cv2

from backend.services.studio.automotion.clip_art import review_brief
from backend.services.studio.automotion.clip_camera import brief
from backend.services.studio.automotion.clip_design import Cue, validate_design
from backend.services.studio.automotion.clip_render import render


def package(
    source,
    captions,
    output,
    *,
    send_to_model=False,
    finish_with_model=False,
    replay=None,
    review_free=False,
    boost_free=False,
    free_design=False,
    explain=False,
    redesign_cutaways=False,
    retain_art=None,
    free_replay=None,
    ffmpeg="ffmpeg",
):
    if bool(send_to_model) == bool(replay):
        raise ValueError("Select exactly one of cloud analysis or local replay")
    if redesign_cutaways and not (explain or free_replay is not None):
        raise ValueError("Provide an explainer or a saved film")
    if retain_art is not None and not (explain or free_replay is not None):
        raise ValueError("Retain requires explainer or local free replay")
    if explain and (free_design or free_replay is not None or boost_free):
        raise ValueError("Choose one art direction")
    free = explain or free_design or free_replay is not None
    if (review_free or boost_free) and not free:
        raise ValueError("Review or boost requires free animation mode")
    if (free_design and free_replay is not None) or (free and finish_with_model):
        raise ValueError("Choose a single animation mode")
    source = source.resolve(strict=True)
    cap = cv2.VideoCapture(str(source))
    try:
        fps, width, height, count = (cap.get(i) for i in (5, 3, 4, 7))
        if (
            not cap.isOpened()
            or not 1 <= fps <= 120
            or not 0 < count <= 600 * fps
            or height < 2
            or abs(width / height - 16 / 9) > 0.01
        ):
            raise ValueError("Expected a 16:9 CFR clip up to 10 minutes")
        duration = count / fps
    finally:
        cap.release()
    cues = [
        Cue.model_validate(x) for x in json.loads(captions.read_text(encoding="utf-8"))
    ]
    if (
        not 1 <= len(cues) <= 500
        or any(
            not c.text.strip() or c.start >= c.end or c.end > duration + 1 / fps + 1e-6
            for c in cues
        )
        or any(
            a.start >= b.start or a.end > b.start + 0.15
            for a, b in itertools.pairwise(cues)
        )
    ):
        raise ValueError("Expected ordered captions in clip time")
    output.mkdir(parents=True, exist_ok=False)
    if send_to_model:
        from backend.services.studio import intelligence

        raw = intelligence.vision_call(
            brief(source, [c.model_dump() for c in cues], duration),
            allow_frame_stepdown=False,
        )
    else:
        raw = json.loads(replay.read_text(encoding="utf-8"))
    if send_to_model and not (isinstance(raw, dict) and raw.get("shots")):
        raise ValueError("Missing camera direction")
    plan = validate_design(raw, cues, duration)
    (output / "plan.json").write_text(plan.model_dump_json(indent=2), encoding="utf-8")
    if free:
        from .free_runtime import overlay
        from .free_scene import Film

        if not plan.shots:
            raise ValueError("Free design requires camera shots")
        if explain:
            from backend.services.studio import intelligence

            from .explain import brief as explain_brief

            data = intelligence.vision_call(
                explain_brief(source, plan, cues), allow_frame_stepdown=False
            )
            if not isinstance(data, dict) or "native" not in data:
                raise ValueError("Missing dialogue assessment")
            data = {**data, "source_panels": True}
        elif free_design:
            from backend.services.studio import intelligence

            from .free_director import direct

            data = intelligence.vision_call(
                direct(source, plan, cues), allow_frame_stepdown=False
            )
        else:
            data = json.loads(free_replay.read_text(encoding="utf8"))
        film = Film.model_validate(data).check(cues, duration)
        if retain_art is not None:
            previous = Film.model_validate_json(
                retain_art.read_text(encoding="utf8")
            ).check(cues, duration)
            film = film.retain(previous, cues, duration)
        if film.native and boost_free:
            raise ValueError("Cannot add secondary graphics over native dialogue")
        if boost_free:
            from backend.services.studio import intelligence

            from .cadence import combine, opportunities, supplement
            from .free_director import direct

            windows = opportunities(film, duration)
            (output / "primary.json").write_text(
                film.model_dump_json(indent=2), encoding="utf8"
            )
            (output / "windows.json").write_text(json.dumps(windows), encoding="utf8")
            if windows:
                message = supplement(direct(source, plan, cues), film, windows)
                extra = intelligence.vision_call(message, allow_frame_stepdown=False)
                film = combine(film, extra, windows, cues, duration)
        if redesign_cutaways and any(e.takeover for e in film.events):
            from backend.services.studio import intelligence

            from .cutaway_direction import apply_direction, redesign

            (output / "before_art.json").write_text(
                film.model_dump_json(indent=2), encoding="utf8"
            )
            msg = redesign(source, plan, cues, film.model_dump())
            response = intelligence.vision_call(msg, allow_frame_stepdown=False)
            film = apply_direction(film, response, cues, duration)
        (output / "free.json").write_text(
            film.model_dump_json(indent=2), encoding="utf8"
        )
        result = output / "clip.mp4"

        def compose(target, design):
            with overlay(design) as draw:
                render(
                    source,
                    target,
                    plan.model_copy(update={"scenes": [], "art": None}),
                    cues,
                    ffmpeg,
                    free_layer=draw,
                    editorial=design,
                )

        if review_free and film.events:
            from backend.services.studio import intelligence

            from .free_director import review
            from .free_scene import Review

            first = output / "first.mp4"
            compose(first, film)
            decision = Review.model_validate(
                intelligence.vision_call(
                    review(first, film, cues), allow_frame_stepdown=False
                )
            )
            film = decision.apply(film)
            (output / "review.json").write_text(
                decision.model_dump_json(indent=2), encoding="utf8"
            )
            (output / "approved.json").write_text(
                film.model_dump_json(indent=2), encoding="utf8"
            )
            if not decision.drop:
                first.replace(result)
                return result
        compose(result, film)
        return result
    if plan.shots:
        result = output / "clip.mp4"
        if finish_with_model and plan.scenes:
            from backend.services.studio import intelligence

            first = output / "first.mp4"
            render(source, first, plan, cues, ffmpeg)
            response = intelligence.vision_call(
                review_brief(first, plan, cues), allow_frame_stepdown=False
            )
            if not isinstance(response, dict):
                raise ValueError("Missing art response")
            plan = validate_design(
                {**plan.model_dump(), "art": response}, cues, duration
            )
            (output / "finished.json").write_text(
                plan.model_dump_json(indent=2), encoding="utf-8"
            )
        render(source, result, plan, cues, ffmpeg)
        return result
    if finish_with_model:
        raise ValueError("Visual review requires a shot plan")
    plate = output / "plate.mp4"
    if plan.framing == "wide":
        filters = "[0:v]split[b][v];[b]scale=16:28,boxblur=3:2,scale=720:1280,setsar=1,eq=brightness=-0.345:contrast=0.18:saturation=0.48[bg];[v]scale=720:406,setsar=1[fg];[bg][fg]overlay=0:414,format=yuv420p"
    else:
        filters = f"[0:v]scale=-2:1280,crop=720:1280:iw*{plan.center}-360:0,setsar=1,format=yuv420p"
    subprocess.run(
        [
            ffmpeg,
            "-v",
            "error",
            "-nostdin",
            "-i",
            str(source),
            "-filter_complex",
            filters,
            "-map",
            "0:a:0?",
            "-threads",
            "3",
            "-preset",
            "veryfast",
            "-c:v",
            "libx264",
            "-crf",
            "17",
            "-c:a",
            "copy",
            "-movflags",
            "+faststart",
            str(plate),
        ],
        check=True,
    )
    result = output / "clip.mp4"
    render(plate, result, plan, cues, ffmpeg)
    return result
