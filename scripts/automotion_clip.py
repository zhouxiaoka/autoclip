"""Package one selected 16:9 clip. Explicit cloud opt-in or offline design replay."""

import argparse
from pathlib import Path

from backend.services.studio.automotion.clip_package import package

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--boost-free",
        action="store_true",
        help="Send 24 camera samples, captions and design context once more to animate long gaps, even with replay",
    )
    parser.add_argument(
        "--redesign-cutaways",
        action="store_true",
        help="Send 24 portrait frames, cues and cutaway reasons for one extra art pass, even on replay with cutaways",
    )
    parser.add_argument("source", type=Path)
    parser.add_argument("captions", type=Path)
    parser.add_argument("output", type=Path, help="New directory")
    parser.add_argument(
        "--review-free",
        action="store_true",
        help="Send 24 finished frames, speech and reasons for a model pass that can remove events",
    )
    parser.add_argument(
        "--retain-art",
        type=Path,
        help="Keep compatible, previously approved events from this same clip and camera plan",
    )
    art = parser.add_mutually_exclusive_group()
    art.add_argument(
        "--explain",
        action="store_true",
        help="Send 24 camera frames, 16 source strips, speech and design context to plan explanatory artwork and native dialogue intervals",
    )
    art.add_argument(
        "--free-design",
        action="store_true",
        help="Send 24 camera frames, captions and scene ideas for additional model-designed SVG animation",
    )
    art.add_argument(
        "--free-replay", type=Path, help="Render saved local animation JSON"
    )
    art.add_argument(
        "--finish-with-model",
        action="store_true",
        help="Send five rendered frames per scene, nearby speech and design intent for one additional visual review",
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--send-to-model",
        action="store_true",
        help="Send up to 36 sampled frames and caption text to configured vision provider",
    )
    mode.add_argument("--replay", type=Path)
    print(package(**vars(parser.parse_args())))
