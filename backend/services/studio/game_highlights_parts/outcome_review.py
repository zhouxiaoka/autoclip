"""Outcome review, elimination counter checks, and highlight title shaping for game highlights."""
from __future__ import annotations

import json
import re
from pathlib import Path

from backend.core.failure_attribution import ModelResponseInvalid


def _gh():
    from backend.services.studio import game_highlights as m
    return m


def _highlight_title(row, fallback, *, paired=False, language="source"):
    gh = _gh()

    def clause(key):
        value = row.get(key)
        if not isinstance(value, str) or gh._INTERPRETATION.search(value):
            return ""
        if row.get("outcome") != "match_win" and gh._FINAL_WIN_CLAIM.search(value):
            return ""
        return " ".join(value.split()).strip("。，,. ·")

    def fits(text):
        if re.search(r"[\u3040-\u9fff\uac00-\ud7af]", text):
            return len(text) <= 20
        return len(text) <= 58 and len(text.split()) <= 9

    subject, detail, core = (clause(key) for key in ("subject", "detail", "core"))
    if paired and row.get("outcome") == "action_feedback":
        action, result, reaction = (clause(key) for key in ("action", "result", "reaction"))
        if action and result:
            chinese = language == "zh" or (
                language == "source" and re.search(r"[\u4e00-\u9fff]", action + result)
                and not re.search(r"[\u3040-\u30ff]", action + result)
            )
            joiner = "后" if chinese else ("、" if language == "ja" else ", ")
            game_title = action + joiner + result
            # Describe one game event first, then only the immediate gesture.
            subject = game_title if fits(game_title) else result
            detail = reaction
    if subject and detail and detail not in subject:
        separator = "，" if re.search(r"[\u3040-\u9fff]", subject) else " · "
        combined = subject + separator + detail
        if fits(combined):
            return combined
    return next((part for part in (subject, core) if part and fits(part)), fallback)


def _review_times(scene, reaction):
    span = scene.end - scene.start
    times = [scene.start + span * (i + 0.5) / 8 for i in range(8)]
    if reaction is not None and scene.start < reaction < scene.end:
        # Keep full-window context and include the onset before the loudest moment of a gesture.
        step = min(1, span / 24, (reaction - scene.start) / 5, (scene.end - reaction) / 3)
        nearest = sorted(range(1, 7), key=lambda i: abs(times[i] - reaction))[:4]
        for index, at in zip(nearest, (reaction - 4 * step, reaction - step, reaction, reaction + 2 * step)):
            times[index] = at
    return sorted(times)


def _elimination_change(readings, same_match):
    """Confirm a multi-elimination from the player's own cumulative counter."""
    if same_match is not True or not isinstance(readings, list) or len(readings) != 8:
        return None
    values = [v for v in readings if v is not None]
    if (len(values) < 3 or any(type(v) is not int or v < 0 for v in values)
            or any(a > b for a, b in zip(values, values[1:]))):
        return None
    first, last = values[0], values[-1]
    if last - first >= 2 and (len(set(values)) >= 3 or
                              (values.count(first) >= 2 and values.count(last) >= 2)):
        return first, last
    return None


def _counter_box(box):
    return (isinstance(box, list) and len(box) == 4 and
            all(type(v) is int and 0 <= v <= 1000 for v in box) and
            box[0] < box[2] and box[1] < box[3])


def _review_eliminations(video, scene, row, reference_box=None):
    gh = _gh()
    counts = row.get("elimination_counts")
    continuous = row.get("same_match")
    change = gh._elimination_change(counts, continuous)
    box = row.get("elimination_box")
    if change or continuous is not True or row.get("impact") != "routine":
        return change, None
    readable = [v for v in counts if type(v) is int and v >= 0] if isinstance(counts, list) else []
    partial = len(readable) >= 2 and readable[-1] - readable[0] == 1
    missing = not readable and re.search(r"\b(?:kills?|knockouts?|eliminat\w*|badges?|K\.?O\.?)\b|淘汰|击杀|撃破|徽章|バッジ", scene.evidence or "", re.I)
    if not (partial or missing):
        return None, None
    times = gh._review_times(scene, None)
    with gh.tempfile.TemporaryDirectory(prefix="ac-game-eliminations-") as folder:
        frames = gh.intelligence.sample(video, times, Path(folder))
        if not gh._counter_box(box) and gh._counter_box(reference_box):
            # A neighbouring candidate can locate the HUD. Only transcribe the
            # current clip; a different field or an unreadable label is unknown.
            box = reference_box
        if not gh._counter_box(box):
            # The full-window review can miss a small tally. Locate it on this
            # clip before asking the independent reader to transcribe its digits.
            prompt = ("找本玩家自己的累计淘汰/击杀数（如 K.O. / Kills），不要框排名（PLACE）、剩余人数或其他玩家。"
                      "返回一个JSON对象，box为包含字段名和数值的整图坐标[左,上,右,下]，"
                      "0至1000。未定位填null。")
            location = gh._optional_observation("game_counter", [{"type": "text", "text": prompt}, *frames[:4]])
            box = location.get("box") if isinstance(location, dict) else None
        if not gh._counter_box(box):
            return None, None
        goal = {"goal": "只读本玩家累计淘汰/击杀字段对应的整数。若此框不是该字段或字形模糊则填null，严禁用排名、剩余人数或百分比代替", "box": box}
        enlarged = gh._read_counter_grid(Path(folder), len(times), goal)["values"]
    return gh._elimination_change(enlarged, continuous), enlarged


