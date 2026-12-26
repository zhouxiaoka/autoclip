const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { runInSandbox } = require('./vm-sandbox.cjs')
const ts = require('typescript')

function load(rel) {
  const exports = {}
  const source = fs.readFileSync(path.join(__dirname, '../src', rel), 'utf8')
  runInSandbox(ts.transpileModule(source, {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 },
  }).outputText, { exports, CSS: { supports: () => true }, Date, Math, JSON, Number, Array, Object, Map, Set, String, URL, RegExp })
  return exports
}

const style = load('features/studio/editingStyle.ts')
const workflow = require('./load-ts.cjs').loadTs(path.join(__dirname, '../src/analytics/workflow.ts'))

test('a manual style wins and a bad recommendation stays editorial', () => {
  const decision = (manual, recommended, current) => JSON.parse(JSON.stringify(style.selectionAfterRecommendation(manual, recommended, current)))
  assert.deepEqual(decision('street', 'editorial', 'editorial'), { selected: 'street', apply: false })
  assert.deepEqual(decision(null, 'street', 'editorial'), { selected: 'street', apply: true })
  assert.deepEqual(decision(null, 'editorial', 'editorial'), { selected: 'editorial', apply: false })
  const bad = style.normalizeRecommendation({ template: 'INVALID SLUG!', reason_code: 'secret title', signals: { people: 'duo', scene: 'street' } })
  assert.equal(bad.template, 'editorial')
  const dynamic = style.normalizeRecommendation({ template: 'split_headline_pop', reason_code: 'seated_interview', matcher_version: 'v2' })
  assert.equal(dynamic.template, 'split_headline_pop')
  assert.equal(dynamic.matcher_version, 'v2')
  assert.equal(bad.reason_code, 'default')
  assert.equal(bad.signals.people, 'duo')
  assert.equal(bad.signals.scene, 'street')
  assert.equal(style.normalizeRecommendation(null), null)
  assert.equal(style.degradeFromEnvironment(2, true, false), true)
  assert.equal(style.degradeFromEnvironment(8, true, false), false)
  assert.equal(style.degradeFromEnvironment(8, false, false), true)
  assert.equal(style.intelMacFromHints('macOS', 'x86'), true)
  assert.equal(style.intelMacFromHints('macOS', 'arm'), false)
  assert.equal(style.intelMacFromHints('Windows', 'x86'), false)
  assert.equal(JSON.stringify(style.templateImportFields(false, 'street', 'editorial')), '{}')
})

test('locale-aware default editing style picks builtin classic (interview_zh) for zh locales and keeps editorial for non-zh', () => {
  assert.equal(style.isBuiltinTemplate('classic'), true, 'classic must remain a bundled builtin template')
  for (const zhLocale of ['zh', 'zh-CN', 'zh-TW', 'zh_Hans']) {
    assert.equal(style.defaultEditingStyle(zhLocale), 'classic', `${zhLocale} default should be classic`)
    assert.equal(style.chosenTemplate(undefined, zhLocale), 'classic')
    assert.equal(style.recommendationTimedOut(zhLocale).template, 'classic')
    assert.equal(style.recommendationFailed(zhLocale).template, 'classic')
    assert.equal(style.normalizeRecommendation({ template: 'BAD!' }, zhLocale).template, 'classic')
    // User's explicit/remembered choice is never overridden by locale default
    assert.equal(style.chosenTemplate('editorial', zhLocale), 'editorial')
    assert.equal(style.chosenTemplate('street', zhLocale), 'street')
  }
  for (const nonZh of ['en', 'en-US', 'ja', 'ko', 'de', '']) {
    assert.equal(style.defaultEditingStyle(nonZh), 'editorial', `${nonZh || 'empty'} default stays editorial`)
    assert.equal(style.chosenTemplate(undefined, nonZh), 'editorial')
    assert.equal(style.recommendationTimedOut(nonZh).template, 'editorial')
    assert.equal(style.recommendationFailed(nonZh).template, 'editorial')
  }

  // Runtime document.documentElement.lang auto-detection when locale arg is omitted
  const zhExports = {}
  const source = fs.readFileSync(path.join(__dirname, '../src/features/studio/editingStyle.ts'), 'utf8')
  runInSandbox(ts.transpileModule(source, {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 },
  }).outputText, {
    exports: zhExports,
    document: { documentElement: { lang: 'zh-CN' } },
    Date, Math, JSON, Number, Array, Object, Map, Set, String, URL, RegExp,
  })
  assert.equal(zhExports.defaultEditingStyle(), 'classic')
  assert.equal(zhExports.chosenTemplate(undefined), 'classic')
  assert.equal(zhExports.chosenTemplate('cinema'), 'cinema')

  // CreativeImport must check chosenTemplate(options.html_template) === 'classic'
  // so Chinese cold-starts (where options.html_template is undefined) expose classic portrait_style controls immediately.
  const creativeImportSrc = fs.readFileSync(path.join(__dirname, '../src/features/studio/CreativeImport.tsx'), 'utf8')
  assert.equal(creativeImportSrc.includes("options.html_template === 'classic'"), false, 'CreativeImport must not check raw options.html_template === classic')
  assert.equal((creativeImportSrc.match(/chosenTemplate\(options\.html_template\) === 'classic'/g) || []).length, 2)
})

