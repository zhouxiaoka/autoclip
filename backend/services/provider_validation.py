"""Settings-page provider access check facade; composes `provider_validation_parts/`.

Image/audio connections check account model access without paid generation. Chat models
also run a quick structured-JSON probe (or an F2 3x outline trial run). Save may persist
a failed result (marked red); generation blocks failed checks while permitting transient
errors. Never returns keys or raw provider error text.
"""
from __future__ import annotations

from backend.core.llm_providers import (  # noqa: F401
    is_local_url,
    uses_max_completion_tokens,
)
from backend.core.provider_model_fetch import (  # noqa: F401
    AccountModelList,
    get_models as fetch_account_models,
    list_account_models,
)
from backend.core.upstream_errors import (  # noqa: F401
    ClassifiedUpstreamError,
    UpstreamErrorType,
)
from backend.services import ai_model_settings as ai_models  # noqa: F401
from backend.services.provider_validation_parts.probe import (  # noqa: F401
    _chat_headers,
    _completion_text,
    _get_models,
    _has_reasoning_output,
    _has_reasoning_text,
    _non_stream_completion,
    _non_stream_completion_text,
    _probe,
    _probe_json_ok,
    _rejects_probe_thinking_400,
    _response_format_400,
    _sse_completion_text,
    _stream_only_400,
)
from backend.services.provider_validation_parts.trial import (  # noqa: F401
    _OUTLINE_PROMPT_PATH,
    _PROMPTS_DIR,
    _TRIAL_JSON_SUFFIX,
    TRIAL_ATTEMPTS,
    TRIAL_ESTIMATE_30MIN_CHARS,
    TRIAL_GAP_SEC,
    TRIAL_MAX_TOKENS,
    TRIAL_REASONING_MAX_TOKENS,
    TRIAL_TIMEOUT,
    _is_context_error,
    _load_outline_prompt,
    _load_trial_sample,
    _parse_trial_json,
    _srt_plain_text,
    _trial_estimate,
    _trial_once,
    trial_run,
)
from backend.services.provider_validation_parts.types_and_errors import (  # noqa: F401
    IMAGE_MODEL_IN_ANALYSIS,
    IMAGE_MODEL_IN_ANALYSIS_HINT,
    JSON_INCOMPATIBLE,
    JSON_INCOMPATIBLE_HINT,
    LOCAL_PROBE_TIMEOUT,
    LOCAL_SERVICE_DOWN_HINT_KEY,
    MODEL_NOT_LISTED_WARNING,
    PROBE_JSON_PROMPT,
    PROBE_MAX_TOKENS,
    PROBE_REASONING_MAX_TOKENS,
    PROBE_TIMEOUT,
    VISION_BLOCK_MESSAGE,
    ValidationResult,
    _as_type,
    _classify,
    _custom_or_local_compat,
    _failed,
    _host,
    _html_or_classify,
    _is_loopback_url,
    _json_incompatible_error,
    _local_service_down,
    _models_unsupported,
    _ok,
    _ProbeClassified,
    _recommended_analysis_model,
    _with_detail,
)
from backend.services.provider_validation_parts.validation import (  # noqa: F401
    _validate_chatgpt_subscription,
    _validate_resolved,
    fetch_list_for_connection,
    resolve_fetch_base,
    validate_connection,
    validate_connection_with_probe,
)
