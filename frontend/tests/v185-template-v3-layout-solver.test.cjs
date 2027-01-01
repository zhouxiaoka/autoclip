const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')

const repoRoot = path.resolve(__dirname, '..', '..')
const catalogShared = path.join(repoRoot, 'templates-catalog', '_shared')
const backendShared = path.join(repoRoot, 'backend', 'assets', 'templates', '_shared')

const ACLayoutSolver = require(path.join(catalogShared, 'ac-layout-solver.js'))
const ACTemplateV3 = require(path.join(catalogShared, 'ac-template-v3.js'))

function assertInsideSafe(rect, safeRect, label) {
  assert.ok(rect, `${label} must be placed`)
  assert.ok(rect.x >= safeRect.x, `${label}.x (${rect.x}) must be >= safe.x (${safeRect.x})`)
  assert.ok(rect.y >= safeRect.y, `${label}.y (${rect.y}) must be >= safe.y (${safeRect.y})`)
  assert.ok(
    rect.x + rect.w <= safeRect.x + safeRect.w,
    `${label} right edge (${rect.x + rect.w}) must be <= safe right (${safeRect.x + safeRect.w})`
  )
  assert.ok(
    rect.y + rect.h <= safeRect.y + safeRect.h,
    `${label} bottom edge (${rect.y + rect.h}) must be <= safe bottom (${safeRect.y + safeRect.h})`
  )
}

function assertZeroOverlap(rect, obstacles, label) {
  for (const obs of obstacles) {
    const area = ACLayoutSolver.overlapArea(rect, obs)
    assert.equal(
      area,
      0,
      `${label} (${JSON.stringify(rect)}) overlapped ${obs.kind || 'obstacle'} (${JSON.stringify(obs)}) by ${area}px²`
    )
  }
}

test('4-person roundtable (faces + name_strap) yields 0 overlap on 16:9 and 9:16', () => {
  const sceneGeometry = {
    canvas: [1920, 1080],
    timeline: [
      {
        t0: 0,
        t1: 12,
        faces: [
          { x: 0.08, y: 0.24, w: 0.14, h: 0.28 },
          { x: 0.30, y: 0.22, w: 0.14, h: 0.28 },
          { x: 0.54, y: 0.24, w: 0.14, h: 0.28 },
          { x: 0.76, y: 0.23, w: 0.14, h: 0.28 },
        ],
        protected_regions: [
          { kind: 'name_strap', x: 0.06, y: 0.78, w: 0.36, h: 0.10 },
          { kind: 'name_strap', x: 0.56, y: 0.78, w: 0.36, h: 0.10 },
        ],
        letterbox_bars: { top: 0, bottom: 0, left: 0, right: 0 },
      },
    ],
  }

  for (const canvas of [[1920, 1080], [1080, 1920]]) {
    const geom = ACLayoutSolver.geometryAt(sceneGeometry, 3.5, canvas, canvas)
    const res = ACLayoutSolver.resolve(
      {
        canvas,
        t: 3.5,
        safe_margin_px: 32,
        title_pref: ['top_center', 'top_left', 'top_right'],
        subtitle_pref: 'bottom_center',
      },
      sceneGeometry,
      {
        title: { w: Math.round(canvas[0] * 0.55), h: 72 },
        subtitle: { w: Math.round(canvas[0] * 0.80), h: 112 },
      }
    )

    assertInsideSafe(res.title, res.safe_rect, `title@${canvas.join('x')}`)
    assertInsideSafe(res.subtitle, res.safe_rect, `subtitle@${canvas.join('x')}`)
    const critical = [...geom.faces, ...geom.protected_regions]
    assertZeroOverlap(res.title, critical, `title@${canvas.join('x')}`)
    assertZeroOverlap(res.subtitle, critical, `subtitle@${canvas.join('x')}`)
    assert.equal(ACLayoutSolver.overlapArea(res.title, res.subtitle), 0, 'title and subtitle must never collide')
  }
})

