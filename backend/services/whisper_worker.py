"""Isolated subprocess worker for local faster-whisper transcription (Wave 2 2-5).

Runs CTranslate2, PyAV, and Silero VAD / onnxruntime strictly inside a short-lived
child process so any native segfault or OOM cannot kill the main AutoClip backend,
and the OS reclaims all native memory immediately on exit.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import threading
from pathlib import Path


def _write_error(error_file: Path, message: str) -> None:
    tmp = error_file.with_suffix('.tmp')
    try:
        tmp.write_text(json.dumps({'message': message}, ensure_ascii=False), encoding='utf-8')
        os.replace(tmp, error_file)
    finally:
        tmp.unlink(missing_ok=True)


def main() -> int:
    repo_root = str(Path(__file__).resolve().parents[2])
    if repo_root not in sys.path:
        sys.path.insert(0, repo_root)
    os.environ['AUTOCLIP_WHISPER_IN_PROCESS'] = '1'

    parser = argparse.ArgumentParser(description='Isolated faster-whisper transcription worker')
    parser.add_argument('--video', required=True)
    parser.add_argument('--output', required=True)
    parser.add_argument('--model', default='base')
    parser.add_argument('--language', default='auto')
    parser.add_argument('--timeout', type=int, default=0)
    parser.add_argument('--error-file', required=True)
    args = parser.parse_args()

    error_file = Path(args.error_file)

    from backend.utils import transcription_progress
    from backend.utils.speech_recognizer import (
        LanguageCode,
        SpeechRecognitionConfig,
        SpeechRecognitionError,
        SpeechRecognizer,
        describe_whisper_failure,
        whisper_worker_events,
    )

    progress_stream = sys.stdout
    sys.stdout = sys.stderr

    def _emit_event(payload: dict) -> None:
        try:
            progress_stream.write(json.dumps(payload, ensure_ascii=False) + '\n')
            progress_stream.flush()
        except Exception:  # noqa: BLE001
            pass

    def _emit_progress(processed: float, total: float) -> None:
        _emit_event({'type': 'progress', 'processed': float(processed), 'total': float(total)})

    rec = SpeechRecognizer.__new__(SpeechRecognizer)
    config = SpeechRecognitionConfig(
        language=LanguageCode(args.language),
        model=args.model,
        timeout=max(0, int(args.timeout)),
    )
    rec.config = config
    rec.available_methods = {}

    stop_hb = threading.Event()

    def _heartbeat_loop() -> None:
        while not stop_hb.wait(10.0):
            _emit_event({'type': 'heartbeat'})

    hb_thread = threading.Thread(target=_heartbeat_loop, name='whisper-worker-hb', daemon=True)
    hb_thread.start()

    try:
        with whisper_worker_events(_emit_event), transcription_progress.reporting_raw(_emit_progress):
            rec._generate_subtitle_whisper_local(Path(args.video), Path(args.output), config)
        return 0
    except SpeechRecognitionError as exc:
        _write_error(error_file, str(exc))
        return 2
    except Exception as exc:  # noqa: BLE001
        _write_error(error_file, describe_whisper_failure(exc))
        return 2
    finally:
        stop_hb.set()
        hb_thread.join(timeout=1.0)


if __name__ == '__main__':
    raise SystemExit(main())
