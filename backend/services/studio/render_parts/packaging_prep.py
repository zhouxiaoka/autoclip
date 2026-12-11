"""Caption masking, subtitle translation, and packaging recovery helpers for studio render."""
from __future__ import annotations

from backend.services.studio.models import Draft


def _r():
    from backend.services.studio import render as m
    return m


def _mask_captions(graph, band):
    """Blur the burned caption band of the source before any layout uses it.

    Every layout reads the source as `[0:v]`; each use gets the masked copy instead. With no
    graph at all, returns a graph whose output label replaces the plain `0:v:0` map.
    """
    top, bottom = (min(max(float(v), 0.0), 1.0) for v in band)
    height = max(0.02, bottom - top)
    uses = graph.count('[0:v]') if graph else 0
    labels = ''.join(f'[masked{k}]' for k in range(max(1, uses)))
    prefix = (f"[0:v]split=2[maskbase][maskband];[maskband]crop=iw:ih*{height:.4f}:0:ih*{top:.4f},gblur=sigma=40:steps=2[maskblur];"
              f"[maskbase][maskblur]overlay=0:main_h*{top:.4f},split={max(1, uses)}{labels}")
    if not uses:  # no video graph (maybe audio only): the masked copy is mapped directly
        return prefix + (';' + graph if graph else ''), '[masked0]'
    parts = graph.split('[0:v]')
    rebuilt = parts[0] + ''.join(f'[masked{k}]' + part for k, part in enumerate(parts[1:]))
    return prefix + ';' + rebuilt, None


def _needs_translation(language, hook, entries):
    """Skip the model call when the hook and captions are already in the target language."""
    from backend.services.studio.languages import needs_script_translation, normalize_language
    from backend.services.studio.packaging import source_language

    norm = normalize_language(language)
    if not norm:
        return True
    if entries:
        detected = normalize_language(source_language([e.get('text', '') for e in entries]))
        if detected != norm:
            return True
    if hook and needs_script_translation(norm, hook):
        return True
    return False


def _cue_number(value, fallback):
    if type(value) is int:
        return value
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return fallback


def _parse_translated_cues(translated, count):
    """Map cue number to text. A list of strings is numbered by position."""
    r = _r()
    if not isinstance(translated, dict):
        return None, {}, 0
    title = translated.get('title')
    title = title if isinstance(title, str) and title.strip() and len(title) <= 500 else None
    raw = translated.get('cues')
    if not isinstance(raw, list):
        raw = translated.get('subtitles')
    if not isinstance(raw, list):
        return title, {}, 0
    aligned = {}
    returned = 0
    for index, item in enumerate(raw, start=1):
        if isinstance(item, str):
            number, text = index, item
        elif isinstance(item, dict):
            number = r._cue_number(item.get('n', item.get('id', item.get('index'))), index)
            text = item.get('text')
        else:
            continue
        if not isinstance(text, str):
            continue
        returned += 1
        if text.strip() and 1 <= number <= count and number not in aligned:
            aligned[number] = text
    return title, aligned, returned


def _apply_cue_translation(hook, entries, title, aligned):
    if title is not None:
        hook = title
    for index, entry in enumerate(entries, start=1):
        text = aligned.get(index)
        if isinstance(text, str):
            prev = str(entry.get('text') or '').strip()
            if prev and prev != text.strip():
                entry['source_text'] = prev[:900]
            entry['text'] = text
    return hook


def _translate_hook_and_cues(language, hook, entries, warnings):
    """Translate by cue number. One retry within a bounded budget, then source text fills any gap."""
    r = _r()
    from backend.core.job_budget import JobDurationExceeded, budget_expired, clip_step_budget

    payload = [{'n': index, 'text': entry.get('text', '')} for index, entry in enumerate(entries, start=1)]
    source_count = len(entries)
    best = None
    try:
        with clip_step_budget(300):
            for _ in range(2):
                title, aligned, returned = r._parse_translated_cues(r.text_json(
                    r._SUBTITLE_TRANSLATION_PROMPT, {'language': language, 'title': hook, 'cues': payload},
                ), source_count)
                if len(aligned) == source_count and returned == source_count:
                    return r._apply_cue_translation(hook, entries, title, aligned)
                if best is None or len(aligned) >= len(best[1]):
                    best = (title, aligned, returned)
    except (r.project_cancellation.ProjectDeleted, r.project_cancellation.JobStopped, r.project_cancellation.ServiceRestarted):
        raise
    except JobDurationExceeded:
        if budget_expired():
            raise
        r.logger.warning('subtitle translation step budget exceeded, keeping source captions')
        if best is None:
            warnings.append('部分字幕未能翻译，已保留原文')
            return hook
    except Exception as error:  # noqa: BLE001 - keep rendering with source captions on transient LLM failure
        r.logger.warning('subtitle translation failed, keeping source captions: %s', type(error).__name__)
        if best is None:
            warnings.append('部分字幕未能翻译，已保留原文')
            return hook
    title, aligned, returned = best
    missing = source_count - len(aligned)
    r.logger.warning(
        'subtitle translation mismatch source_count=%s returned_count=%s missing_count=%s',
        source_count, returned, missing,
    )
    if missing > 0:
        warnings.append('部分字幕未能翻译，已保留原文')
    return r._apply_cue_translation(hook, entries, title, aligned)


