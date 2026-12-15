"""Contract tests for externalized Style Clone JS renderer assets."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from backend.services.studio.templates.cloner import (
    StyleBlueprint,
    synthesize_template_dir,
)
from backend.services.studio.templates.cloner_parts import (
    caption_renderer,
    layer_renderer,
)

ROOT = Path(__file__).resolve().parents[2]
ASSETS_DIR = ROOT / 'backend' / 'services' / 'studio' / 'templates' / 'cloner_parts' / 'assets'
JS_ASSETS = (
    ASSETS_DIR / 'layer_renderer.js',
    ASSETS_DIR / 'caption_renderer.js',
)


def test_style_clone_js_assets_exist_and_are_packaged():
    for asset in JS_ASSETS:
        assert asset.is_file(), f'Missing Style Clone JS asset: {asset}'
        text = asset.read_text(encoding='utf-8')
        assert text.strip(), f'Empty Style Clone JS asset: {asset}'

    assert layer_renderer.ASSET_PATH == JS_ASSETS[0]
    assert caption_renderer.ASSET_PATH == JS_ASSETS[1]
    assert 'function renderStyleLayers(ctx)' in layer_renderer.LAYER_JS
    assert 'function renderStyleCaption(ctx)' in caption_renderer.CAPTION_JS

    pyproject = (ROOT / 'pyproject.toml').read_text(encoding='utf-8')
    assert 'services/studio/templates/cloner_parts/assets/*.js' in pyproject


@pytest.mark.skipif(shutil.which('node') is None, reason='node binary required for JS syntax check')
def test_style_clone_js_assets_pass_node_syntax_check():
    node = shutil.which('node')
    assert node is not None
    for asset in JS_ASSETS:
        proc = subprocess.run([node, '--check', str(asset)], capture_output=True, text=True, check=False)
        assert proc.returncode == 0, f'node --check failed for {asset.name}: {proc.stderr}'


@pytest.mark.skipif(shutil.which('node') is None, reason='node binary required for synthesized template check')
def test_synthesized_template_js_passes_node_check_and_renders_svg(tmp_path):
    node = shutil.which('node')
    assert node is not None
    bp = StyleBlueprint(name_en='Neon Check', name_zh='霓虹测试', header_style='pill_hook')
    dest = synthesize_template_dir('neon_check', bp, tmp_path / 'neon_check')
    template_js = dest / 'template.js'
    assert template_js.is_file()

    check = subprocess.run([node, '--check', str(template_js)], capture_output=True, text=True, check=False)
    assert check.returncode == 0, f'synthesized template.js failed node --check: {check.stderr}'

    probe = """
const fs = require('fs');
const vm = require('vm');
const dir = process.argv[1];
const stage = { innerHTML: '' };
const ctx = {
  window: {},
  document: {
    getElementById: () => stage,
    createElement: () => ({ getContext: () => ({ font: '', measureText: (s) => ({ width: String(s).length * 24 }) }) }),
  },
  Math, Number, String, Array, Object, Boolean, RegExp, parseInt, isNaN,
};
ctx.window = ctx;
for (const name of ['ac-template-sdk.js', 'template.js']) {
  vm.runInNewContext(fs.readFileSync(dir + '/' + name, 'utf8'), ctx, { filename: name });
}
ctx.setData({
  audience_language: 'zh',
  aspect: 'portrait',
  canvas: { width: 1080, height: 1920 },
  title_lines: ['开场标题'],
  moments: [{ t0: 0, t1: 2.0, zh: [{ s: '这是一句测试字幕' }] }],
});
const svg = ctx.renderFrame(0.5);
if (!svg || !svg.startsWith('<svg') || !svg.includes('测试字幕')) {
  console.error('Unexpected SVG output:', svg);
  process.exit(1);
}
"""
    run = subprocess.run([node, '-e', probe, str(dest)], capture_output=True, text=True, check=False)
    assert run.returncode == 0, f'synthesized template.js runtime smoke failed: {run.stderr}'