test('picker telemetry keeps recommendation enums and drops free text', () => {
  const shown = workflow.safeStudioProperties({
    recommended: 'street', reason_code: 'street_quick', flag_variant: 'visual', source_kind: 'link', latency_ms: 180,
    title: 'private title',
  })
  assert.equal(shown.recommended, 'street')
  assert.equal(shown.reason_code, 'street_quick')
  assert.equal(shown.flag_variant, 'visual')
  assert.equal(shown.latency_ms, 180)
  assert.equal(JSON.stringify(shown).includes('private'), false)
  const play = workflow.safeStudioProperties({ template: 'editorial', trigger: 'hover', first_frame_ms: 40, is_recommended: true })
  assert.equal(play.trigger, 'hover')
  assert.equal(play.first_frame_ms, 40)
  assert.equal(play.is_recommended, true)
  const legacy = workflow.safeStudioProperties({ trigger: 'manual' })
  assert.equal(legacy.trigger, 'manual')
  const finished = workflow.safeStudioProperties({ recommended_template: 'editorial', accepted_recommendation: false })
  assert.equal(finished.recommended_template, 'editorial')
  assert.equal(finished.accepted_recommendation, false)
})

test('bundled style previews stay inside the size budget', () => {
  const dir = path.join(__dirname, '../src/assets/editing-style')
  const names = fs.readdirSync(dir).filter(name => !name.startsWith('.'))
  assert.deepEqual(names.sort(), [
    'cinema.poster.webp', 'cinema.preview.mp4', 'cinema.preview.webm',
    'classic.poster.webp', 'classic.preview.mp4', 'classic.preview.webm',
    'classic_landscape.poster.webp',
    'editorial.poster.webp', 'editorial.preview.mp4', 'editorial.preview.webm',
    'editorial_landscape.poster.webp', 'editorial_landscape.preview.mp4', 'editorial_landscape.preview.webm',
    'news.poster.webp', 'news.preview.mp4', 'news.preview.webm',
    'showcase',
    'street.poster.webp', 'street.preview.mp4', 'street.preview.webm',
  ])
  let total = 0
  for (const name of names) {
    if (name === 'showcase') continue
    const size = fs.statSync(path.join(dir, name)).size
    total += size
    assert.ok(size <= 300 * 1024, name)
    if (name.endsWith('.poster.webp')) assert.ok(size <= 30 * 1024, name)
    if (name.endsWith('.webm') || name.endsWith('.mp4')) assert.ok(size <= 120 * 1024, name)
  }
  assert.ok(total <= 500 * 1024, String(total))

  // 24 curated cross-collection showcase posters stay inside the <= 450 KB total budget
  const showcaseDir = path.join(dir, 'showcase')
  const showcaseFiles = fs.readdirSync(showcaseDir).filter(name => !name.startsWith('.'))
  assert.equal(showcaseFiles.length, 24)
  let showcaseTotal = 0
  for (const name of showcaseFiles) {
    assert.ok(name.endsWith('.poster.webp'), `unexpected file in showcase/: ${name}`)
    const size = fs.statSync(path.join(showcaseDir, name)).size
    assert.ok(size > 0 && size <= 30 * 1024, `showcase/${name}: ${size}`)
    showcaseTotal += size
  }
  assert.ok(showcaseTotal <= 450 * 1024, `showcase total ${showcaseTotal} exceeds 450 KB`)
})
