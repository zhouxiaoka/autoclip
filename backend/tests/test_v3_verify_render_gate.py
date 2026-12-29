"""Deterministic regression tests for V3 Backend PR B (`verify-render` A1-A6 gate & catalog audit)."""
from __future__ import annotations

from pathlib import Path

from scripts.audit_catalog_v3 import audit_template_directory, classify_triage
from scripts.template_verify_render import (
    AssertionViolation,
    VerifyRenderReport,
    check_a6_code_purity,
    evaluate_dom_snapshot,
    golden_stress_scenarios,
    verify_template_render,
)


def _write_minimal_template(folder: Path, *, slug: str, js_body: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / 'template.yaml').write_text(
        f"""id: {slug}
version: 2
name: {{zh: "测试模板", en: "Test Template"}}
fit:
  formats: {{sit_down_interview: 0.9}}
  needs_face: true
canvas: {{aspects: [portrait], overlay_px: [1080, 1920], fps: 30}}
base:
  framing: full_face
  face_y: 0.38
  head_zone: [260, 860]
  zoom: {{mode: creep, creep: 0.04}}
  transitions: {{broll: cut, max: 1}}
  grade: "eq=contrast=1.0"
overlay:
  entry: index.html
  slots:
    hook: {{top: 180, alt_top: 180}}
    subtitle: {{top: 1500, max_rows: 2}}
  safe_area: xiaohongshu
  limits: {{emphasis_gap_s: 3.0}}
fields:
  required: [title_lines, cues]
  optional: [kicker]
audio: {{bgm: none}}
cover: {{layout: {slug}_3x4, from_overlay: true}}
meta:
  desc: {{zh: "测试", en: "Test"}}
  tags: [test]
  category: general
  order: 100
  package_version: "1.0.0"
  preview_layout: blur
qa: {{}}
""",
        encoding='utf-8',
    )
    (folder / 'index.html').write_text(
        '<!doctype html><html><head><link rel="stylesheet" href="./style.css" /></head><body><script src="./template.js"></script></body></html>',
        encoding='utf-8',
    )
    (folder / 'style.css').write_text('body { margin: 0; }\n', encoding='utf-8')
    (folder / 'template.js').write_text(js_body, encoding='utf-8')
    return folder


def test_six_golden_stress_scenarios_cover_portrait_landscape_and_multilingual():
    scenarios = golden_stress_scenarios()
    assert len(scenarios) == 6
    aspects = {s.aspect for s in scenarios}
    assert aspects == {'portrait', 'landscape'}
    langs = {s.packaging.get('audience_language') for s in scenarios}
    assert {'en', 'zh', 'ru'} <= langs


def test_a6_blocks_legacy_102_bad_packages_with_client_splitters_and_sample_vocab(tmp_path: Path):
    """A6 must deterministically red-flag old 1.0.1/1.0.2 packages containing pairedPages or sample vocab."""
    bad = _write_minimal_template(
        tmp_path / 'bad_legacy_v102',
        slug='bad_legacy_v102',
        js_body=(
            'const awkward = /^(?:底层|integrated|what|how)$/;\n'
            'function pairedPages(cues) { return cues; }\n'
            'if (id === 13) { /* hack */ }\n'
        ),
    )
    violations = check_a6_code_purity(bad)
    codes = {v.code for v in violations}
    assert codes == {'A6'}
    assert len(violations) >= 3

    clean = _write_minimal_template(
        tmp_path / 'clean_v3_tpl',
        slug='clean_v3_tpl',
        js_body='window.setData = (f) => {}; window.renderFrame = (t) => "ok"; window.occupiedRects = () => [];\n',
    )
    assert check_a6_code_purity(clean) == []
    rep = verify_template_render(clean, static_only=True)
    assert rep.passed is True
    assert rep.triage == 'keep'


def test_a1_to_a5_dom_evaluator_catches_all_five_failure_modes():
    sc = golden_stress_scenarios()[0]  # portrait 1080x1920 bilingual

    # Clean layout passes A1-A5
    clean_v = evaluate_dom_snapshot(
        scenario=sc,
        primary_text='When you ship an agent, reliability wins.',
        secondary_text='当你交付智能体时，稳定性最重要。',
        rendered_lines=2,
        font_px=48.0,
        min_font_px=32.0,
        max_total_lines=3,
        element_boxes_px=[{'x': 60, 'y': 1100, 'w': 960, 'h': 140}],
        protected_boxes_norm=[{'kind': 'face', 'x': 0.2, 'y': 0.15, 'w': 0.3, 'h': 0.2}],
    )
    assert clean_v == []

    # Trigger A1 (missing secondary), A2 (4 lines + small font), A3 (fragment), A4 (face overlap), A5 (edge clip)
    bad_v = evaluate_dom_snapshot(
        scenario=sc,
        primary_text='Cursor 是',
        secondary_text='',
        rendered_lines=4,
        font_px=20.0,
        min_font_px=32.0,
        max_total_lines=3,
        element_boxes_px=[{'x': 4, 'y': 300, 'w': 400, 'h': 120}],
        protected_boxes_norm=[{'kind': 'face', 'x': 0.1, 'y': 0.15, 'w': 0.3, 'h': 0.2}],
    )
    codes = {v.code for v in bad_v}
    assert codes == {'A1', 'A2', 'A3', 'A4', 'A5'}


def test_audit_catalog_v3_triages_featured_vs_longtail(tmp_path: Path):
    _write_minimal_template(
        tmp_path / 'flagship_clean',
        slug='flagship_clean',
        js_body='window.setData = () => {}; window.renderFrame = () => "ok"; window.occupiedRects = () => [];\n',
    )
    _write_minimal_template(
        tmp_path / 'flagship_bad',
        slug='flagship_bad',
        js_body='window.setData = () => {}; window.renderFrame = () => "ok"; window.occupiedRects = () => []; function pairedPages(c) { return c; }\n',
    )
    _write_minimal_template(
        tmp_path / 'longtail_bad',
        slug='longtail_bad',
        js_body='window.setData = () => {}; window.renderFrame = () => "ok"; window.occupiedRects = () => []; function pairedPages(c) { return c; }\n',
    )
    report = audit_template_directory(tmp_path, featured_ids={'flagship_clean', 'flagship_bad'}, static_only=True)
    by_id = {row['template_id']: row for row in report['templates']}
    assert by_id['flagship_clean']['triage'] == 'keep'
    assert by_id['flagship_bad']['triage'] == 'migrate_v3'
    assert by_id['longtail_bad']['triage'] == 'retire'
    assert report['summary'] == {'keep': 1, 'migrate_v3': 1, 'retire': 1, 'error': 0}

    # Explicit unit check for classify_triage
    rep_fail = VerifyRenderReport('x', '/x', False, [AssertionViolation('A4', 's1', 'overlap')])
    assert classify_triage(rep_fail, featured=True) == 'migrate_v3'
    assert classify_triage(rep_fail, featured=False) == 'retire'
