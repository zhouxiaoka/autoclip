"""Layer 3: Thesis-grounded closure verifier, voice-valley snapper, and non-overlap solver.

Facade module: core implementation is split by responsibility into
``backend/pipeline/editorial_v2/closure_verifier_parts/``.
"""
from __future__ import annotations

import logging
import re

from .closure_verifier_parts.deterministic import (
    _analyze_span_topology,  # noqa: F401
    _find_following_substantive_turn,  # noqa: F401
    _find_trailing_multirow_question_start,  # noqa: F401
    _rollback_inner_row,  # noqa: F401
    _select_crisp_question_start,  # noqa: F401
    _trim_leading_noise_or_intro,  # noqa: F401
    _trim_to_safety_max,  # noqa: F401
    _turn_role_for_row,  # noqa: F401
    _verify_candidate_deterministic,  # noqa: F401
    rollback_trailing_leak,
)
from .closure_verifier_parts.llm_and_overlap import (
    _apply_llm_verdict,  # noqa: F401
    _context_row_bounds,  # noqa: F401
    _parse_llm_verdicts,  # noqa: F401
    _row_for_time,  # noqa: F401
    _run_batched_llm_verification,  # noqa: F401
    _snap_boundary_outside,  # noqa: F401
    resolve_non_overlapping_spans,
    verify_and_close_candidates,
)
from .closure_verifier_parts.valleys import (
    _char_speech_weight,  # noqa: F401
    _min_speaking_duration,  # noqa: F401
    _payoff_is_present,  # noqa: F401
    _span_text,  # noqa: F401
    _split_sentence_spans,  # noqa: F401
    snap_to_voice_valleys,
)

logger = logging.getLogger(__name__)

_VERIFY_BATCH_SIZE = 4
_CTX_BEFORE_SEC = 30.0
_CTX_AFTER_SEC = 45.0
_MAX_SETUP_BEFORE_ANSWER_SEC = 15.0
_MAX_QUESTION_ROW_LEAD_SEC = 18.0
_PREAMBLE_RATIO_TRIGGER = 0.70
_MIN_SUBSTANTIVE_ANSWER_SEC = 10.0
_MAX_GAP_TO_FOLLOWING_ANSWER_SEC = 20.0
_HEAD_VALLEY_LEAD_SEC = 0.08
_TAIL_VALLEY_MAX_PAD_SEC = 0.26
_TAIL_VALLEY_FRAC = 0.55
_MIN_INNER_VALLEY_SEC = 0.18
_DEFAULT_OVERLAP_DROP_RATIO = 0.35

_CJK_CHAR_RE = re.compile(r"[\u4e00-\u9fff\u3040-\u30ff]")
_SENTENCE_BOUNDARY_RE = re.compile(r"(?:[.?!][\"'”」』»]*\s+|[。？！؟۔।॥][.?!。？！؟۔।॥]*[\"'”」』»]*\s*)")
_JSON_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL | re.IGNORECASE)

CLOSURE_VERIFY_PROMPT = """You are a senior video editor verifying candidate clip boundaries for narrative completeness.

For each candidate in `candidates`, inspect its `thesis`, `payoff_quote`, current `[start_row, end_row]`, and the surrounding transcript `context` (formatted with `[T<id> <speaker> <role>]` turn headers and `[pXs]` pause tags).

Choose exactly ONE `action` per candidate:
- `keep_or_polish`: Narrative arc is complete; optionally polish `start_row`/`end_row` to clean sentence and pause boundaries while keeping `payoff_quote` intact.
- `shift_to_answer`: Candidate sits on a host preamble/question without the guest's answer, and the guest's substantive answer immediately follows. Slide `start_row` to the crisp core question (<= 15s before guest starts) and `end_row` to the end of the guest's complete answer.
- `rollback_trailing_leak`: Candidate leaks a trailing unanswered question, topic pivot opener, or truncated clause; roll `end_row` back to the natural conclusion.
- `reject`: Pure intro/outro monologue, host-only preamble with no following answer, or noise/CTA with no standalone insight.

Rules:
- NEVER chop a complete 3-5 minute answer short just to reduce duration (respect `safety_max_sec`).
- NEVER stretch across unrelated topics to meet a minimum length.
- NEVER drop `payoff_quote` when using `keep_or_polish` or `rollback_trailing_leak`.

Return strict JSON only:
{
  "verdicts": [
    {
      "candidate_id": 0,
      "action": "keep_or_polish|shift_to_answer|rollback_trailing_leak|reject",
      "start_row": 100,
      "end_row": 120,
      "thesis": "optional updated thesis",
      "payoff_quote": "optional updated payoff quote",
      "reason": "brief reason"
    }
  ]
}
"""

__all__ = [
    "CLOSURE_VERIFY_PROMPT",
    "resolve_non_overlapping_spans",
    "rollback_trailing_leak",
    "snap_to_voice_valleys",
    "verify_and_close_candidates",
]
