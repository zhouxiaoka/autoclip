"""Metadata-grounded ASR entity verification, stutter cleanup, and headline safety for AutoMotion v6.1."""
from __future__ import annotations

import difflib
import json
import logging
import re
from pathlib import Path
from typing import Any, Callable

logger = logging.getLogger(__name__)

_CJK_STUTTER_TRIPLE_RE = re.compile(r'([\u4e00-\u9fff])\1{2,}')
_CJK_STUTTER_DOUBLE_RE = re.compile(
    r'(我|就|这|那|但|因|所|其|然|很|都|也|全|只|把|被|在|是|有|会|要|能|对|从|跟|和|没|不)\1(?![\u4e00-\u9fff]?\1)'
)
_EN_STUTTER_RE = re.compile(
    r'\b(the|a|an|to|i|we|you|it|is|was|and|or|but|so|that|this|in|of|for)\s+\1\b',
    re.IGNORECASE,
)

# Universal acronyms/units safe in headlines without requiring explicit presence in project metadata
_COMMON_SAFE_ACRONYMS: frozenset[str] = frozenset({
    'AI', 'AGI', 'API', 'CPU', 'GPU', 'LLM', 'VLM', 'GDP', 'CPI', 'IPO', 'ROI', 'ETF',
    'CEO', 'CTO', 'CFO', 'MIT', 'USC', 'USA', 'US', 'UK', 'EU', 'CN', 'RMB', 'USD', 'BP',
    'GW', 'MW', 'TB', 'GB', 'CM', 'MM', 'KM', 'VS', 'AOL', 'IBM', 'AWS', 'GTC', 'OLED',
    'M1', 'M2', 'M3', 'M4', 'M5', 'GPT', 'Q1', 'Q2', 'Q3', 'Q4',
})

_REF_TERM_RE = re.compile(r'[A-Za-z][A-Za-z0-9\-]{1,22}(?:\s+\d+(?:\.\d+)?)?')
_ENTITY_TOKEN_RE = re.compile(r'(?<![A-Za-z0-9])[A-Z][A-Z0-9\-]{2,14}(?![A-Za-z0-9])')


def clean_asr_stutter(text: str) -> str:
    """Collapse ASR stutter duplicates while keeping legitimate CJK reduplications intact."""
    s = str(text or '')
    if not s:
        return s
    s = _CJK_STUTTER_TRIPLE_RE.sub(r'\1', s)
    s = _CJK_STUTTER_DOUBLE_RE.sub(r'\1', s)
    s = _EN_STUTTER_RE.sub(r'\1', s)
    return s


def clean_srt_stutter(srt_path: Path) -> None:
    """Clean ASR stutter duplicates directly in an SRT subtitle file (preserving indices & timestamps)."""
    if not srt_path.is_file():
        return
    lines = srt_path.read_text(encoding='utf-8').splitlines()
    out: list[str] = []
    for ln in lines:
        stripped = ln.strip()
        if not stripped or stripped.isdigit() or '-->' in stripped:
            out.append(ln)
        else:
            out.append(clean_asr_stutter(ln))
    srt_path.write_text('\n'.join(out) + '\n', encoding='utf-8')


def _norm_key(token: str) -> str:
    return re.sub(r'[^a-z0-9]', '', token.lower())


def extract_reference_terms(*metadata_texts: str) -> list[str]:
    """Extract authoritative proper nouns, acronyms, and versioned entities from video title/description/chapters."""
    seen: set[str] = set()
    terms: list[str] = []
    for txt in metadata_texts:
        for m in _REF_TERM_RE.finditer(str(txt or '')):
            tok = m.group(0).strip()
            if len(tok) < 2:
                continue
            is_entity = (
                tok.isupper()
                or '-' in tok
                or any(ch.isdigit() for ch in tok)
                or (tok[0].isupper() and any(ch.isupper() for ch in tok[1:]))
            )
            if is_entity and tok.lower() not in seen:
                seen.add(tok.lower())
                terms.append(tok)
    return terms


