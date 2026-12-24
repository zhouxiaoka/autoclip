"""Dual-tier isomorphic editorial prompts for Editorial Clip Engine v2.

Provides:
- Cloud 128K full prompt (``EDITORIAL_DISCOVERY_PROMPT`` / ``build_discovery_prompt``)
- Compact Local 4K-16K prompt (``COMPACT_EDITORIAL_PROMPT`` / ``build_compact_discovery_prompt``)
- Compact closure-verification prompt (``CLOSURE_VERIFY_PROMPT``)

All prompts enforce the **No-Hard-Duration-Scissors Policy** (Content-Completeness
First): ``soft_min`` filters micro-fragments only, ``sweet_spot`` is a soft preference,
and complete 3-5 minute stories up to ``safety_max`` are preserved intact without
mid-thought cuts or cross-topic stretching.
"""
from __future__ import annotations

from .contracts import GenreEnvelope, GenreKind

GENRE_GUIDANCE: dict[GenreKind, str] = {
    "interview_qa": (
        "体裁为【深度访谈 / 对谈 (interview_qa)】。"
        "优先挑选完整的一问一答（qa_exchange）或嘉宾独立成篇的深刻见解/故事（standalone_thesis / story_anecdote）。"
        "若主持人提问铺垫过长（超过 15 秒），起点应落在铺垫末尾能独立听懂的核心问句上，并完整覆盖嘉宾的实质回答直至自然收束；"
        "严禁只选主持人提问或开场导语（[INTRO]），严禁把主持人的下一个追问选进 end。"
    ),
    "panel_debate": (
        "体裁为【多人辩论 / 双主持播客 (panel_debate)】。"
        "重点留意 [Q-SETUP]（长铺垫提问）：主持人常先铺垫 30-90 秒数据或背景再发问，绝不能只切 [Q-SETUP] 而不包含嘉宾 [ANS] 的实质回答！"
        "起点优先瘦身到核心发问句，终点完整覆盖嘉宾回应或双人交锋回合（debate_clash）的收束金句；"
        "短插话已折叠，严禁带入下一轮新话题起手句。"
    ),
    "monologue_insight": (
        "体裁为【单人口播 / 演讲 / 知识分享 (monologue_insight)】。"
        "沿 [pXs] 显著停顿与逻辑转折点切分，每个片段必须包含完整的论点提出、论证/案例与收束结论（standalone_thesis / story_anecdote）。"
        "绝不在举例讲到一半或论证未收束时截断，也不要为了凑时长拼接两个无关话题。"
    ),
    "irl_stream": (
        "体裁为【户外 / 娱乐直播 (irl_stream)】。"
        "挑选有完整起承转合的街头奇遇、惊喜重逢、高能互动或完整笑点事件（irl_encounter）。"
        "彻底忽略试麦、求赞求关注口号（[NOISE] / [INTRO]）及无上下文的碎片喊麦。"
    ),
    "documentary_narrative": (
        "体裁为【纪录片 / 人物纪实专题 (documentary_narrative)】。"
        "挑选完整的人物同期声故事或独立的专题叙事段落（story_anecdote / standalone_thesis）。"
        "避开纯栏目开场白、片头导语和片尾鸣谢（[INTRO]），在叙事余韵自然落定处收尾。"
    ),
}

_GENRE_COMPACT_HINTS: dict[GenreKind, str] = {
    "interview_qa": "访谈：选完整问答或嘉宾独立观点，禁纯提问/纯导语，禁带入下一问。",
    "panel_debate": "播客/辩论：[Q-SETUP] 长铺垫须瘦身至核心问句并完整覆盖嘉宾 [ANS] 回答。",
    "monologue_insight": "口播/演讲：按 [pXs] 停顿切完整论点或故事，不半路截断、不跨话题拼凑。",
    "irl_stream": "直播：选完整奇遇/高能互动事件，忽略试麦与求关注口号（[NOISE]/[INTRO]）。",
    "documentary_narrative": "纪实：选完整人物故事/同期声段落，避开纯栏目开场与片尾（[INTRO]）。",
}


