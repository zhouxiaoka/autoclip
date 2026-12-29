"""Local <5ms V2 template matching engine (aligned with 348-template Astra V2 schema).

Scores catalog templates purely in-memory using each template's optional
``match_profile``, ``collection``, and ``archetype`` metadata.
Supports both the live Astra V2 ``match_profile`` contract:
  - ``formats`` (weighted dict: talking_head, duo_interview, podcast_solo, podcast_duo,
    screencast, gaming, vlog, documentary, keynote, product_demo, news_commentary)
  - ``aspects``, ``framing``, ``needs_face``, ``subject_layer``
  - ``energy`` (calm | moderate | punchy), ``tone``, ``caption_density``
  - ``language_fit`` (zh | en | bilingual), ``platforms``, ``ordinary_footage_verified``
and backwards-compatible keys (``genres``, ``scenes``, ``paces``, ``duration_buckets``,
``locales``, ``requires_subtitle``).

Zero network or LLM calls. Gracefully falls back to V1 ``editorial/street`` when
no templates carry a ``match_profile`` or when no profiled candidate scores > 0.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from backend.services.studio.templates.spec import is_valid_template_slug

_SCENE_TO_GENRES: dict[str, frozenset[str]] = {
    'seated_interview': frozenset({'interview', 'podcast', 'talk', 'seated_interview', 'dialogue'}),
    'street': frozenset({'street', 'vlog', 'fast', 'shorts', 'hook', 'reaction'}),
    'speech': frozenset({'speech', 'knowledge', 'explainer', 'education', 'talk', 'monologue'}),
}

_SIGNAL_TO_FORMATS: dict[str, tuple[str, ...]] = {
    'seated_interview': ('duo_interview', 'podcast_duo', 'podcast_solo', 'talking_head'),
    'interview': ('duo_interview', 'podcast_duo', 'talking_head', 'podcast_solo'),
    'podcast': ('podcast_duo', 'podcast_solo', 'duo_interview', 'talking_head'),
    'speech': ('talking_head', 'keynote', 'podcast_solo', 'news_commentary', 'documentary'),
    'talk': ('talking_head', 'podcast_solo', 'keynote', 'news_commentary'),
    'knowledge': ('keynote', 'talking_head', 'documentary', 'screencast', 'news_commentary'),
    'explainer': ('keynote', 'screencast', 'talking_head', 'documentary'),
    'street': ('vlog', 'talking_head', 'product_demo'),
    'vlog': ('vlog', 'talking_head', 'documentary'),
    'gameplay': ('gaming', 'screencast'),
    'gaming': ('gaming', 'screencast'),
    'documentary': ('documentary', 'keynote', 'news_commentary'),
    'keynote': ('keynote', 'talking_head', 'product_demo'),
    'screencast': ('screencast', 'product_demo', 'keynote'),
    'product_demo': ('product_demo', 'screencast', 'keynote'),
    'news': ('news_commentary', 'talking_head', 'documentary'),
    'news_commentary': ('news_commentary', 'talking_head', 'documentary'),
    'sport': ('vlog', 'documentary', 'gaming'),
    'promo': ('product_demo', 'keynote', 'vlog'),
}

_PLATFORM_ALIASES: dict[str, str] = {
    'youtube_shorts': 'shorts',
    'yt_shorts': 'shorts',
    'instagram_reels': 'reels',
    'ig_reels': 'reels',
    'xhs': 'xiaohongshu',
    'rednote': 'xiaohongshu',
}

_PACE_TO_ENERGY: dict[str, str] = {
    'calm': 'calm',
    'slow': 'calm',
    'moderate': 'moderate',
    'medium': 'moderate',
    'fast': 'punchy',
    'punchy': 'punchy',
    'high': 'punchy',
}


@dataclass(frozen=True)
class MatchedCandidate:
    id: str
    score: float
    reason_code: str
    collection: str | None = None
    archetype: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            'id': self.id,
            'score': round(float(self.score), 3),
            'reason_code': self.reason_code,
            'collection': self.collection,
            'archetype': self.archetype,
        }


def _norm_str_set(value: Any) -> set[str]:
    if isinstance(value, str):
        cleaned = value.strip().lower()
        return {cleaned} if cleaned else set()
    if isinstance(value, (list, tuple, set, frozenset)):
        return {str(v).strip().lower() for v in value if isinstance(v, str) and v.strip()}
    return set()


def _norm_platform_set(value: Any) -> set[str]:
    raw = _norm_str_set(value)
    return {_PLATFORM_ALIASES.get(p, p) for p in raw}


def _locale_matches(targets: set[str], locale: str | None) -> bool:
    if not targets or 'global' in targets or '*' in targets:
        return True
    if not locale:
        return False
    norm = locale.strip().lower().replace('_', '-')
    short = norm.split('-', 1)[0]
    if 'overseas' in targets and short != 'zh':
        return True
    return norm in targets or short in targets


def _target_formats(signals: Mapping[str, Any]) -> list[str]:
    ordered: list[str] = []
    seen: set[str] = set()

    def _add(fmt: str) -> None:
        if fmt and fmt not in seen:
            seen.add(fmt)
            ordered.append(fmt)

    for key in ('format', 'content_type', 'video_category', 'scene', 'goal'):
        raw = str(signals.get(key) or '').strip().lower()
        if not raw or raw in ('unknown', 'auto', 'other'):
            continue
        if raw in _SIGNAL_TO_FORMATS:
            for fmt in _SIGNAL_TO_FORMATS[raw]:
                _add(fmt)
        else:
            _add(raw)

    # Refine solo vs duo interview priority when people signal is present
    people = str(signals.get('people') or '').strip().lower()
    if people == 'solo':
        for preferred in ('talking_head', 'podcast_solo'):
            if preferred in ordered:
                ordered.remove(preferred)
                ordered.insert(0, preferred)
    elif people in ('duo', 'group'):
        for preferred in ('duo_interview', 'podcast_duo'):
            if preferred in ordered:
                ordered.remove(preferred)
                ordered.insert(0, preferred)
    return ordered


def score_template_item(item: Mapping[str, Any], signals: Mapping[str, Any]) -> tuple[float, str]:
    """Deterministically score one catalog item against lightweight media/content signals."""
    profile = item.get('match_profile')
    if not isinstance(profile, Mapping) or not profile:
        return 0.0, 'default'

    score = 0.0
    reason = 'profile_match'

    scene = str(signals.get('scene') or '').strip().lower()
    content_type = str(signals.get('content_type') or '').strip().lower()
    goal = str(signals.get('goal') or '').strip().lower()
    aspect = str(signals.get('aspect') or '').strip().lower()
    pace = str(signals.get('pace') or '').strip().lower()
    energy_sig = str(signals.get('energy') or '').strip().lower()
    duration_bucket = str(signals.get('duration_bucket') or '').strip().lower()
    locale = str(signals.get('locale') or '').strip().lower() or None
    has_subtitle = signals.get('has_subtitle')
    has_face = signals.get('has_face')
    framing_sig = str(signals.get('framing') or '').strip().lower()
    req_platforms = _norm_platform_set(signals.get('platforms') or signals.get('platform'))

    # 1. Aspect compatibility (hard penalty on explicit mismatch)
    profile_aspects = _norm_str_set(profile.get('aspects') or profile.get('aspect'))
    if profile_aspects and aspect and aspect != 'unknown':
        if aspect in profile_aspects:
            score += 2.0
        else:
            score -= 4.0

    # 2. Live Astra V2 weighted `formats` dict (weight * 3.5)
    formats_map = profile.get('formats')
    if isinstance(formats_map, Mapping) and formats_map:
        targets = _target_formats(signals)
        best_weight = 0.0
        for idx, fmt in enumerate(targets):
            raw_w = formats_map.get(fmt)
            if isinstance(raw_w, (int, float)) and not isinstance(raw_w, bool) and raw_w > 0:
                # Primary format match gets full weight; secondary alias gets slight decay
                decay = 1.0 if idx == 0 else (0.94 if idx == 1 else 0.88)
                weighted = float(raw_w) * decay
                if weighted > best_weight:
                    best_weight = weighted
        if best_weight > 0:
            score += best_weight * 3.5
            if scene == 'street':
                reason = 'street_quick'
            elif scene == 'seated_interview':
                reason = 'seated_interview'
            elif scene == 'speech':
                reason = 'speech'

    # 3. Backwards-compatible `genres` / `scenes` / `content_types`
    profile_genres = (
        _norm_str_set(profile.get('genres'))
        | _norm_str_set(profile.get('scenes'))
        | _norm_str_set(profile.get('content_types'))
    )
    scene_aliases = _SCENE_TO_GENRES.get(scene, frozenset({scene}) if scene and scene != 'unknown' else frozenset())
    if profile_genres:
        if content_type and content_type in profile_genres:
            score += 3.2
        elif scene_aliases and (profile_genres & scene_aliases):
            score += 3.0
            if scene == 'street':
                reason = 'street_quick'
            elif scene == 'seated_interview':
                reason = 'seated_interview'
            elif scene == 'speech':
                reason = 'speech'

    # 4. Goal match
    profile_goals = _norm_str_set(profile.get('goals') or profile.get('goal'))
    if profile_goals and goal and goal != 'auto' and goal in profile_goals:
        score += 1.5

    # 5. Live Astra V2 `energy` (calm | moderate | punchy) + legacy `paces`
    profile_energy = str(profile.get('energy') or '').strip().lower()
    desired_energy = _PACE_TO_ENERGY.get(energy_sig or pace, '')
    if profile_energy and desired_energy:
        if profile_energy == desired_energy:
            score += 1.5
            if desired_energy == 'punchy' and reason == 'profile_match':
                reason = 'street_quick'
        elif 'moderate' in (profile_energy, desired_energy):
            score += 0.6
        else:
            # Direct opposite: calm vs punchy
            score -= 0.8
    else:
        profile_paces = _norm_str_set(profile.get('paces') or profile.get('pace'))
        if profile_paces and pace and pace != 'unknown':
            if pace in profile_paces:
                score += 1.5
                if pace == 'fast' and reason == 'profile_match':
                    reason = 'street_quick'

    # 6. Duration bucket match
    profile_durations = _norm_str_set(profile.get('duration_buckets') or profile.get('duration_bucket'))
    if profile_durations and duration_bucket and duration_bucket != 'unknown':
        if duration_bucket in profile_durations:
            score += 1.0

    # 7. Live Astra V2 `language_fit` (with strict CJK font-degradation guard) + legacy `locales`
    lang_fit = _norm_str_set(profile.get('language_fit'))
    if lang_fit and locale:
        short_loc = locale.replace('_', '-').split('-', 1)[0]
        if short_loc == 'zh':
            if 'zh' in lang_fit or 'bilingual' in lang_fit:
                score += 1.2
            elif lang_fit == {'en'}:
                # Explicit penalty: English-only typography degrades CJK readability
                score -= 2.5
        else:
            if short_loc in lang_fit or 'en' in lang_fit or 'bilingual' in lang_fit:
                score += 1.0
            elif lang_fit == {'zh'}:
                score -= 1.5
    else:
        profile_locales = _norm_str_set(profile.get('target_locales') or profile.get('locales'))
        if profile_locales and locale:
            if _locale_matches(profile_locales, locale):
                score += 1.0
            else:
                score -= 1.5

    # 8. Live Astra V2 `platforms` alignment
    profile_platforms = _norm_platform_set(profile.get('platforms'))
    if profile_platforms and req_platforms:
        if profile_platforms & req_platforms:
            score += 1.2

    # 9. `framing`, `needs_face`, `caption_density`, and legacy `requires_subtitle`
    if has_face is False and profile.get('needs_face') is True:
        score -= 2.0
    elif has_face is True and profile.get('needs_face') is True:
        score += 0.4

    profile_framing = str(profile.get('framing') or '').strip().lower()
    if framing_sig and profile_framing and framing_sig == profile_framing:
        score += 0.6

    caption_density = str(profile.get('caption_density') or '').strip().lower()
    if has_subtitle is False:
        if profile.get('requires_subtitle') is True:
            score -= 3.0
        elif caption_density == 'heavy':
            score -= 1.5
    elif has_subtitle is True:
        if profile.get('requires_subtitle') is True or caption_density in ('heavy', 'medium'):
            score += 0.5

    # 9b. Heavy subject-matte / depth templates (e.g. depth_billboard, depth_zen):
    # Dual-pass overlay + ONNX subject_matte causes >10% downgrade rates and +63% Windows P90
    # render latency when auto-selected by default. Down-weight them in automatic ranking so
    # lightweight 2-layer styles win default/URL-only picks while depth styles remain selectable.
    tid_lower = str(item.get('id') or '').strip().lower()
    item_tags = _norm_str_set(item.get('tags'))
    is_depth_matte = (
        profile.get('subject_layer') is True
        or tid_lower.startswith('depth_')
        or 'depth' in item_tags
    )
    if is_depth_matte:
        score -= 2.5
        if has_face is not True:
            # Without confirmed frontal face framing, depth behind-subject cutouts often mis-crop.
            score -= 1.5

    # 10. Quality boost for `ordinary_footage_verified: true` + installed/featured tie-breakers
    if score > 0:
        if profile.get('ordinary_footage_verified') is True:
            score += 0.8
        if item.get('installed'):
            score += 0.3
        if item.get('featured'):
            score += 0.15

    return score, reason


def _item_aspects(item: Mapping[str, Any]) -> tuple[str, ...]:
    raw = item.get('aspects')
    if not raw and isinstance(item.get('match_profile'), Mapping):
        raw = item['match_profile'].get('aspects')
    if isinstance(raw, (list, tuple)) and raw:
        cleaned = tuple(str(a).strip().lower() for a in raw if str(a).strip())
        if cleaned:
            return cleaned
    return ('portrait',)


def match_templates_v2(
    signals: Mapping[str, Any],
    *,
    catalog_items: Sequence[Mapping[str, Any]] | None = None,
    locale: str | None = None,
    aspect: str | None = None,
    top_k: int = 3,
) -> tuple[str, list[MatchedCandidate]]:
    """Rank catalog templates by ``match_profile`` in <5ms.

    Returns ``(matcher_version, candidates)`` where ``matcher_version`` is ``'v2'``
    when at least one profiled candidate scored > 0, else ``('v1', [])`` so callers
    fall back smoothly to V1 ``editorial/street``.
    """
    items = catalog_items
    if items is None:
        try:
            from backend.services.studio.templates import catalog
            items = catalog.list_template_items(include_remote=True, locale=locale).get('templates', [])
        except Exception:  # noqa: BLE001 - cold-start safe fallback to V1
            items = []

    effective_signals = dict(signals or {})
    if locale and not effective_signals.get('locale'):
        effective_signals['locale'] = locale
    target_aspect = (aspect or str(effective_signals.get('aspect') or '')).strip().lower()
    if target_aspect not in ('portrait', 'landscape', 'square'):
        target_aspect = ''

    scored: list[tuple[float, bool, int, str, MatchedCandidate]] = []
    for item in items:
        if not isinstance(item, Mapping):
            continue
        tid = str(item.get('id') or '').strip()
        if not tid or tid == 'classic' or not is_valid_template_slug(tid):
            continue
        if target_aspect and target_aspect not in _item_aspects(item):
            continue
        if not isinstance(item.get('match_profile'), Mapping) or not item.get('match_profile'):
            continue
        sc, reason = score_template_item(item, effective_signals)
        if sc <= 0:
            continue
        candidate = MatchedCandidate(
            id=tid,
            score=sc,
            reason_code=reason,
            collection=item.get('collection') if isinstance(item.get('collection'), str) else None,
            archetype=item.get('archetype') if isinstance(item.get('archetype'), str) else None,
        )
        scored.append((
            -sc,
            not bool(item.get('installed')),
            int(item.get('order', 100) or 100),
            tid,
            candidate,
        ))

    if not scored:
        return 'v1', []

    scored.sort(key=lambda row: (row[0], row[1], row[2], row[3]))
    limit = max(1, int(top_k))
    return 'v2', [row[4] for row in scored[:limit]]
