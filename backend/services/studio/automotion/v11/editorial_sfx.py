"""Micro-SFX Procedural Asset Resolver & FFmpeg Audio Mix Builder for AutoMotion v12.

Mixes subtle, cinema-grade micro-SFX (`-19.5 dB` to `-21.5 dB`) aligned to exact
beat trigger timestamps onto the original video audio track without overpowering
human speech.

Strict portable-Python contract: pure stdlib only.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

REQUIRED_SFX_FILES: tuple[str, ...] = (
    "whoosh_soft.wav",
    "sub_drop_clean.wav",
    "tick_crisp.wav",
    "paper_slide.wav",
)

BEAT_KIND_TO_SFX: dict[str, tuple[str, float]] = {
    "bespoke_broll": ("whoosh_soft.wav", -20.0),
    "behind_head_masthead": ("whoosh_soft.wav", -19.5),
    "borderless_editorial_qa": ("sub_drop_clean.wav", -20.5),
    "hero_stat_tabular": ("tick_crisp.wav", -19.0),
    "negative_space_title": ("whoosh_soft.wav", -21.0),
    "editorial_lower_third": ("paper_slide.wav", -21.0),
    "evidence_spotlight": ("paper_slide.wav", -20.5),
}


@dataclass(frozen=True)
class SfxCueEvent:
    """Single timed Micro-SFX event scheduled on the output audio timeline."""

    at_sec: float
    wav_path: Path
    gain_db: float
    beat_id: str
    beat_kind: str


def sfx_assets_dir() -> Path:
    """Return `backend/assets/sfx/editorial` directory."""
    return Path(__file__).resolve().parents[4] / "assets" / "sfx" / "editorial"


def list_editorial_sfx_paths() -> dict[str, Path]:
    """Return mapping of bundled SFX filename -> resolved Path for existing WAVs."""
    base = sfx_assets_dir()
    return {name: base / name for name in REQUIRED_SFX_FILES if (base / name).is_file()}


def plan_sfx_events(
    beats: tuple[Any, ...],
    *,
    base_gain_offset_db: float = 0.0,
) -> list[SfxCueEvent]:
    """Map approved editorial beats to restrained Micro-SFX cue events."""
    available = list_editorial_sfx_paths()
    if not available:
        return []
    events: list[SfxCueEvent] = []
    for beat in beats:
        spec = BEAT_KIND_TO_SFX.get(str(getattr(beat, "kind", "")))
        if spec is None:
            continue
        wav_name, default_db = spec
        wav_path = available.get(wav_name)
        if wav_path is None:
            continue
        at = max(0.0, float(getattr(beat, "start", 0.0)))
        gain_db = max(-26.0, min(-16.0, default_db + base_gain_offset_db))
        events.append(
            SfxCueEvent(
                at_sec=round(at, 3),
                wav_path=wav_path,
                gain_db=round(gain_db, 1),
                beat_id=str(getattr(beat, "beat_id", "")),
                beat_kind=str(getattr(beat, "kind", "")),
            )
        )
        if getattr(beat, "kind", "") == "bespoke_broll":
            if "sub_drop_clean.wav" in available:
                events.append(
                    SfxCueEvent(
                        round(at + 0.25, 3),
                        available["sub_drop_clean.wav"],
                        max(-26.0, min(-16.0, -21.0 + base_gain_offset_db)),
                        str(getattr(beat, "beat_id", "")),
                        "bespoke_broll",
                    )
                )
            beat_end = float(getattr(beat, "end", 0.0) or 0.0)
            if beat_end > at + 1.2 and "whoosh_soft.wav" in available:
                events.append(
                    SfxCueEvent(
                        round(max(at + 0.5, beat_end - 0.22), 3),
                        available["whoosh_soft.wav"],
                        max(-26.0, min(-16.0, -21.5 + base_gain_offset_db)),
                        str(getattr(beat, "beat_id", "")),
                        "bespoke_broll",
                    )
                )
    return events


def build_sfx_audio_mix_graph(
    events: list[SfxCueEvent],
    *,
    first_sfx_input_idx: int,
    base_audio_label: str = "0:a",
) -> tuple[list[str], str, str]:
    """Build FFmpeg extra `-i` args and audio filtergraph snippet for mixing Micro-SFX.

    Returns `(extra_inputs, filter_fragment, output_audio_label)`.
    If `events` is empty, returns `([], "", base_audio_label)`.
    """
    if not events:
        return [], "", base_audio_label

    extra_inputs: list[str] = []
    chains: list[str] = []
    mix_labels: list[str] = [f"[{base_audio_label}]"]

    for i, ev in enumerate(events):
        in_idx = first_sfx_input_idx + i
        extra_inputs.extend(["-i", str(ev.wav_path)])
        delay_ms = max(0, int(round(ev.at_sec * 1000.0)))
        lbl = f"sfx{i}"
        # Convert mono WAV to stereo, apply restrained dB gain, delay to exact word-snapped beat start
        chains.append(
            f"[{in_idx}:a]aformat=channel_layouts=stereo,volume={ev.gain_db:.1f}dB,"
            f"adelay={delay_ms}|{delay_ms}[{lbl}]"
        )
        mix_labels.append(f"[{lbl}]")

    n_inputs = len(mix_labels)
    chains.append(
        f"{''.join(mix_labels)}amix=inputs={n_inputs}:duration=first:dropout_transition=0:normalize=0,"
        # Avoid automatic make-up gain and compensate the lookahead delay.
        "alimiter=limit=0.79:attack=5:release=80:level=0:latency=1[aout]"
    )
    return extra_inputs, ";".join(chains), "[aout]"