test('bottom-right circular PiP speaker shifts subtitle left/away with 0 overlap', () => {
  const sceneGeometry = {
    canvas: [1920, 1080],
    timeline: [
      {
        t0: 0,
        t1: 15,
        faces: [{ x: 0.80, y: 0.70, w: 0.16, h: 0.25 }],
        protected_regions: [
          { kind: 'pip_speaker', x: 0.78, y: 0.68, w: 0.20, h: 0.29 },
          { kind: 'ui_focus', x: 0.08, y: 0.14, w: 0.68, h: 0.52 },
        ],
        letterbox_bars: { top: 0, bottom: 0, left: 0, right: 0 },
      },
    ],
  }

  const geom = ACLayoutSolver.geometryAt(sceneGeometry, 4.0)
  const res = ACLayoutSolver.resolve(
    {
      t: 4.0,
      safe_margin_px: 32,
      subtitle_pref: 'bottom_center',
      title_pref: ['top_left', 'top_center'],
    },
    sceneGeometry,
    {
      title: { w: 540, h: 68 },
      subtitle: { w: 1200, h: 118 },
    }
  )

  assertInsideSafe(res.subtitle, res.safe_rect, 'subtitle')
  assertZeroOverlap(res.subtitle, [...geom.faces, ...geom.protected_regions.filter(r => r.kind === 'pip_speaker')], 'subtitle')
  assert.ok(
    res.subtitle.x + res.subtitle.w <= geom.protected_regions[0].x,
    'subtitle should shift left of bottom-right PiP speaker'
  )
})

test('burned_caption at bottom lifts subtitle cleanly above burned caption band', () => {
  const sceneGeometry = {
    canvas: [1920, 1080],
    timeline: [
      {
        t0: 0,
        t1: 10,
        faces: [{ x: 0.36, y: 0.16, w: 0.28, h: 0.42 }],
        protected_regions: [
          { kind: 'burned_caption', x: 0.10, y: 0.84, w: 0.80, h: 0.13 },
          { kind: 'title_burnin', x: 0.18, y: 0.02, w: 0.64, h: 0.09 },
        ],
        letterbox_bars: { top: 0, bottom: 0, left: 0, right: 0 },
      },
    ],
  }

  const geom = ACLayoutSolver.geometryAt(sceneGeometry, 2.0)
  const res = ACLayoutSolver.resolve(
    { t: 2.0, safe_margin_px: 28, subtitle_pref: 'bottom_center', title_pref: ['top_center', 'top_left', 'left_vertical'] },
    sceneGeometry,
    { title: { w: 480, h: 72 }, subtitle: { w: 1320, h: 110 } }
  )

  assertInsideSafe(res.subtitle, res.safe_rect, 'subtitle')
  assertInsideSafe(res.title, res.safe_rect, 'title')
  assertZeroOverlap(res.subtitle, [...geom.faces, ...geom.protected_regions], 'subtitle')
  assertZeroOverlap(res.title, [...geom.faces, ...geom.protected_regions], 'title')
})

test('letterbox_bars are leveraged for title/subtitle and safe_margin_px >= 28 is strictly enforced', () => {
  const sceneGeometry = {
    canvas: [1080, 1920],
    timeline: [
      {
        t0: 0,
        t1: 8,
        faces: [{ x: 0.25, y: 0.30, w: 0.50, h: 0.38 }],
        protected_regions: [],
        letterbox_bars: { top: 0.18, bottom: 0.20, left: 0, right: 0 },
      },
    ],
  }

  // Even if a template passes safe_margin_px: 4, solver enforces hard floor >= 28px.
  const res = ACLayoutSolver.resolve(
    { t: 1.0, safe_margin_px: 4, title_pref: ['top_center'], subtitle_pref: 'bottom_center' },
    sceneGeometry,
    { title: { w: 900, h: 110 }, subtitle: { w: 940, h: 160 } }
  )

  assert.ok(res.safe_rect.x >= 28 && res.safe_rect.y >= 28, 'hard safe margin floor >= 28px')
  assertInsideSafe(res.title, res.safe_rect, 'title')
  assertInsideSafe(res.subtitle, res.safe_rect, 'subtitle')
  assert.equal(res.title.in_letterbox, true, 'title should prefer top letterbox bar')
  assert.equal(res.subtitle.in_letterbox, true, 'subtitle should prefer bottom letterbox bar')
})

