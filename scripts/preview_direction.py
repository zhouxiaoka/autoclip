"""Render a local AutoMotion experiment from a clean, already cut CFR plate."""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import tempfile
from dataclasses import asdict
from pathlib import Path

from backend.services.studio.automotion.direction import direct, scan_plate
from backend.services.studio.automotion.direction_render import frame_at
from backend.services.studio.automotion.studio_motion import prepare_motion
from backend.services.studio.automotion.v11.engine import select_style_kit
from backend.services.studio.models import Draft
from backend.services.studio.templates.cloner_parts.style_document import StyleDocument
from backend.utils.ffmpeg_utils import get_ffmpeg_path


def render(
    src: Path,
    draft: Draft,
    style: StyleDocument,
    output: Path,
    words=None,
    *,
    vision=False,
    compose=False,
    scenes=False,
    director=False,
    pair_pass=False,
    lens_pass=False,
    proof=False,
):
    import cv2
    from PIL import Image

    if output.exists():
        raise FileExistsError(output)
    with src.open("rb") as stream:
        revision = hashlib.file_digest(stream, "sha256").hexdigest()
    context = {
        "draft": draft,
        "source_revision": revision,
        "kit": select_style_kit(),
        "style": style,
    }
    plan = prepare_motion(**context)
    duration = plan.document.duration_ms / 1000
    if (compose or scenes or director) and not 0 < duration <= 600:
        raise ValueError("Composition requires a cut up to 600 seconds")
    shots = scan_plate(src, duration)
    painter = None
    if director:
        from backend.services.studio.automotion.board import direct_board
        from backend.services.studio.automotion.studio_motion import _resolve
        from backend.services.studio.intelligence import vision_call

        if draft.aspect != "portrait":
            raise ValueError("Director requires a portrait edit")
        _, cues = _resolve(**context)
        doc = plan.document
        painter, report = direct_board(
            src,
            shots,
            cues,
            burned=draft.packaging.burned_captions,
            cuts=[x / 1000 for x in doc.cuts_ms],
            reserved=[(w.start_ms / 1000, w.end_ms / 1000) for w in doc.reserved],
            call=lambda content: vision_call(content, allow_frame_stepdown=False),
            proof=proof,
        )
        report.update(revision=revision, starts=[s.start for s in shots])
        active = bool(painter.active)
    elif scenes:
        from backend.services.studio.automotion.scene_edit import (
            Reel,
            ScenePainter,
            compile_reel,
            request_reel,
        )
        from backend.services.studio.automotion.studio_motion import _resolve
        from backend.services.studio.intelligence import vision_call

        if draft.aspect != "portrait":
            raise ValueError("Scene direction requires a portrait edit")
        _, cues = _resolve(**context)
        doc = plan.document
        if draft.packaging.burned_captions:
            reel = Reel(logic="Preserve burned captions", edits=[])
        else:
            reel = request_reel(
                src,
                shots,
                cues,
                pair_pass=pair_pass,
                call=lambda content: vision_call(content, allow_frame_stepdown=False),
            )
        safe = compile_reel(
            reel,
            shots,
            cuts=[x / 1000 for x in doc.cuts_ms],
            reserved=[(w.start_ms / 1000, w.end_ms / 1000) for w in doc.reserved],
        )
        report = {
            "revision": revision,
            "requested": len(reel.edits),
            "reel": safe.model_dump(),
            "starts": [s.start for s in shots],
        }
        painter = ScenePainter(src, shots, safe)
        active = bool(safe.edits or safe.pairs)
    elif compose:
        from backend.services.studio.automotion.choreography import (
            Painter,
            compile_score,
            request_lenses,
            request_score,
        )
        from backend.services.studio.automotion.studio_motion import _resolve
        from backend.services.studio.automotion.visual_director import sample_frames
        from backend.services.studio.intelligence import vision_call

        _, cues = _resolve(**context)
        burned = draft.packaging.burned_captions
        doc = plan.document
        windows = None
        if not burned:
            windows = [
                w
                for w in scan_plate(src, duration, focus_window=10)
                if w.focus and w.end - w.start >= 2.5
            ]
        score = request_score(
            cues,
            sample_frames(src, duration),
            shots,
            portrait=draft.aspect == "portrait",
            burned=burned,
            windows=windows or (),
            call=lambda content: vision_call(content, allow_frame_stepdown=False),
        )
        if not burned and lens_pass:
            score = request_lenses(
                score,
                cues,
                windows,
                call=lambda content: vision_call(content, allow_frame_stepdown=False),
            )
        constraints = {
            "cues": cues,
            "shots": shots,
            "burned": burned,
            "windows": windows,
            "cuts": [c / 1000 for c in doc.cuts_ms],
            "reserved": [(w.start_ms / 1000, w.end_ms / 1000) for w in doc.reserved],
        }
        compiled = compile_score(score, **constraints)
        painter = Painter(compiled, burned=burned)
        initial = painter.review(src)
        review = None
        if proof:
            from backend.services.studio.automotion.proof import refine

            review = refine(
                src,
                painter,
                call=lambda content: vision_call(content, allow_frame_stepdown=False),
                **constraints,
            )
        final = painter.score
        report = {
            "revision": revision,
            "requested": len(score.passages),
            "compiled": len(compiled.passages),
            "score": final.model_dump(),
            "before_proof": initial.model_dump() if proof else None,
            "review": review.model_dump() if review else None,
        }
        active = bool(final.passages)
    else:
        if vision:
            from backend.services.studio.automotion.visual_director import (
                sample_frames,
                visual_direction,
            )
            from backend.services.studio.intelligence import vision_call

            direction = visual_direction(
                plan,
                shots=shots,
                word_times=words,
                frames=sample_frames(src, duration),
                call=lambda content: vision_call(content, allow_frame_stepdown=False),
                **context,
            )
        else:
            direction = direct(plan, shots=shots, word_times=words, **context)
        report = asdict(direction)
        active = bool(direction.moves)
    output.mkdir(parents=True, exist_ok=False)
    (output / "direction.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    if not active:
        return
    cap = cv2.VideoCapture(str(src))
    try:
        w, h = int(cap.get(3)), int(cap.get(4))
        fps = cap.get(cv2.CAP_PROP_FPS)
        if (
            w % 2
            or h % 2
            or fps <= 0
            or abs(cap.get(cv2.CAP_PROP_FRAME_COUNT) / fps - duration) > 0.1
        ):
            raise ValueError(
                "Expected an even-sized CFR plate matching the draft duration"
            )
        with tempfile.TemporaryDirectory(dir=output) as temp:
            result = Path(temp) / "preview.mp4"
            cmd = [
                get_ffmpeg_path(),
                "-v",
                "error",
                "-nostdin",
                "-f",
                "rawvideo",
                "-pixel_format",
                "rgb24",
                "-s",
                f"{w}x{h}",
                "-r",
                str(fps),
                "-i",
                "-",
                "-i",
                str(src),
                "-map",
                "0:v",
                "-map",
                "1:a:0?",
                "-map_metadata",
                "-1",
                "-map_chapters",
                "-1",
                "-c:a",
                "aac",
                "-c:v",
                "libx264",
                "-crf",
                "17",
                "-preset",
                "veryfast",
                "-pix_fmt",
                "yuv420p",
                "-movflags",
                "+faststart",
                str(result),
            ]
            with subprocess.Popen(cmd, stdin=subprocess.PIPE) as proc:
                assert proc.stdin
                idx = 0
                while True:
                    ok, image = cap.read()
                    if not ok:
                        break
                    rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
                    if painter:
                        rendered = painter.paint(rgb, idx / fps)[0]
                    else:
                        rendered = frame_at(direction, Image.fromarray(rgb), idx / fps)
                    proc.stdin.write(rendered.tobytes())
                    idx += 1
                proc.stdin.close()
                if proc.wait() != 0 or abs(idx / fps - duration) > 0.1:
                    raise ValueError("Incomplete preview")
            result.rename(output / result.name)
    finally:
        cap.release()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("plate", "draft", "style", "output"):
        parser.add_argument(arg, type=Path)
    parser.add_argument("--words", type=Path)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument(
        "--director",
        action="store_true",
        help="Send up to six shot sheets and timed text for unified portrait direction. May incur charges.",
    )
    modes.add_argument(
        "--scenes",
        action="store_true",
        help="Send up to six shot sheets and timed text to the configured vision model for portrait scene editing. May incur charges.",
    )
    modes.add_argument(
        "--compose",
        action="store_true",
        help="Send six frames and timed text for full-edit vector and camera design. May incur charges.",
    )
    modes.add_argument(
        "--vision",
        action="store_true",
        help="Send six JPEG frames and transcript to configured vision service. May incur charges.",
    )
    parser.add_argument(
        "--lens-pass",
        action="store_true",
        help="Allow an additional text-only call with cue text and face anchors if --compose does not propose camera travel.",
    )
    parser.add_argument(
        "--proof",
        action="store_true",
        help="Allow an extra cloud review of source/composite contact sheets and one revision.",
    )
    parser.add_argument(
        "--pair-pass",
        action="store_true",
        help="Allow another vision call using the same shot sheets to link earlier and later actions.",
    )
    args = parser.parse_args()
    if args.pair_pass and not args.scenes:
        parser.error("--pair-pass requires --scenes")
    if args.proof and not (args.compose or args.director):
        parser.error("--proof requires --compose or --director")
    if args.lens_pass and not args.compose:
        parser.error("--lens-pass requires --compose")
    timings = None
    if args.words:
        timings = {
            int(i): tuple((t, s) for t, s in row)
            for i, row in json.loads(args.words.read_text(encoding="utf-8")).items()
        }
    render(
        args.plate,
        Draft.model_validate_json(args.draft.read_bytes()),
        StyleDocument.model_validate_json(args.style.read_bytes()),
        args.output,
        timings,
        vision=args.vision,
        compose=args.compose,
        scenes=args.scenes,
        director=args.director,
        pair_pass=args.pair_pass,
        lens_pass=args.lens_pass,
        proof=args.proof,
    )
