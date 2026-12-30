"""build_fill and paint_fill payload assembly for overlay_fill."""
from __future__ import annotations

import math
import re

from backend.services.studio.caption_layout import LIST_PREFIX, display_text, strip_speaker_prefix, width
from backend.services.studio.caption_text import strip_timed_ending, without_ending_punctuation
from backend.services.studio.emoji_topics import OFFLINE_RULES, TOPICS


_AUTO_EMOJI_RULES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r'\b(?:dollars?|revenue|profit|price|money|cost|salary)\b|[\$¥€]\d+|赚钱|收入|盈利|成本|价格', re.I), '💰'),
    (re.compile(r'\b(?:warning|danger|risk|mistake|fail|crash)\b|警告|风险|踩坑|错误|失败', re.I), '⚠️'),
    (re.compile(r'\b(?:deadline|minutes?|hours?|seconds|(?:\d+|one|every|per|each|in a|for a|just a)\s+second|speed|fast)\b|时间|分钟|小时|倒计时|速度', re.I), '⏱️'),
    (re.compile(r'\b(?:idea|insight|secret|tip|strategy|solution)\b|灵感|秘诀|技巧|策略|方法', re.I), '💡'),
    (re.compile(r'\b(?:winner|victory|champion|record|award|succeed)\b|胜利|夺冠|冠军|纪录|成功', re.I), '🏆'),
    (re.compile(r'\b(?:growth|surge|double|triple|scale)\b|\b\d+%|增长|翻倍|暴涨|突破', re.I), '📈'),
)


def _attach_auto_emoji(moments: list[dict], packaging) -> None:
    """Attach cooldown-gated semantic emojis when packaging opts into auto_emoji."""
    of = _of()
    if not (of._get(packaging, 'auto_emoji', False) or of._get(packaging, 'emoji_enabled', False)):
        return
    last_emoji_t = -999.0
    previous = None
    for moment in moments:
        suggested = moment.pop('_suggested_emoji', None)
        cue_index = moment.pop('_emoji_cue', None)
        t0 = float(moment.get('t0') or 0.0)
        if moment.get('emoji'):
            previous = None
            last_emoji_t = t0
            continue
        # A layout split should not turn a short cue into a one-frame flash.
        # Extend only within this cue, never across a pause or a speaker cut.
        if previous and cue_index == previous[0] and abs(t0 - previous[1]) < 0.05 and moment['t1'] - last_emoji_t <= 1.5:
            moment['emoji'] = previous[2]
            previous = None
            continue
        previous = None
        if t0 - last_emoji_t < 1.5:
            continue
        text = ' '.join(str(p.get('s') or '') for p in (moment.get('zh') or []))
        binding = moment.get('binding') or {}
        start = binding.get('focus', -1)
        focus = ''
        if start >= 0:
            end = binding.get('focus_end', start + 1)
            focus = (' ' if binding.get('spaces') else '').join(binding['chunks'][start:end])
        rules = _AUTO_EMOJI_RULES + OFFLINE_RULES if cue_index is not None else _AUTO_EMOJI_RULES
        glyph = suggested or next((
            glyph for candidate in (focus, text)
            for pattern, glyph in rules if pattern.search(candidate)
        ), None)
        if glyph:
            moment['emoji'] = glyph
            last_emoji_t = t0
            if cue_index is not None and moment['t1'] - t0 < 0.65:
                previous = (cue_index, moment['t1'], glyph)


from backend.services.studio.speech_unit import (
    is_latin_dominant as _is_latin_dominant,
    latin_paging_limits as _cue_paging_limits,
    trim_cue_to_scenes,
)


def _of():
    from backend.services.studio import overlay_fill as m
    return m


def _composition(scenes):
    """Translate automatic crop holds from scene time to the concatenated edit clock."""
    get = _of()._get
    cursor = 0.0
    holds = []
    for scene in scenes or []:
        length = max(0., float(get(scene, "end", 0)) - float(get(scene, "start", 0)))
        track = get(scene, "crop_track", None) or []
        if get(scene, "framing_source", None) == "auto" and not get(scene, "framing_adjusted", False):
            for i, point in enumerate(track):
                start = float(get(point, "start", 0))
                end = min(length, float(get(track[i+1], "start", length))) if i+1 < len(track) else length
                band = get(point, "face_band", None)
                mode = get(point, "mode", "crop")
                clear = get(point, "clear_y", None)
                if start < end and (band or mode == "fit"):
                    holds.append({'t0': round(cursor+start, 4), 't1': round(cursor+end, 4),
                                      'mode': mode, 'band': list(band) if band else None,
                                      **({'clear': list(clear)} if clear else {})})
        cursor += length
    return holds