test('split_2col preserves 2-column mode for short cues and degrades to stacked_full when overflowing', () => {
  const emptyGeom = { canvas: [1080, 1920], timeline: [{ t0: 0, t1: 10, faces: [], protected_regions: [], letterbox_bars: {} }] }
  const shortRes = ACLayoutSolver.resolve(
    {
      canvas: [1080, 1920],
      safe_margin_px: 32,
      min_font_px: 34,
      font_px: 44,
      subtitle_pref: 'split_2col',
    },
    emptyGeom,
    {
      subtitle: {
        w: 920,
        h: 120,
        primaryText: '三层解耦更稳',
        secondaryText: 'Clean three-layer split.',
      },
    }
  )
  assert.equal(shortRes.subtitle.mode, 'split_2col', 'short bilingual cue should stay split_2col')
  assert.equal(shortRes.subtitle.degraded, false)

  const longRes = ACLayoutSolver.resolve(
    {
      canvas: [1080, 1920],
      safe_margin_px: 32,
      min_font_px: 34,
      font_px: 46,
      subtitle_pref: 'split_2col',
    },
    emptyGeom,
    {
      subtitle: {
        w: 920,
        h: 140,
        primaryText: '当你真正把架构拆成三层契约之后，整个系统才彻底摆脱打补丁循环',
        secondaryText: 'Once you split the architecture into three clean contracts, the patch treadmill ends forever.',
      },
    }
  )

  assert.equal(longRes.subtitle.mode, 'stacked_full', 'narrow split_2col must degrade to stacked_full')
  assert.equal(longRes.subtitle.degraded, true)
  assert.equal(longRes.subtitle.degrade_reason, 'narrow_col_overflow')
  assert.ok(longRes.subtitle.font_px >= 34, 'must never shrink font below min_font_px')
})

test('multi-segment scene_geometry timeline seeks deterministically and browser global UMD load works with <1KB V3 template', () => {
  const { runInSandbox } = require('./vm-sandbox.cjs')
  const sandbox = { window: null }
  sandbox.window = sandbox
  sandbox.globalThis = sandbox

  runInSandbox(fs.readFileSync(path.join(catalogShared, 'ac-layout-solver.js'), 'utf8'), sandbox)
  runInSandbox(fs.readFileSync(path.join(catalogShared, 'ac-template-v3.js'), 'utf8'), sandbox)

  // Minimal pure-visual V3 template (< 500 bytes!)
  const miniTemplateJs = `
    ACTemplateV3.create({
      layout: { title_pref: ['top_center', 'top_left'], subtitle_pref: 'bottom_center', safe_margin_px: 32, font_px: 44, min_font_px: 30 },
      render(ctx) {
        window.__LAST_FRAME__ = {
          t: ctx.t,
          primary: ctx.screen ? ctx.screen.primary.text : '',
          subtitle: ctx.layout.subtitle,
          title: ctx.layout.title,
        };
      }
    });
  `
  assert.ok(Buffer.byteLength(miniTemplateJs, 'utf8') < 1024, 'V3 template JS must stay well under 3KB')
  runInSandbox(miniTemplateJs, sandbox)

  sandbox.setData({
    title_lines: ['V3 Minimal Template'],
    scene_geometry: {
      canvas: [1920, 1080],
      timeline: [
        { t0: 0, t1: 5, faces: [{ x: 0.35, y: 0.18, w: 0.30, h: 0.42 }], protected_regions: [], letterbox_bars: {} },
        {
          t0: 5,
          t1: 10,
          faces: [{ x: 0.80, y: 0.70, w: 0.16, h: 0.24 }],
          protected_regions: [{ kind: 'pip_speaker', x: 0.78, y: 0.68, w: 0.20, h: 0.29 }],
          letterbox_bars: {},
        },
      ],
    },
    screens: [
      { t0: 0, t1: 5, primary: { text: 'Opening beat', lang: 'en' }, secondary: { text: '开场镜头', lang: 'zh' } },
      { t0: 5, t1: 10, primary: { text: 'Screencast with PiP', lang: 'en' }, secondary: { text: '录屏加画中画', lang: 'zh' } },
    ],
  })

  sandbox.renderFrame(2.0)
  const frameAt2 = sandbox.__LAST_FRAME__
  sandbox.renderFrame(7.0)
  const frameAt7 = sandbox.__LAST_FRAME__
  sandbox.renderFrame(2.0)
  const frameAt2Again = sandbox.__LAST_FRAME__

  assert.deepEqual(frameAt2Again, frameAt2, 'seeking back to 2.0s must be byte-identical')
  assert.ok(frameAt7.subtitle.x + frameAt7.subtitle.w <= Math.round(0.78 * 1920), 'frame at 7s avoids PiP speaker')
})

