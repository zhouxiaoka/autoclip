"""Opt-in long-form experiment with matched portrait exports and source ledger."""

import argparse
import json
import subprocess as sp
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

import cv2
from PIL import Image, ImageDraw

from backend.services.studio.automotion.evidence import (
    align,
    compile_art,
    discover,
    request_art,
)
from backend.services.studio.automotion.graphics import BG, COLORS, diagram, label
from backend.utils.ffmpeg_utils import get_ffmpeg_path


def split(text, length):
    words = (
        text.split()
        if text.isascii() or " " in text and max(map(len, text.split())) < 14
        else list(text)
    )
    sep = " " if words == text.split() else ""
    lines = [""]
    for w in words:
        if len(lines[-1] + sep + w) > length and lines[-1]:
            lines.append(w)
        else:
            lines[-1] = (lines[-1] + sep + w).strip()
    return lines


def render(
    src,
    rows,
    d,
    track,
    art,
    keep,
    out,
    *,
    director=None,
    details=False,
    photographic=False,
    spatial=False,
    depth=False,
):
    with TemporaryDirectory(dir=out) as tmp, ExitStack() as stack:
        n = str(Path(tmp) / "preview")
        args = []
        filters = []
        pairs = ""
        for i, s in enumerate(d.scenes):
            length = s.end - s.start
            args += ["-ss", str(s.start), "-t", str(length), "-i", src]
            filters.extend(
                [
                    f"[{i}:v]scale=720:404:force_original_aspect_ratio=decrease,pad=720:404:(ow-iw)/2:(oh-ih)/2,fps=25,setpts=PTS-STARTPTS[v{i}]",
                    f"[{i}:a]aresample=48000,afade=t=in:d=0.01,afade=t=out:st={length - 0.014}:d=0.01,asetpts=PTS-STARTPTS[a{i}]",
                ]
            )
            pairs += f"[v{i}][a{i}]"
        cmd = [get_ffmpeg_path(), "-y", "-loglevel", "error"]
        sp.run(
            cmd
            + args
            + [
                "-filter_complex",
                ";".join(filters + [pairs + f"concat=n={len(d.scenes)}:v=1:a=1[v][a]"]),
                "-map",
                "[v]",
                "-map",
                "[a]",
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-crf",
                "15",
                "-c:a",
                "aac",
                n + "cut.mp4",
            ],
            check=True,
        )
        masks = {}
        stage = None
        if director:
            from backend.services.studio.automotion.staging import (
                compile_stage,
                composite,
                request,
            )

            shots, decision = request(
                n + "cut.mp4", d, track, rows, art, keep, director, source=src
            )
            stage = compile_stage(shots, decision, track, keep)
            from backend.services.studio.automotion.tracking import bind

            if details:
                from backend.services.studio.automotion.detail import (
                    propose_details,
                    refine,
                )

                extra = propose_details(
                    n + "cut.mp4", src, d, track, stage, keep, director
                )
                decision = refine(stage, decision, keep, extra)
            bind(n + "cut.mp4", stage, decision, director if details else None)
            if photographic or spatial:
                from backend.services.studio.automotion.photo import apply_plan, direct

                apply_plan(stage, d, direct(n + "cut.mp4", stage, d, track, director))
                if spatial:
                    from backend.services.studio.automotion.spatial import block

                    block(
                        stage,
                        d,
                        direct(n + "cut.mp4", stage, d, track, director, spatial=True),
                    )
            if depth:
                from backend.services.studio.automotion.depth import prepare

                helper = Path(tmp) / "person_matte"
                sp.run(
                    [
                        "clang",
                        "-fobjc-arc",
                        "-framework",
                        "Foundation",
                        "-framework",
                        "Vision",
                        "-framework",
                        "CoreImage",
                        "-framework",
                        "CoreGraphics",
                        str(Path(__file__).with_name("person_matte.m")),
                        "-o",
                        str(helper),
                    ],
                    check=True,
                )
                masks = prepare(n + "cut.mp4", stage, helper.resolve())
            (out / "staging.json").write_text(
                json.dumps(
                    {"proposal": decision.model_dump(), "compiled": stage},
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf8",
            )
        clips = []
        for item in keep:
            data = sp.check_output(
                cmd
                + [
                    "-ss",
                    str(item["source"]),
                    "-i",
                    src,
                    "-t",
                    str(item["duration"]),
                    "-vf",
                    "scale=720:404:force_original_aspect_ratio=decrease,pad=720:404:(ow-iw)/2:(oh-ih)/2,fps=25",
                    "-pix_fmt",
                    "rgb24",
                    "-f",
                    "rawvideo",
                    "-",
                ]
            )
            clips.append((item["output"], data))
        cap = cv2.VideoCapture(n + "cut.mp4")
        enc = [
            sp.Popen(
                cmd
                + [
                    "-f",
                    "rawvideo",
                    "-pix_fmt",
                    "rgb24",
                    "-s",
                    "720x1280",
                    "-r",
                    "25",
                    "-i",
                    "-",
                    "-i",
                    n + "cut.mp4",
                    "-map",
                    "0:v",
                    "-map",
                    "1:a",
                    "-c:v",
                    "libx264",
                    "-threads",
                    "3",
                    "-crf",
                    "18",
                    "-preset",
                    "veryfast",
                    "-c:a",
                    "copy",
                    "-movflags",
                    "faststart",
                    n + str(k) + ".mp4",
                ],
                stdin=sp.PIPE,
            )
            for k in range(2)
        ]
        for e in enc:
            stack.enter_context(e)
        stack.callback(cap.release)
        for j in range(round(track[-1]["end"] * 25)):
            ok, bgr = cap.read()
            if not ok and (not j or j < round(track[-1]["end"] * 25) - 2):
                raise ValueError("Incomplete source cut")
            if ok:
                video = Image.fromarray(bgr[:, :, ::-1])
            t = j / 25
            i = sum(t >= s["end"] for s in track[:-1])
            s = track[i]
            u = (t - s["start"]) / (s["end"] - s["start"])
            im = Image.new("RGB", (720, 1280), BG)
            g = ImageDraw.Draw(im)
            for h in range(len(track)):
                x = 40 + 640 * h / len(track)
                z = 40 + 640 * (h + 1) / len(track) - 6
                g.rectangle((x, 48, z, 52), fill="#36443F")
                if h <= i:
                    g.rectangle(
                        (x, 48, x + (z - x) * (1 if h < i else u), 52),
                        fill=COLORS["mint"],
                    )
            lines = split(d.title, 21 if len(d.title) > 16 else 16)
            for h, line in enumerate(lines):
                label(
                    g,
                    360,
                    149 + (h - (len(lines) - 1) / 2) * 61,
                    line,
                    56,
                    646,
                    COLORS["white"],
                )
            im.paste(video, (0, 242))
            now = d.scenes[i].start + t - s["start"]
            r = next((r for r in rows if r["start"] <= now < r["end"]), None)
            captions = []
            if r:
                lines = split(
                    " ".join(r["text"].replace("[music]", "").split()),
                    35 if len(r["text"].split()) >= 4 else 19,
                )
                loc = (
                    int(len(lines) * (now - r["start"]) / (r["end"] - r["start"]))
                    // 2
                    * 2
                )
                captions = lines[loc : loc + 2]
                for h, line in enumerate(captions):
                    label(g, 360, 689 + h * 37, line, 28, 644, COLORS["white"])
            g.line((40, 773, 680, 773), fill="#44554F", width=2)
            label(g, 360, 828, s["insight"], 33, 636, COLORS["mint"])
            label(g, 360, 1010, s["label"], 54, 600, COLORS["white"])
            if stage is None:
                enc[0].stdin.write(im.tobytes())
            im.paste(diagram(art.panels[i], u), (40, 880))
            for start, data in clips:
                pos = int((t - start) * 25) * 720 * 404 * 3
                if start <= t < start + 2.4 and len(data) >= pos + 720 * 404 * 3:
                    im.paste(
                        Image.frombytes(
                            "RGB", (720, 404), data[pos : pos + 720 * 404 * 3]
                        ),
                        (0, 242),
                    )
            if stage is not None:
                enc[0].stdin.write(im.tobytes())
                im = composite(video, stage, art, t, captions, clips, masks=masks)
            enc[1].stdin.write(im.tobytes())
        cap.release()
        for e in enc:
            e.stdin.close()
            if e.wait():
                raise ValueError("Encoder failed")
        for i, name in enumerate(("control", "motion")):
            Path(n + str(i) + ".mp4").replace(out / (name + ".mp4"))


def preview(
    src,
    rows,
    out,
    call,
    *,
    adaptive=False,
    details=False,
    photographic=False,
    spatial=False,
    depth=False,
):
    spatial = spatial or depth
    out.mkdir(parents=True, exist_ok=False)
    cap = cv2.VideoCapture(str(src))
    try:
        if not cap.isOpened() or cap.get(5) <= 0:
            raise ValueError("Missing local video")
        duration = cap.get(7) / cap.get(5)
    finally:
        cap.release()
    draft, track = discover(rows, call=call, draft_id="short")
    if draft.scenes[-1].end > duration + 0.1:
        raise ValueError("Source too short")
    found, obj = request_art(src, rows, draft, duration, call, visual=adaptive)
    art, proposed = compile_art(draft, track, found, obj)
    keep, review = align(src, rows, draft, track, proposed, call)
    report = {
        "draft": draft.model_dump(),
        "track": track,
        "candidates": found,
        "art": art.model_dump(),
        "proposed": proposed,
        "approved": keep,
        "review": review,
    }
    (out / "evidence.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8"
    )
    render(
        src,
        rows,
        draft,
        track,
        art,
        keep,
        out,
        director=call if adaptive or photographic or spatial else None,
        details=details,
        photographic=photographic,
        spatial=spatial,
        depth=depth,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("video", "rows", "output"):
        parser.add_argument(arg, type=Path)
    parser.add_argument(
        "--send-to-model",
        required=True,
        action="store_true",
        help="Send sampled transcripts, candidate frames and alignment frames to configured provider. May incur charges.",
    )
    parser.add_argument(
        "--adaptive",
        action="store_true",
        help="Send extra shot and diagram contact sheets for selective staging. Control is the fixed diagram version.",
    )
    parser.add_argument(
        "--details",
        action="store_true",
        help="Enable adaptive staging plus a review of free shots and verified inserts and up to four feature checks.",
    )
    parser.add_argument(
        "--photographic",
        action="store_true",
        help="Enable adaptive staging and send an extra triptych per shot and spoken evidence for portrait framing and editorial typography.",
    )
    parser.add_argument(
        "--spatial",
        action="store_true",
        help="Enable photographic mode and send a second shot and transcript review for moving crops, paired subjects and proportions.",
    )
    parser.add_argument(
        "--depth",
        action="store_true",
        help="Enable spatial mode plus local Apple Vision foreground masks (requires macOS and clang). Combine with --details for tracked focus.",
    )
    args = parser.parse_args()
    from backend.services.studio.intelligence import vision_call

    preview(
        args.video.resolve(strict=True),
        json.loads(args.rows.read_text(encoding="utf8")),
        args.output,
        lambda content: vision_call(content, allow_frame_stepdown=False),
        adaptive=args.adaptive or args.details,
        details=args.details,
        photographic=args.photographic,
        spatial=args.spatial,
        depth=args.depth,
    )
