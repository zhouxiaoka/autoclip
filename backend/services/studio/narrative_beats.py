"""Structured knowledge expression protocol: ``narrative_beats`` (v1).

Unlocks structured knowledge / narrative templates (myth_reality, big_number,
three_takeaways, how_it_works, before_after, timeline, qa_turn, quote_climax,
cause_effect, breakdown) with two sources:
  (a) Upstream LLM / packaging dict supplies ``narrative_beats`` -> strictly validated
      and sanitized before injection into ``scene.json`` / HTML template props.
  (b) Upstream omits ``narrative_beats`` on a knowledge/narrative template ->
      deterministic local rule extraction from title + timed subtitles (ZERO LLM cost).

100% backwards-compatible: templates that do not read ``narrative_beats`` see zero change.
"""
from __future__ import annotations

import math
import re
from typing import Any, Mapping, Sequence

SCHEMA_VERSION = 1

NARRATIVE_PATTERNS = (
    'myth_reality',
    'big_number',
    'three_takeaways',
    'how_it_works',
    'before_after',
    'timeline',
    'qa_turn',
    'quote_climax',
    'cause_effect',
    'breakdown',
)
NARRATIVE_PATTERN_SET = frozenset(NARRATIVE_PATTERNS)

NARRATIVE_BEAT_KINDS = (
    'hook',
    'myth',
    'reality',
    'metric',
    'takeaway',
    'step',
    'before',
    'after',
    'timeline',
    'question',
    'answer',
    'quote',
    'cause',
    'effect',
    'layer',
)
NARRATIVE_BEAT_KIND_SET = frozenset(NARRATIVE_BEAT_KINDS)

KNOWLEDGE_NARRATIVE_ARCHETYPES = frozenset({
    *NARRATIVE_PATTERNS,
    'explainer_card',
    'component_callout',
    'case_file',
    'calendar_turn',
    'metric_card',
    'step_list',
})

MAX_BEATS = 8
MAX_LABEL_LEN = 24
MAX_HEADLINE_LEN = 28
MAX_METRIC_LEN = 16
MAX_DETAIL_LEN = 120

_HTML_TAG_RE = re.compile(r'<[^>]+>')
_WS_RE = re.compile(r'\s+')
_METRIC_RE = re.compile(
    r'(?:[$€£¥]?\s*\d+(?:\.\d+)?\s*(?:%|亿|万|千|倍|年|天|小时|分钟|秒|[KkMmBbTt]\b|[xX]\b))'
)
_YEAR_RE = re.compile(r'\b(19\d{2}|20\d{2})\b')
_MYTH_MARKERS = ('误区', '以为', '错觉', '其实', '真相', '恰恰相反', 'myth', 'actually', 'in reality', 'misconception')
_BEFORE_AFTER_MARKERS = ('以前', '过去', '曾经', '现在', '如今', '变成', 'before', 'after', 'used to', 'now')
_STEP_MARKERS = ('第一', '第二', '第三', '步骤', '首先', '其次', '最后', 'step 1', 'step 2', 'first', 'second', 'third')
_CAUSE_EFFECT_MARKERS = ('因为', '所以', '导致', '结果', '原因', 'because', 'therefore', 'leads to', 'result')
_QUOTE_MARKERS = ('“', '”', '「', '」', '"')


def _clean_text(value: Any, max_len: int) -> str:
    if value is None or isinstance(value, bool):
        return ''
    text = _HTML_TAG_RE.sub('', str(value))
    text = _WS_RE.sub(' ', text).strip()
    if len(text) <= max_len:
        return text
    return text[:max_len].rstrip(' ,，.。;；:：-—')


def _finite_sec(value: Any, default: float = 0.0) -> float:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(num) or num < 0:
        return default
    return round(num, 3)