def _acronym_similarity(raw_tok: str, ref_term: str) -> float:
    """General character + initial-letter similarity between an ASR token and a metadata entity (no static table)."""
    a = _norm_key(raw_tok)
    b = _norm_key(ref_term)
    if not a or not b or a[0] != b[0]:
        return 0.0
    seq = difflib.SequenceMatcher(None, a, b).ratio()
    # Bonus when ASR dropped interior letters (e.g. `AKGI` vs `ARCAGI`: shares first + last 2 letters)
    subseq_hits = 0
    bi = 0
    for ch in a:
        pos = b.find(ch, bi)
        if pos != -1:
            subseq_hits += 1
            bi = pos + 1
    subseq_ratio = subseq_hits / float(max(1, len(a)))
    suffix_bonus = 0.08 if len(a) >= 4 and len(b) >= 4 and a[-2:] == b[-2:] else 0.0
    return min(1.0, max(seq, 0.55 * seq + 0.45 * subseq_ratio) + suffix_bonus)


def correct_asr_terms(
    text: str,
    *,
    reference_terms: list[str] | None = None,
) -> tuple[str, dict[str, str]]:
    """Context-driven ASR correction using project metadata entities (zero hardcoded per-video alias dict)."""
    cleaned = clean_asr_stutter(text)
    refs = list(reference_terms or [])
    if not cleaned or not refs:
        return cleaned, {}

    corrections: dict[str, str] = {}
    ref_lower_map = {r.lower(): r for r in refs}
    ref_candidates = [r for r in refs if len(_norm_key(r)) >= 4 and (r.isupper() or '-' in r)]
    if not ref_candidates:
        return cleaned, {}

    def _replace_entity(match: re.Match[str]) -> str:
        tok = match.group(0)
        if tok.upper() in _COMMON_SAFE_ACRONYMS or tok.lower() in ref_lower_map:
            return tok
        ntok = _norm_key(tok)
        if len(ntok) < 4:
            return tok
        best_ref = None
        best_score = 0.0
        for ref in ref_candidates:
            sc = _acronym_similarity(tok, ref)
            if sc > best_score:
                best_score = sc
                best_ref = ref
        if best_ref is not None and best_score >= 0.72:
            corrections[tok] = best_ref
            return best_ref
        return tok

    cleaned = _ENTITY_TOKEN_RE.sub(_replace_entity, cleaned)
    return cleaned, corrections


def find_suspicious_headline_tokens(
    headline: str,
    *,
    reference_terms: list[str] | None = None,
) -> list[str]:
    """Identify unverified acronym-like tokens that cannot be confirmed by project metadata or common vocabulary."""
    ref_norms = {_norm_key(r) for r in (reference_terms or [])}
    safe_norms = {_norm_key(s) for s in _COMMON_SAFE_ACRONYMS}
    suspicious: list[str] = []
    for m in _ENTITY_TOKEN_RE.finditer(str(headline or '')):
        tok = m.group(0)
        nt = _norm_key(tok)
        if nt in safe_norms or nt in ref_norms:
            continue
        vowels = sum(1 for ch in nt if ch in 'aeiou')
        # Short consonant-heavy or garbled acronym not backed by project metadata (e.g. AKGI, XKZT)
        if len(nt) <= 5 and vowels <= 1 and nt.isalpha():
            suspicious.append(tok)
    return suspicious


_HANGUL_RE = re.compile(r'[\uac00-\ud7af\u1100-\u11ff\u3130-\u318f]')
_CJK_CHAR_RE = re.compile(r'[\u4e00-\u9fff]')


def build_whisper_initial_prompt(title: str = '', description: str = '') -> str:
    """Build a concise, non-spoiler Whisper initial_prompt from real video title/description.

    Keeps Simplified Chinese + English code-switching anchored so local Whisper does not
    drift into Korean Hangul or Traditional Chinese on tech/finance interviews.
    """
    parts: list[str] = []
    t = re.sub(r'\s+', ' ', str(title or '')).strip()
    d = re.sub(r'\s+', ' ', str(description or '')).strip()
    if t:
        parts.append(t[:120])
    if d:
        parts.append(d[:140])
    joined = '；'.join(parts)
    if _CJK_CHAR_RE.search(joined):
        prefix = '以下是简体中文与英文专有名词混合的口播字幕。'
        return f'{prefix}{joined}'[:260]
    return joined[:260]


