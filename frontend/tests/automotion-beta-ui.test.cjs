const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const React = require('react')
const { createRoot } = require('react-dom/client')
const { act } = require('react')
const { loadTs } = require('./load-ts.cjs')

const repoRoot = path.join(__dirname, '../..')
const srcRoot = path.join(__dirname, '../src')

async function mountCard(props, {
  triggerAutoMotion = async () => ({
    variant_id: props.variant.id,
    automotion_beta: { status: 'running', active_version: 'original' },
  }),
  switchAutoMotionVersion = async (_pid, variantId, version) => ({
    variant_id: variantId,
    automotion_beta: {
      ...(props.variant.automotion_beta || {}),
      status: 'enhanced',
      active_version: version,
      enhanced_job_id: 'job-motion-1',
    },
  }),
} = {}) {
  const { Window } = await import('happy-dom')
  const win = new Window({ url: 'http://localhost/' })
  win.document.body.innerHTML = '<div id="root"></div>'
  const prevWindow = global.window
  const prevDocument = global.document
  const prevHTMLElement = global.HTMLElement
  const prevActEnv = global.IS_REACT_ACT_ENVIRONMENT
  global.window = win
  global.document = win.document
  global.HTMLElement = win.HTMLElement
  global.IS_REACT_ACT_ENVIRONMENT = true

  const tracked = []
  const toasts = []
  const downloadProps = []

  const Card = loadTs(path.join(srcRoot, 'features/studio/OutputVariantCard.tsx'), {
    'react-router-dom': {
      Link: ({ to, children, className }) => React.createElement('a', { href: to, className }, children),
      useNavigate: () => () => {},
    },
    '../../i18n': { t: k => k },
    '../../ui': {
      acToast: {
        info: msg => toasts.push(['info', msg]),
        warning: msg => toasts.push(['warning', msg]),
        success: msg => toasts.push(['success', msg]),
      },
      Btn: ({ children, onClick, disabled, className }) =>
        React.createElement('button', { type: 'button', onClick, disabled, className }, children),
      Icon: {
        Edit: () => null,
        ThumbsDown: () => null,
      },
      fmtDuration: sec => `${sec}s`,
    },
    '../../analytics/studio': {
      trackOutputPlayed: () => {},
      trackAutoMotionRequested: (pid, payload) => tracked.push(['requested', pid, payload]),
      trackAutoMotionVersionSwitched: (pid, version) => tracked.push(['switched', pid, version]),
    },
    './StudioDownloadLink': {
      __esModule: true,
      default: dlProps => {
        downloadProps.push(dlProps)
        return React.createElement('a', {
          'data-testid': 'mock-download-link',
          'data-job-id': dlProps.jobId,
          href: `/api/v1/studio/${dlProps.projectId}/exports/${dlProps.jobId}/video?download=true`,
        }, 'download')
      },
    },
    './OutputFeedback': { __esModule: true, default: () => null },
    './api': {
      exportPoster: () => '/poster.jpg',
      studioApi: {
        video: (pid, jobId) => `/api/v1/studio/${pid}/exports/${jobId}/video`,
        variantCover: (pid, vid) => `/api/v1/studio/${pid}/output-variants/${vid}/cover`,
        triggerAutoMotion,
        switchAutoMotionVersion,
      },
    },
    './outputVariantPublish': {
      outputAnalytics: () => ({ aspect: 'portrait', template: 'editorial' }),
      studioPublishPreviewPath: (_pid, _did, jid) => `/publish/${jid}`,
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
    './packagingLabel': {
      packagingLabel: () => '',
      packagingFallbackHint: () => '',
    },
    './quick-output.css': {},
    './subtitleState': { effectiveSubtitles: () => true },
    './failureAction': {
      readableFailure: () => '',
      failureStep: () => '',
      BILLING_GUIDANCE: '',
    },
    __globals: { window: win, document: win.document },
  }).default

  const container = win.document.getElementById('root')
  const root = createRoot(container)
  act(() => {
    root.render(React.createElement(Card, props))
  })

  const unmount = () => {
    act(() => { root.unmount() })
    global.window = prevWindow
    global.document = prevDocument
    global.HTMLElement = prevHTMLElement
    global.IS_REACT_ACT_ENVIRONMENT = prevActEnv
    win.close()
  }

  return { container, tracked, toasts, downloadProps, unmount }
}

const BASE_VARIANT = {
  id: 'var-1',
  draft_id: 'draft-1',
  draft_revision: 1,
  strategy_id: 'tiktok',
  strategy_version: 1,
  branding: { outro_enabled: false, outro_version: 'v1' },
  status: 'completed',
  render_job_id: 'job-orig-1',
  created_at: '2026-12-23T00:00:00Z',
}

const BASE_JOB = {
  job_id: 'job-orig-1',
  draft_id: 'draft-1',
  status: 'completed',
  result: { width: 1080, height: 1920, duration: 42, warnings: [] },
}

const BASE_DRAFT = {
  id: 'draft-1',
  title: 'Test Clip',
  aspect: 'portrait',
  scenes: [{ start: 0, end: 42 }],
}

test('AutoMotion Beta: idle card triggers POST, emits requested telemetry, and enters running state while keeping original playable', async () => {
  const apiCalls = []
  let refreshed = 0
  const { container, tracked, unmount } = await mountCard(
    {
      projectId: 'proj-1',
      variant: { ...BASE_VARIANT },
      draft: BASE_DRAFT,
      job: BASE_JOB,
      onRetry: () => {},
      onProduce: () => {},
      onRefresh: () => { refreshed += 1 },
    },
    {
      triggerAutoMotion: async (pid, vid) => {
        apiCalls.push(['POST', pid, vid])
        return { variant_id: vid, automotion_beta: { status: 'running', active_version: 'original' } }
      },
    },
  )
  try {
    const btn = container.querySelector('[data-testid="automotion-beta-btn"]')
    assert.ok(btn, 'automotion-beta-btn should render on completed variant')
    assert.equal(btn.getAttribute('data-automotion-status'), 'idle')
    const video = container.querySelector('video')
    assert.ok(video.getAttribute('src').includes('/exports/job-orig-1/video'))
    const dl = container.querySelector('[data-testid="mock-download-link"]')
    assert.equal(dl.getAttribute('data-job-id'), 'job-orig-1')

    await act(async () => {
      btn.click()
    })

    assert.deepEqual(apiCalls, [['POST', 'proj-1', 'var-1']])
    assert.equal(refreshed, 1)
    assert.equal(tracked.length, 1)
    assert.equal(tracked[0][0], 'requested')
    assert.equal(tracked[0][1], 'proj-1')
    assert.equal(tracked[0][2].source_surface, 'output_variant_card')

    const runningBtn = container.querySelector('[data-testid="automotion-beta-btn"]')
    assert.equal(runningBtn.disabled, true)
    assert.equal(runningBtn.getAttribute('data-automotion-status'), 'running')
    // Original video stays playable & downloadable while running
    assert.ok(container.querySelector('video').getAttribute('src').includes('/exports/job-orig-1/video'))
  } finally {
    unmount()
  }
})

test('AutoMotion Beta: enhanced variant switches player & download jobId cleanly via PUT version toggle', async () => {
  const apiCalls = []
  let refreshed = 0
  const { container, tracked, unmount } = await mountCard(
    {
      projectId: 'proj-1',
      variant: {
        ...BASE_VARIANT,
        automotion_beta: {
          status: 'enhanced',
          active_version: 'enhanced',
          enhanced_job_id: 'job-motion-1',
          cutaway_count: 3,
        },
      },
      draft: BASE_DRAFT,
      job: BASE_JOB,
      onRetry: () => {},
      onProduce: () => {},
      onRefresh: () => { refreshed += 1 },
    },
    {
      switchAutoMotionVersion: async (pid, vid, version) => {
        apiCalls.push(['PUT', pid, vid, version])
        return {
          variant_id: vid,
          automotion_beta: {
            status: 'enhanced',
            active_version: version,
            enhanced_job_id: 'job-motion-1',
            cutaway_count: 3,
          },
        }
      },
    },
  )
  try {
    const toggle = container.querySelector('[data-testid="automotion-version-toggle"]')
    assert.ok(toggle, 'version toggle must render for enhanced variant')
    assert.equal(container.querySelector('[data-testid="automotion-beta-btn"]'), null)
    assert.ok(container.querySelector('video').getAttribute('src').includes('/exports/job-motion-1/video'))
    assert.equal(container.querySelector('[data-testid="mock-download-link"]').getAttribute('data-job-id'), 'job-motion-1')

    // Switch back to original
    const origBtn = container.querySelector('[data-testid="automotion-version-original"]')
    await act(async () => {
      origBtn.click()
    })

    assert.deepEqual(apiCalls, [['PUT', 'proj-1', 'var-1', 'original']])
    assert.equal(refreshed, 1)
    assert.deepEqual(tracked, [['switched', 'proj-1', 'original']])
    assert.ok(container.querySelector('video').getAttribute('src').includes('/exports/job-orig-1/video'))
    assert.equal(container.querySelector('[data-testid="mock-download-link"]').getAttribute('data-job-id'), 'job-orig-1')
  } finally {
    unmount()
  }
})

test('AutoMotion Beta: kept_live shows calm note without retry; missing_packaging_runtime shows Settings guide and retry', async () => {
  const kept = await mountCard({
    projectId: 'proj-1',
    variant: {
      ...BASE_VARIANT,
      automotion_beta: { status: 'kept_live', active_version: 'original' },
    },
    draft: BASE_DRAFT,
    job: BASE_JOB,
    onRetry: () => {},
    onProduce: () => {},
  })
  try {
    const note = kept.container.querySelector('[data-testid="automotion-beta-note"]')
    assert.ok(note)
    assert.equal(note.textContent, 'automotion.beta.kept_live')
    assert.equal(kept.container.querySelector('[data-testid="automotion-beta-btn"]'), null)
  } finally {
    kept.unmount()
  }

  const missing = await mountCard({
    projectId: 'proj-1',
    variant: {
      ...BASE_VARIANT,
      automotion_beta: {
        status: 'fallback',
        active_version: 'original',
        reason: 'missing_packaging_runtime',
      },
    },
    draft: BASE_DRAFT,
    job: BASE_JOB,
    onRetry: () => {},
    onProduce: () => {},
  })
  try {
    const note = missing.container.querySelector('[data-testid="automotion-beta-note"]')
    assert.ok(note)
    assert.ok(note.querySelector('a[href="/settings?section=packaging"]'))
    assert.ok(missing.container.querySelector('[data-testid="automotion-beta-btn"]'))
  } finally {
    missing.unmount()
  }
})

test('pollWorkspace keeps polling while automotion_beta is running, and dual event_catalog + 21 locales stay consistent', () => {
  const pollMod = loadTs(path.join(srcRoot, 'features/studio/pollWorkspace.ts'))
  assert.equal(
    pollMod.workInProgress({
      drafts: [],
      events: [],
      jobs: [],
      analysis: null,
      output_variants: [{ ...BASE_VARIANT, automotion_beta: { status: 'running', active_version: 'original' } }],
    }),
    true,
  )
  assert.equal(
    pollMod.workInProgress({
      drafts: [],
      events: [],
      jobs: [],
      analysis: null,
      output_variants: [{ ...BASE_VARIANT, automotion_beta: { status: 'enhanced', active_version: 'enhanced', enhanced_job_id: 'job-m' } }],
    }),
    false,
  )

  const backendCatalog = fs.readFileSync(path.join(repoRoot, 'backend/core/event_catalog.json'), 'utf8')
  const docsCatalog = fs.readFileSync(path.join(repoRoot, 'docs/analytics/event_catalog.json'), 'utf8')
  assert.equal(backendCatalog, docsCatalog, 'dual event_catalog.json must stay byte-identical')
  const parsed = JSON.parse(backendCatalog)
  for (const name of ['automotion_beta_requested', 'automotion_beta_finished', 'automotion_beta_version_switched']) {
    assert.ok(parsed.events[name], `event_catalog missing ${name}`)
  }

  const requiredKeys = [
    'automotion.beta.cta',
    'automotion.beta.badge',
    'automotion.beta.running',
    'automotion.beta.retry',
    'automotion.beta.version_group',
    'automotion.beta.version_original',
    'automotion.beta.version_enhanced',
    'automotion.beta.kept_live',
    'automotion.beta.fallback',
    'automotion.beta.missing_runtime',
    'automotion.beta.install_runtime',
    'automotion.beta.switch_failed',
  ]
  const localesDir = path.join(srcRoot, 'i18n/locales')
  const files = fs.readdirSync(localesDir).filter(f => f.endsWith('.json'))
  assert.equal(files.length, 21)
  for (const file of files) {
    const dict = JSON.parse(fs.readFileSync(path.join(localesDir, file), 'utf8'))
    for (const key of requiredKeys) {
      assert.ok(typeof dict[key] === 'string' && dict[key].trim().length > 0, `${file} missing ${key}`)
    }
  }
})
