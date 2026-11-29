"""Regression tests for #726: editorial + instagram_reels Spanish/accented subtitles.

Reported in v1.6.3: "[template=editorial platform=instagram_reels] los subtitulos no coincide
o no muestra todo" (subtitles do not match audio timing or do not show everything).
"""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

from backend.services.studio import cjk_segment, overlay_fill, packaging
from backend.services.studio.models import Packaging

ROOT = Path(__file__).resolve().parents[2]
EDITORIAL = ROOT / 'backend' / 'assets' / 'templates' / 'editorial'


def test_accented_spanish_words_stay_whole_and_keep_asr_word_alignment():
    text = 'Los subtítulos no coinciden con la explicación completa del vídeo en español.'
    units = cjk_segment.break_units(text)
    stripped = [u.strip() for u in units]
    assert 'subtítulos' in stripped, units
    assert 'explicación' in stripped, units
    assert 'vídeo' in stripped, units
    assert 'español.' in stripped or 'español' in stripped, units

    words = [
        {'text': 'Los', 'start': 0.0, 'end': 0.25},
        {'text': 'subtítulos', 'start': 0.25, 'end': 0.85},
        {'text': 'no', 'start': 0.85, 'end': 1.05},
        {'text': 'coinciden', 'start': 1.05, 'end': 1.65},
        {'text': 'con', 'start': 1.65, 'end': 1.85},
        {'text': 'la', 'start': 1.85, 'end': 2.00},
        {'text': 'explicación', 'start': 2.00, 'end': 2.80},
        {'text': 'completa', 'start': 2.80, 'end': 3.30},
        {'text': 'del', 'start': 3.30, 'end': 3.50},
        {'text': 'vídeo', 'start': 3.50, 'end': 3.80},
        {'text': 'en', 'start': 3.80, 'end': 3.95},
        {'text': 'español.', 'start': 3.95, 'end': 4.20},
    ]
    pieces = overlay_fill._phrases(text, 8.0, '')
    for word in ('subtítulos', 'explicación', 'vídeo', 'español'):
        assert any(word in piece for piece in pieces), f'{word!r} was split across {pieces}'

    # ASR word timing must align cleanly instead of returning None and drifting.
    aligned = overlay_fill._align_phrase_times(pieces, words, 0.0, 4.20)
    assert aligned is not None, f'ASR alignment failed for pieces={pieces}'
    assert len(aligned) == len(pieces)
    # The phrase containing 'explicación' must stay aligned with its actual 2.00-2.80s window.
    exp_row = next(row for row in aligned if 'explicación' in row[0])
    assert 1.80 <= exp_row[1] <= 2.10 and 2.75 <= exp_row[2] <= 3.35, exp_row


def test_spanish_inverted_question_and_join_phrases_keep_spaces():
    assert overlay_fill._join_phrases('habló', 'claro') == 'habló claro'
    assert overlay_fill._join_phrases('está', 'aquí') == 'está aquí'
    assert overlay_fill._join_phrases('¿qué', 'pasa') == '¿qué pasa'
    assert overlay_fill._join_phrases('¡hola!', '¿cómo') == '¡hola! ¿cómo'
    # CJK boundaries keep zero-space joining.
    assert overlay_fill._join_phrases('中国', 'AI') == '中国AI'
    assert overlay_fill._join_phrases('80', '小时') == '80小时'

    # Case & inverted punctuation differences do not break ASR alignment.
    pieces = overlay_fill._phrases('¿Cómo podemos solucionar esto?', 8.0, '')
    assert any(p.startswith('¿Cómo') for p in pieces), pieces
    words = [
        {'text': 'como', 'start': 0.0, 'end': 0.4},
        {'text': 'podemos', 'start': 0.4, 'end': 0.9},
        {'text': 'solucionar', 'start': 0.9, 'end': 1.5},
        {'text': 'esto', 'start': 1.5, 'end': 1.9},
    ]
    # Note: '¿Cómo' vs 'Cómo' (accented exact match with missing ¿ and case diff).
    words_accented = [{**w, 'text': 'Cómo' if i == 0 else w['text']} for i, w in enumerate(words)]
    aligned = overlay_fill._align_phrase_times(pieces, words_accented, 0.0, 1.9)
    assert aligned is not None, pieces


def test_key_phrase_never_slices_accented_spanish_word():
    phrase = packaging.key_phrase('Esto está buenísimo hoy')
    assert phrase == 'buenísimo', f'Expected whole accented word, got {phrase!r}'