def _parse_srt_blocks(raw_text: str) -> list[dict[str, Any]]:
    """Parse SRT preserving exact index and timestamp lines verbatim."""
    blocks: list[dict[str, Any]] = []
    normalized = raw_text.replace('\r\n', '\n').replace('\r', '\n')
    for chunk in re.split(r'\n{2,}', normalized.strip()):
        lines = [ln for ln in chunk.split('\n') if ln.strip() != '']
        if len(lines) < 3 or '-->' not in lines[1]:
            continue
        blocks.append({
            'index': lines[0].strip(),
            'timestamp': lines[1].strip(),
            'text': ' '.join(ln.strip() for ln in lines[2:]),
        })
    return blocks


def _format_srt_blocks(blocks: list[dict[str, Any]]) -> str:
    parts = [f"{b['index']}\n{b['timestamp']}\n{b['text']}\n" for b in blocks]
    return '\n'.join(parts) + ('\n' if parts else '')


def _extract_first_json_object(raw: str) -> dict[str, Any] | None:
    s = str(raw or '').strip()
    if not s:
        return None
    s = re.sub(r'^```(?:json)?\s*', '', s)
    s = re.sub(r'\s*```$', '', s)
    decoder = json.JSONDecoder()
    for i, ch in enumerate(s):
        if ch == '{':
            try:
                obj, _ = decoder.raw_decode(s[i:])
                if isinstance(obj, dict):
                    return obj
            except json.JSONDecodeError:
                continue
    return None


def _default_proofread_llm_call(prompt: str) -> str:
    from backend.utils.llm_client import LLMClient

    client = LLMClient()
    return client.call(prompt)


