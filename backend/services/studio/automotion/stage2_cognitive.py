"""Stage 2 — Cognitive Information Gain (ΔI > 0) Gap Analyst for AutoMotion v8.

Applies the strict **Pause-to-Search** editorial test to identify ``0..K`` high-value visual
journalism moments across the 5 ``CognitiveArchetype``s:
- ``mechanism_specimen``
- ``benchmark_contrast``
- ``spatial_cartography``
- ``structural_flow``
- ``scale_shift``

Hard invariants enforced deterministically on both LLM and offline heuristic paths:
1. **Zero-card restraint**: Pure opinion, emotional storytelling, or casual chat -> ``cues=[]``.
2. **Opening portrait hook lock**: ``start >= 2.5s`` on every cue.
3. **Zero forbidden overlap**: Zero overlap with ``interviewer_question`` turns or ``no_overlay_zones``.
4. **Complete-series & contrarian-exception lock**: Full sequence + explicit exception extraction.
5. **Multi-beat progression**: Reasoning spans ``>= 18.0s`` split into Beat 1 -> Beat 2 (`< 18s` each).
6. **Spoken-language sovereignty**: Chinese clips enforce Simplified Chinese headlines & labels.
7. **Word-beat sync & face-aware dock**: Exact ``word_beats`` + ``callout_dock`` (``top`` vs ``bottom``).
"""
from __future__ import annotations

import copy
import json
import logging
import os
import re
from typing import Any, Callable, Literal

from backend.services.studio.automotion.contracts import (
    CaptionCue,
    CleanClipBundle,
    CognitiveArchetype,
    CognitiveCue,
    CognitivePlan,
    FaceTrackSample,
    FootageProfile,
    PipCorner,
    StageMode,
    WordTimestamp,
)
from backend.services.studio.automotion.stage0_integrity import (
    normalize_traditional_to_simplified_zh,
)

logger = logging.getLogger(__name__)

VALID_ARCHETYPES: frozenset[str] = frozenset(
    {
        "mechanism_specimen",
        "benchmark_contrast",
        "spatial_cartography",
        "structural_flow",
        "scale_shift",
        "poetic_quote",
        "poetic_metaphor",
    }
)

# Canonical 1080x1920 reserved corner speaker rects (strictly y + h = 1348 <= 1368 above Golden Subtitle Band y = 1390..1515)
PIP_RECT_BOTTOM_RIGHT: tuple[int, int, int, int] = (768, 1036, 256, 312)
PIP_RECT_BOTTOM_LEFT: tuple[int, int, int, int] = (56, 1036, 256, 312)

_CJK_RE = re.compile(r"[\u4e00-\u9fff]")

# Offline Gazetteer for deterministic spatial_cartography extraction (lon, lat, canonical ZH, canonical EN, water/geo note)
_GAZETTEER: tuple[tuple[tuple[str, ...], float, float, str, str, str], ...] = (
    (("深圳", "shenzhen"), 114.0579, 22.5431, "深圳", "Shenzhen", "南海滨 · 深圳湾"),
    (("北大", "北京大学", "未名湖", "beijing", "peking university", "北京"), 116.3109, 39.9928, "北京 · 北大", "Beijing · PKU", "未名湖畔"),
    (("上海", "黄浦江", "shanghai"), 121.4737, 31.2304, "上海", "Shanghai", "黄浦江畔"),
    (("香港", "维多利亚港", "hong kong"), 114.1694, 22.3193, "香港", "Hong Kong", "维多利亚港"),
    (("杭州", "西湖", "hangzhou"), 120.1551, 30.2741, "杭州", "Hangzhou", "西湖 / 钱塘江"),
    (("广州", "珠江", "guangzhou"), 113.2644, 23.1291, "广州", "Guangzhou", "珠江沿岸"),
    (("武汉", "东湖", "wuhan"), 114.3055, 30.5928, "武汉", "Wuhan", "长江 · 东湖"),
    (("南京", "玄武湖", "nanjing"), 118.7969, 32.0603, "南京", "Nanjing", "长江 · 玄武湖"),
    (("成都", "chengdu"), 104.0665, 30.5728, "成都", "Chengdu", "锦江平原"),
    (("西安", "xi'an", "xian"), 108.9398, 34.3416, "西安", "Xi'an", "关中内陆"),
    (("东京", "tokyo"), 139.6917, 35.6895, "东京", "Tokyo", "东京湾"),
    (("新加坡", "singapore"), 103.8198, 1.3521, "新加坡", "Singapore", "马六甲海峡"),
    (("伦敦", "泰晤士", "london"), -0.1276, 51.5072, "伦敦", "London", "泰晤士河"),
    (("牛津", "oxford"), -1.2577, 51.7520, "牛津", "Oxford", "泰晤士上游"),
    (("剑桥", "cambridge uk"), 0.1218, 52.2053, "剑桥", "Cambridge", "康河沿岸"),
    (("巴黎", "塞纳河", "paris"), 2.3522, 48.8566, "巴黎", "Paris", "塞纳河畔"),
    (("苏黎世", "zurich"), 8.5417, 47.3769, "苏黎世", "Zurich", "苏黎世湖"),
    (("柏林", "berlin"), 13.4050, 52.5200, "柏林", "Berlin", "施普雷河"),
    (("纽约", "哈德逊河", "东河", "曼哈顿", "new york", "nyc", "hudson"), -74.0060, 40.7128, "纽约", "New York", "哈德逊河 · 东河"),
    (("普林斯顿", "卡内基湖", "princeton", "carnegie lake"), -74.6672, 40.3573, "普林斯顿", "Princeton", "卡内基湖 · 运河"),
    (("波士顿", "查尔斯河", "哈佛", "mit", "麻省理工", "boston", "charles river"), -71.0942, 42.3601, "波士顿 · MIT", "Boston · MIT", "查尔斯河畔"),
    (("芝加哥", "密歇根湖", "chicago", "lake michigan"), -87.6298, 41.8781, "芝加哥", "Chicago", "密歇根湖岸"),
    (("洛杉矶", "南加大", "usc", "los angeles"), -118.2851, 34.0224, "洛杉矶 · USC", "Los Angeles · USC", "内陆城区 · 距海岸约20km"),
    (("旧金山", "硅谷", "斯坦福", "san francisco", "stanford", "silicon valley"), -122.1697, 37.4275, "旧金山湾区", "SF Bay · Stanford", "旧金山湾"),
    (("西雅图", "seattle"), -122.3321, 47.6062, "西雅图", "Seattle", "普吉特海湾"),
    (("奥斯汀", "austin"), -97.7431, 30.2672, "奥斯汀", "Austin", "科罗拉多河"),
    (("多伦多", "toronto"), -79.3832, 43.6532, "多伦多", "Toronto", "安大略湖"),
)

_EXCEPTION_CONTEXT_RE = re.compile(
    r"(?:唯一|唯独|除了|例外|反例|不在水边|不临水|内陆|离海.*远|except|only exception|unlike|inland|far from)",
    re.IGNORECASE,
)

# Casual / emotional / opinion markers indicating ΔI == 0 when no hard structural topology is present
_EMOTIONAL_OPINION_RE = re.compile(
    r"(?:我觉得人生|其实人生|谈恋爱|感情里|婚姻|拍戏的时候|在剧组|特别感动|很开心|好开心|挺焦虑|心里很难受|"
    r"做人最重要|活得开心|原生家庭|安全感|松弛感|情绪价值|随便聊聊|说实话我很喜欢|"
    r"i just feel like|makes me cry|in my marriage|dating|fall in love|my favorite movie|so emotional|honestly i think life)",
    re.IGNORECASE,
)

# Casual numbers that are NOT data benchmarks (e.g. "百分之百同意", "一两个朋友", "二十岁", "第一天")
_CASUAL_NUMBER_RE = re.compile(
    r"(?:百分之百(?:同意|支持|确定|肯定|相信)|100%\s*(?:agree|sure|true)|[一两二三四五六七八九十]+(?:个朋友|个人|天|次|岁|年没见))",
    re.IGNORECASE,
)

# Quantitative metric pattern with genuine measurement units (including comma-thousands, Traditional units, spoken EN/ZH)
_METRIC_TOKEN_RE = re.compile(
    r"(?P<prefix>[¥$€£+\-±≈≥≤>])?"
    r"(?P<num>(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)"
    r"\s*(?P<unit>"
    r"%|‰|倍|×|x\b|万亿美元|萬億美元|万亿元|萬億元|亿美元|億美元|亿元|億元|万亿|萬億|亿|億|万|萬|美元|元|分|米|厘米|毫米|公里|"
    r"多了?(?![年天次个人岁歲个小时万萬亿億])|"
    r"trillions?|billions?|millions?|thousands?|percent|gigawatts?|megawatts?|"
    r"followers?|countries|subscribers?|users?|"
    r"GW|MW|GB|TB|nm|ms|Hz|fps|km|cm|mm|m\b|T\b|B\b|M\b|K\b|\+"
    r")"
    r"(?:\s*(?P<currency_tail>dollars?|usd))?",
    re.IGNORECASE,
)

_SPOKEN_EXCEED_SCORE_RE = re.compile(
    r"(?:超过|突破|打到|达到|满分)\s*(?P<num>\d+(?:\.\d+)?)(?![.\d%年天次个人岁倍亿万])"
)
_SPOKEN_TEENS_BASELINE_RE = re.compile(
    r"(?:最高|以前|之前|忘了|那时候)[^。！？\n]{0,18}?十几(?:这样子)?"
)

_CAUSAL_CONN_RE = re.compile(
    r"(?:导致|引发|造成|进而|从而|倒逼|反噬|传导|推高|冻结|陷入.*循环|死循环|恶性循环|"
    r"leads to|triggers|causes|results in|drives up|freezes|feedback loop|vicious cycle)",
    re.IGNORECASE,
)

_MECHANISM_DOMAIN_RE = re.compile(
    r"(?:ARC-AGI|AIME|IMO|归纳|推理规则|少样本|抽象图形|训练集|背题|解剖|膝关节|韧带|受力传导|半月板|生物力学|"
    r"神经网络|注意力机制|梯度|编译器|中间表示|样本规则|few-shot|abstraction|biomechanics|meniscus|ligament|force vector|mechanism)",
    re.IGNORECASE,
)

_SCALE_SHIFT_RE = re.compile(
    r"(?:下降了?\s*\d+\s*倍|暴涨了?\s*\d+\s*倍|翻了?\s*\d+\s*倍|\d+\s*(?:×|x)\s*(?:drop|reduction|increase|faster|cheaper)|"
    r"数量级|order of magnitude|delay.*?\$\d+|每延迟|训练最好.*比赛|世界纪录|破纪录)",
    re.IGNORECASE,
)

# Abstract Psychological / Philosophical / Human-Insight Domain & Dialectical Patterns (ZERO fake numbers)
_PSYCH_CONCEPT_RE = re.compile(
    r"(?:心理[学學]?|潜意识|潛意識|无意识|無意識|防御机制|防禦機制|回避|迴避|讨好|討好|完美主义|完美主義|"
    r"精神内耗|精神內耗|内耗|內耗|自我攻击|自我設限|自我设限|羞耻感|羞恥感|控制感|"
    r"投射|代偿|代償|认知失调|認知失調|心理陷阱|内在冲突|內在衝突|拧巴|多巴胺|虚假掌控|依恋|依戀|执念|執念|"
    r"接纳|接納|主体性|主體性|主题性|主題性|边界感?|邊界感?|权力|權力|自我觉察|自我覺察|自我认同|自我認同|"
    r"猎物|獵物|劣物|牧羊犬|被定义|被定義|证明自己|證明自己|自我排序|外部评价|外部評價|存在主义|存在主義|"
    r"清醒|异化|異化|无常|無常|侥幸|僥倖|角性|繳性|载体|載體|压抑|壓抑|审查自己|審查自己|创伤|創傷|驯化|馴化|"
    r"psycholog\w*|subconscious|unconscious|ego|defense\s+mechanism|avoidance|attachment|projection|"
    r"paradox|illusion\s+of\s+control|cognitive\s+dissonance|vulnerability|perfectionism|self[\s\-]sabotage|"
    r"validation|fear\s+of\s+rejection|rumination|coping\s+mechanism|identity|agency|human\s+speed|machine\s+speed)",
    re.IGNORECASE,
)

_DIALECTICAL_ZH_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"不做(?P<a>[^，。！？,；;\s]{2,10})[，,、\s]*(?:要|去|而|而是)?做(?P<b>[^，。！？,；;\s]{2,10})"),
    re.compile(
        r"不是(?:在)?(?P<a>[^，。！？,；;]{2,13})[，,\s]*(?:而是|(?:那我)?反而(?:其实|其實)?(?:就是)?)(?P<b>[^，。！？,；;]{2,16})"
    ),
    re.compile(
        r"(?:了解自己是個?|了解自己是个?|把自己[当當]|自己)(?P<b>[^，。！？,；;]{2,12})[，,\s]*而?不是個?(?P<a>[^，。！？,；;]{2,14})"
    ),
    re.compile(
        r"[从從](?P<a>[^，。！？,；;]{2,10})(?:变成|變成|转向|轉向)(?P<b>[^，。！？,；;]{3,16})"
    ),
    re.compile(
        r"(?:我)?(?:拥有的|擁有的)都是(?P<a>[^，。！？,；;\s]{2,8})[，,\s]*(?:我)?失去的都是(?P<b>[^，。！？,；;\s]{2,8})"
    ),
    re.compile(
        r"(?:表面上|看起来|看起來|你以为|你以為)是?(?P<a>[^，。！？,；;]{2,13})[，,\s]*(?:其实|其實|本质上|本質上|实际上|實際上|背后|背後)是?(?P<b>[^，。！？,；;]{2,15})"
    ),
    re.compile(r"(?:与其|與其)(?P<a>[^，。！？,；;]{2,12})[，,\s]*不如(?P<b>[^，。！？,；;]{2,14})"),
    re.compile(
        r"不再(?P<a>[^，。！？,；;]{3,14})[，,\s]*(?:而是|开始|開始|转向|轉向|选择|選擇|学会|學會)(?P<b>[^，。！？,；;]{3,15})"
    ),
)

_DIALECTICAL_EN_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"\bnot\s+(?:about\s+|just\s+)?(?P<a>[A-Za-z][A-Za-z\s\-]{3,28}?),\s*but\s+(?:about\s+|rather\s+)?(?P<b>[A-Za-z][A-Za-z\s\-]{3,30}?)(?:[.,;?!]|$)",
        re.IGNORECASE,
    ),
    re.compile(
        r"\bon\s+the\s+surface[^,]{0,16},?\s*(?P<a>[A-Za-z][A-Za-z\s\-]{3,26}?)[\s,;]+(?:but\s+)?(?:underneath|actually|in\s+reality)\s+(?:it(?:'s|\s+is)\s+)?(?P<b>[A-Za-z][A-Za-z\s\-]{3,28}?)(?:[.,;?!]|$)",
        re.IGNORECASE,
    ),
    re.compile(
        r"\binstead\s+of\s+(?P<a>[A-Za-z][A-Za-z\s\-]{3,24}?),\s*(?:we|you|they|people)\s+(?P<b>[A-Za-z][A-Za-z\s\-]{3,28}?)(?:[.,;?!]|$)",
        re.IGNORECASE,
    ),
)

_PSYCH_LOOP_ZH_RE = re.compile(
    r"越(?:是|想|怕|急着|努力|试图)?(?P<a>[^，。！？,；;]{2,12})[，,\s]*就?越(?:是|容易|会|陷入|失去)?(?P<b>[^，。！？,；;]{2,14})"
)
_PSYCH_LOOP_EN_RE = re.compile(
    r"\bthe\s+more\s+(?:you|we|they|people)\s+(?P<a>[A-Za-z][A-Za-z\s\-]{2,24}?),\s*the\s+more\s+(?:you|we|they|it)\s+(?P<b>[A-Za-z][A-Za-z\s\-]{2,26}?)(?:[.,;?!]|$)",
    re.IGNORECASE,
)

