"""Which clips use an HTML template.

Portrait outputs use the selected template. Intel (x86_64) Macs stay on
classic: that path is unverified until a real Intel Mac runs the overlay.
The downgrade reason is ``intel_mac_unverified``.
"""
from __future__ import annotations

from backend.core.failure_codes import UserFacingError
import platform
import sys

from backend.services.studio.features import flag_enabled, resolve_features
from backend.services.studio.templates import registry as template_registry
from backend.services.studio.templates.spec import HTML_TEMPLATE_IDS, STYLE_IDS

HTML_TEMPLATES = HTML_TEMPLATE_IDS
_INTEL = {'x86_64', 'amd64', 'i386'}


def _is_html(name: str | None) -> bool:
    return template_registry.is_html_template(name)


def _is_style(name: str | None) -> bool:
    return template_registry.is_valid_style(name)


def _resolved(features: dict | None) -> dict:
    """Apply the kill switch. A raw snapshot with safe mode on is off."""
    return resolve_features(features if isinstance(features, dict) else None)


def intel_mac_unverified(system: str | None = None, machine: str | None = None) -> bool:
    """x86_64 macOS has not been timed. Those machines render classic."""
    system = sys.platform if system is None else system
    machine = platform.machine() if machine is None else machine
    return system == 'darwin' and machine.lower() in _INTEL


def selected_template(generation: dict | None) -> str | None:
    """The selected HTML template when the feature is enabled."""
    if not isinstance(generation, dict):
        return None
    if not flag_enabled(_resolved(generation.get('features')), 'pkg_templates_v1'):
        return None
    name = generation.get('html_template')
    return name if _is_html(name) else None


def selected_landscape_template(generation: dict | None) -> str | None:
    """The selected landscape HTML template when the feature is enabled."""
    if not isinstance(generation, dict):
        return None
    if not flag_enabled(_resolved(generation.get('features')), 'pkg_templates_v1'):
        return None
    name = generation.get('landscape_template')
    return name if _is_html(name) else None


def selected_template_for_aspect(generation: dict | None, aspect: str) -> str | None:
    """Resolve the HTML template for one output variant's effective aspect without aspect_mismatch.

    - ``landscape`` / ``original``: prefer explicit ``landscape_template`` (respecting explicit
      ``'classic'``); otherwise reuse ``html_template`` only when it actually supports ``landscape``.
    - ``portrait``: use ``html_template`` only when it supports ``portrait`` (never forcing a
      landscape-only template onto vertical outputs).
    """
    if not isinstance(generation, dict):
        return None
    if not flag_enabled(_resolved(generation.get('features')), 'pkg_templates_v1'):
        return None
    portrait_raw = generation.get('html_template')
    landscape_raw = generation.get('landscape_template')
    if aspect in ('landscape', 'original'):
        if landscape_raw == 'classic':
            return None
        if _is_html(landscape_raw) and template_registry.template_supports_aspect(landscape_raw, aspect):
            return landscape_raw
        if _is_html(portrait_raw) and template_registry.template_supports_aspect(portrait_raw, 'landscape'):
            return portrait_raw
        return None
    if portrait_raw == 'classic':
        return None
    if _is_html(portrait_raw) and template_registry.template_supports_aspect(portrait_raw, aspect):
        return portrait_raw
    return None


def style_for_request(template: str | None, features: dict | None = None) -> dict[str, str]:
    """The style a request will actually use. Unsupported names raise ValueError."""
    if template is not None and not _is_style(template):
        raise UserFacingError('不支持的剪辑风格')
    requested = template or 'classic'
    applied = requested if _is_html(requested) and flag_enabled(_resolved(features), 'pkg_templates_v1') else 'classic'
    return {'template': applied, 'requested_template': requested}


def recorded_style(html_template: str | None, requested_template: str | None = None, features: dict | None = None) -> dict[str, str]:
    """What an export job should say it used. The flag-off path stays classic."""
    requested = requested_template if _is_style(requested_template) else None
    if requested is None and _is_style(html_template):
        requested = html_template
    return style_for_request(requested, features)


def style_from_generation(generation: dict | None) -> dict[str, str]:
    """The style already stored for this run, or classic when the flag left the request unused."""
    if isinstance(generation, dict):
        stored = generation.get('template')
        requested = generation.get('requested_template')
        if _is_style(stored) and _is_style(requested):
            return {'template': stored, 'requested_template': requested}
    requested = None
    if isinstance(generation, dict):
        raw = generation.get('requested_template') or generation.get('html_template')
        if _is_style(raw):
            requested = raw
    applied = selected_template(generation) or 'classic'
    return {'template': applied, 'requested_template': requested or 'classic'}


def manual_draft_template(state: dict, *, aspect: str | None = None) -> str | None:
    """A confirmed plan owns its request, including an explicit classic choice.

    Older plans can lack the raw import options. Only inherit an actual request
    from that generation, never reconstruct a choice from its applied default.
    """
    overrides = (state.get('plan') or {}).get('overrides') or {}
    generation = state.get('generation') or {}
    if aspect in ('landscape', 'original'):
        land = overrides.get('landscape_template', generation.get('landscape_template'))
        if land == 'classic':
            return 'classic'
        if _is_html(land) and template_registry.template_supports_aspect(land, 'landscape'):
            return land
        raw = overrides.get('html_template', generation.get('html_template'))
        if raw == 'classic':
            return 'classic'
        if _is_html(raw) and template_registry.template_supports_aspect(raw, 'landscape'):
            return raw
        return None
    value = overrides.get('html_template', generation.get('html_template'))
    if not _is_style(value):
        return None
    if aspect == 'portrait' and value != 'classic' and not template_registry.template_supports_aspect(value, 'portrait'):
        return None
    return value


def restore_manual_draft_templates(state: dict) -> None:
    """Older standalone drafts inherit only a request bound to their own production."""
    plan = state.get('plan') or {}
    choice = (plan.get('overrides') or {}).get('html_template')
    if not plan.get('id') or not _is_style(choice):
        return
    owned = {draft_id for attempt in state.get('attempts') or []
             if isinstance(attempt, dict) and attempt.get('kind') == 'production' and attempt.get('plan_id') == plan['id']
             for draft_id in attempt.get('draft_ids', [])}
    for draft in state.get('drafts', []):
        if isinstance(draft, dict) and draft.get('id') in owned:
            draft.setdefault('html_template', choice)


def blocking_reason(features: dict | None, *, system: str | None = None, machine: str | None = None, runtime_ready: bool | None = None) -> str | None:
    """Why this render must stay on classic. None means the overlay may be captured."""
    if not flag_enabled(_resolved(features), 'pkg_templates_v1'):
        return 'flag_off'
    if intel_mac_unverified(system, machine):
        return 'intel_mac_unverified'
    if runtime_ready is None:
        runtime_ready = runtime_is_ready()
    if not runtime_ready:
        return 'missing_runtime'
    return None


def runtime_is_ready() -> bool:
    try:
        from backend.services.packaging_runtime import is_installed
        return bool(is_installed())
    except Exception:
        return False