def proofread_srt_in_place(
    srt_path: Path,
    *,
    title: str = '',
    description: str = '',
    audio_reference_text: str = '',
    llm_call: Callable[[str], str] | None = None,
    enable_llm: bool = True,
) -> dict[str, Any]:
    """Timestamp-locked in-place SRT proofreader for Chinese-English code-switching ASR.

    Runs AFTER ASR generates input.srt and BEFORE subtitle burning & AutoMotion Director:
    1. Strictly locks cue count and every `start --> end` timestamp line 100% verbatim.
    2. Fixes foreign-script gibberish (e.g. Hangul in ZH/EN speech) and phonetic/code-switching
       mishearings using full-clip context + real video title/description.
    3. Guards against hallucinations via length-ratio bounds and safe fallback to original SRT.
    """
    if not srt_path.is_file():
        return {'cue_count': 0, 'changed_count': 0, 'applied': {}, 'rejected': {}, 'llm_used': False, 'error': 'missing_srt'}

    raw_text = srt_path.read_text(encoding='utf-8')
    blocks = _parse_srt_blocks(raw_text)
    if not blocks:
        clean_srt_stutter(srt_path)
        return {'cue_count': 0, 'changed_count': 0, 'applied': {}, 'rejected': {}, 'llm_used': False, 'error': 'no_blocks'}

    # Baseline stutter cleanup (always deterministic & safe)
    for b in blocks:
        b['orig_text'] = b['text']
        b['text'] = clean_asr_stutter(b['text'])

    report: dict[str, Any] = {
        'cue_count': len(blocks),
        'changed_count': 0,
        'applied': {},
        'rejected': {},
        'llm_used': False,
        'error': None,
    }

    if not enable_llm:
        srt_path.write_text(_format_srt_blocks(blocks), encoding='utf-8')
        return report

    numbered = '\n'.join(f'{i + 1}: {b["text"]}' for i, b in enumerate(blocks))
    meta_block = ''
    if str(title or '').strip() or str(description or '').strip():
        meta_block = (
            f'Video Title: {str(title or "").strip()[:160]}\n'
            f'Video Description: {str(description or "").strip()[:260]}\n'
        )
    else:
        meta_block = 'Video Title/Description: (none — infer strictly from the transcript itself)\n'
    if str(audio_reference_text or '').strip():
        meta_block += (
            '\nSecond-Pass SOTA Audio Transcript (gpt-4o-transcribe, listened directly to original audio):\n'
            f'{str(audio_reference_text).strip()[:2400]}\n'
            'DUAL-ASR BEST-OF-TWO RULE: Compare the numbered whisper-1 SRT cues against the gpt-4o-transcribe transcript above. '
            'When they disagree, pick whichever phrase is semantically, technically, and geographically accurate! '
            '(e.g., prefer "所以现在" over "随便是", "Gemini 3 之前" over "咱们三之前", "不良好定义的" over "不了好的意义的", '
            '"密歇根湖" over "MIT" when talking about Chicago!). Never replace a geographically valid term with an illogical one!\n'
        )

    prompt = (
        'You are a strict broadcast SRT subtitle proofreader for bilingual (Chinese-English) speech.\n'
        'Fix ONLY clear ASR transcription errors in the numbered SRT cues below:\n'
        '1. Foreign-script gibberish / wrong-language hallucinations (e.g. Korean Hangul like "오피来" in ZH/EN speech).\n'
        '2. Clear phonetic / code-switching mishearings of proper nouns, tech/finance acronyms, model names, '
        'benchmarks, or spoken Chinese numbers/phrases (e.g. "Rison你" -> "Reasoning", "AMI/i-MO/MMO" -> "AIME/IMO", '
        '"2KGI/RKGI" -> "ARC-AGI", "提不新一个/DeepSync" -> "Deep Think", "Claw/Cloud 4.5" -> "Claude 4.5", '
        '"咱们三之前" -> "Gemini 3 之前", "10G这样子" -> "十几这样子").\n'
        '3. Chinese phonetic homophone errors that violate geography, facts, or natural spoken idioms — check EVERY Chinese cue carefully! '
        '(e.g. "MIT在西安旁边就有河" -> "MIT在河岸旁边就有河", "北大有文明湖" -> "北大有未名湖", "哈尔逊河" -> "哈德逊河", '
        '"哇,蹬天呐" -> "哇，登天难", "包括你的哥哥住的也离水很近" -> "包括你的各个住地也离水很近", '
        '"随便是大家都打到" -> "所以现在大家都打到", "往那时候可能" -> "忘了那时候可能").\n'
        '4. Cross-cue term consistency and clean spacing around English terms.\n\n'
        'STRICT RULES:\n'
        '- DO NOT add, delete, merge, or split cue lines.\n'
        '- DO NOT paraphrase, summarize, or change the speaker\'s tone or sentence structure.\n'
        '- DO NOT invent facts or numbers not implied by the spoken phonetics + context.\n'
        '- Return ONLY JSON with a "corrections" object mapping ONLY changed cue numbers (as strings) to corrected text.\n'
        '- Omit cues that do not need changes.\n'
        'Example output: {"corrections": {"1": "因为最近 OpenAI 刚发一个 post 超过 83", "4": "从之前的 ARC-AGI"}}\n\n'
        f'{meta_block}\n'
        f'SRT Cues:\n{numbered}\n'
    )

    caller = llm_call or _default_proofread_llm_call
    try:
        raw_resp = caller(prompt)
        report['llm_used'] = True
        parsed = _extract_first_json_object(raw_resp)
        corrections = (parsed or {}).get('corrections') if isinstance(parsed, dict) else None
        if not isinstance(corrections, dict):
            report['error'] = 'invalid_json_response'
            srt_path.write_text(_format_srt_blocks(blocks), encoding='utf-8')
            return report

        for k_raw, new_val in corrections.items():
            try:
                idx = int(str(k_raw).strip()) - 1
            except ValueError:
                continue
            if idx < 0 or idx >= len(blocks):
                continue
            if not isinstance(new_val, str):
                report['rejected'][idx + 1] = 'non_string'
                continue
            candidate = clean_asr_stutter(re.sub(r'\s+', ' ', new_val).strip())
            orig = blocks[idx]['text']
            if not candidate or candidate == orig:
                continue
            # Anti-hallucination guard 1: length ratio check
            if len(orig) >= 8:
                ratio = len(candidate) / float(len(orig))
                if ratio < 0.45 or ratio > 2.2:
                    report['rejected'][idx + 1] = f'length_ratio_out_of_bounds:{ratio:.2f}'
                    continue
            elif len(candidate) > max(24, len(orig) * 3):
                report['rejected'][idx + 1] = 'short_cue_expansion'
                continue
            # Anti-hallucination guard 2: never leave/introduce Hangul gibberish or JSON artifacts
            if _HANGUL_RE.search(candidate) and not _HANGUL_RE.search(str(title or '')):
                report['rejected'][idx + 1] = 'residual_hangul'
                continue
            if any(tok in candidate for tok in ('```', '{"', '"}')):
                report['rejected'][idx + 1] = 'artifact_tokens'
                continue

            blocks[idx]['text'] = candidate
            report['applied'][idx + 1] = {'before': blocks[idx]['orig_text'], 'after': candidate}
    except Exception as exc:  # noqa: BLE001
        logger.warning('proofread_srt_in_place LLM failed (%s); falling back to stutter-cleaned SRT', exc)
        report['error'] = f'{type(exc).__name__}: {exc}'

    report['changed_count'] = len(report['applied'])
    srt_path.write_text(_format_srt_blocks(blocks), encoding='utf-8')
    return report


