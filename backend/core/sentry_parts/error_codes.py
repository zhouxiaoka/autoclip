"""Studio exception-to-error-code classification and failure context extraction."""
from __future__ import annotations

import errno
import subprocess


def _sentry():
    from backend.core import sentry_setup

    return sentry_setup


# Windows ERROR_SHARING_VIOLATION / ERROR_LOCK_VIOLATION. A PermissionError
# without one of these codes is a different denial (metadata, a directory) and
# stays unexpected so it is still reported.
_SHARING_WINERRORS = frozenset({32, 33})
_DISK_ERRNOS = frozenset({errno.ENOSPC, errno.EDQUOT, errno.EROFS})
_DISK_WINERRORS = frozenset({112, 39})

_EMPTY_MODEL_REPLY = frozenset({
    "empty completion",
    "invalid completion",
    "completion was not an object",
    "choices",
})

_PIPELINE_FAILURE_STAGES = {
    "INGEST": "ingest",
    "SUBTITLE": "subtitle",
    "ANALYZE": "analyze",
    "HIGHLIGHT": "analyze",
    "EXPORT": "render",
}


def studio_error_code(error: Exception) -> str:
    s = _sentry()
    studio_codes = s.STUDIO_ERROR_CODES
    from backend.core.project_cancellation import JobStopped, ServiceRestarted

    if type(error).__name__ == "JobDurationExceeded":
        return "job_budget"
    if isinstance(error, JobStopped):
        return "cancelled"
    if isinstance(error, ServiceRestarted):
        return "service_restarted"
    if type(error).__name__ == "QuotaExhausted":
        return "provider_error"
    if type(error).__name__ == "CallPaused":
        code = getattr(error, "code", None)
        return code if isinstance(code, str) and code in studio_codes else "provider_error"
    from backend.pipeline.failures import PipelineFailure
    from backend.services.studio.intelligence import VisionRequestError

    if isinstance(error, (VisionRequestError, PipelineFailure)):
        if error.code in studio_codes:
            return error.code
        if error.code in ("vision_unsupported", "invalid_input"):
            return "validation"
        if error.code == "insufficient_quota":
            return "provider_error"
    from backend.core.failure_attribution import frozen_error_code

    frozen = frozen_error_code(error)
    if frozen in studio_codes:
        return frozen
    if type(error).__name__ == "ModelDownloadFailed":
        code = getattr(error, "code", None)
        if isinstance(code, str) and code in studio_codes:
            return code
    if isinstance(error, subprocess.TimeoutExpired):
        return "timeout"
    from backend.core.file_lock import LockTimeout

    if isinstance(error, LockTimeout):
        return "store_lock_timeout"
    try:
        from openai import APIError
    except ImportError:
        APIError = ()
    if isinstance(error, APIError):
        from backend.pipeline.failures import model_call_error_code

        return model_call_error_code(error)
    if isinstance(error, FileNotFoundError):
        return "missing_resource"
    from backend.core.failure_attribution import ModelResponseInvalid

    if isinstance(error, ModelResponseInvalid):
        return ModelResponseInvalid.error_code
    from backend.core.failure_codes import UserFacingError

    if isinstance(error, UserFacingError):
        code = getattr(error, "code", None)
        if isinstance(code, str) and code in studio_codes:
            return code
    if _empty_model_reply(error):
        return "invalid_response"
    try:
        from pydantic import ValidationError as PydanticValidationError
    except ImportError:
        PydanticValidationError = ()
    if PydanticValidationError and isinstance(error, PydanticValidationError):
        return "invalid_response"
    if type(error).__name__ in ("DownloadError", "ExtractorError"):
        from backend.utils import download_recovery

        text = str(error or "")
        mapped = download_recovery._link_failure(text) or download_recovery.classify_download_error_text(text)
        if mapped and mapped[0] in studio_codes:
            return mapped[0]
        lowered = text.lower()
        if any(
            tok in lowered
            for tok in (
                "http error 403",
                "http error 412",
                "http error 429",
                "sign in",
                "cookies",
                "login",
                "captcha",
                "bot",
                "private",
                "age-restricted",
                "confirm your age",
            )
        ):
            return "source_blocked"
        if any(
            tok in lowered
            for tok in ("http error 404", "http error 410", "not found", "unavailable", "removed", "deleted")
        ):
            return "source_not_found"
        return "source_unreadable"
    if isinstance(error, ValueError):
        return "validation"
    if type(error) is RuntimeError and str(error).startswith("渲染镜头失败"):
        return "frame_extract_failed"
    io_code = _local_io_code(error)
    if io_code:
        return io_code
    network_code = _transport_code(error)
    if network_code:
        return network_code
    return "unexpected"


def _local_io_code(error: BaseException) -> str | None:
    """Known local I/O failures that must not be stored as unexpected."""
    if isinstance(error, subprocess.CalledProcessError):
        return "frame_extract_failed"
    if isinstance(error, OSError):
        winerr = getattr(error, "winerror", None)
        if winerr in _SHARING_WINERRORS:
            return "file_locked"
        if getattr(error, "errno", None) in _DISK_ERRNOS or winerr in _DISK_WINERRORS:
            return "disk"
    return None


def _transport_code(error: BaseException) -> str | None:
    """Direct HTTP/network/TLS transport errors raised outside openai.APIError."""
    import ssl

    httpx_timeout: list[type[BaseException]] = []
    httpx_request: list[type[BaseException]] = []
    for mod_name in ("httpx", "httpx2"):
        try:
            mod = __import__(mod_name)
            httpx_timeout.append(mod.TimeoutException)
            httpx_request.append(mod.RequestError)
        except (ImportError, AttributeError):
            pass
    if httpx_timeout and isinstance(error, tuple(httpx_timeout)):
        return "timeout"
    if isinstance(error, (ConnectionError, ssl.SSLError, *httpx_request)):
        return "network"
    return None


def _empty_model_reply(error: Exception) -> bool:
    return str(error).strip().lower() in _EMPTY_MODEL_REPLY


def studio_failure_context(error: Exception, phase: str) -> dict:
    """Where an automatic run failed and, for a MODEL failure only, the provider HTTP status/upstream type
    without messages or URLs. Built by THE snapshot factory (failure_attribution.build_attribution)."""
    from backend.core.failure_attribution import build_attribution, export_attribution
    from backend.pipeline.failures import PipelineFailure
    from backend.services.studio.intelligence import VisionRequestError

    stage = phase
    if isinstance(error, PipelineFailure):
        stage = _PIPELINE_FAILURE_STAGES.get(error.stage, phase)
    elif isinstance(error, VisionRequestError) and phase != "screening":
        stage = "vision"
    snap = build_attribution(error, failure_stage=stage)
    fields = export_attribution(snap)
    out = {k: fields[k] for k in ("failure_stage", "http_status", "upstream_error_type") if k in fields} or {
        "failure_stage": stage
    }
    if _sentry().studio_error_code(error) == "unexpected" and "upstream_error_type" not in out and "http_status" not in out:
        from backend.core.failure_attribution import unexpected_type_of

        ut = unexpected_type_of(error)
        if ut:
            out["unexpected_type"] = ut
    if type(error).__name__ == "QuotaExhausted":
        out["upstream_error_type"] = "insufficient_quota"
        out["quota_precheck"] = getattr(error, "quota_precheck", "exhausted") or "exhausted"
        out["billable_calls_before_failure"] = 0
    elif getattr(error, "code", None) == "insufficient_quota" and "upstream_error_type" not in out:
        out["upstream_error_type"] = "insufficient_quota"
    return out
