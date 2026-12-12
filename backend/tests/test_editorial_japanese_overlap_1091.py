"""Regression tests for #1091: editorial + douyin Japanese text overlap.

Reported in v1.7.3 (Windows x86_64):
"[template=editorial platform=douyin tags=text_overlap] japanese"
"""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

from backend.services.studio import overlay_fill
from backend.services.studio.models import Packaging

ROOT = Path(__file__).resolve().parents[2]
EDITORIAL = ROOT / 'backend' / 'assets' / 'templates' / 'editorial'


def test_editorial_douyin_japanese_source_distributes_secondary_across_moments():
    """Unspaced Japanese secondary text must be distributed across editorial screens,
    not dumped as one giant 50+ char token onto the first moment."""
    ja_long = '今日は日本語の編集テンプレートで字幕が重なる問題について、実際の画面を見ながら詳しく説明していきます。'
    zh_long = '今天我们来详细讲解一下日语在杂志风模板中出现字幕重叠的问题，一边看实际画面一边分析。'
    pkg = Packaging(
        version=2,
        template='editorial',
        source_language='ja',
        audience_language='zh',
        title_lines=['日本語テストタイトル'],
        cues=[{'start': 0.0, 'end': 6.0, 'text': zh_long, 'original': ja_long}],
    )
    fill = overlay_fill.build_fill(pkg, duration=6.0, fps=30, safe_area='douyin', template='editorial')
    moments = fill['moments']
    assert len(moments) >= 4

    # Secondary Japanese text must be spread across multiple screens rather than dumped into moments[0].
    non_empty_en = [m for m in moments if m['en']]
    assert len(non_empty_en) >= 3, f'Expected Japanese secondary text across multiple screens, got {len(non_empty_en)}'

    # No single screen should hold more than ~18 CJK chars of secondary text.
    max_screen_en_chars = max(sum(len(w['w']) for w in m['en']) for m in moments)
    assert max_screen_en_chars <= 20, f'Single screen secondary text too long ({max_screen_en_chars} chars): {moments[0]["en"]}'

    # Every character of the original Japanese cue is preserved across the screens.
    reconstructed = ''.join(w['w'] for m in moments for w in m['en'])
    assert reconstructed == ja_long, f'Reconstructed {reconstructed!r} != {ja_long!r}'


def test_japanese_kana_kinsoku_never_starts_line_with_small_kana_or_prolonged_mark():
    """Japanese 行頭禁則: small kana (っ/ゃ/ゅ/ょ) and prolonged sound mark (ー) must not start a wrapped piece."""
    text = '編集テンプレートでソフトウェアのアップデートを確認してください'
    pieces = overlay_fill._phrases(text, 8.0, '')
    forbidden_start = set('ぁぃぅぇぉっゃゅょゎァィゥェォッャュョヮヵヶーゝゞヽヾ々')
    for piece in pieces:
        assert piece and piece[0] not in forbidden_start, f'Piece starts with forbidden kana {piece[0]!r}: {pieces}'


def test_editorial_template_japanese_no_spaces_and_vertical_overlap_guard():
    """In editorial template.js on douyin:
    1) Japanese tokens in #en join without spaces, while English tokens still keep spaces.
    2) When #cap height exceeds the 252px budget above #prog (1826px) / #folio (1842px),
       renderFrame shrinks #zh/#en font sizes until #cap clears #prog/#folio.
    """
    css = (EDITORIAL / 'style.css').read_text(encoding='utf-8')
    en_block = re.search(r'#en\s*\{([^}]*)\}', css)
    assert en_block
    # #en must include a bundled CJK fallback font so Japanese glyphs don't rely on random OS fonts.
    assert 'Noto Serif SC' in en_block.group(1) or 'Noto Sans CJK SC' in en_block.group(1), en_block.group(1)

    acc_block = re.search(r'#zh\s+\.p\.acc\s*\{([^}]*)\}', css)
    assert acc_block
    assert 'line-height: 1;' not in acc_block.group(1), 'acc line-height: 1 causes vertical overlap on wrapped lines'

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
      this.textContent = this._html.replace(/<[^>]+>/g, '');
    },
    get scrollWidth() {
      const sz = parseFloat(this.style.fontSize) || (this.id === 'zh' ? 52 : 36);
      return Math.ceil(this.textContent.length * sz);
    },
  };
  return node;
}

