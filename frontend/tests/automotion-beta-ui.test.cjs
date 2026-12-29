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
    '../../analytics/flags': { useFlag: () => true },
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

  const rerender = nextProps => {
    act(() => {
      root.render(React.createElement(Card, nextProps))
    })
  }

  const unmount = () => {
    act(() => { root.unmount() })
    global.window = prevWindow
    global.document = prevDocument
    global.HTMLElement = prevHTMLElement
    global.IS_REACT_ACT_ENVIRONMENT = prevActEnv
    win.close()
  }

  return { container, tracked, toasts, downloadProps, rerender, unmount }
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

    // Running state activates full-card Apple Intelligence Luminous Aura + bottom-slot borderless shimmer text
    // with zero video occlusion, while hiding the trigger button and keeping original video playable & downloadable
    const halo = container.querySelector('.studio-output-card.is-automotion-glowing > [data-testid="automotion-halo"]')
    assert.ok(halo, 'halo must mount directly on .studio-output-card so all 4 corners glow seamlessly')
    assert.equal(halo.getAttribute('data-automotion-glowing'), 'true')
    assert.equal(container.querySelector('.studio-variant-thumb [data-testid="automotion-stage-pill"]'), null, 'video frame must have zero floating pill occlusion')
    const status = container.querySelector('.ac-card-body [data-testid="automotion-stage-status"]')
    assert.ok(status, 'borderless shimmer status must render in bottom card slot during running state')
    assert.equal(status.textContent.includes('✨'), false, 'shimmer status must not include sparkle emoji')
    assert.equal(container.querySelector('[data-testid="automotion-beta-btn"]'), null, 'bottom trigger button hides during running')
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

test('AutoMotion Beta: kept_live shows calm note without duplicate toast; precise reason codes route to real SettingsPage sections', async () => {
  // 1. Trigger returning kept_live shows inline note and does NOT fire duplicate toast
  const keptTrigger = await mountCard(
    {
      projectId: 'proj-1',
      variant: { ...BASE_VARIANT },
      draft: BASE_DRAFT,
      job: BASE_JOB,
      onRetry: () => {},
      onProduce: () => {},
    },
    {
      triggerAutoMotion: async (_pid, vid) => ({
        variant_id: vid,
        automotion_beta: { status: 'kept_live', active_version: 'original' },
      }),
    },
  )
  try {
    const btn = keptTrigger.container.querySelector('[data-testid="automotion-beta-btn"]')
    assert.equal(btn.getAttribute('title'), 'automotion.beta.tooltip')
    assert.ok(btn.textContent.includes('automotion.beta.keeps_original'))
    await act(async () => { btn.click() })
    const note = keptTrigger.container.querySelector('[data-testid="automotion-beta-note"]')
    assert.ok(note)
    assert.equal(note.textContent, 'automotion.beta.kept_live')
    assert.equal(keptTrigger.container.querySelector('[data-testid="automotion-beta-btn"]'), null)
    assert.equal(keptTrigger.toasts.length, 0, 'inline kept_live note must not also emit duplicate toast')
  } finally {
    keptTrigger.unmount()
  }

  // 2. llm_not_configured -> /settings?section=ai
  const missingLlm = await mountCard({
    projectId: 'proj-1',
    variant: {
      ...BASE_VARIANT,
      automotion_beta: { status: 'fallback', active_version: 'original', reason: 'llm_not_configured' },
    },
    draft: BASE_DRAFT,
    job: BASE_JOB,
    onRetry: () => {},
    onProduce: () => {},
  })
  try {
    const note = missingLlm.container.querySelector('[data-testid="automotion-beta-note"]')
    assert.ok(note.textContent.includes('automotion.beta.missing_llm'))
    const link = note.querySelector('a[href="/settings?section=ai"]')
    assert.ok(link, 'llm_not_configured must link to /settings?section=ai')
    assert.equal(link.textContent, 'automotion.beta.configure_llm')
    assert.ok(missingLlm.container.querySelector('[data-testid="automotion-beta-btn"]'))
  } finally {
    missingLlm.unmount()
  }

  // 3. missing_packaging_runtime & missing_framing_runtime -> /settings?section=app
  for (const [reason, expectedCopy] of [
    ['missing_packaging_runtime', 'automotion.beta.missing_runtime'],
    ['missing_framing_runtime', 'automotion.beta.missing_framing'],
  ]) {
    const missing = await mountCard({
      projectId: 'proj-1',
      variant: {
        ...BASE_VARIANT,
        automotion_beta: { status: 'fallback', active_version: 'original', reason },
      },
      draft: BASE_DRAFT,
      job: BASE_JOB,
      onRetry: () => {},
      onProduce: () => {},
    })
    try {
      const note = missing.container.querySelector('[data-testid="automotion-beta-note"]')
      assert.ok(note.textContent.includes(expectedCopy), `${reason} copy mismatch`)
      assert.ok(note.querySelector('a[href="/settings?section=app"]'), `${reason} must link to /settings?section=app`)
      assert.ok(missing.container.querySelector('[data-testid="automotion-beta-btn"]'))
    } finally {
      missing.unmount()
    }
  }

  // 4. Real backend timeout shape: status='kept_live' + reason='llm_timeout' -> shows timeout copy + keeps retry button
  const timedOut = await mountCard({
    projectId: 'proj-1',
    variant: {
      ...BASE_VARIANT,
      automotion_beta: { status: 'kept_live', active_version: 'original', reason: 'llm_timeout' },
    },
    draft: BASE_DRAFT,
    job: BASE_JOB,
    onRetry: () => {},
    onProduce: () => {},
  })
  try {
    const note = timedOut.container.querySelector('[data-testid="automotion-beta-note"]')
    assert.equal(note.textContent, 'automotion.beta.timeout')
    const retryBtn = timedOut.container.querySelector('[data-testid="automotion-beta-btn"]')
    assert.ok(retryBtn, 'llm_timeout must keep retry button visible even when status is kept_live')
    assert.ok(retryBtn.textContent.includes('automotion.beta.retry'))
  } finally {
    timedOut.unmount()
  }

  // 5. trigger: 'auto' + kept_live / fallback / failed stays 100% silent (no note, no toast)
  for (const status of ['kept_live', 'fallback', 'failed']) {
    const autoSilent = await mountCard({
      projectId: 'proj-1',
      variant: {
        ...BASE_VARIANT,
        automotion_beta: { status, trigger: 'auto', active_version: 'original', reason: 'kept_live' },
      },
      draft: BASE_DRAFT,
      job: BASE_JOB,
      onRetry: () => {},
      onProduce: () => {},
    })
    try {
      assert.equal(autoSilent.container.querySelector('[data-testid="automotion-beta-note"]'), null, `auto ${status} must stay silent`)
      assert.equal(autoSilent.toasts.length, 0)
    } finally {
      autoSilent.unmount()
    }
  }
})

