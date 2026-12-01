const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const { runInSandbox } = require('./vm-sandbox.cjs')
const { loadTs } = require('./load-ts.cjs')

const ROOT = path.resolve(__dirname, '../..')

function loadEventCatalogApi() {
  const file = path.join(ROOT, 'frontend/src/analytics/eventCatalog.ts')
  const js = ts.transpileModule(fs.readFileSync(file, 'utf8'), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 },
  }).outputText
  const mod = { exports: {} }
  runInSandbox(js, { exports: mod.exports, module: mod, Set, Map, Object, String, JSON, URL }, { filename: file })
  return mod.exports
}

test('virtualTimeline hook helpers split headlines, prepend lead-in with inherited crop, and remove cleanly', () => {
  const vt = loadTs(path.join(ROOT, 'frontend/src/features/studio/editor/virtualTimeline.ts'))

  // Balanced 2-line split for packaging headlines
  const lines = vt.splitOpeningHeadline('剪得越精细，播客切片反而没人看？')
  assert.equal(lines.length, 2)
  assert.equal(lines[0], '剪得越精细，')
  assert.equal(lines[1], '播客切片反而没人看？')

  // Packaging draft keeps title_lines synced
  const pkgDraft = {
    id: 'd1',
    title: 'Demo',
    hook: '',
    aspect: 'portrait',
    layout: 'crop',
    crop_x: 0.5,
    scenes: [
      { id: 's1', label: 'A', start: 0, end: 12, evidence: '', crop_x: 0.5 },
      {
        id: 's2',
        label: 'B',
        start: 14,
        end: 32,
        evidence: '',
        crop_x: 0.72,
        crop_track: [{ start: 0, crop_x: 0.72, mode: 'crop' }],
      },
    ],
    packaging: {
      version: 1,
      template: 'interview_zh',
      audience_language: 'zh',
      source_language: 'zh',
      title_lines: ['旧标题'],
      title_accent_line: 0,
      cues: [],
      speakers: [],
      tags: [],
      tags_enabled: true,
      highlights: [],
      burned_captions: false,
      fallback: false,
    },
  }

  const patched = vt.buildOpeningHeadlinePatch(pkgDraft, '剪得越精细，播客切片反而没人看？', 'editorial')
  assert.equal(patched.hook, '剪得越精细，播客切片反而没人看？')
  assert.equal(patched.packaging.title_enabled, true)
  assert.equal(patched.packaging.title_lines.length, 2)

  // Highlight lead-in prepends at index 0, inherits crop_x from donor s2, and preserves all main scenes
  const withLead = vt.applyHighlightLeadIn(
    pkgDraft,
    { scene_id: 's2', start: 24.0, end: 26.6, quote: '90% 的切片都死在前三秒' },
    'hook-1',
    '高光前置',
  )
  assert.equal(withLead.length, 3)
  assert.equal(withLead[0].role, 'hook')
  assert.equal(withLead[0].crop_x, 0.72)
  assert.equal(withLead[0].start, 24)
  assert.equal(withLead[0].end, 26.6)
  assert.equal(vt.findHighlightLeadIn(withLead).id, 'hook-1')

  // Replacing lead-in does not duplicate hook scenes
  const replaced = vt.applyHighlightLeadIn(
    { ...pkgDraft, scenes: withLead },
    { scene_id: 's2', start: 28.0, end: 30.5, quote: '十分钟出五条' },
    'hook-2',
    '高光前置',
  )
  assert.equal(replaced.length, 3)
  assert.equal(replaced[0].id, 'hook-2')

  // Removing lead-in restores original main scenes
  const removed = vt.removeHighlightLeadIn(replaced)
  assert.equal(removed.length, 2)
  assert.equal(vt.findHighlightLeadIn(removed), undefined)
})

