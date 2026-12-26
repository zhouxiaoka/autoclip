"""Lightweight editing-style recommendation.

Answers from a file header and ffprobe. A URL is accepted but not downloaded.
Unknown input and anything that exceeds the budget stay on editorial. The
body is enums only: no titles, names, paths, or durations.
"""
from __future__ import annotations

import json
import subprocess
import tempfile
import time
from pathlib import Path

TEMPLATES = ('editorial', 'street', 'classic')
REASONS = ('seated_interview', 'street_quick', 'speech', 'profile_match', 'default', 'timeout')
SCENES = ('seated_interview', 'street', 'speech', 'unknown')
PEOPLE = ('solo', 'duo', 'group', 'unknown')
PACES = ('calm', 'fast', 'unknown')
CAPTIONS = ('bilingual', 'zh', 'en', 'none', 'unknown')
BUCKETS = ('short', 'medium', 'long', 'unknown')
_SIGNAL_KEYS = {
    'scene': SCENES,
    'people': PEOPLE,
    'pace': PACES,
    'captions': CAPTIONS,
    'duration_bucket': BUCKETS,
}
BUDGET_SEC = 1.8


def signals_from_media(width: int | None, height: int | None, duration: float | None) -> dict:
    """Map picture shape and length onto enums. Faces and words are not read."""
    scene = 'unknown'
    pace = 'unknown'
    bucket = 'unknown'
    if isinstance(duration, (int, float)) and not isinstance(duration, bool) and duration > 0:
        if duration <= 180:
            bucket = 'short'
        elif duration >= 600:
            bucket = 'long'
        else:
            bucket = 'medium'
    if isinstance(width, int) and isinstance(height, int) and width > 0 and height > 0 and bucket != 'unknown':
        portrait = height > width * 1.05
        if portrait and duration is not None and duration <= 180:
            scene, pace = 'street', 'fast'
        elif not portrait and duration is not None and duration >= 600:
            scene, pace = 'seated_interview', 'calm'
        else:
            scene, pace = 'speech', 'calm'
    return {
        'scene': scene,
        'people': 'unknown',
        'pace': pace,
        'captions': 'unknown',
        'duration_bucket': bucket,
    }


def _is_zh_locale(locale: str | None) -> bool:
    if not locale:
        return False
    norm = locale.strip().lower().replace('_', '-')
    return norm == 'zh' or norm.startswith('zh-')


def _normalize_aspect(aspect: str | None) -> str:
    norm = (aspect or '').strip().lower()
    return 'landscape' if norm == 'landscape' else 'portrait'


def _editorial_landscape_visible(locale: str | None, catalog_items=None) -> bool:
    if isinstance(catalog_items, (list, tuple)) and catalog_items:
        return any(
            isinstance(item, dict) and str(item.get('id') or '').strip() == 'editorial_landscape'
            for item in catalog_items
        )
    try:
        from backend.services.studio.templates import catalog as template_catalog

        visible_items = template_catalog.list_template_items(include_remote=False, locale=locale).get('templates', [])
        return any(
            isinstance(item, dict) and str(item.get('id') or '').strip() == 'editorial_landscape'
            for item in visible_items
        )
    except Exception:  # noqa: BLE001 - safe fallback when catalog is unavailable
        return True


def _default_template_for_locale(
    locale: str | None,
    *,
    aspect: str | None = None,
    catalog_items=None,
) -> str:
    if _normalize_aspect(aspect) == 'landscape':
        try:
            from backend.services.studio.templates import registry as template_registry

            if (
                template_registry.template_supports_aspect('editorial_landscape', 'landscape')
                and _editorial_landscape_visible(locale, catalog_items=catalog_items)
            ):
                return 'editorial_landscape'
        except Exception:  # noqa: BLE001 - safe fallback when registry is unavailable
            pass
        return 'classic'
    # Chinese vertical platforms render `interview_zh` via `classic` (50.6% zero-export vs
    # editorial's 74.2%, zero remote-download failure risk). Non-Chinese keeps `editorial`.
    return 'classic' if _is_zh_locale(locale) else 'editorial'


