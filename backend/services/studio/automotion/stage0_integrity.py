"""Stage 0 — Clip & Transcript Integrity Gate for AutoMotion v8.

Transforms a raw clip + ASR transcript into a pristine ``CleanClipBundle``:
1. Bidirectional Acoustic Valley Trim (``head_guard`` & ``tail_guard`` within ``[-1.8s, +1.8s]``
   safety bounds, ``35ms`` audio fade-in & ``140ms`` audio fade-out, exact timestamp shift).
2. Cold-Open Detector (flags antecedent-free opening pronouns / abrupt conjunctions in ``0.0–3.5s``
   and synthesizes a concise ``<=16`` ZH char / ``<=8`` EN word non-spoiler ``context_strap_text``).
3. Audio-Grounded Glossary Proofreading & Cross-Cue Entity Spelling Lock (timestamp-locked).
4. Atomic Short-Caption Resegmenter (``<=12.5`` ZH width units, ``<=5`` EN words / ``26`` chars,
   zero mid-number, mid-English-word, or mid-2-char-CJK-compound splits).
"""
from __future__ import annotations

import json
import logging
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, Callable

import numpy as np

from backend.services import render_limits, video_encoder
from backend.services.studio import audio, boundaries, cjk_segment
from backend.services.studio.automotion.contracts import (
    CaptionCue,
    CleanClipBundle,
    ClosureAction,
    WordTimestamp,
)
from backend.services.studio.automotion._asr_helpers import (
    _acronym_similarity,
    _format_srt_blocks,
    _norm_key,
    _parse_srt_blocks,
    _sec_to_ts,
    _ts_to_sec,
    clean_asr_stutter,
    correct_asr_terms,
    extract_reference_terms,
    proofread_srt_in_place,
    resegment_srt_for_shorts,
)
from backend.utils.ffmpeg_utils import get_ffmpeg_path, get_ffprobe_path

logger = logging.getLogger(__name__)

_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_LEADING_FILLER_ZH_RE = re.compile(r"^(?:>>\s*|[嗯啊呃唔噢哦唉]+[，,、\s]*)+")
_LEADING_FILLER_EN_RE = re.compile(r"^(?:>>\s*|(?:uh|um|er|ah)\b[,\s]*)+", re.IGNORECASE)

# Opening antecedent-free pronouns or abrupt conjunctions (0.0 - 3.5s)
_COLD_OPEN_ZH_RE = re.compile(
    r"^(?:"
    r"所以|但是|不过|那么|而且|因此|然后|反之|因为|后来|结果|"
    r"他们|她们|它们|他|她|它|"
    r"这件事|这个|这些|这点|这种|这(?=[是就也还都个种点件里边儿当时])|"
    r"那个|那些|那时候|那会儿|那(?=么|他|她|它|个|些|就|是|时|当)"
    r")"
)
_COLD_OPEN_EN_RE = re.compile(
    r"^(?:it|this|that|they|he|she|these|those|so|but|and|because|therefore|however|then)\b",
    re.IGNORECASE,
)

_EN_DANGLING_TAIL_RE = re.compile(
    r"^(?:so|but|and|because|well|actually|right|or|then|if)\b",
    re.IGNORECASE,
)

# Common English pronouns/stopwords never altered by phonetic glossary or cross-cue entity casing
_COMMON_EN_STOPWORDS: frozenset[str] = frozenset(
    {
        "you", "your", "yours", "yourself", "the", "and", "but", "for", "not", "are", "was", "were",
        "who", "whom", "whose", "how", "why", "what", "when", "where", "which", "while", "with",
        "from", "into", "onto", "over", "under", "again", "then", "once", "here", "there", "all",
        "any", "both", "each", "few", "more", "most", "other", "some", "such", "only", "own",
        "same", "than", "too", "very", "can", "will", "just", "don", "should", "now", "out", "off",
        "about", "after", "before", "because", "between", "during", "through", "they", "them",
        "their", "theirs", "this", "that", "these", "those", "have", "has", "had", "does", "did",
        "would", "could", "might", "must", "shall", "need", "know", "think", "make", "made",
        "like", "time", "people", "good", "well", "back", "even", "want", "give", "also", "never",
        "always", "really", "still", "every", "many", "much", "first", "last", "long", "great",
        "little", "right", "left", "high", "next", "said", "says", "went", "come", "came", "take",
        "his", "her", "him", "she", "our", "ours", "its", "one", "two", "three", "four", "five",
    }
)

# Indivisible English number + magnitude unit span (e.g. "$50 billion", "three and a half times", "200,000 followers")
_EN_ATOMIC_MAGNITUDE_RE = re.compile(
    r"(?:\b(?:one|two|three|four|five)\s+and\s+a\s+half\s+times\b"
    r"|\b(?:one|two|three|four|five|six|seven|eight|nine|ten)\s+times\b"
    r"|(?:[¥$€£+\-±~≈≥≤>]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
    r"|\b(?:one|two|three|four|five|six|seven|eight|nine|ten|fifteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred)\b)"
    r"\s+(?:trillions?|billions?|millions?|thousands?|percent|gigawatts?|megawatts?|months?|years?|followers?|countries|subscribers?|users?))"
    r"[,.;:?!]?",
    re.IGNORECASE,
)

# Atomic pre-glue pattern: currency/sign + number + unit/percent/multiplier/spoken-plus, or hyphenated/versioned Latin entity
_ATOMIC_PROTECT_RE = re.compile(
    r"(?:[¥$€£+\-±~≈≥≤>]?\d+(?:[.,:/\-]\d+)*(?:\s*(?:多了|多(?![年天次个人岁个小时])|%|‰|倍|×|x|X|年|个月|月|日|天|小时|分钟|秒|万亿美元|萬億美元|亿美元|億美元|亿元|億元|万亿|萬億|亿|億|万|萬|元|美元|分|点|km|cm|mm|ms|GB|TB|GW|MW|Hz|fps|B|M|K|\+))?(?![A-Za-z0-9]))"
    r"|(?:这样子|不良好定义)"
    r"|(?:[A-Za-z0-9][A-Za-z0-9]*(?:[\-+./_][A-Za-z0-9]+)+)"
    r"|(?:[A-Za-z0-9]*[A-Za-z][A-Za-z0-9]*(?:'[A-Za-z]+)?)"
)

# Compact Mandarin homophone / near-homophone buckets for deterministic CJK glossary locking
_CJK_PHONETIC_GROUPS: tuple[str, ...] = (
    "未味位卫谓尉蔚畏喂胃文闻纹蚊",
    "名明鸣铭冥茗民",
    "湖胡糊狐壶弧核河合何荷和盒",
    "哈蛤",
    "德得底地尔耳迩儿",
    "逊迅讯训巽",
    "密蜜秘幂泌",
    "歇西希惜昔析悉膝",
    "根跟艮",
    "溥普谱浦朴",
    "林临琳邻霖",
    "斯思司丝私撕厮",
    "顿盾钝炖沌",
    "芝之知支枝织汁",
    "加嘉佳家夹迦",
    "哥歌戈搁割",
    "卡咔喀",
    "内纳奈耐",
    "基机肌鸡迹积激奇",
    "查察茶楂",
    "登蹬灯噔",
    "难南楠男喃呐那",
    "姚摇遥瑶尧肴",
    "顺舜瞬",
    "宇羽雨语禹玉誉",
    "邓瞪凳澄",
    "煜玉育郁喻愈誉",
)
_CHAR_PHONETIC_MAP: dict[str, int] = {}
for _gid, _grp in enumerate(_CJK_PHONETIC_GROUPS):
    for _ch in _grp:
        _CHAR_PHONETIC_MAP.setdefault(_ch, _gid)

# Zero-dependency 1:1 Traditional -> Simplified Chinese table for Taiwan/HK Whisper ASR normalization
_ZH_TRAD_TO_SIMP_PAIRS: tuple[str, ...] = (
    "並并", "亂乱", "來来", "侶侣", "係系", "倉仓", "個个", "們们", "偉伟", "備备",
    "傳传", "傷伤", "價价", "億亿", "優优", "兒儿", "內内", "兩两", "別别", "則则",
    "剛刚", "創创", "劃划", "劇剧", "動动", "務务", "勵励", "卻却", "厭厌", "參参",
    "問问", "啟启", "喚唤", "單单", "嗎吗", "嚇吓", "嚨咙", "嚴严", "國国", "圍围",
    "園园", "圖图", "團团", "執执", "報报", "場场", "壇坛", "壓压", "壞坏", "夠够",
    "夢梦", "奪夺", "妝妆", "媽妈", "學学", "實实", "審审", "寫写", "寶宝", "將将",
    "專专", "尋寻", "對对", "導导", "層层", "島岛", "師师", "帶带", "幫帮", "幾几",
    "廚厨", "廠厂", "廢废", "張张", "強强", "彎弯", "從从", "復复", "悅悦", "惡恶",
    "愛爱", "態态", "慮虑", "憶忆", "應应", "懷怀", "懼惧", "戀恋", "戰战", "戲戏",
    "戶户", "採采", "換换", "揮挥", "搖摇", "撲扑", "擁拥", "擇择", "擊击", "擔担",
    "據据", "擴扩", "攝摄", "敗败", "敘叙", "數数", "斷断", "時时", "書书", "會会",
    "東东", "條条", "棄弃", "楊杨", "楓枫", "業业", "極极", "榮荣", "構构", "樂乐",
    "標标", "樣样", "機机", "檢检", "櫃柜", "櫻樱", "權权", "歡欢", "歲岁", "歷历",
    "歸归", "殘残", "殺杀", "毀毁", "氣气", "決决", "沒没", "淪沦", "淺浅", "測测",
    "準准", "溝沟", "溫温", "滾滚", "滿满", "災灾", "為为", "無无", "煙烟", "煩烦",
    "熱热", "燈灯", "燒烧", "營营", "爍烁", "爭争", "爾尔", "牽牵", "狀状", "狽狈",
    "獨独", "獸兽", "現现", "產产", "畢毕", "當当", "瘋疯", "發发", "盡尽", "盤盘",
    "眾众", "確确", "礎础", "禍祸", "種种", "稱称", "穩稳", "穫获", "窮穷", "筆笔",
    "節节", "簡简", "簽签", "紀纪", "約约", "紅红", "納纳", "紐纽", "純纯", "紙纸",
    "級级", "紛纷", "細细", "紹绍", "終终", "組组", "結结", "絕绝", "絡络", "給给",
    "統统", "綁绑", "經经", "綠绿", "維维", "網网", "緊紧", "緒绪", "線线", "緣缘",
    "練练", "縱纵", "總总", "績绩", "繪绘", "繫系", "繳缴", "繼继", "續续", "纍累",
    "義义", "習习", "聖圣", "聞闻", "聯联", "聰聪", "聲声", "職职", "聽听", "脈脉",
    "脹胀", "腳脚", "臺台", "與与", "興兴", "舉举", "華华", "萬万", "蔥葱", "藍蓝",
    "藝艺", "藥药", "蘇苏", "蘭兰", "處处", "號号", "虧亏", "蠻蛮", "術术", "衝冲",
    "補补", "裝装", "裡里", "裏里", "製制", "複复", "見见", "規规", "視视", "親亲",
    "覺觉", "觀观", "觸触", "訂订", "計计", "訊讯", "討讨", "訓训", "記记", "訪访",
    "許许", "訴诉", "註注", "詞词", "詢询", "試试", "詩诗", "話话", "該该", "認认",
    "語语", "誠诚", "誤误", "說说", "誰谁", "課课", "調调", "談谈", "論论", "諧谐",
    "諾诺", "謂谓", "講讲", "謝谢", "證证", "識识", "護护", "變变", "讓让", "豐丰",
    "貓猫", "負负", "責责", "資资", "賓宾", "賞赏", "賣卖", "質质", "賺赚", "趕赶",
    "踐践", "蹟迹", "車车", "軟软", "較较", "輔辅", "輕轻", "輩辈", "輪轮", "輯辑",
    "輸输", "轉转", "辦办", "這这", "連连", "進进", "運运", "過过", "達达", "遠远",
    "適适", "選选", "還还", "邊边", "釋释", "鈴铃", "銀银", "鋼钢", "錄录", "錢钱",
    "錯错", "鎖锁", "鐘钟", "長长", "閃闪", "閉闭", "開开", "間间", "關关", "陣阵",
    "陽阳", "隊队", "階阶", "際际", "隨随", "險险", "隱隐", "隻只", "雖虽", "雙双",
    "雜杂", "雞鸡", "離离", "難难", "雲云", "電电", "靈灵", "靜静", "響响", "項项",
    "須须", "預预", "領领", "頭头", "頻频", "顆颗", "題题", "願愿", "顛颠", "類类",
    "顧顾", "顯显", "飄飘", "飲饮", "飾饰", "養养", "馬马", "馳驰", "驗验", "體体",
    "鬆松", "鳥鸟", "麼么", "點点", "齡龄", "龍龙", "後后", "獵猎", "僥侥", "倖幸",
    "恆恒", "馴驯", "禦御", "恥耻", "償偿", "鬱郁", "慾欲", "範范", "疇畴", "邏逻",
    "庫库", "買买", "漲涨", "債债", "貸贷", "費费", "濟济", "遞递", "環环", "鄧邓",
    "順顺", "灣湾", "歐欧", "亞亚", "鐵铁", "橋桥", "醫医", "療疗", "腦脑", "臟脏",
    "競竞", "賽赛", "獎奖", "勝胜", "贏赢", "讀读", "畫画", "區区", "廳厅", "廣广",
    "滬沪", "魯鲁", "粵粤", "閩闽", "贛赣", "陝陕", "晉晋", "遼辽", "寧宁", "瓊琼",
    "貴贵", "潛潜",
)
_ZH_TRAD_TRANSLATION = str.maketrans({p[0]: p[1] for p in _ZH_TRAD_TO_SIMP_PAIRS if len(p) == 2})