test('HookPanel, EditorInspector, TimelineStrip, and StudioEditor wire Hook Studio v1 cleanly', () => {
  const inspector = fs.readFileSync(path.join(ROOT, 'frontend/src/features/studio/editor/EditorInspector.tsx'), 'utf8')
  const timeline = fs.readFileSync(path.join(ROOT, 'frontend/src/features/studio/editor/TimelineStrip.tsx'), 'utf8')
  const panel = fs.readFileSync(path.join(ROOT, 'frontend/src/features/studio/editor/HookPanel.tsx'), 'utf8')
  const editor = fs.readFileSync(path.join(ROOT, 'frontend/src/features/studio/StudioEditor.tsx'), 'utf8')

  assert.ok(inspector.includes("value: 'hook'"))
  assert.ok(inspector.includes('<HookPanel'))
  assert.ok(timeline.includes('studio-wb-hook-chip'))
  assert.ok(timeline.includes('studio-wb-hook-badge'))
  assert.ok(panel.includes('studioApi.hookVariants('))
  assert.ok(panel.includes('studioApi.duplicate('))
  assert.ok(panel.includes('wb-hook__skeletons'))
  assert.ok(panel.includes('type="checkbox"'))
  assert.ok(editor.includes('studio-wb-hook-pill'))
  assert.ok(editor.includes("setInspectorTab('hook')"))
})

test('every studio.hook.* key referenced in UI exists in all 20 locale files', () => {
  const files = [
    path.join(ROOT, 'frontend/src/features/studio/editor/HookPanel.tsx'),
    path.join(ROOT, 'frontend/src/features/studio/editor/EditorInspector.tsx'),
    path.join(ROOT, 'frontend/src/features/studio/editor/TimelineStrip.tsx'),
    path.join(ROOT, 'frontend/src/features/studio/StudioEditor.tsx'),
  ]
  const used = new Set()
  for (const file of files) {
    const src = fs.readFileSync(file, 'utf8')
    for (const m of src.matchAll(/studio\.hook\.[A-Za-z0-9_]+/g)) used.add(m[0])
  }
  assert.ok(used.size >= 30, `expected >= 30 studio.hook.* keys, got ${used.size}`)

  const localesDir = path.join(ROOT, 'frontend/src/i18n/locales')
  const localeFiles = fs.readdirSync(localesDir).filter(f => f.endsWith('.json'))
  assert.equal(localeFiles.length, 20)
  for (const file of localeFiles) {
    const dict = JSON.parse(fs.readFileSync(path.join(localesDir, file), 'utf8'))
    for (const key of used) {
      assert.equal(typeof dict[key], 'string', `missing ${key} in ${file}`)
      assert.ok(dict[key].trim().length > 0, `empty ${key} in ${file}`)
    }
  }
})

test('studio_hook_applied telemetry conforms to event_catalog contract', () => {
  const docsCatalog = JSON.parse(fs.readFileSync(path.join(ROOT, 'docs/analytics/event_catalog.json'), 'utf8'))
  const backendCatalog = JSON.parse(fs.readFileSync(path.join(ROOT, 'backend/core/event_catalog.json'), 'utf8'))
  assert.deepEqual(docsCatalog.events.studio_hook_applied, backendCatalog.events.studio_hook_applied)

  const workflow = loadTs(path.join(ROOT, 'frontend/src/analytics/workflow.ts'))
  const catalogApi = loadEventCatalogApi()
  const props = workflow.safeStudioProperties({
    hook_angle: 'contrarian',
    has_lead_in: true,
    created_versions: 3,
    aspect: 'portrait',
    hook: 'private text should be stripped',
  })
  assert.equal(props.hook_angle, 'contrarian')
  assert.equal(props.has_lead_in, true)
  assert.equal(props.created_versions, 3)
  assert.equal(props.hook, undefined)

  const errors = catalogApi.validateEvent('studio_hook_applied', props, docsCatalog)
  assert.equal(errors.length, 0, JSON.stringify(errors))
})
