const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const React = require('react')
const { createRoot } = require('react-dom/client')
const { act } = require('react')
const { Window } = require('happy-dom')
const { loadTs } = require('./load-ts.cjs')

const srcRoot = path.resolve(__dirname, '../src')

async function withHappyDom(fn) {
  const win = new Window({ url: 'http://localhost/' })
  const prev = {
    window: globalThis.window,
    document: globalThis.document,
    HTMLElement: globalThis.HTMLElement,
    Event: globalThis.Event,
    MouseEvent: globalThis.MouseEvent,
    IS_REACT_ACT_ENVIRONMENT: globalThis.IS_REACT_ACT_ENVIRONMENT,
  }
  const prevNavDesc = Object.getOwnPropertyDescriptor(globalThis, 'navigator')
  globalThis.window = win
  globalThis.document = win.document
  globalThis.HTMLElement = win.HTMLElement
  globalThis.Event = win.Event
  globalThis.MouseEvent = win.MouseEvent
  globalThis.IS_REACT_ACT_ENVIRONMENT = true
  Object.defineProperty(globalThis, 'navigator', { value: win.navigator, configurable: true, writable: true })
  try {
    return await fn(win)
  } finally {
    globalThis.window = prev.window
    globalThis.document = prev.document
    globalThis.HTMLElement = prev.HTMLElement
    globalThis.Event = prev.Event
    globalThis.MouseEvent = prev.MouseEvent
    globalThis.IS_REACT_ACT_ENVIRONMENT = prev.IS_REACT_ACT_ENVIRONMENT
    if (prevNavDesc) {
      Object.defineProperty(globalThis, 'navigator', prevNavDesc)
    } else {
      delete globalThis.navigator
    }
    win.close()
  }
}