_ZH_ASR_PHRASE_FIXES: tuple[tuple[str, str], ...] = (
    ("面对现在的革迷", "面对现在的歌迷"),
    ("现在的革迷", "现在的歌迷"),
    ("帮忙看手", "帮忙看守"),
    ("无常的很常性", "无常的恒常性"),
    ("往复其实是很常的", "往复其实是恒常的"),
    ("拥有的都是角性", "拥有的都是侥幸"),
    ("拥有的都是缴性", "拥有的都是侥幸"),
    ("刚讲的雅户", "刚讲的雅虎"),
    ("雅户95年", "雅虎95年"),
    ("变成千名", "变成签名"),
)


def normalize_traditional_to_simplified_zh(text: str) -> str:
    """Deterministically normalize Whisper ``zh-TW``/``zh-HK`` Traditional characters & common ASR homophones."""
    if not text:
        return ""
    s = str(text).translate(_ZH_TRAD_TRANSLATION)
    for bad, good in _ZH_ASR_PHRASE_FIXES:
        if bad in s:
            s = s.replace(bad, good)
    return s


def _same_or_homophone(a: str, b: str) -> bool:
    if a == b:
        return True
    ga = _CHAR_PHONETIC_MAP.get(a)
    gb = _CHAR_PHONETIC_MAP.get(b)
    return ga is not None and ga == gb


def _display_units(text: str) -> float:
    units = 0.0
    for ch in text:
        units += 1.0 if "\u4e00" <= ch <= "\u9fff" else 0.55
    return units


def detect_language(texts: list[str], *, hint: str = "") -> str:
    """Infer primary clip language ('zh' or 'en') from transcript & metadata."""
    if hint in ("zh", "en"):
        return hint
    blob = " ".join(texts)
    cjk_count = len(_CJK_RE.findall(blob))
    en_words = len(re.findall(r"[A-Za-z]{2,}", blob))
    if cjk_count >= 6 or (cjk_count > 0 and cjk_count >= en_words * 0.35):
        return "zh"
    return "en"


def _probe_media(video_path: Path) -> tuple[int, int, float]:
    """Return (width, height, duration_sec) via ffprobe."""
    cmd = [
        get_ffprobe_path(),
        "-v",
        "error",
        "-select_streams",
        "v:0",
        "-show_entries",
        "stream=width,height:format=duration",
        "-of",
        "json",
        str(video_path),
    ]
    out = subprocess.check_output(cmd, text=True, encoding="utf-8", errors="replace", timeout=30)
    info = json.loads(out)
    streams = info.get("streams") or [{}]
    width = int(streams[0].get("width") or 1920)
    height = int(streams[0].get("height") or 1080)
    dur_raw = (info.get("format") or {}).get("duration") or streams[0].get("duration") or 0.0
    return width, height, round(max(0.1, float(dur_raw)), 3)


def build_authoritative_glossary(
    *,
    title: str = "",
    description: str = "",
    glossary: list[str] | dict[str, str] | None = None,
) -> tuple[list[str], dict[str, str]]:
    """Build deduplicated canonical glossary terms + explicit alias->canonical map."""
    alias_map: dict[str, str] = {}
    canonical_terms: list[str] = []
    seen_lower: set[str] = set()

    def _add_term(term: str) -> None:
        t = str(term or "").strip()
        if len(t) < 2:
            return
        key = t.lower()
        if key not in seen_lower:
            seen_lower.add(key)
            canonical_terms.append(t)

    if isinstance(glossary, dict):
        for bad, good in glossary.items():
            b_str = str(bad or "").strip()
            g_str = str(good or "").strip()
            if b_str and g_str:
                alias_map[b_str] = g_str
                _add_term(g_str)
    elif isinstance(glossary, (list, tuple, set)):
        for item in glossary:
            _add_term(str(item))

    for term in extract_reference_terms(title, description):
        _add_term(term)

    # Extract quoted / bracketed CJK or bilingual proper nouns from title & description
    for meta in (title, description):
        for match in re.finditer(r"[《「『“\"【\[]([^》」』”\"】\]]{2,16})[》」』”\"】\]]", str(meta or "")):
            cand = match.group(1).strip()
            if 2 <= len(cand) <= 12:
                _add_term(cand)

    return canonical_terms, alias_map


def apply_authoritative_glossary(
    text: str,
    glossary: list[str] | dict[str, str] | None = None,
    *,
    alias_map: dict[str, str] | None = None,
) -> tuple[str, dict[str, str]]:
    """Override phonetic ASR typos using authoritative glossary terms (EN acronyms & CJK proper nouns)."""
    cleaned = clean_asr_stutter(str(text or ""))
    if not cleaned:
        return cleaned, {}

    terms, extracted_aliases = build_authoritative_glossary(glossary=glossary)
    merged_aliases = dict(extracted_aliases)
    if alias_map:
        merged_aliases.update(alias_map)

    applied: dict[str, str] = {}

    # 1. Explicit alias replacements first
    for bad, good in sorted(merged_aliases.items(), key=lambda kv: len(kv[0]), reverse=True):
        if bad in cleaned and bad != good:
            cleaned = cleaned.replace(bad, good)
            applied[bad] = good
        elif bad.isascii() and re.search(rf"\b{re.escape(bad)}\b", cleaned, flags=re.IGNORECASE):
            cleaned = re.sub(rf"\b{re.escape(bad)}\b", good, cleaned, flags=re.IGNORECASE)
            applied[bad] = good

    if not terms:
        return cleaned, applied

    # 2. Metadata/glossary acronym & mixed alphanumeric phonetic correction (e.g. AKGI / RKGI / 2KGI -> ARC-AGI)
    cleaned, corr = correct_asr_terms(cleaned, reference_terms=terms)
    applied.update(corr)

    latin_refs = [t for t in terms if re.search(r"[A-Za-z]", t) and len(_norm_key(t)) >= 3]
    if latin_refs:
        multi_word_refs = [t.strip() for t in latin_refs if " " in t.strip()]
        single_word_refs = [t.strip() for t in latin_refs if " " not in t.strip()]

        # 2a. Multi-word glossary phrases (e.g. "Gemini 3", "Claude 4.6", "Deep Think"):
        # Match ONLY full k-token windows; NEVER overwrite an explicit different version (e.g. "Claude 4.5" != "Claude 4.6")
        # and NEVER match a 1-word prefix when the trailing token already follows!
        for ref in sorted(multi_word_refs, key=len, reverse=True):
            ref_words = [w for w in ref.split() if w]
            k = len(ref_words)
            if k < 2:
                continue
            ref_has_ver = any(ch.isdigit() for ch in ref_words[-1])
            ref_ver = ref_words[-1].lower() if ref_has_ver else ""
            win_pat = re.compile(
                r"(?<![A-Za-z0-9])([A-Za-z][A-Za-z0-9.\-]*"
                + r"\s+[A-Za-z0-9][A-Za-z0-9.\-]*" * (k - 1)
                + r")(?![A-Za-z0-9.\-])"
            )
            matches = list(win_pat.finditer(cleaned))
            for m in reversed(matches):
                span = m.group(1)
                if span == ref:
                    continue
                span_words = span.split()
                if len(span_words) != k:
                    continue
                if ref_has_ver:
                    span_last = span_words[-1]
                    # Never overwrite a distinct version number (keep "Claude 4.5" intact when ref is "Claude 4.6")
                    if any(ch.isdigit() for ch in span_last) and span_last.lower() != ref_ver:
                        continue
                    if span_last.lower() != ref_ver:
                        continue
                    head_sim = _acronym_similarity("".join(span_words[:-1]), "".join(ref_words[:-1]))
                    if head_sim >= 0.72:
                        cleaned = cleaned[: m.start(1)] + ref + cleaned[m.end(1) :]
                        applied[span] = ref
                else:
                    if _norm_key(span) == _norm_key(ref) or (
                        all(_acronym_similarity(sw, rw) >= 0.74 for sw, rw in zip(span_words, ref_words))
                    ):
                        cleaned = cleaned[: m.start(1)] + ref + cleaned[m.end(1) :]
                        applied[span] = ref

        # 2b. Single-token / hyphenated entities (e.g. "ARC-AGI", "OpenAI"):
        # Protect spans already occupied by exact multi-word glossary phrases so their sub-words aren't touched.
        def _protected_ranges(txt: str) -> list[tuple[int, int]]:
            ranges: list[tuple[int, int]] = []
            for mref in multi_word_refs:
                for hm in re.finditer(re.escape(mref), txt, flags=re.IGNORECASE):
                    ranges.append((hm.start(), hm.end()))
            return ranges

        def _phonetic_acr(s: str) -> str:
            raw_k = _norm_key(s)
            if raw_k.startswith("2"):
                raw_k = "ar" + raw_k[1:]
            elif raw_k.startswith("r"):
                raw_k = "ar" + raw_k[1:]
            return raw_k.replace("c", "k")

        for ref in single_word_refs:
            ref_norm = _norm_key(ref)
            parts = [re.escape(p) for p in re.split(r"[\s\-_/]+", ref) if p]
            if len(parts) >= 2:
                sep_pat = re.compile(r"(?<![A-Za-z0-9])" + r"[\s\-_]*".join(parts) + r"(?![A-Za-z0-9])", re.IGNORECASE)
                for m in reversed(list(sep_pat.finditer(cleaned))):
                    raw_hit = m.group(0)
                    if raw_hit != ref:
                        cleaned = cleaned[: m.start()] + ref + cleaned[m.end() :]
                        applied[raw_hit] = ref

            prot = _protected_ranges(cleaned)
            ref_phon = _phonetic_acr(ref)
            tok_matches = list(re.finditer(r"(?<![A-Za-z0-9])[A-Za-z0-9][A-Za-z0-9\-]{2,14}(?![A-Za-z0-9])", cleaned))
            for m in reversed(tok_matches):
                if any(m.start() < p_end and m.end() > p_start for p_start, p_end in prot):
                    continue
                tok = m.group(0)
                if tok == ref or tok.isdigit() or not any(ch.isalpha() for ch in tok):
                    continue
                if tok.lower() in _COMMON_EN_STOPWORDS:
                    continue
                ntok = _norm_key(tok)
                if ntok == ref_norm:
                    cleaned = cleaned[: m.start()] + ref + cleaned[m.end() :]
                    applied[tok] = ref
                    continue
                if len(ntok) >= 3 and len(ref_norm) >= 4:
                    sim = _acronym_similarity(tok, ref)
                    tok_phon = _phonetic_acr(tok)
                    phon_match = (
                        len(tok_phon) >= 4
                        and len(ref_phon) >= 4
                        and tok_phon[0] == ref_phon[0]
                        and tok_phon[-2:] == ref_phon[-2:]
                        and abs(len(tok_phon) - len(ref_phon)) <= 2
                    )
                    suffix_sim = (
                        len(ntok) >= 3
                        and ntok[-3:] == ref_norm[-3:]
                        and abs(len(ntok) - len(ref_norm)) <= 2
                    )
                    if sim >= 0.72 or suffix_sim or phon_match:
                        cleaned = cleaned[: m.start()] + ref + cleaned[m.end() :]
                        applied[tok] = ref

    # 3. CJK proper-noun homophone lock (e.g. 文明湖/未名胡 -> 未名湖, 哈尔逊河 -> 哈德逊河, 安普 -> 安溥)
    cjk_refs = [t for t in terms if len(t) >= 2 and all("\u4e00" <= ch <= "\u9fff" for ch in t)]
    for ref in sorted(cjk_refs, key=len, reverse=True):
        rlen = len(ref)
        chars = list(cleaned)
        i = 0
        out_chars: list[str] = []
        while i < len(chars):
            if i + rlen <= len(chars):
                win = "".join(chars[i : i + rlen])
                if win != ref and all("\u4e00" <= c <= "\u9fff" for c in win):
                    exact_matches = sum(1 for a, b in zip(win, ref) if a == b)
                    phonetic_matches = sum(1 for a, b in zip(win, ref) if _same_or_homophone(a, b))
                    # Require all characters phonetically compatible AND >= 1 exact (for 2-char names, 1 exact + 1 homophone)
                    if (phonetic_matches == rlen and exact_matches >= 1) or (
                        rlen >= 4 and exact_matches >= rlen - 1 and win[-1] == ref[-1]
                    ):
                        out_chars.append(ref)
                        applied[win] = ref
                        i += rlen
                        continue
            out_chars.append(chars[i])
            i += 1
        cleaned = "".join(out_chars)

    return cleaned, applied


