const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const { runInSandbox } = require('./vm-sandbox.cjs')
const { loadTs } = require('./load-ts.cjs')

const ROOT = path.resolve(__dirname, '../..')
const SRC = path.join(ROOT, 'frontend/src')

function loadEventCatalogApi() {
  const file = path.join(SRC, 'analytics/eventCatalog.ts')
  const js = ts.transpileModule(fs.readFileSync(file, 'utf8'), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 },
  }).outputText
  const mod = { exports: {} }
  runInSandbox(js, { exports: mod.exports, module: mod, Set, Map, Object, String, JSON, URL }, { filename: file })
  return mod.exports
}

test('studioApi.retry uses studio_retry while studioApi.rescreen POSTs /rescreen with studio_rescreen telemetry', async () => {
  const posts = []
  const observedOps = []
  const watches = []

  const apiMod = loadTs(path.join(SRC, 'features/studio/api.ts'), {
    '../../services/api': {
      __esModule: true,
      default: {
        post: async (url, body) => {
          posts.push({ url, body })
          if (url.endsWith('/rescreen')) {
            return { ok: true, run_id: 'run-rescreen-1', status: 'running', excluded_count: 3, reused_transcript: true, rescreen_round: 2 }
          }
          return { analysis_run_id: 'run-retry-1' }
        },
      },
    },
    '../../analytics/observer': {
      workflow: {
        context: pid => ({ flow_id: `t-flow-${pid}-000000` }),
        watch: (...args) => watches.push(args),
        watchAttempt: () => {},
        rememberProject: () => {},
        observe: () => {},
      },
    },
    '../../analytics/studio': {
      observeStudioOperation: async (name, action, accepted, props) => {
        observedOps.push({ name, props })
        const res = await action()
        accepted?.(res, props || {})
        return res
      },
      studioGoals: () => ({}),
      studioImportProperties: () => ({}),
    },
    '../../analytics/posthog': { captureBusinessEvent: () => {} },
    './noticeRuntime': { noteWorkspaceCompletion: () => {} },
    '../../utils/apiConfig': { buildApiUrl: u => u },
    '../../services/apiToken': { appendTokenToUrl: u => u },
    '../../i18n': { getLocale: () => 'zh-CN' },
  })

  // 1. Failure retry must NOT emit studio_rescreen
  await apiMod.studioApi.retry('proj-1', { retry_kind: 'same' })
  assert.equal(observedOps[0].name, 'studio_retry')
  assert.equal(watches[0][8], false, 'retry watch must not set rescreen=true')

  // 2. Rescreen POSTs /studio/proj-1/rescreen and emits studio_rescreen with angle_hint + reused_transcript
  const res = await apiMod.studioApi.rescreen('proj-1', { angle_hint: 'sharper_hook', max_clips: 4 })
  assert.equal(res.ok, true)
  assert.equal(posts[1].url, '/studio/proj-1/rescreen')
  assert.deepEqual({ ...posts[1].body }, { angle_hint: 'sharper_hook', max_clips: 4 })
  assert.equal(observedOps[1].name, 'studio_rescreen')
  assert.equal(observedOps[1].props.angle_hint, 'sharper_hook')
  assert.equal(watches[1][0], 'studio-screen')
  assert.equal(watches[1][6], 'run-rescreen-1')
  assert.equal(watches[1][8], true, 'rescreen watch must set rescreen=true')
  assert.equal(watches[1][4].reused_transcript, true)
  assert.equal(watches[1][4].angle_hint, 'sharper_hook')
})

