"""Layer 1: Deterministic discourse, pause-valley, turn, and genre indexer.

Zero external model downloads (no pyannote / HuggingFace / PyTorch).
Builds a structured ``DiscourseDocument`` from raw SRT entries and an optional
local media file via single-pass FFmpeg 16kHz voice-band RMS + NumPy acoustic
clustering.
"""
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

try:
    import numpy as np
except ImportError:  # pragma: no cover - optional in minimal portable runtimes
    np = None  # type: ignore[assignment]

from backend.pipeline.quality import to_seconds

from .contracts import (
    DiscourseDocument,
    DiscourseRow,
    DiscourseTurn,
    GenreKind,
    TurnRole,
    VoiceValley,
    envelope_for_genre,
    turn_role_to_tag,
)
from .discourse_rules import (
    detect_language,
    has_explicit_speaker_marker,
    is_backchannel_utterance,
    is_intro_outro_monologue,
    is_question_clause,
    is_stream_chat_utterance,
    is_topic_pivot_opener,
    strip_inline_noise_tags,
)

logger = logging.getLogger(__name__)

_INLINE_HTML_TAG_RE = re.compile(r"<[^>]+>")
_SAMPLE_RATE = 16_000
_FRAME_MS = 25.0
_FRAME_SAMPLES = int(_SAMPLE_RATE * _FRAME_MS / 1000.0)  # 400 samples
_LOCAL_WINDOW_SEC = 30.0
_VALLEY_CONTRAST_MIN = 2.1
_ACOUSTIC_VALLEY_GAP_SEC = 0.38
_PAUSE_TAG_MIN_SEC = 0.75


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
    """Deduplicate rolling platform captions and restore real speech spans.

    Preserves ``raw_srt_index`` (0-based index into ``srt_entries``), strips
    inline HTML and noise tags (``[music]``, ``[laughter]``, ``[applause]``),
    extracts explicit speaker markers (``>>``, ``- ``, ``Speaker:``), and clamps
    rolling timestamp overlaps so ``prev["end"] <= curr["start"]``.
    """
    kept: list[dict[str, Any]] = []

    for raw_idx, entry in enumerate(srt_entries):
        if not isinstance(entry, dict):
            continue
        start = _parse_entry_time(entry, "start_time", "start")
        end = _parse_entry_time(entry, "end_time", "end")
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

        # Extract speaker markers and inline noise tags before cumulative diffing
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

            if not explicit_turn and prev_lower and curr_lower.startswith(prev_lower) and len(clean_text) > len(prev_clean):
                suffix = clean_text[len(prev_clean):].lstrip(" ,;:-")
                if suffix:
                    clean_text = suffix
                    lines_out = [suffix]
                else:
                    prev["end"] = max(prev["end"], end)
                    continue

        # Clamp rolling timestamp overlap on previous cue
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
    except Exception:  # noqa: BLE001 - fall back to PATH lookup
        pass
    return shutil.which("ffmpeg")