test('AutoMotion Beta: running state renders 3-layer nested Apple Intelligence aura on full card without blur+mask clipping bug', async () => {
  const css = fs.readFileSync(path.join(srcRoot, 'features/studio/styles/quick-output-results.css'), 'utf8')
  assert.match(css, /\.studio-automotion-trigger\s*\{[^}]*width:\s*100%/)
  assert.match(css, /@property --am-aura-a/)
  assert.match(css, /@property --am-aura-b/)
  assert.match(css, /\.studio-automotion-halo\s*\{[^}]*pointer-events:\s*none/)
  assert.match(css, /\.studio-automotion-halo__wash\s*\{[^}]*filter:\s*blur\(22px\)/)
  assert.doesNotMatch(css, /\.studio-automotion-halo__wash\s*\{[^}]*mask-composite/)
  assert.match(css, /\.studio-automotion-halo__ribbon\s*\{[^}]*filter:\s*blur\(10px\)/)
  assert.doesNotMatch(css, /\.studio-automotion-halo__ribbon\s*\{[^}]*mask-composite/)
  assert.match(css, /\.studio-automotion-halo__edge\s*\{[^}]*filter:\s*blur\(0\.8px\)/)
  assert.doesNotMatch(css, /\.studio-automotion-halo__edge\s*\{[^}]*mask-composite/)
  assert.doesNotMatch(css, /\.studio-automotion-stage-pill/)
  assert.match(css, /\.studio-automotion-status\s*\{[^}]*border:\s*none/)
  assert.match(css, /\.studio-automotion-shimmer\s*\{[^}]*background-clip:\s*text/)
  assert.match(css, /\.studio-automotion-shimmer\s*\{[^}]*color:\s*transparent/)
  assert.match(css, /@keyframes studio-am-text-shimmer/)
  assert.match(css, /@keyframes studio-am-halo-ignite/)
  assert.match(css, /@keyframes studio-am-halo-exhale/)
  assert.match(css, /@keyframes studio-am-halo-silent-exhale/)
  assert.match(css, /@keyframes studio-am-sweep/)
  assert.match(css, /@keyframes studio-am-stage-text-in/)
  assert.match(css, /@keyframes studio-am-toggle-reveal/)
  assert.match(css, /@keyframes studio-am-video-reveal/)
  assert.match(css, /prefers-reduced-motion:\s*reduce/)

  for (const [stage, expectedLabel] of [
    ['analyzing', 'automotion.beta.stage_analyzing'],
    ['designing', 'automotion.beta.stage_designing'],
    ['rendering', 'automotion.beta.stage_rendering'],
    ['', 'automotion.beta.running'],
  ]) {
    const running = await mountCard({
      projectId: 'proj-1',
      variant: {
        ...BASE_VARIANT,
        automotion_beta: { status: 'running', active_version: 'original', stage },
      },
      draft: BASE_DRAFT,
      job: BASE_JOB,
      onRetry: () => {},
      onProduce: () => {},
    })
    try {
      const halo = running.container.querySelector('.studio-output-card.is-automotion-glowing > [data-testid="automotion-halo"]')
      assert.ok(halo, 'halo must be direct child of .studio-output-card')
      assert.equal(halo.getAttribute('data-automotion-glowing'), 'true')
      assert.ok(halo.querySelector('.studio-automotion-halo__wash > .studio-automotion-halo__wash-ring'))
      assert.ok(halo.querySelector('.studio-automotion-halo__ribbon > .studio-automotion-halo__ribbon-ring'))
      assert.ok(halo.querySelector('.studio-automotion-halo__edge > .studio-automotion-halo__edge-ring'))
      assert.equal(running.container.querySelector('[data-testid="automotion-stage-pill"]'), null, 'floating pill must be absent')
      const status = running.container.querySelector('.ac-card-body [data-testid="automotion-stage-status"]')
      assert.ok(status, 'bottom-slot shimmer status must render while running')
      assert.ok(status.querySelector('.studio-automotion-shimmer'), 'shimmer text span must render')
      assert.equal(status.textContent.trim(), expectedLabel, `stage=${stage} should show ${expectedLabel} without sparkle/dots`)
      assert.equal(running.container.querySelector('[data-testid="automotion-beta-btn"]'), null, 'bottom button hidden while halo is active')
    } finally {
      running.unmount()
    }
  }
})

