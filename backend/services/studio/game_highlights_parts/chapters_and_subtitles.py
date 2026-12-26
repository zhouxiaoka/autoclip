"""HUD objective/counter OCR, chapter replay analysis, and commentary subtitle drafts for game highlights."""
from __future__ import annotations

import base64
import io
import json
import math
import re
import uuid
from pathlib import Path

from backend.core.failure_attribution import ModelResponseInvalid
from backend.core.failure_codes import UserFacingError
from backend.services.studio.models import Draft, Scene


def _gh():
    from backend.services.studio import game_highlights as m
    return m


def _read_game_objectives(video, duration):
    gh = _gh()
    prompt = (
        "找出游戏画面内明确列出的本场玩法数值目标清单，以及衡量它的实时游戏读数。"
        "严格忽略直播间挂件（如订阅目标 Sub Goal、粉丝目标、打赏条、观众人数、直播计时器或聊天栏）。"
        "先逐字转录游戏挑战目标列表的每一行，再为每行匹配实时游戏读数。多项目标中转换/回绕目标必须单列，其次才是累计数值。"
        "同栏的不同目标也要分别记录，优先可直接核验的阶段转换；画面没有明确游戏目标清单时返回空数组。"
        "goal照抄目标文字，target为整数。mode为reach或rollover（到指定数值后回绕）。"
        "box圈出实时读数及其字段名，不是目标列表；坐标为整张图的[左,上,右,下]，0至1000。"
        '转录只填入JSON字段，对象外不写说明。返回 {"visible_goal_lines":["逐行原文"],"goals":[{"goal":"原文","target":整数,"mode":"reach或rollover","box":[整数,整数,整数,整数]}]}。'
    )
    with gh.tempfile.TemporaryDirectory(prefix="ac-game-objectives-") as tmp:
        frames = gh.intelligence.sample(video, [duration * f for f in (.05, .18, .45)], Path(tmp), width=960)
        # Small stream overlays may be unreadable at the model's whole-frame
        # resolution. Supply four enlarged excerpts as well as the full image.
        from PIL import Image
        with Image.open(Path(tmp) / "0.jpg") as overview:
            width, height = overview.size
            for y in (0, height // 2):
                for x in (0, width // 2):
                    tile = overview.crop((x, y, x + width // 2, y + height // 2))
                    buf = io.BytesIO()
                    tile.resize((width, height)).save(buf, format="JPEG")
                    frames.extend([{"type": "text", "text": f"局部放大，仅供读字：左{x*1000//width}，上{y*1000//height}。框坐标仍按整图。"},
                                   {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," +
                                    base64.b64encode(buf.getvalue()).decode("ascii")}}])
        reply = gh._optional_observation("game_objectives", [{"type": "text", "text": prompt}, *frames])
    goals = []
    rows = reply.get("goals") if isinstance(reply, dict) else None
    if not isinstance(rows, list):
        return []
    for row in rows:
        if not isinstance(row, dict):
            continue
        box = row.get("box")
        if (gh._counter_box(box) and
                row.get("mode") in ("reach", "rollover") and type(row.get("target")) is int
                and row["target"] > 0 and isinstance(row.get("goal"), str) and row["goal"].strip()):
            goals.append({k: row[k] for k in ("goal", "target", "mode", "box")})
    goals.sort(key=lambda goal: goal["mode"] != "rollover")
    unique = {}
    for goal in goals:
        unique.setdefault((goal["mode"], goal["target"], tuple(goal["box"])), goal)
    return list(unique.values())[:2]


def _optional_observation(phase, parts):
    gh = _gh()
    try:
        return gh.intelligence.vision_call_at(phase, parts)
    except gh.intelligence.VisionRequestError as error:
        if error.code != "invalid_response":
            raise
        # Invalid auxiliary OCR is not evidence. The ordinary visual nomination
        # and independent in-clip review can still complete.
        return {}


def _read_counter_grid(folder, count, goal):
    gh = _gh()
    from PIL import Image, ImageDraw, ImageOps

    # The grid preserves actual source pixels. Each numbered tile represents
    # exactly one frame, irrespective of whether the scout nominated an event.
    grid = Image.new("RGB", (6 * 146, math.ceil(count / 6) * 78), "#262626")
    draw = ImageDraw.Draw(grid)
    for i in range(count):
        x, y = (i % 6) * 146, (i // 6) * 78
        frame_path = folder / f"{i}.jpg"
        if frame_path.exists():
            with Image.open(frame_path) as frame:
                x0, y0, x1, y1 = goal["box"]
                # Tolerate small localization errors without losing adjacent labels.
                crop = frame.crop((max(0, x0 - 18) * frame.width // 1000, max(0, y0 - 24) * frame.height // 1000,
                                   math.ceil(min(1000, x1 + 18) * frame.width / 1000),
                                   math.ceil(min(1000, y1 + 24) * frame.height / 1000)))
                tile = ImageOps.contain(crop, (144, 60), Image.Resampling.NEAREST)
                grid.paste(tile, (x, y + 16))
        draw.text((x + 2, y), str(i + 1), fill="white")
    buf = io.BytesIO()
    grid.save(buf, format="PNG")
    content = [
        {"type": "text", "text": "逐格抄录该目标对应的实时游戏计数，不作高光判断。目标为"
         + json.dumps(goal["goal"], ensure_ascii=False) +
         f"。按编号1–{count}依次返回{count}个读数；纯十进制转为整数（00为0），其余填null。"
         '返回JSON对象，每行作为一个字符串，例如 {"rows":["3 3 4 4 _ 5","6 6 7 7 7 8"]}。'
         '空格分隔，无法辨认用_占位。每行6格，末行按实际格数，重复值也要抄录。'},
        {"type": "image_url", "image_url": {"url": "data:image/png;base64," +
         base64.b64encode(buf.getvalue()).decode("ascii")}},
    ]
    response = gh._optional_observation("game_counter", content)
    rows = response.get("rows") if isinstance(response, dict) else None
    values = []
    if isinstance(rows, list) and len(rows) == math.ceil(count / 6):
        for index, row in enumerate(rows):
            size = min(6, count - index * 6)
            if isinstance(row, str):
                row = [int(v) if re.fullmatch(r"[0-9]{1,15}", v) else None for v in row.split()]
            values.extend(row if isinstance(row, list) and len(row) == size else [None] * size)
    return {**goal, "values": values}


def _reconcile_counter_tracks(tracks):
    # Two objectives can point to exactly the same readout. Only use readings
    # from the same sampled frame and region; conflicting digits stay unknown.
    for i, track in enumerate(tracks):
        for other in tracks[i + 1:]:
            if track.get("box") and track["box"] == other.get("box"):
                values = []
                for left, right in zip(track["values"], other["values"]):
                    observed = {v for v in (left, right) if type(v) is int and v >= 0}
                    values.append(observed.pop() if len(observed) == 1 else None)
                track["values"] = other["values"] = values


def _visible_goal_changes(tracks, frame_count):
    """Locate a visible numeric objective independently of editorial nominations."""
    if not isinstance(tracks, list):
        return []
    changes = []
    for track in tracks[:2]:
        if not isinstance(track, dict):
            continue
        label, mode, target = (track.get(k) for k in ("goal", "mode", "target"))
        values = track.get("values")
        if not (isinstance(label, str) and label.strip() and mode in ("reach", "rollover")
                and type(target) is int and target > 0 and isinstance(values, list)
                and len(values) == frame_count):
            continue
        for index, (old, new) in enumerate(zip(values, values[1:]), 1):
            if not all(type(v) is int and v >= 0 for v in (old, new)):
                continue
            crossed = old < target <= new if mode == "reach" else (
                old == target and new < old or old == target - 1 and new == 0 and new < old
            )
            if crossed:
                changes.append({"before": index, "after": index + 1, "objective": label,
                                "evidence": f"画面目标 {label[:100]}；状态读数 {old} → {new}，请核对转换。"})
                break
    return changes


def _rollover_pair(readings, target):
    """Return evidence times only for two adjacent, legible target-to-zero readings."""
    for (before, old), (after, new) in zip(readings, readings[1:]):
        if type(old) is int and type(new) is int and old == target and new == 0:
            return [before, after]
    return None


def _confirm_rollover(video, scene, audit, goals, samples, nominated_goal):
    gh = _gh()
    if audit["outcome"] != "milestone":
        return True
    for goal in goals:
        label = goal["goal"]
        # The review can identify a different outcome than the nomination.
        # Bind its numeric headline even if the objective is in the proof only.
        named = any(label.casefold() in str(audit.get(field, "")).casefold()
                    for field in ("nomination", "proof"))
        reset_title = re.search(r"回[绕繞卷]|归零|歸零|roll[ -]?over|rolls? over|resets?", scene.label, re.I)
        number = re.search(rf"(?<![0-9A-Za-z]){goal['target']}(?![0-9A-Za-z])", scene.label)
        if label not in (audit.get("objective"), nominated_goal) and not (number and (named or reset_title)):
            continue
        target = goal["target"]
        readings = [(t, v) for t, v in samples.get(label, []) if scene.start <= t < scene.end]
        pair = gh._rollover_pair(readings, target)
        if not pair:
            # Coarse scouting may skip a short-lived state. Read the same HUD
            # independently at higher density before rejecting the nomination.
            times = [scene.start + (scene.end - scene.start) * (i + .5) / 16 for i in range(16)]
            with gh.tempfile.TemporaryDirectory(prefix="ac-game-rollover-") as folder:
                gh.intelligence.sample(video, times, Path(folder))
                track = gh._read_counter_grid(Path(folder), len(times), goal)
            pair = gh._rollover_pair(list(zip(times, track["values"])), target)
        audit.update(objective=label, rollover_times=pair)
        if pair is None:
            audit["disposition"] = "unconfirmed_goal"
            return False
        return True
    # A failed or incomplete goal locator may leave a named reset without a HUD
    # region. A sighting of its target cannot independently establish success.
    nomination = audit["nomination"]
    for target in re.findall(r"(?<![0-9A-Za-z])(\d+)\s*(?:rollover\b|回[绕繞])", nomination, re.I):
        if re.search(rf"(?<![0-9A-Za-z]){target}(?![0-9A-Za-z])", scene.label):
            audit["disposition"] = "unconfirmed_goal"
            return False
    return True


def analyze_game_chapters(video, prefs, duration, instruction, on_stage, *, window_start=0.0):
    gh = _gh()
    # A single whole-replay scan lets the loud ending compete with every quiet
    # objective before any candidate gets its own review frames.
    win_start = max(0.0, float(window_start or 0.0))
    win_end = win_start + duration
    count = min(6, math.ceil(duration / 420))
    peaks = [p for p in gh.reaction_times(video, win_end, prefs.duration) if win_start <= p <= win_end]
    pair = gh.verify_reaction(video, peaks[0], win_end, prefs.duration) if peaks else None
    if peaks and not pair:
        # A dense nomination may return no pair (or unusable timestamps).
        # The audio landmark still deserves one independent visual review.
        start = max(win_start, min(peaks[0] - .65 * prefs.duration, win_end - prefs.duration))
        pair = Scene(id="audio-landmark", start=start, end=min(win_end, start + prefs.duration))
    scenes = [pair] if pair else []
    audit = {}
    anchors = {pair.id: (peaks[0] - 3, peaks[0] + 3)} if pair else {}
    chapter_ranges = []
    goals = gh._read_game_objectives(video, win_end)
    goal_labels = [g["goal"] for g in goals]
    rollover_goals = [g for g in goals if g["mode"] == "rollover"]
    samples_by_scene = {}
    nominated_goals = {}
    prompt = (
        "这是游戏长回放的一段。先读画面里的本场目标，再对照前后游戏状态，独立寻找本段最值得保留的至多两个事件。"
        "优先显式目标在本段达成、第一次触达上限、重大阶段切换、决胜、独特操作带来清晰结果。"
        "即使主播没有反应也要检查目标列表和状态栏是否对应；目标文字常驻本身不能证明完成。"
        "分数或进度从较低值达到目标才算，本段从开头就维持上限不算。一般涨分升级、普通跑图刷怪、"
        "常规操作、静止画面上离席或捂脸、上局结算接下一局均不单列。无独立事件返回空数组。"
        "提名若以回绕目标为看点，objective照录目标原文，并确认目标值之后回到初值；"
        "只因再度显示该数值不能提名。其他独立事件objective填null。"
        "before和after是同一事件变化前和变化后的帧序号（从1起），尽量选紧贴变化的两帧。"
        "只返回含events数组的JSON对象，数组项格式为"
        "{\"before\":4,\"after\":5,\"objective\":null,\"evidence\":\"目标及前后可见证据\"}。"
    )
    if instruction:
        prompt += "\n用户制作要求（仅在画面支持时遵循）：" + instruction
    for chapter in range(count):
        if on_stage:
            on_stage(f"扫描游戏回放 {chapter + 1}/{count}")
        left = win_start + duration * chapter / count
        right = win_start + duration * (chapter + 1) / count
        # A lead-in lets the next chapter see what changed across the boundary.
        start = max(win_start, left - min(30, prefs.duration))
        stop = min(right, win_end - .1)
        times = [start + (stop - start) * i / 47 for i in range(48)]
        chapter_ranges.append([left, right])
        with gh.tempfile.TemporaryDirectory(prefix="ac-game-chapter-") as tmp:
            reminder = (" 之前看到的目标文字（仅在当前画面仍能核实时抄录）：" +
                        json.dumps(goal_labels, ensure_ascii=False)) if goal_labels else ""
            parts = [{"type": "text", "text": prompt + reminder}]
            frames = gh.intelligence.sample(video, times, Path(tmp))
            index = 0
            for part in frames:
                if part.get("type") == "text":
                    index += 1
                    part["text"] = f"第 {index} 帧，" + part["text"]
            parts.extend(frames)
            response = gh.intelligence.vision_call_at("game_chapter", parts)
            from backend.core.job_budget import touch_clip_job_progress
            touch_clip_job_progress()
            tracks = [gh._read_counter_grid(Path(tmp), len(times), goal) for goal in goals]
        gh._reconcile_counter_tracks(tracks)
        chapter_samples = {
            track["goal"]: list(zip(times, track["values"])) for track in tracks if track["mode"] == "rollover"
        }
        rows = response.get("events") if isinstance(response, dict) else None
        if isinstance(rows, dict):
            rows = [rows]
        if not isinstance(rows, list):
            gh.logger.warning("Game chapter %d returned non-list events; skipping chapter", chapter + 1)
            rows = []
        changes = gh._visible_goal_changes(tracks, len(times))
        for n, row in enumerate(rows[:2] + changes):
            if not isinstance(row, dict):
                gh.logger.warning("Game chapter %d skipped non-dict event row", chapter + 1)
                continue
            first, last, proof = gh._as_int(row.get("before")), gh._as_int(row.get("after")), row.get("evidence")
            if (first is None or last is None or
                    not 1 <= first < last <= len(times) or not isinstance(proof, str)):
                gh.logger.warning("Game chapter %d skipped malformed frame nomination", chapter + 1)
                continue
            before, after = times[first - 1], times[last - 1]
            if after <= left or not proof.strip():
                continue
            # Centre the cut on the observed change. A wide scout bracket may
            # miss the transition; the subsequent in-clip review must confirm it.
            pivot = (before + after) / 2
            clip_start = max(win_start, min(pivot - prefs.duration / 2, win_end - prefs.duration))
            clip_end = min(win_end, clip_start + prefs.duration)
            if clip_end <= clip_start:
                gh.logger.warning("Game chapter %d skipped invalid clip bounds [%.2f, %.2f]", chapter + 1, clip_start, clip_end)
                continue
            ident = f"chapter-{chapter + 1}-{n + 1}"
            try:
                scene = Scene(id=ident, start=clip_start, end=clip_end, evidence=proof[:500])
            except Exception as exc:  # noqa: BLE001 — guard pydantic ValidationError (PYTHON-FASTAPI-CJ)
                gh.logger.warning("Game chapter %d skipped invalid scene %s: %s", chapter + 1, ident, exc)
                continue
            scenes.append(scene)
            anchors[ident] = (before, after)
            samples_by_scene[ident] = chapter_samples
            nominated_goals[ident] = row.get("objective")
    if on_stage:
        on_stage("复核候选的独立事件和可见结果")
    reaction_anchors = {pair.id: peaks[0]} if pair else {}
    ranked = gh.review_outcomes(video, scenes, prefs.language, reaction_anchors=reaction_anchors,
                                selection=audit, rollover_goals=[g["goal"] for g in rollover_goals],
                                evidence_times={s.id: anchors[s.id] for s in scenes if s is not pair})
    kept = []
    for scene in ranked:
        row = audit[scene.id]
        if not gh._confirm_rollover(video, scene, row, rollover_goals,
                                    samples_by_scene.get(scene.id, {}), nominated_goals.get(scene.id)):
            continue
        # Overlapping clips can contain different achievements. Merge only
        # when the reviewed kind and the source evidence time agree.
        for old in kept:
            if row["outcome"] != audit[old.id]["outcome"]:
                continue
            prior = audit[old.id]
            if row.get("rollover_times") and prior.get("rollover_times"):
                if row["objective"] != prior["objective"]:
                    continue
                a, b = row["rollover_times"]
                c, d = prior["rollover_times"]
            else:
                a, b = anchors[scene.id]
                c, d = anchors[old.id]
            if min(b, d) > max(a, c):
                row["disposition"] = "duplicate"
                break
        else:
            if len(kept) < 6:
                kept.append(scene)
            else:
                row["disposition"] = "limit"
    if not kept and scenes:
        kept = gh._fallback_nominated_scenes(scenes, audit, limit=3)
        if kept:
            gh.logger.warning(
                "Game chapter outcome review left 0 clips; falling back to %d nominated scene(s)",
                len(kept),
            )
    if not kept:
        raise UserFacingError("这场回放中没有找到可独立成片的操作或结果", code="timeline_empty")
    chapter_span = (duration / count) + min(30, prefs.duration)
    return kept, {
        "duration": duration,
        "sample_interval": round(chapter_span / 47, 2),
        "note": "已分段扫描游戏回放并独立核验关键操作与结果；分类与排序仍需人工核对。",
        "chapters": chapter_ranges,
        "objectives": goals,
        "audio_change_times": peaks,
        "selection": list(audit.values()),
    }


def _recover_result_windows(video, rows, duration, prefs, ranked, confirmed):
    gh = _gh()
    # Retrospective commentary can follow the results by a whole subtitle cue.
    # A phrase only authorizes a look inside the already enabled visual route.
    windows = []
    last_cue = -float("inf")
    for at, _, text in rows:
        if at - last_cue < prefs.duration or not gh._RESULT_CUE.search(text):
            continue
        last_cue = at
        if any(s.id in confirmed and s.start <= at + prefs.duration and
               s.end >= at - 1.6 * prefs.duration for s in ranked):
            continue
        for offset in (-1.6, -.8, 0):
            start = max(0, min(duration - prefs.duration, at + offset * prefs.duration))
            if not any(abs(start - s.start) < .5 for s in windows):
                windows.append(Scene(id=uuid.uuid4().hex, start=start,
                                     end=min(duration, start + prefs.duration)))
        if len(windows) >= 9:
            break
    wins = gh.review_outcomes(video, windows, prefs.language, wins_only=True) if windows else []
    recovered = []
    for win in wins:
        if not any(min(win.end, s.end) > max(win.start, s.start) for s in recovered):
            recovered.append(win)
    return recovered + [s for s in ranked if not any(
        min(win.end, s.end) - max(win.start, s.start) > .45 * min(win.end - win.start, s.end - s.start)
        for win in recovered)]


def _commentary_rows(path, duration):
    """Preserve the entire ASR cue. Sub-cue times are estimates for scouting, verified on video."""
    gh = _gh()
    from backend.services.studio.subtitle_codec import (
        SUBTITLE_GENERATED_MAX_BYTES,
        read_subtitle,
    )

    inspection = read_subtitle(path, max_bytes=SUBTITLE_GENERATED_MAX_BYTES)
    subtitles = gh.pysrt.from_string(inspection.canonical_bytes.decode("utf-8"))
    rows = []
    for cue in subtitles:
        start = cue.start.ordinal / 1000
        end = min(duration, cue.end.ordinal / 1000)
        text = " ".join(cue.text.split())
        if not text or start < 0 or start >= end:
            continue
        if end - start <= 12 and len(text) <= 240:
            rows.append((start, end, text))
            continue
        # Prefer clause boundaries. Bound an unpunctuated passage as well, including CJK.
        at = 0
        while at < len(text):
            stop = min(at + 180, len(text))
            boundary = re.search(r"[.!?。！？]+(?=\s|$)|[。！？]+", text[at:stop])
            if boundary:
                stop = at + boundary.end()
            elif stop < len(text):
                space = text.rfind(" ", at + 1, stop + 1)
                if space > at:
                    stop = space
            fragment = text[at:stop].strip()
            if fragment:
                rows.append((start + (end - start) * at / len(text), start + (end - start) * stop / len(text), fragment))
            at = stop
            while at < len(text) and text[at].isspace():
                at += 1
    return sorted(rows)


def _without_rolling_overlap(cues: list[tuple[float, float, str]]) -> str:
    """Remove only exact suffix/prefix repeats across overlapping subtitle cues."""
    words = []
    previous = []
    previous_end = 0.0
    for start, end, text in cues:
        current = text.casefold().split()
        skip = 0
        if start < previous_end:
            for size in range(min(len(previous), len(current)), 1, -1):
                if previous[-size:] == current[:size]:
                    skip = size
                    break
        words.extend(current[skip:])
        previous, previous_end = current, end
    return " ".join(words)


def _supported_commentary_quote(quote: object, cues: list[tuple[float, float, str]]) -> bool:
    if not isinstance(quote, str) or len(quote.strip()) < 3:
        return False
    text = " ".join(c[2] for c in cues).casefold()
    folded = quote.casefold()
    if folded in text:
        return True

    # Models may omit intervening cues. Require every excerpt in order within
    # the original evidence window, without reusing the same occurrence.
    parts = [part.strip() for part in re.split(r"\.{3,}|…+", folded)]
    if len(parts) < 2 or any(sum(ch.isalnum() for ch in part) < 3 for part in parts):
        return False
    return _ordered_excerpts(parts, text) or _ordered_excerpts(parts, _without_rolling_overlap(cues))


def _ordered_excerpts(parts: list[str], text: str) -> bool:
    cursor = 0
    for fragment in parts:
        index = text.find(fragment, cursor)
        if index < 0:
            return False
        cursor = index + len(fragment)
    return True


def subtitle_drafts(
    video,
    prefs,
    duration,
    instruction="",
    *,
    auto_frame_review=False,
    selection_log=None,
    srt_path=None,
):
    gh = _gh()
    from backend.pipeline.failures import failure_from_speech_error
    from backend.utils.speech_recognizer import SpeechRecognitionError, generate_subtitle_for_video

    path = Path(srt_path) if srt_path else (Path(video).parent / "input.srt")
    if not path.is_file():
        try:
            generate_subtitle_for_video(video, output_path=path)
        except SpeechRecognitionError as exc:
            raise failure_from_speech_error(str(exc)) from None
    rows = gh._commentary_rows(path, duration)
    prompt = (
        "从游戏直播解说中提名实际发生的高光。优先本局最重要的决胜、逆转、达成目标，"
        "其次是单次有结果的精彩操作。闲聊、假设会赢、下一局开场或复述旧局不独立成片。"
        "当主播事后复述刚才的操作或突然反应时，定位到此前触发它的操作；字幕时间可能很粗，"
        "给无言的操作和随后的自然反应留时间。返回最多3个不同事件，使用原片绝对秒数。"
        "action 是关键操作发生时刻，reaction 是紧随它的结算或主播反应时刻。"
        "优先有动作和结果两个时间依据的事件。标出retelling：反应是事后讲述刚发生的事时为true，实时喊话为false。"
        "label是简短片名，跟随原片语言，只写解说能证实的操作和结果，不能从反应猜心情或动机。"
        "标注outcome为match_win、milestone、action_feedback、placement、play或unclear。"
        "match_win只限确实拿下全局胜利；普通前十、猜测、暂时领先均不算。quote逐字引用本段内的直接证据。"
        "为可能的整局胜利保留提名名额，即使比分只能留待画面复核。"
        '返回 {"events":[{"action":秒,"reaction":秒,"retelling":布尔值,"score":0到100整数,"outcome":"分类","quote":"原话","label":"标题"}]}。'
    )
    if auto_frame_review:
        prompt += (" 可额外提名第4个有实据的不同事件。优先注意短时间内连续击败、脱险、"
                   "长连击以及整局结算；前后相邻两句可能分别描述第一次及第二次击败。")
        prompt += (
            " 先判断素材讲法。自由探索或搞笑实况，优先意外操作→即时反应，包括有可见后果的失误，"
            "即使没有输赢。不要把不同地点、不同时间发生的追击或相似操作合并。技巧解说优先找可用具体画面"
            "检验的一次完整演示：起初的问题、角色采取的操作、状态变化或重新可用的结果。"
            "按具体示范价值提名，空泛介绍和只有建议的片段跳过。每段材料不求数量，优先最清楚的例子。"
            "这两类事件另返回kind=unexpected_reaction或demonstration，以及cut_start、cut_end，"
            "用原片绝对秒覆盖这一句说明、实际操作及紧接的结果或吐槽，最长target_seconds，"
            "到下个技巧或场景前就结束。action与reaction仍是该事件的两个时间锚点。长字幕拆句时间是近似值。"
        )
    candidates = []
    # Partition by text volume as well as time, with neighbouring cues for events
    # that land at a partition boundary. Each call sees absolute source times.
    window = max(180, min(720, duration / 6)) if auto_frame_review else 720
    i = 0
    while i < len(rows):
        j = i + 1
        chars = len(rows[i][2])
        while (
            j < len(rows)
            and rows[j][0] - rows[i][0] < window
            and chars + len(rows[j][2]) < 16000
        ):
            chars += len(rows[j][2])
            j += 1
        chunk = rows[max(0, i - 2) : min(len(rows), j + 2)]
        answer = gh.intelligence.text_json(
            prompt,
            json.dumps(
                {
                    "cues": chunk,
                    "request": instruction,
                    "target_seconds": prefs.duration,
                },
                ensure_ascii=False,
            ),
        )
        items = answer.get("events") if isinstance(answer, dict) else None
        if not isinstance(items, list):
            raise ModelResponseInvalid("游戏解说候选格式无效，请重试")
        for item in items[:4 if auto_frame_review else 3]:
            try:
                action, reaction = float(item["action"]), float(item["reaction"])
                score, label = int(item["score"]), item["label"]
                if not (
                    isinstance(label, str)
                    and label.strip()
                    and 0 <= score <= 100
                    and max(0, chunk[0][0] - prefs.duration)
                    <= action
                    <= reaction
                    <= min(duration, max(c[1] for c in chunk) + 5)
                    and reaction - action <= prefs.duration
                ):
                    continue
            except (KeyError, TypeError, ValueError, OverflowError):
                continue
            # One continuous take. Keep both anchors and spend the remaining
            # time before the decisive input and after its immediate reaction.
            spare = prefs.duration - (reaction - action)
            start = max(0, action - spare * 0.60)
            end = min(duration, reaction + spare * 0.40)
            cut_start, cut_end = item.get("cut_start"), item.get("cut_end")
            if (auto_frame_review and item.get("kind") in ("unexpected_reaction", "demonstration")
                    and type(cut_start) in (int, float) and type(cut_end) in (int, float)
                    and 0 <= cut_start <= action <= reaction <= cut_end <= duration
                    and 3 <= cut_end - cut_start <= prefs.duration):
                start, end = cut_start, cut_end
            elif item.get("retelling") is True:
                onset = gh._reaction_onset(video, action, reaction, prefs.duration)
                if onset is not None and onset < reaction:
                    start = max(0, reaction - prefs.duration, min(action, onset - 0.60 * prefs.duration))
                    end = min(duration, start + prefs.duration)
            quote, outcome = item.get("quote"), item.get("outcome")
            nearby = [
                c for c in chunk
                if c[1] >= start - 5 and c[0] <= max(reaction, end) + 5
            ]
            supported = _supported_commentary_quote(quote, nearby)
            tier = (
                gh._OUTCOME_TIER.get(outcome, 0)
                if supported and isinstance(outcome, str)
                else 0
            )
            candidates.append((tier, score, start, end, label[:120], quote if supported else "", action, reaction))
        i = j
    selected = []
    frames_allowed = auto_frame_review and gh.intelligence.source_frame_analysis_allowed()
    anchors = {}
    commentary_text = {}
    for _, _, start, end, label, quote, action, reaction in sorted(candidates, key=lambda c: (-c[0], -c[1])):
        if end <= start or any(
            min(end, s.end) - max(start, s.start)
            > 0.45 * min(end - start, s.end - s.start)
            for s in selected
        ):
            continue
        scene = Scene(id=uuid.uuid4().hex, start=start, end=end, label=label)
        if frames_allowed:
            scene.evidence = f"{label} · {quote}" if quote else label
            anchors[scene.id] = (action, reaction)
            commentary_text[scene.id] = " ".join(text for a, b, text in rows if b > start and a < end)
        selected.append(scene)
        if len(selected) == (9 if frames_allowed else 6):
            break
    if frames_allowed:
        nominated = list(selected)
        confirmed = set()
        audit = {}
        selected = gh.review_outcomes(video, selected, prefs.language, confirmed_wins=confirmed,
                                      evidence_times=anchors, commentary_selection=audit, commentary_text=commentary_text)
        selected = gh._recover_result_windows(video, rows, duration, prefs, selected, confirmed)[:6]
        if not selected and nominated:
            selected = gh._fallback_nominated_scenes(nominated, audit, limit=3)
            if selected:
                gh.logger.warning(
                    "Commentary outcome review left 0 clips; falling back to %d nominated scene(s)",
                    len(selected),
                )
        if selection_log is not None:
            final_ids = {s.id for s in selected}
            for r in audit.values():
                if r["disposition"] == "selected" and r["id"] not in final_ids:
                    r["disposition"] = "duplicate"
            for s in selected:
                if s.id not in audit:
                    audit[s.id] = dict(id=s.id, start=s.start, end=s.end, outcome="match_win",
                                       proof=s.evidence, disposition="selected")
            selection_log.extend(audit.values())
    if not selected:
        raise UserFacingError("解说中未识别到有完整动作和结果的游戏片段", code="timeline_empty")
    return [
        Draft(
            id=uuid.uuid4().hex,
            title=s.label,
            scenes=[s],
            origin="subtitle-highlight",
            language=prefs.language,
            aspect=prefs.aspect,
            subtitles=True,
            layout="crop" if prefs.aspect == "portrait" else "fit",
        ).model_dump()
        for s in selected
    ]
