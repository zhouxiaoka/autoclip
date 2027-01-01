"""Studio job orchestration facade. Composes cohesive domain modules from `jobs_parts/`."""

import logging
from concurrent.futures import ThreadPoolExecutor
from time import monotonic, sleep  # noqa: F401

from backend.core.sentry_setup import capture_studio_exception  # noqa: F401
from backend.pipeline.failures import (  # noqa: F401
    AttributedPipelineFailure as ContentPipelineFailure,
)
from backend.services.studio import audio, intelligence, store  # noqa: F401
from backend.services.studio.intelligence import (  # noqa: F401
    VisionRequestError,
    analyze,
    make_drafts,
)
from backend.services.studio.jobs_parts.content_analysis import (  # noqa: F401
    _SUBTITLE_STAGE_TRANSIENT_CODES,
    _SUBTITLE_VISUAL_FALLBACK_CODES,
    BURNED_LANGUAGE_PROMPT,
    MAX_DRAFT_OVERLAP,
    SUBTITLE_VISUAL_FALLBACK_MESSAGE,
    ContentRunError,
    _apply_strategy,
    _burned_caption_language,
    _can_fallback_subtitle_to_visual,
    _can_fallback_visual_to_subtitle,
    _caption_mask,
    _complete_thought_bounds,
    _content_drafts,
    _distinct_ranges,
    _drafts_from_content_clips,
    _overlap_share,
    _snapshotted_captions,
    _source_has_burned_subtitles,
    run_content,
)
from backend.services.studio.jobs_parts.framing_packaging import (  # noqa: F401
    INTERVIEW_WINDOW,
    _ai_cover_job,
    _apply_framing,
    _apply_packaging,
    _audience_title,
    _content_key,
    _design_covers,
    _draft_has_speech_subtitles,
    _draft_source_language,
    _fit_platform_limit,
    _framing_cues,
    _local_speaker_framing,
    _packaging_inputs,
    _posts_for,
    _prefetch_packaging,
    _prepare_speaker_framing,
    _project_strategy,
    _speaker_framing,
    _update_cover_job,
    _variant_picture_layout,
    ai_cover_status,
    request_ai_cover,
    update_post,
)
from backend.services.studio.jobs_parts.ingest import (  # noqa: F401
    _CHINESE_SUBTITLE_SCRIPTS,
    _INLINE_CAPTION_TAG_RE,
    _MERGE_POSTPROCESSORS,
    _NON_SPEECH_SUBTITLE_KEYS,
    _SRT_TIMING_RE,
    INSPECT_SOCKET_TIMEOUT,
    MIN_PLATFORM_CUES,
    MIN_SOURCE_HEIGHT,
    RETRY_CLIENTS,
    _chinese_subtitle_code,
    _chinese_subtitle_script,
    _classify_landed_source,
    _clean_auto_caption_srt,
    _ensure_source_resolution,
    _fetch_platform_subtitles,
    _info_has_audio,
    _info_max_height,
    _info_thumbnail,
    _platform_auto_subtitle_code,
    _platform_subtitle_code,
    _srt_ts_to_seconds,
    _video_height,
    download,
    download_progress_hook,
    ensure_project_thumbnail,
    inspect_url,
)
from backend.services.studio.jobs_parts.pipeline import (  # noqa: F401
    _add_confirmed_drafts,
    _check_production_route,
    _dispatch_confirmed_plan,
    _download_twitch_replay,
    _inspect,
    _pending_obs_replay,
    _pending_twitch_replay,
    _prepare_obs_replay,
    _produce_selected,
    _remake_layouts,
    _run_rescreen_clips,
    _untracked_subtitle_crop,
    confirm_project,
    inspect_project,
    rescreen_project,
)
from backend.services.studio.jobs_parts.render_export import (  # noqa: F401
    _build_plain_fallback_draft,
    _has_render_complexity,
    _is_plain_fallback_eligible,
    _is_transient_render_error,
    _render,
    _sanitize_render_error_detail,
    apply_layered_cutaway_hook,
    export,
    export_variant,
    template_export_kwargs,
)
from backend.services.studio.jobs_parts.state import (  # noqa: F401
    _BUDGETED_STAGES,
    _carried_progress,
    _fail_generation,
    _finish_generation,
    _freeze_phase_identity,
    _generation_route,
    _is_cancelled_record,
    _is_cancelled_render_job,
    _is_job_budget_error,
    _is_stale_or_cancelled_production_task,
    _mark_stopped_project_if_processing,
    _project_has_subtitle,
    _still_this_run,
    _sync_variant_status,
    _tracked,
    cancel_project,
    mark_project,
    source,
)
from backend.services.studio.jobs_parts.automotion_beta import (  # noqa: F401
    _run_automotion_beta_job,
    _run_progressive_automotion_batch,
    public_automotion_beta,
    request_automotion_beta,
    schedule_progressive_automotion,
    switch_automotion_beta_version,
    wait_for_project_automotion,
)
from backend.services.studio.jobs_parts.variants import (  # noqa: F401
    AUTO_RENDER_LIMIT,
    LONG_ONLY_KEY,
    LONG_SKIP_REASON,
    SCORE_KEY,
    _auto_generate,
    _automatic_drafts,
    _build_budget_rescue_outputs,
    _dispatch_pending_variants,
    _draft_duration,
    _draft_usable,
    _eligible_for_platform,
    _ensure_long_coverage,
    _grow_span,
    _initial_derive,
    _known_source_duration,
    _pick_long_run,
    _platforms_are_long,
    _produce_on_demand,
    _queue_best_first,
    _record_long_skips,
    _render_limit,
    _retry_parent,
    _score,
    _start_preparing,
    _submit_on_demand,
    _submit_production,
    _variant_attempt,
    append_platform_variants,
    produce_variant,
    resumable_failed_variants,
    retry_failed_variants,
    retry_variant,
)
from backend.services.studio.models import Draft, Scene  # noqa: F401
from backend.services.studio.project_completion import (
    sync_project_completion,  # noqa: F401
)
from backend.services.studio.render import render_draft  # noqa: F401

logger = logging.getLogger(__name__)
executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="studio")
# Local encodes are CPU-bound: run one at a time on its own worker so screening and
# analysis of other imports never wait behind a render queue.
render_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="studio-render")
cover_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="studio-cover")
# Strict single-concurrency executor for progressive background AutoMotion enhancement
# so Chromium/FFmpeg never contend across multiple clips.
automotion_auto_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="studio-am-auto")
_cancelled_projects: set[str] = set()

# Canonical progress messages referenced by jobs_parts and verified by frontend i18n contracts.
PRODUCTION_MESSAGE = '正在制作可发布成片'
GENERATING_OUTPUTS_MESSAGE = '正在生成可发布成片'
RETRYING_VARIANT_MESSAGE = '正在重试成片版本'
MERGE_MESSAGE = '正在合并音视频'