def build_voice_valley_index(
    media_path: str | Path | None,
    *,
    min_valley_sec: float = 0.18,
    frame_ms: float = _FRAME_MS,
) -> tuple[list[VoiceValley], float, Any]:
    """Single-pass 16kHz mono 280-3400Hz voice-band RMS valley detector.

    Returns ``(valleys, bgm_bed_ratio, pcm_float32_or_none)``.
    Gracefully falls back to ``([], 0.0, None)`` when ``media_path`` is None,
    missing, unreadable, ``numpy`` is absent, or ``ffmpeg`` is unavailable.
    """
    if media_path is None or np is None:
        return [], 0.0, None
    path = Path(media_path)
    if not path.is_file():
        return [], 0.0, None

    ffmpeg_bin = _resolve_ffmpeg_bin()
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

    pcm = np.frombuffer(proc.stdout[: n_samples * 2], dtype=np.int16).astype(np.float32) / 32768.0
    frame_samples = max(80, int(round(_SAMPLE_RATE * frame_ms / 1000.0)))
    frame_sec = frame_samples / float(_SAMPLE_RATE)
    n_frames = len(pcm) // frame_samples
    if n_frames < 4:
        return [], 0.0, pcm

    frames = pcm[: n_frames * frame_samples].reshape(n_frames, frame_samples)
    vb_rms = np.sqrt(np.mean(frames * frames, axis=1))

    win_frames = max(40, int(round(_LOCAL_WINDOW_SEC / frame_sec)))
    step_frames = max(20, win_frames // 2)

    is_valley = np.zeros(n_frames, dtype=bool)
    frame_contrast = np.zeros(n_frames, dtype=np.float32)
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


_F0_FRAME_LEN = 640   # 40ms @ 16kHz
_F0_HOP = 480         # 30ms @ 16kHz
if np is not None:
    _F0_WINDOW = np.hanning(_F0_FRAME_LEN).astype(np.float32)
    _F0_FREQS = np.fft.rfftfreq(_F0_FRAME_LEN, d=1.0 / _SAMPLE_RATE).astype(np.float32)
    _F0_LOW_MASK = (_F0_FREQS >= 120.0) & (_F0_FREQS < 450.0)
    _F0_MID_MASK = (_F0_FREQS >= 450.0) & (_F0_FREQS < 1800.0)
    _F0_HIGH_MASK = (_F0_FREQS >= 1800.0) & (_F0_FREQS <= 3800.0)
else:
    _F0_WINDOW = None
    _F0_FREQS = None
    _F0_LOW_MASK = None
    _F0_MID_MASK = None
    _F0_HIGH_MASK = None


def _extract_6d_acoustic_features(pcm: np.ndarray, start_sec: float, end_sec: float) -> np.ndarray | None:
    """Extract a 6D zero-download acoustic vector from 16kHz mono PCM (vectorized NumPy).

    Dimensions:
    0: median F0 (Hz, autocorrelation in [75, 340] Hz)
    1: IQR of F0 (Hz)
    2: spectral centroid (Hz)
    3: low-band energy ratio (120-450 Hz, chest resonance)
    4: mid-band energy ratio (450-1800 Hz, vowel core)
    5: high-band energy ratio (1800-3800 Hz, sibilance brightness)
    """
    if np is None or _F0_WINDOW is None:
        return None
    s_idx = max(0, int(start_sec * _SAMPLE_RATE))
    e_idx = min(len(pcm), int(end_sec * _SAMPLE_RATE))
    seg = pcm[s_idx:e_idx]
    if seg.size < 1600:  # < 0.1s
        return None

    # Cap analysis slice to first 4s of the block for O(1) speed on long monologues
    if seg.size > _SAMPLE_RATE * 4:
        seg = seg[: _SAMPLE_RATE * 4]

    if seg.size < _F0_FRAME_LEN:
        return None

    frames = np.lib.stride_tricks.sliding_window_view(seg, _F0_FRAME_LEN)[::_F0_HOP]
    energies = np.mean(frames * frames, axis=1)
    active = frames[energies >= 1e-5]
    if active.shape[0] == 0:
        return None

    # Batched 2D spectrum
    mag = np.abs(np.fft.rfft(active * _F0_WINDOW, axis=1))
    power = mag * mag
    total_power = np.sum(power, axis=1) + 1e-12
    centroids = np.sum(mag * _F0_FREQS, axis=1) / (np.sum(mag, axis=1) + 1e-12)
    band_lows = np.sum(power[:, _F0_LOW_MASK], axis=1) / total_power
    band_mids = np.sum(power[:, _F0_MID_MASK], axis=1) / total_power
    band_highs = np.sum(power[:, _F0_HIGH_MASK], axis=1) / total_power

    # Batched FFT autocorrelation F0
    min_lag = _SAMPLE_RATE // 340  # ~47 samples
    max_lag = _SAMPLE_RATE // 75   # ~213 samples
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
    """Deterministic 2-cluster NumPy k-means with silhouette separation check.

    Returns ``(speaker_labels, silhouette_score)``.  If separation is below
    ``0.22``, returns empty labels so similar voices are never mislabeled.
    """
    n = len(features)
    if np is None or n < 4:
        return [""] * n, 0.0

    mean = np.mean(features, axis=0)
    std = np.std(features, axis=0)
    std = np.where(std < 1e-6, 1.0, std)
    z = (features - mean) / std

    # Deterministic O(N) farthest-first initialization (avoids O(N^2) dense pairwise tensor)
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

    # Compute mean silhouette score on at most 256 deterministic samples (O(1) bounded memory)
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

    # Order labels so the first-appearing speaker is S1
    first_label = int(labels[0])
    tag_map = {first_label: "S1", 1 - first_label: "S2"}
    return [tag_map[int(lbl)] for lbl in labels], sil


def _build_turns(
    norm_rows: Sequence[dict[str, Any]],
    pauses: Sequence[float],
    pcm: np.ndarray | None,
) -> tuple[list[int], list[bool], list[str], list[bool]]:
    """Assign ``(turn_ids, is_turn_starts, speaker_tags, is_backchannels)`` per row."""
    n = len(norm_rows)
    if n == 0:
        return [], [], [], []

    has_explicit_markers = sum(1 for r in norm_rows if r["explicit_turn"]) >= 2

    turn_ids = [0] * n
    is_turn_starts = [False] * n
    speaker_tags = [""] * n
    is_backchannels = [False] * n

    if has_explicit_markers:
        # Signal A: Explicit >> / Speaker: markers with <= 1.6s backchannel folding
        curr_turn = 0
        speaker_slots: dict[str, str] = {}
        active_speaker = "S1"
        just_folded_backchannel = False

        for i, row in enumerate(norm_rows):
            dur = max(0.0, row["end"] - row["start"])
            explicit_turn = bool(row["explicit_turn"])
            explicit_name = str(row.get("explicit_speaker") or "").strip()

            if i == 0:
                if explicit_name:
                    speaker_slots.setdefault(explicit_name, f"S{len(speaker_slots) + 1}")
                    active_speaker = speaker_slots[explicit_name]
                turn_ids[0] = 0
                is_turn_starts[0] = True
                speaker_tags[0] = active_speaker
                continue

            if explicit_turn:
                if is_backchannel_utterance(row["text"], dur):
                    # Fold short listener backchannel into current speaker's macro turn
                    is_backchannels[i] = True
                    turn_ids[i] = curr_turn
                    is_turn_starts[i] = False
                    speaker_tags[i] = active_speaker
                    just_folded_backchannel = True
                    continue

                if just_folded_backchannel and not explicit_name:
                    # Main speaker resuming immediately after a folded backchannel
                    turn_ids[i] = curr_turn
                    is_turn_starts[i] = False
                    speaker_tags[i] = active_speaker
                    just_folded_backchannel = False
                    continue

                just_folded_backchannel = False
                curr_turn += 1
                if explicit_name:
                    if explicit_name not in speaker_slots:
                        speaker_slots[explicit_name] = f"S{len(speaker_slots) + 1}"
                    active_speaker = speaker_slots[explicit_name]
                else:
                    active_speaker = "S2" if active_speaker == "S1" else "S1"
                turn_ids[i] = curr_turn
                is_turn_starts[i] = True
                speaker_tags[i] = active_speaker
            else:
                just_folded_backchannel = False
                turn_ids[i] = curr_turn
                is_turn_starts[i] = False
                speaker_tags[i] = active_speaker

        return turn_ids, is_turn_starts, speaker_tags, is_backchannels

    # Signal B: No explicit >> markers — segment across >= 0.38s valleys + acoustic clustering
    blocks: list[tuple[int, int]] = []
    b_start = 0
    for i in range(n - 1):
        curr_text = norm_rows[i]["text"]
        next_text = norm_rows[i + 1]["text"]
        pause = pauses[i]
        curr_is_q = is_question_clause(curr_text)
        next_is_q = is_question_clause(next_text)
        next_is_pivot = is_topic_pivot_opener(next_text)

        block_dur = norm_rows[i]["end"] - norm_rows[b_start]["start"]

        split_here = False
        if pause >= _ACOUSTIC_VALLEY_GAP_SEC:
            split_here = True
        elif curr_is_q and not next_is_q:
            split_here = True
        elif not curr_is_q and (next_is_q or next_is_pivot) and (pause >= 0.35 or block_dur >= 3.5):
            split_here = True
        elif (
            block_dur >= 15.0
            and (next_is_q or next_is_pivot)
            and is_intro_outro_monologue(
                " ".join(norm_rows[r]["text"] for r in range(b_start, min(i + 1, b_start + 10)))
            )
        ):
            split_here = True

        if split_here:
            blocks.append((b_start, i))
            b_start = i + 1
    blocks.append((b_start, n - 1))

    # Extract 6D acoustic features for each block when PCM is available
    block_feats: list[np.ndarray | None] = []
    if np is not None and pcm is not None and len(pcm) > 0:
        for bs, be in blocks:
            feat = _extract_6d_acoustic_features(pcm, norm_rows[bs]["start"], norm_rows[be]["end"])
            block_feats.append(feat)
    else:
        block_feats = [None] * len(blocks)

    valid_indices = [idx for idx, f in enumerate(block_feats) if f is not None]
    block_speakers = [""] * len(blocks)
    if np is not None and len(valid_indices) >= 4:
        feat_matrix = np.stack([block_feats[idx] for idx in valid_indices], axis=0)
        clustered_tags, _sil = _cluster_acoustic_speakers(feat_matrix)
        for idx, tag in zip(valid_indices, clustered_tags):
            block_speakers[idx] = tag

    # Merge adjacent blocks into macro turns unless acoustic distance / speaker / Q-A boundary indicates a turn change
    curr_turn = 0
    prev_feat: np.ndarray | None = None
    prev_speaker = ""
    prev_ended_with_q = False

    for b_idx, (bs, be) in enumerate(blocks):
        b_dur = max(0.0, norm_rows[be]["end"] - norm_rows[bs]["start"])
        b_text = " ".join(norm_rows[r]["text"] for r in range(bs, be + 1)).strip()
        b_feat = block_feats[b_idx]
        b_spk = block_speakers[b_idx]
        b_has_q = any(is_question_clause(norm_rows[r]["text"]) for r in range(bs, be + 1))

        if b_idx == 0:
            prev_feat = b_feat
            prev_speaker = b_spk
            prev_ended_with_q = is_question_clause(norm_rows[be]["text"])
            for r in range(bs, be + 1):
                turn_ids[r] = 0
                is_turn_starts[r] = r == bs
                speaker_tags[r] = b_spk
            continue

        # Backchannel folding for short interjections
        if b_dur <= 1.6 and is_backchannel_utterance(b_text, b_dur):
            for r in range(bs, be + 1):
                turn_ids[r] = curr_turn
                is_turn_starts[r] = False
                speaker_tags[r] = prev_speaker
                is_backchannels[r] = True
            continue

        is_new_turn = False
        # 1. Acoustic speaker cluster changed with sustained duration >= 2.0s
        if b_spk and prev_speaker and b_spk != prev_speaker and b_dur >= 2.0:
            is_new_turn = True
        # 2. Direct 6D acoustic cosine distance + pitch jump across >= 0.38s valley
        elif np is not None and b_feat is not None and prev_feat is not None and b_dur >= 2.0:
            cos_sim = float(
                np.dot(b_feat, prev_feat)
                / (np.linalg.norm(b_feat) * np.linalg.norm(prev_feat) + 1e-8)
            )
            f0_ratio = abs(float(b_feat[0]) - float(prev_feat[0])) / max(float(prev_feat[0]), 80.0)
            if (1.0 - cos_sim) > 0.08 or f0_ratio > 0.25:
                is_new_turn = True
        # 3. Clear Q->A or A->Q / topic-pivot discourse boundary
        if prev_ended_with_q and not b_has_q:
            is_new_turn = True
        elif not prev_ended_with_q and (is_question_clause(norm_rows[bs]["text"]) or is_topic_pivot_opener(norm_rows[bs]["text"])):
            prev_bs, prev_be = blocks[b_idx - 1]
            prev_dur = norm_rows[prev_be]["end"] - norm_rows[prev_bs]["start"]
            if pauses[bs - 1] >= 0.35 or prev_dur >= 3.5:
                is_new_turn = True

        if is_new_turn:
            curr_turn += 1
            prev_speaker = b_spk
            prev_feat = b_feat
        else:
            if not prev_speaker and b_spk:
                prev_speaker = b_spk
            if prev_feat is None and b_feat is not None:
                prev_feat = b_feat

        prev_ended_with_q = is_question_clause(norm_rows[be]["text"])
        for r in range(bs, be + 1):
            turn_ids[r] = curr_turn
            is_turn_starts[r] = is_new_turn and (r == bs)
            speaker_tags[r] = prev_speaker

    return turn_ids, is_turn_starts, speaker_tags, is_backchannels


def _classify_turn_role(
    turn_rows: Sequence[dict[str, Any]],
    row_indices: Sequence[int],
    backchannel_flags: Sequence[bool],
    total_sec: float,
) -> tuple[TurnRole, bool, int | None]:
    """Classify a macro turn into one of the 5 ``TurnRole`` categories.

    Returns ``(role, has_question, question_row_id)``.
    """
    start = turn_rows[0]["start"]
    end = turn_rows[-1]["end"]
    dur = max(0.0, end - start)
    joined = " ".join(r["text"] for r in turn_rows if r["text"]).strip()

    if not joined or all(backchannel_flags):
        return "backchannel_or_noise", False, None
    if dur <= 2.0 and is_backchannel_utterance(joined, dur):
        return "backchannel_or_noise", False, None

    # Check question rows inside the turn
    q_positions = [idx for idx, r in enumerate(turn_rows) if is_question_clause(r["text"])]
    has_q = bool(q_positions)

    # Intro / outro check (near start/end of video or pure welcome/CTA without Q&A)
    near_edge = (
        start <= max(240.0, 0.15 * total_sec)
        or end >= max(0.0, total_sec - max(120.0, 0.12 * total_sec))
    )
    if dur <= 95.0 and is_intro_outro_monologue(joined) and (near_edge or not has_q):
        return "intro_outro_monologue", has_q, (row_indices[q_positions[0]] if has_q else None)

    if has_q:
        # Find the start of the trailing question block (last contiguous question cluster)
        last_q_pos = q_positions[-1]
        tail_time_after_q = max(0.0, end - turn_rows[last_q_pos]["end"])

        # Walk back to the start of the contiguous trailing question(s)
        core_q_pos = last_q_pos
        while core_q_pos > 0 and (
            (core_q_pos - 1) in q_positions
            or (turn_rows[last_q_pos]["end"] - turn_rows[core_q_pos - 1]["start"] <= 14.0
                and is_question_clause(turn_rows[core_q_pos - 1]["text"]))
        ):
            core_q_pos -= 1
        core_q_row_id = row_indices[core_q_pos]

        # Pure question turn (< 18s)
        if dur < 18.0 and tail_time_after_q <= 6.0:
            return "question_turn", True, core_q_row_id

        # Long host preamble ending in a question (18s - 110s)
        if 18.0 <= dur <= 110.0 and tail_time_after_q <= 8.0:
            return "preamble_question_turn", True, core_q_row_id

        return "substantive_speech_turn", True, core_q_row_id

    return "substantive_speech_turn", False, None


def classify_genre(
    rows: Sequence[DiscourseRow],
    turns: Sequence[DiscourseTurn],
    valleys: Sequence[VoiceValley],
    total_sec: float,
    bgm_bed_ratio: float,
) -> tuple[GenreKind, dict[str, float]]:
    """Deterministic 5-genre classifier based on transcript and acoustic statistics."""
    dur_min = max(total_sec / 60.0, 0.25)
    active_turns = [t for t in turns if t.role != "backchannel_or_noise"]
    turn_count = len(active_turns)
    turns_per_min = turn_count / dur_min

    # Speaker share
    speaker_dur: dict[str, float] = {}
    total_spoken = 0.0
    for t in active_turns:
        d = max(0.1, t.duration)
        total_spoken += d
        spk = t.speaker_tag or "S1"
        speaker_dur[spk] = speaker_dur.get(spk, 0.0) + d
    active_speakers = len([k for k, v in speaker_dur.items() if v >= max(3.0, 0.05 * total_spoken)])
    top1_speaker_share = (max(speaker_dur.values()) / total_spoken) if total_spoken > 0 else 1.0

    q_turns = sum(1 for t in active_turns if t.role in ("question_turn", "preamble_question_turn"))
    preamble_q_count = sum(1 for t in active_turns if t.role == "preamble_question_turn")
    intro_outro_count = sum(1 for t in active_turns if t.role == "intro_outro_monologue")
    question_turn_ratio = (q_turns / turn_count) if turn_count > 0 else 0.0

    turn_durs = sorted(t.duration for t in active_turns)
    median_turn_sec = turn_durs[len(turn_durs) // 2] if turn_durs else 0.0

    long_pauses = sum(1 for r in rows if r.pause_after_sec >= 1.2)
    long_pause_per_min = long_pauses / dur_min

    backchannel_count = sum(1 for r in rows if r.is_backchannel)
    backchannel_per_min = backchannel_count / dur_min

    stream_chat_hits = sum(1 for r in rows if is_stream_chat_utterance(r.text))
    stream_chat_rate = (stream_chat_hits / len(rows)) if rows else 0.0

    stats = {
        "turns_per_min": round(turns_per_min, 3),
        "top1_speaker_share": round(top1_speaker_share, 4),
        "active_speakers": float(active_speakers),
        "question_turn_ratio": round(question_turn_ratio, 4),
        "preamble_question_count": float(preamble_q_count),
        "median_turn_sec": round(median_turn_sec, 3),
        "long_pause_per_min": round(long_pause_per_min, 3),
        "backchannel_per_min": round(backchannel_per_min, 3),
        "bgm_bed_ratio": round(bgm_bed_ratio, 4),
        "stream_chat_lexical_rate": round(stream_chat_rate, 4),
        "valley_count": float(len(valleys)),
    }

    # 1. IRL / live stream: fragmented short turns + stream chat lexicon or dense pauses
    if (
        stream_chat_rate >= 0.08
        or (turns_per_min > 8.0 and (long_pause_per_min >= 1.2 or stream_chat_rate >= 0.03 or median_turn_sec < 6.0))
        or (median_turn_sec < 6.0 and turn_count >= 6 and (stream_chat_rate >= 0.04 or long_pause_per_min >= 1.5))
    ):
        return "irl_stream", stats

    # 2. Documentary narrative: persistent BGM bed + narrator intro/outro without Q&A dominance
    if bgm_bed_ratio > 0.45 and intro_outro_count >= 1 and question_turn_ratio < 0.15:
        return "documentary_narrative", stats

    # 3. Panel debate / multi-host podcast: long preamble setups, >=3 speakers, or high backchannel banter
    if (
        active_speakers >= 3
        or (
            preamble_q_count >= 2
            and (backchannel_per_min >= 0.75 or (preamble_q_count / max(1, q_turns)) >= 0.32)
        )
        or (active_speakers >= 2 and backchannel_per_min >= 1.0 and (preamble_q_count >= 1 or question_turn_ratio >= 0.12))
    ):
        return "panel_debate", stats

    # 4. Interview Q&A: clear alternating Q&A turns (including unannotated Whisper interviews)
    if (q_turns >= 2 or question_turn_ratio >= 0.12) and (top1_speaker_share <= 0.88 or turn_count >= 4):
        return "interview_qa", stats

    # 5. Monologue insight: single dominant speaker or low turn rate
    return "monologue_insight", stats


def build_discourse_document(
    srt_entries: Sequence[dict[str, Any]],
    video_path: str | Path | None = None,
) -> DiscourseDocument:
    """Build a complete Layer 1 ``DiscourseDocument`` from SRT entries and optional media."""
    norm_rows = normalize_srt_rows(srt_entries)
    if not norm_rows:
        env = envelope_for_genre("monologue_insight", 0.0)
        return DiscourseDocument(
            genre="monologue_insight",
            envelope=env,
            language="other",
            total_sec=0.0,
            has_bgm_bed=False,
            bgm_bed_ratio=0.0,
            rows=(),
            turns=(),
            valleys=(),
            stats={},
        )

    total_sec = round(max(norm_rows[-1]["end"], norm_rows[-1]["end"] - norm_rows[0]["start"], 0.1), 3)
    valleys, bgm_bed_ratio, pcm = build_voice_valley_index(video_path)
    if not valleys and len(norm_rows) >= 2:
        valleys = [
            VoiceValley(
                start=round(norm_rows[i]["end"], 3),
                end=round(norm_rows[i + 1]["start"], 3),
                floor_rms=0.0,
                contrast_ratio=3.0,
            )
            for i in range(len(norm_rows) - 1)
            if (norm_rows[i + 1]["start"] - norm_rows[i]["end"]) >= 0.22
        ]
    pauses = _inject_pauses(norm_rows, valleys)
    turn_ids, is_turn_starts, speaker_tags, is_backchannels = _build_turns(norm_rows, pauses, pcm)

    # Group row indices by turn_id
    turn_groups: list[list[int]] = []
    for idx, tid in enumerate(turn_ids):
        while len(turn_groups) <= tid:
            turn_groups.append([])
        turn_groups[tid].append(idx)

    turns: list[DiscourseTurn] = []
    row_role_tags = [""] * len(norm_rows)

    for tid, r_indices in enumerate(turn_groups):
        if not r_indices:
            continue
        t_rows = [norm_rows[r] for r in r_indices]
        t_bc_flags = [is_backchannels[r] for r in r_indices]
        role, has_q, q_row = _classify_turn_role(t_rows, r_indices, t_bc_flags, total_sec)
        role_tag = turn_role_to_tag(role)
        spk = speaker_tags[r_indices[0]]
        joined_text = " ".join(r["text"] for r in t_rows if r["text"]).strip()

        turns.append(
            DiscourseTurn(
                turn_id=tid,
                start_row=r_indices[0],
                end_row=r_indices[-1],
                start=t_rows[0]["start"],
                end=t_rows[-1]["end"],
                speaker_tag=spk,
                role=role,
                text=joined_text,
                has_question=has_q,
                question_row=q_row,
                backchannel_count=sum(1 for flag in t_bc_flags if flag),
            )
        )
        for r in r_indices:
            row_role_tags[r] = role_tag

    discourse_rows: list[DiscourseRow] = []
    for idx, raw in enumerate(norm_rows):
        discourse_rows.append(
            DiscourseRow(
                row_id=idx,
                raw_srt_index=raw["raw_srt_index"],
                start=raw["start"],
                end=raw["end"],
                text=raw["text"],
                pause_after_sec=pauses[idx],
                turn_id=turn_ids[idx],
                is_turn_start=is_turn_starts[idx],
                speaker_tag=speaker_tags[idx],
                turn_role=row_role_tags[idx],
                has_music_tag=raw["has_music_tag"],
                has_laughter_tag=raw["has_laughter_tag"],
                is_backchannel=is_backchannels[idx],
            )
        )

    language = detect_language([r.text for r in discourse_rows])
    genre, stats = classify_genre(discourse_rows, turns, valleys, total_sec, bgm_bed_ratio)
    envelope = envelope_for_genre(genre, total_sec)

    return DiscourseDocument(
        genre=genre,
        envelope=envelope,
        language=language,
        total_sec=total_sec,
        has_bgm_bed=bgm_bed_ratio >= 0.35,
        bgm_bed_ratio=bgm_bed_ratio,
        rows=tuple(discourse_rows),
        turns=tuple(turns),
        valleys=tuple(valleys),
        stats=stats,
    )


def _format_clock(seconds: float) -> str:
    total = max(0, int(seconds))
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def format_discourse_rows(
    doc: DiscourseDocument,
    start_idx: int = 0,
    end_idx: int | None = None,
) -> str:
    """Format a slice of ``doc.rows`` into compact LLM transcript lines.

    Turn-start rows emit ``row_id|clock|[T{turn_id} {speaker} {role}]|text``;
    continuation rows emit ``row_id|clock|text``.  Significant pauses
    (``>= 0.75s``) append `` [pXs]`` at the end of the line.
    """
    n = len(doc.rows)
    lo = max(0, int(start_idx))
    hi = n if end_idx is None else min(n, int(end_idx))
    lines: list[str] = []

    for row in doc.rows[lo:hi]:
        clock = _format_clock(row.start)
        pause_suffix = f" [p{row.pause_after_sec:.1f}s]" if row.pause_after_sec >= _PAUSE_TAG_MIN_SEC else ""
        if row.is_turn_start:
            header_parts = [f"T{row.turn_id}"]
            if row.speaker_tag:
                header_parts.append(row.speaker_tag)
            if row.turn_role:
                header_parts.append(row.turn_role)
            header = "[" + " ".join(header_parts) + "]"
            lines.append(f"{row.row_id}|{clock}|{header}|{row.text}{pause_suffix}")
        else:
            lines.append(f"{row.row_id}|{clock}|{row.text}{pause_suffix}")
    return "\n".join(lines)


__all__ = [
    "build_discourse_document",
    "build_voice_valley_index",
    "classify_genre",
    "format_discourse_rows",
    "normalize_srt_rows",
]