_ZH_ATOMIC_WORDS = (
    '所以现在|咱们三|密歇根湖|哈德逊河|未名湖|普林斯顿|芝加哥|不良好|定义|大家|就是|因为|所以|已经|可能|觉得|时候|这个|那个|'
    '变成|之前|之后|旁边|走路|距离|非常|统计|然后|一个|最高|超过|题目|尴尬|一下|打完|打到|以前|出来|这些|一样|一直|最近|'
    '幸亏|没人|什么|想不出来|可能|忘了|那时候|十几|这样子|登天难|还是|各个|住地|很近|河岸|运河|唯一|几年|海边|一两个|小时|'
    '这边|重要|灵感|诞生地|亲近感|喜欢|住在|河边'
)
_ATOMIC_UNIT_RE = re.compile(
    rf'[A-Za-z0-9]+(?:[.\-+/][A-Za-z0-9]+)*|(?:{_ZH_ATOMIC_WORDS})|[\u4e00-\u9fff]|[^\s]'
)


def _ts_to_sec(ts: str) -> float:
    hh, mm, rest = ts.strip().split(':')
    ss, ms = rest.replace('.', ',').split(',')
    return int(hh) * 3600 + int(mm) * 60 + int(ss) + int(ms) / 1000.0


def _sec_to_ts(sec: float) -> str:
    ms = max(0, int(round(sec * 1000.0)))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f'{h:02d}:{m:02d}:{s:02d},{ms:03d}'


def _display_units(text: str) -> float:
    """Visual width weight in CJK character equivalents (keeps ASCII words/numbers compact & indivisible)."""
    units = 0.0
    for ch in text:
        units += 1.0 if '\u4e00' <= ch <= '\u9fff' else 0.55
    return units


