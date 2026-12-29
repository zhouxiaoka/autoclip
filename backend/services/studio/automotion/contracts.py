"""Typed Pydantic v2 contracts for AutoMotion v8 Content-Adaptive Visual Journalism."""
from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

CapabilityTier = Literal["flagship", "balanced", "local_safe"]

CognitiveArchetype = Literal[
    "mechanism_specimen",
    "benchmark_contrast",
    "spatial_cartography",
    "structural_flow",
    "scale_shift",
    "poetic_quote",
    "poetic_metaphor",
]

StageMode = Literal[
    "editorial_strap",
    "in_frame_callout",
    "in_frame_kinetic",
    "canvas_corner_pip",
    "full_canvas_vo",
    "split_stage",
]

PipCorner = Literal["none", "bottom_right", "bottom_left"]

AspectSource = Literal["native_9_16", "wide_16_9", "square_1_1"]

ColorTemperature = Literal[
    "warm_tungsten",
    "neutral_studio",
    "cool_daylight",
    "high_contrast_stage",
]

NoiseAndTexture = Literal[
    "clean_digital",
    "film_soft",
    "screen_capture",
    "outdoor_natural",
]

SpeakerRole = Literal["main_speaker", "interviewer_question"]

CalloutDock = Literal["top", "bottom", "auto"]

TextureKind = Literal[
    "35mm_film_grain",
    "archival_cotton_paper",
    "swiss_hairline_grid",
    "technical_cross_tick",
]

LayoutGrammar = Literal[
    "unboxed_editorial_grid",
    "archival_cartography",
    "architectural_data_journalism",
    "live_rule_specimen",
    "high_tension_poster_callout",
]

GateTier = Literal["tier1_ast", "tier2_dom", "tier3_vlm"]

StyleFamilyOverride = Literal[
    "auto",
    "archival_paper",
    "darkroom_journalism",
    "swiss_schematic",
    "poster_callout",
]

AutoMotionUXMode = Literal["adaptive_director", "brand_shell_fusion", "off"]

ClosureAction = Literal[
    "intact",
    "rollback_question_stub",
    "rollback_topic_pivot",
    "rollback_dangling_clause",
    "trim_uncaptioned_leak",
    "extended_from_parent",
    "cadence_tail_padded",
]

_HEX_COLOR_RE = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")


def _normalize_hex_color(value: str) -> str:
    raw = str(value or "").strip()
    if not _HEX_COLOR_RE.fullmatch(raw):
        raise ValueError(f"Invalid hex color token: {value!r}")
    if len(raw) == 4:
        return ("#" + "".join(ch * 2 for ch in raw[1:])).upper()
    return raw.upper()


class _ContractModel(BaseModel):
    model_config = ConfigDict(extra="ignore", validate_assignment=True)


class WordTimestamp(_ContractModel):
    word: str
    start: float
    end: float

    @model_validator(mode="after")
    def _validate_span(self) -> WordTimestamp:
        if self.end < self.start:
            raise ValueError(f"WordTimestamp end ({self.end}) must be >= start ({self.start})")
        return self

    @property
    def duration(self) -> float:
        return max(0.0, self.end - self.start)


class CaptionCue(_ContractModel):
    index: int
    start: float
    end: float
    text: str
    words: list[WordTimestamp] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_span(self) -> CaptionCue:
        if self.end < self.start:
            raise ValueError(f"CaptionCue end ({self.end}) must be >= start ({self.start})")
        return self

    @property
    def duration(self) -> float:
        return max(0.0, self.end - self.start)


class CleanClipBundle(_ContractModel):
    source_video_path: str
    clean_video_path: str
    head_trim_sec: float
    tail_trim_sec: float
    duration_sec: float
    language: str
    srt_path: str
    captions: list[CaptionCue]
    requires_context_strap: bool = False
    context_strap_text: str = ""
    glossary: list[str] = Field(default_factory=list)
    closure_action: str = "intact"
    closure_dropped_text: str = ""
    closure_reason: str = ""
    post_speech_settle_sec: float = 0.0


class FaceTrackSample(_ContractModel):
    t: float
    bbox: tuple[float, float, float, float]
    crown_y: float
    chin_y: float
    area_ratio: float