def lock_cross_cue_entities(texts: list[str], glossary: list[str] | None = None) -> list[str]:
    """Ensure identical proper nouns/acronyms share 100% consistent canonical spelling across all cues."""
    canonical_by_norm: dict[str, str] = {}
    for g in glossary or []:
        g_clean = str(g or "").strip()
        # Only index single-token Latin glossary entities here (multi-word names like "Michelle Yeoh" are already locked)
        if " " in g_clean:
            continue
        ng = _norm_key(g_clean)
        if len(ng) >= 3 and ng not in _COMMON_EN_STOPWORDS and re.search(r"[A-Za-z]", g_clean):
            canonical_by_norm[ng] = g_clean

    # Discover dominant spelling for repeated explicit technical/acronym entities across the clip
    counts: dict[str, dict[str, int]] = {}
    token_re = re.compile(r"(?<![A-Za-z0-9])[A-Za-z][A-Za-z0-9\-]{2,18}(?![A-Za-z0-9])")
    for txt in texts:
        for m in token_re.finditer(txt):
            tok = m.group(0)
            nt = _norm_key(tok)
            if len(nt) >= 3 and nt not in _COMMON_EN_STOPWORDS:
                counts.setdefault(nt, {})
                counts[nt][tok] = counts[nt].get(tok, 0) + 1

    for nt, variants in counts.items():
        if nt in canonical_by_norm or len(variants) <= 1:
            continue
        # Only auto-lock non-glossary tokens when at least one variant has explicit acronym/mixedCase/hyphen/digit structure
        # (never lock ordinary sentence-initial capitalized words like "You"/"you" or "When"/"when")
        has_entity_shape = any(
            "-" in v or any(ch.isdigit() for ch in v) or v.isupper() or any(ch.isupper() for ch in v[1:])
            for v in variants
        )
        if not has_entity_shape:
            continue
        best = max(
            variants.items(),
            key=lambda kv: ("-" in kv[0], kv[0].isupper() or any(c.isupper() for c in kv[0][1:]), kv[1]),
        )[0]
        canonical_by_norm[nt] = best

    if not canonical_by_norm:
        return texts

    locked: list[str] = []
    for txt in texts:
        def _repl(m: re.Match[str]) -> str:
            tok = m.group(0)
            if tok.lower() in _COMMON_EN_STOPWORDS:
                return tok
            return canonical_by_norm.get(_norm_key(tok), tok)

        locked.append(token_re.sub(_repl, txt))
    return locked


def _atomic_zh_tokens(text: str, glossary: list[str] | None = None) -> list[str]:
    """Split bilingual Chinese text into indivisible semantic atoms:
    - Numbers + currency/sign/units (e.g. ``83.5%``, ``$50B``, ``2026年``, ``1000×``)
    - Complete English / hyphenated entities (e.g. ``ARC-AGI``, ``OpenAI``)
    - Authoritative glossary phrases
    - 2–4 character Chinese compounds via ``cjk_segment.break_units``
    """
    clean = re.sub(r"\s+", " ", str(text or "")).strip()
    if not clean:
        return []

    # Protect glossary terms + numeric/unit & Latin spans with placeholders before CJK lexicon segmentation
    protected_spans: list[str] = []
    glossary_sorted = sorted(
        [g.strip() for g in (glossary or []) if len(str(g or "").strip()) >= 2],
        key=len,
        reverse=True,
    )
    parts_pat: list[str] = [re.escape(g) for g in glossary_sorted]
    parts_pat.append(_ATOMIC_PROTECT_RE.pattern)
    master_re = re.compile("|".join(parts_pat))

    tokens: list[str] = []
    pos = 0
    for m in master_re.finditer(clean):
        if m.start() > pos:
            prefix = clean[pos : m.start()]
            tokens.extend(_segment_cjk_fragment(prefix))
        atom = m.group(0).strip()
        if atom:
            protected_spans.append(atom)
            tokens.append(atom)
        pos = m.end()
    if pos < len(clean):
        tokens.extend(_segment_cjk_fragment(clean[pos:]))

    # Glue trailing punctuation onto preceding token only when punctuation is a single mark,
    # or keep punctuation as its own token so line-break logic handles it cleanly without splitting atoms.
    return [t for t in tokens if t and not t.isspace()]


def _segment_cjk_fragment(fragment: str) -> list[str]:
    out: list[str] = []
    for chunk in re.findall(r"[\u4e00-\u9fff]+|[^\s\u4e00-\u9fff]", fragment):
        if _CJK_RE.match(chunk):
            out.extend(cjk_segment.break_units(chunk))
        else:
            out.append(chunk)
    return out


def split_atomic_short_lines(
    text: str,
    *,
    language: str = "zh",
    max_zh_units: float = 12.5,
    max_en_words: int = 5,
    max_en_chars: int = 26,
    glossary: list[str] | None = None,
) -> list[str]:
    """Split text into crisp single-line short captions obeying hard width & atomic token rules."""
    clean = re.sub(r"\s+", " ", str(text or "")).strip()
    if not clean:
        return []

    if language != "zh" and not _CJK_RE.search(clean):
        raw_words = [w for w in clean.split(" ") if w]
        if len(raw_words) <= max_en_words and len(clean) <= max_en_chars:
            return [clean]

        # Tokenize keeping number + magnitude unit ("$50 billion", "10 billion", "three months") indivisible
        en_atoms: list[str] = []
        pos = 0
        for m in _EN_ATOMIC_MAGNITUDE_RE.finditer(clean):
            if m.start() > pos:
                en_atoms.extend(w for w in clean[pos : m.start()].split(" ") if w)
            en_atoms.append(m.group(0).strip())
            pos = m.end()
        if pos < len(clean):
            en_atoms.extend(w for w in clean[pos:].split(" ") if w)

        chunks: list[str] = []
        buf: list[str] = []
        buf_word_count = 0
        for atom in en_atoms:
            atom_wc = len(atom.split(" "))
            cand = " ".join(buf + [atom])
            if buf and (buf_word_count + atom_wc > max_en_words or len(cand) > max_en_chars):
                chunks.append(" ".join(buf))
                buf = [atom]
                buf_word_count = atom_wc
            else:
                buf.append(atom)
                buf_word_count += atom_wc
                if atom[-1:] in ",.!?;:" and buf_word_count >= 3:
                    chunks.append(" ".join(buf))
                    buf = []
                    buf_word_count = 0
        if buf:
            rem_str = " ".join(buf)
            if (
                chunks
                and buf_word_count == 1
                and len(chunks[-1].split(" ")) + 1 <= max_en_words
                and len(chunks[-1]) + 1 + len(rem_str) <= max_en_chars
            ):
                chunks[-1] = f"{chunks[-1]} {rem_str}"
            else:
                chunks.append(rem_str)
        return chunks

    if _display_units(clean) <= max_zh_units:
        return [clean]

    tokens = _atomic_zh_tokens(clean, glossary=glossary)
    punct_set = set("，。！？、；：,.;:?!")
    orphan_particles = set("的吧了呢吗啊嘛呀着过")

    def _join_tokens(tok_list: list[str]) -> str:
        s = ""
        for t in tok_list:
            is_p = len(t) == 1 and t in punct_set
            sep = ""
            if s and not is_p:
                pc = s[-1]
                p_asc = pc.isascii() and (pc.isalnum() or pc in "%$+")
                c_asc = t[0].isascii() and (t[0].isalnum() or t[0] in "$+-")
                if p_asc and c_asc:
                    sep = " "
                elif p_asc != c_asc and pc not in "，。！？、；：（(“\"'":
                    sep = " "
            s = f"{s}{sep}{t}"
        return s.strip()

    chunk_lists: list[list[str]] = []
    cur_list: list[str] = []
    for idx, tok in enumerate(tokens):
        is_punct = len(tok) == 1 and tok in punct_set
        cand_str = _join_tokens(cur_list + [tok])
        if cur_list and _display_units(cand_str) > max_zh_units and not is_punct:
            chunk_lists.append(cur_list)
            cur_list = [tok]
        elif cur_list and is_punct and _display_units(cand_str) > max_zh_units:
            chunk_lists.append(cur_list)
            cur_list = []
        else:
            cur_list.append(tok)
            cur_str = _join_tokens(cur_list)
            if is_punct and _display_units(cur_str) >= max_zh_units * 0.55 and idx < len(tokens) - 1:
                chunk_lists.append(cur_list)
                cur_list = []

    if cur_list:
        chunk_lists.append(cur_list)

    # Rebalance trailing 1-char particle orphans ("的", "吧", "了", etc.) without exceeding max_zh_units
    i = 1
    while i < len(chunk_lists):
        rem_str = _join_tokens(chunk_lists[i])
        core_rem = rem_str.strip("，。！？、；：,.;:?!")
        is_orphan = (len(core_rem) == 1 and core_rem in orphan_particles) or _display_units(rem_str) <= 1.2
        merged_str = _join_tokens(chunk_lists[i - 1] + chunk_lists[i])
        if _display_units(rem_str) <= 2.5 and _display_units(merged_str) <= max_zh_units:
            chunk_lists[i - 1] = chunk_lists[i - 1] + chunk_lists[i]
            chunk_lists.pop(i)
            continue
        if is_orphan and len(chunk_lists[i - 1]) >= 2:
            # Pull the trailing word from previous chunk so orphan particle forms a natural 2-4 char tail phrase
            pulled = chunk_lists[i - 1].pop()
            rebalanced = [pulled] + chunk_lists[i]
            if _display_units(_join_tokens(rebalanced)) <= max_zh_units and _join_tokens(chunk_lists[i - 1]):
                chunk_lists[i] = rebalanced
            else:
                chunk_lists[i - 1].append(pulled)
        i += 1

    return [_join_tokens(cl) for cl in chunk_lists if _join_tokens(cl)]