test('WorkflowTracker emits studio_rescreen_completed when analysis.status transitions to completed', () => {
  const wf = loadTs(path.join(SRC, 'analytics/workflow.ts'))
  const captured = []
  let nowMs = 1_700_000_000_000
  const mem = new Map()
  const storage = {
    getItem: k => mem.get(k) ?? null,
    setItem: (k, v) => mem.set(k, v),
    removeItem: k => mem.delete(k),
  }
  const obs = new wf.WorkflowTracker(
    storage,
    () => true,
    (event, props) => { captured.push({ event, props }); return true },
    () => nowMs,
  )
  obs.rememberProject('proj-1', { material_origin: 'user' })
  obs.watch(
    'studio-screen',
    'proj-1',
    undefined,
    nowMs,
    { angle_hint: 'golden_quote', reused_transcript: true, excluded_count: 2, rescreen_round: 1 },
    true,
    'run-rescreen-9',
    undefined,
    true,
  )
  nowMs += 2400
  obs.observeStudio(obs.list()[0], {
    analysis: { run_id: 'run-rescreen-9', status: 'completed', duration_ms: 2400, result_count: 3 },
  })
  const done = captured.find(e => e.event === 'studio_rescreen_completed')
  assert.ok(done, 'studio_rescreen_completed must fire on analysis.status=completed')
  assert.equal(done.props.outcome, 'success')
  assert.equal(done.props.angle_hint, 'golden_quote')
  assert.equal(done.props.reused_transcript, true)
  assert.equal(done.props.excluded_count, 2)
  assert.equal(done.props.rescreen_round, 1)
  assert.equal(done.props.clip_count_after, 3)
  assert.equal(done.props.duration_ms, 2400)
})

test('StudioResults wires restrained rescreen split-button, 21 locales, and dual event_catalog contracts', () => {
  const resultsSrc = fs.readFileSync(path.join(SRC, 'features/studio/StudioResults.tsx'), 'utf8')
  assert.match(resultsSrc, /data-testid="studio-rescreen-btn"/)
  assert.match(resultsSrc, /data-testid="studio-rescreen-angle-toggle"/)
  assert.match(resultsSrc, /studioApi\.rescreen\(/)
  assert.match(resultsSrc, /transcript_missing/)
  assert.match(resultsSrc, /disabled=\{rescreening \|\| !!busy \|\| loading\}/)

  const requiredKeys = [
    'studio.rescreen.button',
    'studio.rescreen.running',
    'studio.rescreen.angle_menu',
    'studio.rescreen.angle.sharper_hook',
    'studio.rescreen.angle.golden_quote',
    'studio.rescreen.angle.practical_takeaway',
    'studio.rescreen.angle.different_topic',
    'studio.rescreen.angle.shorter_punchy',
    'studio.rescreen.transcript_missing',
  ]
  const localesDir = path.join(SRC, 'i18n/locales')
  const files = fs.readdirSync(localesDir).filter(f => f.endsWith('.json'))
  assert.equal(files.length, 21)
  for (const file of files) {
    const dict = JSON.parse(fs.readFileSync(path.join(localesDir, file), 'utf8'))
    for (const key of requiredKeys) {
      assert.ok(typeof dict[key] === 'string' && dict[key].trim().length > 0, `${file} missing ${key}`)
    }
  }

  const backendRaw = fs.readFileSync(path.join(ROOT, 'backend/core/event_catalog.json'), 'utf8')
  const docsRaw = fs.readFileSync(path.join(ROOT, 'docs/analytics/event_catalog.json'), 'utf8')
  assert.equal(backendRaw, docsRaw, 'dual event_catalog.json must be byte-identical')
  const catalog = JSON.parse(docsRaw)
  const inventory = JSON.parse(fs.readFileSync(path.join(ROOT, 'docs/analytics/event_inventory.json'), 'utf8'))
  for (const name of ['studio_retry_requested', 'studio_retry_accepted', 'studio_retry_request_failed', 'studio_rescreen_completed']) {
    assert.ok(inventory.events[name], `event_inventory missing ${name}`)
  }
  const api = loadEventCatalogApi()
  assert.equal(
    api.validateEvent('studio_rescreen_completed', {
      outcome: 'success',
      angle_hint: 'sharper_hook',
      reused_transcript: true,
      excluded_count: 2,
      rescreen_round: 1,
      clip_count_after: 4,
      duration_ms: 2100,
    }, catalog).length,
    0,
  )
})
