"""Layer 1: Declarative `GenreProfile` Configuration Registry (`profiles/*.json`)."""
from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class SoftRange:
    """Soft interval prior (never brittle exact decimal thresholds)."""
    min: float
    max: float

    def clamp(self, value: float) -> float:
        return max(self.min, min(self.max, value))

    @property
    def midpoint(self) -> float:
        return (self.min + self.max) * 0.5


@dataclass(frozen=True)
class GenreProfile:
    id: str
    display_name: str
    description: str
    asl_range_sec: SoftRange
    max_continuous_talking_head_sec: SoftRange
    cut_timing_mode: str  # 'pause_snap' | 'j_l_cut_breath'
    j_cut_lead_range_ms: SoftRange
    hard_cut_min_ratio: float
    face_first_sacred_enabled: bool
    broll_max_share: float
    single_camera_broll_cap: float
    max_interventions_per_45s: int
    adaptive_luma_enabled: bool
    broll_darken_when_source_luma_above: float
    broll_target_luma_delta: float
    sfx_style: str  # 'micro_foley' | 'editorial_subtle' | 'interview_breath'
    max_sfx_per_45s: int
    allow_generative_broll: bool = True
    block_weights: dict[str, float] = field(default_factory=dict)
    signal_triggers: list[str] = field(default_factory=lambda: ["asr_cues", "audio_peaks"])

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> GenreProfile:
        def _sr(key: str, default: tuple[float, float]) -> SoftRange:
            val = raw.get(key, list(default))
            return SoftRange(float(val[0]), float(val[1]))

        max_sfx = int(raw.get("max_sfx_per_45s", 4))
        if max_sfx > 5:
            raise ValueError(f"Profile {raw.get('id')} exceeds hard SFX restraint cap (max 5 per 45s)")

        return cls(
            id=str(raw["id"]),
            display_name=str(raw["display_name"]),
            description=str(raw.get("description", "")),
            asl_range_sec=_sr("asl_range_sec", (3.0, 6.0)),
            max_continuous_talking_head_sec=_sr("max_continuous_talking_head_sec", (6.0, 12.0)),
            cut_timing_mode=str(raw.get("cut_timing_mode", "pause_snap")),
            j_cut_lead_range_ms=_sr("j_cut_lead_range_ms", (0.0, 120.0)),
            hard_cut_min_ratio=float(raw.get("hard_cut_min_ratio", 0.90)),
            face_first_sacred_enabled=bool(raw.get("face_first_sacred_enabled", True)),
            broll_max_share=float(raw.get("broll_max_share", 0.35)),
            single_camera_broll_cap=float(raw.get("single_camera_broll_cap", 0.15)),
            max_interventions_per_45s=int(raw.get("max_interventions_per_45s", 6)),
            adaptive_luma_enabled=bool(raw.get("adaptive_luma_enabled", True)),
            broll_darken_when_source_luma_above=float(raw.get("broll_darken_when_source_luma_above", 105.0)),
            broll_target_luma_delta=float(raw.get("broll_target_luma_delta", -18.0)),
            sfx_style=str(raw.get("sfx_style", "micro_foley")),
            max_sfx_per_45s=max_sfx,
            allow_generative_broll=bool(raw.get("allow_generative_broll", True)),
            block_weights={str(k): float(v) for k, v in (raw.get("block_weights") or {}).items()},
            signal_triggers=[str(x) for x in (raw.get("signal_triggers") or ["asr_cues", "audio_peaks"])],
        )


class ProfileRegistry:
    """Loads declarative JSON profiles without hardcoded genre branches."""

    def __init__(self, profiles_dir: Path | None = None):
        self._dir = profiles_dir or (Path(__file__).resolve().parent / "profiles")
        self._profiles: dict[str, GenreProfile] = {}
        self.reload()

    def reload(self) -> None:
        self._profiles.clear()
        if not self._dir.is_dir():
            return
        for path in sorted(self._dir.glob("*.json")):
            data = json.loads(path.read_text(encoding="utf-8"))
            prof = GenreProfile.from_dict(data)
            self._profiles[prof.id] = prof

    def get(self, profile_id: str) -> GenreProfile:
        if profile_id not in self._profiles:
            raise KeyError(f"Unknown GenreProfile '{profile_id}'. Available: {sorted(self._profiles)}")
        return self._profiles[profile_id]

    def list_ids(self) -> list[str]:
        return sorted(self._profiles)