function loadCard(overrides = {}) {
  return loadTs(path.join(srcRoot, 'features/studio/OutputVariantCard.tsx'), {
    'react-router-dom': {
      Link: ({ to, children, ...rest }) => React.createElement('a', { href: to, ...rest }, children),
      useNavigate: () => () => {},
    },
    '../../i18n': { t: (k, vars) => (vars ? `${k}:${JSON.stringify(vars)}` : k) },
    '../../ui': {
      acToast: { warning: () => {}, error: () => {}, success: () => {} },
      Btn: ({ children, onClick, disabled, size: _s, variant: _v, ...rest }) =>
        React.createElement('button', { type: 'button', onClick, disabled, ...rest }, children),
      Icon: { Edit: () => null, ThumbsDown: () => null },
      fmtDuration: s => `${s}s`,
    },
    '../../analytics/flags': { useFlag: () => true },
    '../../analytics/studio': {
      trackAutoMotionRequested: () => {},
      trackAutoMotionVersionSwitched: () => {},
      trackOutputPlayEnded: () => {},
      trackOutputPlayed: () => {},
    },
    './StudioDownloadLink': { __esModule: true, default: () => null },
    './OutputFeedback': { __esModule: true, default: () => null },
    './api': {
      exportPoster: () => '',
      studioApi: {
        video: () => '/video.mp4',
        variantCover: () => '/cover.jpg',
        packagingInstall: async () => ({ status: 'installed' }),
        packagingStatus: async () => ({ status: 'installed' }),
        framingInstall: async () => ({ status: 'installed' }),
        framingStatus: async () => ({ status: 'installed' }),
        export: async () => ({ job_id: 'job-rerender' }),
        triggerAutoMotion: async () => ({ variant_id: 'v1', automotion_beta: { status: 'running', active_version: 'original' } }),
        switchAutoMotionVersion: async () => ({ variant_id: 'v1', automotion_beta: { status: 'enhanced', active_version: 'original' } }),
        setOutputBranding: async v => v,
      },
    },
    './outputVariantPublish': {
      outputAnalytics: () => ({ template: 'clean_editorial' }),
      studioPublishPreviewPath: () => '/publish',
    },
    './outputShare': {
      markRatingAsked: () => {},
      markStarPrompted: () => {},
      shouldAskRating: () => false,
      shouldAskStar: () => false,
    },
    './platformLabel': { platformLabel: () => '' },
    './platformRegistry': {
      LANDSCAPE_STRATEGY_IDS: new Set(['youtube', 'bilibili']),
      PORTRAIT_STRATEGY_IDS: new Set(['douyin', 'xiaohongshu', 'tiktok']),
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
    ...overrides,
  }).default
}

test('OutputVariantCard renders missing_runtime install & re-export CTA, deduplicates against AutoMotion banner, and triggers export on install', async () => {
  await withHappyDom(async win => {
    const installCalls = []
    const exportCalls = []
    let refreshCount = 0

    const Card = loadCard({
      '../../analytics/flags': { useFlag: () => false }, // Works even when AutoMotion flag is OFF!
      './api': {
        exportPoster: () => '',
        studioApi: {
          video: (_pid, jid) => `/video/${jid}.mp4`,
          variantCover: () => '/cover.jpg',
          packagingInstall: async () => {
            installCalls.push('packaging')
            return { status: 'installed' }
          },
          packagingStatus: async () => ({ status: 'installed' }),
          framingInstall: async () => ({ status: 'installed' }),
          framingStatus: async () => ({ status: 'installed' }),
          export: async (...args) => {
            exportCalls.push(args)
            return { job_id: 'job-2', draft_id: 'd1', status: 'running' }
          },
          getOutputBranding: async () => true,
          setOutputBranding: async v => v,
        },
      },
    })

    const container = win.document.createElement('div')
    win.document.body.appendChild(container)
    const root = createRoot(container)

    const baseVariant = { id: 'v1', draft_id: 'd1', strategy_id: 'douyin', status: 'completed', render_job_id: 'j1' }
    const baseDraft = { id: 'd1', revision: 3, title: 'Clip 1', aspect: 'portrait', scenes: [{ start: 0, end: 10 }] }
    const downgradedJob = {
      job_id: 'j1',
      draft_id: 'd1',
      status: 'completed',
      result: {
        width: 1080,
        height: 1920,
        duration: 10,
        warnings: [],
        template_render: { template: 'classic', downgraded: true, downgrade_reason: 'missing_runtime' },
      },
    }

    await act(async () => {
      root.render(React.createElement(Card, {
        projectId: 'p1',
        variant: baseVariant,
        draft: baseDraft,
        job: downgradedJob,
        onRetry: () => {},
        onProduce: () => {},
        onRefresh: () => { refreshCount += 1 },
      }))
    })

    const repairBtn = container.querySelector('[data-testid="packaging-runtime-install-btn"]')
    assert.ok(repairBtn, 'missing_runtime downgrade must render one-click install & re-export CTA')
    assert.equal(repairBtn.textContent, 'studio.packaging_runtime.install_and_rerender')

    await act(async () => {
      repairBtn.click()
      await Promise.resolve()
      await Promise.resolve()
    })

    assert.deepEqual(installCalls, ['packaging'])
    assert.equal(exportCalls.length, 1, 'must auto-trigger in-place re-export after runtime install')
    assert.equal(exportCalls[0][0], 'p1')
    assert.equal(exportCalls[0][1], 'd1')
    assert.equal(exportCalls[0][2], 3)
    assert.equal(exportCalls[0][4], 'v1')
    assert.equal(refreshCount, 1)
    assert.equal(container.querySelector('[data-testid="packaging-runtime-repair"]'), null, 'repaired running job hides repair CTA immediately')

    // Once workspace.jobs updates with completed job-2, card binds player to repaired job-2
    const repairedCompletedJob = {
      job_id: 'job-2',
      draft_id: 'd1',
      status: 'completed',
      result: {
        width: 1080,
        height: 1920,
        duration: 10,
        warnings: [],
        template_render: { template: 'clean_editorial', downgraded: false },
      },
    }
    await act(async () => {
      root.render(React.createElement(Card, {
        projectId: 'p1',
        variant: baseVariant,
        draft: baseDraft,
        job: downgradedJob,
        jobs: [downgradedJob, repairedCompletedJob],
        onRetry: () => {},
        onProduce: () => {},
        onRefresh: () => { refreshCount += 1 },
      }))
    })
    assert.equal(container.querySelector('video')?.getAttribute('src'), '/video/job-2.mp4', 'card must play the repaired export job')
    assert.equal(container.querySelector('[data-testid="packaging-runtime-repair"]'), null, 'repaired completed job must not re-show repair CTA')

    // When AutoMotion flag is OFF, repair CTA stays available even if automotion_beta has missing_packaging_runtime
    await act(async () => {
      root.render(React.createElement(Card, {
        key: 'flag-off-card',
        projectId: 'p1',
        variant: {
          ...baseVariant,
          automotion_beta: { status: 'fallback', active_version: 'original', reason: 'missing_packaging_runtime' },
        },
        draft: baseDraft,
        job: downgradedJob,
        onRetry: () => {},
        onProduce: () => {},
      }))
    })
    assert.ok(container.querySelector('[data-testid="packaging-runtime-repair"]'), 'repair CTA must remain visible when AutoMotion flag is OFF')

    // Deduplication: when AutoMotion flag is ON and AutoMotion shows its missing_packaging_runtime banner, do NOT duplicate repair CTA
    const CardWithAutoMotionOn = loadCard({ '../../analytics/flags': { useFlag: () => true } })
    await act(async () => {
      root.render(React.createElement(CardWithAutoMotionOn, {
        key: 'dedup-card',
        projectId: 'p1',
        variant: {
          ...baseVariant,
          automotion_beta: { status: 'fallback', active_version: 'original', reason: 'missing_packaging_runtime' },
        },
        draft: baseDraft,
        job: downgradedJob,
        onRetry: () => {},
        onProduce: () => {},
      }))
    })
    assert.equal(container.querySelector('[data-testid="packaging-runtime-repair"]'), null, 'must not duplicate AutoMotion missing_packaging_runtime banner when flag is ON')

    await act(async () => { root.unmount() })
  })
})

test('OutputVariantCard renders inline brand_outro toggle and studioApi.setOutputBranding emits output_branding_save telemetry', async () => {
  await withHappyDom(async win => {
    const brandingWrites = []
    const Card = loadCard({
      './api': {
        exportPoster: () => '',
        studioApi: {
          video: () => '/video.mp4',
          variantCover: () => '/cover.jpg',
          setOutputBranding: async next => {
            brandingWrites.push(next)
            return next
          },
        },
      },
    })

    const container = win.document.createElement('div')
    win.document.body.appendChild(container)
    const root = createRoot(container)

    await act(async () => {
      root.render(React.createElement(Card, {
        projectId: 'p1',
        variant: { id: 'v1', draft_id: 'd1', strategy_id: 'douyin', status: 'completed', render_job_id: 'j1' },
        draft: { id: 'd1', revision: 1, title: 'Clip 1', aspect: 'portrait', scenes: [{ start: 0, end: 10 }] },
        job: { job_id: 'j1', draft_id: 'd1', status: 'completed', result: { width: 1080, height: 1920, duration: 10, warnings: [], outro_applied: true } },
        onRetry: () => {},
        onProduce: () => {},
      }))
    })

    const toggleBtn = container.querySelector('[data-testid="variant-outro-toggle-btn"]')
    assert.ok(toggleBtn, 'must render inline brand_outro toggle button when outro_applied is true')
    assert.equal(toggleBtn.textContent, 'studio.outro.disable_inline')

    await act(async () => {
      toggleBtn.click()
      await Promise.resolve()
    })
    assert.deepEqual(brandingWrites, [false])
    assert.equal(container.querySelector('[data-testid="variant-outro-toggle-btn"]').textContent, 'studio.outro.enable_inline')
    assert.ok(container.querySelector('[data-testid="variant-outro-hint"]').textContent.includes('studio.outro.disabled_for_future'))

    await act(async () => {
      container.querySelector('[data-testid="variant-outro-toggle-btn"]').click()
      await Promise.resolve()
    })
    assert.deepEqual(brandingWrites, [false, true])
    assert.equal(container.querySelector('[data-testid="variant-outro-toggle-btn"]').textContent, 'studio.outro.disable_inline')

    await act(async () => { root.unmount() })
  })

  // Also verify studioApi.setOutputBranding emits output_branding_save with brand_outro_enabled
  const experiences = []
  const savedValues = []
  const { studioApi } = loadTs(path.join(srcRoot, 'features/studio/api.ts'), {
    '../../services/api': {
      default: { defaults: { baseURL: '/api/v1' }, get: async () => ({}), post: async () => ({}), put: async () => ({}), delete: async () => ({}) },
      settingsApi: {
        setOutputBranding: async enabled => {
          savedValues.push(enabled)
          return { enabled }
        },
      },
    },
    '../../analytics/posthog': { captureBusinessEvent: () => {} },
    '../../analytics/experience': {
      beginExperience: (name, props) => {
        experiences.push({ phase: 'begin', name, props })
        return (outcome, endProps) => experiences.push({ phase: 'finish', name, outcome, props: endProps })
      },
    },
    '../../analytics/workflow': { safeStudioProperties: p => p, telemetryId: () => 'tid' },
    '../../analytics/studio': { observeStudioOperation: async (_n, fn) => fn(), studioImportProperties: () => ({}), studioGoals: () => ({}), observeStudioWorkspace: () => {} },
    '../../analytics/observer': { workflow: { context: () => ({}), watch: () => {} } },
    './transcriptionRecovery': { probeConfig: () => ({}) },
    './noticeRuntime': { noteWorkspaceCompletion: () => {} },
    './subtitleState': { effectiveSubtitles: () => true },
  })
  const result = await studioApi.setOutputBranding(false)
  assert.equal(result, false)
  assert.deepEqual(savedValues, [false])
  assert.deepEqual(JSON.parse(JSON.stringify(experiences)), [
    { phase: 'begin', name: 'output_branding_save', props: { section: 'app', entrypoint: 'output_card', brand_outro_enabled: false } },
    { phase: 'finish', name: 'output_branding_save', outcome: 'completed', props: { entrypoint: 'output_card', brand_outro_enabled: false } },
  ])
})

test('automotion_beta_requested always normalizes aspect to portrait|landscape and blocks conflicting templates', async () => {
  // 1. Direct analytics/studio.ts contract: never emits null/undefined/'original'/'16:9'
  const captured = []
  const studioAnalytics = loadTs(path.join(srcRoot, 'analytics/studio.ts'), {
    './posthog': {
      captureBusinessEvent: (event, props) => captured.push({ event, props }),
      onAnalyticsPreferenceChange: () => () => {},
      subscribeRemoteFlags: () => () => {},
    },
    './observer': { workflow: { context: () => ({ project_id: 'p1' }) } },
    './workflow': { safeStudioProperties: p => p, telemetryId: () => 'tid' },
    '../features/studio/outputLanguageSummary': { outputLanguageAnalytics: () => ({}) },
    '../features/studio/subtitleState': { effectiveSubtitles: () => true },
  })

  studioAnalytics.trackAutoMotionRequested('p1', { aspect: null })
  studioAnalytics.trackAutoMotionRequested('p1', { aspect: '16:9' })
  studioAnalytics.trackAutoMotionRequested('p1', { aspect: '9:16' })
  studioAnalytics.trackAutoMotionRequested('p1', { aspect: 'original' })
  assert.deepEqual(captured.map(c => c.props.aspect), ['portrait', 'landscape', 'portrait', 'portrait'])

  // 2. OutputVariantCard resolves 'original' draft aspect using job dimensions (1920x1080 -> landscape) and blocks depth_billboard / gta_wasted
  await withHappyDom(async win => {
    const requested = []
    const Card = loadCard({
      '../../analytics/studio': {
        trackAutoMotionRequested: (_pid, props) => requested.push(props),
        trackAutoMotionVersionSwitched: () => {},
        trackOutputPlayEnded: () => {},
        trackOutputPlayed: () => {},
      },
    })

    const container = win.document.createElement('div')
    win.document.body.appendChild(container)
    const root = createRoot(container)

    await act(async () => {
      root.render(React.createElement(Card, {
        projectId: 'p1',
        variant: { id: 'v-land', draft_id: 'd-land', strategy_id: 'original', status: 'completed', render_job_id: 'j-land', html_template: 'editorial_landscape' },
        draft: { id: 'd-land', revision: 1, title: 'Landscape', aspect: 'original', scenes: [{ start: 0, end: 12 }] },
        job: { job_id: 'j-land', draft_id: 'd-land', status: 'completed', result: { width: 1920, height: 1080, duration: 12, warnings: [] } },
        onRetry: () => {},
        onProduce: () => {},
      }))
    })

    const triggerBtn = container.querySelector('[data-testid="automotion-beta-btn"]')
    assert.ok(triggerBtn, 'landscape editorial_landscape variant must offer AutoMotion trigger')
    await act(async () => {
      triggerBtn.click()
      await Promise.resolve()
    })
    assert.equal(requested.length, 1)
    assert.equal(requested[0].aspect, 'landscape', '1920x1080 original-aspect variant must report canonical landscape')

    // Conflicting templates MUST still be 100% blocked (mount fresh per template via key)
    for (const conflictTpl of ['depth_billboard', 'gta_wasted']) {
      await act(async () => {
        root.render(React.createElement(Card, {
          key: conflictTpl,
          projectId: 'p1',
          variant: { id: `v-${conflictTpl}`, draft_id: 'd2', strategy_id: 'douyin', status: 'completed', render_job_id: 'j2', html_template: conflictTpl },
          draft: { id: 'd2', revision: 1, title: 'Conflict', aspect: 'portrait', html_template: conflictTpl, scenes: [{ start: 0, end: 10 }] },
          job: { job_id: 'j2', draft_id: 'd2', status: 'completed', result: { width: 1080, height: 1920, duration: 10, warnings: [] } },
          onRetry: () => {},
          onProduce: () => {},
        }))
      })
      assert.equal(container.querySelector('[data-testid="automotion-beta-btn"]'), null, `${conflictTpl} must be blocked from AutoMotion`)
    }

    await act(async () => { root.unmount() })
  })
})

test('all 21 UI locales define non-empty copy for packaging runtime CTA and inline brand outro toggle', () => {
  const localesDir = path.join(srcRoot, 'i18n', 'locales')
  const files = fs.readdirSync(localesDir).filter(f => f.endsWith('.json')).sort()
  assert.equal(files.length, 21)
  const keys = [
    'studio.packaging_runtime.downgraded_hint',
    'studio.packaging_runtime.install_and_rerender',
    'studio.packaging_runtime.rerender_failed',
    'studio.outro.disabled_for_future',
    'studio.outro.disable_inline',
    'studio.outro.enable_inline',
    'studio.outro.toggle_failed',
  ]
  for (const file of files) {
    const data = JSON.parse(fs.readFileSync(path.join(localesDir, file), 'utf8'))
    for (const k of keys) {
      assert.equal(typeof data[k], 'string', `${file} missing ${k}`)
      assert.ok(data[k].trim().length > 0, `${file} has empty ${k}`)
    }
  }
})
