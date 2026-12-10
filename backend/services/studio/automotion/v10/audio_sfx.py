"""Layer 4: Restrained Micro-Foley SFX Synthesizer (lazy numpy import, max 3-5 cues per 45s)."""
from __future__ import annotations

from pathlib import Path
import wave


def synthesize_micro_foley_wav(
    duration_sec: float,
    cues: list[tuple[float, str]],
    out_wav: Path,
    sr: int = 44100,
) -> Path:
    """Synthesize ultra-subtle micro-Foley (-22 to -26 dB) at major modality transitions."""
    import numpy as np  # noqa: PLC0415 - lazy optional runtime

    n_samples = max(1, int(round(duration_sec * sr)))
    buf = np.zeros(n_samples, dtype=np.float32)
    rng = np.random.default_rng(1024)

    for t_sec, cue_kind in cues:
        start_idx = int(round(max(0.0, t_sec - 0.04) * sr))
        if cue_kind == "paper_highlight":
            ln = int(0.18 * sr)
            noise = rng.normal(0.0, 1.0, ln).astype(np.float32)
            kernel = np.ones(18, dtype=np.float32) / 18.0
            filtered = np.convolve(noise, kernel, mode="same")
            env = np.sin(np.linspace(0.0, np.pi, ln)).astype(np.float32) ** 1.5
            sig = filtered * env * 0.045
        elif cue_kind == "soft_card_pop":
            ln = int(0.09 * sr)
            t = np.linspace(0.0, 0.09, ln, dtype=np.float32)
            freq = np.linspace(210.0, 320.0, ln, dtype=np.float32)
            phase = 2.0 * np.pi * np.cumsum(freq) / sr
            env = np.exp(-t * 32.0) * np.minimum(1.0, t / 0.008)
            sig = np.sin(phase) * env * 0.055
        elif cue_kind == "soft_tick_swell":
            ln = int(0.15 * sr)
            t = np.linspace(0.0, 0.15, ln, dtype=np.float32)
            env = np.sin(np.linspace(0.0, np.pi, ln)).astype(np.float32)
            sig = np.sin(2.0 * np.pi * 280.0 * t) * env * 0.045
        else:
            ln = int(0.22 * sr)
            noise = rng.normal(0.0, 1.0, ln).astype(np.float32)
            kernel = np.ones(32, dtype=np.float32) / 32.0
            filtered = np.convolve(noise, kernel, mode="same")
            env = np.sin(np.linspace(0.0, np.pi, ln)).astype(np.float32) ** 2.0
            sig = filtered * env * 0.040

        end_idx = min(n_samples, start_idx + len(sig))
        if end_idx > start_idx:
            buf[start_idx:end_idx] += sig[: end_idx - start_idx]

    pcm = np.clip(buf * 32767.0, -32768, 32767).astype(np.int16)
    with wave.open(str(out_wav), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())
    return out_wav
