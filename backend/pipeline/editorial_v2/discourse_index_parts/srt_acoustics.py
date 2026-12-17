"""SRT normalization, voice-band RMS valley detection, pause injection, and 6D acoustic speaker clustering."""
from __future__ import annotations

import bisect
import html
import logging
import math
import re
import shutil
import subprocess
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from backend.core.optional_deps import OPTIONAL_IMPORT_ERRORS, safe_import_optional

np = safe_import_optional("numpy", reason="editorial_v2.srt_acoustics")

from backend.pipeline.quality import to_seconds

from ..contracts import VoiceValley
from ..discourse_rules import has_explicit_speaker_marker, strip_inline_noise_tags

logger = logging.getLogger("backend.pipeline.editorial_v2.discourse_index")

_INLINE_HTML_TAG_RE = re.compile(r"<[^>]+>")
_SAMPLE_RATE = 16_000
_FRAME_MS = 25.0
_FRAME_SAMPLES = int(_SAMPLE_RATE * _FRAME_MS / 1000.0)
_LOCAL_WINDOW_SEC = 30.0
_VALLEY_CONTRAST_MIN = 2.1
_ACOUSTIC_VALLEY_GAP_SEC = 0.38
_PAUSE_TAG_MIN_SEC = 0.75

_F0_FRAME_LEN = 640
_F0_HOP = 480
_F0_WINDOW = None
_F0_FREQS = None
_F0_LOW_MASK = None
_F0_MID_MASK = None
_F0_HIGH_MASK = None
if np is not None:
    try:
        _F0_WINDOW = np.hanning(_F0_FRAME_LEN).astype(np.float32)
        _F0_FREQS = np.fft.rfftfreq(_F0_FRAME_LEN, d=1.0 / _SAMPLE_RATE).astype(np.float32)
        _F0_LOW_MASK = (_F0_FREQS >= 120.0) & (_F0_FREQS < 450.0)
        _F0_MID_MASK = (_F0_FREQS >= 450.0) & (_F0_FREQS < 1800.0)
        _F0_HIGH_MASK = (_F0_FREQS >= 1800.0) & (_F0_FREQS <= 3800.0)
    except OPTIONAL_IMPORT_ERRORS as exc:
        logger.warning("editorial_v2 numpy acoustic init failed; degrading to non-acoustic mode: %s", exc)
        np = None  # type: ignore[assignment]
        _F0_WINDOW = None
        _F0_FREQS = None
        _F0_LOW_MASK = None
        _F0_MID_MASK = None
        _F0_HIGH_MASK = None


def _di():
    from backend.pipeline.editorial_v2 import discourse_index

    return discourse_index


def _parse_entry_time(entry: dict[str, Any], ts_key: str, num_key: str) -> float | None:
    if num_key in entry and entry[num_key] is not None:
        try:
            return float(entry[num_key])
        except (TypeError, ValueError):
            pass
    if ts_key in entry and entry[ts_key] is not None:
        try:
            return to_seconds(str(entry[ts_key]))
        except (TypeError, ValueError):
            pass
    return None