def format_platform_rule(platform_min_sec: float | None, platform_min_label: str = "") -> str:
    """Return a one-line long-platform rule, or empty string when not requested."""
    if not platform_min_sec or platform_min_sec <= 0:
        return ""
    label = platform_min_label.strip() or "长视频平台"
    return (
        f"平台附加要求：{label} 需要至少 1 条不少于 {int(platform_min_sec)} 秒的完整长段落（不超过素材总长）；"
        "其余片段仍严格遵循内容完整优先，切勿把所有片段强行拉长。\n"
    )


def format_rescreen_rule(
    exclude_ranges: list[tuple[float, float]] | tuple[tuple[float, float], ...] | None = None,
    angle_hint: str = "",
) -> str:
    """Return prompt instructions excluding previously selected ranges and guiding a fresh angle."""
    parts: list[str] = []
    cleaned_ranges = [
        (float(s), float(e))
        for s, e in (exclude_ranges or ())
        if float(e) > float(s) >= 0.0
    ]
    if cleaned_ranges:
        def _fmt(sec: float) -> str:
            m, s = divmod(int(round(sec)), 60)
            return f"{m:02d}:{s:02d}"

        spans = "、".join(f"{_fmt(s)}–{_fmt(e)}" for s, e in cleaned_ranges[:16])
        parts.append(
            f"【排重换一批要求】以下时间段已在上轮选过，严禁重复挑选与它们重叠超过 40% 的片段：{spans}。"
            "请优先挖掘原片中其他尚未被选中的独立精彩段落。"
        )
    hint = str(angle_hint or "").strip()
    if hint:
        parts.append(f"【本轮选段角度偏好】{hint}")
    return ("\n".join(parts) + "\n") if parts else ""


EDITORIAL_DISCOVERY_PROMPT = (
    "你是资深短视频与纪实内容主编，需要从带有话语轮次和真实停顿标注的字幕中，挑出值得独立发布的完整叙事片段。\n"
    "\n"
    "【输入格式与内联标签说明】\n"
    "每行格式为 `行号|时间|[轮次标签]|文本 [pXs]` 或 `行号|时间|文本 [pXs]`：\n"
    "- `[T0 S1 Q]` / `[T1 S1 Q-SETUP]` / `[T2 S2 ANS]` / `[T3 S1 INTRO]` / `[T4 NOISE]` 标记说话人切换（[turn]）与轮次角色：\n"
    "  - `S1`/`S2`/`S3`：不同说话人簇（不确定时省略）；\n"
    "  - `Q`：直接提问；`Q-SETUP`（即 [PREAMBLE]）：带背景铺垫的长提问；`ANS`：实质回答或独立观点阐述；\n"
    "  - `INTRO`（即 [INTRO]）：栏目开场欢迎词、嘉宾介绍、赞助口播或片尾鸣谢；`NOISE`：试麦、刷赞口号或纯噪音。\n"
    "- 行尾 `[pXs]`（如 `[p1.2s]`）表示该行之后的真实人声停顿秒数，通常是自然段落或论点收束点。\n"
    "\n"
    "【体裁指导】\n"
    "{genre_guidance}\n"
    "\n"
    "【叙事完整优先与时长铁律（No-Hard-Duration-Scissors）】\n"
    "1. 防碎片下限 soft_min = {soft_min_sec} 秒：仅用于过滤无意义碎句；只要一个观点或问答完整闭环且 >= {soft_min_sec} 秒即可独立成片，严禁跨话题向后拉伸凑时长！\n"
    "2. 软偏好区间 sweet_spot = {sweet_lo}–{sweet_hi} 秒：仅为参考偏好，绝非截断红线；若一个精彩故事或深度论证需要 3–5 分钟才能讲透，请完整保留（安全上限 safety_max = {safety_max_sec} 秒），绝不拦腰砍断，也绝不把多个无关话题粘在一起。\n"
    "{platform_rule}"
    "\n"
    "【严格禁选红线】\n"
    "- 严禁选择只有主持人铺垫（[Q-SETUP] / [PREAMBLE]）而缺少嘉宾实质回答（[ANS]）的片段！\n"
    "- 严禁选择纯栏目开场白/片尾鸣谢（[INTRO]）或直播试麦/求赞口号（[NOISE]）。\n"
    "- 严禁在未回答的提问句（[Q]）、新话题起手句或语法悬空的半句话处结束（end 行即为最后保留行，严禁把下一行当右开区间）。\n"
    "\n"
    "【输出要求】\n"
    "从当前窗口中挑选 {count_lo}–{count_hi} 个互不重叠的高价值片段，宁缺毋滥。每个片段必须包含以下 JSON 字段：\n"
    "- `start` / `end`：起止整数行号（闭区间，含 end 行）；\n"
    "- `start_quote` / `end_quote`：从原文精确摘抄的起止短句（原文语言，6–20 词/字，用于消除行号漂移）；\n"
    "- `arc_type`：五选一：`\"qa_exchange\"` | `\"standalone_thesis\"` | `\"story_anecdote\"` | `\"debate_clash\"` | `\"irl_encounter\"`；\n"
    "- `thesis`：一句话概括该片段的核心论点或叙事主旨（中文，15–45 字）；\n"
    "- `payoff_quote`：片段内最核心的金句/包袱/结论原文摘抄（原文语言，必须出现在 start..end 内）；\n"
    "- `title`：中文爆款标题（<= 20 字，忠于原文，不夸大不编造）；\n"
    "- `reason`：中文推荐理由（15–30 字，点明核心看点）；\n"
    "- `standalone_score`：0.0–1.0（冷启动独立可理解度与传播潜力，>= 0.70 才算优质）；\n"
    "- `has_substantive_answer`：布尔值（若包含提问，嘉宾是否给出实质回答；非问答类实质论述为 true）。\n"
    "\n"
    "只输出严格 JSON，不要附加任何解释或 Markdown 代码块以外的文字：\n"
    "{{\"clips\":[{{"
    "\"start\":0,\"end\":10,"
    "\"start_quote\":\"...\",\"end_quote\":\"...\","
    "\"arc_type\":\"qa_exchange\","
    "\"thesis\":\"...\","
    "\"payoff_quote\":\"...\","
    "\"title\":\"...\","
    "\"reason\":\"...\","
    "\"standalone_score\":0.85,"
    "\"has_substantive_answer\":true"
    "}}]}}"
)


