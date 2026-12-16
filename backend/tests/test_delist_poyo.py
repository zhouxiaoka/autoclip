"""Regression tests for delisting PoYo AI while preserving legacy config compatibility & historical telemetry."""
from __future__ import annotations

import json
from pathlib import Path

from backend.core import sponsor_promo
from backend.core.event_catalog import load_catalog
from backend.core.provider_presets import get_provider
from backend.services.local_runner import PROVIDER_CHOICES

ROOT = Path(__file__).resolve().parents[2]


def test_poyo_delisted_from_promo_cli_and_referrals():
    assert 'poyo' not in sponsor_promo.builtin_sponsor_hosts()
    assert 'poyo' not in PROVIDER_CHOICES

    raw = json.loads((ROOT / 'backend' / 'presets' / 'provider_presets.json').read_text(encoding='utf-8'))
    poyo_row = raw['providers']['poyo']
    assert not poyo_row.get('referral')
    assert not poyo_row.get('sponsor')


def test_poyo_kept_in_telemetry_enum_and_legacy_preset_resolution():
    catalog = load_catalog()
    assert 'poyo' in catalog['enums']['provider']

    # Legacy users with saved `poyo` / `poyo_api_key` continue to resolve preset metadata without crashing.
    preset = get_provider('poyo')
    assert preset is not None
    assert preset.id == 'poyo'
    assert preset.api_key_setting == 'poyo_api_key'
