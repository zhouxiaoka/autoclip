"""Package one selected 16:9 clip. Explicit cloud opt-in or offline design replay."""

import argparse
from pathlib import Path

from backend.services.studio.automotion.clip_package import package

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("captions", type=Path)
    parser.add_argument("output", type=Path, help="New directory")
    parser.add_argument(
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
