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

test('outputAnalytics computes render_variant, automotion_available, and draft.html_template fallback accurately', () => {
  const pub = loadTs(path.join(SRC, 'features/studio/outputVariantPublish.ts'))

  const enhancedVariant = {
    id: 'v1',
    draft_id: 'd1',
    strategy_id: 'tiktok',
    framing: 'speaker',
    status: 'completed',
    render_job_id: 'job-orig',
    automotion_beta: { status: 'enhanced', active_version: 'enhanced', enhanced_job_id: 'job-am' },
  }
  const draftWithHtmlOnly = { id: 'd1', html_template: 'editorial', scenes: [] }

  // 1. Enhanced active -> automotion_enhanced + automotion_available=true + html_template fallback
  const a1 = pub.outputAnalytics(enhancedVariant, draftWithHtmlOnly)
  assert.equal(a1.render_variant, 'automotion_enhanced')
  assert.equal(a1.automotion_available, true)
  assert.equal(a1.template, 'editorial')
  assert.equal(a1.framing, 'speaker')

  // 2. Switched back to original while enhanced is available -> packaging_only + automotion_available=true
  const a2 = pub.outputAnalytics(
    enhancedVariant,
    { id: 'd1', packaging: { template: 'interview_zh', style: 'classic' }, scenes: [] },
    undefined,
    undefined,
    { status: 'enhanced', active_version: 'original', enhanced_job_id: 'job-am' },
  )
  assert.equal(a2.render_variant, 'packaging_only')
  assert.equal(a2.automotion_available, true)
  assert.equal(a2.template, 'interview_zh')

  // 3. Raw clip without packaging or template_render -> raw + automotion_available=false
  const a3 = pub.outputAnalytics(
    { id: 'v2', draft_id: 'd2', strategy_id: 'original', status: 'completed', render_job_id: 'job-raw' },
    { id: 'd2', scenes: [] },
  )
  assert.equal(a3.render_variant, 'raw')
  assert.equal(a3.automotion_available, false)
})

test('workflow observeStudio enriches studio_export_finished and emits studio_rescreen_completed for rescreen watches only', () => {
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

  // 1. studio_export_finished carries render_variant, automotion_available, template, framing
  obs.watch('studio-export', 'job-am', 'proj-1', nowMs)
  obs.observeStudio(obs.list()[0], {
    jobs: [{ job_id: 'job-am', draft_id: 'd1', status: 'completed', duration_ms: 4200, result: { outro_applied: false, warnings: [], template_render: { template: 'editorial' } } }],
    output_variants: [{ id: 'v1', draft_id: 'd1', render_job_id: 'job-orig', strategy_id: 'tiktok', status: 'completed', framing: 'speaker', automotion_beta: { status: 'enhanced', active_version: 'enhanced', enhanced_job_id: 'job-am' } }],
    drafts: [{ id: 'd1', packaging: { template: 'editorial' } }],
  })
  const expEvt = captured.find(e => e.event === 'studio_export_finished')
  assert.ok(expEvt, 'studio_export_finished must fire')
  assert.equal(expEvt.props.render_variant, 'automotion_enhanced')
  assert.equal(expEvt.props.automotion_available, true)
  assert.equal(expEvt.props.template, 'editorial')
  assert.equal(expEvt.props.framing, 'speaker')

  // 2. Rescreen watch emits studio_rescreen_completed (success, empty, error)
  captured.length = 0
  obs.watch('studio-screen', 'proj-1', undefined, nowMs, {}, true, 'run-ok', undefined, true)
  nowMs += 3100
  obs.observeStudio(obs.list().find(w => w.kind === 'studio-screen'), {
    analysis: { run_id: 'run-ok', status: 'awaiting_confirmation', duration_ms: 3100, result_count: 4 },
    plan: { id: 'plan-1', mode: 'ai' },
  })
  const rescreenOk = captured.find(e => e.event === 'studio_rescreen_completed')
  assert.ok(rescreenOk, 'rescreen watch must emit studio_rescreen_completed')
  assert.equal(rescreenOk.props.outcome, 'success')
  assert.equal(rescreenOk.props.clip_count_after, 4)
  assert.equal(rescreenOk.props.duration_ms, 3100)
  assert.ok(typeof rescreenOk.props.flow_id === 'string' && rescreenOk.props.flow_id.startsWith('t-'))

  // Empty rescreen
  captured.length = 0
  obs.watch('studio-screen', 'proj-1', undefined, nowMs, {}, true, 'run-empty', undefined, true)
  obs.observeStudio(obs.list().find(w => w.kind === 'studio-screen'), {
    analysis: { run_id: 'run-empty', status: 'awaiting_confirmation', duration_ms: 1500, result_count: 0 },
    plan: { id: 'plan-2', mode: 'ai' },
  })
  const rescreenEmpty = captured.find(e => e.event === 'studio_rescreen_completed')
  assert.equal(rescreenEmpty?.props.outcome, 'empty')
  assert.equal(rescreenEmpty?.props.clip_count_after, 0)

  // Failed rescreen
  captured.length = 0
  obs.watch('studio-screen', 'proj-1', undefined, nowMs, {}, true, 'run-err', undefined, true)
  obs.observeStudio(obs.list().find(w => w.kind === 'studio-screen'), {
    analysis: { run_id: 'run-err', status: 'failed', duration_ms: 900, error_code: 'timeout' },
  })
  const rescreenErr = captured.find(e => e.event === 'studio_rescreen_completed')
  assert.equal(rescreenErr?.props.outcome, 'error')

  // Non-rescreen screen watch does NOT emit studio_rescreen_completed
  captured.length = 0
  obs.watch('studio-screen', 'proj-1', undefined, nowMs, {}, true, 'run-init', undefined, false)
  obs.observeStudio(obs.list().find(w => w.kind === 'studio-screen'), {
    analysis: { run_id: 'run-init', status: 'awaiting_confirmation', duration_ms: 2000, result_count: 2 },
    plan: { id: 'plan-3', mode: 'ai' },
  })
  assert.equal(captured.find(e => e.event === 'studio_rescreen_completed'), undefined)
})

