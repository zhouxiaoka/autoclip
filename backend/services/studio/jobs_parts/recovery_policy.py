"""Declarative recovery & cross-route fallback policy for Studio content analysis.

Centralizes all Subtitle <-> Visual <-> Deterministic Local Quick-Cut recovery
rules, hard-stop error boundaries (auth, billing/quota, cancellation, budget),
and deterministic draft salvage helpers so ``content_analysis.py`` stays a
readable orchestrator rather than accumulating scattered frozensets.
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from backend.core.failure_attribution import ModelResponseInvalid
from backend.core.failure_codes import UserFacingError
from backend.core.sentry_setup import studio_error_code
from backend.pipeline.failures import (
    AttributedPipelineFailure as ContentPipelineFailure,
    PipelineFailure,
)
from backend.services.studio.intelligence import VisionRequestError
from backend.services.studio.jobs_parts._facade import jobs_facade

logger = logging.getLogger("backend.services.studio.jobs")

SUBTITLE_VISUAL_FALLBACK_MESSAGE = '字幕识别暂不可用，已自动切换为画面分析继续制作。'


@dataclass(frozen=True)
class ErrorSignals:
    """Normalized error metadata extracted once per recovery decision."""

    direct_code: str
    upstream_code: str
    studio_code: str
    http_status: int | None
    stage: str


def extract_error_signals(error: BaseException) -> ErrorSignals:
    """Extract normalized error codes, HTTP status, and pipeline stage once."""
    direct_code = str(getattr(error, 'code', None) or getattr(error, 'error_code', None) or '').strip().lower()
    upstream_code = str(getattr(error, 'upstream_error_type', None) or '').strip().lower()
    http_status = getattr(error, 'http_status', None)
    if http_status is None:
        attr = getattr(error, 'attribution', None)
        if isinstance(attr, dict):
            http_status = attr.get('http_status')
        elif attr is not None:
            http_status = getattr(attr, 'http_status', None)
    stage = str(getattr(error, 'stage', '') or '').strip().upper()
    try:
        coarse = (studio_error_code(error) or '').strip().lower()
    except Exception:  # noqa: BLE001
        coarse = ''
    return ErrorSignals(
        direct_code=direct_code,
        upstream_code=upstream_code,
        studio_code=coarse,
        http_status=http_status if isinstance(http_status, int) else None,
        stage=stage,
    )


def _is_hard_stop_upstream_error(error: BaseException) -> bool:
    """True when the shared upstream classifier flags auth/permission/quota/endpoint errors."""
    try:
        from backend.core.upstream_errors import UpstreamErrorType, classify_exception

        classified = classify_exception(error)
        return classified.error_type in {
            UpstreamErrorType.INVALID_KEY,
            UpstreamErrorType.PERMISSION_DENIED,
            UpstreamErrorType.INSUFFICIENT_QUOTA,
            UpstreamErrorType.BAD_ENDPOINT,
        }
    except Exception:  # noqa: BLE001
        return False


def _is_control_flow_stop(error: BaseException) -> bool:
    """True for cancellation, restart, or job budget exceptions that must never be swallowed."""
    from backend.core.job_budget import JobDurationExceeded
    from backend.core.project_cancellation import JobStopped, ProjectDeleted, ServiceRestarted

    return isinstance(error, (JobDurationExceeded, JobStopped, ProjectDeleted, ServiceRestarted))


@dataclass(frozen=True)
class AnalysisRecoveryPolicy:
    """Single source of truth for Studio analysis fallback & salvage transitions."""

    hard_stop_http_statuses: frozenset[int] = frozenset({401, 402, 403})
    transient_http_statuses: frozenset[int] = frozenset({429, 500, 502, 503, 504})

    # Subtitle -> Visual route fallback
    subtitle_to_visual_codes: frozenset[str] = frozenset({
        'transcription_empty',
        'subtitle_setup',
        'whisper_not_installed',
        'whisper_install_failed',
        'whisper_model_missing',
        'whisper_model_failed',
    })
    subtitle_stage_transient_codes: frozenset[str] = frozenset({
        'provider_error',
        'timeout',
        'connection',
        'rate_limited',
    })

    # Subtitle ANALYZE/HIGHLIGHT/PRODUCTION -> local_quick_cut salvage
    subtitle_analyze_stages: frozenset[str] = frozenset({'ANALYZE', 'HIGHLIGHT', 'PRODUCTION'})
    subtitle_analyze_rescuable_codes: frozenset[str] = frozenset({
        'provider_error',
        'rate_limited',
        'timeout',
        'connection',
        'invalid_response',
        'upstream_unavailable',
        'timeline_empty',
    })
    subtitle_analyze_non_rescuable_codes: frozenset[str] = frozenset({
        'authentication',
        'auth_failed',
        'invalid_key',
        'forbidden',
        'permission_denied',
        'insufficient_quota',
        'quota_exceeded',
        'billing_required',
        'insufficient_balance',
        'bad_endpoint',
        'model_not_found',
        'llm_not_configured',
        'cancelled',
        'service_restarted',
        'job_budget',
    })

    # Visual -> Subtitle route fallback
    visual_to_subtitle_user_error_codes: frozenset[str] = frozenset({
        'vision_unsupported',
        'vision_unavailable',
        'vision_unavailable_subtitle_fallback',
        'rate_limited',
        'model_timeout',
        'timeout',
        'upstream_error',
        'provider_error',
        'model_unavailable',
    })
    visual_to_subtitle_non_fallback_codes: frozenset[str] = frozenset({
        'authentication',
        'invalid_key',
        'forbidden',
        'insufficient_quota',
        'bad_endpoint',
        'cancelled',
        'service_restarted',
    })

    # Visual -> local_quick_cut salvage
    visual_non_rescuable_codes: frozenset[str] = frozenset({
        'authentication',
        'insufficient_quota',
        'vision_unsupported',
        'provider_model_mismatch',
        'invalid_input',
        'llm_not_configured',
        'budget_exceeded',
    })
    visual_rescuable_codes: frozenset[str] = frozenset({
        'invalid_response',
        'upstream_unavailable',
        'upstream_error',
        'provider_error',
        'output_truncated',
        'rate_limited',
        'timeout',
        'model_timeout',
        'connection',
    })

    def is_hard_stop(self, error: BaseException) -> bool:
        """True for control-flow stops and auth/permission/quota/billing/config errors that must never be swallowed."""
        if _is_control_flow_stop(error):
            return True
        sig = extract_error_signals(error)
        if sig.http_status in self.hard_stop_http_statuses:
            return True
        if (
            sig.direct_code in self.subtitle_analyze_non_rescuable_codes
            or sig.upstream_code in self.subtitle_analyze_non_rescuable_codes
            or sig.studio_code in self.subtitle_analyze_non_rescuable_codes
        ):
            return True
        return _is_hard_stop_upstream_error(error)

    def can_rescue_subtitle_analyze(self, error: BaseException) -> bool:
        """True when a subtitle-route ANALYZE/HIGHLIGHT/PRODUCTION failure is a transient/upstream
        LLM fault that can cleanly salvage deterministic local_quick_cut drafts, while preserving
        auth (401/403), billing/quota (402), config, cancellation, and budget contracts."""
        if not isinstance(error, (ContentPipelineFailure, UserFacingError)):
            return False
        if isinstance(error, UserFacingError) and getattr(error, 'code', None) not in self.subtitle_analyze_rescuable_codes:
            return False
        sig = extract_error_signals(error)
        if sig.stage and sig.stage not in self.subtitle_analyze_stages:
            return False
        if sig.http_status in self.hard_stop_http_statuses:
            return False
        if (
            sig.direct_code in self.subtitle_analyze_non_rescuable_codes
            or sig.upstream_code in self.subtitle_analyze_non_rescuable_codes
        ):
            return False
        if _is_hard_stop_upstream_error(error):
            return False
        return (
            sig.direct_code in self.subtitle_analyze_rescuable_codes
            or sig.http_status in self.transient_http_statuses
        )

    def can_fallback_subtitle_to_visual(
        self,
        error: BaseException,
        plan: dict[str, Any],
        video: Path,
        *,
        allow_content_goal: bool = False,
    ) -> bool:
        """True when a subtitle/ASR failure can cleanly route to multimodal visual analysis."""
        _ = allow_content_goal  # preserved for call-site backward compatibility
        _j = jobs_facade()
        from backend.services.studio.planning import VISUAL_MAX_SOURCE_SEC

        code = getattr(error, 'code', None)
        stage = str(getattr(error, 'stage', '') or '').upper()
        # Honor facade attributes so tests monkeypatching jobs._SUBTITLE_VISUAL_FALLBACK_CODES work.
        eligible_code = (
            code in _j._SUBTITLE_VISUAL_FALLBACK_CODES
            or (stage == 'SUBTITLE' and code in _j._SUBTITLE_STAGE_TRANSIENT_CODES)
        )
        if not eligible_code:
            return False
        analysis_mode = (plan.get('analysis_preferences') or {}).get('analysis_mode') or 'auto'
        if analysis_mode == 'subtitle':
            return False
        source_duration = float(_j.intelligence._probe(video).get('duration') or 0)
        if not (0 < source_duration <= VISUAL_MAX_SOURCE_SEC):
            return False
        if not _j.intelligence.source_frame_analysis_allowed():
            return False
        try:
            return bool(_j.intelligence.ready())
        except Exception as exc:  # noqa: BLE001
            logger.debug('intelligence readiness probe failed (%s)', type(exc).__name__)
            return False

    def can_fallback_visual_to_subtitle(
        self,
        error: BaseException,
        video: Path,
        plan: dict[str, Any] | None,
        project_id: str | None = None,
    ) -> bool:
        """True when a production visual failure can safely degrade to the subtitle analysis route.

        Never masks cancellation, job budget exhaustion, auth/quota/bad-endpoint errors, or silent
        videos lacking an SRT. Also requires either an existing input.srt or ready transcription.
        """
        _j = jobs_facade()
        from backend.services.studio import readiness

        if _is_control_flow_stop(error):
            return False
        sig = extract_error_signals(error)
        is_eligible_user_error = (
            isinstance(error, UserFacingError)
            and sig.direct_code in self.visual_to_subtitle_user_error_codes
        )
        is_json_parse_value_error = isinstance(error, json.JSONDecodeError) or (
            isinstance(error, ValueError)
            and any(tok in str(error).lower() for tok in ('json', 'empty', 'response', 'parse'))
        )
        if not (
            isinstance(
                error,
                (
                    VisionRequestError,
                    ModelResponseInvalid,
                    _j.intelligence.FrameExtractError,
                    TimeoutError,
                    PipelineFailure,
                ),
            )
            or is_eligible_user_error
            or is_json_parse_value_error
        ):
            return False
        if (
            sig.studio_code in self.visual_to_subtitle_non_fallback_codes
            or sig.direct_code in self.visual_to_subtitle_non_fallback_codes
            or sig.upstream_code in self.visual_to_subtitle_non_fallback_codes
        ):
            return False
        analysis_mode = str(((plan or {}).get('analysis_preferences') or {}).get('analysis_mode') or '').strip().lower()
        if analysis_mode == 'visual' and (
            sig.upstream_code == 'provider_model_mismatch' or sig.direct_code == 'invalid_input'
        ):
            return False
        if _is_hard_stop_upstream_error(error):
            return False

        from backend.services.studio.subtitle_codec import (
            SUBTITLE_GENERATED_MAX_BYTES,
            has_usable_subtitle,
        )

        subtitle = None
        if project_id:
            from backend.services.studio.jobs_parts.content_analysis import _resolve_project_srt

            subtitle = _resolve_project_srt(project_id, Path(video))
        else:
            legacy = Path(video).parent / 'input.srt'
            subtitle = legacy if legacy.is_file() else None
        try:
            probed = _j.intelligence._probe(video) or {}
        except Exception as exc:  # noqa: BLE001
            logger.debug('audio stream probe failed (%s)', type(exc).__name__)
            probed = {}
        has_subtitle = has_usable_subtitle(
            subtitle,
            duration=probed.get('duration'),
            max_bytes=SUBTITLE_GENERATED_MAX_BYTES,
        )
        if has_subtitle:
            return True
        if not probed.get('audio'):
            return False
        try:
            asr = readiness.transcription_check() or {}
            return bool(asr.get('ok'))
        except Exception as exc:  # noqa: BLE001
            logger.debug('transcription readiness check failed (%s)', type(exc).__name__)
            return False

    def can_rescue_visual_local_quick_cut(self, error: BaseException) -> bool:
        """Rescue transient/malformed/truncated/rate-limited/5xx vision failures with deterministic
        local_quick_cut drafts, while preserving ValueError, auth, quota, cancellation, and vision_unsupported."""
        from pydantic import ValidationError
        from backend.core.failure_attribution import ModelResponseInvalid

        if _is_control_flow_stop(error):
            return False
        if isinstance(error, (ValidationError, ModelResponseInvalid)):
            return True
        if isinstance(error, ValueError):
            return False
        sig = extract_error_signals(error)
        if sig.http_status in self.hard_stop_http_statuses:
            return False
        if (
            sig.direct_code in self.visual_non_rescuable_codes
            or sig.upstream_code in self.visual_non_rescuable_codes
            or sig.studio_code in self.visual_non_rescuable_codes
        ):
            return False
        if _is_hard_stop_upstream_error(error):
            return False
        if isinstance(error, TimeoutError):
            return True
        if (
            sig.direct_code in self.visual_rescuable_codes
            or sig.upstream_code in self.visual_rescuable_codes
            or sig.studio_code in self.visual_rescuable_codes
        ):
            return True
        return sig.http_status in self.transient_http_statuses


DEFAULT_RECOVERY_POLICY = AnalysisRecoveryPolicy()

# Backward-compatible module-level aliases consumed by content_analysis, jobs facade, and tests.
_SUBTITLE_VISUAL_FALLBACK_CODES = DEFAULT_RECOVERY_POLICY.subtitle_to_visual_codes
_SUBTITLE_STAGE_TRANSIENT_CODES = DEFAULT_RECOVERY_POLICY.subtitle_stage_transient_codes
_RESCUABLE_SUBTITLE_ANALYZE_CODES = DEFAULT_RECOVERY_POLICY.subtitle_analyze_rescuable_codes
_NON_RESCUABLE_SUBTITLE_ANALYZE_CODES = DEFAULT_RECOVERY_POLICY.subtitle_analyze_non_rescuable_codes
_NON_RESCUABLE_VISUAL_CODES = DEFAULT_RECOVERY_POLICY.visual_non_rescuable_codes
_RESCUABLE_VISUAL_CODES = DEFAULT_RECOVERY_POLICY.visual_rescuable_codes


def _should_rescue_subtitle_analyze_with_local_quick_cut(error: BaseException) -> bool:
    return DEFAULT_RECOVERY_POLICY.can_rescue_subtitle_analyze(error)


def _can_fallback_subtitle_to_visual(
    error: BaseException,
    plan: dict[str, Any],
    video: Path,
    *,
    allow_content_goal: bool = False,
) -> bool:
    return DEFAULT_RECOVERY_POLICY.can_fallback_subtitle_to_visual(
        error, plan, video, allow_content_goal=allow_content_goal
    )


def _can_fallback_visual_to_subtitle(
    error: BaseException,
    video: Path,
    plan: dict[str, Any] | None,
    project_id: str | None = None,
) -> bool:
    return DEFAULT_RECOVERY_POLICY.can_fallback_visual_to_subtitle(
        error,
        video,
        plan,
        project_id,
    )


def _should_rescue_visual_with_local_quick_cut(error: Exception) -> bool:
    return DEFAULT_RECOVERY_POLICY.can_rescue_visual_local_quick_cut(error)


def _filter_srt_rows_to_window(rows: list[dict], window: dict | None) -> list[dict]:
    """Filter parsed SRT rows to the user's selected source_window before local slicing."""
    if not rows or not isinstance(window, dict) or window.get('end') is None:
        return rows
    try:
        win_start = float(window.get('start', 0) or 0)
        win_end = float(window['end'])
    except (TypeError, ValueError):
        return rows
    if win_end <= win_start:
        return rows
    from backend.pipeline.quality import to_seconds

    filtered: list[dict] = []
    for row in rows:
        try:
            s = to_seconds(row.get('start_time', 0))
            e = to_seconds(row.get('end_time', 0))
        except Exception:  # noqa: BLE001
            continue
        if e <= win_start or s >= win_end:
            continue
        filtered.append(row)
    return filtered


