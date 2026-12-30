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


def test_audit_catalog_v3_reports_missing_featured_and_non_retiring_errors(tmp_path: Path):
    """Missing featured templates and load errors must be reported as error/migrate_v3, never retired or dropped."""
    _write_minimal_template(
        tmp_path / 'flagship_ok',
        slug='flagship_ok',
        js_body='window.setData = () => {}; window.renderFrame = () => "ok"; window.occupiedRects = () => [];\n',
    )
    # Folder exists but lacks template.yaml
    (tmp_path / 'flagship_no_yaml').mkdir()
    # Non-featured folder with malformed template.yaml -> raises during load_folder
    bad_yaml_dir = tmp_path / 'longtail_broken_yaml'
    bad_yaml_dir.mkdir()
    (bad_yaml_dir / 'template.yaml').write_text('id: [unclosed\n', encoding='utf-8')

    report = audit_template_directory(
        tmp_path,
        featured_ids={'flagship_ok', 'flagship_missing', 'flagship_no_yaml'},
        static_only=True,
    )
    by_id = {row['template_id']: row for row in report['templates']}
    assert report['total'] == 4
    assert by_id['flagship_ok']['triage'] == 'keep'
    assert by_id['flagship_missing']['triage'] == 'migrate_v3'
    assert by_id['flagship_missing']['featured'] is True
    assert by_id['flagship_no_yaml']['triage'] == 'migrate_v3'
    assert by_id['longtail_broken_yaml']['triage'] == 'migrate_v3'
    assert report['summary'] == {'keep': 1, 'migrate_v3': 0, 'retire': 0, 'error': 3}


def test_a6_scans_inline_html_scripts_and_spoofed_sdk_files(tmp_path: Path):
    """A6 must catch inline <script> splitters and spoofed local SDK files while allowing canonical SDK copies."""
    # 1. Inline <script> in index.html
    inline_dir = _write_minimal_template(
        tmp_path / 'inline_splitter',
        slug='inline_splitter',
        js_body='window.setData = () => {};\n',
    )
    (inline_dir / 'index.html').write_text(
        '<!doctype html><html><body><script>function pairedPages(cues) { return cues; }</script></body></html>',
        encoding='utf-8',
    )
    inline_v = check_a6_code_purity(inline_dir)
    assert any(v.code == 'A6' and 'index.html#script1' in v.message for v in inline_v)

    # 2. Spoofed local ac-template-sdk.js
    spoof_dir = _write_minimal_template(
        tmp_path / 'spoof_sdk',
        slug='spoof_sdk',
        js_body='window.setData = () => {};\n',
    )
    (spoof_dir / 'ac-template-sdk.js').write_text(
        'function pairedPages(cues) { return cues; }\n',
        encoding='utf-8',
    )
    spoof_v = check_a6_code_purity(spoof_dir)
    assert any(v.code == 'A6' and 'ac-template-sdk.js' in v.message for v in spoof_v)

    # 3. Verified canonical SDK copy from backend/assets/templates/_shared/ac-template-sdk.js
    canonical_sdk = Path(__file__).resolve().parents[2] / 'backend' / 'assets' / 'templates' / '_shared' / 'ac-template-sdk.js'
    if canonical_sdk.is_file():
        canon_dir = _write_minimal_template(
            tmp_path / 'canonical_sdk',
            slug='canonical_sdk',
            js_body='window.setData = () => {};\n',
        )
        (canon_dir / 'ac-template-sdk.js').write_bytes(canonical_sdk.read_bytes())
        assert check_a6_code_purity(canon_dir) == []


