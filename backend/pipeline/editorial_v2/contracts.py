"""Typed contracts for AutoClip Editorial Clip Engine v2.

All four layers of ``editorial_v2`` communicate exclusively through these
dataclasses and literals.  The duration policy obeys the No-Hard-Duration-Scissors
rule: ``soft_min_sec`` filters meaningless micro-fragments (15s, or 10s for
sources shorter than 8 minutes), ``sweet_spot_sec`` is a soft preference for
LLM guidance only, and ``safety_max_sec`` (480s; 360s for ``irl_stream``) is a
runaway-merge safety valve — never a mechanical mid-story scissor.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Literal

from backend.pipeline.quality import to_srt_time

GenreKind = Literal[
    "interview_qa",
    "panel_debate",
    "monologue_insight",
    "irl_stream",
    "documentary_narrative",
]

TurnRole = Literal[
    "question_turn",
    "preamble_question_turn",
    "substantive_speech_turn",
    "intro_outro_monologue",
    "backchannel_or_noise",
]

TurnRoleTag = Literal["Q", "Q-SETUP", "ANS", "INTRO", "NOISE", ""]

ArcType = Literal[
    "qa_exchange",
    "standalone_thesis",
    "story_anecdote",
    "debate_clash",
    "irl_encounter",
]

VerifierAction = Literal[
    "keep_or_polish",
    "shift_to_answer",
    "rollback_trailing_leak",
    "reject",
]

SHORT_SOURCE_THRESHOLD_SEC = 480.0
SHORT_SOFT_MIN_SEC = 10.0
DEFAULT_SOFT_MIN_SEC = 15.0
DEFAULT_SAFETY_MAX_SEC = 480.0
IRL_STREAM_SAFETY_MAX_SEC = 360.0

TURN_ROLE_TO_TAG: dict[TurnRole, TurnRoleTag] = {
    "question_turn": "Q",
    "preamble_question_turn": "Q-SETUP",
    "substantive_speech_turn": "ANS",
    "intro_outro_monologue": "INTRO",
    "backchannel_or_noise": "NOISE",
}

_GENRE_SWEET_SPOT: dict[GenreKind, tuple[float, float]] = {
    "interview_qa": (40.0, 210.0),
    "panel_debate": (45.0, 240.0),
    "monologue_insight": (35.0, 180.0),
    "irl_stream": (25.0, 120.0),
    "documentary_narrative": (40.0, 210.0),
}

_GENRE_SAFETY_MAX: dict[GenreKind, float] = {
    "interview_qa": DEFAULT_SAFETY_MAX_SEC,
    "panel_debate": DEFAULT_SAFETY_MAX_SEC,
    "monologue_insight": DEFAULT_SAFETY_MAX_SEC,
    "irl_stream": IRL_STREAM_SAFETY_MAX_SEC,
    "documentary_narrative": DEFAULT_SAFETY_MAX_SEC,
}


def turn_role_to_tag(role: TurnRole | str) -> TurnRoleTag:
    """Map a semantic ``TurnRole`` to its compact LLM transcript tag."""
    return TURN_ROLE_TO_TAG.get(role, "")  # type: ignore[arg-type]


@dataclass(frozen=True)
class VoiceValley:
    """A detected acoustic voice-band (280-3400 Hz) pause/valley in media audio."""

    start: float
    end: float
    floor_rms: float
    contrast_ratio: float = 0.0

    @property
    def duration(self) -> float:
        return max(0.0, self.end - self.start)

    @property
    def midpoint(self) -> float:
        return 0.5 * (self.start + self.end)


@dataclass(frozen=True)
class DiscourseRow:
    """One normalized subtitle row with pause, turn, and speaker annotations."""

    row_id: int
    raw_srt_index: int
    start: float
    end: float
    text: str
    pause_after_sec: float
    turn_id: int
    is_turn_start: bool
    speaker_tag: str = ""
    turn_role: str = ""
    has_music_tag: bool = False
    has_laughter_tag: bool = False
    is_backchannel: bool = False

    @property
    def duration(self) -> float:
        return max(0.0, self.end - self.start)


@dataclass(frozen=True)
class DiscourseTurn:
    """A macro speaking turn (with short backchannels folded into the active speaker)."""

    turn_id: int
    start_row: int
    end_row: int
    start: float
    end: float
    speaker_tag: str
    role: TurnRole
    text: str
    has_question: bool = False
    question_row: int | None = None
    backchannel_count: int = 0

    @property
    def duration(self) -> float:
        return max(0.0, self.end - self.start)


@dataclass(frozen=True)
class GenreEnvelope:
    """Soft-elastic duration envelope for a classified video genre.

    ``soft_min_sec`` filters fragmented noise without mechanically stretching across
    topics.  ``sweet_spot_sec`` is a soft preference for editorial guidance only.
    ``safety_max_sec`` prevents runaway multi-topic blobs.
    """

    genre: GenreKind
    soft_min_sec: float
    sweet_spot_sec: tuple[float, float]
    safety_max_sec: float
    topics_hint: tuple[int, int] = (4, 12)

    @property
    def hard_min_sec(self) -> float:
        """Alias for ``soft_min_sec`` for callers referencing the floor."""
        return self.soft_min_sec

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["sweet_spot_sec"] = list(self.sweet_spot_sec)
        data["topics_hint"] = list(self.topics_hint)
        return data


def envelope_for_genre(genre: GenreKind, total_sec: float) -> GenreEnvelope:
    """Return the soft-elastic ``GenreEnvelope`` for ``genre`` and ``total_sec``.

    Policy:
    - ``soft_min_sec`` is ``15.0s`` (``10.0s`` when ``total_sec < 480.0s``).
    - ``sweet_spot_sec`` is soft preference only; clamped only when the entire source
      is shorter than the sweet-spot upper bound.
    - ``safety_max_sec`` is ``480.0s`` (``360.0s`` for ``irl_stream``).
    """
    dur = max(0.0, float(total_sec))
    soft_min = SHORT_SOFT_MIN_SEC if dur < SHORT_SOURCE_THRESHOLD_SEC else DEFAULT_SOFT_MIN_SEC
    safety_max = _GENRE_SAFETY_MAX[genre]
    sweet_lo, sweet_hi = _GENRE_SWEET_SPOT[genre]

    if 0.0 < dur < sweet_hi:
        sweet_hi = max(soft_min, round(dur, 1))
        sweet_lo = min(sweet_lo, sweet_hi)

    if dur < SHORT_SOURCE_THRESHOLD_SEC:
        topics_hint = (2, 5)
    elif dur < 1800.0:
        topics_hint = (4, 12)
    elif dur < 5400.0:
        topics_hint = (6, 18)
    else:
        topics_hint = (8, 24)

    return GenreEnvelope(
        genre=genre,
        soft_min_sec=soft_min,
        sweet_spot_sec=(sweet_lo, sweet_hi),
        safety_max_sec=safety_max,
        topics_hint=topics_hint,
    )


@dataclass(frozen=True)
class DiscourseDocument:
    """Layer 1 output: structured transcript with turns, pauses, valleys, and genre."""

    genre: GenreKind
    envelope: GenreEnvelope
    language: str
    total_sec: float
    has_bgm_bed: bool
    bgm_bed_ratio: float
    rows: tuple[DiscourseRow, ...]
    turns: tuple[DiscourseTurn, ...]
    valleys: tuple[VoiceValley, ...]
    stats: dict[str, float]

    def row_at(self, row_id: int) -> DiscourseRow | None:
        if 0 <= row_id < len(self.rows):
            return self.rows[row_id]
        return None

    def turn_for_row(self, row_id: int) -> DiscourseTurn | None:
        row = self.row_at(row_id)
        if row is None:
            return None
        if 0 <= row.turn_id < len(self.turns):
            return self.turns[row.turn_id]
        return None


@dataclass(frozen=True)
class NarrativeCandidate:
    """Layer 2 raw LLM candidate before deterministic quote alignment."""

    start_row: int
    end_row: int
    start_quote: str = ""
    end_quote: str = ""
    arc_type: ArcType = "standalone_thesis"
    thesis: str = ""
    payoff_quote: str = ""
    standalone_score: float = 0.0
    has_substantive_answer: bool = True
    title: str = ""
    reason: str = ""
    window_index: int = 0
    is_long_only: bool = False


@dataclass(frozen=True)
class AlignedCandidate:
    """Layer 2 candidate after quote-to-row alignment and preamble topology diagnostics."""

    candidate: NarrativeCandidate
    aligned_start_row: int
    aligned_end_row: int
    start_char_offset: int = 0
    end_char_offset: int | None = None
    start_sec: float = 0.0
    end_sec: float = 0.0
    start_quote_coverage: float = 0.0
    end_quote_coverage: float = 0.0
    payoff_covered: bool = False
    needs_answer_shift: bool = False
    host_preamble_ratio: float = 0.0
    answer_after_question_sec: float = 0.0
    alignment_ops: tuple[str, ...] = ()

    @property
    def duration(self) -> float:
        return max(0.0, self.end_sec - self.start_sec)


@dataclass(frozen=True)
class VerificationVerdict:
    """Layer 3 closure verification verdict for a single candidate."""

    action: VerifierAction
    start_row: int
    end_row: int
    start_sec: float
    end_sec: float
    start_char_offset: int = 0
    end_char_offset: int | None = None
    thesis: str = ""
    payoff_quote: str = ""
    start_quote: str = ""
    end_quote: str = ""
    standalone_score: float = 0.0
    has_substantive_answer: bool = True
    reason: str = ""
    ops: tuple[str, ...] = ()
    verified_by: Literal["llm", "deterministic"] = "deterministic"


@dataclass(frozen=True)
class EditorialClip:
    """Final verified editorial clip ready for legacy ``step4_titles.json`` serialization."""

    clip_id: str
    start_sec: float
    end_sec: float
    start_row: int
    end_row: int
    title: str
    reason: str
    thesis: str
    payoff_quote: str
    start_quote: str
    end_quote: str
    arc_type: ArcType
    genre: GenreKind
    standalone_score: float
    has_substantive_answer: bool
    verifier_action: VerifierAction
    verified: bool = True
    score_source: str = "llm"
    selected_by: str = "threshold"
    chunk_index: int = 0
    original_start_sec: float | None = None
    original_end_sec: float | None = None
    ops: tuple[str, ...] = ()
    is_long_only: bool = False

    @property
    def duration_sec(self) -> float:
        return max(0.0, round(self.end_sec - self.start_sec, 3))

    def to_legacy_dict(self) -> dict[str, Any]:
        """Serialize to the 100% backward-compatible ``step4_titles.json`` clip shape."""
        orig_s = self.start_sec if self.original_start_sec is None else self.original_start_sec
        orig_e = self.end_sec if self.original_end_sec is None else self.original_end_sec
        summary = self.reason or self.thesis or self.title
        payload: dict[str, Any] = {
            "id": str(self.clip_id),
            "start_time": to_srt_time(self.start_sec),
            "end_time": to_srt_time(self.end_sec),
            "duration_sec": round(self.duration_sec, 2),
            "outline": self.title,
            "content": [summary] if summary else [],
            "chunk_index": int(self.chunk_index),
            "final_score": round(float(self.standalone_score), 4),
            "recommend_reason": summary,
            "generated_title": self.title,
            "score_source": self.score_source,
            "selected_by": self.selected_by,
            "refine": {
                "original": {
                    "start_time": to_srt_time(orig_s),
                    "end_time": to_srt_time(orig_e),
                },
                "ops": list(self.ops),
            },
            "editorial_v2": {
                "version": 2,
                "genre": self.genre,
                "arc_type": self.arc_type,
                "thesis": self.thesis,
                "payoff_quote": self.payoff_quote,
                "start_quote": self.start_quote,
                "end_quote": self.end_quote,
                "standalone_score": round(float(self.standalone_score), 4),
                "has_substantive_answer": bool(self.has_substantive_answer),
                "verified": bool(self.verified),
                "verifier_action": self.verifier_action,
            },
        }
        if self.is_long_only:
            payload["_long_only"] = True
        return payload


@dataclass(frozen=True)
class EditorialRunReport:
    """Structured diagnostic summary for one ``editorial_v2`` execution."""

    genre: GenreKind
    language: str
    total_sec: float
    row_count: int
    turn_count: int
    valley_count: int
    has_bgm_bed: bool
    bgm_bed_ratio: float
    window_count: int = 0
    raw_candidate_count: int = 0
    aligned_candidate_count: int = 0
    rejected_preamble_count: int = 0
    shifted_to_answer_count: int = 0
    rolled_back_count: int = 0
    rejected_verifier_count: int = 0
    final_clip_count: int = 0
    index_elapsed_sec: float = 0.0
    discovery_elapsed_sec: float = 0.0
    verification_elapsed_sec: float = 0.0
    llm_calls: int = 0
    fallback_used: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


__all__ = [
    "AlignedCandidate",
    "ArcType",
    "DEFAULT_SAFETY_MAX_SEC",
    "DEFAULT_SOFT_MIN_SEC",
    "DiscourseDocument",
    "DiscourseRow",
    "DiscourseTurn",
    "EditorialClip",
    "EditorialRunReport",
    "GenreEnvelope",
    "GenreKind",
    "IRL_STREAM_SAFETY_MAX_SEC",
    "NarrativeCandidate",
    "SHORT_SOFT_MIN_SEC",
    "SHORT_SOURCE_THRESHOLD_SEC",
    "TURN_ROLE_TO_TAG",
    "TurnRole",
    "TurnRoleTag",
    "VerificationVerdict",
    "VerifierAction",
    "VoiceValley",
    "envelope_for_genre",
    "turn_role_to_tag",
]
