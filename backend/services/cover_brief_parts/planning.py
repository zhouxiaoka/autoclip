"""Cover brief schema, editorial planning, prompt compilation, and copy selection."""
from __future__ import annotations

import hashlib
import io
import re
from typing import Literal

from PIL import Image
from pydantic import BaseModel, ConfigDict, Field, model_validator

Recipe = Literal["auto", "photo_focus", "culture_editorial", "tech_question", "bold_statement"]
Mode = Literal["crop_grade_text_only", "editorial_edit"]


def _cb():
    from backend.services import cover_brief

    return cover_brief


def norm(text):
    # Ignore presentation whitespace, preserve case, punctuation, numbers and lexical boundaries.
    return re.sub(r"(?<=[\u3400-\u9fff])\s+(?=[\u3400-\u9fff])", "", " ".join(text.split()))


def matches(observed, approved):
    return _cb().norm(observed) == _cb().norm(approved)


class Options(BaseModel):
    model_config = ConfigDict(extra="forbid")
    recipe: Recipe = "auto"
    mode: Mode = "crop_grade_text_only"
    change_frame: bool = False
    frame_time: float | None = Field(None, ge=0, allow_inf_nan=False)
    emphasis: str = Field("", max_length=180)
    accent: str | None = Field(None, pattern=r"^#[a-fA-F0-9]{6}$")
    allow_cutout: bool = False
    allow_background_replace: bool = False