def _build_visual_local_quick_cut_drafts(project_id: str, video, prefs, plan: dict) -> list[dict]:
    """Build deterministic highlight drafts from source duration/window when vision model fails."""
    try:
        from backend.services.studio import intelligence as _intel

        info = _intel._probe(video) or {}
        total_dur = float(info.get('duration') or 0.0)
    except Exception:  # noqa: BLE001
        total_dur = 0.0
    if total_dur < 6.0:
        return []
    window = (plan.get('overrides') or {}).get('source_window')
    win_start = 0.0
    win_end = total_dur
    if isinstance(window, dict) and window.get('end') is not None:
        try:
            ws = max(0.0, float(window.get('start', 0.0) or 0.0))
            we = min(total_dur, float(window['end']))
            if we - ws >= 6.0:
                win_start, win_end = ws, we
        except (TypeError, ValueError):
            pass
    span = win_end - win_start
    seg_len = min(45.0, max(15.0, span / 3.0))
    count = 1 if span < 28.0 else min(3, max(2, int(span // seg_len)))
    step = span / count
    base_title = str((plan.get('overrides') or {}).get('title') or Path(video).stem or '精彩片段').strip()[:24]
    drafts: list[dict] = []
    for idx in range(count):
        s = round(win_start + idx * step, 2)
        e = round(min(win_end, s + min(seg_len, step)), 2)
        if e - s < 5.0:
            continue
        drafts.append({
            'id': f'visual_lqc_{idx + 1}',
            'title': f'{base_title} #{idx + 1}' if count > 1 else base_title,
            'aspect': getattr(prefs, 'aspect', 'portrait') or 'portrait',
            'scenes': [{'id': f's{idx + 1}', 'start': s, 'end': e}],
            'origin': 'local_quick_cut',
            'fallback_origin': 'local_quick_cut',
        })
    if drafts and isinstance(plan, dict):
        if not plan.get('degrade_reason'):
            plan['degrade_reason'] = 'visual_local_quick_cut_fallback'
        plan['fallback_origin'] = 'local_quick_cut'
    return drafts


def _salvage_srt_local_quick_cut_drafts(
    project_id: str,
    video,
    prefs,
    plan: dict,
    source_duration: float,
    *,
    reason: str = 'empty_drafts',
) -> list[dict]:
    """Build deterministic local_quick_cut drafts from input.srt (window-aware),
    falling back to duration-based visual local_quick_cut when SRT is absent or slices empty."""
    _j = jobs_facade()
    window = (plan.get('overrides') or {}).get('source_window')
    from backend.services.studio.jobs_parts.content_analysis import _resolve_project_srt

    srt_candidate = _resolve_project_srt(project_id, Path(video))
    drafts: list[dict] = []
    if srt_candidate is not None and srt_candidate.is_file():
        try:
            from backend.pipeline import local_fallback_slicer
            from backend.utils.text_processor import TextProcessor

            rows = _filter_srt_rows_to_window(TextProcessor.parse_srt(srt_candidate), window)
            if rows:
                fallback_clips = local_fallback_slicer.slice_locally(rows, video_path=Path(video))
                if fallback_clips:
                    drafts = _j._drafts_from_content_clips(
                        project_id,
                        fallback_clips,
                        prefs,
                        source_duration,
                        window=window,
                        origin='auto-content',
                        include_score=True,
                    )
        except Exception as fb_exc:  # noqa: BLE001
            if _is_control_flow_stop(fb_exc):
                raise
            logger.debug('local_quick_cut SRT rescue skipped on %s (%s): %s', project_id, reason, fb_exc)

    had_prior_degrade = bool(isinstance(plan, dict) and plan.get('degrade_reason'))
    if not drafts and source_duration >= 6.0:
        drafts = _build_visual_local_quick_cut_drafts(project_id, video, prefs, plan)

    if drafts:
        if isinstance(plan, dict):
            if not had_prior_degrade:
                plan['degrade_reason'] = 'subtitle_local_quick_cut_fallback'
            plan['fallback_origin'] = 'local_quick_cut'
        logger.warning(
            'Subtitle route salvaged %d local_quick_cut draft(s) on %s (reason=%s)',
            len(drafts),
            project_id,
            reason,
        )
    return drafts


__all__ = [
    "AnalysisRecoveryPolicy",
    "DEFAULT_RECOVERY_POLICY",
    "ErrorSignals",
    "SUBTITLE_VISUAL_FALLBACK_MESSAGE",
    "_NON_RESCUABLE_SUBTITLE_ANALYZE_CODES",
    "_NON_RESCUABLE_VISUAL_CODES",
    "_RESCUABLE_SUBTITLE_ANALYZE_CODES",
    "_RESCUABLE_VISUAL_CODES",
    "_SUBTITLE_STAGE_TRANSIENT_CODES",
    "_SUBTITLE_VISUAL_FALLBACK_CODES",
    "_build_visual_local_quick_cut_drafts",
    "_can_fallback_subtitle_to_visual",
    "_can_fallback_visual_to_subtitle",
    "_filter_srt_rows_to_window",
    "_salvage_srt_local_quick_cut_drafts",
    "_should_rescue_subtitle_analyze_with_local_quick_cut",
    "_should_rescue_visual_with_local_quick_cut",
    "extract_error_signals",
]
