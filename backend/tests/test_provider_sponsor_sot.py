"""Cross-stack contract tests for Provider & Sponsor Single Source of Truth and dynamic topup_url."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from backend.core import sponsor_promo
from backend.core.provider_presets import delisted_provider_ids, get_sponsor_policy

ROOT = Path(__file__).resolve().parents[2]
PRESETS_PATH = ROOT / 'backend' / 'presets' / 'provider_presets.json'


def test_sponsor_policy_single_source_of_truth():
    raw = json.loads(PRESETS_PATH.read_text(encoding='utf-8'))
    policy = get_sponsor_policy()
    raw_policy = raw['sponsor_policy']

    assert list(policy.bundled_active) == raw_policy['bundled_active']
    assert policy.bundled_default == raw_policy['bundled_default']
    assert policy.trusted_register_hosts == raw_policy['trusted_register_hosts']
    assert list(policy.notice_provider_ids) == raw_policy['notice_provider_ids']

    assert sponsor_promo.BUNDLED_CHOICES == (*policy.bundled_active, 'other')
    assert sponsor_promo.BUNDLED_DEFAULT == policy.bundled_default
    assert sponsor_promo.NOTICE_PROVIDER_IDS == frozenset(policy.notice_provider_ids)
    assert sponsor_promo._TRUSTED_REGISTER_HOSTS == policy.trusted_register_hosts

    expected_delisted = {pid for pid, row in raw['providers'].items() if isinstance(row, dict) and row.get('delisted') is True}
    assert delisted_provider_ids() == expected_delisted
    assert 'poyo' in expected_delisted
    assert not (delisted_provider_ids() & set(sponsor_promo.builtin_sponsor_hosts()))


def _dynamic_payload(*, topup_url: str | None = None, include_topup: bool = True) -> dict:
    now = datetime(2026, 12, 15, 0, 0, 0, tzinfo=timezone.utc)
    provider: dict = {
        'id': 'partnerx',
        'name': {'en': 'PartnerX', 'zh': 'PartnerX'},
        'base_url': 'https://api.partnerx.ai/v1',
        'register_url': 'https://partnerx.ai/register?ref=autoclip',
        'docs_url': 'https://docs.partnerx.ai/quickstart',
        'capabilities': ['language', 'vision'],
        'group': 'recommended',
    }
    if include_topup:
        provider['topup_url'] = topup_url
    return {
        'schema': sponsor_promo.SCHEMA_V3,
        'sequence': 10,
        'issued_at': (now - timedelta(hours=1)).strftime('%Y-%m-%dT%H:%M:%SZ'),
        'expires_at': (now + timedelta(days=7)).strftime('%Y-%m-%dT%H:%M:%SZ'),
        'min_app': '1.0.0',
        'providers': [provider],
        'sponsors': [
            {
                'id': 'partnerx',
                'order': 1,
                'status': 'healthy',
                'new_user_default': True,
            },
        ],
    }


def test_dynamic_provider_topup_url_accepted_and_preserved():
    now = datetime(2026, 12, 15, 0, 0, 0, tzinfo=timezone.utc)
    payload = _dynamic_payload(topup_url='https://partnerx.ai/billing/topup?ref=autoclip')
    decision = sponsor_promo.validate_payload(
        payload,
        app_version='1.7.6',
        now=now,
        hosts=sponsor_promo.builtin_sponsor_hosts(),
        min_sequence=1,
        cache_sequence=None,
        retired=set(),
    )
    assert decision.ok, f'Expected valid dynamic topup_url to pass, got reason={decision.reason}'
    assert decision.payload is not None
    providers = decision.payload.get('providers') or []
    assert len(providers) == 1
    assert providers[0]['topup_url'] == 'https://partnerx.ai/billing/topup?ref=autoclip'

    view = sponsor_promo.promotion_view(decision.payload, enabled=True, source='remote', now=now)
    view_providers = view.get('providers') or []
    assert len(view_providers) == 1
    assert view_providers[0]['topup_url'] == 'https://partnerx.ai/billing/topup?ref=autoclip'


def test_dynamic_provider_topup_url_rejects_unsafe_urls():
    now = datetime(2026, 12, 15, 0, 0, 0, tzinfo=timezone.utc)
    for bad_url in ('http://partnerx.ai/topup', 'https://localhost/topup', 'javascript:alert(1)', ''):
        payload = _dynamic_payload(topup_url=bad_url)
        decision = sponsor_promo.validate_payload(
            payload,
            app_version='1.7.6',
            now=now,
            hosts=sponsor_promo.builtin_sponsor_hosts(),
            min_sequence=1,
            cache_sequence=None,
            retired=set(),
        )
        assert not decision.ok, f'Expected unsafe topup_url {bad_url!r} to be rejected'
        assert decision.reason == 'providers'