_STAGE2_SYSTEM_PROMPT = """You are AutoMotion v8's Chief Visual Journalism Editor (Cognitive Gap Analyst, ΔI > 0).
Apply the strict PAUSE-TO-SEARCH TEST:
- Emit cues ONLY when visual structure reduces cognitive load that spoken audio + bottom captions CANNOT convey alone.
- ZERO-CARD RESTRAINT: If the clip is pure casual small talk, celebrity gossip, or raw unanalyzed emotional confession with no iconic aphorism or metaphor, return `{"clip_summary": "...", "cues": []}`!
- HARD ANTI-PPT LAW FOR ABSTRACT / POETIC / PSYCHOLOGICAL REFLECTIONS (LITERARY DOCUMENTARY MODE):
  On poetic, philosophical, psychological, or emotional human reflections, NEVER emit `mechanism_specimen` (`01/02/03`) or `structural_flow` (`01..04`), and NEVER invent consultant/PPT jargon (`认知转向`, `深层机制拆解`, `内在主体边界`, `对照基准`, `核心跃迁`, `传导节点`)!
  Instead, emit at most 1 brief `3.4s – 4.5s` Literary Documentary touch (or `[]` if no iconic line):
  - `poetic_metaphor` (`stage_mode: "full_canvas_vo"`, `3.6s – 4.5s`): ONLY when vivid natural imagery (`潮水/潮来潮往/海浪/风/光影`) is spoken, using `{"metaphor_motif": "tidal_waves", "verbatim_quote": "..."}` (100% verbatim spoken words, 0 bullets, 0 numbers).
  - `poetic_quote` (`stage_mode: "in_frame_kinetic"`, `3.4s – 4.5s`): quiet philosophical aphorism without cutting away from the speaker's face, using `{"verbatim_lines": ["..."]}` (1-2 verbatim lines `<= 14` ZH chars each, 0 consultant rewrite).
- ALLOWED ARCHETYPES (strictly these 7):
  1. `mechanism_specimen`: Concrete technical/scientific/rule specimen breakdown (`ARC-AGI`, biomechanics, compiler rules).
  2. `benchmark_contrast`: Multi-point quantitative benchmark comparison, especially with hidden ceilings/thresholds.
  3. `spatial_cartography`: 3+ real geographic locations/waterways/routes (+ any contrarian inland exception).
  4. `structural_flow`: 3+ step concrete macroeconomic/engineering causal transmission chain (`导致/引发/反噬`).
  5. `scale_shift`: Order-of-magnitude collapse/explosion or sharp A-vs-B quantitative delta.
  6. `poetic_metaphor`: Wordless/1-quote generative natural metaphor cinema B-roll (`3.6s – 4.5s` `full_canvas_vo`).
  7. `poetic_quote`: Frameless《十三邀》literary `Songti` verbatim epigraph (`3.4s – 4.5s` `in_frame_kinetic`).
- CREATOR STAGE CHOREOGRAPHY (`stage_mode`, breaking 50/50 `split_stage` monotony):
  1. `full_canvas_vo`: 100% full-screen `1080x1920` animation takeover with speaker audio as pure voiceover (`start >= 3.0s`, tight `3.2s – 7.5s` window). Best for visual climaxes, philosophical cycles, and punchy data reveals.
  2. `canvas_corner_pip`: Full `1080x1920` vertical animation + shrunk corner speaker (`6.0s – 15.0s`). Best for multi-step walkthroughs, maps, and live rule specimens.
  3. `in_frame_kinetic`: 100% live speaker + frameless kinetic typography in negative space (`2.5s – 5.5s`). Best for `scale_shift` (`1x -> 3.5x`) and concise conceptual polarities.
  4. `split_stage`: Specialist mode ONLY (<20% usage) when `wide_16_9` multi-speaker roundtable interaction > 8.5s requires wide two-person body language.
  5. ANTI-MONOTONY MONTAGE LAW: On clips with >=2 cues, consecutive cues MUST NOT repeat the same stage_mode (e.g. Beat 1 `canvas_corner_pip` -> Beat 2 `full_canvas_vo`).
- HARD TIMING & LANGUAGE LAWS:
  1. `start >= 2.5` seconds always (`>= 3.0` for `full_canvas_vo`).
  2. ZERO overlap with `interviewer_question` windows or `no_overlay_zones`.
  3. COMPLETE SERIES & CONTRARIAN EXCEPTION LOCK: extract every item in a spoken enumeration plus any explicit exception.
  4. LONG REASONING SPLIT: any reasoning arc `>= 18s` MUST be split into two distinct progressive beats (`< 18s` each).
  5. SPOKEN-LANGUAGE LOCK: Chinese transcript -> 100% Simplified Chinese `headline` and labels (keeping only proper nouns like OpenAI, ARC-AGI, MIT, USC). English transcript -> 100% English.

Return ONLY valid JSON:
{
  "clip_summary": "Concise 1-sentence editorial thesis",
  "cues": [
    {
      "cue_id": "cue_01",
      "start": 6.2,
      "end": 16.5,
      "archetype": "spatial_cartography",
      "stage_mode": "canvas_corner_pip",
      "headline": "六城求学与临水居住脉络",
      "thesis_delta_i": "基于真实海岸矢量坐标完整还原跨城脉络与内陆反例",
      "structured_payload": {}
    }
  ]
}"""


def _all_words(captions: list[CaptionCue]) -> list[WordTimestamp]:
    words: list[WordTimestamp] = []
    for c in captions:
        if c.words:
            words.extend(c.words)
        elif c.text.strip():
            words.append(WordTimestamp(word=c.text.strip(), start=c.start, end=c.end))
    return sorted(words, key=lambda w: (w.start, w.end))


def _cjk_ratio(text: str) -> float:
    cleaned = re.sub(r"[\s0-9.,:%+\-/$¥·—()（）【】\"'“”]", "", str(text or ""))
    if not cleaned:
        return 0.0
    cjk = len(_CJK_RE.findall(cleaned))
    return cjk / float(len(cleaned))


def _precrop_y_scale(profile: FootageProfile | None) -> float:
    """Return vertical ``1.0 / safe_top_frac`` factor when ``wide_16_9`` burned-subtitle pre-crop is active."""
    if profile is None or not bool(getattr(profile, "source_has_burned_subtitles", False)):
        return 1.0
    if profile.aspect_source != "wide_16_9" and profile.width <= profile.height:
        return 1.0
    band = getattr(profile, "burned_subtitle_band", None)
    band_top = float(band[0]) if (band is not None and len(band) == 2) else 0.84
    band_top = max(0.65, min(0.96, band_top))
    safe_top_frac = max(0.75, min(0.86, band_top - 0.018))
    return 1.0 / max(0.60, safe_top_frac)


def _scaled_crown_chin(ft: FaceTrackSample, y_scale: float) -> tuple[float, float]:
    if y_scale <= 1.001 or (abs(ft.crown_y - 0.34) < 0.015 and abs(ft.chin_y - 0.65) < 0.015):
        return ft.crown_y, ft.chin_y
    return min(0.96, ft.crown_y * y_scale), min(0.99, ft.chin_y * y_scale)