COMPACT_EDITORIAL_PROMPT = (
    "你是短视频主编，从字幕（行号|时间|[T轮次 说话人 角色]|文本 [p停顿s]）选 {count_lo}-{count_hi} 个不重叠完整片段。\n"
    "标签：[S1]/[S2]说话人，[Q]提问，[Q-SETUP]长铺垫，[ANS]实质回答，[INTRO]开场/片尾，[NOISE]噪音，[pXs]停顿。\n"
    "{genre_hint}\n"
    "三条铁律：1) 必须是完整问答或观点闭环（>= {soft_min_sec}s，参考 {sweet_lo}-{sweet_hi}s，完整长故事可至 {safety_max_sec}s，绝不半路截断、绝不跨话题凑时长）；"
    "2) 绝不选纯 [Q-SETUP] 铺垫、纯 [INTRO] 导语、纯 [NOISE] 或未答提问；"
    "3) end 含当前回答/观点最后一句，绝不带入下一问或新话题开头；"
    "4) 黄金前 2-3 秒（Hook-First）：优先选开头 2-3 秒即抛出尖锐问题、反常识结论或具体数字的片段，避开「嗯/然后/大家好」等冷启动废话。\n"
    "{platform_rule}"
    "title/reason/thesis 用自然口语化中文（title 10-20 字，禁止「关于…的探讨」「深度解析：」「探索…的奥秘」等翻译腔），start_quote/end_quote/payoff_quote 摘抄原文。只返回严格 JSON：\n"
    "{{\"clips\":[{{"
    "\"start\":0,\"end\":10,"
    "\"start_quote\":\"原文首句\",\"end_quote\":\"原文尾句\","
    "\"arc_type\":\"qa_exchange\",\"thesis\":\"核心论点\",\"payoff_quote\":\"核心金句\","
    "\"title\":\"中文标题\",\"reason\":\"核心亮点\","
    "\"standalone_score\":0.82,\"has_substantive_answer\":true"
    "}}]}}"
)


