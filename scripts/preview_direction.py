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
    shots = scan_plate(src, duration)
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
    output.mkdir(parents=True, exist_ok=False)
    (output / "direction.json").write_text(
        json.dumps(asdict(direction), ensure_ascii=False, indent=2), encoding="utf-8"
    )
    if not direction.moves:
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
                    frame = Image.fromarray(cv2.cvtColor(image, cv2.COLOR_BGR2RGB))
                    proc.stdin.write(frame_at(direction, frame, idx / fps).tobytes())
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
    parser.add_argument(
        "--vision",
        action="store_true",
        help="Send six JPEG frames and transcript to configured vision service. May incur charges.",
    )
    args = parser.parse_args()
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
    )