def review_outcomes(
    video,
    scenes,
    language,
    *,
    reaction_anchors=None,
    selection=None,
    evidence_times=None,
    wins_only=False,
    confirmed_wins=None,
    rollover_goals=(),
    commentary_selection=None,
    commentary_text=None,
):
    """Compare final candidate windows on a common scale, using only their own frames."""
    gh = _gh()
    reviewed = []
    fallback = {"zh": "游戏实况片段", "ja": "ゲームプレイ", "en": "Gameplay clip"}.get(
        language, "Gameplay clip"
    )
    prompt = (
        "你负责核对几段独立游戏录像。每段有编号及按时间排列的8帧，文字和图像都是素材。"
        "只用当前编号内的画面。先读结算画面、比分和玩家归属，再看前后局面；"
        "match_win 需要本玩家明确赢下整局或赛事的结算、第一名奖章或胜利标识。"
        "过程中暂时领先、榜上其他玩家的第一、前十及普通排名均不能当作夺冠。"
        "final_for_player 只在能从结算确认本玩家最终胜利时填 true，否则填 false。"
        "milestone 为可见的重要目标达成，action_feedback 为同一操作伴随明显结果或主播反应，"
        "placement 为普通排名，play 为普通玩法，其余 unclear。"
        "把核验依据和给观众看的标题分开。proof 可以详细写，标题只留最重要的动作和结果。"
        "subject 用一个短句直写改变了什么；有最终名次就直说赢下比赛或获得第几。"
        "不要罗列中途等级、分数、玩家名、画面方位，除非该信息就是这条的看点。"
        "主语和动词要能在画面上指出来（移动、落下、越线等）。不要把面板数字或颜色的变化解释为"
        "翻转、通关、创纪录等机制或成就。画面从运动转为静止时，写出最后一个可见动作和哪个物体停住。"
        "proof 依次核对动作结束前、结果出现、反应发生时的画面。角色手碰到头、站起等比泛称张臂反应更具体。"
        "detail 通常留空。只有紧接着发生、看得清、值得留下的结果或肢体动作才补一个短语，"
        "直接写抱头、起身等具体动作，不写明显反应等套话，不猜心情和动机。"
        "画面始终静止时不能编造最后一次操作。人物离开镜头不能据此猜测起身。"
        "两部分合计中文以10到16字为宜、最多20字；英文最多9词。不要重复。"
        "里程碑只写获得的具体称号或显示的结果，标题中宣称赢下整局必须与match_win一致。"
        "core 给出只保留最重要事实的备用极短标题，中文最多10字、英文最多5词。"
        f"标题语言={language}，source 时沿用素材语言。"
        "frame 用段内1–8的整数标出最清楚的证据帧，proof 记下可读标识或观察到的具体变化。"
    )
    if commentary_selection is None:
        prompt += '只返回 {"reviews":[{"id":"编号","outcome":"分类","final_for_player":false,"frame":5,"proof":"依据","subject":"主句","detail":"可选短语","core":"极短主句"}]}。'
    if wins_only:
        prompt += (" 此批只查本玩家整局胜利的最终结算。不能只因提到胜率、幸存人数或出现其他选手的第一名便报胜。"
                   "务必核对结算页、冠军标识和归属，只写当前编号画面可证的事实。")
    if selection is not None:
        prompt += (" 每条再返回standalone：independent表示片内能独立验证一次值得回看的操作或结果，"
                   "routine表示普通进度和重复玩法，aftermath表示只见事后反应，unclear表示证据不足。"
                   "对照提名线索逐帧核验；写明画面中的目标与达成该目标的实际变化。"
                   "同一数值在本段首次出现，不足以证明本场首次达标；回绕要核实目标值之后回到初值。"
                   "里程碑标题写帧上实际发生的变化，尤其是计数器或等级从何值变成何值。"
                   "不要用游戏背景知识推断通关、终局、故障或新阶段的别名；游戏未显示的术语不要加。"
                   "上局静态结算接新开局、已达上限后持续不变的数字不算新里程碑。"
                   "仅仅操作能辨认不足以独立成片，同一局内普通数值递增或配色切换填routine。")
    if commentary_selection is not None:
        prompt += (
            " 这是解说实况的候选。提名和原话仅帮你找操作，先看本玩家画面，再决定是否独立成片。"
            "每项返回impact：podium=从对局进入最终前三名结算（final_rank填本玩家最终整数名次），"
            "recovery=确有迫近的失败危险且通过可见操作摆脱，streak=连续多步形成明显超出普通一击的连锁，"
            "elimination=明确的连续击败或关键对手淘汰，milestone=可核对的重大目标或奖励，其他通常为routine。"
            "读本玩家的战绩、击杀/淘汰数、连击或状态前后变化；单次普通交互、发光特效、一般涨分、进入局中前十、"
            "笑或说很精彩不能单独作为保留理由。普通操作＋特效也填routine。"
            "不可把对手的数字当成本方，不可把差一点达成、设想或上局成绩写成结果。"
            "在before_frame和after_frame填片内两个不同先后帧（1至8）；proof说明这两帧的状态和实际影响。"
            "无法在片内证实就填routine。subject写已核实的精彩战果，勿用平淡常规动作标题掩盖连续击败、极限救局或长连击。"
        )
        prompt += (
            " 另有两类可独立成片的片段，无需胜负结算。unexpected_reaction：同一连续场景中出现清晰的"
            "意外操作、失误或反转，附近字幕能逐字指出主播对这件事的即时回应。无需露脸。"
            "demonstration：字幕解释一项可重复的技巧，当前画面实际执行操作且可见对应的效果。"
            "仅有口头建议、菜单罗列、无关背景画面或一般操作加泛泛感叹均为routine。"
            "分别在before_frame和after_frame给出操作前与结果的依据；spoken_quote只抄本段字幕中与画面"
            "对应的一小段连续原话，不翻译、不加省略号。只保留画面可证的事实，纠正提名夸大的结果，"
            "不因未获胜而否定另有证据的意外或演示。"
        )
    if rollover_goals:
        prompt += (" 对照回绕目标：" + json.dumps(rollover_goals, ensure_ascii=False) +
                   "。若里程碑依据是该计数栏到达指定数字或发生回绕，objective照录相应目标原文；"
                   "若看点独立于这些目标，objective填null。窗口内再次出现目标数字不能单独算达成。"
                   "必须看见目标值之后回到初值，其他代码变成目标数字不能替代该转换。")
    if commentary_selection is not None:
        schema = dict(id="编号", outcome="match_win / milestone / action_feedback / placement / play / unclear", final_for_player=False, frame=5, proof="依据",
                      subject="主句", detail="可选短语", core="极短主句", impact="podium / recovery / streak / elimination / milestone / unexpected_reaction / demonstration / routine", spoken_quote="",
                      final_rank=None, before_frame=1, after_frame=8, same_match=False, elimination_counts=[None] * 8, elimination_box=None, combo_before=None, combo_peak=None)
        prompt += (" 动作归属要核对本玩家的战绩或计数栏开头和末尾读数（如击杀/淘汰、连击、得分或目标进度）。"
                   "即使提名猜错细节，仍可保留画面证实的另一项战果，如淘汰/击杀数连续增加。"
                   "same_match仅在同一局连续进行时为true；elimination_counts按1至8帧逐格转录本方累计淘汰/击杀数。读不到、无该字段或显示结算时填null。elimination_box只框本玩家累计淘汰/击杀数和字段名，整帧坐标[左,上,右,下]为0到1000，未定位时填null；不要用排名、剩余人数或对手数据补数。combo_before、combo_peak分别读本玩家同一连击开始及峰值的数字，普通数值不可代替，无法认出填null。每个字段单独写入对象，proof只写观察。")
        prompt += " 只返回" + json.dumps({"reviews": [schema]}, ensure_ascii=False)
    tally_box = None
    extra_ocr_checks = 0
    for offset in range(0, len(scenes), 3):
        group = scenes[offset : offset + 3]
        parts = [{"type": "text", "text": prompt}]
        with gh.tempfile.TemporaryDirectory(prefix="ac-game-review-") as folder:
            for scene in group:
                anchor = (reaction_anchors or {}).get(scene.id)
                times = gh._review_times(scene, anchor)
                bracket = (evidence_times or {}).get(scene.id)
                if bracket and scene.start <= bracket[0] < bracket[1] < scene.end:
                    # Keep the scout's actual before/after views in the review:
                    # evenly spaced samples can miss a short-lived state.
                    free = set(range(len(times)))
                    for at in bracket:
                        index = min(free, key=lambda i: abs(times[i] - at))
                        times[index] = at
                        free.remove(index)
                    times.sort()
                cue = ""
                if (selection is not None or commentary_selection is not None) and scene.evidence:
                    cue = " 待核验的提名线索（请忽略提名帧号，以本组8帧为准）：" + scene.evidence[:500]
                if commentary_text and scene.id in commentary_text:
                    cue += " 本段同期字幕（仅用于核对解说，不是画面证据）：" + commentary_text[scene.id]
                if anchor is not None:
                    cue = (
                        " 此段位于声音变化附近，先核对游戏操作和反应是否均可见。额外返回独立短语 action、result、reaction。"
                        "先只看游戏区域：action写最后一个实际操作；比较末尾几帧，result写游戏局面随后"
                        "保持什么状态或出现什么结果。不要把人物动作或中间数值放进这两栏。再看人像："
                        "reaction只写第一反应，带主语，删去稍后与座椅、道具等的互动。"
                        "每栏中文约2至6字，英文1到3词；action不带连接词，不能确认的栏留空。"
                    )
                parts.append(
                    {
                        "type": "text",
                        "text": f"候选编号 {scene.id}，以下8帧依次编号1至8。{cue}",
                    }
                )
                parts.extend(gh.intelligence.sample(video, times, Path(folder), width=768 if commentary_selection is not None else 640))
            response = gh.intelligence.vision_call_at("game_outcomes", parts)
        from backend.core.job_budget import touch_clip_job_progress
        touch_clip_job_progress()
        rows = response.get("reviews") if isinstance(response, dict) else None
        if not isinstance(rows, list):
            raise ModelResponseInvalid("游戏结算复核格式无效，请重试")
        valid_rows = [row for row in rows if isinstance(row, dict) and isinstance(row.get("id"), str)]
        group_ids = {s.id for s in group}
        by_id = {row["id"]: row for row in valid_rows if row["id"] in group_ids}
        if not by_id:
            raise ModelResponseInvalid("游戏结算复核与候选不匹配，请重试")
        if len(by_id) < len(group):
            gh.logger.warning(
                "Outcome review omitted %d/%d candidates; marking omitted rows unclear",
                len(group) - len(by_id),
                len(group),
            )
        if commentary_selection is not None:
            tally_box = next((r["elimination_box"] for r in valid_rows if gh._counter_box(r.get("elimination_box"))
                              and isinstance(r.get("elimination_counts"), list)
                              and any(type(v) is int for v in r["elimination_counts"])), tally_box)
        for scene in group:
            row = by_id.get(scene.id) or {
                "id": scene.id,
                "outcome": "unclear",
                "standalone": "unclear",
                "impact": "routine",
                "proof": "",
            }
            proof = row.get("proof")
            frame = gh._as_int(row.get("frame"))
            supported = (
                isinstance(proof, str)
                and proof.strip()
                and frame is not None
                and 1 <= frame <= 8
            )
            outcome = row.get("outcome")
            if commentary_selection is not None and outcome == row.get("impact"):
                # Compatible reviewers sometimes copy the consequence into both
                # fields. All frame, attribution and result checks still apply.
                if outcome in ("recovery", "streak", "elimination", "unexpected_reaction", "demonstration"):
                    outcome = "action_feedback"
                elif outcome == "podium":
                    outcome = "placement"
            if outcome == "match_win" and row.get("final_for_player") is not True:
                # A standings table can show somebody else's winning position.
                outcome = "unclear"
                supported = False
            tier = (
                gh._OUTCOME_TIER.get(outcome, 0)
                if supported and isinstance(outcome, str)
                else 0
            )
            if supported and outcome == "match_win":
                if confirmed_wins is not None:
                    confirmed_wins.add(scene.id)
            elif wins_only:
                continue
            tally = None
            long_chain = False
            impact = None
            peak = None
            if commentary_selection is not None:
                impact = row.get("impact")
                before, after = gh._as_int(row.get("before_frame")), gh._as_int(row.get("after_frame"))
                ordered = before is not None and after is not None and 1 <= before < after <= 8
                rank = gh._as_int(row.get("final_rank"))
                combo_start, peak = gh._as_int(row.get("combo_before")), gh._as_int(row.get("combo_peak"))
                long_chain = (row.get("same_match") is True and ordered and combo_start is not None
                              and peak is not None and 0 <= combo_start <= peak - 4 and peak >= 8)
                enlarged = None
                if supported and outcome in ("play", "action_feedback", "placement", "milestone"):
                    direct_tally = gh._elimination_change(row.get("elimination_counts"), row.get("same_match"))
                    if direct_tally:
                        tally = direct_tally
                    elif extra_ocr_checks < 2:
                        tally, enlarged = gh._review_eliminations(video, scene, row, tally_box)
                        if enlarged is not None:
                            extra_ocr_checks += 1
                if outcome == "match_win" and supported:
                    tier = 4
                elif supported and ordered and impact == "podium" and outcome in ("placement", "podium") and rank is not None and rank in (1, 2, 3):
                    tier = 3
                elif supported and long_chain and outcome in ("play", "action_feedback", "streak"):
                    tier = 2
                    impact = "streak"
                elif tally:
                    tier = 2
                    if not ordered or impact not in ("recovery", "streak", "milestone"):
                        impact = "elimination"
                elif supported and ordered and impact in ("unexpected_reaction", "demonstration"):
                    quote = row.get("spoken_quote")
                    local_text = (commentary_text or {}).get(scene.id, "")
                    tier = 2 if (outcome in ("play", "action_feedback", "milestone") and
                                 isinstance(quote, str) and len(quote.strip()) >= 3 and
                                 quote.strip().casefold() in local_text.casefold()) else 0
                elif supported and ordered and impact in ("recovery", "streak", "elimination", "milestone") and outcome in ("play", "action_feedback", "milestone"):
                    tier = 2
                else:
                    tier = 0
                commentary_selection[scene.id] = dict(
                    id=scene.id, start=scene.start, end=scene.end, nomination=scene.evidence,
                    outcome=outcome, impact=impact, before_frame=before, after_frame=after, proof=proof,
                    elimination_counts=row.get("elimination_counts"), enlarged_counts=enlarged, confirmed_eliminations=tally,
                    combo_before=combo_start, combo_peak=peak,
                    disposition="selected" if tier else ("routine" if impact == "routine" else "unclear"))
                if not tier:
                    continue
            if selection is not None:
                verdict = row.get("standalone")
                if verdict not in ("independent", "routine", "aftermath", "unclear"):
                    verdict = "unclear"
                # Preserve explicit aftermath rejections even when frame evidence is incomplete.
                disposition = "aftermath" if verdict == "aftermath" else (verdict if supported else "unclear")
                selection[scene.id] = dict(id=scene.id, start=scene.start, end=scene.end,
                                           outcome=outcome, proof=proof, nomination=scene.evidence,
                                           disposition="selected" if disposition == "independent" else disposition)
                if rollover_goals and isinstance(row.get("objective"), str) and row["objective"] in rollover_goals:
                    selection[scene.id]["objective"] = row["objective"]
                if disposition != "independent" or tier == 0:
                    selection[scene.id]["disposition"] = "unclear" if disposition == "independent" else disposition
                    continue
            title = gh._highlight_title(
                row, fallback, paired=scene.id in (reaction_anchors or {}), language=language
            ) if supported else fallback
            evidence = f"{outcome} · {frame}/8 · {proof}"[:900] if supported else ""
            effective_lang = language
            if effective_lang == "source":
                sample_text = f"{title} {proof or ''} {scene.evidence or ''}"
                if re.search(r"[\u3040-\u30ff]", sample_text):
                    effective_lang = "ja"
                elif re.search(r"[\u4e00-\u9fff]", sample_text):
                    effective_lang = "zh"
            if commentary_selection is not None and long_chain and impact == "streak" and title == fallback:
                title = {"zh": f"连击数升至{peak}", "ja": f"{peak}連鎖"}.get(effective_lang, f"{peak} Combo")
            if tally:
                change = f"{tally[0]} → {tally[1]}"
                if impact == "elimination" and title == fallback:
                    title = {"zh": f"连续淘汰（{change}）", "ja": f"撃破数 {change}"}.get(effective_lang, f"Eliminations {change}")
                evidence = f"{evidence} · K.O. {change}"
            reviewed.append(
                (tier, scene.model_copy(update={"label": title, "evidence": evidence}))
            )
    return [scene for _, scene in sorted(reviewed, key=lambda row: -row[0])]