def test_verify_template_render_rejects_empty_fill_and_runs_render_assertions(tmp_path: Path, monkeypatch):
    """verify_template_render must reject empty fill outputs and execute DOM assertions when static_only=False."""
    tpl = _write_minimal_template(
        tmp_path / 'render_gate_tpl',
        slug='render_gate_tpl',
        js_body='window.setData = () => {}; window.renderFrame = () => "ok"; window.occupiedRects = () => [];\n',
    )

    # 1. static_only=False with failing DOM snapshot -> catches A1, A4, A5
    def _bad_provider(_folder, _spec, _sc, _fill):
        return [{
            'primary_text': 'When you ship an agent, reliability wins.',
            'secondary_text': '',
            'rendered_lines': 2,
            'font_px': 44.0,
            'element_boxes_px': [{'x': 5, 'y': 320, 'w': 500, 'h': 120}],
        }]

    rep_bad = verify_template_render(tpl, static_only=False, snapshot_provider=_bad_provider)
    assert rep_bad.passed is False
    bad_codes = {v.code for v in rep_bad.violations}
    assert {'A1', 'A4', 'A5'} <= bad_codes

    # 2. static_only=False with empty snapshots (stub template) -> fails A1
    rep_empty = verify_template_render(tpl, static_only=False, snapshot_provider=lambda *_: [])
    assert rep_empty.passed is False
    assert any(v.code == 'A1' for v in rep_empty.violations)

    # 3. static_only=False when renderer fails -> fails RENDER (incomplete verification)
    def _boom_provider(*_args):
        raise RuntimeError('chromium unavailable')

    rep_err = verify_template_render(tpl, static_only=False, snapshot_provider=_boom_provider)
    assert rep_err.passed is False
    assert any(v.code == 'RENDER' for v in rep_err.violations)

    # 4. static_only=False with clean non-overlapping snapshots matching every timed piece -> passes
    from scripts.template_verify_render import _extract_sample_times, _text_matches_expected

    seen_payloads: list[dict] = []

    def _good_provider(_folder, _spec, sc, fill):
        seen_payloads.append(fill)
        samples = _extract_sample_times(fill, sc)
        return [
            {
                't': t_sec,
                'expected_primary': exp_p,
                'expected_secondary': exp_s,
                'primary_text': exp_p or 'When you ship an agent, reliability wins.',
                'secondary_text': (exp_s or '当你交付智能体时，稳定性最重要。') if sc.bilingual else '',
                'rendered_lines': 2,
                'font_px': 48.0,
                'element_boxes_px': [{'x': 80, 'y': 1150, 'w': 900, 'h': 120}],
            }
            for t_sec, exp_p, exp_s in samples
        ]

    rep_ok = verify_template_render(tpl, static_only=False, snapshot_provider=_good_provider)
    assert rep_ok.passed is True
    assert rep_ok.triage == 'keep'
    assert seen_payloads
    for payload in seen_payloads:
        assert isinstance(payload['canvas'], dict)
        assert payload['canvas'] == {'width': 1080, 'height': 1920}
        assert payload['aspect'] == 'portrait'

    # 5. Mismatched branding/title text (not scenario subtitle) -> fails A1
    assert _text_matches_expected(
        'ACME STUDIO PRESENTS',
        'When you ship an agent to real users, reliability beats cleverness.',
    ) is False

    def _branding_only_provider(_folder, _spec, sc, fill):
        samples = _extract_sample_times(fill, sc)
        return [
            {
                't': t_sec,
                'expected_primary': exp_p,
                'expected_secondary': exp_s,
                'primary_text': 'ACME STUDIO PRESENTS',
                'secondary_text': 'OFFICIAL CHANNEL' if sc.bilingual else '',
                'rendered_lines': 2,
                'font_px': 48.0,
                'element_boxes_px': [{'x': 80, 'y': 1150, 'w': 900, 'h': 120}],
            }
            for t_sec, exp_p, exp_s in samples
        ]

    rep_brand = verify_template_render(tpl, static_only=False, snapshot_provider=_branding_only_provider)
    assert rep_brand.passed is False
    assert any(v.code == 'A1' and 'does not match expected scenario text' in v.message for v in rep_brand.violations)

    # 5b. Copying primary text into secondary track -> fails A1 secondary translation check
    def _copied_primary_into_secondary_provider(_folder, _spec, sc, fill):
        samples = _extract_sample_times(fill, sc)
        return [
            {
                't': t_sec,
                'expected_primary': exp_p,
                'expected_secondary': exp_s,
                'primary_text': exp_p,
                'secondary_text': exp_p if sc.bilingual else '',
                'rendered_lines': 2,
                'font_px': 48.0,
                'element_boxes_px': [{'x': 80, 'y': 1150, 'w': 900, 'h': 120}],
            }
            for t_sec, exp_p, exp_s in samples
        ]

    rep_dup = verify_template_render(tpl, static_only=False, snapshot_provider=_copied_primary_into_secondary_provider)
    assert rep_dup.passed is False
    assert any(v.code == 'A1' and 'does not match expected translation' in v.message for v in rep_dup.violations)

    # 6. Defect on a later timed piece (excluding cue midpoint) -> still caught by multi-piece sampling
    def _late_piece_defect_provider(_folder, _spec, sc, fill):
        samples = _extract_sample_times(fill, sc)
        snaps = []
        for idx, (t_sec, exp_p, exp_s) in enumerate(samples):
            snaps.append({
                't': t_sec,
                'expected_primary': exp_p,
                'expected_secondary': exp_s,
                'primary_text': exp_p or 'When you ship an agent, reliability wins.',
                'secondary_text': '' if (idx == len(samples) - 1 and sc.bilingual) else ((exp_s or '译文示例。') if sc.bilingual else ''),
                'rendered_lines': 2,
                'font_px': 48.0,
                'element_boxes_px': [{'x': 80, 'y': 1150, 'w': 900, 'h': 120}],
            })
        return snaps

    rep_late = verify_template_render(tpl, static_only=False, snapshot_provider=_late_piece_defect_provider)
    assert rep_late.passed is False
    assert any(v.code == 'A1' for v in rep_late.violations)

    # 7. Missing fill inputs (neither screens nor moments) -> fails A1 even in static_only=True
    from backend.services.studio import overlay_fill

    monkeypatch.setattr(overlay_fill, 'build_fill', lambda *a, **kw: {})
    rep_no_fill = verify_template_render(tpl, static_only=True)
    assert rep_no_fill.passed is False
    assert any(v.code == 'A1' for v in rep_no_fill.violations)