const nodes = {};
for (const id of ['h-l', 'kick', 'trk', 'f-l', 'zh', 'en', 'gloss', 'num', 'cap']) nodes[id] = makeNode(id);

// Simulate realistic multi-line wrapping height for #cap on douyin (width = 880px).
Object.defineProperty(nodes.cap, 'offsetHeight', {
  get() {
    const limit = 880;
    const zhSz = parseFloat(nodes.zh.style.fontSize) || 52;
    const enSz = parseFloat(nodes.en.style.fontSize) || 36;
    const zhLines = Math.max(1, Math.ceil((nodes.zh.textContent.length * zhSz) / limit));
    const enLines = nodes.en.textContent ? Math.max(1, Math.ceil((nodes.en.textContent.length * enSz) / limit)) : 0;
    const enMargin = nodes.en.style.marginTop ? parseFloat(nodes.en.style.marginTop) : 14;
    return Math.ceil(zhLines * zhSz * 1.32 + (enLines ? enMargin + enLines * enSz * 1.25 : 0));
  },
});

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

// Case 1: Japanese secondary tokens + dense multi-line caption on douyin.
ctx.window.setData({
  fps: 30,
  safe_area: 'douyin',
  moments: [{
    t0: 0,
    t1: 3,
    zh: [
      { s: '日本語の編集テンプレートで字幕が重なる問題について詳しく説明します', t0: 0, t1: 3, key: false, acc: false },
    ],
    en: [
      { w: '今日は', t0: 0, t1: 0.6, key: false },
      { w: '日本語の', t0: 0.6, t1: 1.2, key: false },
      { w: '編集テンプレートで', t0: 1.2, t1: 2.0, key: false },
      { w: '字幕が重なる問題について詳しく説明します', t0: 2.0, t1: 3.0, key: false },
    ],
  }],
});
ctx.window.renderFrame(1.5);
const jaOut = {
  enText: nodes.en.textContent,
  capHeight: nodes.cap.offsetHeight,
  zhFont: parseFloat(nodes.zh.style.fontSize) || 52,
  enFont: parseFloat(nodes.en.style.fontSize) || 36,
};

// Case 2: English secondary tokens must still preserve spaces between words.
ctx.window.setData({
  fps: 30,
  safe_area: 'douyin',
  moments: [{
    t0: 0,
    t1: 2,
    zh: [{ s: '今天我们来聊', t0: 0, t1: 2, key: false, acc: false }],
    en: [
      { w: 'Today', t0: 0, t1: 0.7, key: false },
      { w: 'we', t0: 0.7, t1: 1.3, key: false },
      { w: 'talk', t0: 1.3, t1: 2.0, key: false },
    ],
  }],
});
ctx.window.renderFrame(1.0);
const enOut = {
  enText: nodes.en.textContent,
};

console.log(JSON.stringify({ jaOut, enOut }));
"""
    done = subprocess.run(
        ['node', '-e', probe, str(EDITORIAL / 'template.js')],
        capture_output=True, text=True, check=True,
    )
    out = json.loads(done.stdout)
    assert out['jaOut']['enText'] == '今日は日本語の編集テンプレートで字幕が重なる問題について詳しく説明します', out['jaOut']
    assert out['jaOut']['capHeight'] <= 252, f"#cap height {out['jaOut']['capHeight']}px overlaps #prog (1826px) / #folio (1842px): {out['jaOut']}"
    assert out['enOut']['enText'] == 'Today we talk', out['enOut']