def _landscape_fallback_candidates(
    catalog_items,
    *,
    reason: str,
    default_tpl: str,
) -> list[dict]:
    """Build deterministic landscape-only fallback candidates when V2 match has no profiled hit."""
    seen: set[str] = set()
    rows: list[dict] = []

    def _push(tid: str, score: float, collection=None, archetype=None) -> None:
        if not tid or tid in seen:
            return
        seen.add(tid)
        rows.append({
            'id': tid,
            'score': score,
            'reason_code': reason,
            'collection': collection if isinstance(collection, str) else None,
            'archetype': archetype if isinstance(archetype, str) else None,
        })

    _push(default_tpl, 1.0)
    if isinstance(catalog_items, (list, tuple)):
        for item in catalog_items:
            if not isinstance(item, dict):
                continue
            tid = str(item.get('id') or '').strip()
            if not tid or tid in seen:
                continue
            aspects = item.get('aspects')
            if not aspects and isinstance(item.get('match_profile'), dict):
                aspects = item['match_profile'].get('aspects')
            if isinstance(aspects, (list, tuple)) and 'landscape' in [str(a).strip().lower() for a in aspects]:
                _push(tid, 0.85, item.get('collection'), item.get('archetype'))
            if len(rows) >= 3:
                break
    if len(rows) < 3:
        _push('classic', 0.5)
    return rows[:3]


def decide(
    signals: dict,
    *,
    locale: str | None = None,
    aspect: str | None = None,
    catalog_items=None,
) -> tuple[str, str]:
    """Street when the picture is a short vertical or the pace is fast."""
    scene = signals.get('scene')
    pace = signals.get('pace')
    norm_aspect = _normalize_aspect(aspect)
    default_tpl = _default_template_for_locale(locale, aspect=norm_aspect, catalog_items=catalog_items)
    if norm_aspect == 'landscape':
        if scene == 'seated_interview':
            return default_tpl, 'seated_interview'
        if scene == 'speech':
            return default_tpl, 'speech'
        if scene == 'street' or pace == 'fast':
            return default_tpl, 'street_quick'
        return default_tpl, 'default'
    if scene == 'street' or pace == 'fast':
        # Avoid dumping Chinese local talking-head clips into 64px punchy `street` by default.
        return (default_tpl if _is_zh_locale(locale) else 'street'), 'street_quick'
    if scene == 'seated_interview':
        return default_tpl, 'seated_interview'
    if scene == 'speech':
        return default_tpl, 'speech'
    return default_tpl, 'default'


def pack(
    template: str,
    reason: str,
    signals: dict | None,
    *,
    candidates: list[dict] | None = None,
    matcher_version: str = 'v1',
) -> dict:
    from backend.services.studio.templates.spec import is_valid_template_slug

    raw = signals or {}
    valid_template = template if (template in TEMPLATES or is_valid_template_slug(template)) else 'editorial'
    valid_reason = reason if reason in REASONS else 'default'
    resolved_candidates = candidates if candidates is not None else [{
        'id': valid_template,
        'score': 1.0,
        'reason_code': valid_reason,
        'collection': None,
        'archetype': None,
    }]
    return {
        'template': valid_template,
        'reason_code': valid_reason,
        'signals': {
            key: raw.get(key) if raw.get(key) in allowed else 'unknown'
            for key, allowed in _SIGNAL_KEYS.items()
        },
        'matcher_version': matcher_version if matcher_version in ('v1', 'v2') else 'v1',
        'candidates': resolved_candidates,
    }


def fallback(
    reason: str = 'default',
    *,
    locale: str | None = None,
    aspect: str | None = None,
    catalog_items=None,
) -> dict:
    norm_aspect = _normalize_aspect(aspect)
    default_tpl = _default_template_for_locale(locale, aspect=norm_aspect, catalog_items=catalog_items)
    candidates = (
        _landscape_fallback_candidates(catalog_items, reason=reason, default_tpl=default_tpl)
        if norm_aspect == 'landscape'
        else None
    )
    return pack(
        default_tpl,
        reason,
        signals_from_media(None, None, None),
        candidates=candidates,
        matcher_version='v1',
    )


