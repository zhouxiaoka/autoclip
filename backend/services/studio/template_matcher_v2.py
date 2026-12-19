"""Local <5ms V2 template matching engine (PR C2 — 1,000+ template catalog).

Scores catalog templates purely in-memory using each template's optional
``match_profile``, ``collection``, and ``archetype`` metadata (added in PR #1286).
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
    duration_bucket = str(signals.get('duration_bucket') or '').strip().lower()
    locale = str(signals.get('locale') or '').strip().lower() or None
    has_subtitle = signals.get('has_subtitle')

    # 1. Aspect compatibility (hard penalty on explicit mismatch)
    profile_aspects = _norm_str_set(profile.get('aspects') or profile.get('aspect'))
    if profile_aspects and aspect and aspect != 'unknown':
        if aspect in profile_aspects:
            score += 2.0
        else:
            score -= 4.0

    # 2. Scene / genre / category match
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

    # 3. Goal match
    profile_goals = _norm_str_set(profile.get('goals') or profile.get('goal'))
    if profile_goals and goal and goal != 'auto' and goal in profile_goals:
        score += 1.5

    # 4. Pace match
    profile_paces = _norm_str_set(profile.get('paces') or profile.get('pace'))
    if profile_paces and pace and pace != 'unknown':
        if pace in profile_paces:
            score += 1.5
            if pace == 'fast' and reason == 'profile_match':
                reason = 'street_quick'

    # 5. Duration bucket match
    profile_durations = _norm_str_set(profile.get('duration_buckets') or profile.get('duration_bucket'))
    if profile_durations and duration_bucket and duration_bucket != 'unknown':
        if duration_bucket in profile_durations:
            score += 1.0

    # 6. Locale fit
    profile_locales = _norm_str_set(profile.get('target_locales') or profile.get('locales'))
    if profile_locales and locale:
        if _locale_matches(profile_locales, locale):
            score += 1.0
        else:
            score -= 1.5

    # 7. Subtitle requirement
    requires_sub = profile.get('requires_subtitle')
    if requires_sub is True:
        if has_subtitle is False:
            score -= 3.0
        elif has_subtitle is True:
            score += 0.5

    # 8. Deterministic tie-breakers (prefer already-installed and featured styles)
    if score > 0:
        if item.get('installed'):
            score += 0.3
        if item.get('featured'):
            score += 0.15

    return score, reason


def match_templates_v2(
    signals: Mapping[str, Any],
    *,
    catalog_items: Sequence[Mapping[str, Any]] | None = None,
    locale: str | None = None,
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

    scored: list[tuple[float, bool, int, str, MatchedCandidate]] = []
    for item in items:
        if not isinstance(item, Mapping):
            continue
        tid = str(item.get('id') or '').strip()
        if not tid or tid == 'classic' or not is_valid_template_slug(tid):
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