def _share_clipped_end(screens: list[dict], fps: int) -> None:
    """Give co-terminal V3 pages distinct display slots without changing source timings.

    The SDK shows the first matching page. Rolling subtitle cues clipped to
    the same cut can completely mask later pages. Only divide the remaining
    display window when every page fits within its own original interval.
    """
    covered = 0
    first = 0
    while first < len(screens):
        stop = first + 1
        end = screens[first]['t1']
        while stop < len(screens) and screens[stop]['t1'] == end:
            stop += 1
        limit = round(end * fps)
        if stop - first > 1:
            group = screens[first:stop]
            start = max(covered, math.ceil(group[0]['t0'] * fps))
            floor = start
            cuts = []
            for i, page in enumerate(group[1:], 1):
                candidate = floor + (limit - floor) // (len(group) - i + 1)
                floor = max(candidate, math.ceil(page['t0'] * fps))
                cuts.append(floor)
            if floor < limit and all(a < b for a, b in zip([start, *cuts], cuts)):
                for i, frame in enumerate(cuts):
                    # Round down so the new page is active at this exact frame.
                    cut = math.floor(frame * 10000 / fps) / 10000
                    group[i]['t1'] = group[i + 1]['t0'] = cut
        covered = max(covered, math.ceil(end * fps))
        first = stop



