"""Opt-in independent speech coverage check before captioned Studio rendering.

The default Studio QA remains asynchronous and observational. The explicit
qa_gate_blocking=block mode refuses source-language caption exports if a fresh
Whisper pass finds a sustained spoken phrase absent from the source SRT.
"""
from __future__ import annotations

import difflib
import re
import subprocess
import tempfile
from pathlib import Path

from backend.core.failure_codes import UserFacingError
from backend.utils.ffmpeg_utils import get_ffmpeg_path

WORD = re.compile(r"\w+(?:['’]\w+)?", re.UNICODE)
WINDOW = 14.0
STEP = 12.0


def _tokens(text: str) -> list[str]:
    return [re.sub(r"[\W_]+", "", match.casefold()) for match in WORD.findall(text)]


def missing_phrases(caption_words: list[str], heard_words: list[str], *, minimum=3) -> list[tuple[int, int]]:
    """Report only sustained independent ASR omissions, not punctuation noise."""
    captions = [w for phrase in caption_words for w in _tokens(phrase)]
    heard = [w for phrase in heard_words for w in _tokens(phrase)]
    matching = difflib.SequenceMatcher(None, captions, heard, autojunk=False)
    return [(j, k) for change, _a, _b, j, k in matching.get_opcodes()
            if change in {"insert", "replace"} and k - j >= minimum]


def _independent_words(audio: Path, model: str) -> list[dict]:
    from backend.utils.speech_recognizer import (
        LanguageCode, SpeechRecognitionConfig, SpeechRecognitionMethod, SpeechRecognizer,
    )
    from backend.utils.word_timing import load_word_timing

    out = audio.with_suffix(".srt")
    config = SpeechRecognitionConfig(
        method=SpeechRecognitionMethod.WHISPER_LOCAL,
        language=LanguageCode.AUTO,
        model=model,
        enable_fallback=False,
    )
    SpeechRecognizer(config).generate_subtitle(audio, out, config)
    segments = load_word_timing(out)
    if not segments:
        raise UserFacingError("Caption QA could not obtain independent word timings.", code="subtitle_setup")
    return [word for segment in segments for word in segment["words"]]


def require_caption_coverage(video: Path, scenes, entries) -> None:
    """Block unsafe exports without modifying the original SRT or source video.

    Overlapping windows catch speech omitted by an earlier complete-audio
    Whisper pass, which was the problem in the 1hood v14 caption track.
    """
    from backend.core import project_cancellation
    from backend.pipeline.quality import to_seconds
    from backend.services import ai_model_settings, whisper_runtime
    from backend.services.whisper_model_manager import get_model_manager

    settings = ai_model_settings.load()
    model = settings.transcription.model if settings and settings.transcription.provider == "whisper_local" else None
    if not model or not whisper_runtime.is_installed() or not get_model_manager().get_local_model_path(model):
        raise UserFacingError("Caption QA requires a downloaded local Whisper model.", code="subtitle_setup")
    if not entries:
        raise UserFacingError("No captions available for speech verification.", code="subtitle_setup")
    video = Path(video)
    with tempfile.TemporaryDirectory(prefix="autoclip-caption-qa-") as working:
        folder = Path(working)
        clip_id = 0
        for scene in scenes:
            start, stop = float(scene.start), float(scene.end)
            if stop - start < 1:
                raise UserFacingError('This scene is too short for strict speech verification.', code='subtitle_setup')
            captions = [
                entry for entry in entries
                if to_seconds(entry["start_time"]) < stop and to_seconds(entry["end_time"]) > start
            ]
            if not captions:
                raise UserFacingError("Caption coverage is missing for a selected scene.", code="subtitle_setup")
            expected = [str(row.get("text") or "") for row in captions]
            spoken: list[str] = []
            cursor = start
            while cursor < stop - 0.05:
                project_cancellation.checkpoint()
                chunk_end = min(stop, cursor + WINDOW)
                wav = folder / f"clip-{clip_id}.wav"
                subprocess.run([
                    get_ffmpeg_path(), "-nostdin", "-v", "error",
                    "-ss", f"{cursor:.3f}", "-t", f"{chunk_end-cursor:.3f}",
                    "-i", str(video), "-vn", "-map", "0:a:0",
                    "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le", str(wav),
                ], check=True, timeout=max(30, min(180, (chunk_end-cursor)*5)))
                try:
                    recognised = _independent_words(wav, model)
                except UserFacingError:
                    raise
                except Exception as exc:
                    raise UserFacingError(
                        "Caption QA transcription failed. Check the local speech model.",
                        code="subtitle_setup",
                    ) from exc
                lower = cursor if cursor == start else cursor + 1
                upper = chunk_end if chunk_end == stop else chunk_end - 1
                spoken.extend(
                    str(row["text"]) for row in recognised
                    if lower <= cursor + (float(row["start"])+float(row["end"]))/2 < upper
                )
                clip_id += 1
                if chunk_end == stop:
                    break
                cursor += STEP
            if not spoken:
                raise UserFacingError("Caption QA could not verify spoken audio.", code="subtitle_setup")
            if missing_phrases(expected, spoken):
                raise UserFacingError(
                    f"Captions may omit spoken words near {start:.0f}–{stop:.0f} seconds; review before export.",
                    code="subtitle_setup",
                )