def probe_header(header: bytes, budget: float) -> dict:
    """ffprobe the first megabyte. A partial file that will not probe stays unknown."""
    if not header:
        return signals_from_media(None, None, None)
    from backend.utils.ffmpeg_utils import get_ffprobe_path
    with tempfile.TemporaryDirectory() as directory:
        # ffprobe cannot reopen a delete-on-close NamedTemporaryFile on Windows.
        sample = Path(directory) / 'sample.mp4'
        sample.write_bytes(header[: 1024 * 1024])
        try:
            completed = subprocess.run(
                [get_ffprobe_path(), '-v', 'error', '-show_entries', 'format=duration:stream=width,height,codec_type', '-of', 'json', str(sample)],
                capture_output=True, timeout=max(0.05, min(budget, BUDGET_SEC)), check=False,
            )
        except subprocess.TimeoutExpired as error:
            raise TimeoutError('probe timed out') from error
    if completed.returncode != 0 or not completed.stdout:
        return signals_from_media(None, None, None)
    try:
        payload = json.loads(completed.stdout)
    except json.JSONDecodeError:
        return signals_from_media(None, None, None)
    width = height = None
    for stream in payload.get('streams') or []:
        if not isinstance(stream, dict):
            continue
        if stream.get('codec_type') in (None, 'video') and isinstance(stream.get('width'), int):
            width = stream.get('width')
            height = stream.get('height') if isinstance(stream.get('height'), int) else None
            break
    duration = None
    raw_duration = (payload.get('format') or {}).get('duration') if isinstance(payload.get('format'), dict) else None
    try:
        duration = float(raw_duration)
    except (TypeError, ValueError):
        duration = None
    return signals_from_media(width, height, duration)


def recommend_template(
    *,
    url: str | None = None,
    header: bytes | None = None,
    budget: float = BUDGET_SEC,
    probe=None,
    clock=None,
    locale: str | None = None,
    aspect: str | None = None,
    catalog_items=None,
) -> dict:
    """Return before `budget` seconds. `url` is not fetched."""
    del url  # accepted so the route can validate it; the probe never opens it
    clock = time.monotonic if clock is None else clock
    probe = probe_header if probe is None else probe
    norm_aspect = _normalize_aspect(aspect)
    started = clock()
    if not header:
        if locale or norm_aspect == 'landscape':
            try:
                from backend.services.studio.template_matcher_v2 import match_templates_v2

                empty_sig = signals_from_media(None, None, None)
                matcher_ver, matched = match_templates_v2(
                    {**empty_sig, 'aspect': norm_aspect},
                    catalog_items=catalog_items,
                    locale=locale,
                    aspect=norm_aspect,
                    top_k=3,
                )
                if matcher_ver == 'v2' and matched:
                    top = matched[0]
                    return pack(
                        top.id,
                        top.reason_code,
                        empty_sig,
                        candidates=[c.to_dict() for c in matched],
                        matcher_version='v2',
                    )
            except Exception:  # noqa: BLE001 - V2 matching never breaks V1 recommendation
                pass
        return fallback('default', locale=locale, aspect=norm_aspect, catalog_items=catalog_items)
    remaining = budget - (clock() - started)
    if remaining <= 0:
        return fallback('timeout', locale=locale, aspect=norm_aspect, catalog_items=catalog_items)
    try:
        signals = probe(header, remaining)
    except TimeoutError:
        return fallback('timeout', locale=locale, aspect=norm_aspect, catalog_items=catalog_items)
    if clock() - started > budget:
        return fallback('timeout', locale=locale, aspect=norm_aspect, catalog_items=catalog_items)
    norm_signals = signals if isinstance(signals, dict) else {}
    v1_template, v1_reason = decide(norm_signals, locale=locale, aspect=norm_aspect, catalog_items=catalog_items)
    try:
        from backend.services.studio.template_matcher_v2 import match_templates_v2

        matcher_ver, matched = match_templates_v2(
            {**norm_signals, 'aspect': norm_aspect},
            catalog_items=catalog_items,
            locale=locale,
            aspect=norm_aspect,
            top_k=3,
        )
        if matcher_ver == 'v2' and matched:
            top = matched[0]
            return pack(
                top.id,
                top.reason_code,
                norm_signals,
                candidates=[c.to_dict() for c in matched],
                matcher_version='v2',
            )
    except Exception:  # noqa: BLE001 - V2 matching never breaks V1 recommendation
        pass
    candidates = (
        _landscape_fallback_candidates(catalog_items, reason=v1_reason, default_tpl=v1_template)
        if norm_aspect == 'landscape'
        else None
    )
    return pack(v1_template, v1_reason, norm_signals, candidates=candidates, matcher_version='v1')
