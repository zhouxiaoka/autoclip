"""Native-FPS GOP-aligned smart splice engine for AutoMotion cutaways.

Replaces full-clip re-encodes with:
1. Keyframe-aligned stream-copy (`-c:v copy`) for all untouched body segments
   and any trailing brand outro — preserving 100% of original template look
   (including remote/third-party templates) and 100% of original quality.
2. Targeted re-encode ONLY for the short `[kf_prev, kf_next]` bridge span
   (~6-9s) around each cutaway, matching `orig_mp4`'s exact codec, profile,
   level, pix_fmt, native CFR framerate, timescale, SAR, and color metadata.
3. Continuous untouched audio mux from `orig_mp4` (`-map 1:a? -c:a copy`),
   eliminating audio splice clicks and A/V drift.
4. Seamless single-pass fallback (`orig_mp4` + `overlay=enable='between(...)'`)
   when `orig_mp4` is VFR, non-H.264, or smart-concat verification fails.
"""

from __future__ import annotations

import json
import logging
import subprocess
import tempfile
from contextlib import suppress
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import Any, Sequence

from backend.core import project_cancellation

from .studio_bridge import _probe_media_stats, _resolve_ffprobe_bin

logger = logging.getLogger("backend.services.studio.automotion.smart_splice")

_CANCEL_ERRORS = (
    project_cancellation.JobStopped,
    project_cancellation.ProjectDeleted,
    project_cancellation.ServiceRestarted,
)