test('ACTemplateV3 consumes fill.screens[] directly, falls back to legacy moments, and exposes occupiedRects()', () => {
  const v3Fill = {
    title_lines: ['Four Engineers, One Architecture'],
    kicker: 'V3 DEMO',
    scene_geometry: {
      canvas: [1920, 1080],
      timeline: [
        {
          t0: 0,
          t1: 6,
          faces: [{ x: 0.35, y: 0.20, w: 0.30, h: 0.40 }],
          protected_regions: [{ kind: 'pip_speaker', x: 0.80, y: 0.72, w: 0.18, h: 0.25 }],
          letterbox_bars: { top: 0, bottom: 0, left: 0, right: 0 },
        },
      ],
    },
    screens: [
      {
        t0: 0.4,
        t1: 3.2,
        primary: { text: 'AI training needs clean contracts, not brittle hacks.', lang: 'en' },
        secondary: { text: 'AI 训练需要清晰契约，而不是脆弱补丁。', lang: 'zh' },
        emphasis: ['AI', 'clean contracts'],
        speaker: 'Host',
      },
    ],
  }

  let captured = null
  const renderer = ACTemplateV3.create({
    autoMount: false,
    layout: {
      title_pref: ['top_left', 'top_center'],
      subtitle_pref: 'bottom_center',
      safe_margin_px: 32,
      font_px: 44,
      min_font_px: 30,
    },
    render(ctx) {
      captured = ctx
      return ctx
    },
  })

  renderer.setData(v3Fill)
  renderer.renderFrame(1.5)
  assert.ok(captured && captured.screen)
  assert.equal(captured.screen.primary.text, v3Fill.screens[0].primary.text, 'must never re-split primary')
  assert.equal(captured.screen.secondary.text, v3Fill.screens[0].secondary.text, 'must preserve secondary verbatim')

  // Word-boundary-safe highlighting: "AI" must NOT highlight inside "training"!
  const hl = captured.highlightHtml(captured.screen.primary.text, captured.screen.emphasis)
  assert.ok(hl.includes('<span class="hl">AI</span> training'), `unexpected highlight output: ${hl}`)
  assert.ok(hl.includes('<span class="hl">clean contracts</span>'))
  assert.ok(!hl.includes('tr<span class="hl">ai</span>ning'), 'must never highlight mid-word')

  // XSS escaping safety
  const xss = captured.highlightHtml('Use <script>alert(1)</script> & AI', ['AI'])
  assert.ok(!xss.includes('<script>'))
  assert.ok(xss.includes('&lt;script&gt;'))

  // Readability floor guardrail
  assert.equal(captured.fitFontPx('A very very long sentence that cannot fit on one line at all', 120, 48, 30, 1), 30)

  // AutoMotion occupiedRects() compatibility & seek-safety determinism
  const rects1 = renderer.occupiedRects()
  assert.equal(rects1.length, 2)
  assert.deepEqual(rects1.map(r => r.slot).sort(), ['caption', 'hook'])
  renderer.renderFrame(5.5) // gap after screen
  assert.equal(renderer.occupiedRects().length, 1, 'only hook slot occupied when no active subtitle screen')
  renderer.renderFrame(1.5) // seek back to 1.5s
  assert.deepEqual(renderer.occupiedRects(), rects1, 'seek-safe deterministic layout')

  // Legacy fill.moments[] graceful fallback
  const legacyScreens = ACTemplateV3.screens({
    audience_language: 'zh',
    moments: [
      {
        t0: 0,
        t1: 2.5,
        speaker: 'Guest',
        zh: [{ s: '先把系统做简单', hl: '简单' }],
        en: [{ w: 'Make' }, { w: 'it' }, { w: 'simple' }],
      },
    ],
  })
  assert.equal(legacyScreens.length, 1)
  assert.equal(legacyScreens[0].primary.text, '先把系统做简单')
  assert.equal(legacyScreens[0].secondary.text, 'Make it simple')
  assert.deepEqual(legacyScreens[0].emphasis, ['简单'])
})

