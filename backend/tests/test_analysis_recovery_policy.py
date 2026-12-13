"""Unit tests for declarative AnalysisRecoveryPolicy and shared llm_retry transport helpers."""
from __future__ import annotations

import pytest

from backend.core.failure_codes import UserFacingError
from backend.core.job_budget import JobDurationExceeded
from backend.core.llm_retry import (
    has_thinking_params,
    is_gemini_thinking_rejection,
    should_failover_http_error,
    strip_thinking_params,
)
from backend.core.project_cancellation import JobStopped
from backend.core.upstream_errors import UpstreamErrorType
from backend.pipeline.failures import AttributedPipelineFailure
from backend.services.studio.intelligence import VisionRequestError
from backend.services.studio.jobs_parts.recovery_policy import (
    DEFAULT_RECOVERY_POLICY,
    extract_error_signals,
)


def test_extract_error_signals_reads_attribution_http_status() -> None:
    err = AttributedPipelineFailure("ANALYZE", "upstream 503", code="provider_error")
    err.attribution = {"http_status": 503}
    sig = extract_error_signals(err)
    assert sig.stage == "ANALYZE"
    assert sig.direct_code == "provider_error"
    assert sig.http_status == 503


@pytest.mark.parametrize(
    ("code", "http_status", "expected"),
    [
        ("provider_error", 503, True),
        ("rate_limited", 429, True),
        ("timeout", None, True),
        ("authentication", 401, False),
        ("insufficient_quota", 402, False),
        ("forbidden", 403, False),
        ("llm_not_configured", None, False),
        ("cancelled", None, False),
    ],
)
def test_policy_subtitle_analyze_rescue_table(code: str, http_status: int | None, expected: bool) -> None:
    err = AttributedPipelineFailure("ANALYZE", "boom", code=code)
    if http_status is not None:
        err.http_status = http_status
    assert DEFAULT_RECOVERY_POLICY.can_rescue_subtitle_analyze(err) is expected


def test_policy_visual_local_quick_cut_respects_hard_stops() -> None:
    assert DEFAULT_RECOVERY_POLICY.can_rescue_visual_local_quick_cut(
        VisionRequestError("output_truncated", "truncated")
    ) is True
    assert DEFAULT_RECOVERY_POLICY.can_rescue_visual_local_quick_cut(TimeoutError("timed out")) is True
    assert DEFAULT_RECOVERY_POLICY.can_rescue_visual_local_quick_cut(ValueError("bad")) is False
    assert DEFAULT_RECOVERY_POLICY.can_rescue_visual_local_quick_cut(JobStopped("stop")) is False
    assert DEFAULT_RECOVERY_POLICY.can_rescue_visual_local_quick_cut(JobDurationExceeded()) is False
    assert DEFAULT_RECOVERY_POLICY.can_rescue_visual_local_quick_cut(
        VisionRequestError("authentication", "401", http_status=401)
    ) is False
    assert DEFAULT_RECOVERY_POLICY.can_rescue_visual_local_quick_cut(
        UserFacingError("no vision", code="vision_unsupported")
    ) is False


def test_shared_llm_retry_thinking_and_failover_helpers() -> None:
    body = {"model": "qwen", "enable_thinking": False, "thinking": {"type": "disabled"}, "stream": True}
    assert has_thinking_params(body) is True
    stripped = strip_thinking_params(body)
    assert stripped == {"model": "qwen", "stream": True}
    assert has_thinking_params(stripped) is False

    assert is_gemini_thinking_rejection(400, {"thinking_level": "low"}, "Unknown field thinkingLevel") is True
    assert is_gemini_thinking_rejection(500, {"thinking_level": "low"}, "thinkingLevel") is False
    assert is_gemini_thinking_rejection(400, {"model": "gemini"}, "thinkingLevel") is False

    assert should_failover_http_error(UpstreamErrorType.RATE_LIMITED, 429, "rate limit") is True
    assert should_failover_http_error(UpstreamErrorType.INVALID_KEY, 401, "bad key") is False
    assert should_failover_http_error(UpstreamErrorType.INSUFFICIENT_QUOTA, 429, "quota") is False
    assert (
        should_failover_http_error(
            UpstreamErrorType.MODEL_NOT_FOUND, 404, "not found", exclude_model_not_found=True
        )
        is False
    )