def _enforce_monotonic_srt_blocks(blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Clamp each block's ``end <= next_block.start`` so overlapping raw Whisper cues leave 0 timestamp inversions."""
    if not blocks:
        return blocks
    spans: list[list[float]] = []
    for b in blocks:
        s_raw, e_raw = [x.strip() for x in b["timestamp"].split("-->")]
        st = round(_ts_to_sec(s_raw), 3)
        ed = round(max(st + 0.08, _ts_to_sec(e_raw)), 3)
        spans.append([st, ed])

    for i in range(len(spans) - 1):
        s_cur, e_cur = spans[i]
        s_nxt, e_nxt = spans[i + 1]
        if s_nxt < s_cur + 0.08:
            s_nxt = round(s_cur + 0.08, 3)
            e_nxt = max(e_nxt, round(s_nxt + 0.08, 3))
            spans[i + 1] = [s_nxt, e_nxt]
        if e_cur > s_nxt:
            spans[i][1] = s_nxt

    out: list[dict[str, Any]] = []
    for idx, (b, (st, ed)) in enumerate(zip(blocks, spans), start=1):
        out.append(
            {
                "index": str(idx),
                "timestamp": f"{_sec_to_ts(st)} --> {_sec_to_ts(max(st + 0.08, ed))}",
                "text": b["text"],
            }
        )
    return out


def resegment_atomic_short_captions(
    srt_path: Path,
    out_path: Path | None = None,
    *,
    language: str = "zh",
    max_zh_units: float = 12.5,
    max_en_words: int = 5,
    max_en_chars: int = 26,
    glossary: list[str] | None = None,
) -> Path:
    """Resegment SRT into atomic short-video captions (delegating baseline pass + strict atomic compound guard)."""
    target = out_path or srt_path
    # First run proven baseline resegmenter, then refine from original blocks with lexicon-backed atomic splitter
    if target != srt_path:
        shutil.copy2(srt_path, target)
    blocks = _parse_srt_blocks(srt_path.read_text(encoding="utf-8"))
    if not blocks:
        resegment_srt_for_shorts(
            srt_path,
            target,
            language=language,
            max_zh_units=max_zh_units,
            max_en_words=max_en_words,
            max_en_chars=max_en_chars,
        )
        return target

    # Stitch cross-cue dangling currency/number + leading magnitude unit (e.g. "...what is that? $10" + "billion dollars...")
    _dangling_num_end_re = re.compile(r"^(.*\S)\s+([¥$€£+\-]?\d+(?:[.,]\d+)*)\s*$")
    _leading_unit_start_re = re.compile(
        r"^(trillions?|billions?|millions?|thousands?|percent|gigawatts?|megawatts?)\b",
        re.IGNORECASE,
    )
    for bi in range(len(blocks) - 1):
        m_end = _dangling_num_end_re.match(blocks[bi]["text"].strip())
        if m_end and _leading_unit_start_re.match(blocks[bi + 1]["text"].strip()):
            blocks[bi]["text"] = m_end.group(1).strip()
            blocks[bi + 1]["text"] = f"{m_end.group(2)} {blocks[bi + 1]['text'].strip()}"

    new_blocks: list[dict[str, Any]] = []
    idx = 0
    for b in blocks:
        s_raw, e_raw = [x.strip() for x in b["timestamp"].split("-->")]
        st, ed = _ts_to_sec(s_raw), _ts_to_sec(e_raw)
        if ed <= st:
            ed = st + 0.35
        dur = max(0.25, ed - st)
        parts = split_atomic_short_lines(
            b["text"],
            language=language,
            max_zh_units=max_zh_units,
            max_en_words=max_en_words,
            max_en_chars=max_en_chars,
            glossary=glossary,
        )
        if not parts:
            continue
        weights = [max(1.0, _display_units(p)) for p in parts]
        total_w = sum(weights)
        cur_t = st
        for p_idx, (p, w) in enumerate(zip(parts, weights)):
            nxt_t = ed if p_idx == len(parts) - 1 else min(ed, cur_t + dur * (w / total_w))
            idx += 1
            new_blocks.append(
                {
                    "index": str(idx),
                    "timestamp": f"{_sec_to_ts(cur_t)} --> {_sec_to_ts(max(cur_t + 0.12, nxt_t))}",
                    "text": p,
                }
            )
            cur_t = nxt_t

    new_blocks = _enforce_monotonic_srt_blocks(new_blocks)
    target.write_text(_format_srt_blocks(new_blocks), encoding="utf-8")
    return target


def detect_cold_open(
    captions: list[CaptionCue],
    *,
    language: str = "zh",
    title: str = "",
    description: str = "",
    glossary: list[str] | None = None,
) -> tuple[bool, str]:
    """Detect opening sentences (0.0–3.5s) starting with antecedent-free pronouns or abrupt conjunctions.

    Returns ``(requires_context_strap, context_strap_text)`` where ``context_strap_text`` is
    strictly ``<= 16`` Chinese characters or ``<= 8`` English words and avoids spoiling conclusions.
    """
    opening_cues = [c for c in captions if c.start <= 3.5 and c.text.strip()]
    if not opening_cues:
        return False, ""

    first_text = opening_cues[0].text.strip()
    if language == "zh" or _CJK_RE.search(first_text):
        probed = _LEADING_FILLER_ZH_RE.sub("", first_text).lstrip("，,。、 ")
        is_cold = bool(_COLD_OPEN_ZH_RE.search(probed))
    else:
        probed = _LEADING_FILLER_EN_RE.sub("", first_text).lstrip(",. ")
        is_cold = bool(_COLD_OPEN_EN_RE.search(probed))

    if not is_cold:
        return False, ""

    strap = _synthesize_context_strap(
        captions=captions,
        language=language,
        title=title,
        description=description,
        glossary=glossary,
    )
    return True, strap


def _synthesize_context_strap(
    *,
    captions: list[CaptionCue],
    language: str,
    title: str,
    description: str,
    glossary: list[str] | None,
) -> str:
    """Synthesize a non-spoiler editorial context strap (<=16 ZH chars / <=8 EN words)."""
    full_text = " ".join(c.text for c in captions)
    clean_title = re.sub(r"\s+", " ", str(title or "")).strip()
    clean_desc = re.sub(r"\s+", " ", str(description or "")).strip()
    terms = [str(g).strip() for g in (glossary or []) if str(g).strip()]

    if language == "zh":
        def _clean_zh_strap(raw_s: str, limit: int = 16) -> str:
            s = raw_s.strip()
            if len(s) > limit:
                # Truncate without slicing mid-ASCII token (e.g. ARC-AGI)
                cut = s[:limit]
                if len(s) > limit and s[limit - 1].isascii() and s[limit].isascii() and s[limit].isalnum():
                    cut = re.sub(r"[A-Za-z0-9\-]+$", "", cut)
                s = cut
            # Strip trailing punctuation and dangling conjunctions/prepositions/particles
            prev = None
            while s and s != prev:
                prev = s
                s = re.sub(r"[·，,：:—\-\s与和及的在对从向或而且并而把被给让着于]+$", "", s)
            return s

        # Prefer non-spoiler topic clauses from title -> glossary + topic -> transcript nouns
        # Do NOT split ASCII word-internal hyphens like ARC-AGI!
        title_split_re = re.compile(r"[｜|：:—，,。！？!?]|(?<![A-Za-z0-9])-(?![A-Za-z0-9])")
        candidates: list[str] = []
        if clean_title:
            clauses = [
                cl.strip()
                for cl in title_split_re.split(clean_title)
                if cl.strip()
            ]
            for cl in clauses:
                # Remove standalone spoiler numbers/percentages while keeping versioned model names if any
                no_num = re.sub(r"(?<![A-Za-z\s])\d+(?:\.\d+)?%?", "", cl).strip()
                cleaned_cl = _clean_zh_strap(no_num, 16)
                if 4 <= len(cleaned_cl) <= 16:
                    candidates.append(cleaned_cl)
            cleaned_full = _clean_zh_strap(clean_title, 16)
            if 4 <= len(cleaned_full) <= 16:
                candidates.append(cleaned_full)

        if not candidates and clean_desc:
            first_cl = title_split_re.split(clean_desc)[0].strip()
            cleaned_desc = _clean_zh_strap(first_cl, 16)
            if 4 <= len(cleaned_desc) <= 16:
                candidates.append(cleaned_desc)

        if not candidates and terms:
            anchor = terms[0][:10]
            suffix = "核心背景与脉络" if len(anchor) <= 8 else "背景导读"
            combined = f"{anchor}·{suffix}" if len(anchor) + 1 + len(suffix) <= 16 else f"{anchor}{suffix}"
            candidates.append(_clean_zh_strap(combined, 16))

        if not candidates:
            # Extract salient multi-char CJK topic nouns from middle of transcript (non-opening, non-ending spoiler)
            mid_cues = captions[1 : max(2, len(captions) - 1)] or captions
            mid_blob = " ".join(c.text for c in mid_cues)
            words = [
                w
                for w in cjk_segment.break_units(mid_blob)
                if len(w) >= 2 and not any(ch.isdigit() for ch in w) and not _COLD_OPEN_ZH_RE.match(w)
            ]
            uniq: list[str] = []
            for w in words:
                if w not in uniq:
                    uniq.append(w)
                if len(uniq) >= 3:
                    break
            topic = "·".join(uniq[:2]) if uniq else "访谈核心话题导读"
            if len(topic) < 5:
                topic = f"{topic}背景导读"
            candidates.append(_clean_zh_strap(topic, 16))

        chosen = _clean_zh_strap(candidates[0], 16)
        return chosen or "核心议题背景导读"

    # English strap: <= 8 words, non-spoiler
    if clean_title:
        clause = re.split(r"[|:\-—!?]", clean_title)[0].strip()
        words = [w for w in clause.split() if not any(ch.isdigit() for ch in w)] or clause.split()
        if words:
            return " ".join(words[:8])
    if clean_desc:
        clause = re.split(r"[.,;!?]", clean_desc)[0].strip()
        words = [w for w in clause.split() if not any(ch.isdigit() for ch in w)] or clause.split()
        if words:
            return " ".join(words[:8])
    if terms:
        base = " ".join(terms[:2]).split()
        strap_words = (base + ["Context", "&", "Overview"])[:8]
        return " ".join(strap_words)

    en_tokens = [
        w
        for w in re.findall(r"[A-Za-z]{4,}", full_text)
        if w.lower() not in {"this", "that", "they", "have", "with", "from", "what", "when", "were", "been", "because"}
    ]
    if en_tokens:
        uniq_en: list[str] = []
        for w in en_tokens:
            if w.lower() not in {u.lower() for u in uniq_en}:
                uniq_en.append(w.capitalize())
            if len(uniq_en) >= 4:
                break
        return ("Topic: " + " ".join(uniq_en))[:64].rsplit(" ", 0)[0] if len(uniq_en) <= 7 else " ".join(uniq_en[:8])
    return "Editorial Topic Context & Background"


def _detect_english_or_question_tail(
    video_path: Path,
    duration: float,
    srt_cues: list[dict[str, float | str]],
    *,
    noise_db: int = -30,
    min_valley_sec: float = 0.20,
    max_fragment_sec: float = 1.8,
) -> dict[str, float | str] | None:
    """Supplement ``boundaries.detect_trailing_residual_fragment`` for EN dangling conjunctions & host cut-ins."""
    if len(srt_cues) < 2 or duration < 4.5:
        return None
    last = srt_cues[-1]
    l_start = float(last.get("start", duration))
    l_end = float(last.get("end", duration))
    l_txt = str(last.get("text") or "").strip()
    frag_dur = max(0.0, duration - l_start)
    if frag_dur > max_fragment_sec:
        return None
    is_host_cut = l_txt.startswith(">>") or (l_txt.endswith(("?", "？")) and frag_dur <= 1.6)
    is_en_dangling = bool(_EN_DANGLING_TAIL_RE.search(l_txt)) and len(l_txt.split()) <= 4
    if not (is_host_cut or is_en_dangling):
        return None

    prev_end = float(srt_cues[-2].get("end", 0.0))
    gaps = boundaries.audio_silences(video_path, noise_db=noise_db, min_sec=min_valley_sec)(
        max(0.0, prev_end - 0.8),
        min(duration, l_end),
    )
    valley = next(
        (g for g in gaps if prev_end - 0.8 <= g[0] <= l_start + 1.0 and (g[1] - g[0]) >= min_valley_sec),
        None,
    )
    gap_before = l_start - prev_end
    if valley is None and gap_before < 0.18:
        return None
    trim_end = round(
        (valley[0] + min(0.24, (valley[1] - valley[0]) * 0.5))
        if valley
        else (prev_end + min(0.22, gap_before * 0.5)),
        3,
    )
    trim_end = max(prev_end - 0.15, min(duration - 0.08, trim_end))
    return {
        "dropped_text": l_txt,
        "prev_end": round(prev_end, 3),
        "frag_start": round(l_start, 3),
        "frag_end": round(l_end, 3),
        "trim_end": round(trim_end, 3),
    }


def _detect_silent_outro_bumper_tail(
    video_path: Path,
    duration: float,
    srt_cues: list[dict[str, float | str]],
    *,
    word_timestamps: list[WordTimestamp | dict[str, Any]] | None = None,
    noise_db: int = -30,
    min_post_speech_sec: float = 0.45,
    max_trim_sec: float = 1.8,
) -> dict[str, float | str] | None:
    """Detect a pure silent post-speech outro credit bumper occurring after ``last_word_end + 0.35s``.

    Never trims active speech with lower-thirds (e.g. when ``last_word_end`` reaches near ``duration``);
    only trims when trailing audio after ``last_word_end + 0.20s`` is acoustically silent AND a wide
    credit/outro graphic occupies ``[last_word_end + 0.35s, duration]``.
    """
    if not srt_cues or duration < 3.5:
        return None
    last_cue_end = max(float(c.get("end", 0.0)) for c in srt_cues)
    last_word_end = last_cue_end
    if word_timestamps:
        w_ends: list[float] = []
        for item in word_timestamps:
            if isinstance(item, WordTimestamp):
                w_ends.append(float(item.end))
            elif isinstance(item, dict):
                w_ends.append(float(item.get("end", 0.0)))
            else:
                w_ends.append(float(getattr(item, "end", 0.0)))
        if w_ends:
            last_word_end = max(last_cue_end, max(w_ends))

    tail_gap = duration - last_word_end
    if tail_gap < min_post_speech_sec or tail_gap > max_trim_sec + 0.35:
        return None

    # Confirm post-speech tail is acoustically silent (no uncaptioned speech)
    probe_lo = max(0.0, last_word_end + 0.15)
    gaps = boundaries.audio_silences(video_path, noise_db=noise_db, min_sec=0.25)(probe_lo, duration)
    silent_dur = sum(max(0.0, min(duration, e) - max(probe_lo, s)) for s, e in gaps)
    if silent_dur < max(0.25, (duration - probe_lo) * 0.60):
        return None

    from backend.services.studio.automotion.stage1_profiler import detect_native_wide_graphic_zones

    wide_zones = detect_native_wide_graphic_zones(video_path, duration_sec=duration, pad_sec=0.05)
    bumper_start_floor = last_word_end + 0.35
    has_outro_bumper = any(z_end >= bumper_start_floor + 0.20 and z_start <= duration for z_start, z_end in wide_zones)
    if not has_outro_bumper:
        return None

    trim_end = round(min(duration - 0.08, last_word_end + 0.30), 3)
    if duration - trim_end > max_trim_sec or duration - trim_end < 0.12:
        return None
    return {
        "dropped_text": "",
        "prev_end": round(last_word_end, 3),
        "frag_start": round(duration + 1.0, 3),  # Do not drop the final spoken cue!
        "frag_end": round(duration, 3),
        "trim_end": trim_end,
    }


def _decode_voice_band_rms_25ms(
    video_path: Path,
    *,
    lo: float = 0.0,
    hi: float | None = None,
) -> np.ndarray:
    """Decode ``16kHz`` mono ``280–3400Hz`` voice-band PCM and return ``25ms`` short-time RMS array."""
    cmd = [
        get_ffmpeg_path(),
        "-v",
        "error",
        *render_limits.input_args(),
    ]
    if lo > 0.001:
        cmd += ["-ss", f"{lo:.3f}"]
    if hi is not None and hi > lo + 0.05:
        cmd += ["-t", f"{hi - lo:.3f}"]
    cmd += [
        "-i",
        str(video_path),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-af",
        "highpass=f=280,lowpass=f=3400",
        "-f",
        "s16le",
        "-",
    ]
    cmd, priority = render_limits.low_priority(cmd)
    try:
        raw = subprocess.run(cmd, capture_output=True, timeout=45, check=False, **priority).stdout
    except (OSError, subprocess.SubprocessError):
        return np.zeros(0, dtype=np.float32)
    if not raw or len(raw) < 800:
        return np.zeros(0, dtype=np.float32)
    samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    hop = 400  # 25ms @ 16kHz
    n_f = samples.size // hop
    if n_f <= 0:
        return np.zeros(0, dtype=np.float32)
    return np.sqrt(np.mean(samples[: n_f * hop].reshape(n_f, hop) ** 2, axis=1)).astype(np.float32)


def _find_voice_valleys_in_range(
    vb_rms: np.ndarray,
    lo: float,
    hi: float,
    *,
    global_p12: float,
    global_p80: float,
    min_valley_sec: float = 0.15,
) -> list[tuple[float, float, float]]:
    """Return ``[(v_start, v_end, mean_rms), ...]`` of voice-band quiet valleys inside ``[lo, hi]``."""
    if vb_rms.size < 4 or hi <= lo + 0.05:
        return []
    i0 = max(0, int(lo / 0.025))
    i1 = min(int(vb_rms.size), int(round(hi / 0.025)) + 1)
    if i1 - i0 < 3:
        return []
    seg = vb_rms[i0:i1]
    loc_p15 = float(np.percentile(seg, 15))
    thr = max(0.009, min(max(0.022, global_p80 * 0.36), max(global_p12 * 1.65, loc_p15 * 1.45) + 0.006))
    min_frames = max(2, int(round(min_valley_sec / 0.025)))

    out: list[tuple[float, float, float]] = []
    run_s: int | None = None
    for k, val in enumerate(seg):
        if float(val) <= thr and run_s is None:
            run_s = k
        elif float(val) > thr and run_s is not None:
            if k - run_s >= min_frames:
                vs = round((i0 + run_s) * 0.025, 3)
                ve = round((i0 + k) * 0.025, 3)
                out.append((vs, ve, float(np.mean(seg[run_s:k]))))
            run_s = None
    if run_s is not None and (len(seg) - run_s) >= min_frames:
        vs = round((i0 + run_s) * 0.025, 3)
        ve = round((i0 + len(seg)) * 0.025, 3)
        out.append((vs, ve, float(np.mean(seg[run_s:]))))
    return out


def _try_extend_dangling_clip_from_parent(
    parent_video_path: str | Path | None,
    clip_start_in_parent_sec: float | None,
    *,
    orig_dur: float,
    raw_blocks: list[dict[str, Any]],
    out_dir: Path,
    max_extend_sec: float = 6.0,
) -> tuple[Path | None, float, bool]:
    """If parent media is available and clip ended mid-sentence, extend up to ``+6.0s`` to the next speech pause."""
    if not parent_video_path or clip_start_in_parent_sec is None or not raw_blocks:
        return None, orig_dur, False
    p_path = Path(parent_video_path).expanduser().resolve()
    if not p_path.is_file() or float(clip_start_in_parent_sec) < 0.0:
        return None, orig_dur, False
    last_txt = str(raw_blocks[-1].get("text") or "").strip()
    if not boundaries.is_dangling_eof_clause(last_txt):
        return None, orig_dur, False

    p_w, p_h, p_dur = _probe_media(p_path)
    clip_end_parent = float(clip_start_in_parent_sec) + orig_dur
    avail = p_dur - clip_end_parent
    if avail < 0.40:
        return None, orig_dur, False

    probe_hi = min(p_dur, clip_end_parent + max_extend_sec)
    vb_ext = _decode_voice_band_rms_25ms(p_path, lo=max(0.0, clip_end_parent - 0.5), hi=probe_hi)
    if vb_ext.size < 16:
        return None, orig_dur, False

    base_t = max(0.0, clip_end_parent - 0.5)
    p12 = float(np.percentile(vb_ext, 12))
    p80 = float(np.percentile(vb_ext, 80))
    valleys = _find_voice_valleys_in_range(
        vb_ext,
        0.55,
        probe_hi - base_t,
        global_p12=p12,
        global_p80=p80,
        min_valley_sec=0.26,
    )
    if not valleys:
        return None, orig_dur, False

    v_s, v_e, _ = valleys[0]
    new_end_parent = min(p_dur, base_t + v_s + min(0.38, (v_e - v_s) * 0.65))
    ext_sec = round(new_end_parent - clip_end_parent, 3)
    if ext_sec < 0.30 or ext_sec > max_extend_sec + 0.2:
        return None, orig_dur, False

    extended_mp4 = out_dir / "extended_from_parent.mp4"
    new_total_dur = round(orig_dur + ext_sec, 3)
    _trim_media_with_audio_fades(
        p_path,
        extended_mp4,
        width=p_w,
        height=p_h,
        head_trim_sec=round(float(clip_start_in_parent_sec), 3),
        new_duration_sec=new_total_dur,
        fade_in_sec=0.020,
        fade_out_sec=0.120,
    )
    _, _, actual_d = _probe_media(extended_mp4)
    return extended_mp4, round(actual_d if actual_d > 0 else new_total_dur, 3), True


def _detect_semantic_narrative_rollback(
    raw_blocks: list[dict[str, Any]],
    *,
    orig_dur: float,
    head_trim_sec: float,
    vb_rms: np.ndarray,
    max_rollback_sec: float = 14.0,
) -> dict[str, Any] | None:
    """Detect multi-cue trailing host questions, unanswered topic pivots, or EOF dangling clauses.

    Unlike the ``1.8s`` micro-fragment trim, semantic rollback operates on full sentence spans up to
    ``max_rollback_sec`` (``14.0s``) while preserving ``>= max(10.0s, 0.55 * orig_dur)`` of core content,
    splitting multi-sentence SRT blocks cleanly at inner sentence periods when needed.
    """
    if not raw_blocks or orig_dur < 7.0:
        return None

    rows: list[boundaries.Row] = []
    block_indices: list[int] = []
    for bi, b in enumerate(raw_blocks):
        s_raw, e_raw = [x.strip() for x in b["timestamp"].split("-->")]
        st, ed = _ts_to_sec(s_raw), _ts_to_sec(e_raw)
        txt = str(b.get("text") or "").strip()
        if ed <= head_trim_sec + 0.05 or not txt:
            continue
        rows.append((st, ed, txt))
        block_indices.append(bi)

    if len(rows) < 2:
        return None

    eff_dur = max(1.0, orig_dur - head_trim_sec)
    min_kept_end = head_trim_sec + (max(10.0, 0.55 * eff_dur) if orig_dur >= 14.0 else 0.52 * eff_dur)
    has_punct = boundaries.punctuated(rows)
    spans = boundaries._build_sentence_spans(rows, 0, len(rows) - 1, len(rows[-1][2]), has_punct)
    if len(spans) < 2:
        return None

    chosen_action: ClosureAction | None = None
    land_span_idx: int | None = None
    reason = ""

    # 1. Trailing unanswered question or host follow-up question + short (<= 9.5s) answer stub
    for idx_s in range(len(spans) - 1, 0, -1):
        sr, so, er, eo, stxt = spans[idx_s]
        sp_start = boundaries._span_start_time(rows, sr, so)
        sp_end = boundaries._span_end_time(rows, er, eo)
        if orig_dur - sp_start > max_rollback_sec + 2.0:
            break
        if boundaries.is_question_clause(stxt):
            stub_after_q = rows[-1][1] - sp_end
            tail_after_q_txt = " ".join(sp[4] for sp in spans[idx_s + 1 :])
            max_stub = 11.5 if boundaries.is_dangling_eof_clause(tail_after_q_txt) else 9.5
            if stub_after_q <= max_stub:
                cand_land = idx_s - 1
                while cand_land > 0 and boundaries.is_question_clause(spans[cand_land][4]):
                    cand_land -= 1
                if not boundaries.is_question_clause(spans[cand_land][4]):
                    cand_end = boundaries._span_end_time(rows, spans[cand_land][2], spans[cand_land][3])
                    if cand_end >= min_kept_end and (orig_dur - cand_end) <= max_rollback_sec + 0.5:
                        chosen_action = "rollback_question_stub"
                        land_span_idx = cand_land
                        reason = "Rolled back trailing unanswered host question / follow-up stub to prior complete answer."
            break

    # 2. Trailing unanswered declarative topic-pivot opener (e.g. "Another version of this for the US is...")
    if chosen_action is None:
        for idx_s in range(len(spans) - 1, 0, -1):
            sr, so, _, _, stxt = spans[idx_s]
            sp_start = boundaries._span_start_time(rows, sr, so)
            if orig_dur - sp_start > max_rollback_sec:
                break
            if boundaries.is_topic_pivot_opener(stxt):
                cand_land = idx_s - 1
                cand_txt = spans[cand_land][4]
                cand_end = boundaries._span_end_time(rows, spans[cand_land][2], spans[cand_land][3])
                if (
                    cand_end >= min_kept_end
                    and not boundaries.is_dangling_eof_clause(cand_txt)
                    and not boundaries.is_question_clause(cand_txt)
                ):
                    chosen_action = "rollback_topic_pivot"
                    land_span_idx = cand_land
                    reason = "Rolled back unanswered trailing topic-pivot opener to preceding closed thesis."
                break

    # 3. Syntactically truncated / dangling EOF clause (e.g. "A country can't just spend... and interest and it...")
    if chosen_action is None:
        last_span_txt = spans[-1][4]
        last_row_txt = rows[-1][2].strip()
        is_short_conj = (
            (orig_dur - rows[-1][0]) <= 2.4
            and (
                bool(boundaries._DANGLING_TAIL_RE.search(last_row_txt))
                or (bool(_EN_DANGLING_TAIL_RE.search(last_row_txt)) and len(last_row_txt.split()) <= 5)
            )
        )
        if boundaries.is_dangling_eof_clause(last_span_txt) or is_short_conj:
            cand_land = len(spans) - 2
            while cand_land >= 0:
                cand_txt = spans[cand_land][4]
                cand_end = boundaries._span_end_time(rows, spans[cand_land][2], spans[cand_land][3])
                if orig_dur - cand_end > max_rollback_sec or cand_end < min_kept_end:
                    break
                if not boundaries.is_dangling_eof_clause(cand_txt) and not boundaries.is_question_clause(cand_txt):
                    chosen_action = "rollback_dangling_clause"
                    land_span_idx = cand_land
                    reason = "Rolled back syntactically truncated EOF clause to last complete sentence closure."
                    break
                cand_land -= 1

    if chosen_action is None or land_span_idx is None:
        return None

    _, _, land_er, land_eo, _ = spans[land_span_idx]
    dropped_text = " ".join(sp[4] for sp in spans[land_span_idx + 1 :]).strip()
    row_s, row_e, full_row_txt = rows[land_er]
    is_inner_split = land_eo < len(full_row_txt.rstrip())

    p12 = float(np.percentile(vb_rms, 12)) if vb_rms.size >= 8 else 0.005
    p80 = float(np.percentile(vb_rms, 80)) if vb_rms.size >= 8 else 0.08

    if is_inner_split:
        kept_row_txt = full_row_txt[:land_eo].strip()
        before_ns = len(re.sub(r"\s+", "", kept_row_txt))
        after_ns = len(re.sub(r"\s+", "", full_row_txt[land_eo:]))
        is_cjk = bool(_CJK_RE.search(full_row_txt))
        lo_b = max(row_s + 0.25, row_s + before_ns * (0.095 if is_cjk else 0.048))
        hi_b = max(lo_b + 0.30, min(row_e - 0.10, row_e - after_ns * (0.070 if is_cjk else 0.022)))
        char_est = boundaries._time_at(rows[land_er], land_eo)
        valleys = _find_voice_valleys_in_range(
            vb_rms,
            max(head_trim_sec + 0.5, row_s + 0.15),
            min(orig_dur, hi_b + 0.25),
            global_p12=p12,
            global_p80=p80,
            min_valley_sec=0.15,
        )
        # Filter valleys whose TRUE onset is >= lo_b (speaking-rate lower bound so "and entitlements." is never cut early)
        valid_valleys = [v for v in valleys if v[0] >= lo_b - 0.03]
        if valid_valleys:
            best_v = min(
                valid_valleys,
                key=lambda v: ((v[1] - v[0]) < 0.28, abs(v[0] - max(lo_b, char_est))),
            )
            v_s, v_e, _ = best_v
            kept_speech_end = round(v_s, 3)
            trim_end = round(
                min(max(v_s + 0.04, v_e - 0.035), v_s + min(0.38, (v_e - v_s) * 0.72)),
                3,
            )
        else:
            kept_speech_end = round(max(lo_b, min(hi_b, char_est)), 3)
            trim_end = round(min(orig_dur - 0.05, kept_speech_end + 0.16), 3)
    else:
        kept_row_txt = full_row_txt
        next_start = rows[land_er + 1][0] if (land_er + 1 < len(rows)) else orig_dur
        valleys = _find_voice_valleys_in_range(
            vb_rms,
            max(head_trim_sec + 0.5, row_e - 0.55),
            min(orig_dur, max(row_e + 0.45, next_start + 0.45)),
            global_p12=p12,
            global_p80=p80,
            min_valley_sec=0.12,
        )
        if valleys:
            best_v = min(valleys, key=lambda v: abs(v[0] - row_e))
            v_s, v_e, _ = best_v
            kept_speech_end = round(min(row_e, v_s + 0.04), 3)
            trim_end = round(min(max(v_s + 0.03, v_e - 0.04), v_s + min(0.38, (v_e - v_s) * 0.72)), 3)
        else:
            gap_after = max(0.0, next_start - row_e)
            kept_speech_end = round(row_e, 3)
            trim_end = round(min(orig_dur - 0.04, row_e + min(0.24, gap_after * 0.5)), 3)

    keep_up_to_raw_idx = block_indices[land_er]
    return {
        "action": chosen_action,
        "dropped_text": dropped_text,
        "reason": reason,
        "keep_up_to_raw_idx": keep_up_to_raw_idx,
        "kept_row_text": kept_row_txt,
        "kept_speech_end": kept_speech_end,
        "trim_end": max(min_kept_end, min(orig_dur - 0.04, trim_end)),
        "is_inner_split": is_inner_split,
    }


def _detect_uncaptioned_post_speech_leak(
    vb_rms: np.ndarray,
    *,
    last_kept_cue_end: float,
    trim_eof_cur: float,
) -> dict[str, float] | None:
    """Trim uncaptioned next-speaker onset after a clean post-speech valley (e.g. Yu Deng 43.22s, Yao 45.59s)."""
    if vb_rms.size < 16 or (trim_eof_cur - last_kept_cue_end) <= 0.45:
        return None

    p12 = float(np.percentile(vb_rms, 12))
    p80 = float(np.percentile(vb_rms, 80))
    valleys = _find_voice_valleys_in_range(
        vb_rms,
        max(0.0, last_kept_cue_end - 0.12),
        trim_eof_cur,
        global_p12=p12,
        global_p80=p80,
        min_valley_sec=0.20,
    )
    if not valleys:
        return None

    # Collect candidate valleys before uncaptioned speech onset (allowing trailing syllable overhang like Yu Deng 40.68->41.85s);
    # strongly prefer a >=0.35s true end-of-turn silence valley over a brief 0.20s intra-word consonant dip.
    leak_candidates: list[dict[str, float]] = []
    for v_s, v_e, v_mean in valleys:
        if v_s > last_kept_cue_end + 2.20:
            break
        after_i0 = min(int(vb_rms.size), max(0, int(round(v_e / 0.025))))
        after_i1 = min(int(vb_rms.size), max(after_i0, int(round((trim_eof_cur - 0.03) / 0.025))))
        if after_i1 - after_i0 < 2:
            continue
        after_seg = vb_rms[after_i0:after_i1]
        peak_after = float(np.max(after_seg))
        valley_floor = max(0.001, v_mean, p12)
        if peak_after > max(0.018, 2.35 * valley_floor):
            cut_t = round(min(v_e - 0.03, v_s + min(0.38, (v_e - v_s) * 0.65)), 3)
            if trim_eof_cur - cut_t >= 0.15:
                leak_candidates.append(
                    {
                        "valley_start": round(v_s, 3),
                        "valley_end": round(v_e, 3),
                        "valley_dur": round(v_e - v_s, 3),
                        "trim_end": cut_t,
                        "peak_rms": round(peak_after, 4),
                    }
                )
    if not leak_candidates:
        return None
    turn_pauses = [c for c in leak_candidates if c["valley_dur"] >= 0.35]
    return turn_pauses[0] if turn_pauses else leak_candidates[0]


def _measure_tail_settle_and_ambient_slice(
    vb_rms: np.ndarray,
    *,
    head_trim_sec: float,
    trim_eof_orig: float,
    last_kept_cue_start: float,
    last_kept_cue_end: float,
) -> tuple[float, tuple[float, float]]:
    """Return ``(natural_settle_sec, (ambient_start_sec, ambient_dur_sec))`` on ``[head_trim_sec, trim_eof_orig]``."""
    lo_i = max(0, int(round(head_trim_sec / 0.025)))
    hi_i = min(int(vb_rms.size), max(lo_i + 1, int(round(trim_eof_orig / 0.025))))
    if vb_rms.size < 8 or hi_i - lo_i < 8:
        fallback_settle = max(0.0, trim_eof_orig - last_kept_cue_end)
        return round(fallback_settle, 3), (round(max(0.0, trim_eof_orig - 0.45), 3), 0.40)

    clip_seg = vb_rms[lo_i:hi_i]
    p15 = float(np.percentile(clip_seg, 15))
    p80 = float(np.percentile(clip_seg, 80))
    speech_thr = max(0.018, p15 * 2.15, p80 * 0.22)

    # Scan last 2.8s before trim_eof_orig for the final active spoken phoneme frame
    tail_scan_lo = max(lo_i, hi_i - int(round(2.8 / 0.025)))
    active_rel = np.where(vb_rms[tail_scan_lo:hi_i] >= speech_thr)[0]
    if active_rel.size > 0:
        last_phoneme_end = (tail_scan_lo + int(active_rel[-1]) + 1) * 0.025
        last_phoneme_end = max(min(trim_eof_orig, last_kept_cue_start + 0.12), min(trim_eof_orig, last_phoneme_end))
    else:
        last_phoneme_end = min(trim_eof_orig, last_kept_cue_end)
    natural_settle = round(max(0.0, trim_eof_orig - last_phoneme_end), 3)

    # Find quietest >=0.25s (prefer 0.42s) ambient room-tone / BGM window inside [head_trim_sec + 0.05, trim_eof_orig - 0.05]
    amb_win_frames = min(17, max(8, (hi_i - lo_i) // 4))  # 17 * 25ms = 0.425s
    best_i = max(lo_i, hi_i - amb_win_frames)
    best_score = float("inf")
    for start_f in range(lo_i + 2, max(lo_i + 3, hi_i - amb_win_frames - 1)):
        w_slice = vb_rms[start_f : start_f + amb_win_frames]
        # Penalize any speech transient spikes heavily so only pure room-tone / BGM is chosen
        sc = float(np.mean(w_slice)) + 2.5 * float(np.max(w_slice))
        if sc < best_score:
            best_score = sc
            best_i = start_f
    amb_start = round(best_i * 0.025, 3)
    amb_dur = round(min(max(0.20, trim_eof_orig - amb_start), amb_win_frames * 0.025), 3)
    return natural_settle, (amb_start, amb_dur)


def _trim_media_with_audio_fades(
    source_video: Path,
    clean_video: Path,
    *,
    width: int,
    height: int,
    head_trim_sec: float,
    new_duration_sec: float,
    fade_in_sec: float = 0.035,
    fade_out_sec: float = 0.140,
    cadence_pad_sec: float = 0.0,
    ambient_slice: tuple[float, float] | None = None,
) -> None:
    """Trim source video to ``[head_trim_sec, head_trim_sec + new_duration_sec]`` (+ optional ``+0.38s`` Cinema Cadence Pad)."""
    clean_video.parent.mkdir(parents=True, exist_ok=True)
    has_aud = audio.has_audio(source_video)
    ff = get_ffmpeg_path()

    # Cinema Cadence Landing Pad (+0.38s cloned optical hold + crossfaded ambient room-tone/BGM decay)
    if cadence_pad_sec > 0.02:
        xfade_d = 0.035
        amb_target = round(cadence_pad_sec + xfade_d, 3)
        amb_s, amb_d = ambient_slice if (ambient_slice is not None and ambient_slice[1] >= 0.15) else (
            max(0.0, head_trim_sec + max(0.0, new_duration_sec - 0.35)),
            min(0.35, new_duration_sec),
        )
        amb_read_d = max(0.15, round(amb_d, 3))
        vf_pad = f"[0:v]tpad=stop_mode=clone:stop_duration={cadence_pad_sec:.3f}[vout]"
        input_spec = [
            "-ss",
            f"{head_trim_sec:.3f}",
            "-t",
            f"{new_duration_sec:.3f}",
            "-i",
            str(source_video),
        ]
        if has_aud:
            # Use a second independent input demuxer for the ambient room-tone slice so FFmpeg never
            # deadlocks or drops audio packets buffering across divergent asplit branches.
            input_spec += [
                "-ss",
                f"{amb_s:.3f}",
                "-t",
                f"{amb_read_d:.3f}",
                "-i",
                str(source_video),
            ]
            decay_d = max(0.12, round(cadence_pad_sec - 0.065, 3))
            vol_guard = ",volume=0.18" if ambient_slice is None else ""
            fc = (
                f"{vf_pad};"
                f"[0:a]afade=t=in:st=0:d={fade_in_sec:.3f}[amain];"
                f"[1:a]aresample=async=1:first_pts=0{vol_guard},aloop=loop=4:size=96000,"
                f"atrim=0:{amb_target:.3f},asetpts=PTS-STARTPTS,"
                f"afade=t=out:st=0.030:d={decay_d:.3f}[aamb];"
                f"[amain][aamb]acrossfade=d={xfade_d:.3f}:c1=tri:c2=tri[aout]"
            )
            map_args = ["-filter_complex", fc, "-map", "[vout]", "-map", "[aout]", "-c:a", "aac", "-b:a", "192k"]
        else:
            map_args = ["-filter_complex", vf_pad, "-map", "[vout]", "-an"]

        enc = video_encoder.encoder()
        cmd_pad = [
            ff,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            *render_limits.input_args(),
            *input_spec,
            *map_args,
            *video_encoder.h264_args(width, height, enc),
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            str(clean_video),
        ]
        res_pad = subprocess.run(cmd_pad, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180, check=False)
        if res_pad.returncode != 0 and enc != video_encoder.SOFTWARE:
            video_encoder.mark_broken(enc)
            cmd_pad_sw = [
                ff,
                "-y",
                "-hide_banner",
                "-loglevel",
                "error",
                *input_spec,
                *map_args,
                *video_encoder.h264_args(width, height, video_encoder.SOFTWARE),
                "-pix_fmt",
                "yuv420p",
                "-movflags",
                "+faststart",
                str(clean_video),
            ]
            subprocess.run(cmd_pad_sw, check=True, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
        elif res_pad.returncode != 0:
            raise RuntimeError(f"Stage 0 ffmpeg cadence pad failed: {res_pad.stderr[-400:]}")
        return

    tail_zero_hold_sec = 0.035 if new_duration_sec >= 1.0 else 0.0
    fade_out_start = max(0.0, round(new_duration_sec - fade_out_sec - tail_zero_hold_sec, 4))
    af_chain = (
        f"afade=t=in:st=0:d={fade_in_sec:.3f},"
        f"afade=t=out:st={fade_out_start:.3f}:d={fade_out_sec:.3f}"
    )

    if head_trim_sec <= 0.001:
        # Fast video stream copy when start is untouched; still shape clean audio fades & exact duration
        cmd = [
            ff,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            *render_limits.input_args(),
            "-i",
            str(source_video),
            "-t",
            f"{new_duration_sec:.3f}",
            "-c:v",
            "copy",
        ]
        if has_aud:
            cmd += ["-af", af_chain, "-c:a", "aac", "-b:a", "192k"]
        else:
            cmd += ["-an"]
        cmd += ["-movflags", "+faststart", str(clean_video)]
        res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120, check=False)
        if res.returncode == 0 and clean_video.is_file() and clean_video.stat().st_size > 0:
            return

    # Frame-accurate re-encode when head_trim_sec > 0 (or if stream-copy fallback needed)
    enc = video_encoder.encoder()
    cmd = [
        ff,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        *render_limits.input_args(),
        "-ss",
        f"{head_trim_sec:.3f}",
        "-t",
        f"{new_duration_sec:.3f}",
        "-i",
        str(source_video),
        *video_encoder.h264_args(width, height, enc),
        "-pix_fmt",
        "yuv420p",
    ]
    if has_aud:
        cmd += ["-af", af_chain, "-c:a", "aac", "-b:a", "192k"]
    else:
        cmd += ["-an"]
    cmd += ["-movflags", "+faststart", str(clean_video)]
    res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180, check=False)
    if res.returncode != 0 and enc != video_encoder.SOFTWARE:
        # Fallback to software libx264 if hardware encoder rejected odd dimensions
        video_encoder.mark_broken(enc)
        cmd_sw = [
            ff,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-ss",
            f"{head_trim_sec:.3f}",
            "-t",
            f"{new_duration_sec:.3f}",
            "-i",
            str(source_video),
            *video_encoder.h264_args(width, height, video_encoder.SOFTWARE),
            "-pix_fmt",
            "yuv420p",
            *(["-af", af_chain, "-c:a", "aac", "-b:a", "192k"] if has_aud else ["-an"]),
            "-movflags",
            "+faststart",
            str(clean_video),
        ]
        subprocess.run(cmd_sw, check=True, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
    elif res.returncode != 0:
        raise RuntimeError(f"Stage 0 ffmpeg trim failed: {res.stderr[-400:]}")


def _attach_words_to_captions(
    blocks: list[dict[str, Any]],
    shifted_words: list[WordTimestamp],
    *,
    language: str,
    glossary: list[str] | None = None,
) -> list[CaptionCue]:
    """Build ``CaptionCue`` objects with word-level timestamps locked to each short caption screen."""
    cues: list[CaptionCue] = []
    for idx, b in enumerate(blocks, start=1):
        s_raw, e_raw = [x.strip() for x in b["timestamp"].split("-->")]
        st = round(_ts_to_sec(s_raw), 3)
        ed = round(max(st + 0.12, _ts_to_sec(e_raw)), 3)
        txt = str(b["text"] or "").strip()
        if not txt:
            continue

        matched = [
            w
            for w in shifted_words
            if (w.end > st + 0.02 and w.start < ed - 0.02)
            or (st - 0.04 <= (w.start + w.end) * 0.5 <= ed + 0.04)
        ]
        if not matched:
            # Synthesize deterministic sub-cue word timestamps from atomic tokens
            atoms = (
                _atomic_zh_tokens(txt, glossary=glossary)
                if (language == "zh" or _CJK_RE.search(txt))
                else [w for w in txt.split(" ") if w]
            )
            if atoms:
                weights = [max(0.6, _display_units(a)) for a in atoms]
                tot = sum(weights)
                cur = st
                dur = max(0.12, ed - st)
                for ai, (atom, wt) in enumerate(zip(atoms, weights)):
                    nxt = ed if ai == len(atoms) - 1 else min(ed, cur + dur * (wt / tot))
                    matched.append(
                        WordTimestamp(
                            word=atom,
                            start=round(cur, 3),
                            end=round(max(cur + 0.04, nxt), 3),
                        )
                    )
                    cur = nxt

        cues.append(
            CaptionCue(
                index=idx,
                start=st,
                end=ed,
                text=txt,
                words=matched,
            )
        )
    return cues


def run_stage0_integrity(
    video_path: str | Path | None = None,
    srt_path: str | Path | None = None,
    work_dir: str | Path | None = None,
    *,
    source_video_path: str | Path | None = None,
    raw_srt_text: str = "",
    title: str = "",
    description: str = "",
    language: str = "",
    glossary: list[str] | dict[str, str] | None = None,
    word_timestamps: list[WordTimestamp | dict[str, Any]] | None = None,
    audio_reference_text: str = "",
    enable_llm_proofread: bool = False,
    llm_call: Callable[[str], str] | None = None,
    max_trim_bound_sec: float = 1.8,
    max_narrative_rollback_sec: float = 14.0,
    parent_video_path: str | Path | None = None,
    clip_start_in_parent_sec: float | None = None,
) -> CleanClipBundle:
    """Execute Stage 0 integrity & narrative/prosodic closure gate returning a ``CleanClipBundle``."""
    orig_input_src = Path(video_path or source_video_path or "").expanduser().resolve()
    resolved_src = orig_input_src
    if not resolved_src.is_file():
        raise FileNotFoundError(f"Source video does not exist: {resolved_src}")

    out_dir = Path(work_dir).expanduser().resolve() if work_dir else resolved_src.parent / f"{resolved_src.stem}_stage0"
    out_dir.mkdir(parents=True, exist_ok=True)

    width, height, orig_dur = _probe_media(resolved_src)
    canonical_glossary, alias_map = build_authoritative_glossary(
        title=title,
        description=description,
        glossary=glossary,
    )

    # 1. Stage working SRT
    working_srt = out_dir / "working_proofread.srt"
    if srt_path and Path(srt_path).is_file():
        shutil.copy2(Path(srt_path), working_srt)
    elif raw_srt_text.strip():
        working_srt.write_text(raw_srt_text.strip() + "\n", encoding="utf-8")
    else:
        sibling_srt = resolved_src.with_suffix(".srt")
        if sibling_srt.is_file():
            shutil.copy2(sibling_srt, working_srt)
        else:
            working_srt.write_text("", encoding="utf-8")

    # 2. Timestamp-locked proofreading + authoritative glossary & cross-cue entity lock
    if working_srt.stat().st_size > 0:
        use_llm = bool(enable_llm_proofread or llm_call is not None)
        proofread_srt_in_place(
            working_srt,
            title=title,
            description=description,
            audio_reference_text=audio_reference_text,
            llm_call=llm_call,
            enable_llm=use_llm,
        )
        raw_blocks = _parse_srt_blocks(working_srt.read_text(encoding="utf-8"))
    else:
        raw_blocks = []

    if raw_blocks:
        prelim_lang = detect_language(
            [str(b.get("text", "")) for b in raw_blocks] + [title, description],
            hint=language,
        )
        if prelim_lang == "zh":
            title = normalize_traditional_to_simplified_zh(title)
            description = normalize_traditional_to_simplified_zh(description)
            canonical_glossary = [normalize_traditional_to_simplified_zh(g) for g in canonical_glossary]
            alias_map = {
                normalize_traditional_to_simplified_zh(k): normalize_traditional_to_simplified_zh(v)
                for k, v in alias_map.items()
            }
            for b in raw_blocks:
                b["text"] = normalize_traditional_to_simplified_zh(str(b.get("text", "")))

        glossary_texts: list[str] = []
        for b in raw_blocks:
            fixed_txt, _ = apply_authoritative_glossary(
                b["text"],
                glossary=canonical_glossary,
                alias_map=alias_map,
            )
            glossary_texts.append(fixed_txt)
        locked_texts = lock_cross_cue_entities(glossary_texts, glossary=canonical_glossary)
        for b, lt in zip(raw_blocks, locked_texts):
            b["text"] = lt
        working_srt.write_text(_format_srt_blocks(raw_blocks), encoding="utf-8")

    # Parse pre-trim cue list for acoustic boundary analysis
    pre_trim_cues: list[dict[str, float | str]] = []
    for b in raw_blocks:
        s_raw, e_raw = [x.strip() for x in b["timestamp"].split("-->")]
        pre_trim_cues.append(
            {
                "start": _ts_to_sec(s_raw),
                "end": _ts_to_sec(e_raw),
                "text": b["text"],
            }
        )

    detected_lang = detect_language(
        [str(c["text"]) for c in pre_trim_cues] + [title, description],
        hint=language,
    )

    # 3. Bidirectional Acoustic Valley Trim + Phase 5 Systemic Narrative & Prosodic Closure Engine
    closure_action: ClosureAction = "intact"
    closure_dropped_text = ""
    closure_reason = ""

    ext_src, ext_dur, did_extend = _try_extend_dangling_clip_from_parent(
        parent_video_path,
        clip_start_in_parent_sec,
        orig_dur=orig_dur,
        raw_blocks=raw_blocks,
        out_dir=out_dir,
    )
    if did_extend and ext_src is not None:
        resolved_src = ext_src
        orig_dur = ext_dur
        closure_action = "extended_from_parent"
        closure_reason = "Extended mid-sentence clip forward from parent media to natural pause."

    bound = max(0.0, min(1.8, float(max_trim_bound_sec)))
    has_src_audio = audio.has_audio(resolved_src)
    head_hit = boundaries.detect_leading_residual_tail(resolved_src) if has_src_audio else None
    raw_head_trim = float(head_hit["trim_start"]) if head_hit else 0.0
    head_trim_sec = round(max(0.0, min(bound, raw_head_trim, max(0.0, orig_dur - 1.2))), 3)

    vb_rms = _decode_voice_band_rms_25ms(resolved_src) if has_src_audio else np.zeros(0, dtype=np.float32)

    # 3a. Multi-Cue Semantic Narrative Rollback (questions, topic pivots, dangling EOF clauses up to 14.0s)
    sem_hit: dict[str, Any] | None = None
    if closure_action == "intact" and raw_blocks and max_narrative_rollback_sec > 0.0:
        sem_hit = _detect_semantic_narrative_rollback(
            raw_blocks,
            orig_dur=orig_dur,
            head_trim_sec=head_trim_sec,
            vb_rms=vb_rms,
            max_rollback_sec=float(max_narrative_rollback_sec),
        )

    tail_hit: dict[str, float | str] | None = None
    if sem_hit is not None:
        closure_action = sem_hit["action"]
        closure_dropped_text = str(sem_hit["dropped_text"])
        closure_reason = str(sem_hit["reason"])
        keep_idx = int(sem_hit["keep_up_to_raw_idx"])
        raw_blocks = raw_blocks[: keep_idx + 1]
        if sem_hit["is_inner_split"] and raw_blocks:
            s_prev = raw_blocks[-1]["timestamp"].split("-->")[0].strip()
            raw_blocks[-1]["timestamp"] = f"{s_prev} --> {_sec_to_ts(float(sem_hit['kept_speech_end']))}"
            raw_blocks[-1]["text"] = str(sem_hit["kept_row_text"])
        tail_trim_sec = round(max(0.0, orig_dur - float(sem_hit["trim_end"])), 3)
        dropped_last_frag_start: float | None = None
    else:
        if has_src_audio and pre_trim_cues:
            tail_hit = boundaries.detect_trailing_residual_fragment(resolved_src, orig_dur, pre_trim_cues)
            if tail_hit is None:
                tail_hit = _detect_english_or_question_tail(
                    resolved_src,
                    orig_dur,
                    pre_trim_cues,
                    max_fragment_sec=max(1.8, bound),
                )
            if tail_hit is None:
                tail_hit = _detect_silent_outro_bumper_tail(
                    resolved_src,
                    orig_dur,
                    pre_trim_cues,
                    word_timestamps=word_timestamps,
                    max_trim_sec=bound,
                )

        raw_tail_trim = (orig_dur - float(tail_hit["trim_end"])) if tail_hit else 0.0
        if raw_tail_trim > bound:
            frag_start = float(tail_hit.get("frag_start", orig_dur)) if tail_hit else orig_dur
            if orig_dur - frag_start <= bound + 0.15:
                tail_trim_sec = round(min(bound, max(0.0, orig_dur - frag_start + 0.04)), 3)
            else:
                tail_trim_sec = 0.0
                tail_hit = None
        else:
            tail_trim_sec = round(max(0.0, min(bound, raw_tail_trim, max(0.0, orig_dur - head_trim_sec - 1.2))), 3)

        if tail_hit is not None and tail_trim_sec > 0.0:
            dropped_txt = str(tail_hit.get("dropped_text") or "").strip()
            if dropped_txt:
                closure_action = "rollback_dangling_clause"
                closure_dropped_text = dropped_txt
                closure_reason = "Trimmed short trailing residual fragment across silence valley."
        dropped_last_frag_start = float(tail_hit["frag_start"]) if (tail_hit and tail_trim_sec > 0.0) else None

    trim_eof_orig = round(max(head_trim_sec + 0.5, orig_dur - tail_trim_sec), 3)

    # Filter raw_blocks that survived head/tail cuts so we know exact last_kept_cue_end before leak scan
    kept_raw_blocks: list[dict[str, Any]] = []
    for b in raw_blocks:
        s_raw, e_raw = [x.strip() for x in b["timestamp"].split("-->")]
        old_s, old_e = _ts_to_sec(s_raw), _ts_to_sec(e_raw)
        if head_trim_sec > 0.0 and old_e <= head_trim_sec + 0.05:
            continue
        if tail_trim_sec > 0.0 and old_s >= trim_eof_orig - 0.05:
            continue
        if dropped_last_frag_start is not None and old_s >= dropped_last_frag_start - 0.02:
            continue
        kept_raw_blocks.append(b)
    raw_blocks = kept_raw_blocks

    # 3b. Uncaptioned Post-SRT Speech Leak Trim (e.g. Yu Deng 43.22..44.01s, Yao Shunyu 45.59..46.05s)
    if has_src_audio and raw_blocks and vb_rms.size >= 16:
        last_s_raw, last_e_raw = [x.strip() for x in raw_blocks[-1]["timestamp"].split("-->")]
        last_kept_end_orig = _ts_to_sec(last_e_raw)
        leak_hit = _detect_uncaptioned_post_speech_leak(
            vb_rms,
            last_kept_cue_end=last_kept_end_orig,
            trim_eof_cur=trim_eof_orig,
        )
        if leak_hit is not None:
            new_trim_eof = max(head_trim_sec + 1.0, float(leak_hit["trim_end"]))
            if new_trim_eof < trim_eof_orig - 0.12:
                trim_eof_orig = round(new_trim_eof, 3)
                tail_trim_sec = round(max(0.0, orig_dur - trim_eof_orig), 3)
                # If speaker's own concluding syllable trailed past SRT end before the quiet valley (e.g. Yu Deng 40.68->41.85s),
                # extend the final caption block to the valley start so caption & audio align seamlessly
                v_start_leak = float(leak_hit["valley_start"])
                if v_start_leak > last_kept_end_orig + 0.12:
                    raw_blocks[-1]["timestamp"] = f"{last_s_raw} --> {_sec_to_ts(min(trim_eof_orig - 0.06, v_start_leak))}"
                if closure_action == "intact":
                    closure_action = "trim_uncaptioned_leak"
                    closure_reason = (
                        f"Trimmed uncaptioned post-speech audio onset after {v_start_leak:.2f}s silence valley."
                    )

    # 3c. Cinema Cadence Landing Pad (+0.38s Room-Tone / BGM Decay & Optical Hold when natural settle < 0.28s)
    cadence_pad_sec = 0.0
    ambient_slice: tuple[float, float] | None = None
    post_speech_settle_sec = 0.0
    if raw_blocks:
        ls_raw, le_raw = [x.strip() for x in raw_blocks[-1]["timestamp"].split("-->")]
        lk_start = _ts_to_sec(ls_raw)
        lk_end = min(trim_eof_orig, _ts_to_sec(le_raw))
    else:
        lk_start, lk_end = head_trim_sec, trim_eof_orig

    base_clean_dur = round(max(0.5, trim_eof_orig - head_trim_sec), 3)
    safe_fade_out_sec = 0.140
    if has_src_audio and vb_rms.size >= 8 and base_clean_dur >= 3.0:
        natural_settle, ambient_slice = _measure_tail_settle_and_ambient_slice(
            vb_rms,
            head_trim_sec=head_trim_sec,
            trim_eof_orig=trim_eof_orig,
            last_kept_cue_start=lk_start,
            last_kept_cue_end=lk_end,
        )
        if natural_settle < 0.28:
            cadence_pad_sec = 0.38
            post_speech_settle_sec = round(natural_settle + cadence_pad_sec, 3)
            if closure_action == "intact":
                closure_action = "cadence_tail_padded"
                closure_reason = (
                    f"Padded +0.38s ambient room-tone & optical settle (original settle {natural_settle:.2f}s < 0.28s)."
                )
        else:
            post_speech_settle_sec = round(natural_settle, 3)
            safe_fade_out_sec = round(min(0.180, max(0.060, (natural_settle - 0.045) * 0.85)), 3)
    else:
        post_speech_settle_sec = round(max(0.0, trim_eof_orig - lk_end), 3)

    clean_dur_target = round(base_clean_dur + cadence_pad_sec, 3)
    clean_video = out_dir / "clean_clip.mp4"
    _trim_media_with_audio_fades(
        resolved_src,
        clean_video,
        width=width,
        height=height,
        head_trim_sec=head_trim_sec,
        new_duration_sec=base_clean_dur,
        fade_out_sec=safe_fade_out_sec,
        cadence_pad_sec=cadence_pad_sec,
        ambient_slice=ambient_slice,
    )
    _, _, actual_clean_dur = _probe_media(clean_video)
    final_dur = round(min(clean_dur_target + 0.05, actual_clean_dur) if actual_clean_dur > 0 else clean_dur_target, 3)

    # 4. Shift SRT & word timestamps to trimmed [0, final_dur] timeline
    shifted_blocks: list[dict[str, Any]] = []
    for b in raw_blocks:
        s_raw, e_raw = [x.strip() for x in b["timestamp"].split("-->")]
        old_s, old_e = _ts_to_sec(s_raw), _ts_to_sec(e_raw)
        new_s = max(0.0, round(old_s - head_trim_sec, 3))
        new_e = min(base_clean_dur, round(old_e - head_trim_sec, 3))
        if new_e - new_s < 0.08:
            continue
        shifted_blocks.append(
            {
                "index": str(len(shifted_blocks) + 1),
                "timestamp": f"{_sec_to_ts(new_s)} --> {_sec_to_ts(new_e)}",
                "text": b["text"],
            }
        )

    shifted_srt = out_dir / "shifted.srt"
    shifted_srt.write_text(_format_srt_blocks(shifted_blocks), encoding="utf-8")

    # Shift word timestamps & apply glossary normalization to words as well
    shifted_words: list[WordTimestamp] = []
    for item in word_timestamps or []:
        if isinstance(item, WordTimestamp):
            w_txt, ws, we = item.word, float(item.start), float(item.end)
        elif isinstance(item, dict):
            w_txt = str(item.get("word") or item.get("text") or "")
            ws = float(item.get("start", 0.0))
            we = float(item.get("end", ws))
        else:
            w_txt = str(getattr(item, "word", None) or getattr(item, "text", "") or "")
            ws = float(getattr(item, "start", 0.0))
            we = float(getattr(item, "end", ws))
        if not w_txt.strip():
            continue
        if head_trim_sec > 0.0 and we <= head_trim_sec + 0.03:
            continue
        if tail_trim_sec > 0.0 and ws >= trim_eof_orig - 0.03:
            continue
        if dropped_last_frag_start is not None and ws >= dropped_last_frag_start - 0.02:
            continue
        nws = max(0.0, round(ws - head_trim_sec, 3))
        nwe = min(final_dur, round(max(nws + 0.02, we - head_trim_sec), 3))
        if nws >= final_dur:
            continue
        fixed_w, _ = apply_authoritative_glossary(w_txt, glossary=canonical_glossary, alias_map=alias_map)
        shifted_words.append(WordTimestamp(word=fixed_w, start=nws, end=nwe))

    # 5. Atomic Short-Caption Resegmenter
    final_srt = out_dir / "short_captions.srt"
    resegment_atomic_short_captions(
        shifted_srt,
        final_srt,
        language=detected_lang,
        max_zh_units=12.5,
        max_en_words=5,
        max_en_chars=26,
        glossary=canonical_glossary,
    )
    final_blocks = _parse_srt_blocks(final_srt.read_text(encoding="utf-8"))

    # Smooth micro-gaps (<0.32s) and enforce monotonic non-overlapping timestamps
    for i in range(len(final_blocks) - 1):
        s_cur, e_cur = [x.strip() for x in final_blocks[i]["timestamp"].split("-->")]
        s_nxt, _ = [x.strip() for x in final_blocks[i + 1]["timestamp"].split("-->")]
        ec, sn = _ts_to_sec(e_cur), _ts_to_sec(s_nxt)
        if 0.0 < (sn - ec) <= 0.32:
            final_blocks[i]["timestamp"] = f"{s_cur} --> {_sec_to_ts(sn)}"
    if final_blocks:
        ls_p, le_p = [x.strip() for x in final_blocks[-1]["timestamp"].split("-->")]
        ls_sec = _ts_to_sec(ls_p)
        le_sec = _ts_to_sec(le_p)
        max_end_cap = max(ls_sec + 0.12, round(final_dur - 0.08, 3))
        if cadence_pad_sec > 0.02 and final_dur > 0.5:
            le_sec = max(le_sec, round(final_dur - 0.10, 3))
        final_blocks[-1]["timestamp"] = f"{ls_p} --> {_sec_to_ts(min(max_end_cap, le_sec))}"
        final_blocks = _enforce_monotonic_srt_blocks(final_blocks)
        final_srt.write_text(_format_srt_blocks(final_blocks), encoding="utf-8")

    captions = _attach_words_to_captions(
        final_blocks,
        shifted_words,
        language=detected_lang,
        glossary=canonical_glossary,
    )

    # 6. Cold-Open Detector
    req_strap, strap_txt = detect_cold_open(
        captions,
        language=detected_lang,
        title=title,
        description=description,
        glossary=canonical_glossary,
    )

    return CleanClipBundle(
        source_video_path=str(orig_input_src),
        clean_video_path=str(clean_video),
        head_trim_sec=head_trim_sec,
        tail_trim_sec=tail_trim_sec,
        duration_sec=final_dur,
        language=detected_lang,
        srt_path=str(final_srt),
        captions=captions,
        requires_context_strap=req_strap,
        context_strap_text=strap_txt,
        glossary=canonical_glossary,
        closure_action=closure_action,
        closure_dropped_text=closure_dropped_text,
        closure_reason=closure_reason,
        post_speech_settle_sec=post_speech_settle_sec,
    )