test('backend/assets/templates/_shared V3 SDK mirrors templates-catalog/_shared byte-for-byte', () => {
  for (const file of ['ac-layout-solver.js', 'ac-template-v3.js']) {
    const catPath = path.join(catalogShared, file)
    const backPath = path.join(backendShared, file)
    assert.ok(fs.existsSync(catPath), `missing ${catPath}`)
    assert.ok(fs.existsSync(backPath), `missing ${backPath}`)
    assert.deepEqual(
      fs.readFileSync(backPath),
      fs.readFileSync(catPath),
      `${file} drifted between backend/assets/templates/_shared and templates-catalog/_shared`
    )
  }
})

test('CodeRabbit regression guards: no double-normalization, gap nearest segment, split font fit, safe_area bounds, non-ASCII word boundaries, canvas override', () => {
  // 1. Pre-normalized 1px letterbox bar must NOT be re-normalized to 960px
  const tinyBarGeom = ACLayoutSolver.geometryAt(
    { canvas: [1080, 1920], letterbox_bars: { top: 0.0005 } },
    0
  )
  assert.equal(tinyBarGeom.letterbox_bars.top, 1)
  const resolvedOnce = ACLayoutSolver.resolve(
    { title_pref: ['top_center'] },
    { canvas: [1080, 1920], letterbox_bars: { top: 0.0005 } },
    { title: { w: 500, h: 100 } }
  )
  const resolvedPre = ACLayoutSolver.resolve(
    { title_pref: ['top_center'] },
    tinyBarGeom,
    { title: { w: 500, h: 100 } }
  )
  assert.deepEqual(resolvedPre.title, resolvedOnce.title, 'pre-normalized pixel geometry must yield identical layout')

  // 2. Timeline gap picks nearest segment (not blindly last segment)
  const gapGeom = ACLayoutSolver.geometryAt(
    {
      canvas: [1920, 1080],
      timeline: [
        { t0: 0, t1: 2, faces: [{ x: 0.1, y: 0.2, w: 0.2, h: 0.3 }] },
        { t0: 8, t1: 10, faces: [{ x: 0.7, y: 0.2, w: 0.2, h: 0.3 }] },
      ],
    },
    3.0
  )
  assert.equal(gapGeom.faces[0].x, Math.round(0.1 * 1920), 't=3.0 is closer to [0,2] than [8,10]')

  // 3. Narrow split_2col checks effective boxW and fits returned font_px to split column
  const narrowSplit = ACLayoutSolver.resolve(
    { canvas: [1080, 1920], min_font_px: 34, font_px: 48, subtitle_pref: 'split_2col' },
    { canvas: [1080, 1920], timeline: [{ t0: 0, t1: 5, faces: [], protected_regions: [] }] },
    { subtitle: { w: 400, h: 120, primaryText: '中'.repeat(20) } }
  )
  assert.equal(narrowSplit.subtitle.mode, 'stacked_full', '400px split_2col cannot hold 20 CJK chars in 2 lines')

  const fitSplit = ACLayoutSolver.resolve(
    { canvas: [1080, 1920], min_font_px: 34, font_px: 48, subtitle_pref: 'split_2col' },
    { canvas: [1080, 1920], timeline: [{ t0: 0, t1: 5, faces: [], protected_regions: [] }] },
    { subtitle: { w: 920, h: 120, col_w: 448, primaryText: '中'.repeat(20) } }
  )
  assert.equal(fitSplit.subtitle.mode, 'split_2col')
  assert.ok(fitSplit.subtitle.font_px <= 44 && fitSplit.subtitle.font_px >= 34, `expected fitted split font in [34,44], got ${fitSplit.subtitle.font_px}`)

  // 4. Excessive safe_area insets stay strictly inside canvas bounds
  const tightSafe = ACLayoutSolver.resolve(
    { canvas: [400, 400], safe_area: { left: 300, right: 300, top: 300, bottom: 300 } },
    { canvas: [400, 400], faces: [] },
    { subtitle: { w: 100, h: 60 } }
  )
  assert.ok(tightSafe.safe_rect.x + tightSafe.safe_rect.w <= 400)
  assert.ok(tightSafe.safe_rect.y + tightSafe.safe_rect.h <= 400)

  // 5. Non-ASCII Latin word boundaries (French/Spanish) & legacy Latin primary word separator
  const frHl = ACTemplateV3.highlightHtml('Cette façon est on point', ['on'])
  assert.ok(!frHl.includes('faç<span class="hl">on</span>'), 'must not highlight inside accented word façon')
  assert.ok(frHl.includes('<span class="hl">on</span> point'))

  const legacyEn = ACTemplateV3.screens({
    audience_language: 'en',
    moments: [{ t0: 0, t1: 2, zh: [{ s: 'Hello' }, { s: 'world' }], en: [] }],
  })
  assert.equal(legacyEn[0].primary.text, 'Hello world', 'legacy Latin primary segments must preserve spaces')

  // 6. config.layout.canvas override normalizes obstacles directly to output canvas & measures 3-line single-lang accurately
  const r = ACTemplateV3.create({
    autoMount: false,
    layout: { canvas: [1080, 1920], font_px: 48, min_font_px: 34, max_total_lines: 3, subtitle_pref: 'bottom_center' },
  })
  r.setData({
    scene_geometry: {
      canvas: [1920, 1080],
      timeline: [{ t0: 0, t1: 5, faces: [{ x: 0.35, y: 0.70, w: 0.30, h: 0.25 }], protected_regions: [] }],
    },
    screens: [{ t0: 0, t1: 5, primary: { text: '中'.repeat(40), lang: 'zh' }, secondary: null }],
  })
  const ctx = r.renderFrame(1.0)
  const portraitFace = { x: Math.round(0.35 * 1080), y: Math.round(0.70 * 1920), w: Math.round(0.30 * 1080), h: Math.round(0.25 * 1920) }
  assert.equal(ACLayoutSolver.overlapArea(ctx.layout.subtitle, portraitFace), 0, 'output canvas override must avoid face in portrait coords')
  assert.ok(ctx.layout.subtitle.h >= 200, `3-line 48px single-lang subtitle height must reflect all 3 lines, got ${ctx.layout.subtitle.h}`)
})

test('preferred subtitle clearance reserves a lower third but yields to real obstacles', () => {
  for (const anchor of ['bottom_left', 'split_2col']) {
    const prefs = { canvas: [1920, 1080], subtitle_pref: [anchor], safe_margin_px: 40 }
    const subtitle = { w: 1280, h: 140, primaryText: 'First', secondaryText: 'Second' }
    const place = (box, protected_regions = []) =>
      ACLayoutSolver.resolve(prefs, { canvas: prefs.canvas, protected_regions }, { subtitle: box }).subtitle
    const regular = place(subtitle)
    assert.equal(regular.y + regular.h, 1040)
    const lifted = { ...subtitle, preferred_bottom_px: 300 }
    const opening = place(lifted)
    assert.equal(opening.y + opening.h, 780)
    assert.equal(opening.mode, regular.mode)
    const escaped = place(lifted, [{ kind: 'ui_focus', x: 0, y: 0, w: 1, h: 0.8 }])
    assert.equal(escaped.overlap_area, 0)
    assert.ok(escaped.y >= 864)
  }
})
