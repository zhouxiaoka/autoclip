"""Isolated subprocess worker for local ONNX PP-HumanSeg portrait matte generation.

Runs OpenCV ``cv2.dnn`` and FFmpeg decode/encode pipes strictly inside a short-lived
child process so any native OpenCV/ONNX segfault or OOM cannot terminate the main
AutoClip backend, and the OS reclaims all native memory immediately on exit.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

_WIN_NO_WINDOW = int(getattr(subprocess, 'CREATE_NO_WINDOW', 0x08000000))


def run_worker(cfg: dict) -> int:
    runtime_dir = str(cfg.get('framing_runtime_dir') or '').strip()
    if runtime_dir:
        while runtime_dir in sys.path:
            sys.path.remove(runtime_dir)
        sys.path.insert(0, runtime_dir)

    os.environ.setdefault('OPENCV_LOG_LEVEL', 'ERROR')
    try:
        import cv2
        import numpy as np
    except Exception:  # noqa: BLE001 - optional native wheels may fail with OSError/RuntimeError on Windows
        return 3

    video = Path(cfg['video'])
    dest = Path(cfg['dest'])
    onnx_path = Path(cfg['onnx_path'])
    ffmpeg = str(cfg['ffmpeg'])
    start = float(cfg['start'])
    duration = float(cfg['duration'])
    picture_filter = str(cfg['picture_filter'])
    picture_label = str(cfg['picture_label'])
    fps = int(cfg.get('fps') or 30)
    work_w = int(cfg.get('work_w') or 270)
    work_h = int(cfg.get('work_h') or 480)

    if duration <= 0 or not onnx_path.is_file():
        return 2

    dec_graph = f'{picture_filter};[{picture_label}]fps={fps},scale={work_w}:{work_h}:flags=bilinear,format=rgb24[m_in]'
    dec_cmd = [
        ffmpeg, '-nostdin', '-v', 'error', '-ss', str(max(0.0, start)), '-i', str(video),
        '-t', str(duration), '-filter_complex', dec_graph, '-map', '[m_in]',
        '-f', 'rawvideo', '-pix_fmt', 'rgb24', 'pipe:1',
    ]
    enc_cmd = [
        ffmpeg, '-nostdin', '-y', '-v', 'error',
        '-f', 'rawvideo', '-pix_fmt', 'gray', '-s', f'{work_w}x{work_h}', '-r', str(fps), '-i', 'pipe:0',
        '-c:v', 'libx264', '-preset', 'ultrafast', '-crf', '16', '-pix_fmt', 'yuv420p',
        str(dest),
    ]

    frame_bytes = work_w * work_h * 3
    timeout_sec = float(cfg.get('timeout_sec') or max(120.0, duration * 12.0 + 60.0))
    deadline = time.monotonic() + max(5.0, timeout_sec)
    popen_kwargs: dict = {'creationflags': _WIN_NO_WINDOW} if os.name == 'nt' else {}
    dec = None
    enc = None
    succeeded = False
    try:
        net = cv2.dnn.readNetFromONNX(str(onnx_path))
        dec = subprocess.Popen(dec_cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, **popen_kwargs)
        enc = subprocess.Popen(enc_cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **popen_kwargs)
        assert dec.stdout is not None and enc.stdin is not None

        ema: np.ndarray | None = None
        written = 0
        while True:
            if time.monotonic() > deadline:
                return 124
            buf = dec.stdout.read(frame_bytes)
            if len(buf) < frame_bytes:
                break
            rgb = np.frombuffer(buf, dtype=np.uint8).reshape((work_h, work_w, 3))
            small = cv2.resize(rgb, (192, 192), interpolation=cv2.INTER_LINEAR)
            inp = (small.astype(np.float32) / 255.0 - 0.5) / 0.5
            blob = np.transpose(inp, (2, 0, 1))[None, ...]
            net.setInput(blob)
            out = net.forward()
            prob = out[0, 1]
            if ema is None:
                ema = prob.copy()
            else:
                ema = 0.68 * prob + 0.32 * ema
            refined = np.clip((ema - 0.28) / 0.50, 0.0, 1.0)
            mask = cv2.resize((refined * 255.0).astype(np.uint8), (work_w, work_h), interpolation=cv2.INTER_CUBIC)
            mask = cv2.GaussianBlur(mask, (7, 7), 0)
            enc.stdin.write(mask.tobytes())
            written += 1

        enc.stdin.close()
        dec.wait(timeout=30)
        enc.wait(timeout=30)
        if written == 0 or enc.returncode != 0 or not dest.is_file() or dest.stat().st_size == 0:
            dest.unlink(missing_ok=True)
            return 1
        succeeded = True
        return 0
    finally:
        for stream in (
            dec.stdout if dec is not None else None,
            enc.stdin if enc is not None else None,
        ):
            if stream is not None:
                try:
                    stream.close()
                except Exception:
                    pass
        for proc in (dec, enc):
            if proc is not None and proc.poll() is None:
                try:
                    proc.kill()
                    proc.wait(timeout=5)
                except Exception:
                    pass
        if not succeeded:
            try:
                dest.unlink(missing_ok=True)
            except OSError:
                pass


def main() -> int:
    parser = argparse.ArgumentParser(description='Isolated ONNX subject matte worker')
    parser.add_argument('--config', required=True, help='Path to JSON config')
    args = parser.parse_args()
    cfg = json.loads(Path(args.config).read_text(encoding='utf-8'))
    return run_worker(cfg)


if __name__ == '__main__':
    raise SystemExit(main())