def build_fill(
    packaging,
    duration: float,
    fps: int = 30,
    safe_area: str = 'xiaohongshu',
    scenes=None,
    template: str | None = None,
    word_timing=None,
    transcript=None,
    creator_pack_overrides: dict | None = None,
    *,
    strip_caption_punctuation=False,
    subtitle_mode: str | None = None,
    caption_appearance=None,
    canvas_size: tuple[int, int] | None = None,
) -> dict:
    """A JSON-safe fill. Word times are frame indexes on the clip, not source timestamps."""
    of = _of()
    from backend.services.studio.bilingual_srt import cue_secondary_text, format_rtl_line
    duration = max(0.0, float(duration))
    total = max(1, of._frames(duration, fps))
    lines = [str(line).strip() for line in (of._get(packaging, 'title_lines', []) or []) if str(line).strip()]
    # #367 / P2: HTML templates must honor the same captions switch as ASS packaging_render.
    captions_on = of._get(packaging, 'captions_enabled', True)
    cues = list(of._get(packaging, 'cues', []) or []) if captions_on is not False else []
    if cues:
        from backend.services.studio.speech_unit import coalesce_short_latin_cues
        cues = coalesce_short_latin_cues(cues)
    single_forced = subtitle_mode == 'single'
    emphasis = [str(of._get(mark, 'text', '')).strip() for mark in (of._get(packaging, 'emphasis', []) or [])]
    emphasis = [phrase for phrase in emphasis if phrase]
    area = safe_area if safe_area in of.SAFE_AREAS else 'xiaohongshu'
    layout = of._caption_layout(template)
    is_html = layout is not None
    binding = getattr(layout, 'content_binding', 'legacy')
    limit = of.caption_line_limit(template or '', area)
    source_limit = layout.source_limit if layout else of._SOURCE_LIMIT
    people = of._speakers(packaging)
    words = []
    moments = []
    screens: list[dict] = []
    from backend.services.studio.overlay_fill_parts.bilingual_pager import (
        BilingualScreen,
        detect_lang as _detect_lang,
        is_cjk_no_space as _is_cjk_no_space,
        paginate_bilingual_cue as _paginate_bilingual_cue,
        should_takeover_bilingual_cue as _should_takeover_bilingual,
    )
    from backend.services.studio.overlay_fill_parts.scene_geometry import build_scene_geometry as _build_scene_geometry

    # Physical canvas & template box geometry for V3 bilingual line estimation & scene_geometry.
    canvas_w, canvas_h = 1080, 1920
    if canvas_size is not None and len(canvas_size) == 2 and canvas_size[0] > 0 and canvas_size[1] > 0:
        canvas_w, canvas_h = int(canvas_size[0]), int(canvas_size[1])
    elif template and of.template_registry.is_html_template(template):
        try:
            canvas_w, canvas_h = of.template_registry.get(template).canvas.overlay_px
        except Exception:  # noqa: BLE001
            pass
    v3_box_ratio = getattr(layout, 'box_width_ratio', None) or (
        max(0.35, min(0.95, (canvas_w - 2 * int(layout.inset_px)) / max(1, canvas_w)))
        if layout
        else 0.86
    )
    v3_font_px = int(layout.font_px) if layout else 52
    v3_max_lines = int(getattr(layout, 'max_total_lines', 3) or 3)
    v3_sdk = int(getattr(layout, 'sdk_version', 1) or 1)
    aud_lang_hint = str(of._get(packaging, 'audience_language', '') or '')
    src_lang_hint = str(of._get(packaging, 'source_language', '') or '')
    phrase_limit = float(limit or 10)
    # One caption line. Two full phrases used to share a moment and overflow the box.
    if layout and layout.screen_chars is not None:
        phrase_limit = min(phrase_limit, float(layout.screen_chars))
    if layout and layout.paging_mode in ('grouped_screen', 'phrase'):
        group_limit = phrase_limit
    else:
        group_limit = phrase_limit * 10**6
    # A flash under 0.6s may join its neighbour a little past the screen size.
    hold_limit = phrase_limit + (layout.hold_slack if layout else 0)
    roster = [of._speaker_with_at(item) for item in (of._get(packaging, 'speakers', []) or [])]
    rows = of._transcript_rows(transcript)
    for cue_index, cue in enumerate(cues):
        text = display_text(str(of._get(cue, 'text', '')).strip())
        if not text:
            continue
        raw_original = '' if single_forced else display_text(cue_secondary_text(cue))
        if raw_original == text:
            raw_original = ''
        if raw_original:
            raw_original = format_rtl_line(raw_original, str(of._get(packaging, 'source_language', '') or ''))
        # English/secondary text wraps in HTML template stylesheets; keep the full secondary text
        # so _en_words / _en_for_groups can distribute it across all screens without premature truncation.
        original = ' '.join(raw_original.split()) if is_html else of._source_line(raw_original, source_limit)
        speaker = of._agree_speaker(
            of._cue_speaker_name(cue, roster, packaging),
            float(of._get(cue, 'start', 0) or 0), float(of._get(cue, 'end', 0) or 0),
            transcript, roster, word_timing,
        )
        interview_burn = (layout.strip_speaker_prefix if layout else False) or (
            of._get(packaging, 'template', '') == 'interview_zh' and not is_html
        )
        # The nameplate can stay blank without a transcript turn. The cue's own
        # speaker still marks a leading 「黄仁勋：」 that should not be burned.
        claimed_speaker = str(of._get(cue, 'speaker', '') or '').strip()
        if interview_burn and str(of._get(packaging, 'audience_language', '')) == 'zh' and not of._get(packaging, 'speaker_prefix', False):
            text = strip_speaker_prefix(text, claimed_speaker or speaker)
        if not text:
            continue
        cue_start, cue_end = float(of._get(cue, 'start', 0) or 0), float(of._get(cue, 'end', 0) or 0)
        cue_words = of._source_words(cue, word_timing)
        if not cue_words:
            raw_words = of._get(cue, 'words', None)
            if isinstance(raw_words, (list, tuple)):
                cue_words = [
                    {
                        'text': str(w.get('text') if 'text' in w else w.get('word') or '').strip(),
                        'start': float(w['start']),
                        'end': float(w['end']),
                    }
                    for w in raw_words
                    if isinstance(w, dict) and 'start' in w and 'end' in w
                    and str(w.get('text') if 'text' in w else w.get('word') or '').strip()
                ] or None
        trimmed_changed = False
        if scenes:
            trimmed_text, kept_start, kept_end = trim_cue_to_scenes(
                text, cue_start, cue_end, scenes, words=cue_words,
            )
            if not trimmed_text:
                continue
            if trimmed_text != text or abs(kept_start - cue_start) > 1e-6 or abs(kept_end - cue_end) > 1e-6:
                trimmed_changed = True
            if trimmed_text != text:
                text = trimmed_text
                if original:
                    orig_trimmed, _, _ = trim_cue_to_scenes(original, cue_start, cue_end, scenes)
                    original = orig_trimmed
                cue_start, cue_end = kept_start, kept_end
        phrase = of._cue_phrase(cue, text, emphasis)
        cue_paired = None if trimmed_changed else of._get(cue, 'paired_screens', None)
        if single_forced and isinstance(cue_paired, list):
            cue_paired = [{**item, 'secondary': ''} for item in cue_paired if isinstance(item, dict)]
        # For legacy sdk_version < 3 templates, preserve existing zh+en and zh+ja phrase-splitting
        # and punctuation-stripping contracts; engage V3 runtime takeover only for V3 SDK (>=3),
        # Tier 0 LLM `paired_screens`, or non-CJK primary + CJK/no-space secondary (Round 13c #27)
        # where legacy space-based distribution drops translations.
        use_v3_takeover = is_html and (
            v3_sdk >= 3
            or bool(cue_paired)
            or (bool(original) and not _is_cjk_no_space(text) and _is_cjk_no_space(original))
        )
        if use_v3_takeover:
            cue_t0 = max(0.0, float(cue_start))
            cue_t1 = max(cue_t0 + 0.05, float(cue_end))
            v3_pages = _paginate_bilingual_cue(
                text,
                '' if single_forced else original,
                cue_t0,
                cue_t1,
                primary_lang=aud_lang_hint,
                secondary_lang=src_lang_hint,
                canvas_w=canvas_w,
                box_width_ratio=v3_box_ratio,
                font_px=v3_font_px,
                max_total_lines=v3_max_lines,
                paired_screens=cue_paired if isinstance(cue_paired, list) else None,
                emphasis=phrase,
                speaker=speaker,
            )
            # Place V3 paired screens on the output clock. When Tier 0 `paired_screens` carries
            # explicit timestamps and `scenes` is set, map each supplied [t0, t1] directly through
            # kept scene spans so pauses are preserved and cut pages are dropped. Otherwise use
            # scene-aware `_once_per_clip` with `line_limit=1e-6` and forward cursor matching.
            lines_here = of.cue_lines(cue_start, cue_end, rows, scenes) if rows else None
            def _has_usable_time(val) -> bool:
                if val is None or isinstance(val, bool) or not isinstance(val, (int, float)):
                    return False
                try:
                    return math.isfinite(float(val))
                except OverflowError:
                    return False

            has_explicit_pair_times = bool(
                isinstance(cue_paired, list)
                and any(
                    isinstance(item, dict) and (_has_usable_time(item.get('t0')) or _has_usable_time(item.get('t1')))
                    for item in cue_paired
                )
            )
            placed_rows: list[tuple[BilingualScreen, float, float, int, int]] = []
            if v3_pages and has_explicit_pair_times and scenes:
                kept_spans = of._kept_spans(cue_start, cue_end, scenes)
                for page in v3_pages:
                    best_out: tuple[float, float] | None = None
                    best_ov = 0.0
                    for span_lo, span_hi, span_out, span_end in kept_spans:
                        ov0 = max(page.t0, span_lo)
                        ov1 = min(page.t1, span_hi)
                        if ov1 <= ov0 + 1e-4:
                            continue
                        if (ov1 - ov0) > best_ov:
                            best_ov = ov1 - ov0
                            scale = (span_end - span_out) / max(span_hi - span_lo, 1e-6)
                            best_out = (span_out + (ov0 - span_lo) * scale, span_out + (ov1 - span_lo) * scale)
                    if best_out is None:
                        continue
                    f0 = max(0, min(total - 1, of._frames(best_out[0], fps)))
                    f1 = max(f0 + 1, min(total, of._frames(best_out[1], fps)))
                    placed_rows.append((page, f0 / fps, f1 / fps, f0, f1))
            elif v3_pages and (scenes or lines_here or cue_words):
                cand = of._once_per_clip(
                    [p.primary_text for p in v3_pages],
                    cue_start,
                    cue_end,
                    scenes,
                    total,
                    fps,
                    cue_words,
                    1e-6,
                    lines=lines_here,
                    text=text,
                )
                page_cursor = 0
                for piece_txt, p_t0, p_t1, f0, f1 in cand:
                    matched_idx = None
                    for idx in range(page_cursor, len(v3_pages)):
                        if v3_pages[idx].primary_text == piece_txt:
                            matched_idx = idx
                            break
                    if matched_idx is None:
                        continue
                    page_cursor = matched_idx + 1
                    placed_rows.append((v3_pages[matched_idx], f0 / fps, f1 / fps, f0, f1))
            else:
                for page in v3_pages:
                    f0 = max(0, min(total - 1, of._frames(page.t0, fps)))
                    f1 = max(f0 + 1, min(total, of._frames(page.t1, fps)))
                    placed_rows.append((page, f0 / fps, f1 / fps, f0, f1))

            for page_idx, (page, p_t0, p_t1, f0, f1) in enumerate(placed_rows):
                p_text = without_ending_punctuation(page.primary_text) if strip_caption_punctuation else page.primary_text
                s_text = (
                    (without_ending_punctuation(page.secondary_text) if strip_caption_punctuation else page.secondary_text)
                    if (page.secondary_text and not single_forced)
                    else None
                )
                mark = of._whole_word_mark(p_text, phrase) if phrase and phrase in p_text and phrase != p_text else ''
                key = bool(phrase and (phrase in p_text or p_text in phrase)) or bool(mark)
                zh_entry = [{'s': p_text, 't0': p_t0, 't1': p_t1, 'key': key, 'acc': False, 'hl': mark}]
                en_entries = [{'w': s_text, 't0': p_t0, 't1': p_t1, 'key': False}] if s_text else []
                words.append({
                    'text': p_text,
                    'start_frame': f0,
                    'end_frame': f1,
                    'emphasis': phrase if key and phrase else '',
                    'original': s_text or '',
                    'speaker': speaker,
                })
                moment = {
                    't0': p_t0,
                    't1': p_t1,
                    'speaker': speaker,
                    'zh': zh_entry,
                    'en': en_entries,
                }
                cue_emoji = str(of._get(cue, 'emoji', '') or '').strip()
                if cue_emoji and page_idx == 0:
                    moment['emoji'] = cue_emoji
                if binding != 'legacy':
                    from backend.services.studio.templates.cloner_parts.binding import bind
                    bind(moment, False, _AUTO_EMOJI_RULES, emphasis=phrase)
                moments.append(moment)
                screens.append(
                    BilingualScreen(
                        t0=p_t0,
                        t1=p_t1,
                        primary_text=p_text,
                        primary_lang=page.primary_lang,
                        secondary_text=s_text,
                        secondary_lang=page.secondary_lang if s_text else None,
                        emphasis=page.emphasis,
                        speaker=speaker,
                    ).to_fill_dict()
                )
            continue

        cue_phrase_limit, cue_group_limit, cue_hold_limit = _cue_paging_limits(
            text,
            line_limit=limit,
            layout=layout,
            base_phrase_limit=phrase_limit,
            base_group_limit=group_limit,
            base_hold_limit=hold_limit,
        )
        # Keep list markers attached before assigning time. Merging after
        # scene cuts would risk bringing a removed phrase back into view.
        marker = LIST_PREFIX.match(text) if layout and layout.keep_punctuation else None
        body = text[marker.end():] if marker else text
        pieces = of._phrases(body, cue_phrase_limit, phrase)
        if not pieces:
            continue
        if layout and layout.keep_punctuation:
            pieces = of._with_punctuation(pieces, body)
            if marker:
                prefix = marker.group()
                first = of._wrap_units(pieces[0], max(1, cue_phrase_limit - width(prefix)), phrase)
                first[0] = prefix + first[0]
                pieces[:1] = first
        timed = of._timed_in_cue(cue, word_timing, scenes)
        lines_here = of.cue_lines(cue_start, cue_end, rows, scenes) if rows else None
        spoken = of._once_per_clip(
            pieces, cue_start, cue_end,
            scenes, total, fps, cue_words, cue_hold_limit,
            lines=lines_here, text=text,
        )
        if not spoken:
            continue
        if layout and layout.paging_mode == 'grouped_screen':
            spoken = of._split_long_screens(spoken, fps)
        if not timed and lines_here and layout and layout.bilingual_align == 'sentence_screens':
            english = of._en_on_lines(original, lines_here, phrase)
        else:
            english = of._en_words(original, spoken[0][1], spoken[-1][2], phrase, timed)
        if strip_caption_punctuation:
            tokens = strip_timed_ending([(word['w'], word['t0'], word['t1']) for word in english])
            english = [{**word, 'w': token} for word, (token, _, _) in zip(english, tokens) if token]
            original = without_ending_punctuation(original)
        screen_sec = layout.screen_sec if (layout and layout.paging_mode == 'grouped_screen') else None
        groups = of._groups(spoken, cue_group_limit, screen_sec)
        per_group = None
        if layout and layout.bilingual_align == 'synced':
            per_group = of._en_for_groups(english, groups, bool(timed))
        elif layout and layout.bilingual_align == 'per_cue' and len(groups) > 1 and english:
            # Hold a short translation across the cue. Long or timed tracks
            # need one owner per token, not overlapping slices of the sentence.
            if not timed and len(original) <= source_limit:
                per_group = [english] * len(groups)
            else:
                per_group = of._en_for_groups(english, groups, bool(timed))
        en_key_propagates = layout.en_key_propagates if layout else True
        for group_index, group in enumerate(groups):
            zh = []
            group_en = per_group[group_index] if per_group is not None else [
                word for word in english
                if word['t1'] > group[0][1] - 1e-6 and word['t0'] < group[-1][2] + 1e-6
            ]
            for piece_index, (piece, t0, t1, start_frame, end_frame) in enumerate(group):
                if strip_caption_punctuation and piece_index == len(group) - 1:
                    piece = without_ending_punctuation(piece)
                key = bool(phrase and (phrase in piece or piece in phrase)) or (en_key_propagates and any(
                    word['key'] and word['t1'] > t0 and word['t0'] < t1 for word in group_en
                ))
                # The preview's gold serif sits on the key words, not on the whole line.
                mark = of._whole_word_mark(piece, phrase) if phrase and phrase in piece and phrase != piece else ''
                if marker and not group_index and not piece_index and not mark:
                    # A cue's key word may be on a later page. Give renderers
                    # a local target so their numeric fallback skips the list index.
                    local = of._cue_phrase({}, LIST_PREFIX.sub('', piece), [])
                    mark = of._whole_word_mark(piece, local) if local else ''
                    key = key or bool(mark)
                zh.append({'s': piece, 't0': t0, 't1': t1, 'key': key, 'acc': False, 'hl': mark})
                words.append({
                    'text': piece,
                    'start_frame': start_frame,
                    'end_frame': end_frame,
                    'emphasis': phrase if key and phrase and (phrase in piece or piece in phrase) else '',
                    'original': original,
                    'speaker': speaker,
                })
            moment = {
                't0': group[0][1], 't1': group[-1][2], 'speaker': speaker,
                'zh': zh, 'en': group_en,
            }
            cue_emoji = str(of._get(cue, 'emoji', '') or '').strip()
            if cue_emoji and group_index == 0:
                moment['emoji'] = cue_emoji
            elif not cue_emoji and binding == 'focus_emoji':
                moment['_emoji_cue'] = cue_index
                topic = of._get(cue, 'emoji_topic', None)
                if group_index == 0 and isinstance(topic, str) and topic in TOPICS:
                    moment['_suggested_emoji'] = TOPICS[topic]
            if layout and layout.bilingual_align == 'sentence_screens':
                # The whole sentence stays up across its phrases, a line at a time.
                moment['en'] = english
                moment['en_screens'] = of._en_screens(english)
            if binding != 'legacy':
                from backend.services.studio.templates.cloner_parts.binding import bind
                bind(moment, timed, _AUTO_EMOJI_RULES, emphasis=phrase)
            moments.append(moment)
            p_raw = ' '.join(p['s'] for p in zh)
            p_join = ''.join(p['s'] for p in zh) if _is_cjk_no_space(p_raw) else p_raw
            s_join = ' '.join(str(w.get('w') or '') for w in group_en).strip() if group_en else ''
            screens.append(
                BilingualScreen(
                    t0=moment['t0'],
                    t1=moment['t1'],
                    primary_text=p_join,
                    primary_lang=_detect_lang(p_join, aud_lang_hint),
                    secondary_text=s_join or None,
                    secondary_lang=_detect_lang(s_join, src_lang_hint) if s_join else None,
                    emphasis=phrase if phrase and phrase in p_join else '',
                    speaker=speaker,
                ).to_fill_dict()
            )
    of._close_blinks(moments, words, fps)
    for scr, mom in zip(screens, moments):
        scr['t0'] = round(float(mom['t0']), 4)
        scr['t1'] = round(float(mom['t1']), 4)
    if v3_sdk >= 3:
        _share_clipped_end(screens, fps)
    of._mark_accents(moments, words)
    if binding != 'focus':
        _attach_auto_emoji(moments, {'auto_emoji': True} if binding == 'focus_emoji' else packaging)
    cards = []
    glosses = list(of._get(packaging, 'gloss', []) or [])
    for index, card in enumerate(glosses):
        title = str(of._get(card, 'title', '')).strip()
        if not title:
            continue
        start = min(total, of._frames(of._get(card, 'at', 0) or 0, fps))
        nxt = glosses[index + 1] if index + 1 < len(glosses) else None
        end = min(total, of._frames(of._get(nxt, 'at', 0) or 0, fps)) if nxt is not None else min(total, start + of._frames(2.4, fps))
        if end <= start:
            end = min(total, start + of._frames(2.4, fps))
        cards.append({'id': f'g{index}', 'title': title, 'body': str(of._get(card, 'body', '') or ''), 'start_frame': start, 'end_frame': max(start + 1, end)})
    number = None
    for item in of._get(packaging, 'numbers', []) or []:
        start = min(total, of._frames(of._get(item, 'at', 0) or 0, fps))
        end = min(total, start + of._frames(1.2, fps))
        try:
            value = float(of._get(item, 'value', 0))
        except (TypeError, ValueError):
            continue
        number = {
            'value': value,
            'unit': str(of._get(item, 'unit', '') or ''),
            'start_frame': start,
            'end_frame': max(start + 1, end),
            'hold_frame': min(total, max(start + 1, end) + of._frames(0.6, fps)),
            'steps': 8,
        }
        break
    hook = '\n'.join(lines) if lines else str(of._get(packaging, 'kicker', '') or '')
    deck = of._deck_line(packaging)
    credit = of._caps_credit(deck, people, lines)
    accent = of._get(packaging, 'title_accent_line', len(lines) - 1 if lines else 0)
    try:
        accent = int(accent)
    except (TypeError, ValueError):
        accent = len(lines) - 1 if lines else 0
    hook_lines = [[line, index == accent] for index, line in enumerate(lines[:2])]
    issue = of._issue_line(packaging, people)
    src_start = 0.0
    if scenes:
        src_start = float(of._get(scenes[0], 'start', 0) or 0)
    audience_language = str(of._get(packaging, 'audience_language', '') or '')
    source_language = str(of._get(packaging, 'source_language', '') or '')
    guest_names = of._guest_names(people)
    host_role = re.compile(r'主持|host|interviewer', re.I)
    hosts = [person['name'] for person in people if person['name'] not in guest_names or host_role.search(person.get('role') or '')]
    guests = [person for person in people if person['name'] not in hosts]
    guest = guests[0] if len(guests) == 1 else None
    translated = bool(source_language and audience_language and source_language != audience_language)
    creator_pack_payload = None
    if template and of.template_registry.is_html_template(template):
        cp_spec = of.template_registry.get(template).base.creator_pack
        if cp_spec is not None:
            from backend.services.studio import creator_pack as cp_mod
            ov = creator_pack_overrides if isinstance(creator_pack_overrides, dict) else {}
            pack = cp_mod.load_pack(of.template_registry.resolve_dir(template))
            default_host = (guest['name'] if guest else (people[0]['name'] if people else ''))
            plan = cp_mod.resolve_render_plan(
                theme_id=str(ov.get('theme') or cp_spec.theme),
                layout_id=str(ov.get('layout') or cp_spec.default_layout),
                duration_frames=total,
                events=ov.get('events'),
                camera_mode=str(ov.get('camera_mode') or 'none'),
                camera_roi=ov.get('camera_roi'),
                camera_enabled=bool(ov.get('camera', True)),
                events_enabled=bool(ov.get('events_enabled', True)),
                reduced_motion=bool(ov.get('reduced_motion', False)),
                strength=float(ov.get('strength', 1.0)),
                host=str(ov.get('host') or default_host),
                location=str(ov.get('location') or str(of._get(packaging, 'kicker', '') or '')),
                ticker=str(ov.get('ticker') or issue),
                pack=pack,
            )
            creator_pack_payload = plan.to_overlay_dict()
    from backend.services.studio.caption_appearance import coerce_caption_appearance
    appearance_payload = coerce_caption_appearance(caption_appearance).to_fill_dict() if caption_appearance is not None else None
    from backend.services.studio.narrative_beats import resolve_narrative_beats
    narrative_beats_payload = resolve_narrative_beats(
        packaging,
        template_id=template,
        title_lines=lines[:2],
        cues=of._get(packaging, 'cues', None) or words,
        duration=duration,
    )
    scene_geometry_payload = _build_scene_geometry(
        scenes,
        canvas_w=canvas_w,
        canvas_h=canvas_h,
        duration=duration,
    )
    return {
        'fps': fps,
        'T': duration,
        'kicker': str(of._get(packaging, 'kicker', '') or '')[:16],
        'hook': {'text': hook, 'until_frame': total},
        'hook_lines': hook_lines,
        'hook_trk': credit,
        'title_lines': lines[:2],
        'topic': of._short_topic(lines, people),
        'words': words,
        'moments': moments,
        'screens': screens,
        'scene_geometry': scene_geometry_payload,
        **({'composition': holds} if (holds := _composition(scenes)) else {}),
        'gloss': cards,
        'number': number,
        'speakers': people,
        # Single identified guest and the known hosts among the speakers, for card templates.
        'guest': dict(guest) if guest else None,
        'hosts': hosts,
        'deck': deck,
        'credit': credit,
        'issue': issue,
        'src_start_tc': of._timecode(src_start),
        'stickers': [],
        'safe_area': area,
        'audience_language': audience_language,
        'source_language': source_language,
        'subtitle_mode': subtitle_mode or ('bilingual' if any(w.get('original') for w in words) else 'single'),
        # True when the captions were translated from another language (drives disclosure lines).
        'translated': translated,
        **({'caption_appearance': appearance_payload} if appearance_payload is not None else {}),
        **({'creator_pack': creator_pack_payload} if creator_pack_payload is not None else {}),
        **({'narrative_beats': narrative_beats_payload} if narrative_beats_payload is not None else {}),
    }


