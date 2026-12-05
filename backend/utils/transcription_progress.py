"""Transcription progress by processed audio duration (RC156 Win QA #14).

A 35-minute source spent ~6 minutes in local Whisper while the UI only showed the
fixed SUBTITLE checkpoints (10% / 13% / 16%). Transcribers report how far into
the audio they are; whoever started the transcription decides where it shows.
"""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from typing import Callable, Optional
import logging

from backend.core.job_budget import JobDurationExceeded
from backend.core.project_cancellation import JobStopped, ServiceRestarted

logger = logging.getLogger(__name__)

_reporter: ContextVar[Optional[Callable[[float], None]]] = ContextVar('transcription_progress', default=None)
_raw_reporter: ContextVar[Optional[Callable[[float, float], None]]] = ContextVar('transcription_progress_raw', default=None)


@contextmanager
def reporting(callback: Callable[[float], None]):
    token = _reporter.set(callback)
    try:
        yield
    finally:
        _reporter.reset(token)


@contextmanager
def reporting_raw(callback: Callable[[float, float], None]):
    """Receive raw `(processed_sec, total_sec)` updates without changing UI fractional callbacks."""
    token = _raw_reporter.set(callback)
    try:
        yield
    finally:
        _raw_reporter.reset(token)


def report(processed_sec, total_sec) -> None:
    """Report `processed_sec` of `total_sec` audio transcribed. Display failures never stop transcription."""
    callback = _reporter.get()
    raw_callback = _raw_reporter.get()
    if callback is None and raw_callback is None:
        return
    try:
        processed, total = float(processed_sec or 0), float(total_sec or 0)
    except (TypeError, ValueError):
        return
    if total <= 0:
        return
    if raw_callback is not None:
        try:
            raw_callback(processed, total)
        except (FileNotFoundError, JobStopped, ServiceRestarted, JobDurationExceeded):
            raise
        except Exception as error:  # noqa: BLE001
            logger.debug('Raw transcription progress callback failed: %s', type(error).__name__)
    if callback is None:
        return
    fraction = min(1.0, max(0.0, processed / total))
    try:
        callback(fraction)
    except (FileNotFoundError, JobStopped, ServiceRestarted, JobDurationExceeded):
        raise  # Stop signals are control flow, never a display-only failure.
    except Exception as error:  # noqa: BLE001
        logger.debug('Transcription progress display failed: %s', type(error).__name__)