def _run_media_cmd(
    cmd: list[str],
    *,
    timeout: float,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    """Run an FFmpeg/ffprobe subprocess through `project_cancellation` when bound."""
    kwargs: dict[str, Any] = {
        "stdin": subprocess.DEVNULL,
        "capture_output": True,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "timeout": timeout,
        "check": check,
    }
    if project_cancellation.current():
        return project_cancellation.run(cmd, **kwargs)
    return subprocess.run(cmd, **kwargs)


def _checkpoint_if_bound() -> None:
    pid = project_cancellation.current()
    if pid:
        project_cancellation.checkpoint(pid)

_PROFILE_MAP = {
    "high": "high",
    "main": "main",
    "baseline": "baseline",
    "constrained baseline": "baseline",
    "high 10": "high10",
    "high 4:2:2": "high422",
    "high 4:4:4 predictive": "high444",
}

_VALID_COLOR_VALUES = frozenset(
    {
        "tv",
        "pc",
        "bt709",
        "bt470bg",
        "smpte170m",
        "bt2020nc",
        "bt2020ncl",
        "bt2020c",
        "bt2020cl",
        "iec61966-2-1",
        "smpte2084",
        "arib-std-b67",
        "bt2020",
    }
)


@dataclass(frozen=True)
class SourceStreamInfo:
    codec_name: str
    profile: str
    level: str
    pix_fmt: str
    width: int
    height: int
    fps_num: int
    fps_den: int
    r_frame_rate: Fraction
    avg_frame_rate: Fraction
    timescale: int
    sar: str
    color_range: str
    color_space: str
    color_transfer: str
    color_primaries: str
    duration: float
    has_audio: bool
    is_cfr: bool

    @property
    def fps(self) -> float:
        return self.fps_num / self.fps_den if self.fps_den > 0 else 30.0

    @property
    def fps_str(self) -> str:
        return f"{self.fps_num}/{self.fps_den}"


@dataclass(frozen=True)
class SpliceCutaway:
    start_sec: float
    end_sec: float
    video_path: Path
    overlay_mode: bool = False


@dataclass(frozen=True)
class SpliceSegment:
    kind: str  # "copy" | "bridge"
    start_sec: float
    end_sec: float
    cutaways: tuple[SpliceCutaway, ...] = ()


@dataclass(frozen=True)
class SmartSpliceResult:
    applied: bool
    splice_mode: str  # "smart_concat" | "single_pass_fallback"
    reason: str
    output_path: Path | None = None
    width: int = 0
    height: int = 0
    duration: float = 0.0
    frames: int = 0
    has_audio: bool = False
    detail_reason: str = ""


def _parse_fraction(raw: Any) -> Fraction:
    text = str(raw or "").strip()
    if not text or text in ("0/0", "N/A", "nan"):
        return Fraction(0, 1)
    try:
        if "/" in text:
            num_s, den_s = text.split("/", 1)
            num, den = int(num_s), int(den_s)
            if num <= 0 or den <= 0:
                return Fraction(0, 1)
            return Fraction(num, den)
        val = float(text)
        if val <= 0:
            return Fraction(0, 1)
        return Fraction(val).limit_denominator(1001)
    except (ValueError, ZeroDivisionError):
        return Fraction(0, 1)


def _parse_timescale(raw: Any) -> int:
    text = str(raw or "").strip()
    if "/" in text:
        try:
            num_s, den_s = text.split("/", 1)
            num, den = int(num_s), int(den_s)
            if num == 1 and 100 <= den <= 1_000_000:
                return den
        except ValueError:
            pass
    return 90000


def _normalize_profile(raw: Any) -> str:
    key = str(raw or "").strip().lower()
    return _PROFILE_MAP.get(key, "high")


def _normalize_level(raw: Any) -> str:
    try:
        val = int(raw)
        if 10 <= val <= 62:
            return f"{val // 10}.{val % 10}"
    except (TypeError, ValueError):
        pass
    return ""


def _normalize_sar(raw: Any) -> str:
    text = str(raw or "").strip()
    if ":" in text:
        parts = text.split(":", 1)
        try:
            a, b = int(parts[0]), int(parts[1])
            if a > 0 and b > 0:
                return f"{a}:{b}"
        except ValueError:
            pass
    return "1:1"


def _normalize_color(raw: Any) -> str:
    val = str(raw or "").strip().lower()
    if not val or val in ("unknown", "unspecified", "reserved"):
        return ""
    return val if val in _VALID_COLOR_VALUES else ""


def _canonical_cfr_fraction(rate: Fraction) -> tuple[int, int]:
    """Snap near-standard rates (e.g. 24000/1001, 24, 25, 30, 60) cleanly."""
    if rate <= 0:
        return 30, 1
    fps_f = float(rate)
    for num, den in (
        (24, 1),
        (25, 1),
        (30, 1),
        (50, 1),
        (60, 1),
        (24000, 1001),
        (30000, 1001),
        (60000, 1001),
    ):
        if abs(fps_f - (num / den)) <= 0.01:
            return num, den
    limited = rate.limit_denominator(1001)
    return int(limited.numerator), int(limited.denominator)


def probe_source_stream(
    orig_mp4: Path,
    *,
    ffprobe_bin: str | None = None,
    ffmpeg_bin: str = "ffmpeg",
) -> SourceStreamInfo | None:
    """Probe encoding parameters and CFR/VFR status of `orig_mp4`."""
    if not orig_mp4.is_file() or orig_mp4.stat().st_size == 0:
        return None
    probe = ffprobe_bin or _resolve_ffprobe_bin(ffmpeg_bin)
    if not probe:
        return None
    cmd = [
        probe,
        "-v",
        "error",
        "-show_entries",
        (
            "format=duration:"
            "stream=index,codec_type,codec_name,profile,level,pix_fmt,width,height,"
            "r_frame_rate,avg_frame_rate,time_base,sample_aspect_ratio,"
            "color_range,color_space,color_transfer,color_primaries"
        ),
        "-of",
        "json",
        str(orig_mp4),
    ]
    try:
        proc = subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0 or not proc.stdout.strip():
        return None
    try:
        payload = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return None

    streams = payload.get("streams") or []
    vstream = next((s for s in streams if isinstance(s, dict) and s.get("codec_type") == "video"), None)
    if not isinstance(vstream, dict):
        return None
    has_audio = any(isinstance(s, dict) and s.get("codec_type") == "audio" for s in streams)

    width = int(vstream.get("width") or 0)
    height = int(vstream.get("height") or 0)
    if width <= 0 or height <= 0:
        return None

    fmt = payload.get("format") or {}
    try:
        duration = float(fmt.get("duration") or vstream.get("duration") or 0.0)
    except (TypeError, ValueError):
        duration = 0.0
    if duration <= 0:
        return None

    r_rate = _parse_fraction(vstream.get("r_frame_rate"))
    avg_rate = _parse_fraction(vstream.get("avg_frame_rate"))

    is_cfr = False
    if r_rate > 0 and avg_rate > 0:
        r_f = float(r_rate)
        avg_f = float(avg_rate)
        # Tight 0.1% tolerance: genuine CFR (including 24000/1001, 30000/1001) matches
        # within container rounding (<0.05%), while dropped-frame VFR (e.g. 29.9 vs 30.0 = 0.33%)
        # is excluded from smart_concat and routed to single_pass_fallback.
        if 1.0 <= r_f <= 120.0 and abs(r_f - avg_f) / r_f <= 0.001:
            is_cfr = True

    fps_num, fps_den = _canonical_cfr_fraction(r_rate) if is_cfr else (30, 1)

    return SourceStreamInfo(
        codec_name=str(vstream.get("codec_name") or "").strip().lower(),
        profile=_normalize_profile(vstream.get("profile")),
        level=_normalize_level(vstream.get("level")),
        pix_fmt=str(vstream.get("pix_fmt") or "yuv420p").strip().lower(),
        width=width,
        height=height,
        fps_num=fps_num,
        fps_den=fps_den,
        r_frame_rate=r_rate,
        avg_frame_rate=avg_rate,
        timescale=_parse_timescale(vstream.get("time_base")),
        sar=_normalize_sar(vstream.get("sample_aspect_ratio")),
        color_range=_normalize_color(vstream.get("color_range")),
        color_space=_normalize_color(vstream.get("color_space")),
        color_transfer=_normalize_color(vstream.get("color_transfer")),
        color_primaries=_normalize_color(vstream.get("color_primaries")),
        duration=duration,
        has_audio=has_audio,
        is_cfr=is_cfr,
    )


def probe_keyframes(
    orig_mp4: Path,
    *,
    ffprobe_bin: str | None = None,
    ffmpeg_bin: str = "ffmpeg",
) -> list[float]:
    """Return sorted keyframe timestamps (seconds) in `orig_mp4` using `-skip_frame nokey`."""
    probe = ffprobe_bin or _resolve_ffprobe_bin(ffmpeg_bin)
    if not probe or not orig_mp4.is_file():
        return []
    cmd = [
        probe,
        "-v",
        "error",
        "-select_streams",
        "v:0",
        "-skip_frame",
        "nokey",
        "-show_entries",
        "frame=pts_time,best_effort_timestamp_time",
        "-of",
        "json",
        str(orig_mp4),
    ]
    try:
        proc = subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    if proc.returncode != 0 or not proc.stdout.strip():
        return []
    try:
        payload = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return []

    kfs: list[float] = []
    for frame in payload.get("frames") or []:
        if not isinstance(frame, dict):
            continue
        raw = frame.get("pts_time")
        if raw in (None, "", "N/A"):
            raw = frame.get("best_effort_timestamp_time")
        try:
            ts = float(raw)
        except (TypeError, ValueError):
            continue
        if ts >= 0.0:
            kfs.append(ts)
    kfs.sort()
    deduped: list[float] = []
    for ts in kfs:
        if not deduped or ts - deduped[-1] > 1e-4:
            deduped.append(ts)
    return deduped


def plan_gop_splice_segments(
    keyframes: Sequence[float],
    duration: float,
    cutaways: Sequence[SpliceCutaway],
    *,
    outro_seconds: float = 0.0,
) -> list[SpliceSegment]:
    """Partition `[0, duration]` into untouched `copy` segments and GOP-aligned `bridge` spans.

    Untouched segments strictly start and end on existing keyframe boundaries.
    Any cutaway is clamped to `[0, duration - outro_seconds]`; when `orig_mp4`
    carries a keyframe at `body_end` (standard `append_outro` layout), the
    trailing brand outro is stream-copied bit-identically (otherwise the final
    bridge extends to the next keyframe while preserving outro content).
    """
    if duration <= 0 or not cutaways:
        return []

    body_end = max(0.0, duration - max(0.0, float(outro_seconds or 0.0)))
    if body_end <= 0.05:
        return []

    ordered_cuts = sorted(
        (
            SpliceCutaway(
                start_sec=max(0.0, float(c.start_sec)),
                end_sec=min(body_end, float(c.end_sec)),
                video_path=Path(c.video_path),
                overlay_mode=bool(c.overlay_mode),
            )
            for c in cutaways
        ),
        key=lambda c: (c.start_sec, c.end_sec),
    )
    ordered_cuts = [c for c in ordered_cuts if c.end_sec - c.start_sec >= 0.05]
    if not ordered_cuts:
        return []

    # Reject overlapping cutaways
    for prev, cur in zip(ordered_cuts, ordered_cuts[1:]):
        if cur.start_sec < prev.end_sec - 1e-3:
            return []

    kfs = sorted(ts for ts in keyframes if 0.0 <= ts < duration - 1e-3)
    if not kfs:
        kfs = [0.0]
    first_kf = kfs[0]

    # Map each cutaway to its enclosing keyframe span [kf_prev, kf_next].
    raw_bridges: list[tuple[float, float, list[SpliceCutaway]]] = []
    for cut in ordered_cuts:
        prev_candidates = [kf for kf in kfs if kf <= cut.start_sec + 1e-3]
        kf_prev = prev_candidates[-1] if prev_candidates else 0.0
        next_candidates = [kf for kf in kfs if kf >= cut.end_sec - 1e-3]
        kf_next = next_candidates[0] if next_candidates else duration
        if kf_next <= kf_prev + 0.05:
            kf_next = duration
        raw_bridges.append((kf_prev, kf_next, [cut]))

    # Merge overlapping or touching bridge spans.
    merged: list[tuple[float, float, list[SpliceCutaway]]] = []
    for kf_prev, kf_next, cuts in raw_bridges:
        if merged and kf_prev <= merged[-1][1] + 0.05:
            prev_s, prev_e, prev_cuts = merged[-1]
            merged[-1] = (prev_s, max(prev_e, kf_next), prev_cuts + cuts)
        else:
            merged.append((kf_prev, kf_next, list(cuts)))

    segments: list[SpliceSegment] = []
    cursor = 0.0
    for b_start, b_end, cuts in merged:
        # Never split a phantom `copy` segment before the stream's first keyframe
        # (e.g. `start_time=0.083s` after `-avoid_negative_ts make_zero` on B-frame
        # H.264): copying `[0.0, first_kf]` produces isolated pre-keyframe packets
        # and non-monotonic DTS when concatenated with the opening bridge segment.
        if cursor == 0.0 and b_start <= first_kf + 1e-3:
            b_start = 0.0
        if b_start > cursor + 0.05:
            segments.append(SpliceSegment(kind="copy", start_sec=cursor, end_sec=b_start))
        else:
            b_start = cursor
        segments.append(
            SpliceSegment(
                kind="bridge",
                start_sec=b_start,
                end_sec=min(b_end, duration),
                cutaways=tuple(cuts),
            )
        )
        cursor = min(b_end, duration)
    if duration - cursor > 1e-3:
        segments.append(SpliceSegment(kind="copy", start_sec=cursor, end_sec=duration))
    return segments


def _color_flags(stream: SourceStreamInfo) -> list[str]:
    flags: list[str] = []
    if stream.color_range:
        flags.extend(["-color_range", stream.color_range])
    if stream.color_space:
        flags.extend(["-colorspace", stream.color_space])
    if stream.color_transfer:
        flags.extend(["-color_trc", stream.color_transfer])
    if stream.color_primaries:
        flags.extend(["-color_primaries", stream.color_primaries])
    return flags


def _x264_match_flags(stream: SourceStreamInfo, *, crf: int = 18) -> list[str]:
    flags = [
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        str(crf),
        "-profile:v",
        stream.profile or "high",
        "-pix_fmt",
        stream.pix_fmt or "yuv420p",
        "-r",
        stream.fps_str,
        "-fps_mode",
        "cfr",
        "-video_track_timescale",
        str(stream.timescale),
    ]
    if stream.level:
        flags.extend(["-level", stream.level])
    flags.extend(_color_flags(stream))
    return flags


def composite_window_caption(
    ink_mp4: Path,
    caption_overlay: Path | None,
    dest_mp4: Path,
    *,
    width: int,
    height: int,
    fps_num: int,
    fps_den: int,
    ffmpeg_bin: str = "ffmpeg",
    timeout: float = 90.0,
) -> Path:
    """Composite a window-scoped transparent caption overlay onto a short Ink cutaway MP4."""
    if caption_overlay is None or not caption_overlay.is_file():
        return ink_mp4
    dest_mp4.parent.mkdir(parents=True, exist_ok=True)
    fps_str = f"{fps_num}/{fps_den}"
    cmd = [
        ffmpeg_bin,
        "-y",
        "-v",
        "error",
        "-i",
        str(ink_mp4),
        "-i",
        str(caption_overlay),
        "-filter_complex",
        (
            f"[0:v]scale={width}:{height}:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1[bg];"
            f"[1:v]scale={width}:{height},format=rgba[fg];"
            f"[bg][fg]overlay=0:0:eof_action=repeat:shortest=1,format=yuv420p[v]"
        ),
        "-map",
        "[v]",
        "-an",
        "-r",
        fps_str,
        "-fps_mode",
        "cfr",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "15",
        "-pix_fmt",
        "yuv420p",
        str(dest_mp4),
    ]
    _run_media_cmd(cmd, timeout=timeout, check=True)
    return dest_mp4


def _extract_copy_segment(
    orig_mp4: Path,
    seg: SpliceSegment,
    dest_mp4: Path,
    *,
    stream: SourceStreamInfo,
    total_duration: float,
    ffmpeg_bin: str,
    first_keyframe: float = 0.0,
    timeout: float = 60.0,
) -> None:
    """Extract an untouched GOP-aligned video-only segment via `-c:v copy`.

    Uses exact frame count (`-frames:v`) rather than `-t` on non-tail segments:
    on H.264 streams with B-frame reordering (`bf=2/3`), `-t` with `-c:v copy`
    cuts in decode-timestamp (DTS) order and copies 2-3 frames past the next
    keyframe boundary, causing `smart_concat` `frame_count_mismatch`.
    """
    cmd = [ffmpeg_bin, "-y", "-v", "error"]
    if seg.start_sec > 0.002:
        # AVSEEK_FLAG_BACKWARD seeks to the latest keyframe <= ss; +0.001s
        # avoids float-truncation jumping back to the prior keyframe while
        # staying well below 1 frame duration even at 60fps (16.7ms).
        cmd.extend(["-ss", f"{seg.start_sec + 0.001:.6f}"])
    cmd.extend(["-i", str(orig_mp4), "-map", "0:v:0", "-c:v", "copy", "-an"])
    if seg.end_sec < total_duration - 0.05:
        effective_start = first_keyframe if (seg.start_sec <= 0.002 and first_keyframe > 0.0) else seg.start_sec
        seg_frames = max(1, int(round(max(0.0, seg.end_sec - effective_start) * stream.fps)))
        cmd.extend(["-frames:v", str(seg_frames)])
    cmd.extend(["-avoid_negative_ts", "make_zero", str(dest_mp4)])
    _run_media_cmd(cmd, timeout=timeout, check=True)


def _encode_bridge_segment(
    orig_mp4: Path,
    seg: SpliceSegment,
    dest_mp4: Path,
    *,
    stream: SourceStreamInfo,
    ffmpeg_bin: str,
    timeout: float = 120.0,
) -> None:
    """Encode ONLY the `[kf_prev, kf_next]` bridge segment with exact stream-matched params."""
    # Always pass -copyts so trim=start:end uses exact original PTS even when
    # seg.start_sec == 0.0 on a stream with non-zero start_time (e.g. 0.083s).
    seek_base = max(0.0, seg.start_sec - 1.0)
    cmd = [ffmpeg_bin, "-y", "-v", "error"]
    if seek_base > 0.0:
        cmd.extend(["-ss", f"{seek_base:.6f}"])
    cmd.extend(["-copyts", "-i", str(orig_mp4)])
    for cut in seg.cutaways:
        cmd.extend(["-i", str(cut.video_path)])

    sar_expr = stream.sar.replace(":", "/")
    parts: list[str] = []

    if seg.cutaways and all(c.overlay_mode for c in seg.cutaways):
        # Mode 2 transparent in-frame overlay: keep the live speaker bridge 100% continuous
        # and composite RGBA overlays at exact segment-relative timestamps.
        # NEVER use `shortest=1` here: truncating the bridge breaks frame count & A/V sync.
        parts.append(
            f"[0:v]trim=start={seg.start_sec:.6f}:end={seg.end_sec:.6f},"
            f"setpts=PTS-STARTPTS,fps={stream.fps_str},"
            f"scale={stream.width}:{stream.height},setsar={sar_expr}[base]"
        )
        prev_label = "[base]"
        for cut_idx, cut in enumerate(seg.cutaways, start=1):
            offset = max(0.0, cut.start_sec - seg.start_sec)
            end_offset = max(offset + 0.05, cut.end_sec - seg.start_sec)
            ov_lbl = f"ov{cut_idx}"
            out_lbl = f"v{cut_idx}"
            parts.append(
                f"[{cut_idx}:v]scale={stream.width}:{stream.height},format=rgba,"
                f"setpts=PTS-STARTPTS+{offset:.6f}/TB[{ov_lbl}]"
            )
            parts.append(
                f"{prev_label}[{ov_lbl}]overlay=0:0:eof_action=pass:"
                f"enable='between(t,{offset:.6f},{end_offset:.6f})'[{out_lbl}]"
            )
            prev_label = f"[{out_lbl}]"
        parts.append(f"{prev_label}format={stream.pix_fmt}[vout]")
        filter_graph = ";".join(parts)
        out_label = "[vout]"
    else:
        concat_inputs: list[str] = []
        cursor = seg.start_sec
        label_idx = 0

        for cut_idx, cut in enumerate(seg.cutaways, start=1):
            if cut.start_sec > cursor + 1e-3:
                lbl = f"s{label_idx}"
                label_idx += 1
                parts.append(
                    f"[0:v]trim=start={cursor:.6f}:end={cut.start_sec:.6f},"
                    f"setpts=PTS-STARTPTS,fps={stream.fps_str},"
                    f"scale={stream.width}:{stream.height},setsar={sar_expr},"
                    f"format={stream.pix_fmt}[{lbl}]"
                )
                concat_inputs.append(f"[{lbl}]")

            cut_dur = max(0.05, cut.end_sec - cut.start_sec)
            clbl = f"s{label_idx}"
            label_idx += 1
            parts.append(
                f"[{cut_idx}:v]fps={stream.fps_str},"
                f"scale={stream.width}:{stream.height}:force_original_aspect_ratio=decrease,"
                f"pad={stream.width}:{stream.height}:(ow-iw)/2:(oh-ih)/2,setsar={sar_expr},"
                f"trim=start=0:duration={cut_dur:.6f},setpts=PTS-STARTPTS,"
                f"format={stream.pix_fmt}[{clbl}]"
            )
            concat_inputs.append(f"[{clbl}]")
            cursor = cut.end_sec

        if seg.end_sec > cursor + 1e-3:
            lbl = f"s{label_idx}"
            label_idx += 1
            parts.append(
                f"[0:v]trim=start={cursor:.6f}:end={seg.end_sec:.6f},"
                f"setpts=PTS-STARTPTS,fps={stream.fps_str},"
                f"scale={stream.width}:{stream.height},setsar={sar_expr},"
                f"format={stream.pix_fmt}[{lbl}]"
            )
            concat_inputs.append(f"[{lbl}]")

        if len(concat_inputs) == 1:
            filter_graph = ";".join(parts)
            out_label = concat_inputs[0]
        else:
            parts.append(f"{''.join(concat_inputs)}concat=n={len(concat_inputs)}:v=1:a=0[vout]")
            filter_graph = ";".join(parts)
            out_label = "[vout]"

    expected_frames = max(1, int(round((seg.end_sec - seg.start_sec) * stream.fps)))
    cmd.extend(
        [
            "-filter_complex",
            filter_graph,
            "-map",
            out_label,
            "-an",
            "-frames:v",
            str(expected_frames),
            *_x264_match_flags(stream),
            str(dest_mp4),
        ]
    )
    _run_media_cmd(cmd, timeout=timeout, check=True)


def _run_single_pass_fallback(
    orig_mp4: Path,
    cutaways: Sequence[SpliceCutaway],
    output_path: Path,
    *,
    stream: SourceStreamInfo,
    outro_seconds: float,
    ffmpeg_bin: str,
    ffprobe_bin: str | None,
    timeout: float = 300.0,
) -> SmartSpliceResult:
    """Single-pass fallback over `orig_mp4` using `overlay=enable='between(...)'`."""
    body_end = max(0.0, stream.duration - max(0.0, float(outro_seconds or 0.0)))
    ordered = sorted(
        (
            SpliceCutaway(
                start_sec=max(0.0, float(c.start_sec)),
                end_sec=min(body_end, float(c.end_sec)),
                video_path=Path(c.video_path),
                overlay_mode=bool(c.overlay_mode),
            )
            for c in cutaways
        ),
        key=lambda c: (c.start_sec, c.end_sec),
    )
    ordered = [c for c in ordered if c.end_sec - c.start_sec >= 0.05]
    if not ordered:
        return SmartSpliceResult(
            applied=False,
            splice_mode="single_pass_fallback",
            reason="no_valid_cutaways",
        )

    partial = output_path.with_name(output_path.name + ".partial.mp4")
    partial.unlink(missing_ok=True)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    cmd = [ffmpeg_bin, "-y", "-v", "error", "-i", str(orig_mp4)]
    for cut in ordered:
        cmd.extend(["-i", str(cut.video_path)])

    sar_expr = stream.sar.replace(":", "/")
    r_f = float(stream.r_frame_rate) if stream.r_frame_rate > 0 else 0.0
    if 1.0 <= r_f <= 120.0:
        tf_num, tf_den = _canonical_cfr_fraction(stream.r_frame_rate)
        target_fps = f"{tf_num}/{tf_den}"
    else:
        target_fps = stream.fps_str
    parts: list[str] = [
        f"[0:v]fps={target_fps},setpts=PTS-STARTPTS,setsar={sar_expr}[vbase]"
    ]
    prev_label = "[vbase]"
    for idx, cut in enumerate(ordered, start=1):
        clbl = f"c{idx}"
        olbl = f"v{idx}"
        if cut.overlay_mode:
            parts.append(
                f"[{idx}:v]scale={stream.width}:{stream.height},format=rgba,"
                f"setpts=PTS-STARTPTS+{cut.start_sec:.6f}/TB[{clbl}]"
            )
        else:
            parts.append(
                f"[{idx}:v]scale={stream.width}:{stream.height}:force_original_aspect_ratio=decrease,"
                f"pad={stream.width}:{stream.height}:(ow-iw)/2:(oh-ih)/2,setsar={sar_expr},"
                f"setpts=PTS-STARTPTS+{cut.start_sec:.6f}/TB[{clbl}]"
            )
        parts.append(
            f"{prev_label}[{clbl}]overlay=0:0:eof_action=pass:"
            f"enable='between(t,{cut.start_sec:.6f},{cut.end_sec:.6f})'[{olbl}]"
        )
        prev_label = f"[{olbl}]"

    parts.append(f"{prev_label}format=yuv420p[vout]")
    cmd.extend(
        [
            "-filter_complex",
            ";".join(parts),
            "-map",
            "[vout]",
        ]
    )
    if stream.has_audio:
        # Reset both video & audio PTS to 0.0s so fallback output guarantees v_start == a_start (av_diff=0.0ms)
        # and avoids inheriting negative B-frame start_time offsets or duplicate DTS warnings.
        cmd.extend(["-map", "0:a?", "-af", "asetpts=PTS-STARTPTS", "-c:a", "aac", "-b:a", "160k"])
    else:
        cmd.append("-an")
    cmd.extend(
        [
            "-r",
            target_fps,
            "-fps_mode",
            "cfr",
            "-c:v",
            "libx264",
            "-bf",
            "0",
            "-preset",
            "veryfast",
            "-crf",
            "18",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            str(partial),
        ]
    )

    try:
        _checkpoint_if_bound()
        _run_media_cmd(cmd, timeout=timeout, check=True)
        verified = _verify_spliced_output(
            partial,
            expected_stream=stream,
            ffprobe_bin=ffprobe_bin,
            ffmpeg_bin=ffmpeg_bin,
            check_cfr_fps=False,
        )
        if not verified[0]:
            return SmartSpliceResult(
                applied=False,
                splice_mode="single_pass_fallback",
                reason="output_verification_failed",
                detail_reason=verified[1],
            )
        meta = verified[2]
        partial.replace(output_path)
        return SmartSpliceResult(
            applied=True,
            splice_mode="single_pass_fallback",
            reason="ok",
            output_path=output_path,
            width=int(meta["width"]),
            height=int(meta["height"]),
            duration=float(meta["duration"]),
            frames=int(meta["frames"]),
            has_audio=bool(meta["has_audio"]),
        )
    except _CANCEL_ERRORS:
        raise
    except (OSError, subprocess.SubprocessError) as exc:
        logger.warning("Smart splice single_pass_fallback failed: %s", type(exc).__name__)
        return SmartSpliceResult(
            applied=False,
            splice_mode="single_pass_fallback",
            reason="single_pass_encode_failed",
            detail_reason=type(exc).__name__,
        )
    finally:
        with suppress(OSError):
            partial.unlink(missing_ok=True)


def _verify_spliced_output(
    candidate: Path,
    *,
    expected_stream: SourceStreamInfo,
    ffprobe_bin: str | None,
    ffmpeg_bin: str,
    check_cfr_fps: bool = True,
    expected_frames: int | None = None,
) -> tuple[bool, str, dict[str, Any]]:
    if not candidate.is_file() or candidate.stat().st_size == 0:
        return False, "missing_output", {}
    stats = _probe_media_stats(candidate, ffprobe_bin=ffprobe_bin)
    if stats is None:
        return False, "probe_failed", {}
    out_stream = probe_source_stream(candidate, ffprobe_bin=ffprobe_bin, ffmpeg_bin=ffmpeg_bin)
    if out_stream is None:
        return False, "probe_failed", {}
    if expected_stream.has_audio and not stats.get("has_audio"):
        return False, "audio_missing", {}
    if abs(out_stream.duration - expected_stream.duration) > 0.25:
        return False, f"duration_mismatch:{out_stream.duration:.2f}!={expected_stream.duration:.2f}", {}
    out_frames = int(stats.get("nb_read_frames") or 0)
    if expected_frames is not None and expected_frames > 0 and out_frames > 0:
        if abs(out_frames - expected_frames) > 2:
            return False, f"frame_count_mismatch:{out_frames}!={expected_frames}", {}
    if check_cfr_fps and expected_stream.is_cfr and out_stream.r_frame_rate > 0:
        rel_diff = abs(float(out_stream.r_frame_rate) - expected_stream.fps) / expected_stream.fps
        if rel_diff > 0.03:
            return False, "fps_mismatch", {}
    # Strict packet-level demux/timestamp monotonicity check: catches non-monotonic DTS
    # (e.g. `non monotonically increasing dts to muxer`) that container-level ffprobe misses.
    demux_cmd = [
        ffmpeg_bin,
        "-v",
        "error",
        "-i",
        str(candidate),
        "-fps_mode",
        "passthrough",
        "-enc_time_base:v",
        "demux",
        "-f",
        "null",
        "-",
    ]
    try:
        _checkpoint_if_bound()
        demux_proc = _run_media_cmd(demux_cmd, timeout=60.0, check=False)
    except _CANCEL_ERRORS:
        raise
    except (OSError, subprocess.SubprocessError) as exc:
        return False, f"demux_verify_error:{type(exc).__name__}", {}
    demux_err = (demux_proc.stderr or "").strip()
    if demux_proc.returncode != 0 or demux_err:
        first_line = demux_err.splitlines()[0][:160] if demux_err else f"rc={demux_proc.returncode}"
        return False, f"demux_verify_failed:{first_line}", {}
    return (
        True,
        "",
        {
            "width": out_stream.width,
            "height": out_stream.height,
            "duration": out_stream.duration,
            "frames": out_frames,
            "has_audio": bool(stats.get("has_audio")),
        },
    )


def smart_splice_cutaways(
    orig_mp4: Path,
    cutaways: Sequence[SpliceCutaway],
    output_path: Path,
    *,
    outro_seconds: float = 0.0,
    ffmpeg_bin: str = "ffmpeg",
    ffprobe_bin: str | None = None,
    stream_info: SourceStreamInfo | None = None,
) -> SmartSpliceResult:
    """Splice cutaways onto `orig_mp4` via GOP-aligned `smart_concat`, with `single_pass_fallback`.

    Never mutates `orig_mp4`.
    """
    probe = ffprobe_bin or _resolve_ffprobe_bin(ffmpeg_bin)
    stream = stream_info or probe_source_stream(orig_mp4, ffprobe_bin=probe, ffmpeg_bin=ffmpeg_bin)
    if stream is None:
        return SmartSpliceResult(
            applied=False,
            splice_mode="single_pass_fallback",
            reason="source_probe_failed",
        )

    can_smart_concat = (
        stream.codec_name == "h264"
        and stream.is_cfr
        and stream.pix_fmt in ("yuv420p", "yuvj420p")
    )
    if not can_smart_concat:
        logger.info(
            "Smart splice falling back to single_pass_fallback (codec=%s is_cfr=%s pix_fmt=%s)",
            stream.codec_name,
            stream.is_cfr,
            stream.pix_fmt,
        )
        return _run_single_pass_fallback(
            orig_mp4,
            cutaways,
            output_path,
            stream=stream,
            outro_seconds=outro_seconds,
            ffmpeg_bin=ffmpeg_bin,
            ffprobe_bin=probe,
        )

    keyframes = probe_keyframes(orig_mp4, ffprobe_bin=probe, ffmpeg_bin=ffmpeg_bin)
    valid_kfs = sorted(ts for ts in keyframes if 0.0 <= ts < stream.duration - 1e-3)
    first_keyframe = valid_kfs[0] if valid_kfs else 0.0
    segments = plan_gop_splice_segments(
        keyframes,
        stream.duration,
        cutaways,
        outro_seconds=outro_seconds,
    )
    has_copy_seg = any(seg.kind == "copy" for seg in segments)
    if not segments or not has_copy_seg:
        return _run_single_pass_fallback(
            orig_mp4,
            cutaways,
            output_path,
            stream=stream,
            outro_seconds=outro_seconds,
            ffmpeg_bin=ffmpeg_bin,
            ffprobe_bin=probe,
        )

    partial = output_path.with_name(output_path.name + ".partial.mp4")
    partial.unlink(missing_ok=True)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    try:
        with tempfile.TemporaryDirectory(prefix="ac-smart-splice-") as tmp_dir:
            work = Path(tmp_dir)
            seg_files: list[Path] = []
            for idx, seg in enumerate(segments):
                _checkpoint_if_bound()
                seg_path = work / f"seg_{idx:03d}_{seg.kind}.mp4"
                if seg.kind == "copy":
                    _extract_copy_segment(
                        orig_mp4,
                        seg,
                        seg_path,
                        stream=stream,
                        total_duration=stream.duration,
                        ffmpeg_bin=ffmpeg_bin,
                        first_keyframe=first_keyframe,
                    )
                else:
                    _encode_bridge_segment(
                        orig_mp4,
                        seg,
                        seg_path,
                        stream=stream,
                        ffmpeg_bin=ffmpeg_bin,
                    )
                if not seg_path.is_file() or seg_path.stat().st_size == 0:
                    raise RuntimeError(f"empty_segment_{idx}")
                seg_files.append(seg_path)

            concat_list = work / "concat.txt"
            lines = [f"file '{p.resolve().as_posix()}'" for p in seg_files]
            concat_list.write_text("\n".join(lines) + "\n", encoding="utf-8")

            mux_cmd = [
                ffmpeg_bin,
                "-y",
                "-v",
                "error",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(concat_list),
                "-i",
                str(orig_mp4),
                "-map",
                "0:v:0",
                "-c:v",
                "copy",
            ]
            if stream.has_audio:
                mux_cmd.extend(["-map", "1:a?", "-c:a", "copy"])
            else:
                mux_cmd.append("-an")
            mux_cmd.extend(["-movflags", "+faststart", str(partial)])
            _checkpoint_if_bound()
            _run_media_cmd(mux_cmd, timeout=120.0, check=True)

        orig_stats = _probe_media_stats(orig_mp4, ffprobe_bin=probe)
        expected_frames = int(orig_stats["nb_read_frames"]) if orig_stats and orig_stats.get("nb_read_frames") else None
        ok, detail, meta = _verify_spliced_output(
            partial,
            expected_stream=stream,
            ffprobe_bin=probe,
            ffmpeg_bin=ffmpeg_bin,
            check_cfr_fps=True,
            expected_frames=expected_frames,
        )
        if ok:
            partial.replace(output_path)
            return SmartSpliceResult(
                applied=True,
                splice_mode="smart_concat",
                reason="ok",
                output_path=output_path,
                width=int(meta["width"]),
                height=int(meta["height"]),
                duration=float(meta["duration"]),
                frames=int(meta["frames"]),
                has_audio=bool(meta["has_audio"]),
            )
        logger.warning("Smart concat verification failed (%s); falling back to single_pass_fallback", detail)
    except _CANCEL_ERRORS:
        raise
    except Exception as exc:  # noqa: BLE001 - fall back seamlessly to single_pass_fallback
        logger.warning("Smart concat failed (%s); falling back to single_pass_fallback", type(exc).__name__)
    finally:
        with suppress(OSError):
            partial.unlink(missing_ok=True)

    _checkpoint_if_bound()
    return _run_single_pass_fallback(
        orig_mp4,
        cutaways,
        output_path,
        stream=stream,
        outro_seconds=outro_seconds,
        ffmpeg_bin=ffmpeg_bin,
        ffprobe_bin=probe,
    )
