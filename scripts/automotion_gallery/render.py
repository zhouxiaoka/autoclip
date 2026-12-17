"""Render studies from this folder with the repository on PYTHONPATH."""

import json
import subprocess
import sys
from pathlib import Path

import scenes

STUDIES = (
    "lens",
    "globe",
    "growth",
    "depth",
    "silicon",
    "cash",
    "network",
    "typeform",
    "turbine",
    "clock",
    "ribbon",
    "portal",
)
from backend.services.studio.automotion.geometry_stage import Engine


def render(name):
    if name not in STUDIES:
        raise ValueError("unknown gallery study")
    d = getattr(scenes, name)()
    folder = Path("media")
    folder.mkdir(exist_ok=True)
    prefix = folder / name
    prefix.with_suffix(".json").write_text(json.dumps(d))
    engine = Engine(576)
    try:
        cmd = [
            "ffmpeg",
            "-y",
            "-loglevel",
            "error",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-s",
            "576x1024",
            "-r",
            "24",
            "-i",
            "-",
            "-vf",
            "crop=576:576:0:96",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-crf",
            "16",
            "-movflags",
            "+faststart",
            str(prefix.with_suffix(".mp4")),
        ]
        with subprocess.Popen(cmd, stdin=subprocess.PIPE) as p:
            for i in range(96):
                im = engine.draw(d, d["shots"][0], i / 24)
                if i == 78:
                    im.crop((0, 96, 576, 672)).save(
                        prefix.with_suffix(".jpg"), quality=94
                    )
                p.stdin.write(im.tobytes())
            p.stdin.close()
            if p.wait():
                raise RuntimeError(name)
    finally:
        engine.close()
    print(name, flush=True)


if __name__ == "__main__":
    for name in sys.argv[1:] or STUDIES:
        render(name)