def sanitize_narrative_beats(raw: Any, *, duration: float | None = None) -> dict[str, Any] | None:
    """Validate and sanitize an upstream ``narrative_beats`` payload.

    Returns a clean schema-v1 dict or ``None`` when invalid or empty.
    """
    if not isinstance(raw, Mapping):
        return None
    raw_ver = raw.get('schema_version', SCHEMA_VERSION)
    if raw_ver != SCHEMA_VERSION:
        return None
    pattern = str(raw.get('pattern') or '').strip().lower()
    if pattern not in NARRATIVE_PATTERN_SET:
        return None
    raw_beats = raw.get('beats')
    if not isinstance(raw_beats, Sequence) or isinstance(raw_beats, (str, bytes)):
        return None

    cap_dur = _finite_sec(duration, 0.0) if duration is not None else 0.0
    cleaned_beats: list[dict[str, Any]] = []
    for item in raw_beats[:MAX_BEATS]:
        if not isinstance(item, Mapping):
            continue
        kind = str(item.get('kind') or '').strip().lower()
        if kind not in NARRATIVE_BEAT_KIND_SET:
            continue
        headline = _clean_text(item.get('headline'), MAX_HEADLINE_LEN)
        if not headline:
            continue
        start_sec = _finite_sec(item.get('start_sec'), 0.0)
        end_sec = _finite_sec(item.get('end_sec'), start_sec + 2.0)
        if cap_dur > 0:
            start_sec = min(start_sec, max(0.0, round(cap_dur - 0.1, 3)))
            end_sec = min(end_sec, cap_dur)
        if end_sec <= start_sec:
            end_sec = round(start_sec + 0.5, 3)
            if cap_dur > 0 and end_sec > cap_dur:
                end_sec = cap_dur
        label = _clean_text(item.get('label'), MAX_LABEL_LEN)
        metric = _clean_text(item.get('metric'), MAX_METRIC_LEN)
        detail = _clean_text(item.get('detail'), MAX_DETAIL_LEN)
        cleaned_beats.append({
            'kind': kind,
            'index': len(cleaned_beats) + 1,
            'total': 0,  # filled after loop
            'start_sec': start_sec,
            'end_sec': end_sec,
            'label': label or f'{len(cleaned_beats) + 1:02d}',
            'headline': headline,
            'metric': metric,
            'detail': detail,
        })

    if not cleaned_beats:
        return None
    total = len(cleaned_beats)
    for idx, beat in enumerate(cleaned_beats, start=1):
        beat['index'] = idx
        beat['total'] = total
    return {
        'schema_version': SCHEMA_VERSION,
        'pattern': pattern,
        'beats': cleaned_beats,
    }


def _normalize_cues(cues: Sequence[Any] | None, duration: float) -> list[tuple[float, float, str]]:
    out: list[tuple[float, float, str]] = []
    for cue in (cues or ()):
        if isinstance(cue, Mapping):
            text = _clean_text(cue.get('text') or cue.get('w') or '', 200)
            t0 = _finite_sec(cue.get('start', cue.get('t0', 0.0)), 0.0)
            t1 = _finite_sec(cue.get('end', cue.get('t1', t0 + 1.5)), t0 + 1.5)
        else:
            text = _clean_text(getattr(cue, 'text', ''), 200)
            t0 = _finite_sec(getattr(cue, 'start', 0.0), 0.0)
            t1 = _finite_sec(getattr(cue, 'end', t0 + 1.5), t0 + 1.5)
        if not text:
            continue
        if duration > 0:
            t0 = min(t0, max(0.0, duration - 0.1))
            t1 = min(max(t1, t0 + 0.2), duration)
        out.append((t0, t1, text))
    out.sort(key=lambda row: row[0])
    return out


def _detect_pattern(joined_text: str, *, preferred_pattern: str | None = None) -> str:
    if preferred_pattern and preferred_pattern in NARRATIVE_PATTERN_SET:
        return preferred_pattern
    low = joined_text.lower()
    if len(_YEAR_RE.findall(joined_text)) >= 2:
        return 'timeline'
    if '?' in joined_text or '？' in joined_text:
        return 'qa_turn'
    if _METRIC_RE.search(joined_text):
        return 'big_number'
    if any(tok in low for tok in _MYTH_MARKERS):
        return 'myth_reality'
    if any(tok in low for tok in _BEFORE_AFTER_MARKERS):
        return 'before_after'
    if any(tok in low for tok in _STEP_MARKERS):
        return 'how_it_works'
    if any(tok in low for tok in _CAUSE_EFFECT_MARKERS):
        return 'cause_effect'
    if any(tok in joined_text for tok in _QUOTE_MARKERS):
        return 'quote_climax'
    return 'three_takeaways'


