"""Tests for Axe 3C: Certified Setup PostHog SQL stratification & nightly provider probe."""
from __future__ import annotations

import json
from pathlib import Path

from backend.services import provider_validation as pv
from backend.tests.success_rate_sql import run_sql, statements
from scripts import certified_provider_probe as probe

ROOT = Path(__file__).resolve().parents[2]


def test_certified_setup_sql_stratifies_certified_experimental_and_other_cloud():
    sql_text = (ROOT / 'docs' / 'analytics' / 'certified_setup_success_rate.sql').read_text(encoding='utf-8')
    stmts = statements(sql_text)
    assert len(stmts) == 2

    sample_events = [
        # Certified: deepseek ok, apimart product fail -> certified (incl apimart) = 1/2 (0.5),
        # certified_excl_apimart (deepseek/dashscope/seed) = 1/1 (1.0)
        ('u1', 'studio_generation_finished', 'p1', '2026-10-10 01:00:00', {
            'attempt_id': 'a1', 'flow_id': 'f1', 'attempt_sequence': 1, 'outcome': 'completed',
            'provider': 'deepseek', 'analytics_environment': 'production', 'runtime': 'desktop', 'app_version': '1.7.0',
        }),
        ('u2', 'studio_generation_finished', 'p2', '2026-10-10 02:00:00', {
            'attempt_id': 'a2', 'flow_id': 'f2', 'attempt_sequence': 1, 'outcome': 'failed',
            'error_code': 'provider_error', 'provider': 'apimart',
            'analytics_environment': 'production', 'runtime': 'desktop', 'app_version': '1.7.0',
        }),
        # Certified user auth error -> excluded from qual_all & qual_prod
        ('u3', 'studio_generation_finished', 'p3', '2026-10-10 02:30:00', {
            'attempt_id': 'a3', 'flow_id': 'f3', 'attempt_sequence': 1, 'outcome': 'failed',
            'error_code': 'invalid_key', 'provider': 'dashscope',
            'analytics_environment': 'production', 'runtime': 'desktop', 'app_version': '1.7.0',
        }),
        # Experimental local (ollama): 1 ok, 1 product fail (50%)
        ('u4', 'studio_generation_finished', 'p4', '2026-10-10 03:00:00', {
            'attempt_id': 'a4', 'flow_id': 'f4', 'attempt_sequence': 1, 'outcome': 'completed',
            'provider': 'ollama', 'analytics_environment': 'production', 'runtime': 'desktop', 'app_version': '1.7.0',
        }),
        ('u5', 'studio_generation_finished', 'p5', '2026-10-10 04:00:00', {
            'attempt_id': 'a5', 'flow_id': 'f5', 'attempt_sequence': 1, 'outcome': 'failed',
            'error_code': 'invalid_response', 'provider': 'ollama',
            'analytics_environment': 'production', 'runtime': 'desktop', 'app_version': '1.7.0',
        }),
        # Other cloud (cometapi): 0/1 (0%)
        ('u6', 'studio_generation_finished', 'p6', '2026-10-10 05:00:00', {
            'attempt_id': 'a6', 'flow_id': 'f6', 'attempt_sequence': 1, 'outcome': 'failed',
            'error_code': 'provider_error', 'provider': 'cometapi',
            'analytics_environment': 'production', 'runtime': 'desktop', 'app_version': '1.7.0',
        }),
    ]

    tier_rows = {row['setup_tier']: row for row in run_sql(stmts[0], sample_events)}
    # With apimart (certified)
    assert tier_rows['certified']['ok'] == 1
    assert tier_rows['certified']['q_prod'] == 2
    assert tier_rows['certified']['product_attempt_rate'] == 0.5
    assert tier_rows['certified']['product_flow_rate'] == 0.5
    assert tier_rows['certified']['device_success_rate'] == 0.5

    # Without apimart (certified_excl_apimart)
    assert tier_rows['certified_excl_apimart']['ok'] == 1
    assert tier_rows['certified_excl_apimart']['q_prod'] == 1
    assert tier_rows['certified_excl_apimart']['product_attempt_rate'] == 1.0
    assert tier_rows['certified_excl_apimart']['product_flow_rate'] == 1.0
    assert tier_rows['certified_excl_apimart']['device_success_rate'] == 1.0

    assert tier_rows['experimental_local']['ok'] == 1
    assert tier_rows['experimental_local']['q_prod'] == 2
    assert tier_rows['experimental_local']['product_attempt_rate'] == 0.5

    assert tier_rows['other_cloud']['ok'] == 0
    assert tier_rows['other_cloud']['q_prod'] == 1
    assert tier_rows['other_cloud']['product_attempt_rate'] == 0.0

    version_rows = run_sql(stmts[1], sample_events)
    certified_v = [r for r in version_rows if r['app_version'] == '1.7.0' and r['setup_tier'] == 'certified']
    certified_no_apimart_v = [r for r in version_rows if r['app_version'] == '1.7.0' and r['setup_tier'] == 'certified_excl_apimart']
    assert len(certified_v) == 1 and certified_v[0]['product_attempt_rate'] == 0.5
    assert len(certified_no_apimart_v) == 1 and certified_no_apimart_v[0]['product_attempt_rate'] == 1.0


def test_nightly_probe_skips_unconfigured_and_fails_closed_on_configured_error(tmp_path):
    def fake_validator(conn, model):
        if conn.provider == 'deepseek':
            return pv.ValidationResult(ok=True, result='ok')
        return pv.ValidationResult(ok=False, result='failed', error_type='unknown', http_status=200)

    env = {'DEEPSEEK_API_KEY': 'sk-test-1', 'APIMART_API_KEY': 'sk-test-2'}
    code, outcomes = probe.run_probe(env=env, out_dir=tmp_path, validator=fake_validator)
    assert code == 1
    by_id = {o.provider_id: o for o in outcomes}
    assert by_id['deepseek'].status == 'passed'
    assert by_id['apimart'].status == 'failed'
    assert by_id['apimart'].error_type == 'unknown'
    assert by_id['dashscope'].status == 'skipped_no_key'

    saved = json.loads((tmp_path / 'report.json').read_text(encoding='utf-8'))
    assert saved['passed'] == 1 and saved['failed'] == 1
    assert 'sk-test-1' not in (tmp_path / 'report.json').read_text(encoding='utf-8')
    assert 'sk-test-2' not in (tmp_path / 'report.md').read_text(encoding='utf-8')