def test_editorial_template_wraps_captions_without_truncating_or_gluing_latin_phrases():
    css = (EDITORIAL / 'style.css').read_text(encoding='utf-8')
    zh_block = re.search(r'#zh\s*\{([^}]*)\}', css)
    en_block = re.search(r'#en\s*\{([^}]*)\}', css)
    assert zh_block and en_block
    assert 'white-space: nowrap' not in zh_block.group(1)
    assert 'white-space: nowrap' not in en_block.group(1)
    assert 'white-space: normal' in zh_block.group(1)
    assert 'white-space: normal' in en_block.group(1)

    script = (EDITORIAL / 'template.js').read_text(encoding='utf-8')
    # Verify in Node that zhHtml inserts a space between two Latin phrases and fit() never
    # removes child spans or appends an ellipsis to #zh / #en even when scrollWidth > 960.
    probe = r"""
const fs = require('fs');
const vm = require('vm');
const script = fs.readFileSync(process.argv[1], 'utf8');

function makeNode(id) {
  const node = {
    id,
    style: {},
    children: [],
    textContent: '',
    _html: '',
    get innerHTML() { return this._html; },
    set innerHTML(v) {
      this._html = String(v);
      const matches = [...this._html.matchAll(/<span[^>]*>([^<]*)<\/span>/g)];
      this.children = matches.map((m) => ({
        textContent: m[1],
        style: {},
        get scrollWidth() { return this.textContent.length * 40; },
      }));
      this.textContent = this._html.replace(/<[^>]+>/g, '');
    },
    get scrollWidth() {
      // Simulate a very wide line that exceeds 960px even at 40px font size.
      return this.textContent.length * 45;
    },
    removeChild(child) {
      const idx = this.children.indexOf(child);
      if (idx >= 0) this.children.splice(idx, 1);
      this._removed = (this._removed || 0) + 1;
    },
  };
  return node;
}

const nodes = {};
for (const id of ['h-l', 'kick', 'trk', 'f-l', 'zh', 'en', 'gloss', 'num']) nodes[id] = makeNode(id);

const ctx = {
  window: {},
  document: {
    getElementById: (id) => nodes[id],
    fonts: { check: () => true },
  },
  getComputedStyle: () => ({ webkitTextStrokeWidth: '0px' }),
};
ctx.window = ctx;
vm.runInNewContext(script, ctx);

ctx.window.setData({
  fps: 30,
  moments: [{
    t0: 0,
    t1: 3,
    zh: [
      { s: 'Los subtítulos', t0: 0, t1: 1.5, key: false, acc: false },
      { s: 'deben mostrarse completos', t0: 1.5, t1: 3.0, key: false, acc: false },
    ],
    en: [
      { w: 'Subtitles', t0: 0, t1: 0.6, key: false },
      { w: 'must', t0: 0.6, t1: 1.0, key: false },
      { w: 'always', t0: 1.0, t1: 1.5, key: false },
      { w: 'appear', t0: 1.5, t1: 2.0, key: false },
      { w: 'completely', t0: 2.0, t1: 3.0, key: false },
    ],
  }],
});
ctx.window.renderFrame(1.6);
console.log(JSON.stringify({
  zhText: nodes.zh.textContent,
  zhRemoved: nodes.zh._removed || 0,
  enText: nodes.en.textContent,
  enRemoved: nodes.en._removed || 0,
  zhFont: nodes.zh.style.fontSize,
}));
"""
    done = subprocess.run(
        ['node', '-e', probe, str(EDITORIAL / 'template.js')],
        capture_output=True, text=True, check=True,
    )
    out = json.loads(done.stdout)
    assert out['zhText'] == 'Los subtítulos deben mostrarse completos', out
    assert out['zhRemoved'] == 0, out
    assert '…' not in out['zhText'], out
    assert out['enRemoved'] == 0, out
    assert '…' not in out['enText'], out
    assert out['zhFont'] == '40px', out


def test_editorial_instagram_reels_spanish_fill_preserves_every_word():
    text = 'Los subtítulos no coinciden con la explicación completa del vídeo en español.'
    pkg = Packaging(
        version=2,
        template='editorial',
        audience_language='en',
        source_language='en',
        title_lines=['Subtítulos en español'],
        cues=[{'start': 0.0, 'end': 4.2, 'text': text, 'original': ''}],
    )
    fill = overlay_fill.build_fill(pkg, duration=4.2, fps=30, safe_area='instagram_reels', template='editorial')
    reconstructed = ' '.join(p['s'] for m in fill['moments'] for p in m['zh'])
    assert reconstructed == text.rstrip('.'), reconstructed