def test_playwright_renderer_uses_install_sync_sandbox_and_template_layout():
    """Playwright verifier must install the Chromium network sandbox and pass real template id to build_fill."""
    src = (Path(__file__).resolve().parents[2] / 'scripts' / 'template_verify_render.py').read_text(encoding='utf-8')
    assert 'install_sync_sandbox' in src
    assert 'ASSET_ROOT' in src
    assert '_temporary_registered_template' in src


def test_extract_sample_times_honors_en_screens_first_word_rule():
    """When a moment carries `en_screens`, expected secondary text must match the displayed screen line."""
    from scripts.template_verify_render import _extract_sample_times

    sc = golden_stress_scenarios()[1]  # s2_zh_en_long_bilingual
    fill = {
        'moments': [
            {
                't0': 0.0,
                't1': 6.0,
                'zh': [
                    {'s': '第一句中文', 't0': 0.0, 't1': 3.0},
                    {'s': '第二句中文', 't0': 3.0, 't1': 6.0},
                ],
                'en': [
                    {'w': 'First', 't0': 0.0, 't1': 1.2},
                    {'w': 'line', 't0': 1.2, 't1': 2.4},
                    {'w': 'continues', 't0': 2.4, 't1': 3.6},
                    {'w': 'second', 't0': 3.6, 't1': 4.8},
                    {'w': 'screen', 't0': 4.8, 't1': 6.0},
                ],
                'en_screens': [[0, 2], [2, 5]],
            }
        ]
    }
    samples = _extract_sample_times(fill, sc)
    assert len(samples) == 2
    # At t=1.5 (first piece midpoint): first word of screen[1] is at t0=2.4 > 1.53 -> screen[0] ("First line")
    assert samples[0] == (1.5, '第一句中文', 'First line')
    # At t=4.5 (second piece midpoint): first word of screen[1] is at t0=2.4 <= 4.53 -> screen[1] ("continues second screen")
    assert samples[1] == (4.5, '第二句中文', 'continues second screen')


def test_v3_render_runs_every_canvas_and_supplies_scene_geometry(tmp_path: Path):
    template = _write_minimal_template(
        tmp_path / 'responsive',
        slug='responsive',
        js_body='window.setData=window.renderFrame=window.occupiedRects=()=>[];',
    )
    path = template / 'template.yaml'
    path.write_text(
        path.read_text(encoding='utf-8').replace('overlay:', 'overlay:\n  caption_layout: stacked_full', 1)
        + '\ncaption_layout: {sdk_version: 3, min_font_px: 34}\n',
        encoding='utf-8',
    )
    observed = {}

    def capture(folder, spec, scenario, fill):
        observed[scenario.id] = fill['scene_geometry']
        return []

    report = verify_template_render(template, snapshot_provider=capture)
    assert len(report.checked_scenarios) == len(observed) == 6
    for scenario in golden_stress_scenarios():
        geometry = observed[scenario.id]
        assert geometry['canvas'] == list(scenario.canvas)
        if scenario.id.startswith('s3_'):
            assert geometry['timeline'][0]['faces']
            assert geometry['timeline'][0]['protected_regions']
    assert not report.passed  # no DOM samples
