"""Transcription progress throttling and Studio progress-bar mirroring."""
from __future__ import annotations

import logging
import time

logger = logging.getLogger("backend.services.simple_pipeline_adapter")

STUDIO_TRANSCRIBING_MESSAGE = '正在生成字幕'
STUDIO_PRODUCTION_MESSAGE = '正在制作可发布成片'

# Transcription is the slow part of SUBTITLE (minutes for a long talk), so it gets almost the whole
# stage band: sub-steps 5 → 95 of SUBTITLE, i.e. the project bar moves from 10% to 24% with the audio.
# #301 used sub-steps 25 → 40, which compute_percent turns into only 13% → 16% of the project bar
# (SUBTITLE is the 10–25% band), so the home card sat at 14–16% for the whole run (RC156 #22).
TRANSCRIBE_START_SUBPERCENT = 5
TRANSCRIBE_DONE_SUBPERCENT = 100


def _adapter():
    from backend.services import simple_pipeline_adapter as mod
    return mod


def transcription_subpercent(fraction: float) -> float:
    """SUBTITLE sub-step for `fraction` of the audio transcribed."""
    return TRANSCRIBE_START_SUBPERCENT + 90 * max(0.0, min(1.0, fraction))


class TranscriptionProgress:
    """Show transcription progress as the share of audio already processed (RC156 Win QA #14).

    - Project progress bar (home card, project page): SUBTITLE follows the audio across most of
      its band (10% → 24% of the whole bar) instead of sitting on fixed checkpoints.
    - Studio (managed import): analysis shows 「正在生成字幕 · N%」 with N = processed / total audio.
    Writes are throttled to whole-percent steps at most every `interval` seconds.
    """

    def __init__(self, project_id: str, interval: float = 2.0):
        self.project_id = project_id
        self.interval = interval
        self.last_percent = -1
        self.last_at = None

    def __call__(self, fraction: float) -> None:
        from backend.core.project_cancellation import checkpoint
        checkpoint(self.project_id)  # deleted mid-transcription: stop Whisper (RC156 #12)
        percent = int(fraction * 100)
        now = time.monotonic()
        if percent <= self.last_percent or (percent < 100 and self.last_at is not None and now - self.last_at < self.interval):
            return
        self.last_percent, self.last_at = percent, now
        _adapter().emit_progress(self.project_id, "SUBTITLE", "正在使用AI生成字幕...", subpercent=transcription_subpercent(fraction))
        self._studio(lambda analysis: analysis.update(message=STUDIO_TRANSCRIBING_MESSAGE, percent=percent))

    def _studio(self, update) -> None:
        self.studio_update(self.project_id, update)

    @staticmethod
    def studio_update(project_id: str, update) -> None:
        from backend.services.studio import store
        try:
            if not (store.directory(project_id) / 'metadata' / 'studio.json').is_file():
                return  # legacy project: never create Studio state
            def mutate(data):
                analysis = data.get('analysis')
                if isinstance(analysis, dict) and analysis.get('status') == 'running' and analysis.get('phase') == 'production':
                    update(analysis)
            store.change(project_id, mutate)
        except FileNotFoundError:
            raise
        except Exception as error:  # noqa: BLE001 - progress display never fails the pipeline
            logger.debug('Studio transcription progress skipped: %s', type(error).__name__)

    @classmethod
    def finish_studio(cls, project_id: str) -> None:
        """Leave the production message, and keep a project-scale percent.

        The audio share (0–100) must not stay on screen as 100% while the rest
        of the run continues, and it must not disappear. The number is the
        SUBTITLE band (simple_progress), or whatever the project bar already
        reached if that is further along.
        """
        from backend.services.simple_progress import compute_percent

        def restore(analysis):
            if analysis.get('message') != STUDIO_TRANSCRIBING_MESSAGE:
                return
            analysis['message'] = STUDIO_PRODUCTION_MESSAGE
            percent = compute_percent('SUBTITLE', TRANSCRIBE_DONE_SUBPERCENT)
            previous = analysis.get('progress_percent')
            if isinstance(previous, (int, float)):
                percent = max(percent, int(previous))
            analysis['percent'] = percent
            analysis['progress_percent'] = percent
            analysis['progress_stage'] = analysis.get('progress_stage') or 'SUBTITLE'
            analysis['progress_approximate'] = False
        try:
            cls.studio_update(project_id, restore)
        except FileNotFoundError:
            pass


def mirror_studio_progress(project_id: str, stage: str, percent: int, message: str, *, approximate: bool) -> None:
    """Mirror one simple_progress snapshot into a running Studio production.

    Download and transcription keep their own measured `percent` (bytes / audio).
    The project bar lives in `progress_percent`. After transcription, `percent`
    follows the project bar so the results page never goes blank.
    DONE is not mirrored: the content pipeline finishes before Studio renders,
    and 100% is reserved for a run that has actually finished.
    """
    if not project_id or stage == 'DONE':
        return
    shown = max(0, min(99, int(percent)))

    def update(analysis):
        previous = analysis.get('progress_percent')
        if isinstance(previous, (int, float)) and shown < int(previous):
            kept = int(previous)
        else:
            kept = shown
        if (
            analysis.get('progress_percent') == kept
            and analysis.get('progress_stage') == stage
            and analysis.get('progress_message') == message
            and analysis.get('progress_approximate') is approximate
            and (analysis.get('message') == STUDIO_TRANSCRIBING_MESSAGE or analysis.get('percent') == kept)
        ):
            return
        if analysis.get('progress_stage') != stage or not isinstance(analysis.get('progress_since'), int):
            analysis['progress_since'] = int(time.time())
        analysis['progress_percent'] = kept
        analysis['progress_stage'] = stage
        analysis['progress_message'] = message
        analysis['progress_approximate'] = approximate
        if analysis.get('message') != STUDIO_TRANSCRIBING_MESSAGE:
            analysis['percent'] = kept

    TranscriptionProgress.studio_update(project_id, update)
