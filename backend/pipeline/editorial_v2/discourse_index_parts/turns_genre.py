"""Turn segmentation, role/genre classification, DiscourseDocument assembly, and prompt formatting."""
from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

try:
    import numpy as np
except ImportError:  # pragma: no cover - optional in minimal portable runtimes
    np = None  # type: ignore[assignment]

from ..contracts import (
    DiscourseDocument,
    DiscourseRow,
    DiscourseTurn,
    GenreKind,
    TurnRole,
    VoiceValley,
    envelope_for_genre,
    turn_role_to_tag,
)
from ..discourse_rules import (
    detect_language,
    is_backchannel_utterance,
    is_intro_outro_monologue,
    is_question_clause,
    is_stream_chat_utterance,
    is_topic_pivot_opener,
)
from .srt_acoustics import _ACOUSTIC_VALLEY_GAP_SEC, _PAUSE_TAG_MIN_SEC


def _di():
    from backend.pipeline.editorial_v2 import discourse_index

    return discourse_index


def _build_turns(
    norm_rows: Sequence[dict[str, Any]],
    pauses: Sequence[float],
    pcm: Any,
) -> tuple[list[int], list[bool], list[str], list[bool]]:
    """Assign ``(turn_ids, is_turn_starts, speaker_tags, is_backchannels)`` per row."""
    d = _di()
    n = len(norm_rows)
    if n == 0:
        return [], [], [], []

    has_explicit_markers = sum(1 for r in norm_rows if r["explicit_turn"]) >= 2

    turn_ids = [0] * n
    is_turn_starts = [False] * n
    speaker_tags = [""] * n
    is_backchannels = [False] * n

    if has_explicit_markers:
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
                    is_backchannels[i] = True
                    turn_ids[i] = curr_turn
                    is_turn_starts[i] = False
                    speaker_tags[i] = active_speaker
                    just_folded_backchannel = True
                    continue

                if just_folded_backchannel and not explicit_name:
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

    block_feats: list[Any] = []
    if np is not None and pcm is not None and len(pcm) > 0:
        for bs, be in blocks:
            feat = d._extract_6d_acoustic_features(pcm, norm_rows[bs]["start"], norm_rows[be]["end"])
            block_feats.append(feat)
    else:
        block_feats = [None] * len(blocks)

    valid_indices = [idx for idx, f in enumerate(block_feats) if f is not None]
    block_speakers = [""] * len(blocks)
    if np is not None and len(valid_indices) >= 4:
        feat_matrix = np.stack([block_feats[idx] for idx in valid_indices], axis=0)
        clustered_tags, _sil = d._cluster_acoustic_speakers(feat_matrix)
        for idx, tag in zip(valid_indices, clustered_tags):
            block_speakers[idx] = tag

    curr_turn = 0
    prev_feat: Any = None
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

        if b_dur <= 1.6 and is_backchannel_utterance(b_text, b_dur):
            for r in range(bs, be + 1):
                turn_ids[r] = curr_turn
                is_turn_starts[r] = False
                speaker_tags[r] = prev_speaker
                is_backchannels[r] = True
            continue

        is_new_turn = False
        if b_spk and prev_speaker and b_spk != prev_speaker and b_dur >= 2.0:
            is_new_turn = True
        elif np is not None and b_feat is not None and prev_feat is not None and b_dur >= 2.0:
            cos_sim = float(
                np.dot(b_feat, prev_feat)
                / (np.linalg.norm(b_feat) * np.linalg.norm(prev_feat) + 1e-8)
            )
            f0_ratio = abs(float(b_feat[0]) - float(prev_feat[0])) / max(float(prev_feat[0]), 80.0)
            if (1.0 - cos_sim) > 0.08 or f0_ratio > 0.25:
                is_new_turn = True
        if prev_ended_with_q and not b_has_q:
            is_new_turn = True
        elif not prev_ended_with_q and (
            is_question_clause(norm_rows[bs]["text"]) or is_topic_pivot_opener(norm_rows[bs]["text"])
        ):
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
    """Classify a macro turn into one of the 5 ``TurnRole`` categories."""
    start = turn_rows[0]["start"]
    end = turn_rows[-1]["end"]
    dur = max(0.0, end - start)
    joined = " ".join(r["text"] for r in turn_rows if r["text"]).strip()

    if not joined or all(backchannel_flags):
        return "backchannel_or_noise", False, None
    if dur <= 2.0 and is_backchannel_utterance(joined, dur):
        return "backchannel_or_noise", False, None

    q_positions = [idx for idx, r in enumerate(turn_rows) if is_question_clause(r["text"])]
    has_q = bool(q_positions)

    near_edge = (
        start <= max(240.0, 0.15 * total_sec)
        or end >= max(0.0, total_sec - max(120.0, 0.12 * total_sec))
    )
    if dur <= 95.0 and is_intro_outro_monologue(joined) and (near_edge or not has_q):
        return "intro_outro_monologue", has_q, (row_indices[q_positions[0]] if has_q else None)

    if has_q:
        last_q_pos = q_positions[-1]
        tail_time_after_q = max(0.0, end - turn_rows[last_q_pos]["end"])

        core_q_pos = last_q_pos
        while core_q_pos > 0 and (
            (core_q_pos - 1) in q_positions
            or (
                turn_rows[last_q_pos]["end"] - turn_rows[core_q_pos - 1]["start"] <= 14.0
                and is_question_clause(turn_rows[core_q_pos - 1]["text"])
            )
        ):
            core_q_pos -= 1
        core_q_row_id = row_indices[core_q_pos]

        if dur < 18.0 and tail_time_after_q <= 6.0:
            return "question_turn", True, core_q_row_id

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

    if (
        stream_chat_rate >= 0.08
        or (
            turns_per_min > 8.0
            and (long_pause_per_min >= 1.2 or stream_chat_rate >= 0.03 or median_turn_sec < 6.0)
        )
        or (
            median_turn_sec < 6.0
            and turn_count >= 6
            and (stream_chat_rate >= 0.04 or long_pause_per_min >= 1.5)
        )
    ):
        return "irl_stream", stats

    if bgm_bed_ratio > 0.45 and intro_outro_count >= 1 and question_turn_ratio < 0.15:
        return "documentary_narrative", stats

    if (
        active_speakers >= 3
        or (
            preamble_q_count >= 2
            and (backchannel_per_min >= 0.75 or (preamble_q_count / max(1, q_turns)) >= 0.32)
        )
        or (
            active_speakers >= 2
            and backchannel_per_min >= 1.0
            and (preamble_q_count >= 1 or question_turn_ratio >= 0.12)
        )
    ):
        return "panel_debate", stats

    if (q_turns >= 2 or question_turn_ratio >= 0.12) and (top1_speaker_share <= 0.88 or turn_count >= 4):
        return "interview_qa", stats

    return "monologue_insight", stats


def build_discourse_document(
    srt_entries: Sequence[dict[str, Any]],
    video_path: str | Path | None = None,
) -> DiscourseDocument:
    """Build a complete Layer 1 ``DiscourseDocument`` from SRT entries and optional media."""
    d = _di()
    norm_rows = d.normalize_srt_rows(srt_entries)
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
    valleys, bgm_bed_ratio, pcm = d.build_voice_valley_index(video_path)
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
    pauses = d._inject_pauses(norm_rows, valleys)
    turn_ids, is_turn_starts, speaker_tags, is_backchannels = d._build_turns(norm_rows, pauses, pcm)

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
        role, has_q, q_row = d._classify_turn_role(t_rows, r_indices, t_bc_flags, total_sec)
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
    genre, stats = d.classify_genre(discourse_rows, turns, valleys, total_sec, bgm_bed_ratio)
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
    """Format a slice of ``doc.rows`` into compact LLM transcript lines."""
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