def _beat_spec_for_pattern(pattern: str, idx: int, total: int, text: str) -> tuple[str, str]:
    """Return ``(kind, label)`` for beat ``idx`` (0-based) of ``total``."""
    num_label = f'{idx + 1:02d}'
    if pattern == 'myth_reality':
        return ('myth', 'MYTH') if idx == 0 else ('reality', 'REALITY')
    if pattern == 'before_after':
        return ('before', 'BEFORE') if idx == 0 else ('after', 'AFTER')
    if pattern == 'qa_turn':
        return ('question', 'Q') if idx == 0 else ('answer', 'A')
    if pattern == 'cause_effect':
        return ('cause', 'CAUSE') if idx == 0 else ('effect', 'EFFECT')
    if pattern == 'big_number':
        m = _METRIC_RE.search(text)
        return ('metric', num_label) if m else ('takeaway', num_label)
    if pattern == 'timeline':
        yr = _YEAR_RE.search(text)
        return 'timeline', (yr.group(1) if yr else num_label)
    if pattern == 'how_it_works':
        return 'step', f'STEP {idx + 1}'
    if pattern == 'quote_climax':
        return ('quote', 'QUOTE') if idx == total - 1 else ('hook', num_label)
    if pattern == 'breakdown':
        return 'layer', f'L{idx + 1}'
    return 'takeaway', num_label


def extract_deterministic_narrative_beats(
    *,
    title_lines: Sequence[str] | None = None,
    cues: Sequence[Any] | None = None,
    duration: float = 0.0,
    preferred_pattern: str | None = None,
) -> dict[str, Any] | None:
    """Deterministic zero-LLM-cost narrative beat extraction from title + timed cues."""
    safe_dur = max(0.0, _finite_sec(duration, 0.0))
    norm_cues = _normalize_cues(cues, safe_dur)
    clean_titles = [_clean_text(t, MAX_HEADLINE_LEN) for t in (title_lines or ()) if _clean_text(t, MAX_HEADLINE_LEN)]

    if not norm_cues and not clean_titles:
        return None
    if safe_dur <= 0:
        safe_dur = norm_cues[-1][1] if norm_cues else 6.0

    joined = ' '.join([*clean_titles, *(row[2] for row in norm_cues)])
    pattern = _detect_pattern(joined, preferred_pattern=preferred_pattern)

    binary_patterns = {'myth_reality', 'before_after', 'qa_turn', 'cause_effect'}
    target_count = 2 if (pattern in binary_patterns or safe_dur < 10.0) else 3
    if norm_cues:
        target_count = min(target_count, max(1, len(norm_cues)))
    else:
        target_count = min(target_count, max(1, len(clean_titles)))

    raw_beats: list[dict[str, Any]] = []
    if norm_cues:
        seg_len = safe_dur / target_count
        for i in range(target_count):
            seg_start = round(i * seg_len, 3)
            seg_end = round((i + 1) * seg_len if i + 1 < target_count else safe_dur, 3)
            seg_cues = [row for row in norm_cues if row[1] > seg_start and row[0] < seg_end]
            if not seg_cues:
                # Fallback to nearest cue by index
                fallback_idx = min(len(norm_cues) - 1, int(i * len(norm_cues) / target_count))
                seg_cues = [norm_cues[fallback_idx]]
            # Pick the most informative cue (prefer one carrying a metric/year/question)
            best_cue = max(
                seg_cues,
                key=lambda r: (
                    2 if _METRIC_RE.search(r[2]) else 0,
                    1 if (_YEAR_RE.search(r[2]) or '?' in r[2] or '？' in r[2]) else 0,
                    len(r[2]),
                ),
            )
            text = best_cue[2]
            headline = _clean_text(text, MAX_HEADLINE_LEN)
            if not headline and clean_titles:
                headline = clean_titles[min(i, len(clean_titles) - 1)]
            metric_match = _METRIC_RE.search(text)
            metric = _clean_text(metric_match.group(0), MAX_METRIC_LEN) if metric_match else ''
            detail = _clean_text(' '.join(r[2] for r in seg_cues[:2]), MAX_DETAIL_LEN)
            kind, label = _beat_spec_for_pattern(pattern, i, target_count, text)
            raw_beats.append({
                'kind': kind,
                'index': i + 1,
                'total': target_count,
                'start_sec': seg_start,
                'end_sec': max(seg_end, round(seg_start + 0.5, 3)),
                'label': label,
                'headline': headline,
                'metric': metric,
                'detail': detail,
            })
    else:
        seg_len = safe_dur / target_count
        for i in range(target_count):
            text = clean_titles[min(i, len(clean_titles) - 1)]
            kind, label = _beat_spec_for_pattern(pattern, i, target_count, text)
            metric_match = _METRIC_RE.search(text)
            raw_beats.append({
                'kind': kind,
                'index': i + 1,
                'total': target_count,
                'start_sec': round(i * seg_len, 3),
                'end_sec': round((i + 1) * seg_len if i + 1 < target_count else safe_dur, 3),
                'label': label,
                'headline': text,
                'metric': _clean_text(metric_match.group(0), MAX_METRIC_LEN) if metric_match else '',
                'detail': '',
            })

    return sanitize_narrative_beats(
        {'schema_version': SCHEMA_VERSION, 'pattern': pattern, 'beats': raw_beats},
        duration=safe_dur,
    )


