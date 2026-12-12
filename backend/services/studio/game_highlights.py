"""Local routing evidence and continuous action-to-reaction cuts for game recordings.

Facade module: core implementation is split by responsibility into
``backend/services/studio/game_highlights_parts/``.
"""
from __future__ import annotations

import logging
import re
import subprocess
import tempfile

import pysrt

from backend.core.failure_codes import UserFacingError
from backend.services.studio import intelligence, local_evidence
from backend.services.studio.game_highlights_parts.audio_and_reactions import (
    _as_int,
    _fallback_nominated_scenes,
    _parse_sec,
    _reaction_onset,
    _voiced_frames,
    commentary_evidence,
    reaction_times,
    verify_reaction,
)
from backend.services.studio.game_highlights_parts.chapters_and_subtitles import (
    _commentary_rows,
    _confirm_rollover,
    _optional_observation,
    _read_counter_grid,
    _read_game_objectives,
    _reconcile_counter_tracks,
    _recover_result_windows,
    _rollover_pair,
    _visible_goal_changes,
    analyze_game_chapters,
    subtitle_drafts,
)
from backend.services.studio.game_highlights_parts.outcome_review import (
    _counter_box,
    _elimination_change,
    _highlight_title,
    _review_eliminations,
    _review_times,
    review_outcomes,
)
from backend.utils.ffmpeg_utils import get_ffmpeg_path

logger = logging.getLogger(__name__)

# A result screen or an unambiguous victory banner takes precedence over
# within-window excitement scores. Keep the prior order for equal evidence.
_OUTCOME_TIER = {
    "match_win": 3,
    "milestone": 2,
    "action_feedback": 2,
    "placement": 1,
    "play": 1,
    "unclear": 0,
}
_INTERPRETATION = re.compile(
    r"懊恼|沮丧|绝望|后悔|狂喜|气急败坏|心态爆炸|情绪崩溃|疑似|似乎|悔し|がっかり|落胆|"
    r"\b(?:frustrat\w*|devastat\w*|despair\w*|regret\w*|furious|heartbroken|"
    r"disappoint\w*|in disbelief|overjoyed|probably|seems? to|looks? upset)\b",
    re.I,
)
_FINAL_WIN_CLAIM = re.compile(
    r"夺冠|赢下(?:整局|比赛)|赢得(?:比赛|冠军)|拿下冠军|優勝|"
    r"\b(?:wins?|won) (?:the |this )?(?:match|championship|tournament)\b",
    re.I,
)
_RESULT_CUE = re.compile(
    r"\b(?:(?:i|we|i've|we've)\s+(?:just\s+|finally\s+|have\s+)?won|"
    r"win\s+rate|first\s+place|we(?:'re| are)\s+(?:the\s+)?champions)\b|"
    r"吃鸡了|夺冠|拿下第一|拿了第一|赢了|胜率|優勝|勝率|勝った",
    re.I,
)

__all__ = [
    "_FINAL_WIN_CLAIM",
    "_INTERPRETATION",
    "_OUTCOME_TIER",
    "_RESULT_CUE",
    "_as_int",
    "_commentary_rows",
    "_confirm_rollover",
    "_counter_box",
    "_elimination_change",
    "_fallback_nominated_scenes",
    "_highlight_title",
    "_optional_observation",
    "_parse_sec",
    "_reaction_onset",
    "_read_counter_grid",
    "_read_game_objectives",
    "_reconcile_counter_tracks",
    "_recover_result_windows",
    "_review_eliminations",
    "_review_times",
    "_rollover_pair",
    "_visible_goal_changes",
    "_voiced_frames",
    "UserFacingError",
    "analyze_game_chapters",
    "commentary_evidence",
    "get_ffmpeg_path",
    "intelligence",
    "local_evidence",
    "logger",
    "pysrt",
    "reaction_times",
    "review_outcomes",
    "subprocess",
    "subtitle_drafts",
    "tempfile",
    "verify_reaction",
]