test('OutputVariantCard emits studio_output_played with jobId and emits studio_output_play_ended once on completion', async () => {
  const { Window } = await import('happy-dom')
  const win = new Window({ url: 'http://localhost/' })
  win.document.body.innerHTML = '<div id="root"></div>'
  const prevWindow = global.window
  const prevDocument = global.document
  const prevNavigatorDesc = Object.getOwnPropertyDescriptor(globalThis, 'navigator')
  const prevHTMLElement = global.HTMLElement
  const prevActEnv = global.IS_REACT_ACT_ENVIRONMENT
  global.window = win
  global.document = win.document
  Object.defineProperty(globalThis, 'navigator', { value: win.navigator, writable: true, configurable: true })
  global.HTMLElement = win.HTMLElement
  global.IS_REACT_ACT_ENVIRONMENT = true
  const React = require('react')
  const { act } = React
  const { createRoot } = require('react-dom/client')

  const played = []
  const ended = []
  const Card = loadTs(path.join(SRC, 'features/studio/OutputVariantCard.tsx'), {
    'react-router-dom': {
      Link: ({ to, children, className }) => React.createElement('a', { href: to, className }, children),
      useNavigate: () => () => {},
    },
    '../../i18n': { t: k => k },
    '../../ui': {
      acToast: { info: () => {}, warning: () => {}, success: () => {} },
      Btn: ({ children, onClick }) => React.createElement('button', { type: 'button', onClick }, children),
      Icon: { Edit: () => null, ThumbsDown: () => null },
      fmtDuration: s => `${s}s`,
    },
    '../../analytics/flags': { useFlag: () => true },
    '../../analytics/studio': {
      trackOutputPlayed: (pid, props, jid) => played.push({ pid, props, jid }),
      trackOutputPlayEnded: (pid, props, jid) => ended.push({ pid, props, jid }),
      trackAutoMotionRequested: () => {},
      trackAutoMotionVersionSwitched: () => {},
    },
    './StudioDownloadLink': { __esModule: true, default: () => null },
    './OutputFeedback': { __esModule: true, default: () => null },
    './api': {
      exportPoster: () => '/poster.jpg',
      studioApi: {
        video: (pid, jobId) => `/api/v1/studio/${pid}/exports/${jobId}/video`,
        variantCover: (pid, vid) => `/api/v1/studio/${pid}/output-variants/${vid}/cover`,
        triggerAutoMotion: async () => ({}),
        switchAutoMotionVersion: async () => ({}),
      },
    },
    './outputShare': {
      markRatingAsked: () => {},
      markStarPrompted: () => {},
      shouldAskRating: () => false,
      shouldAskStar: () => false,
    },
    './platformLabel': { platformLabel: () => 'TikTok' },
    './platformRegistry': {
      LANDSCAPE_STRATEGY_IDS: new Set(['youtube_landscape']),
      PORTRAIT_STRATEGY_IDS: new Set(['tiktok']),
    },
    './packagingLabel': { packagingLabel: () => '', packagingFallbackHint: () => '' },
    './quick-output.css': {},
    './subtitleState': { effectiveSubtitles: () => true },
    './failureAction': { readableFailure: () => '', failureStep: () => '', BILLING_GUIDANCE: '' },
    __globals: { window: win, document: win.document, navigator: win.navigator },
  }).default

  const container = win.document.getElementById('root')
  const root = createRoot(container)
  try {
    act(() => {
      root.render(React.createElement(Card, {
        projectId: 'proj-1',
        variant: {
          id: 'v1',
          draft_id: 'd1',
          draft_revision: 1,
          strategy_id: 'tiktok',
          strategy_version: 1,
          branding: { outro_enabled: false, outro_version: 'v1' },
          status: 'completed',
          framing: 'speaker',
          render_job_id: 'job-orig',
          created_at: '2026-12-24T00:00:00Z',
          automotion_beta: { status: 'enhanced', active_version: 'enhanced', enhanced_job_id: 'job-am', cutaway_count: 2 },
        },
        draft: { id: 'd1', title: 'Clip', aspect: 'portrait', scenes: [{ start: 0, end: 30 }], packaging: { template: 'editorial' } },
        job: { job_id: 'job-orig', draft_id: 'd1', status: 'completed', result: { width: 1080, height: 1920, duration: 30, warnings: [] } },
        onRetry: () => {},
        onProduce: () => {},
      }))
    })

    const video = container.querySelector('video')
    assert.ok(video)
    act(() => { video.dispatchEvent(new win.Event('play')) })
    act(() => { video.dispatchEvent(new win.Event('pause')) })
    act(() => { video.dispatchEvent(new win.Event('play')) })
    assert.equal(played.length, 1, 'studio_output_played fires once per clip')
    assert.equal(played[0].jid, 'job-am', 'studio_output_played passes activeJobId for artifact_id')
    assert.equal(played[0].props.render_variant, 'automotion_enhanced')
    assert.equal(played[0].props.automotion_available, true)
    assert.equal(ended.length, 0, 'pausing does not emit studio_output_play_ended')

    act(() => { video.dispatchEvent(new win.Event('ended')) })
    act(() => { video.dispatchEvent(new win.Event('ended')) })
    assert.equal(ended.length, 1, 'studio_output_play_ended fires at most once')
    assert.equal(ended[0].jid, 'job-am')
    assert.equal(ended[0].props.clip_duration_ms, 30000)
    assert.equal(ended[0].props.completed_playback, true)
    assert.equal(ended[0].props.render_variant, 'automotion_enhanced')
    assert.equal(ended[0].props.automotion_available, true)
  } finally {
    act(() => { root.unmount() })
    global.window = prevWindow
    global.document = prevDocument
    if (prevNavigatorDesc) Object.defineProperty(globalThis, 'navigator', prevNavigatorDesc)
    else delete globalThis.navigator
    global.HTMLElement = prevHTMLElement
    global.IS_REACT_ACT_ENVIRONMENT = prevActEnv
    win.close()
  }
})