def template_narrative_meta(template_id: str | None) -> tuple[str | None, str | None]:
    """Return ``(collection, archetype)`` for ``template_id`` from local spec or cached catalog."""
    slug = (template_id or '').strip()
    if not slug or slug == 'classic':
        return None, None
    collection: str | None = None
    archetype: str | None = None
    try:
        from backend.services.studio.templates import registry

        loaded = registry.get_loaded(slug)
        if loaded is not None:
            meta = loaded.spec.effective_meta()
            collection = meta.collection
            archetype = meta.archetype
    except Exception:  # noqa: BLE001
        pass
    if collection is None or archetype is None:
        try:
            from backend.services.studio.templates import catalog

            entry = catalog.get_remote_entry(slug)
            if entry is not None:
                if collection is None:
                    collection = entry.collection
                if archetype is None:
                    archetype = entry.archetype
        except Exception:  # noqa: BLE001
            pass
    return collection, archetype


def should_auto_generate_narrative_beats(
    template_id: str | None,
    *,
    collection: str | None = None,
    archetype: str | None = None,
) -> tuple[bool, str | None]:
    """Return ``(should_generate, preferred_pattern)`` for knowledge/narrative templates."""
    col, arch = (collection, archetype)
    if col is None and arch is None and template_id:
        col, arch = template_narrative_meta(template_id)
    norm_col = (col or '').strip().lower()
    norm_arch = (arch or '').strip().lower()
    if norm_col == 'knowledge' or norm_arch in KNOWLEDGE_NARRATIVE_ARCHETYPES:
        preferred = norm_arch if norm_arch in NARRATIVE_PATTERN_SET else None
        return True, preferred
    return False, None


def resolve_narrative_beats(
    packaging: Any,
    *,
    template_id: str | None,
    title_lines: Sequence[str] | None,
    cues: Sequence[Any] | None,
    duration: float,
    collection: str | None = None,
    archetype: str | None = None,
) -> dict[str, Any] | None:
    """Resolve ``narrative_beats`` for ``scene.json``: upstream first, else deterministic fallback for knowledge templates."""
    raw = packaging.get('narrative_beats') if isinstance(packaging, Mapping) else getattr(packaging, 'narrative_beats', None)
    if raw is not None:
        sanitized = sanitize_narrative_beats(raw, duration=duration)
        if sanitized is not None:
            return sanitized
    should_gen, preferred = should_auto_generate_narrative_beats(
        template_id, collection=collection, archetype=archetype,
    )
    if not should_gen:
        return None
    return extract_deterministic_narrative_beats(
        title_lines=title_lines,
        cues=cues,
        duration=duration,
        preferred_pattern=preferred,
    )
