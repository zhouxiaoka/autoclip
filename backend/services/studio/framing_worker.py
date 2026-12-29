"""Isolated subprocess worker for OpenCV/YuNet speaker framing scans.

Runs shot cutting, FFmpeg frame grabs, and YuNet ONNX face detection strictly
inside a short-lived child process so any native OpenCV/ONNX crash or OOM never
takes down the main AutoClip backend, and native memory is freed on exit.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path


def main() -> int:
    repo_root = str(Path(__file__).resolve().parents[3])
    if repo_root not in sys.path:
        sys.path.insert(0, repo_root)
    os.environ['AUTOCLIP_FRAMING_IN_PROCESS'] = '1'
    os.environ.setdefault('OPENCV_LOG_LEVEL', 'ERROR')

    parser = argparse.ArgumentParser(description='Isolated framing speaker scan worker')
    parser.add_argument('--input', required=True, help='Path to input JSON')
    parser.add_argument('--output', required=True, help='Path to output JSON')
    args = parser.parse_args()

    payload = json.loads(Path(args.input).read_text(encoding='utf-8'))
    from backend.services.output_branding import replace_file_with_retry
    from backend.services.studio import framing
    from backend.services.studio.models import Scene

    # Ensure portable/packaged framing site-packages are on sys.path before OpenCV/YuNet import.
    framing.ensure_on_path()

    video = Path(payload['video'])
    scenes = [Scene.model_validate(item) for item in payload.get('scenes') or []]
    raw_scratch = payload.get('scratch_dir')
    scratch_dir = Path(raw_scratch) if raw_scratch else None
    scans = framing._scan_speakers_in_process(video, scenes, scratch_dir=scratch_dir)

    # JSON-encode shot tuples as lists; caller restores tuples on load.
    out_path = Path(args.output)
    tmp_path = out_path.with_suffix('.tmp')
    try:
        tmp_path.write_text(json.dumps(scans, ensure_ascii=False), encoding='utf-8')
        replace_file_with_retry(tmp_path, out_path)
    finally:
        tmp_path.unlink(missing_ok=True)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