def _split_caption_chunks(
    text: str,
    *,
    language: str = 'zh',
    max_zh_units: float = 13.5,
    max_en_words: int = 6,
    max_en_chars: int = 32,
) -> list[str]:
    """Split a cue into crisp short-video caption screens without EVER breaking inside numbers, English words, or common 2-char ZH words."""
    clean = re.sub(r'\s+', ' ', str(text or '')).strip()
    if not clean:
        return []

    if language != 'zh' and not _CJK_CHAR_RE.search(clean):
        words = clean.split(' ')
        if len(words) <= max_en_words and len(clean) <= max_en_chars:
            return [clean]
        chunks: list[str] = []
        buf: list[str] = []
        for w in words:
            cand = ' '.join(buf + [w])
            if buf and (len(buf) >= max_en_words or len(cand) > max_en_chars):
                chunks.append(' '.join(buf))
                buf = [w]
            else:
                buf.append(w)
                if w[-1:] in ',.!?;:' and len(buf) >= 3:
                    chunks.append(' '.join(buf))
                    buf = []
        if buf:
            if chunks and len(buf) == 1 and len(chunks[-1]) + 1 + len(buf[0]) <= max_en_chars + 4:
                chunks[-1] = chunks[-1] + ' ' + buf[0]
            else:
                chunks.append(' '.join(buf))
        return chunks

    # Chinese / bilingual code-switching: tokenize keeping ASCII numbers & English words atomic!
    if _display_units(clean) <= max_zh_units:
        return [clean]
    tokens = _ATOMIC_UNIT_RE.findall(clean)
    chunks = []
    buf = []
    cur_u = 0.0
    for i, tok in enumerate(tokens):
        # Preserve space between adjacent ASCII words/numbers or between CJK and ASCII
        sep = ''
        if buf:
            prev = buf[-1]
            prev_ascii = prev[-1].isascii() and prev[-1].isalnum()
            cur_ascii = tok[0].isascii() and tok[0].isalnum()
            if prev_ascii and cur_ascii:
                sep = ' '
            elif prev_ascii != cur_ascii and not tok in '，。！？、,.;:?!':
                sep = ' '
        tok_u = _display_units(sep + tok)
        is_punct = tok in '，。！？、；,.;:?!'
        if buf and cur_u + tok_u > max_zh_units and not is_punct:
            chunks.append(''.join(buf).strip())
            buf = [tok]
            cur_u = _display_units(tok)
        else:
            buf.append(sep + tok)
            cur_u += tok_u
            if is_punct and cur_u >= max_zh_units * 0.55 and i < len(tokens) - 1:
                chunks.append(''.join(buf).strip())
                buf = []
                cur_u = 0.0
    if buf:
        rem = ''.join(buf).strip()
        if chunks and _display_units(rem) <= 2.5:
            chunks[-1] = chunks[-1] + rem
        elif rem:
            chunks.append(rem)
    return chunks


def resegment_srt_for_shorts(
    srt_path: Path,
    out_path: Path | None = None,
    *,
    language: str = 'zh',
    max_zh_units: float = 13.5,
    max_en_words: int = 6,
    max_en_chars: int = 32,
) -> Path:
    """Resegment a proofread SRT into crisp short-video captions (ZERO mid-number splits, ZERO 4-line slabs)."""
    target = out_path or srt_path
    blocks = _parse_srt_blocks(srt_path.read_text(encoding='utf-8'))
    new_blocks: list[dict[str, Any]] = []
    idx = 0
    for b in blocks:
        s_raw, e_raw = [x.strip() for x in b['timestamp'].split('-->')]
        st, ed = _ts_to_sec(s_raw), _ts_to_sec(e_raw)
        dur = max(0.3, ed - st)
        parts = _split_caption_chunks(
            b['text'], language=language, max_zh_units=max_zh_units, max_en_words=max_en_words, max_en_chars=max_en_chars,
        )
        if not parts:
            continue
        weights = [max(1.0, _display_units(p)) for p in parts]
        total_w = sum(weights)
        cur_t = st
        for p, w in zip(parts, weights):
            seg_d = dur * (w / total_w)
            nxt_t = min(ed, cur_t + seg_d)
            idx += 1
            new_blocks.append({
                'index': str(idx),
                'timestamp': f'{_sec_to_ts(cur_t)} --> {_sec_to_ts(max(cur_t + 0.2, nxt_t))}',
                'text': p,
            })
            cur_t = nxt_t
    target.write_text(_format_srt_blocks(new_blocks), encoding='utf-8')
    return target