def _without_video_title(fill: dict) -> dict:
    """Drop the cover hook from the pixels. The unpainted fill keeps it for the cover."""
    hook = dict(fill.get('hook') or {})
    hook['text'] = ''
    return {**fill, 'hook': hook, 'hook_lines': [], 'title_lines': [], 'topic': ''}


def paint_fill(fill: dict, packaging, template: str | None = None) -> dict:
    """The fill the HTML template paints onto the video.

    The cover still reads ``packaging.title_lines``. The clip does not burn a magazine
    headline, an opening title card, or the street topic line. Captions, speaker names,
    the editorial deck and byline, and the footer stay.

    ``build_fill`` keeps ``title_lines`` so a caller that has not painted yet still sees
    them. Stripping here also changes the overlay cache key, so an older movie that
    burned the title is not reused. A caller that does not name an HTML template and
    has captions off also clears the deck chrome.
    """
    of = _of()
    layout = of._caption_layout(template)
    title_on = of._get(packaging, 'title_enabled', True) is not False
    # Card templates (e.g. interview_card, podcast_dark) declare burn_cover_title unless disabled (#742).
    painted = fill if (title_on and layout and layout.burn_cover_title) else of._without_video_title(fill)
    if not title_on:
        painted = {**painted, 'title': '', 'kicker': '', 'deck': '', 'hook_trk': ''}
    if of._get(packaging, 'captions_enabled', True) is not False:
        return painted
    if of.template_registry.is_html_template(template):
        return painted
    return {**painted, 'kicker': '', 'deck': '', 'hook_trk': '', 'credit': ''}