test('AutoMotion Beta: 4-act lifecycle transitions (ignite -> stage pulse -> completion sweep reveal & silent exhale)', async () => {
  // Act 1 -> Act 2 -> Act 3A: running (analyzing) -> running (designing) -> enhanced
  const baseProps = {
    projectId: 'proj-1',
    draft: BASE_DRAFT,
    job: BASE_JOB,
    onRetry: () => {},
    onProduce: () => {},
  }
  const reveal = await mountCard({
    ...baseProps,
    variant: {
      ...BASE_VARIANT,
      automotion_beta: { status: 'running', stage: 'analyzing', active_version: 'original', updated_at: 't1' },
    },
  })
  try {
    const halo = reveal.container.querySelector('[data-testid="automotion-halo"]')
    assert.ok(halo.classList.contains('is-active'))
    assert.equal(halo.getAttribute('data-automotion-phase'), 'running')

    // Stage transition triggers gentle stage pulse
    reveal.rerender({
      ...baseProps,
      variant: {
        ...BASE_VARIANT,
        automotion_beta: { status: 'running', stage: 'designing', active_version: 'original', updated_at: 't2' },
      },
    })
    assert.ok(reveal.container.querySelector('[data-testid="automotion-halo"]').classList.contains('is-stage-pulsing'))
    assert.equal(reveal.container.querySelector('[data-testid="automotion-stage-status"]').getAttribute('data-automotion-stage'), 'designing')

    // Transition running -> enhanced triggers Act 3A completion sweep + exhaling halo + in-place toggle reveal (zero floating pill)
    reveal.rerender({
      ...baseProps,
      variant: {
        ...BASE_VARIANT,
        automotion_beta: {
          status: 'enhanced',
          active_version: 'enhanced',
          enhanced_job_id: 'job-motion-1',
          cutaway_count: 3,
          updated_at: 't3',
        },
      },
    })
    const haloAfter = reveal.container.querySelector('[data-testid="automotion-halo"]')
    assert.equal(haloAfter.getAttribute('data-automotion-phase'), 'celebrating')
    assert.ok(haloAfter.classList.contains('is-exhaling'))
    assert.ok(!haloAfter.classList.contains('is-silent-exhale'))
    assert.ok(reveal.container.querySelector('[data-testid="automotion-sweep"]'), 'diagonal sweep overlay must render on completion')
    assert.equal(reveal.container.querySelector('[data-testid="automotion-complete-pill"]'), null, 'no floating completion pill over video')
    assert.equal(reveal.container.querySelector('[data-testid="automotion-stage-status"]'), null, 'shimmer status replaced cleanly by toggle')
    assert.ok(reveal.container.querySelector('.studio-variant-thumb.is-automotion-revealing'))
    assert.ok(reveal.container.querySelector('[data-testid="automotion-version-toggle"].is-just-revealed'))
  } finally {
    reveal.unmount()
  }

  // Act 3B: running -> kept_live (trigger: 'auto') triggers silent exhale without sweep, complete pill, or error note
  const silent = await mountCard({
    ...baseProps,
    variant: {
      ...BASE_VARIANT,
      automotion_beta: { status: 'running', trigger: 'auto', stage: 'analyzing', active_version: 'original', updated_at: 't1' },
    },
  })
  try {
    silent.rerender({
      ...baseProps,
      variant: {
        ...BASE_VARIANT,
        automotion_beta: { status: 'kept_live', trigger: 'auto', active_version: 'original', reason: 'kept_live', updated_at: 't2' },
      },
    })
    const haloAfter = silent.container.querySelector('[data-testid="automotion-halo"]')
    assert.equal(haloAfter.getAttribute('data-automotion-phase'), 'exhaling')
    assert.ok(haloAfter.classList.contains('is-exhaling'))
    assert.ok(haloAfter.classList.contains('is-silent-exhale'))
    assert.ok(silent.container.querySelector('[data-testid="automotion-stage-status-leaving"]'))
    assert.equal(silent.container.querySelector('[data-testid="automotion-sweep"]'), null)
    assert.equal(silent.container.querySelector('[data-testid="automotion-complete-pill"]'), null)
    assert.equal(silent.container.querySelector('[data-testid="automotion-beta-note"]'), null)
    assert.equal(silent.toasts.length, 0)
  } finally {
    silent.unmount()
  }

  // autoMotionQueued=true hides manual trigger button while queued in all-mode, and restores it when dequeued
  const queuedCard = await mountCard({
    ...baseProps,
    variant: { ...BASE_VARIANT },
    autoMotionQueued: true,
  })
  try {
    assert.equal(queuedCard.container.querySelector('[data-testid="automotion-beta-btn"]'), null, 'manual button hidden while autoMotionQueued=true')
    queuedCard.rerender({
      ...baseProps,
      variant: { ...BASE_VARIANT },
      autoMotionQueued: false,
    })
    assert.ok(queuedCard.container.querySelector('[data-testid="automotion-beta-btn"]'), 'manual button restores once autoMotionQueued=false')
  } finally {
    queuedCard.unmount()
  }
})