def normalize_srt_rows(srt_entries: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """Deduplicate rolling platform captions and restore real speech spans."""
    parse_time = _di()._parse_entry_time
    kept: list[dict[str, Any]] = []

    for raw_idx, entry in enumerate(srt_entries):
        if not isinstance(entry, dict):
            continue
        start = parse_time(entry, "start_time", "start")
        end = parse_time(entry, "end_time", "end")
        if start is None or end is None:
            continue
        if end < start:
            end = start

        raw_text = str(entry.get("text") or "")
        lines_out: list[str] = []
        for raw_line in raw_text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
            cleaned_line = _INLINE_HTML_TAG_RE.sub("", html.unescape(raw_line))
            cleaned_line = re.sub(r"\s+", " ", cleaned_line).strip()
            if cleaned_line and (not lines_out or cleaned_line.lower() != lines_out[-1].lower()):
                lines_out.append(cleaned_line)
        if not lines_out:
            continue

        if kept:
            prev_text_raw = kept[-1]["_raw_joined"]
            prev_last_line = kept[-1]["_last_line"]
            while len(lines_out) > 1 and lines_out[0].lower() in (
                prev_text_raw.lower(),
                prev_last_line.lower(),
            ):
                lines_out.pop(0)

        joined_raw = " ".join(lines_out).strip()
        if not joined_raw:
            continue

        explicit_turn, explicit_speaker, body_after_speaker = has_explicit_speaker_marker(joined_raw)
        clean_text, has_music, has_laughter = strip_inline_noise_tags(body_after_speaker)
        if not clean_text and not has_music and not has_laughter:
            continue

        if kept and clean_text:
            prev = kept[-1]
            prev_clean = prev["text"]
            prev_lower = prev_clean.lower()
            curr_lower = clean_text.lower()

            if curr_lower == prev_lower and not explicit_turn:
                prev["end"] = max(prev["end"], end)
                prev["has_music_tag"] = prev["has_music_tag"] or has_music
                prev["has_laughter_tag"] = prev["has_laughter_tag"] or has_laughter
                continue

            dur = max(0.0, end - start)
            if dur <= 0.08 and prev_lower and curr_lower in prev_lower:
                continue

            if (
                not explicit_turn
                and prev_lower
                and curr_lower.startswith(prev_lower)
                and len(clean_text) > len(prev_clean)
            ):
                suffix = clean_text[len(prev_clean) :].lstrip(" ,;:-")
                if suffix:
                    clean_text = suffix
                    lines_out = [suffix]
                else:
                    prev["end"] = max(prev["end"], end)
                    continue

        if kept and kept[-1]["end"] > start:
            kept[-1]["end"] = max(kept[-1]["start"] + 0.01, start)

        kept.append(
            {
                "raw_srt_index": raw_idx,
                "start": float(start),
                "end": float(max(end, start + 0.01)),
                "text": clean_text,
                "explicit_turn": explicit_turn,
                "explicit_speaker": explicit_speaker,
                "has_music_tag": has_music,
                "has_laughter_tag": has_laughter,
                "_raw_joined": joined_raw,
                "_last_line": lines_out[-1],
            }
        )

    for item in kept:
        item.pop("_raw_joined", None)
        item.pop("_last_line", None)
    return kept


def _resolve_ffmpeg_bin() -> str | None:
    try:
        from backend.utils.ffmpeg_utils import get_ffmpeg_path

        resolved = get_ffmpeg_path()
        if resolved:
            return resolved
    except Exception:  # noqa: BLE001
        pass
    return shutil.which("ffmpeg")


def build_voice_valley_index(
    media_path: str | Path | None,
    *,
    min_valley_sec: float = 0.18,
    frame_ms: float = _FRAME_MS,
) -> tuple[list[VoiceValley], float, Any]:
    """Single-pass 16kHz mono 280-3400Hz voice-band RMS valley detector."""
    np_mod = _di().np
    if media_path is None or np_mod is None:
        return [], 0.0, None
    path = Path(media_path)
    if not path.is_file():
        return [], 0.0, None

    ffmpeg_bin = _di()._resolve_ffmpeg_bin()
    if not ffmpeg_bin:
        return [], 0.0, None

    cmd = [
        ffmpeg_bin,
        "-v",
        "error",
        "-i",
        str(path),
        "-vn",
        "-ac",
        "1",
        "-ar",
        str(_SAMPLE_RATE),
        "-af",
        "highpass=f=280,lowpass=f=3400",
        "-f",
        "s16le",
        "-",
    ]
    try:
        proc = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
            timeout=120,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        logger.debug("editorial_v2 ffmpeg voice-band decode skipped: %s", exc)
        return [], 0.0, None

    if proc.returncode != 0 or not proc.stdout:
        return [], 0.0, None

    n_samples = len(proc.stdout) // 2
    if n_samples < _FRAME_SAMPLES * 4:
        return [], 0.0, None

    try:
        pcm = np_mod.frombuffer(proc.stdout[: n_samples * 2], dtype=np_mod.int16).astype(np_mod.float32) / 32768.0
        frame_samples = max(80, int(round(_SAMPLE_RATE * frame_ms / 1000.0)))
        frame_sec = frame_samples / float(_SAMPLE_RATE)
        n_frames = len(pcm) // frame_samples
        if n_frames < 4:
            return [], 0.0, pcm

        frames = pcm[: n_frames * frame_samples].reshape(n_frames, frame_samples)
        vb_rms = np_mod.sqrt(np_mod.mean(frames * frames, axis=1))

        win_frames = max(40, int(round(_LOCAL_WINDOW_SEC / frame_sec)))
        step_frames = max(20, win_frames // 2)

        is_valley = np_mod.zeros(n_frames, dtype=bool)
        frame_contrast = np_mod.zeros(n_frames, dtype=np_mod.float32)
    except MemoryError as exc:
        logger.warning(
            "editorial_v2 voice-band acoustic array allocation failed (%s, samples=%d); degrading to non-acoustic mode",
            type(exc).__name__,
            n_samples,
        )
        return [], 0.0, None
    speech_windows = 0
    bgm_windows = 0

    starts = list(range(0, max(1, n_frames - win_frames + 1), step_frames))
    if not starts or starts[-1] + win_frames < n_frames:
        starts.append(max(0, n_frames - win_frames))

    for w_start in starts:
        w_end = min(n_frames, w_start + win_frames)
        seg = vb_rms[w_start:w_end]
        if seg.size < 4:
            continue
        p12 = float(np.percentile(seg, 12))
        p80 = float(np.percentile(seg, 80))
        contrast = p80 / max(1e-5, p12)
        if p80 >= 0.012:
            speech_windows += 1
            if p12 >= 0.0015 and (p12 / max(p80, 1e-5)) >= 0.008:
                bgm_windows += 1
        if contrast >= _VALLEY_CONTRAST_MIN and p80 >= 5e-4:
            threshold = p12 + 0.18 * (p80 - p12)
            local_mask = seg <= threshold
            is_valley[w_start:w_end] |= local_mask
            frame_contrast[w_start:w_end] = np.maximum(frame_contrast[w_start:w_end], contrast)

    bgm_bed_ratio = round(bgm_windows / speech_windows, 4) if speech_windows > 0 else 0.0

    valleys: list[VoiceValley] = []
    min_run = max(1, int(math.ceil(min_valley_sec / frame_sec)))
    idx = 0
    while idx < n_frames:
        if not is_valley[idx]:
            idx += 1
            continue
        run_end = idx + 1
        while run_end < n_frames and is_valley[run_end]:
            run_end += 1
        if run_end - idx >= min_run:
            v_start = round(idx * frame_sec, 3)
            v_end = round(run_end * frame_sec, 3)
            v_rms = float(np.mean(vb_rms[idx:run_end]))
            v_contrast = float(np.mean(frame_contrast[idx:run_end]))
            valleys.append(
                VoiceValley(
                    start=v_start,
                    end=v_end,
                    floor_rms=round(v_rms, 6),
                    contrast_ratio=round(v_contrast, 3),
                )
            )
        idx = run_end

    return valleys, bgm_bed_ratio, pcm


def _inject_pauses(
    norm_rows: Sequence[dict[str, Any]],
    valleys: Sequence[VoiceValley],
) -> list[float]:
    """Compute ``pause_after_sec`` for each row from SRT gaps and acoustic valleys."""
    n = len(norm_rows)
    if n == 0:
        return []
    valley_starts = [v.start for v in valleys]
    pauses: list[float] = [0.0] * n

    for i in range(n - 1):
        curr_end = norm_rows[i]["end"]
        next_start = norm_rows[i + 1]["start"]
        srt_gap = max(0.0, next_start - curr_end)
        best_pause = srt_gap

        if valleys:
            win_lo = max(norm_rows[i]["start"] + 0.1, curr_end - 0.35)
            win_hi = next_start + 0.35
            pos = bisect.bisect_left(valley_starts, win_lo - 2.0)
            while pos < len(valleys) and valleys[pos].start <= win_hi:
                v = valleys[pos]
                if v.end >= win_lo and v.start <= win_hi:
                    if v.duration > best_pause:
                        best_pause = v.duration
                pos += 1

        pauses[i] = round(best_pause, 3)
    return pauses


def _extract_6d_acoustic_features(pcm: np.ndarray, start_sec: float, end_sec: float) -> np.ndarray | None:
    """Extract a 6D zero-download acoustic vector from 16kHz mono PCM (vectorized NumPy)."""
    if _di().np is None or _F0_WINDOW is None:
        return None
    s_idx = max(0, int(start_sec * _SAMPLE_RATE))
    e_idx = min(len(pcm), int(end_sec * _SAMPLE_RATE))
    seg = pcm[s_idx:e_idx]
    if seg.size < 1600:
        return None
    if seg.size > _SAMPLE_RATE * 4:
        seg = seg[: _SAMPLE_RATE * 4]
    if seg.size < _F0_FRAME_LEN:
        return None

    frames = np.lib.stride_tricks.sliding_window_view(seg, _F0_FRAME_LEN)[::_F0_HOP]
    energies = np.mean(frames * frames, axis=1)
    active = frames[energies >= 1e-5]
    if active.shape[0] == 0:
        return None

    mag = np.abs(np.fft.rfft(active * _F0_WINDOW, axis=1))
    power = mag * mag
    total_power = np.sum(power, axis=1) + 1e-12
    centroids = np.sum(mag * _F0_FREQS, axis=1) / (np.sum(mag, axis=1) + 1e-12)
    band_lows = np.sum(power[:, _F0_LOW_MASK], axis=1) / total_power
    band_mids = np.sum(power[:, _F0_MID_MASK], axis=1) / total_power
    band_highs = np.sum(power[:, _F0_HIGH_MASK], axis=1) / total_power

    min_lag = _SAMPLE_RATE // 340
    max_lag = _SAMPLE_RATE // 75
    centered = active - np.mean(active, axis=1, keepdims=True)
    spec_ac = np.fft.rfft(centered, n=1024, axis=1)
    ac = np.fft.irfft(
        spec_ac.real * spec_ac.real + spec_ac.imag * spec_ac.imag,
        n=1024,
        axis=1,
    )[:, : max_lag + 1]
    ac0 = ac[:, 0]
    valid_ac = ac0 > 1e-8
    f0_vals = np.empty(0, dtype=np.float32)
    if np.any(valid_ac):
        search = ac[valid_ac, min_lag : max_lag + 1]
        peak_rel = np.argmax(search, axis=1)
        peak_vals = search[np.arange(search.shape[0]), peak_rel] / ac0[valid_ac]
        voiced = peak_vals >= 0.30
        if np.any(voiced):
            lags = min_lag + peak_rel[voiced]
            f0_vals = _SAMPLE_RATE / lags.astype(np.float32)

    med_f0 = float(np.median(f0_vals)) if f0_vals.size > 0 else 160.0
    iqr_f0 = (
        float(np.percentile(f0_vals, 75) - np.percentile(f0_vals, 25))
        if f0_vals.size >= 4
        else 20.0
    )
    return np.array(
        [
            med_f0,
            iqr_f0,
            float(np.median(centroids)),
            float(np.median(band_lows)),
            float(np.median(band_mids)),
            float(np.median(band_highs)),
        ],
        dtype=np.float32,
    )


def _cluster_acoustic_speakers(features: np.ndarray) -> tuple[list[str], float]:
    """Deterministic 2-cluster NumPy k-means with silhouette separation check."""
    n = len(features)
    if _di().np is None or n < 4:
        return [""] * n, 0.0

    mean = np.mean(features, axis=0)
    std = np.std(features, axis=0)
    std = np.where(std < 1e-6, 1.0, std)
    z = (features - mean) / std

    d_from_zero = np.linalg.norm(z - z[0], axis=1)
    c0_idx = int(np.argmax(d_from_zero))
    d_from_c0 = np.linalg.norm(z - z[c0_idx], axis=1)
    c1_idx = int(np.argmax(d_from_c0))
    if c0_idx == c1_idx or float(d_from_c0[c1_idx]) < 1e-8:
        return [""] * n, 0.0

    centroids = np.stack([z[c0_idx].copy(), z[c1_idx].copy()], axis=0)
    labels = np.zeros(n, dtype=np.int32)
    for _ in range(15):
        d0 = np.linalg.norm(z - centroids[0], axis=1)
        d1 = np.linalg.norm(z - centroids[1], axis=1)
        new_labels = (d1 < d0).astype(np.int32)
        if np.array_equal(new_labels, labels):
            break
        labels = new_labels
        for k in (0, 1):
            members = z[labels == k]
            if len(members) > 0:
                centroids[k] = np.mean(members, axis=0)

    count0 = int(np.sum(labels == 0))
    count1 = int(np.sum(labels == 1))
    if count0 == 0 or count1 == 0:
        return [""] * n, 0.0

    if n > 256:
        sample_idx = np.linspace(0, n - 1, 256, dtype=np.int32)
        z_s = z[sample_idx]
        l_s = labels[sample_idx]
    else:
        z_s = z
        l_s = labels
    m = len(z_s)
    dists = np.linalg.norm(z_s[:, None, :] - z_s[None, :, :], axis=2)
    sil_scores: list[float] = []
    for i in range(m):
        same = (l_s == l_s[i]) & (np.arange(m) != i)
        other = l_s != l_s[i]
        a_i = float(np.mean(dists[i, same])) if np.any(same) else 0.0
        b_i = float(np.mean(dists[i, other])) if np.any(other) else 0.0
        denom = max(a_i, b_i, 1e-8)
        sil_scores.append((b_i - a_i) / denom)
    sil = float(np.mean(sil_scores)) if sil_scores else 0.0

    if sil < 0.22:
        return [""] * n, sil

    first_label = int(labels[0])
    tag_map = {first_label: "S1", 1 - first_label: "S2"}
    return [tag_map[int(lbl)] for lbl in labels], sil