test('dual event_catalog.json and event_inventory.json validate all publishability telemetry contracts', () => {
  const backendRaw = fs.readFileSync(path.join(ROOT, 'backend/core/event_catalog.json'), 'utf8')
  const docsRaw = fs.readFileSync(path.join(ROOT, 'docs/analytics/event_catalog.json'), 'utf8')
  assert.equal(backendRaw, docsRaw, 'dual event_catalog.json must be byte-identical')

  const catalog = JSON.parse(docsRaw)
  const inventory = JSON.parse(fs.readFileSync(path.join(ROOT, 'docs/analytics/event_inventory.json'), 'utf8'))
  const api = loadEventCatalogApi()

  for (const name of ['studio_output_played', 'studio_output_play_ended', 'studio_download_saved', 'studio_export_finished', 'studio_rescreen_completed']) {
    assert.ok(catalog.events[name], `event_catalog missing ${name}`)
    assert.ok(inventory.events[name], `event_inventory missing ${name}`)
  }

  assert.equal(api.validateEvent('studio_output_played', { render_variant: 'automotion_enhanced', automotion_available: true, template: 'editorial', framing: 'speaker' }, catalog).length, 0)
  assert.equal(api.validateEvent('studio_output_play_ended', { clip_duration_ms: 30000, watch_duration_ms: 12000, watch_ratio: 0.4, completed_playback: false, render_variant: 'packaging_only', automotion_available: true }, catalog).length, 0)
  assert.equal(api.validateEvent('studio_download_saved', { download_mode: 'native', render_variant: 'automotion_enhanced', automotion_available: true, template: 'editorial', framing: 'speaker' }, catalog).length, 0)
  assert.equal(api.validateEvent('studio_export_finished', { outcome: 'success', render_variant: 'raw', automotion_available: false }, catalog).length, 0)
  assert.equal(api.validateEvent('studio_rescreen_completed', { outcome: 'empty', clip_count_after: 0, duration_ms: 1800 }, catalog).length, 0)
})