class CoverBrief(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    schema_version: int = 1
    status: Literal["ready", "needs_source_validation", "constraint_conflict"]
    issues: list[dict]
    content: dict
    source: dict
    copy_spec: dict = Field(alias="copy")
    design: dict
    permissions: dict
    export_spec: dict

    @model_validator(mode="after")
    def enforce_contract(self):
        if self.export_spec.get("width", 0) <= 0 or self.export_spec.get("height", 0) <= 0:
            raise ValueError("封面尺寸无效")
        if self.permissions["mode"] == "crop_grade_text_only" and any(
            self.permissions.get(k)
            for k in ("allow_cutout", "allow_background_replace", "allow_subject_redraw", "allow_new_objects")
        ):
            raise ValueError("原帧模式不能重绘或替换场景")
        if self.status == "ready":
            text = self.copy_spec["exact_text"]
            lines = self.copy_spec["lines"]
            if not text or (norm(" ".join(lines)) != norm(text) and "".join(lines) != text):
                raise ValueError("锁定文案与指定行不一致")
            for emphasis in self.copy_spec["emphasis"]:
                if not 1 <= emphasis["occurrence"] <= text.count(emphasis["text"]):
                    raise ValueError("强调词位置无效")
        return self


def plan(
    frame,
    *,
    title,
    strategy,
    size,
    origin,
    rows=(),
    options=None,
    centre=None,
    locked=False,
    secondary=(),
    revision=0,
    editorial_context=None,
):
    cb = _cb()
    cd = cb.cd
    opts = options or Options()
    evidence = [r for r in rows if r.get("text")]
    transcript = " ".join(r["text"] for r in evidence)
    title = title.strip()
    verified_origin = origin.get("kind") not in ("reference_cover", "style_reference", "unverified")
    cross_language = bool(
        title
        and transcript
        and bool(re.search(r"[\u3400-\u9fff]", title)) != bool(re.search(r"[\u3400-\u9fff]", transcript))
    )
    grounded = bool(title and norm(title).casefold() in norm(transcript).casefold())
    allow_ungrounded = verified_origin and (cross_language or not evidence)
    status = "ready" if title and (locked or grounded or allow_ungrounded) else "needs_source_validation"
    issues = []
    if not grounded:
        issues.append(
            dict(
                code="unverified_copy",
                severity="info" if locked else "warning",
                message="文案由用户锁定，缺少直接原话依据" if locked else "缺少当前片段的原话依据",
            )
        )
    chinese = bool(re.search(r"[\u3000-\u30ff\u3400-\u9fff\uac00-\ud7af\uff00-\uffef]", title))
    question = title.endswith(("?", "？"))
    recipe = opts.recipe
    if recipe == "auto":
        if question:
            recipe = "tech_question"
        elif not chinese and len(title.split()) > 1:
            recipe = "bold_statement"
        elif re.search("创作|舞|自由|经历|文化|表演|烤肉|演员|故乡", title):
            recipe = "culture_editorial"
        else:
            recipe = "photo_focus"
    emphasis = opts.emphasis
    if emphasis and emphasis not in title:
        status = "constraint_conflict"
        issues.append(dict(code="emphasis_absent", severity="error", message="强调词不在锁定标题中"))
    if not emphasis:
        contrast = re.split(r"[,，。；]|\bbut\b|而是", title)
        if len(contrast) > 1 and contrast[-1].strip():
            emphasis = contrast[-1].strip()
        elif not chinese:
            words = re.findall(r"[\w’-]+", title)
            emphasis = max((w for w in words if len(w) > 3), key=len, default="")
        else:
            emphasis = next(
                (w for w in ("创作过程", "自由", "骨子里", "装傻", "最好", "烤肉店") if w in title),
                "",
            )
    strict = opts.mode == "crop_grade_text_only"
    if origin.get("kind") in ("reference_cover", "style_reference", "unverified"):
        status = "needs_source_validation"
        issues.append(
            dict(
                code="source_unverified",
                severity="error",
                message="参考案例无法证明当前片段的主体身份",
            )
        )
    if min(size) <= 0:
        raise ValueError("封面尺寸无效")
    geometry = {}
    if frame:
        detected, _, _ = cd._face_and_sharpness(frame, geometry)
        if detected is not None:
            centre = detected
    w, h = size
    photo = Image.open(io.BytesIO(frame)) if frame else None
    side = (
        "right"
        if centre is not None and centre < 0.46
        else "left"
        if centre is not None and centre > 0.54
        else "bottom"
    )
    layout = "bottom" if h > w else side
    if recipe == "culture_editorial" and w >= h and side == "bottom":
        layout = "left" if (centre or 0.5) >= 0.48 else "right"
    palette = {
        "culture_editorial": ("#FFF2DA", "#F7C86A"),
        "tech_question": ("#FAFAF8", "#FF866B"),
        "bold_statement": ("#FFF8E9", "#FFD54C"),
        "photo_focus": ("#FFF9F0", "#9EDBCF"),
    }[recipe]
    scene_color = None
    if photo:
        preview = photo.convert("RGB").resize((24, 16), Image.Resampling.BOX)
        zone = {"left": (0, 0, 10, 16), "right": (14, 0, 24, 16), "bottom": (0, 10, 24, 16)}[layout]
        scene_color = preview.crop(zone).resize((1, 1), Image.Resampling.BOX).getpixel((0, 0))
        red, green, blue = scene_color
        if recipe == "tech_question" and red - blue > 8:
            palette = (palette[0], "#A7F0E0")
        elif recipe == "bold_statement" and blue - red > 12:
            palette = (palette[0], "#FFD694")
        elif recipe == "culture_editorial" and green >= red:
            palette = (palette[0], "#FFD994")
    direction = None
    if editorial_context and frame and status == "ready":
        from backend.services import cover_planner

        editorial = cover_planner.bound(frame, origin, dict(editorial_context, title=title), rows)
        origin = dict(origin, editorial_plan=editorial)
        if editorial["status"] == "planned":
            direction = editorial["direction"]
            layout = direction["text_zone"]
            palette = (palette[0], direction["accent"])
            emphasis = opts.emphasis or direction["emphasis"]
    path = cb.typeface(recipe, chinese)
    if recipe == "culture_editorial" and path == cd.FONT:
        issues.append(
            dict(
                code="serif_unavailable",
                severity="warning",
                message="本机未安装宋体，使用随包字体",
            )
        )
    safe = 0.07
    source = {
        **origin,
        **geometry,
        "frame_sha256": hashlib.sha256(frame).hexdigest() if frame else None,
        "role": origin["kind"]
        if origin.get("kind") in ("reference_cover", "style_reference")
        else "subject_reference",
        "size": list(photo.size) if photo else None,
        "text_region_rgb": scene_color,
        "centre": centre,
    }
    content = dict(
        angle=title if grounded else None,
        claim_type="question" if question else "statement",
        evidence_status="verified" if grounded else "user_locked" if locked else "insufficient",
        evidence=evidence,
    )
    brief = CoverBrief(
        status=status,
        issues=issues,
        source=source,
        content=content,
        copy_spec=dict(
            mode="locked" if locked else "extractive",
            exact_text=title,
            lines=direction["lines"] if direction else title.splitlines(),
            line_breaks_locked=bool(direction) or "\n" in title,
            emphasis=[dict(text=emphasis, occurrence=1)] if emphasis else [],
            language="zh" if chinese else "en",
            secondary_text=list(filter(None, secondary)),
            show_nameplate=False,
        ),
        design=dict(
            recipe=recipe,
            layout=layout,
            font_family=path.name,
            palette=dict(text=palette[0], accent=opts.accent or palette[1], background="source"),
            emphasis_method="text_color",
            composition_intent={
                "left": "右侧人物，左侧安置文字",
                "right": "左侧人物，右侧安置文字",
                "bottom": "保留上方主体，在下方暗部安置文字",
            }[layout],
            protected_regions=["face", "eyes", "gesture"],
            revision=revision,
            rationale=dict(
                typography={
                    "photo_focus": "短标题保持摄影画面的主次",
                    "culture_editorial": "衬线笔画用于叙述性标题",
                    "tech_question": "紧凑标题层次保留问题与限定",
                    "bold_statement": "窄粗体容纳完整英文长词",
                }[recipe],
                emphasis="用户指定" if opts.emphasis else "从批准文案选取转折或重点短语",
                framing="依据检测到的脸部位置" if geometry else "未检出可靠人脸，优先底部留白",
            ),
        ),
        permissions=dict(
            mode=opts.mode,
            preserve_identity=True,
            preserve_expression=True,
            preserve_pose=True,
            preserve_clothing=True,
            allow_cutout=not strict and opts.allow_cutout,
            allow_background_replace=False,
            allow_new_objects=False,
            allow_subject_redraw=False,
        ),
        export_spec=dict(
            strategy_id=strategy,
            width=w,
            height=h,
            safe_margins=dict(left=safe, right=safe, top=0.06, bottom=0.08),
        ),
    )

    if direction:
        brief.design["composition_intent"] = direction["composition"]
        brief.design["rationale"].update(
            typography=direction["typography"],
            framing=direction["reason"],
            color=direction["color_reason"],
        )
    if frame and brief.status == "ready":
        try:
            brief.design["typesetting"] = cb._measure(brief)
        except ValueError as error:
            if opts.mode == "editorial_edit":
                brief.issues.append(dict(code="local_typesetting", severity="warning", message=str(error)))
            else:
                brief.status = "constraint_conflict"
                brief.issues.append(dict(code="typesetting", severity="error", message=str(error)))
    return brief


def compile_prompt(b):
    design, copy, spec = b.design, b.copy_spec, b.export_spec
    direction = {
        "photo_focus": "人物访谈的视觉重点是说话那一刻的神情。顺着人物的视线，在现场暗部或安静的背景中安排标题，让读者从眼神自然读到整句话。标题用笔画饱满的粗黑体，字组紧凑，重音鲜明。",
        "tech_question": "把问题的铺垫和真正让人想回答的那半句分出轻重，用紧凑的粗黑体托住问句。让人物的表情与问句相呼应，保留疑问和限定词。",
        "culture_editorial": "保留现场光色，让眼神或原有的手势带出叙述。标题使用有粗细变化的衬线字，沿场景留白展开，强调色落在承载主题的词组上。",
        "bold_statement": "用紧实的窄粗体容纳完整观点，将重音落在关键短语上。保留长词和否定词，让原有的姿态与文字在缩略图上都能辨认。",
    }[design["recipe"]]
    planned = b.source.get("editorial_plan") or {}
    if planned.get("status") == "planned":
        shot = planned["direction"]
        direction = "\n".join(
            [
                f"此帧主体与朝向：{shot['subject']}",
                f"取景边界：{shot['crop_boundary']}",
                f"文字区域 {shot['text_zone']}。构图与阅读顺序：{shot['composition']}",
                f"字体与行间层级：{shot['typography']}",
                f"色彩依据：{shot['color_reason']}",
            ]
        )
    elif b.source.get("editorial_plan"):
        direction += (
            f" 本帧排版依据：{design['composition_intent']}。"
            f"字体选择：{design['rationale']['typography']}。"
            "以照片中可见的主体边界为摄影截止线，根据真实画面微调，保留原有现场明暗。"
        )
    regions = design.get("protected_regions", [])
    framing = ["沿用参考图的主体、衣着、表情、动作和原现场的光线。"]
    if "visible_shoulders_and_chest" in regions:
        framing.append(
            "把原片当作一幅已经裁好的半身摄影：发顶完整，双肩可见，胸口刚到输入照片下沿就结束。把这条下沿当作摄影截止线；以下仅用取自现场的暗色作为纸面，不得在纸面接续衣服轮廓。严禁向下续画躯干、衣袖、手臂或衣褶。"
        )
    if "right_look_room" in regions:
        framing.append(
            "人物偏左，保住发梢，头顶上方的空场收至一小条，约一只眼睛到眉毛的距离。右侧标题首行落在视线的延长线上，与眼睛大致同高。脸的最右轮廓到首字留半个主标题字宽，末字到画幅右边也留至少半个字宽。版心挤时整组标题用窄体并适当缩小，仍保持在脸旁。"
        )
    framing.append("画外的手、手指、身体或道具不得补画。通过取景避开源片边缘的标志，四角干净，禁止搬移或复制角标。")
    allowed = ["裁切、调光、排字"]
    if b.permissions["allow_cutout"]:
        allowed.append("可沿真实轮廓抠图")
    framing.append(
        "按原照片的朝向取景，保持鼻尖、耳朵、双肩及可见双手的相对位置；不能水平翻转、转头或补出原片边缘以外的衣袖、躯干、手指。"
        "保留原现场及可辨识物体的排列。版心容不下时，调整标题字号、留白或裁切，不得为排字重建人物或背景。此约束优先于构图建议。"
    )
    palette = design["palette"]
    emphasis = "、".join(e["text"] for e in copy["emphasis"])
    color = f"标题主色 {palette['text']}。"
    if emphasis:
        color += f"将「{emphasis}」作为一个完整的字组，用同一纯色 {palette['accent']} 一次填满其中每个字形；组内不混入主色，不渐变，其余字保持主色。"
    wording = copy["lines"] if copy.get("line_breaks_locked") else [copy["exact_text"]]
    type_direction = "文字采用印刷油墨的平涂硬边，底图选均匀暗部；如需压光，调整整片背景明度，字边周围保持与邻近底图一致。禁用白色光晕、雾状白底、描边和阴影。"
    if (
        planned.get("status") != "planned"
        and copy.get("line_breaks_locked")
        and len(wording) == 2
        and b.content.get("claim_type") == "question"
    ):
        type_direction += "严格按文末换行。第一行用常规字重，相当于 Regular 400，字高约为第二行的三分之二；第二行用窄黑体 Heavy 900，厚实，标点与末词同字号同基线。两行左齐，末尾问号完整入画。"
    return "\n".join(
        [
            f"以提供的真实视频帧为唯一摄影素材，直接交付一张排好字、可发布的 {spec['width']}×{spec['height']} 封面。",
            direction,
            "".join(framing),
            "按以上构图在目标画幅内取景排字。缩到手机列表大小，主体与标题仍要一眼可读；避免四面加框的小照片、独立大标题栏和装饰性描边。",
            color,
            type_direction,
            "允许的编辑：" + "、".join(allowed) + "。画面只出现以下批准文案一次，保留原字、数字及标点：",
            *wording,
            *copy["secondary_text"],
        ]
    )


def join_lines(lines):
    return (" " if any(re.search("[A-Za-z]", v) for v in lines) else "").join(lines)


def choose_copy(proposed, rows, locked):
    """A publication title is a planning hint. Only extract literal, contiguous speech on automatic jobs."""
    if locked or not rows:
        return proposed
    transcript = " ".join(row["text"] for row in rows)
    if proposed and norm(proposed).casefold() in norm(transcript).casefold():
        return proposed
    if proposed and bool(re.search(r"[\u3400-\u9fff]", proposed)) != bool(re.search(r"[\u3400-\u9fff]", transcript)):
        return proposed
    parts = [s.strip(" >") for s in re.split(r"(?<=[。！？.!?])\s*|\s*>>\s*", transcript) if s.strip(" >")]
    if not parts:
        return proposed
    keywords = set(re.findall(r"[\w]{3,}|[\u3400-\u9fff]", proposed.casefold()))
    candidates = [p for p in parts if 3 <= len(p) <= 94]
    if not candidates:
        return proposed
    return max(
        candidates,
        key=lambda p: (
            sum(word in p.casefold() for word in keywords),
            -abs(len(p) - 30),
        ),
    )


def compat_prompt(strategy, lines, subtitle="", badge=""):
    cb = _cb()
    brief = cb.plan(
        None,
        title=cb.join_lines(lines),
        strategy=strategy,
        size=cb.cd.size_for(strategy),
        locked=True,
        origin=dict(kind="unspecified"),
        secondary=[subtitle, badge],
        options=Options(mode="editorial_edit"),
    )
    return cb.compile_prompt(brief)


def selected_candidate(video, source, at):
    from backend.services.cover import extract_frame_jpeg

    candidates = source.get("candidates", [])
    match = next((c for c in candidates if c["time"] == at), None)
    if match is None:
        raise ValueError("候选镜头已变化，请刷新后重试")
    frame = extract_frame_jpeg(video, at_sec=at, max_width=1920)
    if match.get("frame_sha256") and match["frame_sha256"] != hashlib.sha256(frame).hexdigest():
        raise ValueError("候选镜头已变化，请刷新后重试")
    source.update(source_timestamp_sec=at, selection_reason="用户选定片段内候选镜头")
    return frame, match["centre"]