class SpeakerTurn(_ContractModel):
    start: float
    end: float
    role: Literal["main_speaker", "interviewer_question"] = "main_speaker"

    @model_validator(mode="after")
    def _validate_span(self) -> SpeakerTurn:
        if self.end < self.start:
            raise ValueError(f"SpeakerTurn end ({self.end}) must be >= start ({self.start})")
        return self

    @property
    def duration(self) -> float:
        return max(0.0, self.end - self.start)


class FootageProfile(_ContractModel):
    width: int
    height: int
    duration_sec: float
    aspect_source: Literal["native_9_16", "wide_16_9", "square_1_1"]
    dominant_oklch: tuple[float, float, float]
    color_temperature: Literal[
        "warm_tungsten",
        "neutral_studio",
        "cool_daylight",
        "high_contrast_stage",
    ]
    noise_and_texture: Literal[
        "clean_digital",
        "film_soft",
        "screen_capture",
        "outdoor_natural",
    ]
    face_tracks: list[FaceTrackSample] = Field(default_factory=list)
    speaker_turns: list[SpeakerTurn] = Field(default_factory=list)
    no_overlay_zones: list[tuple[float, float]] = Field(default_factory=list)
    wide_graphic_zones: list[tuple[float, float]] = Field(default_factory=list)
    framing_crop_x: float | None = None
    framing_crop_track: list[dict[str, Any]] = Field(default_factory=list)
    source_has_burned_subtitles: bool = False
    burned_subtitle_band: tuple[float, float] | None = None


class CognitiveCue(_ContractModel):
    cue_id: str
    start: float
    end: float
    archetype: CognitiveArchetype
    stage_mode: StageMode
    headline: str
    thesis_delta_i: str
    structured_payload: dict[str, Any] = Field(default_factory=dict)
    word_beats: list[WordTimestamp] = Field(default_factory=list)
    callout_dock: Literal["top", "bottom", "auto"] = "auto"
    pip_corner: PipCorner = "none"
    pip_reserved_rect_1080x1920: tuple[int, int, int, int] | None = None

    @model_validator(mode="after")
    def _validate_span(self) -> CognitiveCue:
        if self.end < self.start:
            raise ValueError(f"CognitiveCue end ({self.end}) must be >= start ({self.start})")
        return self

    @property
    def duration(self) -> float:
        return max(0.0, self.end - self.start)


class CognitivePlan(_ContractModel):
    clip_summary: str
    language: str
    cues: list[CognitiveCue] = Field(default_factory=list)

    @property
    def has_visual_cues(self) -> bool:
        return len(self.cues) > 0


class ArtDirectionSpec(_ContractModel):
    design_system_name: str
    mood_rationale: str
    surface_bg_hex: str
    surface_secondary_hex: str
    ink_primary_hex: str
    ink_muted_hex: str
    accent_hex: str
    ocean_or_grid_hex: str
    is_light_surface: bool
    texture_kind: Literal[
        "35mm_film_grain",
        "archival_cotton_paper",
        "swiss_hairline_grid",
        "technical_cross_tick",
    ]
    primary_font_family: str
    data_font_family: str
    serif_accent_family: str
    layout_grammar: Literal[
        "unboxed_editorial_grid",
        "archival_cartography",
        "architectural_data_journalism",
        "live_rule_specimen",
        "high_tension_poster_callout",
    ]
    motion_easing: str = "cubic-bezier(0.22, 1, 0.36, 1)"
    enter_ms: int = 240

    @field_validator(
        "surface_bg_hex",
        "surface_secondary_hex",
        "ink_primary_hex",
        "ink_muted_hex",
        "accent_hex",
        "ocean_or_grid_hex",
    )
    @classmethod
    def _check_hex_color(cls, value: str) -> str:
        return _normalize_hex_color(value)


class RenderedCueArtifact(_ContractModel):
    cue_id: str
    stage_mode: StageMode
    start: float
    end: float
    html_code: str
    html_path: str
    frames_dir_or_mov: str
    canvas_width: int
    canvas_height: int
    callout_rect_1080x1920: tuple[int, int, int, int] | None = None
    pip_corner: PipCorner = "none"
    pip_reserved_rect_1080x1920: tuple[int, int, int, int] | None = None

    @model_validator(mode="after")
    def _validate_span(self) -> RenderedCueArtifact:
        if self.end < self.start:
            raise ValueError(
                f"RenderedCueArtifact end ({self.end}) must be >= start ({self.start})"
            )
        return self

    @property
    def duration(self) -> float:
        return max(0.0, self.end - self.start)