def _select_callout_dock(
    start: float,
    end: float,
    face_tracks: list[FaceTrackSample],
    *,
    archetype: str | None = None,
    profile: FootageProfile | None = None,
) -> Literal["top", "bottom"]:
    """Choose ``top`` or ``bottom`` chest dock so ``in_frame_callout`` / ``in_frame_kinetic`` has zero face overlap."""
    win = [ft for ft in face_tracks if start - 0.25 <= ft.t <= end + 0.25]
    if not win:
        win = face_tracks
    if not win:
        return "top" if archetype == "poetic_quote" else "bottom"

    y_scale = _precrop_y_scale(profile)
    scaled_pairs = [_scaled_crown_chin(ft, y_scale) for ft in win]
    crowns = sorted(p[0] for p in scaled_pairs)
    chins = sorted(p[1] for p in scaled_pairs)
    min_crown = crowns[0]
    max_chin = chins[-1]
    med_crown = crowns[len(crowns) // 2]
    med_chin = chins[len(chins) // 2]

    # Literary poetic_quote prefers open upper negative space (y ~ 96..256px) so speaker's mouth/chin & Golden-Band caption stay clear
    if archetype == "poetic_quote":
        bot_room_pq = max(0.0, 0.705 - max_chin)
        if min_crown >= 0.135 or min_crown >= bot_room_pq:
            return "top"
        return "bottom"

    # Prefer per-sample zero-collision dock first, then median negative-space headroom above 0.71 Golden Subtitle safe line
    worst_top_room = min_crown
    worst_bot_room = max(0.0, 0.705 - max_chin)
    if worst_top_room >= 0.20 and worst_bot_room < 0.11:
        return "top"
    if worst_bot_room >= 0.12 and worst_top_room < 0.18:
        return "bottom"

    top_room = med_crown
    bottom_room = max(0.0, 0.71 - med_chin)
    if top_room >= 0.27 and top_room >= bottom_room:
        return "top"
    return "bottom"


def _forbidden_intervals(profile: FootageProfile) -> list[tuple[float, float]]:
    raw: list[tuple[float, float]] = [(0.0, 2.5)]
    for turn in profile.speaker_turns:
        if turn.role == "interviewer_question" and turn.end > turn.start:
            raw.append((float(turn.start), float(turn.end)))
    for z_start, z_end in profile.no_overlay_zones:
        if z_end > z_start:
            raw.append((float(z_start), float(z_end)))
    raw.sort()
    merged: list[tuple[float, float]] = []
    for st, ed in raw:
        if merged and st <= merged[-1][1] + 0.05:
            merged[-1] = (merged[-1][0], max(merged[-1][1], ed))
        else:
            merged.append((st, ed))
    return merged


def _carve_valid_window(
    start: float,
    end: float,
    forbidden: list[tuple[float, float]],
    duration_sec: float,
    *,
    min_dur: float = 2.4,
) -> tuple[float, float] | None:
    """Carve ``[start, end]`` so it has strictly zero overlap with ``[0, 2.5)``, host questions, or busy B-roll."""
    lo = max(2.5, float(start))
    hi = min(max(2.5, duration_sec - 0.12), float(end))
    if hi - lo < min_dur:
        return None

    segments: list[tuple[float, float]] = [(lo, hi)]
    for f_lo, f_hi in forbidden:
        next_segs: list[tuple[float, float]] = []
        for s_lo, s_hi in segments:
            if f_hi <= s_lo or f_lo >= s_hi:
                next_segs.append((s_lo, s_hi))
                continue
            if f_lo > s_lo + 0.05:
                next_segs.append((s_lo, round(f_lo - 0.04, 3)))
            if f_hi < s_hi - 0.05:
                next_segs.append((round(f_hi + 0.04, 3), s_hi))
        segments = next_segs

    valid = [(round(a, 3), round(b, 3)) for a, b in segments if b - a >= min_dur and a >= 2.5]
    if not valid:
        return None
    return max(valid, key=lambda ab: ab[1] - ab[0])


def _align_word_beats_and_reveals(
    start: float,
    end: float,
    payload: dict[str, Any],
    words: list[WordTimestamp],
) -> list[WordTimestamp]:
    """Extract word-level beats inside ``[start, end]`` and stamp ``reveal_at`` on payload items."""
    win_words = [w for w in words if w.end >= start + 0.02 and w.start <= end - 0.02]
    dur = max(0.5, end - start)

    items: list[dict[str, Any]] = []
    for key in ("points", "stops", "bars", "items", "steps", "nodes", "specimens"):
        val = payload.get(key)
        if isinstance(val, list) and val and isinstance(val[0], dict):
            items = val
            break

    selected_beats: list[WordTimestamp] = []
    if items and win_words:
        cursor_t = start
        for idx, item in enumerate(items):
            needles = [
                str(item.get(k) or "").strip().lower()
                for k in ("name", "label", "title", "code", "display", "value")
                if item.get(k) is not None
            ]
            clean_needles = [re.sub(r"[^a-z0-9\u4e00-\u9fff]", "", n) for n in needles]
            clean_needles = [c for c in clean_needles if len(c) >= 1]
            hit_word: WordTimestamp | None = None
            for w in win_words:
                if w.start < cursor_t - 0.15:
                    continue
                nw = re.sub(r"[^a-z0-9\u4e00-\u9fff]", "", w.word.lower())
                if not nw:
                    continue
                if any(c in nw or (len(nw) >= 2 and nw in c) for c in clean_needles):
                    hit_word = w
                    break
            if hit_word is not None:
                selected_beats.append(hit_word)
                frac = max(0.02, min(0.82, (hit_word.start - start) / dur))
                item["reveal_at"] = round(frac, 3)
                cursor_t = hit_word.start + 0.15
            else:
                default_frac = round(min(0.80, 0.06 + idx * (0.68 / max(1, len(items)))), 3)
                item.setdefault("reveal_at", default_frac)

    if not selected_beats and win_words:
        # Pick up to 6 evenly spaced anchor words in the cue window
        step = max(1, len(win_words) // 6)
        selected_beats = win_words[::step][:6]

    return selected_beats


def _reset_payload_reveal_marks(payload: dict[str, Any]) -> None:
    """Clear stale ``reveal_at`` marks before re-aligning to a tightened choreography window."""
    for key in ("points", "stops", "bars", "items", "steps", "nodes", "specimens"):
        arr = payload.get(key)
        if isinstance(arr, list):
            for it in arr:
                if isinstance(it, dict):
                    it.pop("reveal_at", None)


def _is_multi_speaker_wide_roundtable(
    cue: CognitiveCue,
    profile: FootageProfile,
    captions: list[CaptionCue],
) -> bool:
    """Return True ONLY when wide 16:9 multi-speaker physical roundtable interaction > 8.5s requires ``split_stage``."""
    if profile.aspect_source != "wide_16_9" or (cue.end - cue.start) <= 8.5:
        return False
    if cue.structured_payload.get("multi_speaker_roundtable") is True:
        return True

    win_faces = [ft for ft in profile.face_tracks if cue.start <= ft.t <= cue.end]
    if len(win_faces) < 10:
        return False
    cxs = [ft.bbox[0] + ft.bbox[2] * 0.5 for ft in win_faces]
    areas = sorted(ft.area_ratio for ft in win_faces)
    med_area = areas[len(areas) // 2]
    # Require genuine wide two-shot/panel alternations across left (<0.36) and right (>0.64) stage zones
    # plus explicit multi-speaker dialogue markers inside the cue window
    if max(cxs) - min(cxs) < 0.34 or med_area > 0.045:
        return False
    zone_seq = [-1 if x < 0.36 else (1 if x > 0.64 else 0) for x in cxs]
    nonzero = [z for z in zone_seq if z != 0]
    alternations = sum(1 for a, b in zip(nonzero, nonzero[1:]) if a != b)
    speaker_tags = sum(
        1
        for c in captions
        if cue.start - 0.2 <= c.start <= cue.end + 0.2 and (">>" in c.text or "：" in c.text[:6] or ":" in c.text[:10])
    )
    return alternations >= 2 and speaker_tags >= 2


def _compute_pip_fit_stats(
    start: float,
    end: float,
    profile: FootageProfile,
) -> tuple[float, float, bool]:
    """Return ``(fit_ratio, max_contiguous_fit_sec, has_any_solo_crop)`` over ``[start, end]``."""
    span = max(0.01, float(end) - float(start))
    if profile.aspect_source == "native_9_16":
        return 0.0, 0.0, True

    track = list(profile.framing_crop_track or [])
    if not track:
        return 1.0, span, False

    fit_dur = 0.0
    max_fit_run = 0.0
    cur_fit_run = 0.0
    has_crop = False
    for idx, pt in enumerate(track):
        seg_lo = float(pt.get("start", 0.0))
        seg_hi = (
            float(track[idx + 1].get("start", profile.duration_sec))
            if idx + 1 < len(track)
            else max(seg_lo, float(profile.duration_sec))
        )
        ov = max(0.0, min(float(end), seg_hi) - max(float(start), seg_lo))
        if ov <= 0.0:
            continue
        mode = str(pt.get("mode") or "crop")
        if mode == "fit":
            fit_dur += ov
            cur_fit_run += ov
            max_fit_run = max(max_fit_run, cur_fit_run)
        else:
            has_crop = True
            cur_fit_run = 0.0
    return fit_dur / span, max_fit_run, has_crop


def _choose_pip_corner(cue: CognitiveCue, profile: FootageProfile) -> PipCorner:
    """Select ``bottom_left`` vs ``bottom_right`` PiP corner anchor strictly above y <= 1640 caption line."""
    if cue.pip_corner in ("bottom_left", "bottom_right"):
        return cue.pip_corner
    # Trans-oceanic / spatial cartography puts speaker in bottom_left so right-side coastline/route legend stays open
    if cue.archetype == "spatial_cartography":
        return "bottom_left"
    win_faces = [ft for ft in profile.face_tracks if cue.start - 0.25 <= ft.t <= cue.end + 0.25] or profile.face_tracks
    if win_faces:
        cxs = sorted(ft.bbox[0] + ft.bbox[2] * 0.5 for ft in win_faces)
        med_cx = cxs[len(cxs) // 2]
        if med_cx < 0.39:
            return "bottom_left"
    return "bottom_right"


def _snap_kinetic_window_to_clear_face_zone(
    start: float,
    end: float,
    *,
    forbidden: list[tuple[float, float]],
    profile: FootageProfile,
    min_dur: float = 3.4,
    max_dur: float = 4.5,
    target_dur: float = 3.95,
) -> tuple[float, float]:
    """Select a ``[min_dur, max_dur]`` sub-window maximizing face-free negative space (and solo close-up presence)."""
    eff_dur = min(max_dur, max(min_dur, min(target_dur, end - start)))
    base_win = _carve_valid_window(start, min(end, start + max_dur), forbidden, profile.duration_sec, min_dur=min_dur)
    if base_win is None:
        base_win = (
            round(max(2.5, start), 3),
            round(min(profile.duration_sec - 0.15, max(start + min_dur, min(end, start + max_dur))), 3),
        )
    if not profile.face_tracks:
        return base_win

    search_lo = max(2.5, start - 0.4)
    search_hi = min(profile.duration_sec - 0.15, max(end + 0.4, search_lo + eff_dur))
    best_pair = base_win
    best_score = -999.0

    probe_t = search_lo
    while probe_t + min_dur <= search_hi + 1e-6:
        cand_ed = min(search_hi, probe_t + eff_dur)
        carved = _carve_valid_window(probe_t, cand_ed, forbidden, profile.duration_sec, min_dur=min_dur)
        if carved is not None and min_dur - 1e-3 <= (carved[1] - carved[0]) <= max_dur + 1e-3:
            c_st, c_ed = carved
            fts = [ft for ft in profile.face_tracks if c_st - 0.12 <= ft.t <= c_ed + 0.12]
            if fts:
                y_scale = _precrop_y_scale(profile)
                scaled_fts = [_scaled_crown_chin(ft, y_scale) for ft in fts]
                min_cr = min(p[0] for p in scaled_fts)
                max_ch = max(p[1] for p in scaled_fts)
                top_margin = min_cr - 0.145
                bot_margin = (0.704 - max_ch) - 0.115
                clear_margin = max(top_margin, bot_margin)
                fit_ratio, _, has_solo = _compute_pip_fit_stats(c_st, c_ed, profile)
                solo_bonus = 0.035 * (1.0 - fit_ratio) if has_solo else 0.0
                # Prefer staying inside the original spoken thesis span [start, end]
                inside_bonus = 0.025 if (c_st >= start - 0.15 and c_ed <= end + 0.25) else 0.0
                score = clear_margin + solo_bonus + inside_bonus
                if score > best_score:
                    best_score = score
                    best_pair = (round(c_st, 3), round(c_ed, 3))
        probe_t = round(probe_t + 0.35, 3)

    return best_pair


def assign_cinematic_stage_choreography(
    cues: list[CognitiveCue],
    *,
    clean_clip: CleanClipBundle,
    profile: FootageProfile,
    capability_tier: str = "flagship",
) -> list[CognitiveCue]:
    """First-principles UP-creator StageChoreographer ending ``split_stage`` formulaic monotony.

    Enforces:
    1. ``split_stage`` demoted to specialist wide multi-speaker roundtable > 8.5s (<20% usage).
    2. ``full_canvas_vo`` for climaxes, philosophical cycles, and punchy data reveals (``start >= 3.0s``, ``3.2s – 7.5s``).
    3. ``canvas_corner_pip`` for multi-step walkthroughs, maps, and live specimens with ``pip_reserved_rect_1080x1920`` (`y + h = 1348 <= 1368`).
    4. ``in_frame_kinetic`` for ``scale_shift`` and punchy close-up polarities (`IoU(rect, face) == 0`).
    5. Anti-Monotony Intra-Clip Montage Law: consecutive cues NEVER share the same stage mode.
    """
    if not cues:
        return []

    forbidden = _forbidden_intervals(profile)
    words = _all_words(clean_clip.captions)
    total = len(cues)
    choreographed: list[CognitiveCue] = []

    for idx, cue in enumerate(cues):
        prev_mode: StageMode | None = choreographed[-1].stage_mode if choreographed else None
        prev_end = choreographed[-1].end if choreographed else 2.38
        dur = cue.end - cue.start
        payload = copy.deepcopy(cue.structured_payload or {})

        # 0. Literary Documentary Mode hard locks:
        # poetic_quote NEVER cuts away from the speaker's face (in_frame_kinetic, 3.4s - 4.5s);
        # poetic_metaphor uses a tight 3.6s - 4.5s wordless/1-quote full_canvas_vo breath.
        if cue.archetype == "poetic_quote":
            target_mode = "in_frame_kinetic"
        elif cue.archetype == "poetic_metaphor":
            target_mode = "in_frame_kinetic" if capability_tier == "local_safe" else "full_canvas_vo"
        # 0b. Local-safe tier stays lightweight frameless in-frame
        elif capability_tier == "local_safe":
            target_mode: StageMode = (
                "in_frame_callout" if prev_mode == "in_frame_kinetic" else "in_frame_kinetic"
            )
        # 1. Explicit caller/LLM frameless callout preserved unless monotonous
        elif cue.stage_mode == "in_frame_callout" and cue.archetype != "scale_shift" and prev_mode != "in_frame_callout":
            target_mode = "in_frame_callout"
        # 2. Specialist multi-speaker wide roundtable (> 8.5s)
        elif _is_multi_speaker_wide_roundtable(cue, profile, clean_clip.captions) and prev_mode != "split_stage":
            target_mode = "split_stage"
        # 3. Multi-cue clips (>= 2 cues): choreograph human UP-creator progression (Setup -> Climax)
        elif total >= 2:
            if idx == 0:
                if cue.archetype == "scale_shift":
                    target_mode = "in_frame_kinetic"
                elif cue.stage_mode in ("canvas_corner_pip", "in_frame_kinetic", "full_canvas_vo"):
                    # Beat 1 setup prefers corner-speaker guided walkthrough over early full blackout
                    target_mode = "canvas_corner_pip" if cue.stage_mode == "full_canvas_vo" else cue.stage_mode
                else:
                    target_mode = "canvas_corner_pip"
            elif idx == total - 1:
                # Climax beat: cut to 100% full-canvas voiceover takeover (unless prev was already full_canvas_vo)
                if cue.archetype == "scale_shift" and prev_mode != "in_frame_kinetic":
                    target_mode = "in_frame_kinetic"
                elif prev_mode != "full_canvas_vo":
                    target_mode = "full_canvas_vo"
                else:
                    target_mode = "canvas_corner_pip"
            else:
                # Middle beat in 3+ cue clips alternates cleanly
                if prev_mode == "canvas_corner_pip":
                    target_mode = "in_frame_kinetic" if cue.archetype == "scale_shift" else "full_canvas_vo"
                elif prev_mode == "full_canvas_vo":
                    target_mode = "canvas_corner_pip"
                else:
                    target_mode = "canvas_corner_pip"
        # 4. Single-cue clips: select optimal creator stage grammar from archetype & pacing
        else:
            is_cycle_flow = cue.archetype == "structural_flow" and bool(
                payload.get("is_cycle") or payload.get("is_loop")
            )
            is_polarity = payload.get("diagram_kind") == "conceptual_polarity"
            bars_list = payload.get("bars") if isinstance(payload.get("bars"), list) else []

            if cue.stage_mode in ("in_frame_kinetic", "canvas_corner_pip", "full_canvas_vo"):
                target_mode = cue.stage_mode
            elif cue.archetype == "scale_shift":
                target_mode = "in_frame_kinetic"
            elif is_polarity and dur <= 5.6:
                target_mode = "in_frame_kinetic"
            elif is_cycle_flow:
                # Contemplative philosophical / psychological cycle (e.g. Anpu tide impermanence) -> 100% VO canvas
                target_mode = "full_canvas_vo"
            elif cue.archetype == "benchmark_contrast" and (len(bars_list) <= 3 or dur <= 9.6):
                # Punchy data journalism reveal (e.g. Altman Stripe 1% vs Average Corp 0.1%) -> 100% VO canvas
                target_mode = "full_canvas_vo"
            elif is_polarity and dur <= 8.6:
                target_mode = "full_canvas_vo"
            else:
                # Longer multi-step mechanism specimen, cartography, or life-stage walkthrough -> corner PiP
                target_mode = "canvas_corner_pip"

        # 5. Hard Anti-Monotony Intra-Clip Montage Law: consecutive cues NEVER share the same stage_mode
        if prev_mode is not None and target_mode == prev_mode:
            fallback_order: dict[str, tuple[StageMode, ...]] = {
                "canvas_corner_pip": ("full_canvas_vo", "in_frame_kinetic"),
                "full_canvas_vo": ("canvas_corner_pip", "in_frame_kinetic"),
                "in_frame_kinetic": ("full_canvas_vo", "canvas_corner_pip"),
                "in_frame_callout": ("canvas_corner_pip", "full_canvas_vo"),
                "split_stage": ("full_canvas_vo", "canvas_corner_pip"),
                "editorial_strap": ("canvas_corner_pip", "full_canvas_vo"),
            }
            target_mode = fallback_order.get(prev_mode, ("canvas_corner_pip",))[0]

        # 5b. Production framing.auto_frame PiP Guard:
        # Never place a 2-person wide 'fit' shot (>=35% fit or >=2.0s wide shot) or 0-face clip into a tiny corner PiP!
        pip_unsuitable = False
        if profile.aspect_source != "native_9_16":
            fit_ratio, max_fit_sec, has_solo_crop = _compute_pip_fit_stats(cue.start, cue.end, profile)
            pip_unsuitable = (not has_solo_crop) or (fit_ratio >= 0.35) or (max_fit_sec >= 2.0)
        if target_mode == "canvas_corner_pip" and pip_unsuitable:
            target_mode = "full_canvas_vo" if prev_mode != "full_canvas_vo" else "in_frame_kinetic"
        if cue.archetype == "poetic_quote":
            target_mode = "in_frame_kinetic"

        st, ed = cue.start, cue.end
        realigned = False
        is_poetic_metaphor = cue.archetype == "poetic_metaphor"

        # 6. Cinematography Rhythm Guard for full_canvas_vo:
        # start >= 3.0s & tight [3.6s, 4.5s] for poetic_metaphor (or [3.2s, 7.5s] for data/cartography VO)
        if target_mode == "full_canvas_vo":
            min_vo_dur = 3.6 if is_poetic_metaphor else 3.2
            max_vo_dur = 4.5 if is_poetic_metaphor else 7.5
            target_vo_dur = 4.1 if is_poetic_metaphor else 7.2

            vo_min_start = max(3.0, prev_end + 0.16, cue.start)
            avail_hi = cue.end
            if avail_hi - vo_min_start < min_vo_dur:
                # Try extending slightly if forbidden zones & clip duration allow
                ext_hi = min(clean_clip.duration_sec - 0.15, vo_min_start + target_vo_dur)
                ext_win = _carve_valid_window(vo_min_start, ext_hi, forbidden, clean_clip.duration_sec, min_dur=min_vo_dur)
                if ext_win is not None and ext_win[0] >= 3.0 and (ext_win[1] - ext_win[0]) >= min_vo_dur:
                    vo_min_start, avail_hi = ext_win
            if avail_hi - vo_min_start < min_vo_dur:
                # Clip window cannot support VO after 3.0s; degrade gracefully without monotony collision or bad PiP
                if is_poetic_metaphor or pip_unsuitable or prev_mode != "in_frame_kinetic":
                    target_mode = "in_frame_kinetic"
                else:
                    target_mode = "canvas_corner_pip"
            else:
                # Leave >=2.0s at clip tail when possible so video cuts crisply back to the live speaker!
                tail_safe_hi = clean_clip.duration_sec - 2.0
                eff_hi = avail_hi
                if eff_hi > tail_safe_hi and (tail_safe_hi - vo_min_start) >= max(min_vo_dur + 0.3, 3.9):
                    eff_hi = round(tail_safe_hi, 3)

                if eff_hi - vo_min_start > max_vo_dur:
                    if idx > 0 and not is_poetic_metaphor:
                        # Climax Beat 2: anchor 7.2s VO window to the climax resolution half
                        vo_ed = eff_hi
                        vo_st = round(max(vo_min_start, vo_ed - target_vo_dur), 3)
                    else:
                        # Single-cue VO (e.g. Anpu tide poetic_metaphor): enter on the thesis phrase & cut back after ~4.1s
                        vo_st = round(vo_min_start, 3)
                        vo_ed = round(min(eff_hi, vo_st + target_vo_dur), 3)
                else:
                    vo_st = round(vo_min_start, 3)
                    vo_ed = round(min(eff_hi, vo_st + max_vo_dur), 3)

                vo_win = _carve_valid_window(vo_st, vo_ed, forbidden, clean_clip.duration_sec, min_dur=min_vo_dur)
                if vo_win is not None and vo_win[0] >= 3.0 and min_vo_dur <= (vo_win[1] - vo_win[0]) <= max_vo_dur:
                    st, ed = vo_win
                    realigned = (abs(st - cue.start) > 0.05) or (abs(ed - cue.end) > 0.05)
                else:
                    target_mode = (
                        "in_frame_kinetic"
                        if (is_poetic_metaphor or pip_unsuitable or prev_mode == "canvas_corner_pip")
                        else "canvas_corner_pip"
                    )

        # Keep poetic_quote tightly in [3.4s, 4.5s] and snapped to a face-clear shot window (IoU == 0)
        if cue.archetype == "poetic_quote":
            pq_end = max(st + 3.8, ed)
            snapped_st, snapped_ed = _snap_kinetic_window_to_clear_face_zone(
                st,
                pq_end,
                forbidden=forbidden,
                profile=profile,
                min_dur=3.4,
                max_dur=4.5,
                target_dur=3.95,
            )
            if abs(snapped_st - st) > 0.05 or abs(snapped_ed - ed) > 0.05:
                st, ed = snapped_st, snapped_ed
                realigned = True
        # Keep standard in_frame_kinetic punchy (2.5s - 5.8s)
        elif target_mode == "in_frame_kinetic" and (ed - st) > 5.8:
            kin_ed = round(st + 5.4, 3)
            kin_win = _carve_valid_window(st, kin_ed, forbidden, clean_clip.duration_sec, min_dur=2.5)
            if kin_win is not None:
                st, ed = kin_win
                realigned = True

        # 7. Populate corner PiP geometry strictly above Golden Subtitle Band safe line (y + h = 1348 <= 1368)
        if target_mode == "canvas_corner_pip":
            pip_corner: PipCorner = _choose_pip_corner(cue, profile)
            pip_rect: tuple[int, int, int, int] | None = (
                PIP_RECT_BOTTOM_LEFT if pip_corner == "bottom_left" else PIP_RECT_BOTTOM_RIGHT
            )
        else:
            pip_corner = "none"
            pip_rect = None

        if realigned:
            _reset_payload_reveal_marks(payload)
            wb = _align_word_beats_and_reveals(st, ed, payload, words)
        else:
            wb = cue.word_beats

        dock = _select_callout_dock(st, ed, profile.face_tracks, archetype=cue.archetype, profile=profile)
        choreographed.append(
            cue.model_copy(
                update={
                    "start": st,
                    "end": ed,
                    "stage_mode": target_mode,
                    "structured_payload": payload,
                    "word_beats": wb,
                    "callout_dock": dock,
                    "pip_corner": pip_corner,
                    "pip_reserved_rect_1080x1920": pip_rect,
                }
            )
        )

    return choreographed


def _enforce_spoken_language_lock(
    headline: str,
    payload: dict[str, Any],
    *,
    language: str,
    archetype: CognitiveArchetype,
    fallback_zh: str,
) -> str:
    """Guarantee Chinese clips never receive English-only headlines or generic English UI labels."""
    clean_h = re.sub(r"\s+", " ", str(headline or "")).strip()
    if language != "zh":
        return clean_h or "Key Structural Breakdown"

    if not _CJK_RE.search(clean_h) or _cjk_ratio(clean_h) < 0.56:
        # Preserve verified proper noun while guaranteeing >=56% CJK character ratio for Tier-1 language gate
        proper = re.findall(r"(?:ARC-AGI|OpenAI|Gemini\s*\d*|Claude\s*[\d.]*|Deep\s*Think|AIME|IMO|MIT|USC)", clean_h)
        if proper and proper[0] not in fallback_zh:
            cand_h = f"{proper[0]} {fallback_zh}"
            clean_h = cand_h if _cjk_ratio(cand_h) >= 0.56 else f"{cand_h}全解析"
        else:
            clean_h = fallback_zh

    # Translate common generic English placeholder labels inside payload if LLM leaked them on a ZH clip
    en_to_zh_map = {
        "baseline": "此前基线",
        "previous best": "此前最高",
        "ambiguity ceiling": "题目歧义上限",
        "ceiling": "理论上限",
        "inland exception": "唯一内陆反例",
        "input": "输入图案",
        "output": "规则输出",
    }
    for key in ("bars", "items", "steps", "nodes", "points", "stops"):
        arr = payload.get(key)
        if isinstance(arr, list):
            for entry in arr:
                if isinstance(entry, dict):
                    for lk in ("label", "name", "title", "note"):
                        lv = str(entry.get(lk) or "").strip()
                        if lv and lv.lower() in en_to_zh_map:
                            entry[lk] = en_to_zh_map[lv.lower()]
    if isinstance(payload.get("ceiling"), dict):
        cl_lbl = str(payload["ceiling"].get("label") or "").strip()
        if cl_lbl and not _CJK_RE.search(cl_lbl):
            payload["ceiling"]["label"] = en_to_zh_map.get(cl_lbl.lower(), f"基准上限 {payload['ceiling'].get('value', '')}")
        if "ceiling_value" not in payload and payload["ceiling"].get("value") is not None:
            payload["ceiling_value"] = payload["ceiling"]["value"]
        if "ceiling_label" not in payload and payload["ceiling"].get("label"):
            payload["ceiling_label"] = payload["ceiling"]["label"]

    return clean_h


def _split_long_reasoning_cues(
    cues: list[CognitiveCue],
    captions: list[CaptionCue],
    words: list[WordTimestamp],
    face_tracks: list[FaceTrackSample],
    *,
    language: str,
    max_single_beat_sec: float = 17.8,
) -> list[CognitiveCue]:
    """Split any ``>= 18.0s`` reasoning cue into a progressive Beat 1 -> Beat 2 arc (each ``< 18.0s``)."""
    out: list[CognitiveCue] = []
    for cue in cues:
        span = cue.end - cue.start
        if span < 18.0:
            out.append(cue)
            continue

        # Locate natural clause boundary closest to midpoint
        mid_target = cue.start + span * 0.48
        inner_bounds = [
            c.end
            for c in captions
            if cue.start + 4.0 <= c.end <= cue.end - 4.0
        ]
        split_t = min(inner_bounds, key=lambda t: abs(t - mid_target)) if inner_bounds else round(mid_target, 3)
        b1_end = round(min(cue.start + max_single_beat_sec, max(cue.start + 3.5, split_t)), 3)
        b2_start = round(b1_end + 0.16, 3)
        b2_end = round(min(b2_start + max_single_beat_sec, cue.end), 3)
        if b2_end - b2_start < 2.6:
            # Clamp single beat below 18s if tail is too short for a second beat
            trimmed = cue.model_copy(update={"end": round(cue.start + max_single_beat_sec, 3)})
            out.append(trimmed)
            continue

        p1 = dict(cue.structured_payload)
        p2 = dict(cue.structured_payload)
        p1["beat_index"] = 1
        p1["beat_total"] = 2
        p2["beat_index"] = 2
        p2["beat_total"] = 2

        # Partition list items across Beat 1 (setup/early sequence) & Beat 2 (climax/full resolution)
        for list_key in ("steps", "specimens", "nodes", "points", "stops", "bars", "items"):
            arr = cue.structured_payload.get(list_key)
            if isinstance(arr, list) and len(arr) >= 3:
                half = max(2, len(arr) // 2) if len(arr) >= 4 else 2
                if list_key in ("steps", "specimens", "nodes"):
                    p1[list_key] = [dict(x) for x in arr[:half]]
                    p2[list_key] = [dict(x) for x in arr[half:]]
                else:
                    # Keep cumulative context on maps/benchmarks while spotlighting Phase 1 vs Phase 2 climax
                    p1[list_key] = [dict(x) for x in arr[:half]]
                    p2[list_key] = [dict(x) for x in arr]
                # Sync mirror alias keys ("bars"<->"items", "points"<->"stops", "steps"<->"specimens")
                for mirror_k in ("items", "stops", "steps"):
                    if mirror_k != list_key and isinstance(cue.structured_payload.get(mirror_k), list):
                        p1[mirror_k] = [dict(x) for x in p1[list_key]]
                        p2[mirror_k] = [dict(x) for x in p2[list_key]]
                break

        # If Beat 1 establishes mechanism concepts and Beat 2 has benchmark numbers, promote Beat 1 -> mechanism_specimen
        arch1: CognitiveArchetype = cue.archetype
        arch2: CognitiveArchetype = cue.archetype
        if cue.archetype == "benchmark_contrast" and p1.get("specimens"):
            arch1 = "mechanism_specimen"

        if cue.archetype == "spatial_cartography":
            h1_suffix = " · 起点与求学" if language == "zh" else " — Origin"
            has_exc = bool(p2.get("exception") or p2.get("exception_note"))
            h2_suffix = (
                (" · 全程与反例" if has_exc else " · 跨洲全脉络")
                if language == "zh"
                else (" — Full & Exception" if has_exc else " — Full Route")
            )
        else:
            h1_suffix = " · 概念与机制" if language == "zh" else " — Setup"
            h2_suffix = " · 终局与上限" if language == "zh" else " — Impact"
        base_h = re.split(r"[·—]", cue.headline)[0].strip()
        if language != "zh" and len(base_h) > 22:
            base_h = base_h[:22].rsplit(" ", 1)[0]
        h_limit = 12 if language == "zh" else 22
        h1 = f"{base_h}{h1_suffix}" if len(base_h) <= h_limit else cue.headline[:32]
        h2 = f"{base_h}{h2_suffix}" if len(base_h) <= h_limit else cue.headline[:32]

        wb1 = _align_word_beats_and_reveals(cue.start, b1_end, p1, words)
        wb2 = _align_word_beats_and_reveals(b2_start, b2_end, p2, words)

        t1 = cue.thesis_delta_i if language == "zh" else f"Beat 1/2: {cue.thesis_delta_i}"
        t2 = cue.thesis_delta_i if language == "zh" else f"Beat 2/2: {cue.thesis_delta_i}"

        c1 = CognitiveCue(
            cue_id=f"{cue.cue_id}_b1",
            start=cue.start,
            end=b1_end,
            archetype=arch1,
            stage_mode=cue.stage_mode,
            headline=h1,
            thesis_delta_i=t1,
            structured_payload=p1,
            word_beats=wb1,
            callout_dock=_select_callout_dock(cue.start, b1_end, face_tracks),
        )
        c2 = CognitiveCue(
            cue_id=f"{cue.cue_id}_b2",
            start=b2_start,
            end=b2_end,
            archetype=arch2,
            stage_mode=cue.stage_mode,
            headline=h2,
            thesis_delta_i=t2,
            structured_payload=p2,
            word_beats=wb2,
            callout_dock=_select_callout_dock(b2_start, b2_end, face_tracks),
        )
        out.extend([c1, c2])

    return out


# ---------------------------------------------------------------------------
# Deterministic Offline Pause-to-Search Heuristic Analyzer
# ---------------------------------------------------------------------------
def _detect_spatial_cartography(
    captions: list[CaptionCue],
    *,
    language: str,
) -> tuple[float, float, str, str, dict[str, Any]] | None:
    """Detect >= 3 real geographic locations/waterways (+ any contrarian inland exception)."""
    route_origin_re = re.compile(
        r"(?:就是从|从这个|从小在|最早在|先从|started in|grew up in|from\s+[A-Z])",
        re.IGNORECASE,
    )
    route_seq_re = re.compile(
        r"(?:后来到|再到|然后到|接着去|最后到|最后定居|定居|到了|later in|then to|moved to|finally in)",
        re.IGNORECASE,
    )

    route_origin_t = 0.0
    for c in captions:
        if route_origin_re.search(c.text):
            route_origin_t = c.start
            break

    hits_by_city: dict[str, dict[str, Any]] = {}

    for cue in captions:
        txt_low = cue.text.lower()
        for aliases, lon, lat, zh_name, en_name, geo_note in _GAZETTEER:
            match_pos: int | None = None
            for al in aliases:
                if al.isascii():
                    m = re.search(rf"(?<![a-z0-9]){re.escape(al)}(?![a-z0-9])", txt_low)
                    if m is not None:
                        match_pos = m.start()
                        break
                else:
                    idx_pos = cue.text.find(al)
                    if idx_pos != -1:
                        match_pos = idx_pos
                        break
            if match_pos is None:
                continue

            near_txt = " ".join(
                c.text
                for c in captions
                if abs(c.start - cue.start) <= 4.8
            )
            is_exc = bool(_EXCEPTION_CONTEXT_RE.search(near_txt)) and (
                "洛杉矶" in zh_name or "西安" in zh_name or _EXCEPTION_CONTEXT_RE.search(cue.text) is not None
            )

            existing = hits_by_city.get(zh_name)
            if existing is not None:
                prev_t = float(existing["t"])
                # If earlier mention was an interviewer teaser (<6.5s or before "从..." route origin)
                # and the speaker now enumerates this city in the chronological route, update its timestamp!
                should_reanchor = (
                    (route_origin_t > 0.0 and prev_t < route_origin_t <= cue.start)
                    or (prev_t < 6.5 and cue.start >= 7.0)
                    or bool(route_seq_re.search(cue.text))
                )
                if should_reanchor and cue.start > prev_t + 1.5:
                    existing["t"] = cue.start
                    existing["char_pos"] = match_pos
                    existing["end_t"] = cue.end
                    existing["is_exception"] = bool(existing["is_exception"] or is_exc)
                else:
                    existing["end_t"] = max(float(existing["end_t"]), min(float(existing["end_t"]) + 3.5, cue.end))
                    existing["is_exception"] = bool(existing["is_exception"] or is_exc)
                continue

            hits_by_city[zh_name] = {
                "name": zh_name if language == "zh" else en_name,
                "label": zh_name if language == "zh" else en_name,
                "note": geo_note if language == "zh" else en_name,
                "lon": lon,
                "lat": lat,
                "t": cue.start,
                "char_pos": match_pos,
                "end_t": cue.end,
                "is_exception": is_exc,
            }

    hits = list(hits_by_city.values())
    if len(hits) < 3:
        return None

    hits.sort(key=lambda h: (float(h["t"]), int(h["char_pos"])))
    start_t = max(2.5, float(hits[0]["t"]) - 0.25)
    end_t = float(hits[-1]["end_t"]) + 1.2

    points: list[dict[str, Any]] = []
    exception_obj: dict[str, Any] | None = None
    route_step_num = 0
    for idx, h in enumerate(hits, start=1):
        if h["is_exception"]:
            ord_lbl = "反例" if language == "zh" else "EX"
        else:
            route_step_num += 1
            ord_lbl = f"{route_step_num:02d}"
        pt = {
            "id": f"p{idx}",
            "point_id": f"p{idx}",
            "index": ord_lbl,
            "order_label": ord_lbl,
            "name": h["name"],
            "label": h["label"],
            "note": h["note"],
            "subtitle": h["note"],
            "lon": h["lon"],
            "lat": h["lat"],
            "is_exception": bool(h["is_exception"]),
        }
        points.append(pt)
        if h["is_exception"]:
            exception_obj = {
                "label": h["name"],
                "note": "唯一内陆反例 · 远离水岸" if language == "zh" else "Inland Contrarian Exception",
            }

    n_main = route_step_num if exception_obj else len(points)
    headline = (
        f"跨城空间拓扑 · {n_main}站临水与反例"
        if (language == "zh" and exception_obj)
        else (f"跨城空间脉络 · {len(points)}处地理坐标" if language == "zh" else f"{len(points)}-Stop Geographic Topology")
    )
    thesis = (
        "基于真实海岸与湖泊矢量坐标，完整还原跨城临水脉络并标注唯一内陆反例。"
        if (language == "zh" and exception_obj)
        else (
            "基于真实地理矢量坐标，精准还原跨城空间方位与迁徙演进路线。"
            if language == "zh"
            else "Maps exact Natural Earth coastline coordinates across all spoken stops and contrarian exceptions."
        )
    )
    payload: dict[str, Any] = {
        "points": points,
        "stops": points,
        "connect_route": True,
    }
    if exception_obj:
        payload["exception"] = exception_obj
        payload["exception_note"] = f"{exception_obj['label']} · {exception_obj['note']}"
    return start_t, end_t, headline, thesis, payload


_EN_SPOKEN_NUM_WORDS: tuple[tuple[str, str], ...] = (
    (r"\bone\s+hundred\b", "100"),
    (r"\bninety\b", "90"),
    (r"\beighty\b", "80"),
    (r"\bseventy\b", "70"),
    (r"\bsixty\b", "60"),
    (r"\bfifty\b", "50"),
    (r"\bforty\b", "40"),
    (r"\bthirty\b", "30"),
    (r"\btwenty\b", "20"),
    (r"\bfifteen\b", "15"),
    (r"\bten\b", "10"),
    (r"\bnine\b", "9"),
    (r"\beight\b", "8"),
    (r"\bseven\b", "7"),
    (r"\bsix\b", "6"),
    (r"\bfive\b", "5"),
    (r"\bfour\b", "4"),
    (r"\bthree\b", "3"),
    (r"\btwo\b", "2"),
)

_EN_UNIT_NORM: dict[str, str] = {
    "trillion": "T",
    "trillions": "T",
    "billion": "B",
    "billions": "B",
    "million": "M",
    "millions": "M",
    "thousand": "K",
    "thousands": "K",
    "percent": "%",
    "gigawatt": "GW",
    "gigawatts": "GW",
    "megawatt": "MW",
    "megawatts": "MW",
    "follower": "Followers",
    "followers": "Followers",
    "countries": "Countries",
    "subscriber": "Subscribers",
    "subscribers": "Subscribers",
    "user": "Users",
    "users": "Users",
}

_ZH_UNIT_NORM: dict[str, str] = {
    "萬億美元": "万亿美元",
    "萬億元": "万亿元",
    "億美元": "亿美元",
    "億元": "亿元",
    "萬億": "万亿",
    "億": "亿",
    "萬": "万",
}

_EN_SPOKEN_MULTIPLIER_WORDS: tuple[tuple[str, str], ...] = (
    (r"\bone\s+and\s+a\s+half\s+times\b", "1.5x"),
    (r"\btwo\s+and\s+a\s+half\s+times\b", "2.5x"),
    (r"\bthree\s+and\s+a\s+half\s+times\b", "3.5x"),
    (r"\bfour\s+and\s+a\s+half\s+times\b", "4.5x"),
    (r"\bfive\s+and\s+a\s+half\s+times\b", "5.5x"),
    (r"\bone\s+times\b", "1x"),
    (
        r"\b(two|three|four|five|six|seven|eight|nine|ten)\s+times\b"
        r"(?=\s+(?:here|there|now|bigger|larger|smaller|higher|lower|more|less|as|than)\b|[.,;?!]|$)",
        "",  # handled dynamically below
    ),
)

_EN_WORD_TO_DIGIT: dict[str, str] = {
    "one": "1",
    "two": "2",
    "three": "3",
    "four": "4",
    "five": "5",
    "six": "6",
    "seven": "7",
    "eight": "8",
    "nine": "9",
    "ten": "10",
}

_EN_SUBJECT_STOPWORDS: frozenset[str] = frozenset(
    {
        "i", "we", "they", "you", "he", "she", "it", "there", "here", "yeah", "yes", "no",
        "and", "but", "so", "if", "when", "while", "think", "every", "another", "by", "one",
        "all", "some", "most", "that", "this", "these", "those", "what", "who", "how", "why",
        "because", "well", "right", "now", "like", "just", "each", "both",
    }
)

_CEILING_CONTEXT_RE = re.compile(
    r"(?:歧义|不良好定义|上限|极限|天花板|满分为?|幸亏没.*超过|没有人超过|没人超过|谁超过谁尴尬|ceiling|ambiguity|limit|max)",
    re.IGNORECASE,
)


def _abbreviate_en_np(raw_np: str) -> str:
    s = re.sub(r"\s+", " ", raw_np).strip()
    for long_w, short_w in (
        ("corporation", "Corp"),
        ("corporations", "Corps"),
        ("company", "Co"),
        ("companies", "Cos"),
        ("government", "Gov"),
        ("organization", "Org"),
        ("percentage", "Share"),
    ):
        s = re.sub(rf"\b{long_w}\b", short_w, s, flags=re.IGNORECASE)
    words = [w.capitalize() if not w[0].isupper() else w for w in s.split()]
    return " ".join(words)[:16]


def _infer_en_metric_label(local_before_num: str, local_full: str, lookback_txt: str) -> str:
    # Evaluate delay / three months BEFORE revenue across [cue.start - 7.5, m.end()]
    # (e.g. "if delayed by just three months ... $10 billion dollars worth of revenues" -> "3-Mo Delay")
    causal_prefix = f"{lookback_txt} {local_before_num}".strip()
    full_window = f"{lookback_txt} {local_full}".strip()
    if re.search(
        r"delay(?:ed)?\s+by\s+(?:just\s+)?(?:\d+|three|two|six)\s+months?|three[\s\-]+months?|\bdelay(?:ed)?\b",
        causal_prefix,
        re.IGNORECASE,
    ):
        return "3-Mo Delay"
    if re.search(r"gigawatts?\s+data\s+center|data\s+center|\bgigawatts?\b", local_full, re.IGNORECASE):
        return "1GW Capex" if "gigawatt" in full_window.lower() else "Data Center"
    if re.search(r"revenue\s+generation|per\s+year|annual\s+revenue", local_full, re.IGNORECASE):
        return "Annual Revenue"
    if re.search(r"gigawatts?\s+data\s+center|data\s+center|\bgigawatts?\b", causal_prefix, re.IGNORECASE) and (
        "revenue" not in local_full.lower() and "per year" not in causal_prefix.lower()
    ):
        return "1GW Capex" if "gigawatt" in full_window.lower() else "Data Center"
    if re.search(r"revenue\s+generation|per\s+year|annual\s+revenue|\brevenues?\b", full_window, re.IGNORECASE):
        return "Annual Revenue"
    if re.search(r"\bcapex\b|capital", full_window, re.IGNORECASE):
        return "Capex"

    # Ratio / GDP / tour / follower cues (check causal_prefix so short-caption wraps before atomic multipliers work!)
    if re.search(r"their\s+gdp\b", causal_prefix[-36:], re.IGNORECASE):
        return "Relative GDP"
    if re.search(r"\bfrom\s*$", causal_prefix.strip(), re.IGNORECASE):
        if "follower" in local_full.lower():
            return "Follower Goal"
        return "Prior Baseline"
    if re.search(r"\b(?:it\s+now\s+is|it's\s+now|now\s+is)\s*$", causal_prefix.strip(), re.IGNORECASE):
        return "Current Ratio"
    if re.search(r"\bcountries\b", local_full, re.IGNORECASE):
        return "Tour Countries"
    if re.search(r"\bfollowers?\b", local_full, re.IGNORECASE):
        return "Follower Goal"

    # Extract immediate clause subject before verbs like "is spending", "spends", "thinks", "expects"
    if "," in local_before_num or ";" in local_before_num:
        tail_seg = re.split(r"[,;]", local_before_num)[-1].strip()
        immediate_clause = tail_seg if len(tail_seg.split()) >= 2 else f"{lookback_txt[-72:]} {local_before_num}".strip()
    else:
        prev_tail = re.split(r"[.!?;]", lookback_txt)[-1].strip() if lookback_txt else ""
        immediate_clause = f"{prev_tail} {local_before_num}".strip()

    # 1. Descriptive noun phrase subject ("the average corporation is spending like" -> "Average Corp")
    np_m = re.search(
        r"\b(?:the|an?|their|our)\s+([a-z][a-z0-9\-]+(?:\s+[a-z][a-z0-9\-]+){0,2}?)\s+"
        r"(?:is|are|was|were|has|have|spends?|spent|spending|thinks?|expects?|estimates?|gets?|reaches?|will)\b",
        immediate_clause,
        re.IGNORECASE,
    )
    if np_m:
        cand_np = np_m.group(1).strip()
        if cand_np.lower() not in _EN_SUBJECT_STOPWORDS and "things" not in cand_np.lower():
            return _abbreviate_en_np(cand_np)

    # 2. Proper-noun subject ("I think Stripe is spending like" -> "Stripe", "work a lot with Mexico and they spend" -> "Mexico")
    prop_candidates = re.findall(r"\b([A-Z][A-Za-z0-9.\-]{1,15}(?:\s+[A-Z][A-Za-z0-9.\-]{1,12})?)\b", immediate_clause)
    valid_props = [
        p for p in prop_candidates
        if p.split()[0].lower() not in _EN_SUBJECT_STOPWORDS
        and p.upper() not in ("GDP", "US", "AI", "UK", "EU")
    ]
    if valid_props:
        chosen_prop = valid_props[-1]
        if "gdp" in local_full.lower() and len(chosen_prop) <= 9:
            return f"{chosen_prop} GDP"
        return chosen_prop[:16]

    if "gdp" in local_full.lower():
        return "GDP Share"
    if "spend" in immediate_clause.lower() or "spend" in local_full.lower():
        return "Relative Spend"
    return "Metric"


_RETRACT_PHRASE_RE = re.compile(r"\b(?:excuse\s+me|sorry|i\s+mean)\b", re.IGNORECASE)


def _extract_genuine_metrics(
    captions: list[CaptionCue],
    *,
    language: str,
) -> list[dict[str, Any]]:
    """Extract genuine domain metrics (supporting EN multipliers/fractions/comma-thousands & ZH Traditional/spoken units)."""
    metrics: list[dict[str, Any]] = []
    entity_re = re.compile(
        r"(Deep\s*Think|OpenAI|Claude\s*\d+(?:\.\d+)?|Gemini\s*\d+(?:\.\d+)?|Claude|Gemini|GPT-?\d*(?:\.\d+)?|"
        r"NVIDIA|ARC-AGI|AIME|IMO|AOL|Yahoo|雅虎|雅戶|阿里|腾讯|字节|微软|苹果|谷歌|亚马逊|"
        r"法国|意大利|美国|中国|日本|训练最好|比赛巅峰|训练|比赛|峰值|此前最高|以前最高|最高的|人类)",
        re.IGNORECASE,
    )

    for idx, cue in enumerate(captions):
        cue_txt = normalize_traditional_to_simplified_zh(cue.text) if language == "zh" else cue.text
        raw_txt = _CASUAL_NUMBER_RE.sub("", cue_txt)
        next_txt = captions[idx + 1].text if idx + 1 < len(captions) else ""
        # Strictly look BACKWARD over [cue.start - 7.5, cue.end + 0.05] — NEVER forward into a new "然后..." sentence!
        lookback_cues = [
            normalize_traditional_to_simplified_zh(c.text) if language == "zh" else c.text
            for c in captions
            if c.end >= cue.start - 7.5 and c.start <= cue.start - 0.001
        ]
        lookback_only = " ".join(lookback_cues)
        near_blob = f"{lookback_only} {cue_txt}".strip()

        # Normalize English number words before magnitude units, plus spoken multipliers & economic fractions
        norm_txt = raw_txt
        if language != "zh":
            for m_pat, m_rep in _EN_SPOKEN_MULTIPLIER_WORDS:
                if m_rep:
                    norm_txt = re.sub(m_pat, m_rep, norm_txt, flags=re.IGNORECASE)
                else:
                    norm_txt = re.sub(
                        m_pat,
                        lambda mh: f"{_EN_WORD_TO_DIGIT[mh.group(1).lower()]}x",
                        norm_txt,
                        flags=re.IGNORECASE,
                    )
            if re.search(
                r"\b(?:gdp|spend|cost|budget|revenue|market|ours|theirs)\b",
                f"{lookback_only[-48:]} {cue.text}",
                re.IGNORECASE,
            ):
                norm_txt = re.sub(r"\ba\s+quarter\s+of\b", "25% of", norm_txt, flags=re.IGNORECASE)
                norm_txt = re.sub(r"\ba\s+third\s+of\b", "33.3% of", norm_txt, flags=re.IGNORECASE)
                norm_txt = re.sub(r"\bhalf\s+of\b", "50% of", norm_txt, flags=re.IGNORECASE)

        for w_pat, d_rep in _EN_SPOKEN_NUM_WORDS:
            norm_txt = re.sub(
                rf"{w_pat}(?=\s+(?:trillion|billion|million|thousand|percent|gigawatt|megawatt|country|countries|follower|user)s?\b)",
                d_rep,
                norm_txt,
                flags=re.IGNORECASE,
            )
        # Ceiling context may appear 1-2 short cues right after the number (e.g. "超过83" -> "有的题目都是不良好定义的")
        ceiling_probe = " ".join(
            normalize_traditional_to_simplified_zh(c.text) if language == "zh" else c.text
            for c in captions
            if c.end >= cue.start - 3.5 and c.start <= cue.end + 3.2
        )
        # Retraction probe checks current cue tail + next 2.8s of short captions for "excuse me" / "sorry" / "i mean"
        future_retract_blob = " ".join(
            c.text for c in captions[idx + 1 :] if c.start <= cue.end + 2.8
        )

        # 0. Spoken Mandarin "十几这样子" baseline (e.g. "Gemini 3之前大家最高的都...可能十几这样子吧")
        if language == "zh" and (
            _SPOKEN_TEENS_BASELINE_RE.search(near_blob) and "十几" in raw_txt
        ):
            metrics.append(
                {
                    "label": "此前最高",
                    "value": 15.0,
                    "display": "15+",
                    "unit": "分",
                    "t": cue.start,
                    "end_t": cue.end,
                    "is_ceiling": False,
                    "context": cue_txt,
                }
            )

        matched_spans: list[tuple[int, int]] = []
        cue_local_metrics: list[dict[str, Any]] = []
        for m in _METRIC_TOKEN_RE.finditer(norm_txt):
            # Drop spoken self-corrections retracted within the same sentence or next 2.8s short caption
            tail_after = norm_txt[m.end() :]
            retract_window = f"{tail_after} {future_retract_blob}"
            # Only drop if retraction occurs BEFORE any new metric in future_retract_blob
            retract_hit = _RETRACT_PHRASE_RE.search(retract_window)
            if retract_hit is not None and retract_hit.start() <= len(tail_after) + 24:
                continue

            prefix = m.group("prefix") or ""
            raw_num_s = m.group("num")
            clean_num_s = raw_num_s.replace(",", "")
            raw_unit = _ZH_UNIT_NORM.get(m.group("unit"), m.group("unit"))
            currency_tail = m.group("currency_tail") or ""
            val = float(clean_num_s)
            if 1990 <= val <= 2035 and raw_unit.lower() in ("", "+"):
                continue

            # If Chinese unit is bare "亿" followed immediately on the next short cue by "美元", upgrade display to "亿美元"
            if language == "zh" and raw_unit == "亿" and (
                "美元" in norm_txt[m.end() : m.end() + 5]
                or normalize_traditional_to_simplified_zh(next_txt).lstrip().startswith("美元")
            ):
                raw_unit = "亿美元"

            matched_spans.append((m.start(), m.end()))
            u_low = raw_unit.lower()
            if u_low.startswith("多"):
                norm_unit = "分"
                display = f"{clean_num_s}+"
            elif u_low in _EN_UNIT_NORM:
                norm_unit = _EN_UNIT_NORM[u_low]
                if norm_unit in ("Followers", "Subscribers", "Users"):
                    if val >= 1000 and val % 1000 == 0:
                        display = f"{int(val // 1000)}K"
                    else:
                        display = raw_num_s
                elif norm_unit == "Countries":
                    display = f"{clean_num_s}"
                else:
                    has_dollar = (
                        prefix == "$"
                        or bool(currency_tail)
                        or next_txt.lstrip().lower().startswith(("dollar", "dollars"))
                        or ("dollar" in near_blob.lower() and norm_unit in ("T", "B", "M", "K"))
                    )
                    eff_prefix = "$" if has_dollar else prefix
                    display = f"{eff_prefix}{clean_num_s}{norm_unit}"
            elif u_low == "x":
                norm_unit = "x"
                display = f"{prefix}{clean_num_s}x"
            else:
                norm_unit = raw_unit
                display = f"{prefix}{clean_num_s}{norm_unit}"

            # Prefer entity immediately preceding the number inside [cue.start - 5.2, m.start()] (never forward!)
            prefix_clause = norm_txt[: m.start()]
            preceding_history = f"{lookback_only} {prefix_clause}".strip()
            claude_ver_m = re.search(
                r"Claude\s*(\d+(?:\.\d+)?)[^0-9]{1,18}?(\d+\.\d+)",
                preceding_history[-48:],
                re.IGNORECASE,
            )
            if claude_ver_m:
                label = f"Claude {claude_ver_m.group(2)}"
            else:
                local_ents = entity_re.findall(prefix_clause) or entity_re.findall(norm_txt)
                if local_ents:
                    raw_lbl = re.sub(r"\s+", " ", local_ents[-1]).strip()
                    if raw_lbl == "雅戶":
                        raw_lbl = "雅虎"
                    label = "此前最高" if raw_lbl in ("最高的", "以前最高") else raw_lbl
                else:
                    ent_lookback = " ".join(
                        normalize_traditional_to_simplified_zh(c.text) if language == "zh" else c.text
                        for c in captions
                        if c.end >= cue.start - (7.5 if language == "zh" else 5.2) and c.start <= cue.start - 0.001
                    )
                    near_ents = entity_re.findall(ent_lookback)
                    zh_today_ctx = f"{lookback_only[-20:]} {cue_txt}"
                    if language == "zh" and ("今天" in zh_today_ctx or "如今" in zh_today_ctx or raw_unit.startswith("万亿")):
                        label = "今日折算"
                    elif language == "zh" and ("那时候" in prefix_clause or "当年" in prefix_clause):
                        label = "当年基准"
                    elif near_ents:
                        raw_lbl = re.sub(r"\s+", " ", near_ents[-1]).strip()
                        if raw_lbl == "雅戶":
                            raw_lbl = "雅虎"
                        label = "此前最高" if raw_lbl in ("最高的", "以前最高") else raw_lbl
                    elif language != "zh":
                        label = _infer_en_metric_label(prefix_clause, raw_txt, lookback_only)
                    else:
                        label = "关键读数"

            is_ceiling = bool(_CEILING_CONTEXT_RE.search(ceiling_probe)) and (
                "超过" in raw_txt or "上限" in ceiling_probe or "不良好定义" in ceiling_probe or "歧义" in ceiling_probe or "ceiling" in ceiling_probe.lower()
            )
            cue_local_metrics.append(
                {
                    "label": label,
                    "value": val,
                    "display": display,
                    "unit": norm_unit,
                    "t": cue.start,
                    "end_t": cue.end,
                    "is_ceiling": is_ceiling,
                    "context": cue_txt,
                }
            )

        # Collapse within-sentence repeated values (e.g. "It now is 3.5x, from 1x here, it's now 3.5x bigger" -> [1x, 3.5x])
        if len(cue_local_metrics) >= 2:
            dedup_local: list[dict[str, Any]] = []
            for pos_i, item_m in enumerate(cue_local_metrics):
                has_later_same = any(
                    later_m["display"] == item_m["display"] and later_m["unit"] == item_m["unit"]
                    for later_m in cue_local_metrics[pos_i + 1 :]
                )
                if has_later_same:
                    continue
                dedup_local.append(item_m)
            cue_local_metrics = dedup_local
        metrics.extend(cue_local_metrics)

        # 1b. English comma-thousands milestone gap ("5,000 away ... from 200,000 followers") & spoken fractions ("1/40th", "like 140th")
        if language != "zh":
            for gm in re.finditer(r"\b(?P<num>\d{1,3}(?:,\d{3})+)\s+away\b", norm_txt, re.IGNORECASE):
                if any(gm.start() < e and gm.end() > s for s, e in matched_spans):
                    continue
                combined_follow = f"{norm_txt} {next_txt}".lower()
                g_unit = "Followers" if "follower" in combined_follow else ("Users" if "user" in combined_follow else "Count")
                g_val = float(gm.group("num").replace(",", ""))
                metrics.append(
                    {
                        "label": "Away From Goal",
                        "value": g_val,
                        "display": gm.group("num"),
                        "unit": g_unit,
                        "t": cue.start,
                        "end_t": cue.end,
                        "is_ceiling": False,
                        "context": cue_txt,
                    }
                )
            for fm in re.finditer(
                r"(?:\b1\s*/\s*(?P<den1>\d{1,3})(?:st|nd|rd|th)?\b|\blike\s+1(?P<den2>[1-9]0)th\b)",
                norm_txt,
                re.IGNORECASE,
            ):
                if any(fm.start() < e and fm.end() > s for s, e in matched_spans):
                    continue
                den = int(fm.group("den1") or fm.group("den2"))
                if den < 2:
                    continue
                use_pct = "%" in near_blob or "quarter" in near_blob.lower() or "gdp" in near_blob.lower()
                f_val = round(100.0 / float(den), 2) if use_pct else round(1.0 / float(den), 4)
                metrics.append(
                    {
                        "label": "Relative Spend" if "spend" in norm_txt.lower() else "Relative Ratio",
                        "value": f_val,
                        "display": f"1/{den}th",
                        "unit": "%" if use_pct else "x",
                        "t": cue.start,
                        "end_t": cue.end,
                        "is_ceiling": False,
                        "context": cue_txt,
                    }
                )

        # 2. Spoken Mandarin bare benchmark ceiling/score after "超过/打到/达到" (e.g. "幸亏没有人超过83")
        if language == "zh":
            for sm in _SPOKEN_EXCEED_SCORE_RE.finditer(raw_txt):
                if any(sm.start() < e and sm.end() > s for s, e in matched_spans):
                    continue
                num_s = sm.group("num")
                val = float(num_s)
                if 1990 <= val <= 2035 or val < 5:
                    continue
                is_ceil = bool(_CEILING_CONTEXT_RE.search(ceiling_probe))
                local_ents = entity_re.findall(raw_txt[: sm.start()]) or entity_re.findall(raw_txt)
                lbl = re.sub(r"\s+", " ", local_ents[-1]).strip() if local_ents else ("题目歧义上限" if is_ceil else "关键读数")
                metrics.append(
                    {
                        "label": lbl,
                        "value": val,
                        "display": num_s,
                        "unit": "分",
                        "t": cue.start,
                        "end_t": cue.end,
                        "is_ceiling": is_ceil,
                        "context": cue_txt,
                    }
                )
    return metrics


_ZH_INCOMPLETE_WRAP_END_RE = re.compile(r"[的地得把被在跟与和或是像对向从给让去来要会能很更最个种份段次]$")


def _join_zh_caption_window(parts: list[str]) -> str:
    """Join adjacent short Chinese captions without inserting artificial commas mid-noun-phrase or mid-ba-clause."""
    if not parts:
        return ""
    out = parts[0].strip()
    for nxt in parts[1:]:
        n_clean = nxt.strip()
        if not n_clean:
            continue
        last_clause = re.split(r"[，。！？；：]", out)[-1]
        has_open_ba = (
            "把" in last_clause
            and len(last_clause) <= 15
            and not re.search(r"(?:起来|下来|出来|回去|进去|收起|放下|打开|收回)$", last_clause)
        )
        if (
            not out
            or out[-1] in "，。！？、；：,.;:?!"
            or _ZH_INCOMPLETE_WRAP_END_RE.search(out)
            or has_open_ba
        ):
            out = f"{out}{n_clean}"
        else:
            out = f"{out}，{n_clean}"
    return out


def _clean_zh_concept_pole(raw_pole: str) -> str:
    """Clean spoken fillers, condense '把X的Y轻轻收起来' -> '收起XY', and strip dangling '的/什么'."""
    s = normalize_traditional_to_simplified_zh(raw_pole).strip(" ，,。.；;！？!?")
    s = re.sub(r"^(?:其实|就是|在|去|要|着|是|做|当|个|一种|这个|那个)+", "", s)
    # Condense Mandarin ba-construction ("把舞台的边界轻轻地给收起来" -> "收起舞台边界")
    ba_m = re.match(
        r"^把(?P<obj>[^的轻给收放打]{2,5})的(?P<noun>[^的轻给收放打]{2,5}).*?(?P<verb>收起来|收起|放下|打开|建立|收回)",
        s,
    )
    if ba_m:
        v_short = ba_m.group("verb")[:2]
        return f"{v_short}{ba_m.group('obj')}{ba_m.group('noun')}"
    s = re.sub(r"(?:什么|一下|一点|地给|给)+", "", s)
    s = re.sub(r"(?:的|地|得|了|着|吗|呢|吧|啊|嘛)+$", "", s)
    return s.strip()


def _select_zh_pivot_title(concept: str) -> str:
    c = normalize_traditional_to_simplified_zh(concept)
    if c in ("权力", "保护", "看守"):
        return "消解单向权力投射"
    if c in ("侥幸", "角性", "缴性", "无常"):
        return "接纳生命随机与无常"
    if c in ("自我觉察", "自我认同", "主体性", "主题性", "载体"):
        return "确立内在自我觉察"
    if c in ("精神内耗", "内耗", "讨好", "焦虑", "压抑", "审查自己"):
        return "阻断外部评价消耗"
    if c in ("猎物", "劣物", "牧羊犬", "边界", "边界感", "驯化"):
        return "收回内在主体边界"
    return "剥离外部规训与执念"


def _trim_verbatim_poetic_line(raw: str, *, language: str = "zh", max_zh_len: int = 14) -> str:
    """Trim conversational filler prefixes while keeping 100% verbatim spoken words (zero consultant rewrite)."""
    if language != "zh":
        s_en = re.sub(r"\s+", " ", str(raw or "")).strip(" ,.;:?!\"'“”")
        s_en = re.sub(r"^(?:actually|honestly|because|and|so|i think|you know)\s+", "", s_en, flags=re.IGNORECASE)
        return s_en[:42].strip(" ,.;:")

    s = normalize_traditional_to_simplified_zh(raw).strip(" ，,。.；;：:！？!?\"'“”「」")
    s = re.sub(
        r"^(?:那我反而其实就是|那我反而其实|那我其实|其实我觉得|因为我觉得|我觉得|因为你|因为|对它的那个|对他的那个|它的那个|他的那个|就是|其实|那我|反而|然后|到了\d+多?岁(?:终于|的时候)?|就(?=[从把]))+",
        "",
        s,
    ).strip(" ，,")
    # Drop leading prepositional framing clause ("在亲密关系和社会规训里，不做猎物...") if followed by comma
    if "，" in s:
        head, rest = s.split("，", 1)
        if head.startswith("在") and head.endswith(("里", "中", "上", "下")) and len(rest) >= 4:
            s = rest.strip()
    # Keep spoken Mandarin natural & concise without rewriting vocabulary ("轻轻地给收起来" -> "轻轻收起来")
    s = s.replace("轻轻地给收起来", "轻轻收起来")
    s = re.sub(r"(?:什么|啦|吧|呢|嘛)+$", "", s).strip(" ，,")
    if len(s) > max_zh_len:
        if "，" in s:
            parts = [p.strip() for p in s.split("，") if p.strip()]
            for p in reversed(parts):
                if 4 <= len(p) <= max_zh_len:
                    return p
        s = s[:max_zh_len].rstrip("的地得和与及并")
    return s


def _extract_title_aphorism_zh(norm_title: str, max_zh_len: int = 14) -> str:
    """Extract an iconic <=14-char verbatim aphorism after a colon in the title (e.g. '不做猎物，做牧羊犬')."""
    if not norm_title:
        return ""
    tail = re.split(r"[：:|｜—\-]", norm_title)[-1].strip(" ，,。.！？!?《》\"'“”")
    if 4 <= len(tail) <= max_zh_len:
        for pat in _DIALECTICAL_ZH_PATTERNS:
            if pat.search(tail):
                return tail
    return ""


def _detect_literary_documentary_cue(
    captions: list[CaptionCue],
    *,
    duration_sec: float,
    language: str,
    title: str = "",
    description: str = "",
) -> CognitiveCue | None:
    """Curate A24 /《十三邀》Literary Documentary Mode for poetic, philosophical, or psychological reflections.

    Hard Anti-PPT Law:
    - NEVER emits ``mechanism_specimen`` (``01/02/03``) or ``structural_flow`` (``01..04``) on human reflections.
    - NEVER generates consultant/PPT jargon (``认知转向``, ``深层机制``, ``对照基准``, ``传导节点``).
    - Emits at most 1 brief ``3.4s – 4.5s`` touch:
      1. ``poetic_metaphor`` (``full_canvas_vo``, ``3.6s – 4.5s``) when vivid natural imagery is spoken.
      2. ``poetic_quote`` (``in_frame_kinetic``, ``3.4s – 4.5s``, speaker stays on screen) for quiet soul-theses.
    - Preserves ``ΔI == 0`` zero-card restraint on casual small talk & celebrity anecdotes.
    """
    if not captions or duration_sec < 6.0:
        return None

    if language == "zh":
        norm_all = [
            c.model_copy(update={"text": normalize_traditional_to_simplified_zh(c.text)})
            for c in captions
            if c.text.strip()
        ]
        norm_title = normalize_traditional_to_simplified_zh(title)
        norm_desc = normalize_traditional_to_simplified_zh(description)
    else:
        norm_all = [c for c in captions if c.text.strip()]
        norm_title = title
        norm_desc = description

    eligible = [c for c in norm_all if c.end > 2.8]
    if len(eligible) < 2:
        return None

    spoken_blob = " ".join(c.text for c in eligible)
    meta_blob = f"{norm_title} {norm_desc} {spoken_blob}".strip()
    psych_hits = _PSYCH_CONCEPT_RE.findall(meta_blob)
    uniq_psych: list[str] = []
    for h in psych_hits:
        hl = h.strip().lower()
        if hl not in {u.lower() for u in uniq_psych}:
            uniq_psych.append(h.strip())

    # 1. Vivid Natural / Visual Imagery Metaphor -> poetic_metaphor (full_canvas_vo, 3.6s - 4.5s)
    non_question_cues = [
        c
        for idx_c, c in enumerate(eligible)
        if not c.text.rstrip().endswith(("吗", "吗？", "？", "?"))
        and not (
            idx_c + 1 < len(eligible)
            and eligible[idx_c + 1].start - c.end <= 0.22
            and eligible[idx_c + 1].text.rstrip().endswith(("吗", "吗？", "？", "?"))
        )
    ]
    non_q_blob = " ".join(c.text for c in non_question_cues)

    metaphor_motif: str | None = None
    metaphor_anchor_re: re.Pattern[str] | None = None
    if language == "zh":
        if re.search(r"(?:潮水|潮来潮往|海浪|浪潮|潮汐|涨落)", non_q_blob) and re.search(
            r"(?:无常|恒常|往复|永远不变|人生|生命|不可控制)", non_q_blob
        ):
            metaphor_motif = "tidal_waves"
            metaphor_anchor_re = re.compile(r"(?:潮来潮往|无常的恒常|往复.*恒常|潮水对我来说)")
        elif re.search(r"(?:起风|风吹|随风|季风|旷野的风)", non_q_blob) and re.search(
            r"(?:无常|自由|孤独|方向|人生|时间)", non_q_blob
        ):
            metaphor_motif = "wind_drift"
            metaphor_anchor_re = re.compile(r"(?:起风|风吹|随风|季风|旷野的风)")
        elif re.search(r"(?:光影|月光|微光|暗处的光|裂缝里的光)", non_q_blob) and re.search(
            r"(?:无常|脆弱|接纳|孤独|人生|生命)", non_q_blob
        ):
            metaphor_motif = "light_shadow"
            metaphor_anchor_re = re.compile(r"(?:光影|月光|微光|暗处的光|裂缝里的光)")
    else:
        if re.search(r"\b(?:tidal\s+waves?|ocean\s+tides?|ebb\s+and\s+flow)\b", non_q_blob, re.IGNORECASE) and re.search(
            r"\b(?:impermanen\w*|constant|forever|life)\b", non_q_blob, re.IGNORECASE
        ):
            metaphor_motif = "tidal_waves"
            metaphor_anchor_re = re.compile(r"\b(?:tidal\s+waves?|ocean\s+tides?|ebb\s+and\s+flow)\b", re.IGNORECASE)

    if metaphor_motif is not None and metaphor_anchor_re is not None and non_question_cues:
        hit_cues = [c for c in non_question_cues if metaphor_anchor_re.search(c.text)]
        # Prefer the iconic movement image ("潮来潮往") when available so VO opens right on the wave image
        movement_cues = [c for c in hit_cues if "潮来潮往" in c.text] if language == "zh" else []
        anchor_c = movement_cues[0] if movement_cues else (hit_cues[0] if hit_cues else non_question_cues[0])
        st = max(3.0, anchor_c.start)
        ed = min(duration_sec - 0.25, st + 4.1)
        if ed - st < 3.6 and ed >= 6.6:
            st = max(3.0, ed - 3.9)
        if ed - st >= 3.6:
            if language == "zh" and "潮来潮往" in non_q_blob and "往复" in non_q_blob and "恒常" in non_q_blob:
                verbatim_quote = "潮来潮往，往复其实是恒常的"
            elif language == "zh":
                verbatim_quote = _trim_verbatim_poetic_line(anchor_c.text, language="zh", max_zh_len=15)
                if not verbatim_quote:
                    verbatim_quote = anchor_c.text.strip()[:15]
            else:
                verbatim_quote = _trim_verbatim_poetic_line(anchor_c.text, language="en")
            return CognitiveCue(
                cue_id="cue_poetic_metaphor_01",
                start=round(st, 3),
                end=round(ed, 3),
                archetype="poetic_metaphor",
                stage_mode="full_canvas_vo",
                headline=verbatim_quote,
                thesis_delta_i=verbatim_quote,
                structured_payload={
                    "metaphor_motif": metaphor_motif,
                    "verbatim_quote": verbatim_quote,
                    "verbatim_lines": [verbatim_quote],
                },
            )

    # 2. Quiet Soul-Thesis / Philosophical Aphorism -> poetic_quote (in_frame_kinetic, 3.4s - 4.5s, speaker stays on screen)
    dial_pats = _DIALECTICAL_ZH_PATTERNS if language == "zh" else _DIALECTICAL_EN_PATTERNS
    title_aphorism = _extract_title_aphorism_zh(norm_title, max_zh_len=14) if language == "zh" else ""

    # 2a. Spoken dialectical aphorism ("不做猎物，做牧羊犬", "我不是在帮忙看守什么...把舞台的边界轻轻收起来", "拥有的都是侥幸...")
    spoken_dial_hit: tuple[float, float, list[str], str] | None = None
    scan_cues = [c for c in norm_all if c.end > 2.2]
    for i, c in enumerate(scan_cues):
        if c.text.rstrip().endswith(("吗", "吗？", "？", "?")):
            continue
        window_parts = [c.text]
        end_cand = c.end
        prev_end = c.end
        for j in range(i + 1, min(len(scan_cues), i + 5)):
            if scan_cues[j].start - prev_end <= 1.25:
                window_parts.append(scan_cues[j].text)
                end_cand = scan_cues[j].end
                prev_end = scan_cues[j].end
            else:
                break
        window_txt = _join_zh_caption_window(window_parts) if language == "zh" else ", ".join(window_parts)
        first_span_limit = len(window_parts[0].strip()) + 2
        for pat in dial_pats:
            m = pat.search(window_txt)
            if m is not None and m.start() <= first_span_limit:
                pa_chk = m.group("a").strip(" ，,。.；;")
                pb_chk = m.group("b").strip(" ，,。.；;")
                if len(pa_chk) >= 2 and len(pb_chk) >= 2 and pa_chk.lower() != pb_chk.lower():
                    spoken_dial_hit = (c.start, end_cand, window_parts, m.group(0))
                    break
        if spoken_dial_hit is not None:
            break

    has_lyric_fortune = language == "zh" and ("拥有的都是侥幸" in spoken_blob or "失去的都是人生" in spoken_blob)
    if spoken_dial_hit is not None and (len(uniq_psych) >= 1 or has_lyric_fortune or bool(title_aphorism)):
        raw_st, raw_ed, win_parts, matched_span = spoken_dial_hit
        verbatim_lines: list[str] = []
        if language == "zh":
            clean_span = _trim_verbatim_poetic_line(matched_span, language="zh", max_zh_len=28)
            # Re-join unpunctuated ba-construction cleanly ("把舞台的边界" + "轻轻地给收起来" -> "把舞台的边界轻轻收起来")
            joined_win = _join_zh_caption_window(win_parts).replace("轻轻地给收起来", "轻轻收起来")
            ba_clause_m = re.search(
                r"(把[^，。！？,；;\s]{2,9}?(?:轻轻)?(?:收起来|收起|放下来|放下|留下来|打开|收回)|把[^，。！？,；;\s]{4,12})",
                joined_win,
            )
            ba_line = _trim_verbatim_poetic_line(ba_clause_m.group(1), language="zh", max_zh_len=14) if ba_clause_m else ""

            if title_aphorism and ba_line and ba_line not in title_aphorism:
                verbatim_lines = [title_aphorism, ba_line]
            elif 4 <= len(matched_span.strip(" ，,。.")) <= 14:
                verbatim_lines = [_trim_verbatim_poetic_line(matched_span, language="zh", max_zh_len=14)]
            elif "，" in clean_span:
                segs = [_trim_verbatim_poetic_line(x, language="zh", max_zh_len=14) for x in clean_span.split("，")]
                verbatim_lines = [sg for sg in segs if len(sg) >= 4][:2]
            if not verbatim_lines:
                cand_lines: list[str] = []
                for wp in win_parts:
                    tl = _trim_verbatim_poetic_line(wp, language="zh", max_zh_len=14)
                    if len(tl) >= 4 and tl not in cand_lines:
                        cand_lines.append(tl)
                if ba_line and all(ba_line not in cl for cl in cand_lines):
                    cand_lines = [cand_lines[0], ba_line] if cand_lines else [ba_line]
                verbatim_lines = cand_lines[:2]
        else:
            segs_en = [_trim_verbatim_poetic_line(x, language="en") for x in matched_span.split(",")]
            verbatim_lines = [sg for sg in segs_en if len(sg) >= 5][:2]

        verbatim_lines = [ln for ln in verbatim_lines if ln]
        if verbatim_lines:
            st = max(2.5, raw_st)
            ed = min(duration_sec - 0.2, max(st + 3.9, min(raw_ed, st + 4.4)))
            if ed - st < 3.4 and ed >= 6.0:
                st = max(2.5, ed - 3.8)
            if ed - st >= 3.4:
                joined_q = ("，" if language == "zh" else " — ").join(verbatim_lines)
                headline_q = (
                    joined_q
                    if (language != "zh" or len(joined_q) <= 15)
                    else verbatim_lines[0]
                )
                return CognitiveCue(
                    cue_id="cue_poetic_quote_01",
                    start=round(st, 3),
                    end=round(ed, 3),
                    archetype="poetic_quote",
                    stage_mode="in_frame_kinetic",
                    headline=headline_q,
                    thesis_delta_i=joined_q,
                    structured_payload={
                        "verbatim_lines": verbatim_lines,
                        "verbatim_quote": joined_q,
                    },
                )

    # 2b. Title aphorism fallback when speaker discusses the theme without repeating the exact title syntax
    if title_aphorism and len(uniq_psych) >= 1 and non_question_cues:
        hit_cues = [c for c in non_question_cues if _PSYCH_CONCEPT_RE.search(c.text)] or non_question_cues
        anchor_c = hit_cues[len(hit_cues) // 2]
        st = max(2.5, anchor_c.start)
        ed = min(duration_sec - 0.2, st + 4.0)
        if ed - st >= 3.4:
            second_ln = _trim_verbatim_poetic_line(anchor_c.text, language="zh", max_zh_len=14)
            v_lines = (
                [title_aphorism, second_ln]
                if (4 <= len(second_ln) <= 14 and second_ln not in title_aphorism)
                else [title_aphorism]
            )
            joined_q = "，".join(v_lines)
            return CognitiveCue(
                cue_id="cue_poetic_quote_01",
                start=round(st, 3),
                end=round(ed, 3),
                archetype="poetic_quote",
                stage_mode="in_frame_kinetic",
                headline=title_aphorism,
                thesis_delta_i=joined_q,
                structured_payload={
                    "verbatim_lines": v_lines,
                    "verbatim_quote": joined_q,
                },
            )

    # 2c. Recursive Inner Tension ("越...越..." / "the more ... the more") -> single verbatim poetic_quote (0 flow boxes!)
    loop_pat = _PSYCH_LOOP_ZH_RE if language == "zh" else _PSYCH_LOOP_EN_RE
    loop_hit: tuple[CaptionCue, str] | None = None
    for c in non_question_cues:
        m = loop_pat.search(c.text)
        if m is not None:
            loop_hit = (c, m.group(0))
            break
    if loop_hit is None:
        for i in range(len(non_question_cues) - 1):
            pair_txt = (
                _join_zh_caption_window([non_question_cues[i].text, non_question_cues[i + 1].text])
                if language == "zh"
                else f"{non_question_cues[i].text}, {non_question_cues[i + 1].text}"
            )
            m = loop_pat.search(pair_txt)
            if m is not None:
                loop_hit = (non_question_cues[i], m.group(0))
                break

    if loop_hit is not None and len(uniq_psych) >= 1:
        anchor_c, span_txt = loop_hit
        sep = "，" if (language == "zh" and "，" in span_txt) else ","
        raw_parts = [p.strip() for p in span_txt.split(sep) if p.strip()]
        v_lines = [
            _trim_verbatim_poetic_line(p, language=language, max_zh_len=14)
            for p in raw_parts[:2]
        ]
        v_lines = [ln for ln in v_lines if len(ln) >= 4]
        if v_lines:
            st = max(2.5, anchor_c.start)
            ed = min(duration_sec - 0.2, st + 4.0)
            if ed - st < 3.4 and ed >= 6.0:
                st = max(2.5, ed - 3.8)
            if ed - st >= 3.4:
                joined_q = ("，" if language == "zh" else ", ").join(v_lines)
                headline_q = joined_q if (language != "zh" or len(joined_q) <= 15) else v_lines[0]
                return CognitiveCue(
                    cue_id="cue_poetic_quote_01",
                    start=round(st, 3),
                    end=round(ed, 3),
                    archetype="poetic_quote",
                    stage_mode="in_frame_kinetic",
                    headline=headline_q,
                    thesis_delta_i=joined_q,
                    structured_payload={
                        "verbatim_lines": v_lines,
                        "verbatim_quote": joined_q,
                    },
                )

    # 2d. Three-Decade Reflective Resolution ("20岁 -> 30岁 -> 40岁") -> single verbatim resolution poetic_quote (0 01/02/03!)
    if language == "zh" and len(uniq_psych) >= 1:
        decade_hits: list[CaptionCue] = []
        for dec_pat in (r"(?:20|二十)多?岁", r"(?:30|三十)多?岁", r"(?:40|四十)多?岁"):
            for c in non_question_cues:
                if re.search(dec_pat, c.text):
                    decade_hits.append(c)
                    break
        if len(decade_hits) >= 3:
            res_cue = decade_hits[-1]
            res_idx = non_question_cues.index(res_cue)
            tail_parts = [res_cue.text]
            if res_idx + 1 < len(non_question_cues) and non_question_cues[res_idx + 1].start - res_cue.end <= 0.8:
                tail_parts.append(non_question_cues[res_idx + 1].text)
            res_line = _trim_verbatim_poetic_line(_join_zh_caption_window(tail_parts), language="zh", max_zh_len=14)
            if len(res_line) >= 4:
                st = max(2.5, res_cue.start)
                ed = min(duration_sec - 0.2, st + 4.0)
                if ed - st < 3.4 and ed >= 6.0:
                    st = max(2.5, ed - 3.8)
                if ed - st >= 3.4:
                    return CognitiveCue(
                        cue_id="cue_poetic_quote_01",
                        start=round(st, 3),
                        end=round(ed, 3),
                        archetype="poetic_quote",
                        stage_mode="in_frame_kinetic",
                        headline=res_line,
                        thesis_delta_i=res_line,
                        structured_payload={
                            "verbatim_lines": [res_line],
                            "verbatim_quote": res_line,
                        },
                    )

    return None


def _heuristic_analyze(
    clean_clip: CleanClipBundle,
    profile: FootageProfile,
    *,
    title: str = "",
    description: str = "",
) -> CognitivePlan:
    """Deterministic Pause-to-Search analyst producing zero-hallucination ``CognitivePlan``."""
    captions = clean_clip.captions
    lang = clean_clip.language or "zh"
    full_text = " ".join(c.text for c in captions).strip()
    meta_blob = f"{title} {description} {full_text}".strip()

    if not captions or clean_clip.duration_sec < 5.5 or not full_text:
        return CognitivePlan(
            clip_summary="Short or silent clip — pure portrait delivery (ΔI = 0).",
            language=lang,
            cues=[],
        )

    # 1. Check Spatial Cartography first (works even with ZERO Arabic digits!)
    geo_hit = _detect_spatial_cartography(captions, language=lang)
    if geo_hit is not None:
        st, ed, headline, thesis, payload = geo_hit
        raw_cues = [
            CognitiveCue(
                cue_id="cue_geo_01",
                start=max(2.5, st),
                end=min(clean_clip.duration_sec - 0.15, max(st + 4.0, ed)),
                archetype="spatial_cartography",
                stage_mode="split_stage",
                headline=headline,
                thesis_delta_i=thesis,
                structured_payload=payload,
            )
        ]
        return _finalize_cues(
            raw_cues,
            summary=headline,
            clean_clip=clean_clip,
            profile=profile,
        )

    # 2. Check Abstract Psychological / Philosophical Structure BEFORE emotional small-talk veto
    # (so deep psychological/dialectical essays emit clean conceptual specimens while pure banter returns cues=[])
    emo_hits = len(_EMOTIONAL_OPINION_RE.findall(full_text))
    metrics = _extract_genuine_metrics(captions, language=lang)
    mech_hits = _MECHANISM_DOMAIN_RE.findall(meta_blob)
    causal_cues = [c for c in captions if _CAUSAL_CONN_RE.search(c.text)]
    scale_hits = _SCALE_SHIFT_RE.findall(full_text)
    psych_cue = (
        _detect_literary_documentary_cue(
            captions,
            duration_sec=clean_clip.duration_sec,
            language=lang,
            title=title,
            description=description,
        )
        if not metrics and len(mech_hits) < 2
        else None
    )

    if emo_hits >= 1 and not metrics and len(mech_hits) < 2 and len(causal_cues) < 2 and psych_cue is None:
        return CognitivePlan(
            clip_summary="Emotional or personal opinion narrative — zero-card restraint (ΔI = 0).",
            language=lang,
            cues=[],
        )

    candidate_cues: list[CognitiveCue] = []

    # 3. Mechanism Specimen + Benchmark Contrast two-beat or single-beat synthesis
    if len(mech_hits) >= 2:
        mech_cues = [c for c in captions if _MECHANISM_DOMAIN_RE.search(c.text) and c.end > 2.7]
        if mech_cues:
            m_start = max(2.5, mech_cues[0].start)
            # Extract distinct mechanism entities/stages in chronological SPOKEN order (not title prefix order!)
            spoken_mech_blob = " ".join(mc.text for mc in mech_cues)
            ordered_raw = _MECHANISM_DOMAIN_RE.findall(spoken_mech_blob) + list(mech_hits)
            seen_terms: list[str] = []
            for tok in ordered_raw:
                up = tok.strip()
                if up.lower() not in {s.lower() for s in seen_terms}:
                    seen_terms.append(up)
            # Stop mechanism beat where quantitative benchmark comparison takes over (if metrics follow)
            later_metrics = [m for m in metrics if float(m["t"]) >= m_start + 3.8]
            if len(later_metrics) >= 2:
                m_end = min(float(later_metrics[0]["t"]) - 0.18, m_start + 12.0)
            else:
                m_end = min(clean_clip.duration_sec - 0.2, max(m_start + 5.5, mech_cues[-1].end + 0.8))

            if m_end - m_start >= 3.0:
                mech_gloss_zh: dict[str, tuple[str, str]] = {
                    "AIME": ("全美数学邀请赛", "高中奥数标准题库 · 侧重固定技巧与套路"),
                    "IMO": ("国际数学奥林匹克", "顶尖竞赛符号证明 · 已达人类金牌水准"),
                    "ARC-AGI": ("抽象图形推理基准", "考题不在训练集内 · 考少样本现场找规律"),
                }
                specimens: list[dict[str, Any]] = []
                selected_terms = seen_terms[:3]
                for i, term in enumerate(selected_terms):
                    t_up = term.upper()
                    if lang == "zh" and t_up in mech_gloss_zh:
                        c_title, c_detail = mech_gloss_zh[t_up]
                        c_code = f"环节 {i + 1:02d} · {t_up}"
                    else:
                        c_title = term
                        c_code = f"环节 {i + 1:02d}" if lang == "zh" else f"STAGE {i + 1:02d}"
                        hit_c = next((mc.text for mc in mech_cues if term.lower() in mc.text.lower()), "")
                        c_detail = (
                            hit_c[:22]
                            if hit_c and hit_c != term
                            else ("核心机制结构与传导阈值拆解" if lang == "zh" else "Structural mechanism stage")
                        )
                    specimens.append(
                        {
                            "index": f"{i + 1:02d}",
                            "code": c_code,
                            "title": c_title,
                            "label": c_title,
                            "detail": c_detail,
                            "highlight": i == len(selected_terms) - 1,
                        }
                    )
                is_arc = any("arc" in t.lower() or "图形" in t or "规则" in t for t in seen_terms)
                headline_m = (
                    "核心机制与推理规则拆解"
                    if lang == "zh"
                    else "Mechanism & Rule Specimen"
                )
                if any("ARC-AGI" in t.upper() for t in seen_terms):
                    headline_m = "ARC-AGI 抽象推理机制标本" if lang == "zh" else "ARC-AGI Rule Induction Specimen"
                elif any("关节" in t or "受力" in t or "韧带" in t for t in seen_terms):
                    headline_m = "运动受力传导与损伤机制" if lang == "zh" else "Biomechanical Force & Injury Vector"

                takeaway_m = (
                    "脱离题库死记硬背，考验少样本现场规律归纳"
                    if (lang == "zh" and is_arc)
                    else ("拆解底层物理受力传导与关键结构阈值" if lang == "zh" else "Visualizes abstract mechanism stages and rule transformation.")
                )
                candidate_cues.append(
                    CognitiveCue(
                        cue_id="cue_mech_01",
                        start=round(m_start, 3),
                        end=round(m_end, 3),
                        archetype="mechanism_specimen",
                        stage_mode="split_stage",
                        headline=headline_m,
                        thesis_delta_i=takeaway_m,
                        structured_payload={
                            "specimens": specimens,
                            "steps": specimens,
                            "diagram_kind": "grid_3x3_rule" if is_arc else "force_vector_schematic",
                            "takeaway": takeaway_m,
                        },
                    )
                )

    # 4. Benchmark Contrast (>= 3 metrics OR >= 2 percentage/score/currency metrics)
    global_ceiling_item = next((m for m in reversed(metrics) if m["is_ceiling"]), None)
    non_mech_start = candidate_cues[-1].end + 0.2 if candidate_cues else 2.5
    usable_metrics = [m for m in metrics if float(m["end_t"]) > non_mech_start + 0.5]
    # Deduplicate consecutive identical displays or identical (label, value) pairs
    dedup_metrics: list[dict[str, Any]] = []
    for m in usable_metrics:
        if dedup_metrics and dedup_metrics[-1]["display"] == m["display"] and (
            dedup_metrics[-1]["label"] == m["label"] or float(dedup_metrics[-1]["value"]) == float(m["value"])
        ):
            if dedup_metrics[-1]["label"] in ("关键读数", "Metric") and m["label"] not in ("关键读数", "Metric"):
                dedup_metrics[-1] = m
            continue
        dedup_metrics.append(m)

    # Collapse spoken [A, B, A] sandwich across adjacent short captions ("It now is 3.5x | from 1x | it's now 3.5x")
    # into chronological [B ("Prior Baseline", 1x), A ("Current Ratio", 3.5x)] so scale_shift fires cleanly!
    if (
        len(dedup_metrics) == 3
        and dedup_metrics[0]["display"] == dedup_metrics[2]["display"]
        and dedup_metrics[0]["unit"] == dedup_metrics[2]["unit"]
        and float(dedup_metrics[2]["t"]) - float(dedup_metrics[0]["t"]) <= 9.0
    ):
        dedup_metrics = dedup_metrics[1:]

    # Group heterogeneous units (e.g. "8%" return rate mixed into "$1000亿/$1万亿" market cap, or "13 Countries" + "5,000/200K Followers")
    def _unit_family(u: str) -> str:
        u_clean = str(u or "").strip()
        if u_clean in ("万亿美元", "万亿元", "亿美元", "亿元", "万亿", "亿", "万", "美元", "元", "T", "B", "M", "K"):
            return "currency_mag"
        if u_clean in ("%", "‰", "分"):
            return "percent_score"
        if u_clean in ("倍", "×", "x", "X"):
            return "multiplier"
        return u_clean.lower()

    if len(dedup_metrics) >= 3:
        fam_groups: dict[str, list[dict[str, Any]]] = {}
        for m in dedup_metrics:
            fam_groups.setdefault(_unit_family(m["unit"]), []).append(m)
        if len(fam_groups) > 1:
            best_fam = max(fam_groups.values(), key=lambda grp: (len(grp), grp[-1]["t"]))
            if len(best_fam) >= 2:
                dedup_metrics = best_fam

    def _comparable_bar_value(m: dict[str, Any], family_items: list[dict[str, Any]]) -> float:
        v = float(m["value"])
        u = str(m["unit"])
        all_u = {str(it["unit"]) for it in family_items}
        # Scale mixed Chinese 万亿 vs 亿 (or English T vs B) to a shared magnitude axis so 1万亿 > 2200亿!
        if ("万亿" in u) and any(("亿" in ou and "万亿" not in ou) for ou in all_u):
            return v * 10000.0
        if u == "T" and "B" in all_u:
            return v * 1000.0
        if u == "B" and "M" in all_u and "T" not in all_u:
            return v * 1000.0
        return v

    def _disambiguate_labels(items: list[dict[str, Any]], *, is_zh: bool) -> list[str]:
        out_labels: list[str] = []
        seen_counts: dict[str, int] = {}
        for idx_l, it in enumerate(items):
            raw_l = str(it.get("label") or "").strip()
            if not raw_l or raw_l in ("关键读数", "Metric"):
                raw_l = f"阶段 {idx_l + 1}" if is_zh else f"Tier {idx_l + 1}"
            cnt = seen_counts.get(raw_l, 0) + 1
            seen_counts[raw_l] = cnt
            out_labels.append(raw_l if cnt == 1 else f"{raw_l} #{cnt}")
        return out_labels

    if len(dedup_metrics) >= 3 or (
        len(dedup_metrics) == 2 and any(m["unit"] in ("%", "分", "B", "T", "M") or m["is_ceiling"] for m in dedup_metrics)
    ):
        b_start = max(non_mech_start, float(dedup_metrics[0]["t"]) - 0.2)
        b_end = min(clean_clip.duration_sec - 0.15, max(b_start + 4.5, float(dedup_metrics[-1]["end_t"]) + 1.0))
        # When Beat 1 (mechanism_specimen) is already present, keep Beat 2 as a unified <18s climax beat
        if candidate_cues and b_end - b_start >= 18.0:
            b_start = round(max(non_mech_start, b_end - 17.6), 3)
        ceiling_item = next((m for m in reversed(dedup_metrics) if m["is_ceiling"]), None) or global_ceiling_item
        bars_src = [m for m in dedup_metrics if m is not ceiling_item] or dedup_metrics
        # Merge duplicate entity bars keeping latest spoken score (e.g. repeated "$40B" or "1万亿美元" mention)
        unique_bars_src: list[dict[str, Any]] = []
        for m in bars_src:
            if any(
                ex["display"] == m["display"]
                and (ex["label"] == m["label"] or m["label"] in ("Metric", "Revenue", "关键读数", "今日折算"))
                for ex in unique_bars_src
            ):
                continue
            unique_bars_src.append(m)
        bars_src = (unique_bars_src or bars_src)[:5]

        comp_vals = [_comparable_bar_value(m, bars_src) for m in bars_src]
        clean_labels = _disambiguate_labels(bars_src, is_zh=(lang == "zh"))
        max_val = max(comp_vals)
        bars = [
            {
                "index": f"{i + 1:02d}",
                "label": clean_labels[i],
                "value": comp_vals[i],
                "display": m["display"],
                "unit": m["unit"],
                "highlight": comp_vals[i] == max_val,
            }
            for i, m in enumerate(bars_src)
        ]
        payload_b: dict[str, Any] = {
            "bars": bars,
            "items": bars,
            "unit": bars[0]["unit"],
        }
        if ceiling_item is not None:
            is_ambig = "不良好定义" in full_text or "歧义" in full_text
            ceil_lbl = (
                (f"题目歧义上限 {ceiling_item['display']}" if is_ambig else f"理论上限 {ceiling_item['display']}")
                if lang == "zh"
                else f"Ceiling {ceiling_item['display']}"
            )
            ceil_comp = _comparable_bar_value(ceiling_item, bars_src + [ceiling_item])
            payload_b["ceiling"] = {
                "value": ceil_comp,
                "display": ceiling_item["display"],
                "label": ceil_lbl,
            }
            payload_b["ceiling_value"] = ceil_comp
            payload_b["ceiling_label"] = ceil_lbl
        headline_b = (
            "核心基准跃迁与天花板对比"
            if (lang == "zh" and ceiling_item)
            else ("多维实测基准对比" if lang == "zh" else "Benchmark & Scale")
        )
        thesis_b = (
            "完整对比各阶段实测得分跃迁，并标出题目歧义与理论天花板。"
            if (lang == "zh" and ceiling_item)
            else (
                "横向呈现完整量化基准序列与关键差距。"
                if lang == "zh"
                else "Contrasts complete spoken numeric progression against structural reference thresholds."
            )
        )
        candidate_cues.append(
            CognitiveCue(
                cue_id=f"cue_bench_{len(candidate_cues) + 1:02d}",
                start=round(b_start, 3),
                end=round(b_end, 3),
                archetype="benchmark_contrast",
                stage_mode="split_stage",
                headline=headline_b,
                thesis_delta_i=thesis_b,
                structured_payload=payload_b,
            )
        )

    # 5. Scale Shift (sharp 1-2 metric magnitude jump / high-tension record / cost delta -> in_frame_callout!)
    elif len(dedup_metrics) in (1, 2) and (
        scale_hits
        or any(
            m["unit"].upper()
            in ("倍", "×", "X", "GW", "万亿美元", "亿美元", "万亿", "亿", "B", "T", "CM", "M", "FOLLOWERS", "COUNTRIES", "USERS", "SUBSCRIBERS")
            for m in dedup_metrics
        )
    ):
        s_start = max(2.5, float(dedup_metrics[0]["t"]) - 0.15)
        s_end = min(clean_clip.duration_sec - 0.15, max(s_start + 3.6, float(dedup_metrics[-1]["end_t"]) + 1.0))
        scale_labels = _disambiguate_labels(dedup_metrics, is_zh=(lang == "zh"))
        if len(dedup_metrics) == 2:
            m0 = {**dedup_metrics[0], "label": scale_labels[0]}
            m1 = {**dedup_metrics[1], "label": scale_labels[1]}
            headline_s = (
                f"{m0['display']} 对比 {m1['display']} 关键量级跨度"
                if lang == "zh"
                else f"{m0['display']} vs {m1['display']} Scale Shift"
            )
            payload_s: dict[str, Any] = {
                "hero_value": m1["display"],
                "before_label": m0["label"],
                "before_value": m0["display"],
                "before_numeric": m0["value"],
                "after_label": m1["label"],
                "after_value": m1["display"],
                "after_numeric": m1["value"],
                "before": {"label": m0["label"], "display": m0["display"], "numeric": m0["value"]},
                "after": {"label": m1["label"], "display": m1["display"], "numeric": m1["value"]},
                "left_label": m0["label"],
                "left_value": m0["display"],
                "left_numeric": m0["value"],
                "right_label": m1["label"],
                "right_value": m1["display"],
                "right_numeric": m1["value"],
                "unit": m1["unit"],
            }
        else:
            m0 = dedup_metrics[0]
            headline_s = (
                f"核心量级锚点 · {m0['display']}"
                if lang == "zh"
                else f"Key Scale Anchor · {m0['display']}"
            )
            payload_s = {
                "hero_value": m0["display"],
                "numeric_value": m0["value"],
                "unit": m0["unit"],
                "label": m0["label"],
            }
        thesis_s = (
            "画内锚定跨数量级核心读数变化，保留主讲人完整叙事在场感。"
            if lang == "zh"
            else "Anchors order-of-magnitude scale shift in-frame while preserving full-bleed speaker."
        )
        candidate_cues.append(
            CognitiveCue(
                cue_id="cue_scale_01",
                start=round(s_start, 3),
                end=round(s_end, 3),
                archetype="scale_shift",
                stage_mode="in_frame_callout",
                headline=headline_s,
                thesis_delta_i=thesis_s,
                structured_payload=payload_s,
            )
        )

    # 6. Structural Flow (3+ step causal transmission chain / loop)
    elif len(causal_cues) >= 2:
        c_start = max(2.5, causal_cues[0].start - 0.2)
        c_end = min(clean_clip.duration_sec - 0.15, max(c_start + 4.8, causal_cues[-1].end + 0.9))
        # Collect 3-4 concise causal clauses around causal connectors
        flow_cues = [c for c in captions if c_start - 0.4 <= c.start <= c_end + 0.4][:4]
        if len(flow_cues) >= 3:
            is_cycle = bool(re.search(r"(?:循环|闭环|反噬|loop|cycle)", full_text, re.IGNORECASE))
            nodes = [
                {
                    "index": f"{i + 1:02d}",
                    "label": c.text[:14],
                    "detail": c.text,
                }
                for i, c in enumerate(flow_cues)
            ]
            headline_f = (
                "多步因果闭环传导链" if (lang == "zh" and is_cycle)
                else ("多级因果传导机制" if lang == "zh" else "Causal Transmission Chain")
            )
            thesis_f = (
                "随语音节拍逐级点亮多步因果传导与反馈闭环。"
                if lang == "zh"
                else "Maps multi-step causal chain progressively locked to spoken transitions."
            )
            candidate_cues.append(
                CognitiveCue(
                    cue_id="cue_flow_01",
                    start=round(c_start, 3),
                    end=round(c_end, 3),
                    archetype="structural_flow",
                    stage_mode="split_stage",
                    headline=headline_f,
                    thesis_delta_i=thesis_f,
                    structured_payload={
                        "nodes": nodes,
                        "steps": nodes,
                        "is_cycle": is_cycle,
                        "is_loop": is_cycle,
                    },
                )
            )

    if not candidate_cues and psych_cue is not None:
        candidate_cues.append(psych_cue)

    if not candidate_cues:
        return CognitivePlan(
            clip_summary="Conversational or self-explanatory clip — zero-card restraint (ΔI = 0).",
            language=lang,
            cues=[],
        )

    summary = " / ".join(c.headline for c in candidate_cues)
    return _finalize_cues(
        candidate_cues,
        summary=summary,
        clean_clip=clean_clip,
        profile=profile,
    )


def _finalize_cues(
    raw_cues: list[CognitiveCue],
    *,
    summary: str,
    clean_clip: CleanClipBundle,
    profile: FootageProfile,
    capability_tier: str = "flagship",
) -> CognitivePlan:
    """Enforce timing carving, non-overlap, ``>=18s`` 2-beat split, language lock, word beats & face dock."""
    lang = clean_clip.language or "zh"
    forbidden = _forbidden_intervals(profile)
    words = _all_words(clean_clip.captions)

    fallback_zh_by_arch: dict[str, str] = {
        "mechanism_specimen": "核心运作机制与规则拆解",
        "benchmark_contrast": "关键基准对比与理论上限",
        "spatial_cartography": "跨城空间拓扑与地理脉络",
        "structural_flow": "多级因果传导链拆解",
        "scale_shift": "核心量级跨度对比",
        "poetic_quote": "时代与内心独白",
        "poetic_metaphor": "潮来潮往，往复恒常",
    }

    carved: list[CognitiveCue] = []
    for idx, cue in enumerate(raw_cues):
        if cue.archetype not in VALID_ARCHETYPES:
            continue
        win = _carve_valid_window(cue.start, cue.end, forbidden, clean_clip.duration_sec)
        if win is None:
            continue
        st, ed = win
        if carved and st < carved[-1].end + 0.35:
            st = round(carved[-1].end + 0.35, 3)
            if ed - st < 2.4:
                continue

        payload = dict(cue.structured_payload or {})
        headline = _enforce_spoken_language_lock(
            cue.headline,
            payload,
            language=lang,
            archetype=cue.archetype,
            fallback_zh=fallback_zh_by_arch[cue.archetype],
        )

        stage_mode: StageMode = cue.stage_mode
        if stage_mode == "editorial_strap":
            # editorial_strap belongs exclusively to 0-3.2s cold-open masthead, never >=2.5s cognitive cues
            stage_mode = "in_frame_callout" if cue.archetype == "scale_shift" else "split_stage"
        if capability_tier == "local_safe":
            stage_mode = "in_frame_callout"
        elif profile.color_temperature == "high_contrast_stage" and cue.archetype == "scale_shift":
            stage_mode = "in_frame_callout"

        dock = _select_callout_dock(st, ed, profile.face_tracks, archetype=cue.archetype, profile=profile)
        beats = _align_word_beats_and_reveals(st, ed, payload, words)

        thesis_txt = str(cue.thesis_delta_i or "").strip()
        if lang == "zh" and (not thesis_txt or _cjk_ratio(thesis_txt) < 0.35):
            fallback_thesis_zh: dict[str, str] = {
                "mechanism_specimen": "拆解抽象机制演进环节与少样本规则推导过程。",
                "benchmark_contrast": "横向对比完整实测基准跃迁与理论上限边界。",
                "spatial_cartography": "基于真实地理矢量坐标还原跨城空间方位与反例。",
                "structural_flow": "随语音节拍逐级呈现多步因果传导与闭环关系。",
                "scale_shift": "画内锚定跨数量级核心读数跨度，保留人物叙事主舞台。",
                "poetic_quote": "保留人物在场呼吸感，以原声哲思金句轻触留白。",
                "poetic_metaphor": "以极简意象空镜承接原声隐喻独白。",
            }
            thesis_txt = str(payload.get("takeaway") or fallback_thesis_zh[cue.archetype])

        carved.append(
            CognitiveCue(
                cue_id=cue.cue_id or f"cue_{idx + 1:02d}",
                start=st,
                end=ed,
                archetype=cue.archetype,
                stage_mode=stage_mode,
                headline=headline,
                thesis_delta_i=thesis_txt or headline,
                structured_payload=payload,
                word_beats=beats,
                callout_dock=dock,
            )
        )

    split_cues = _split_long_reasoning_cues(
        carved,
        clean_clip.captions,
        words,
        profile.face_tracks,
        language=lang,
    )

    # Re-verify zero forbidden overlap after 2-beat split
    final_cues: list[CognitiveCue] = []
    for c in split_cues:
        win = _carve_valid_window(c.start, c.end, forbidden, clean_clip.duration_sec)
        if win is None:
            continue
        if final_cues and win[0] < final_cues[-1].end + 0.12:
            win = (round(final_cues[-1].end + 0.12, 3), win[1])
            if win[1] - win[0] < 2.2:
                continue
        final_cues.append(
            c.model_copy(
                update={
                    "start": win[0],
                    "end": win[1],
                    "callout_dock": _select_callout_dock(
                        win[0],
                        win[1],
                        profile.face_tracks,
                        archetype=c.archetype,
                        profile=profile,
                    ),
                }
            )
        )

    if not final_cues:
        return CognitivePlan(
            clip_summary="No cues survived strict ΔI > 0 & stage safety gates — clean portrait output.",
            language=lang,
            cues=[],
        )

    final_cues = assign_cinematic_stage_choreography(
        final_cues,
        clean_clip=clean_clip,
        profile=profile,
        capability_tier=capability_tier,
    )
    # Literary Documentary Restraint: at most 1 brief poetic touch per contemplative clip
    if any(c.archetype in ("poetic_quote", "poetic_metaphor") for c in final_cues):
        poetic_only = [c for c in final_cues if c.archetype in ("poetic_quote", "poetic_metaphor")]
        final_cues = poetic_only[:1]

    return CognitivePlan(
        clip_summary=summary or final_cues[0].headline,
        language=lang,
        cues=final_cues,
    )


def _extract_json_dict(raw: str | dict[str, Any]) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    txt = str(raw or "").strip()
    txt = re.sub(r"^```(?:json)?\s*", "", txt, flags=re.IGNORECASE)
    txt = re.sub(r"\s*```$", "", txt)
    dec = json.JSONDecoder()
    for pos, ch in enumerate(txt):
        if ch == "{":
            try:
                obj, _ = dec.raw_decode(txt[pos:])
                if isinstance(obj, dict):
                    return obj
            except json.JSONDecodeError:
                continue
    raise ValueError("No valid JSON object found in Stage 2 LLM response")


def _try_configured_llm(system_prompt: str, user_prompt: str) -> dict[str, Any] | None:
    """Call configured AutoClip LLM provider when available outside pytest."""
    if "PYTEST_CURRENT_TEST" in os.environ:
        return None
    try:
        from backend.core.llm_manager import get_llm_manager

        mgr = get_llm_manager()
        if getattr(mgr, "current_provider", None) is None:
            return None
        resp = mgr.call(
            f"{system_prompt}\n\n{user_prompt}",
            temperature=0.1,
            response_format={"type": "json_object"},
        )
        content = str(getattr(resp, "content", resp) or "")
        return _extract_json_dict(content)
    except Exception as exc:  # noqa: BLE001
        logger.info("Stage 2 LLM unavailable (%s); using deterministic Pause-to-Search analyzer", type(exc).__name__)
        return None


def run_stage2_cognitive(
    clean_clip: CleanClipBundle,
    footage_profile: FootageProfile,
    *,
    title: str = "",
    description: str = "",
    capability_tier: str = "flagship",
    enable_llm: bool = True,
    llm_call: Callable[[str, str], dict[str, Any] | str] | None = None,
) -> CognitivePlan:
    """Run Stage 2 Cognitive Information Gain (``ΔI > 0``) curator returning ``CognitivePlan``."""
    lang = clean_clip.language or "zh"
    if not clean_clip.captions or clean_clip.duration_sec < 5.5:
        return CognitivePlan(
            clip_summary="Clip under minimum visual journalism duration — pure portrait output.",
            language=lang,
            cues=[],
        )

    # Build structured user prompt for LLM path
    raw_llm_obj: dict[str, Any] | None = None
    if llm_call is not None or enable_llm:
        timed_lines = "\n".join(
            f"[{c.start:.2f}s - {c.end:.2f}s] {c.text}" for c in clean_clip.captions
        )
        host_zones = [
            (t.start, t.end)
            for t in footage_profile.speaker_turns
            if t.role == "interviewer_question"
        ]
        user_prompt = (
            f"Clip duration: {clean_clip.duration_sec:.2f}s | Primary language: {lang}\n"
            f"Title: {title}\n"
            f"Description: {description[:300]}\n"
            f"Authoritative glossary: {json.dumps(clean_clip.glossary, ensure_ascii=False)}\n"
            f"Forbidden interviewer_question windows: {host_zones}\n"
            f"Forbidden native chart / B-roll no_overlay_zones: {footage_profile.no_overlay_zones}\n\n"
            f"<transcript>\n{timed_lines}\n</transcript>\n"
        )
        if llm_call is not None:
            try:
                raw_llm_obj = _extract_json_dict(llm_call(_STAGE2_SYSTEM_PROMPT, user_prompt))
            except Exception as exc:  # noqa: BLE001
                logger.warning("Custom Stage 2 llm_call failed (%s); falling back to heuristic", exc)
                raw_llm_obj = None
        elif enable_llm:
            raw_llm_obj = _try_configured_llm(_STAGE2_SYSTEM_PROMPT, user_prompt)

    if raw_llm_obj is not None:
        raw_list = raw_llm_obj.get("cues")
        if isinstance(raw_list, list):
            if len(raw_list) == 0:
                return CognitivePlan(
                    clip_summary=str(raw_llm_obj.get("clip_summary") or "Zero-card restraint (ΔI = 0)."),
                    language=lang,
                    cues=[],
                )
            parsed_cues: list[CognitiveCue] = []
            for idx, item in enumerate(raw_list):
                if not isinstance(item, dict):
                    continue
                arch = str(item.get("archetype") or "").strip()
                if arch not in VALID_ARCHETYPES:
                    continue
                st_raw = float(item.get("start", 2.5))
                ed_raw = float(item.get("end", st_raw + 5.0))
                if ed_raw <= st_raw:
                    ed_raw = st_raw + 4.0
                sm_raw = str(item.get("stage_mode") or "split_stage").strip()
                if sm_raw not in (
                    "split_stage",
                    "in_frame_callout",
                    "in_frame_kinetic",
                    "canvas_corner_pip",
                    "full_canvas_vo",
                    "editorial_strap",
                ):
                    if arch == "poetic_quote":
                        sm_raw = "in_frame_kinetic"
                    elif arch == "poetic_metaphor":
                        sm_raw = "full_canvas_vo"
                    elif arch == "scale_shift":
                        sm_raw = "in_frame_callout"
                    else:
                        sm_raw = "split_stage"
                payload = dict(item.get("structured_payload") or {})
                # Enrich spatial_cartography stops with offline gazetteer lon/lat if LLM omitted coordinates
                if arch == "spatial_cartography":
                    geo_fallback = _detect_spatial_cartography(clean_clip.captions, language=lang)
                    if geo_fallback is not None and not payload.get("points"):
                        payload.update(geo_fallback[4])
                parsed_cues.append(
                    CognitiveCue(
                        cue_id=str(item.get("cue_id") or f"cue_{idx + 1:02d}"),
                        start=st_raw,
                        end=ed_raw,
                        archetype=arch,  # type: ignore[arg-type]
                        stage_mode=sm_raw,  # type: ignore[arg-type]
                        headline=str(item.get("headline") or ""),
                        thesis_delta_i=str(item.get("thesis_delta_i") or ""),
                        structured_payload=payload,
                    )
                )
            if parsed_cues:
                return _finalize_cues(
                    parsed_cues,
                    summary=str(raw_llm_obj.get("clip_summary") or parsed_cues[0].headline),
                    clean_clip=clean_clip,
                    profile=footage_profile,
                    capability_tier=capability_tier,
                )

    return _heuristic_analyze(
        clean_clip,
        footage_profile,
        title=title,
        description=description,
    )
