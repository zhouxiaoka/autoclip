const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const { runInSandbox } = require('./vm-sandbox.cjs')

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

test('NleExportPanel exposes all 5 supported NLE formats and desktop local draft delivery', () => {
  const panel = fs.readFileSync(
    path.join(ROOT, 'frontend/src/features/studio/editor/NleExportPanel.tsx'),
    'utf8',
  )
  for (const fmt of ['premiere_xml', 'jianying', 'capcut', 'fcpxml', 'edl']) {
    assert.ok(panel.includes(`value: '${fmt}'`), `missing format option ${fmt}`)
  }
  assert.ok(panel.includes('studioApi.nleDestinations()'))
  assert.ok(panel.includes('studioApi.exportNle('))
  assert.ok(panel.includes('saveLocalFile('))
  assert.ok(panel.includes('revealInFolder('))
  assert.ok(panel.includes('trackNleExported('))
})

test('StudioEditor wires Export MP4 split button and NLE Export modal cleanly', () => {
  const editor = fs.readFileSync(
    path.join(ROOT, 'frontend/src/features/studio/StudioEditor.tsx'),
    'utf8',
  )
  const topbar = fs.readFileSync(
    path.join(ROOT, 'frontend/src/features/studio/editor/EditorTopbar.tsx'),
    'utf8',
  )
  assert.ok(editor.includes("import NleExportPanel from './editor/NleExportPanel'"))
  assert.ok(editor.includes("t('studio.nle.modeNle')"))
  assert.ok(topbar.includes("t('studio.nle.modeNle')"))
  assert.ok(editor.includes('<NleExportPanel'))
  assert.ok(editor.includes('onBeforeExport={saveNow}'))
})

test('every studio.nle.* key referenced in UI exists in all 20 locale files', () => {
  const files = [
    path.join(ROOT, 'frontend/src/features/studio/editor/NleExportPanel.tsx'),
    path.join(ROOT, 'frontend/src/features/studio/StudioEditor.tsx'),
  ]
  const usedKeys = new Set()
  for (const file of files) {
    const src = fs.readFileSync(file, 'utf8')
    for (const match of src.matchAll(/studio\.nle\.[A-Za-z0-9_]+/g)) {
      usedKeys.add(match[0])
    }
  }
  assert.ok(usedKeys.size >= 25, `expected >= 25 studio.nle.* keys, got ${usedKeys.size}`)

  const localesDir = path.join(ROOT, 'frontend/src/i18n/locales')
  const localeFiles = fs.readdirSync(localesDir).filter(f => f.endsWith('.json'))
  assert.equal(localeFiles.length, 20)
  for (const file of localeFiles) {
    const dict = JSON.parse(fs.readFileSync(path.join(localesDir, file), 'utf8'))
    for (const key of usedKeys) {
      assert.equal(typeof dict[key], 'string', `missing ${key} in ${file}`)
      assert.ok(dict[key].trim().length > 0, `empty ${key} in ${file}`)
    }
  }
})

test('studio_nle_exported telemetry payload conforms to event_catalog contract', () => {
  const docsCatalog = JSON.parse(fs.readFileSync(path.join(ROOT, 'docs/analytics/event_catalog.json'), 'utf8'))
  const backendCatalog = JSON.parse(fs.readFileSync(path.join(ROOT, 'backend/core/event_catalog.json'), 'utf8'))
  assert.deepEqual(docsCatalog.events.studio_nle_exported, backendCatalog.events.studio_nle_exported)
  assert.deepEqual(docsCatalog.enums.nle_format, ['premiere_xml', 'fcpxml', 'edl', 'jianying', 'capcut'])
  assert.deepEqual(docsCatalog.enums.nle_delivery, ['zip', 'local_draft'])

  const workflow = require('./load-ts.cjs').loadTs(path.join(ROOT, 'frontend/src/analytics/workflow.ts'))
  const catalogApi = loadEventCatalogApi()

  const props = workflow.safeStudioProperties({
    nle_format: 'jianying',
    nle_delivery: 'local_draft',
    aspect: 'portrait',
    subtitle_enabled: true,
    scene_count: 4,
    // Ensure sensitive fields are stripped even if mistakenly passed
    path: '/Users/secret/drafts',
    filename: 'private.zip',
  })
  assert.equal(props.nle_format, 'jianying')
  assert.equal(props.nle_delivery, 'local_draft')
  assert.equal(props.scene_count, 4)
  assert.equal(props.path, undefined)
  assert.equal(props.filename, undefined)

  const errors = catalogApi.validateEvent('studio_nle_exported', props, docsCatalog)
  assert.equal(errors.length, 0, JSON.stringify(errors))
})
