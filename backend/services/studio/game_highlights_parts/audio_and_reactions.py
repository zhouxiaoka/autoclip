"""Audio VAD/RMS reaction discovery, timestamp parsing, and reaction verification for game highlights."""
from __future__ import annotations

import math
import re
import statistics
import uuid
from pathlib import Path

from backend.services.studio.models import Scene

_SRT_UNSET = object()


def _gh():
    from backend.services.studio import game_highlights as m
    return m


def _as_int(value) -> int | None:
    """Coerce integer-like model values (`4`, `4.0`, `'4'`) while rejecting booleans."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value) if math.isfinite(value) and value.is_integer() else None
    if isinstance(value, str):
        text = value.strip()
        if re.fullmatch(r"-?\d+", text):
            return int(text)
        if re.fullmatch(r"-?\d+\.0+", text):
            return int(float(text))
    return None


def _fallback_nominated_scenes(
    nominated: list[Scene],
    audit: dict[str, dict] | None = None,
    *,
    limit: int = 3,
) -> list[Scene]:
    """Keep top non-overlapping nominated scenes when strict outcome review rejects everything."""
    if not nominated:
        return []
    audit = audit or {}
    # Never salvage scenes explicitly rejected as post-reaction aftermath, duplicates, or unconfirmed rollover goals.
    pool = [
        s for s in nominated
        if (audit.get(s.id) or {}).get("disposition") not in ("aftermath", "duplicate", "unconfirmed_goal")
    ]
    if not pool:
        return []
    chosen: list[Scene] = []
    for scene in pool:
        if any(
            min(scene.end, old.end) - max(scene.start, old.start)
            > 0.45 * min(scene.end - scene.start, old.end - old.start)
            for old in chosen
        ):
            continue
        chosen.append(scene)
        row = audit.get(scene.id)
        if row is not None:
            row["disposition"] = "fallback_selected"
        else:
            audit[scene.id] = dict(
                id=scene.id,
                start=scene.start,
                end=scene.end,
                outcome="play",
                proof=scene.evidence,
                nomination=scene.evidence,
                disposition="fallback_selected",
            )
        if len(chosen) >= limit:
            break
    return chosen


def _voiced_frames(video, start, length):
    gh = _gh()
    from backend.core.optional_deps import safe_import_optional
    webrtcvad = safe_import_optional("webrtcvad", reason="game_highlights_vad")
    if webrtcvad is None:
        return []

    try:
        audio = gh.subprocess.check_output(
            [
                gh.get_ffmpeg_path(),
                "-v",
                "error",
                "-ss",
                str(max(0, start)),
                "-i",
                str(video),
                "-t",
                str(length),
                "-vn",
                "-ac",
                "1",
                "-ar",
                "16000",
                "-f",
                "s16le",
                "-",
            ],
            timeout=max(8, length / 2),
            stderr=gh.subprocess.DEVNULL,
        )
    except (OSError, gh.subprocess.SubprocessError):
        return []
    detector = webrtcvad.Vad(3)
    return [
        detector.is_speech(audio[i : i + 960], 16000)
        for i in range(0, len(audio) - 959, 960)
    ]


def commentary_evidence(video, duration, srt_path=_SRT_UNSET):
    gh = _gh()
    subtitle = Path(video).parent / "input.srt" if srt_path is _SRT_UNSET else srt_path
    captions = gh.local_evidence.inspect_subtitles(video, duration, subtitle)
    if (
        captions["valid_cues"] >= max(3, duration / 60)
        and captions["covered_seconds"] >= 0.35 * duration
    ):
        return {**captions, "commentary": True}
    # Independent windows keep one opening monologue from determining a whole match.
    fractions = []
    for fraction in (0.1, 0.3, 0.5, 0.7, 0.9):
        flags = gh._voiced_frames(video, (duration - 10) * fraction, 10)
        if flags:
            fractions.append(round(sum(flags) / len(flags), 3))
    return {
        **captions,
        "sample_speech_fractions": fractions,
        "commentary": sum(0.40 <= value < 0.99 for value in fractions) >= 3,
    }


def _reaction_onset(video, action, reaction, target):
    gh = _gh()
    # When the presenter recounts an outcome the words can lag gameplay by
    # a whole subtitle cue. Look for a sustained return of speech after focus.
    start = max(0, action - target)
    flags = gh._voiced_frames(video, start, reaction - start + 4)
    choices = []
    for i in range(267, len(flags) - 133, 16):
        before = sum(flags[i - 267 : i]) / 267
        after = sum(flags[i : i + 133]) / 133
        if before < 0.35 and after > 0.60:
            choices.append((after - before, start + i * 0.03))
    return max(choices)[1] if choices else None


def reaction_times(video, duration, target):
    """Audio changes nominate places to inspect. A loud sound is never itself a highlight."""
    gh = _gh()
    if duration < 120:
        return []
    try:
        raw = gh.subprocess.check_output(
            [
                gh.get_ffmpeg_path(),
                "-v",
                "error",
                "-i",
                str(video),
                "-t",
                str(duration),
                "-vn",
                "-ac",
                "1",
                "-ar",
                "2000",
                "-af",
                "aformat=sample_rates=2000:channel_layouts=mono,asetnsamples=n=2000:p=0,astats=metadata=1:reset=1,ametadata=print:key=lavfi.astats.Overall.RMS_level:file=-",
                "-f",
                "null",
                "-",
            ],
            timeout=min(120, max(15, duration / 20)),
            stderr=gh.subprocess.DEVNULL,
        )
        levels = [
            10 ** (min(0, float(line.split(b"=")[1])) / 20)
            for line in raw.splitlines()
            if line.startswith(b"lavfi.astats.Overall.RMS_level=")
        ]
    except (ValueError, OSError, gh.subprocess.SubprocessError):
        return []
    # An absolute floor suppresses jumps out of digital silence.
    scored = [
        (
            sum(levels[i : i + 2])
            / (2 * (0.003 + statistics.median(levels[i - 16 : i]))),
            i,
        )
        for i in range(16, min(len(levels) - 1, int(duration)))
    ]
    chosen = []
    for score, at in sorted(scored, reverse=True):
        if score < 1.8 or len(chosen) == 4:
            break
        if all(abs(at - old) >= target for old in chosen):
            chosen.append(at)
    return chosen


def _parse_sec(value) -> float | None:
    if isinstance(value, (int, float)) and math.isfinite(value):
        return float(value)
    if not isinstance(value, str):
        return None
    raw = value.strip().lower().rstrip('s秒').strip()
    if ':' in raw:
        parts = raw.split(':')
        try:
            nums = [float(p) for p in parts]
        except ValueError:
            return None
        if len(nums) == 2:
            return nums[0] * 60 + nums[1]
        if len(nums) == 3:
            return nums[0] * 3600 + nums[1] * 60 + nums[2]
        return None
    try:
        parsed = float(raw)
        return parsed if math.isfinite(parsed) else None
    except ValueError:
        return None


def verify_reaction(video, at, duration, target):
    gh = _gh()
    # An independent check of the strongest audio change can recover an event
    # even if the first-ranked coarse candidate was elsewhere in the match.
    left = max(0, at - target * 0.65)
    right = min(duration - 0.1, at + target * 0.35)
    if right <= left:
        return None
    times = [left + (right - left) * i / 24 for i in range(25)]
    prompt = (
        "核验这一段游戏实况是否清晰拍到一次关键操作、游戏结果以及随后的可见反应或反馈。"
        "核对连续画面的局面变化、最后一个操作和反馈，声音变化只用于找位置。标题只写画面可见的动作与结果，保留客观的肢体动作。"
        '若只是闲聊、已经静止的结算或同一动作的重复画面，返回 {"events":[]}。'
        '确认动作与结果有关联时只返回一项 {"events":[{"action":操作时间秒,"reaction":反馈时间秒,'
        '"label":"简短标题","evidence":"指出哪个时间画面发生何种变化"}]}。使用提供的原片绝对时间。'
    )
    with gh.tempfile.TemporaryDirectory(prefix="ac-game-reaction-") as tmp:
        answer = gh.intelligence.vision_call_at(
            "refine",
            [{"type": "text", "text": prompt}]
            + gh.intelligence.sample(video, times, Path(tmp)),
        )
    if not isinstance(answer, dict):
        return None
    items = answer.get("events")
    if isinstance(items, dict):
        items = [items]
    elif items is None and isinstance(answer.get("event"), dict):
        items = [answer["event"]]
    if not isinstance(items, list):
        return None
    if not items or not isinstance(items[0], dict):
        return None
    ev = items[0]
    action, reaction = gh._parse_sec(ev.get("action")), gh._parse_sec(ev.get("reaction"))
    if action is None or reaction is None:
        return None
    if not left <= action < reaction <= right + 0.05:
        return None
    if (
        not isinstance(ev.get("label"), str)
        or not isinstance(ev.get("evidence"), str)
        or not ev["evidence"].strip()
    ):
        return None
    spare = max(0, target - (reaction - action))
    return Scene(
        id=uuid.uuid4().hex,
        label=ev["label"][:120],
        evidence=ev["evidence"][:500],
        start=max(left, action - 0.6 * spare),
        end=min(right, reaction + 0.4 * spare),
    )