class ViolationItem(_ContractModel):
    tier: Literal["tier1_ast", "tier2_dom", "tier3_vlm"]
    code: str
    selector: str = ""
    message: str = ""
    deterministic_hint: str = ""
    metrics: dict[str, float] = Field(default_factory=dict)


class DiagnosticPatchSpec(_ContractModel):
    cue_id: str
    round_index: int
    approved: bool
    total_score: float
    dimension_scores: dict[str, float] = Field(default_factory=dict)
    hard_violations: list[ViolationItem] = Field(default_factory=list)
    surgical_directive: str = ""


class DirectorLiveStep(_ContractModel):
    stage: str
    headline: str
    detail: str = ""


class StudioAutoMotionOptions(_ContractModel):
    mode: AutoMotionUXMode = "adaptive_director"
    style_family_override: StyleFamilyOverride = "auto"
    brand_kit: dict[str, Any] | None = None
    disabled_cue_ids: list[str] = Field(default_factory=list)
    cue_headline_overrides: dict[str, str] = Field(default_factory=dict)
    capability_tier: CapabilityTier = "balanced"


class PipelineRunResult(_ContractModel):
    clean_clip: CleanClipBundle
    footage_profile: FootageProfile
    cognitive_plan: CognitivePlan
    art_direction: ArtDirectionSpec | None = None
    approved_artifacts: list[RenderedCueArtifact] = Field(default_factory=list)
    dropped_cue_ids: list[str] = Field(default_factory=list)
    diagnostics: list[DiagnosticPatchSpec] = Field(default_factory=list)
    output_mp4_path: str
    timeline_sheet_path: str = ""
    capability_tier: CapabilityTier = "flagship"
    live_director_trace: list[DirectorLiveStep] = Field(default_factory=list)
    transparent_track_paths: list[str] = Field(default_factory=list)


InFrameOverlayAnchor = Literal[
    "top_right",
    "top_left",
    "bottom_right",
    "bottom_left",
    "side_panel_right",
    "side_panel_left",
]


class InFrameOverlaySpec(_ContractModel):
    """Reserved Phase 2 Mode 2 (`in-frame` overlay) placement contract.

    Phase 1 exclusively emits Mode 1 full-frame cutaways (`mode="cutaway"`).
    Phase 2 will populate this spec to composite transparent animated cards
    directly onto live frames without replacing the speaker.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    anchor: InFrameOverlayAnchor = "top_right"
    normalized_rect: tuple[float, float, float, float] = (0.56, 0.08, 0.38, 0.32)
    alpha_asset_path: str = ""
    start_frame: int = Field(default=0, ge=0)
    end_frame: int = Field(default=0, ge=0)
    avoid_face_collision: bool = True

    @model_validator(mode="after")
    def _validate_overlay_bounds(self) -> InFrameOverlaySpec:
        x, y, w, h = self.normalized_rect
        if not (0.0 <= x <= 1.0 and 0.0 <= y <= 1.0 and w > 0.0 and h > 0.0 and x + w <= 1.0001 and y + h <= 1.0001):
            raise ValueError("InFrameOverlaySpec normalized_rect must stay inside [0, 1]")
        if self.end_frame < self.start_frame:
            raise ValueError("InFrameOverlaySpec end_frame must be >= start_frame")
        return self


__all__ = [
    "ArtDirectionSpec",
    "AspectSource",
    "AutoMotionUXMode",
    "CalloutDock",
    "CapabilityTier",
    "CaptionCue",
    "CleanClipBundle",
    "ClosureAction",
    "CognitiveArchetype",
    "CognitiveCue",
    "CognitivePlan",
    "ColorTemperature",
    "DiagnosticPatchSpec",
    "DirectorLiveStep",
    "FaceTrackSample",
    "FootageProfile",
    "GateTier",
    "InFrameOverlayAnchor",
    "InFrameOverlaySpec",
    "LayoutGrammar",
    "NoiseAndTexture",
    "PipCorner",
    "PipelineRunResult",
    "RenderedCueArtifact",
    "SpeakerRole",
    "SpeakerTurn",
    "StageMode",
    "StudioAutoMotionOptions",
    "StyleFamilyOverride",
    "TextureKind",
    "ViolationItem",
    "WordTimestamp",
]