def _translate_unedited_packaging_cues(draft: Draft, warnings: list[str]) -> Draft:
    """Translate untouched source-language cues in editor-scaffolded packaging while keeping user edits."""
    r = _r()
    pack = draft.packaging
    if not (pack and pack.captions_enabled and pack.cues and pack.audience_language != pack.source_language):
        return draft
    target = pack.audience_language
    from backend.services.studio.models import SUPPORTED_LANGUAGES
    if target not in SUPPORTED_LANGUAGES:
        return draft
    unedited_indices = [
        idx for idx, cue in enumerate(pack.cues)
        if (cue.source_text or cue.original)
        and cue.text == (cue.source_text or cue.original)
        and r._needs_translation(target, '', [{'text': cue.text}])
    ]
    if not unedited_indices:
        return draft
    pending = [{'text': pack.cues[idx].text} for idx in unedited_indices]
    r._translate_hook_and_cues(target, '', pending, warnings)
    updated_cues = list(pack.cues)
    for pos, idx in enumerate(unedited_indices):
        translated = str(pending[pos].get('text') or '').strip()
        if translated:
            cue = updated_cues[idx]
            orig = (cue.source_text or cue.original or cue.text)[:900]
            updated_cues[idx] = cue.model_copy(update={
                'text': translated[:600],
                'source_text': orig,
                'original': (cue.original or orig)[:900],
            })
    return draft.model_copy(update={'packaging': pack.model_copy(update={'cues': updated_cues})})


def recover_empty_packaging(project_id, draft: Draft, warnings: list[str]) -> Draft:
    r = _r()
    pack = draft.packaging
    if not (draft.subtitles and pack and pack.captions_enabled and not pack.cues and not pack.burned_captions):
        return draft
    # Previously saved fallbacks or empty-cue packaging (e.g. after toggling captions back on)
    # must recover the source subtitle track so exported MP4s match editor preview (#1039).
    from backend.services.studio.packaging import draft_lines, source_cues
    from backend.services.studio.models import Packaging
    lines = draft_lines(r._load_srt_entries(project_id), [scene.model_dump() for scene in draft.scenes])
    cues = source_cues(lines, pack.audience_language)
    if pack.fallback:
        warnings.append('包装未能完整生成，已使用原字幕' if cues else '包装未能完整生成，字幕暂不可用')
    return draft.model_copy(update={'packaging': Packaging.model_validate({**pack.model_dump(), 'cues': cues})})


def _restore_source_captions(project_id, draft: Draft) -> Draft:
    r = _r()
    pack = draft.packaging
    if not (pack and pack.source_cue_line_limit and pack.captions_enabled):
        return draft
    from backend.pipeline.quality import to_seconds
    from backend.services.studio.caption_layout import source_captions_with_edits

    rows = (
        (to_seconds(row['start_time']), to_seconds(row['end_time']), row.get('text') or '')
        for row in r._load_srt_entries(project_id)
    )
    rows_in_clip = (row for row in rows if any(row[0] < scene.end and row[1] > scene.start for scene in draft.scenes))
    edits_in_clip = [cue for cue in pack.cues if any(cue.start < scene.end and cue.end > scene.start for scene in draft.scenes)]
    cues = source_captions_with_edits(rows_in_clip, pack.source_cue_line_limit, edits_in_clip)
    return draft.model_copy(update={'packaging': pack.model_copy(update={'cues': cues})})


def _stack_simultaneous_source_captions(draft: Draft) -> Draft:
    pack = draft.packaging
    if not (pack and pack.source_cue_line_limit):
        return draft
    grouped = {}
    for cue in pack.cues:
        grouped.setdefault((cue.start, cue.end), []).append(cue)
    if len(grouped) == len(pack.cues):
        return draft
    # The burn-in renderer uses one fixed position. Combine simultaneous lines on that
    # position while the saved editor cues and NLE tracks keep their separate identities.
    cues = []
    for rows in grouped.values():
        cue = rows[0]
        if len(rows) > 1:
            cue = cue.model_copy(update={
                'text': '\n'.join(row.text for row in rows),
                'original': '\n'.join(row.original for row in rows if row.original),
            })
        cues.append(cue)
    return draft.model_copy(update={'packaging': pack.model_copy(update={'cues': cues})})