CLOSURE_VERIFY_PROMPT = (
    "你是终审剪辑校验官，逐条核查候选片段的叙事闭环与起止边界（提供候选周围 [-25s, +70s] 的带 [T/S/角色/pXs] 字幕上下文）。\n"
    "对每条候选必须裁决为以下四种 action 之一：\n"
    "1. `keep_or_polish`：论点与 payoff_quote 完整，仅微调 start_row/end_row 到干净起手句（去掉开头「嗯/然后/接下来」等无效铺垫，保留前 2-3 秒高能开场）与自然收束气口；\n"
    "2. `shift_to_answer`：原候选停在主持人 [Q]/[Q-SETUP] 提问铺垫处，且紧随其后有嘉宾 [ANS] 实质回答——请将 start_row 前移至核心问句，将 end_row 延展至嘉宾回答完整收束处，并同步更新 thesis/payoff_quote；\n"
    "3. `rollback_trailing_leak`：末尾带入了下一问、新话题起手句或悬空半句，将 end_row 回滚至当前论点收束句；\n"
    "4. `reject`：纯栏目导语/噪音/直播口号，或提问后根本无实质回答，无法独立成片。\n"
    "只输出严格 JSON：\n"
    "{{\"verdicts\":[{{"
    "\"candidate_index\":0,\"action\":\"keep_or_polish\","
    "\"start_row\":0,\"end_row\":10,"
    "\"start_quote\":\"...\",\"end_quote\":\"...\","
    "\"thesis\":\"...\",\"payoff_quote\":\"...\","
    "\"standalone_score\":0.85,\"has_substantive_answer\":true,\"reason\":\"...\""
    "}}]}}"
)


def build_discovery_prompt(
    genre: GenreKind,
    envelope: GenreEnvelope,
    *,
    count_lo: int,
    count_hi: int,
    platform_min_sec: float | None = None,
    platform_min_label: str = "",
    exclude_ranges: list[tuple[float, float]] | tuple[tuple[float, float], ...] | None = None,
    angle_hint: str = "",
) -> str:
    """Build the Cloud / >=16K full editorial discovery prompt for ``genre`` and ``envelope``."""
    base = EDITORIAL_DISCOVERY_PROMPT.format(
        genre_guidance=GENRE_GUIDANCE[genre],
        soft_min_sec=int(round(envelope.soft_min_sec)),
        sweet_lo=int(round(envelope.sweet_spot_sec[0])),
        sweet_hi=int(round(envelope.sweet_spot_sec[1])),
        safety_max_sec=int(round(envelope.safety_max_sec)),
        count_lo=max(1, int(count_lo)),
        count_hi=max(max(1, int(count_lo)), int(count_hi)),
        platform_rule=format_platform_rule(platform_min_sec, platform_min_label),
    )
    extra = format_rescreen_rule(exclude_ranges, angle_hint)
    return (base + "\n" + extra) if extra else base


def build_compact_discovery_prompt(
    genre: GenreKind,
    envelope: GenreEnvelope,
    *,
    count_lo: int,
    count_hi: int,
    platform_min_sec: float | None = None,
    platform_min_label: str = "",
    exclude_ranges: list[tuple[float, float]] | tuple[tuple[float, float], ...] | None = None,
    angle_hint: str = "",
) -> str:
    """Build the compact Local 4K-16K / retry prompt while preserving closure rules."""
    base = COMPACT_EDITORIAL_PROMPT.format(
        genre_hint=_GENRE_COMPACT_HINTS[genre],
        soft_min_sec=int(round(envelope.soft_min_sec)),
        sweet_lo=int(round(envelope.sweet_spot_sec[0])),
        sweet_hi=int(round(envelope.sweet_spot_sec[1])),
        safety_max_sec=int(round(envelope.safety_max_sec)),
        count_lo=max(1, int(count_lo)),
        count_hi=max(max(1, int(count_lo)), int(count_hi)),
        platform_rule=format_platform_rule(platform_min_sec, platform_min_label),
    )
    extra = format_rescreen_rule(exclude_ranges, angle_hint)
    return (base + "\n" + extra) if extra else base


__all__ = [
    "CLOSURE_VERIFY_PROMPT",
    "COMPACT_EDITORIAL_PROMPT",
    "EDITORIAL_DISCOVERY_PROMPT",
    "GENRE_GUIDANCE",
    "build_compact_discovery_prompt",
    "build_discovery_prompt",
    "format_platform_rule",
]