test('pollWorkspace keeps polling while automotion_beta is running or auto-pending, and dual event_catalog + 21 locales stay consistent', () => {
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
      generation: { requested_platforms: [], branding: { outro_enabled: false, outro_version: 'v1' }, auto_start: true, status: 'completed', created_at: '', automotion_auto_pending: true },
      output_variants: [{ ...BASE_VARIANT }],
    }),
    true,
    'automotion_auto_pending=true must keep polling alive',
  )
  assert.equal(
    pollMod.workInProgress({
      drafts: [],
      events: [],
      jobs: [],
      analysis: null,
      generation: { requested_platforms: [], branding: { outro_enabled: false, outro_version: 'v1' }, auto_start: true, status: 'completed', created_at: '', automotion_auto_pending: false, automotion_auto_pending_ids: ['v2'] },
      output_variants: [{ ...BASE_VARIANT }],
    }),
    true,
    'non-empty automotion_auto_pending_ids must keep polling alive',
  )
  assert.equal(
    pollMod.workInProgress({
      drafts: [],
      events: [],
      jobs: [],
      analysis: null,
      generation: { requested_platforms: [], branding: { outro_enabled: false, outro_version: 'v1' }, auto_start: true, status: 'completed', created_at: '', automotion_auto_pending: false, automotion_auto_pending_ids: [] },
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
    'automotion.beta.keeps_original',
    'automotion.beta.tooltip',
    'automotion.beta.running',
    'automotion.beta.stage_analyzing',
    'automotion.beta.stage_designing',
    'automotion.beta.stage_rendering',
    'automotion.beta.enhanced_ready',
    'automotion.beta.retry',
    'automotion.beta.version_group',
    'automotion.beta.version_original',
    'automotion.beta.version_enhanced',
    'automotion.beta.kept_live',
    'automotion.beta.fallback',
    'automotion.beta.missing_llm',
    'automotion.beta.configure_llm',
    'automotion.beta.missing_runtime',
    'automotion.beta.missing_framing',
    'automotion.beta.timeout',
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
    for (const stageKey of [
      'automotion.beta.running',
      'automotion.beta.stage_analyzing',
      'automotion.beta.stage_designing',
      'automotion.beta.stage_rendering',
    ]) {
      const val = dict[stageKey]
      assert.equal(val.includes('✨'), false, `${file} ${stageKey} must not include sparkle emoji`)
      assert.equal(/[….]/.test(val), false, `${file} ${stageKey} must not include ellipsis`)
      assert.equal(/\b(AI|KI|IA|ИИ|ШІ)\b/.test(val), false, `${file} ${stageKey} must avoid AI prefix`)
    }
    assert.ok(dict['automotion.beta.enhanced_ready'].includes('{{count}}'), `${file} enhanced_ready must include {{count}}`)
  }
})
