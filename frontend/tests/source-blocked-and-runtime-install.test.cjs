const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const React = require('react')
const { createRoot } = require('react-dom/client')
const { act } = require('react')
const { loadTs } = require('./load-ts.cjs')

const srcRoot = path.join(__dirname, '../src')

function makeStorage() {
  const store = new Map()
  return {
    getItem: k => (store.has(k) ? store.get(k) : null),
    setItem: (k, v) => { store.set(k, String(v)) },
    removeItem: k => { store.delete(k) },
    clear: () => { store.clear() },
  }
}

async function withHappyDom(fn) {
  const { Window } = await import('happy-dom')
  const win = new Window({ url: 'http://localhost/' })
  win.document.body.innerHTML = '<div id="root"></div>'
  const prevWindow = global.window
  const prevDocument = global.document
  const prevHTMLElement = global.HTMLElement
  const prevActEnv = global.IS_REACT_ACT_ENVIRONMENT
  const prevNavDesc = Object.getOwnPropertyDescriptor(globalThis, 'navigator')
  global.window = win
  global.document = win.document
  global.HTMLElement = win.HTMLElement
  global.IS_REACT_ACT_ENVIRONMENT = true
  Object.defineProperty(globalThis, 'navigator', {
    configurable: true,
    writable: true,
    value: win.navigator,
  })
  try {
    return await fn(win)
  } finally {
    global.window = prevWindow
    global.document = prevDocument
    global.HTMLElement = prevHTMLElement
    global.IS_REACT_ACT_ENVIRONMENT = prevActEnv
    if (prevNavDesc) {
      Object.defineProperty(globalThis, 'navigator', prevNavDesc)
    } else {
      delete globalThis.navigator
    }
    await win.happyDOM.close()
  }
}

test('fileSourceFromLocation detects ?source=file in search and hash', () => {
  const mod = loadTs(path.join(srcRoot, 'features/studio/browserCookieRecovery.ts'), {})
  assert.equal(mod.fileSourceFromLocation('?source=file', ''), true)
  assert.equal(mod.fileSourceFromLocation('?foo=1&source=file', ''), true)
  assert.equal(mod.fileSourceFromLocation('', '#/?source=file'), true)
  assert.equal(mod.fileSourceFromLocation('', '#/?source=url'), false)
  assert.equal(mod.fileSourceFromLocation('', ''), false)
})

test('feedbackDraft records, reads, expires recent failure and attaches to settings feedback without PII', () => {
  const sessionStorage = makeStorage()
  let now = 1_700_000_000_000
  const mod = loadTs(path.join(srcRoot, 'analytics/feedbackDraft.ts'), {
    '../utils/runtime': {
      isDesktopRuntime: () => false,
      appPlatform: () => 'web',
    },
    __globals: {
      sessionStorage,
      Date: Object.assign(function (...a) { return new Date(...a) }, { now: () => now }),
    },
  })

  mod.recordRecentFailure('source_blocked', 'ingest')
  const rec = mod.readRecentFailure()
  assert.ok(rec)
  assert.equal(rec.errorCode, 'source_blocked')
  assert.equal(rec.stage, 'ingest')

  // Unknown raw strings / URLs are ignored and do not overwrite valid entries
  mod.clearRecentFailure()
  mod.recordRecentFailure('https://secret.example.com/private', 'unknown_stage')
  assert.equal(mod.readRecentFailure(), null)

  // TTL expiration (30 min)
  mod.recordRecentFailure('source_blocked', 'ingest')
  assert.equal(mod.readRecentFailure().stage, 'ingest')
  now += 31 * 60 * 1000
  assert.equal(mod.readRecentFailure(), null)

  // buildFeedbackDraft includes recent_error_code & recent_failure_stage
  const draft = mod.buildFeedbackDraft({
    feedbackId: 'fb-1',
    category: 'bug',
    text: 'cannot import bilibili video',
    source: 'settings',
    version: '1.8.3',
    os: 'windows',
    arch: 'x64',
    recentErrorCode: 'source_blocked',
    recentFailureStage: 'ingest',
  })
  const props = mod.captureProperties(draft)
  assert.equal(props.recent_error_code, 'source_blocked')
  assert.equal(props.recent_failure_stage, 'ingest')
  assert.equal(props.error_code, undefined)
  const fallbackUrl = mod.githubFallbackUrl(draft)
  assert.match(decodeURIComponent(fallbackUrl), /最近失败码：source_blocked\+?\(ingest\)|最近失败码：source_blocked \(ingest\)/)
})

test('submitFeedback wires readRecentFailure for settings source when error_code is absent', () => {
  const feedbackSrc = fs.readFileSync(path.join(srcRoot, 'analytics/feedback.ts'), 'utf8')
  assert.match(feedbackSrc, /readRecentFailure/)
  assert.match(feedbackSrc, /source === 'settings' && !payload\.context\.error_code/)
  assert.match(feedbackSrc, /recentErrorCode: recent\?\.errorCode/)
  assert.match(feedbackSrc, /recentFailureStage: recent\?\.stage/)
})

test('OutputVariantCard renders inline install button for missing_packaging_runtime and auto-triggers AutoMotion when installed', async () => {
  await withHappyDom(async win => {
    const calls = []
    const Card = loadTs(path.join(srcRoot, 'features/studio/OutputVariantCard.tsx'), {
      'react-router-dom': {
        Link: ({ to, children, className }) => React.createElement('a', { href: to, className }, children),
        useNavigate: () => () => {},
      },
      '../../i18n': { t: (k, params) => (params ? `${k}:${JSON.stringify(params)}` : k) },
      '../../ui': {
        acToast: { info: () => {}, warning: () => {}, success: () => {} },
        Btn: ({ children, onClick, disabled, className }) =>
          React.createElement('button', { type: 'button', onClick, disabled, className }, children),
        Icon: { Edit: () => null, ThumbsDown: () => null },
        fmtDuration: sec => `${sec}s`,
      },
      '../../analytics/flags': { useFlag: () => true },
      '../../analytics/studio': {
        trackOutputPlayed: () => {},
        trackAutoMotionRequested: () => {},
        trackAutoMotionVersionSwitched: () => {},
      },
      './StudioDownloadLink': { __esModule: true, default: () => null },
      './OutputFeedback': { __esModule: true, default: () => null },
      './api': {
        exportPoster: () => '/poster.jpg',
        studioApi: {
          video: (pid, jid) => `/v/${pid}/${jid}`,
          variantCover: (pid, vid) => `/c/${pid}/${vid}`,
          packagingInstall: async () => {
            calls.push('packagingInstall')
            return { status: 'installed', progress: 100, message: '', size_mb: 0, started: false }
          },
          packagingStatus: async () => ({ status: 'installed', progress: 100, message: '', size_mb: 0 }),
          framingInstall: async () => {
            calls.push('framingInstall')
            return { status: 'installed', progress: 100, message: '', size_mb: 0, started: false }
          },
          framingStatus: async () => ({ status: 'installed', progress: 100, message: '', size_mb: 0 }),
          triggerAutoMotion: async (pid, vid) => {
            calls.push(`triggerAutoMotion:${pid}:${vid}`)
            return { variant_id: vid, automotion_beta: { status: 'running', active_version: 'original' } }
          },
          switchAutoMotionVersion: async () => ({}),
        },
      },
      './outputVariantPublish': {
        outputAnalytics: () => ({ aspect: 'portrait', template: 'editorial' }),
        studioPublishPreviewPath: () => '/publish/1',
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
    const job = {
      job_id: 'job-1',
      draft_id: 'draft-1',
      status: 'completed',
      result: { width: 1080, height: 1920, duration: 30, warnings: [] },
    }
    const draft = { id: 'draft-1', title: 'Clip 1', aspect: 'portrait' }
    const variant = {
      id: 'var-1',
      draft_id: 'draft-1',
      draft_revision: 1,
      strategy_id: 'tiktok',
      strategy_version: 1,
      branding: { outro_enabled: false, outro_version: 'v1' },
      render_job_id: 'job-1',
      status: 'completed',
      created_at: '2026-12-23T00:00:00Z',
      automotion_beta: {
        status: 'fallback',
        reason: 'missing_packaging_runtime',
        active_version: 'original',
      },
    }

    await act(async () => {
      root.render(React.createElement(Card, {
        projectId: 'proj-1',
        variant,
        job,
        draft,
        onRefresh: async () => {},
      }))
    })

    const btn = container.querySelector('[data-testid="automotion-inline-install-btn"]')
    assert.ok(btn, 'inline install button should render for missing_packaging_runtime')
    const settingsLink = container.querySelector('a[href="/settings?section=app"]')
    assert.ok(settingsLink, 'settings link should remain available')

    await act(async () => {
      btn.click()
      await Promise.resolve()
    })

    assert.deepEqual(calls, ['packagingInstall', 'triggerAutoMotion:proj-1:var-1'])

    // Also verify missing_framing_runtime routes to framingInstall
    calls.length = 0
    await act(async () => {
      root.render(React.createElement(Card, {
        projectId: 'proj-1',
        variant: {
          ...variant,
          id: 'var-2',
          automotion_beta: { status: 'fallback', reason: 'missing_framing_runtime', active_version: 'original' },
        },
        job,
        draft,
        onRefresh: async () => {},
      }))
    })
    const framingBtn = container.querySelector('[data-testid="automotion-inline-install-btn"]')
    assert.ok(framingBtn, 'inline install button should render for missing_framing_runtime')
    await act(async () => {
      framingBtn.click()
      await Promise.resolve()
    })
    assert.deepEqual(calls, ['framingInstall', 'triggerAutoMotion:proj-1:var-2'])

    await act(async () => { root.unmount() })
  })
})

test('OptionalRuntimesSetting loads status and triggers framing/packaging installs', async () => {
  await withHappyDom(async win => {
    const calls = []
    const OptionalRuntimesSetting = loadTs(path.join(srcRoot, 'features/settings/OptionalRuntimesSetting.tsx'), {
      '../../i18n': { t: (k, params) => (params ? `${k}:${JSON.stringify(params)}` : k) },
      '../../ui': {
        Btn: ({ children, onClick, disabled, loading: _loading, size: _size, variant: _variant, ...rest }) =>
          React.createElement('button', { type: 'button', onClick, disabled, ...rest }, children),
        Row: ({ label, hint, children }) =>
          React.createElement('div', { 'data-row': label }, label, hint, children),
        Section: ({ title, description, children }) =>
          React.createElement('section', { 'data-section': title }, description, children),
        StatusDot: ({ label }) => React.createElement('span', { 'data-status-dot': label }, label),
        acToast: { success: () => {}, warning: () => {} },
      },
      '../studio/api': {
        studioApi: {
          framingStatus: async () => ({ status: 'not_installed', progress: 0, message: '', size_mb: 0 }),
          packagingStatus: async () => ({ status: 'installed', progress: 100, message: '', size_mb: 0 }),
          framingInstall: async () => {
            calls.push('framingInstall')
            return { status: 'installed', progress: 100, message: '', size_mb: 0, started: false }
          },
          packagingInstall: async () => {
            calls.push('packagingInstall')
            return { status: 'installed', progress: 100, message: '', size_mb: 0, started: false }
          },
        },
      },
      __globals: { window: win, document: win.document, navigator: win.navigator },
    }).default

    const container = win.document.getElementById('root')
    const root = createRoot(container)
    await act(async () => {
      root.render(React.createElement(OptionalRuntimesSetting))
      await Promise.resolve()
      await Promise.resolve()
    })

    const framingBtn = container.querySelector('[data-testid="settings-install-framing-btn"]')
    assert.ok(framingBtn, 'framing install button should render when not installed')
    const packagingBtn = container.querySelector('[data-testid="settings-install-packaging-btn"]')
    assert.equal(packagingBtn, null, 'packaging install button should not render when already installed')

    await act(async () => {
      framingBtn.click()
      await Promise.resolve()
    })
    assert.deepEqual(calls, ['framingInstall'])

    await act(async () => { root.unmount() })
  })
})

test('all source_blocked surfaces wire upload_local fallback and all 21 locales define the 14 new keys', () => {
  for (const rel of [
    'features/studio/StudioResults.tsx',
    'features/studio/ImportReview.tsx',
    'components/ProjectCard.tsx',
    'features/studio/CreativeImport.tsx',
  ]) {
    const src = fs.readFileSync(path.join(srcRoot, rel), 'utf8')
    assert.match(src, /source-blocked-upload-local-btn/, `${rel} must expose source-blocked-upload-local-btn`)
    assert.match(src, /studio\.source_blocked\.not_ai_hint/, `${rel} must show studio.source_blocked.not_ai_hint`)
  }

  const requiredKeys = [
    'studio.source_blocked.not_ai_hint',
    'studio.source_blocked.upload_local',
    'automotion.beta.install_and_run',
    'automotion.beta.installing_runtime',
    'automotion.beta.install_retry',
    'automotion.beta.install_failed',
    'settings.runtimes.section_title',
    'settings.runtimes.section_desc',
    'settings.runtimes.framing_title',
    'settings.runtimes.framing_hint',
    'settings.runtimes.packaging_title',
    'settings.runtimes.packaging_hint',
    'settings.runtimes.installed',
    'settings.runtimes.install_btn',
  ]
  const localesDir = path.join(srcRoot, 'i18n/locales')
  const files = fs.readdirSync(localesDir).filter(f => f.endsWith('.json'))
  assert.equal(files.length, 21)
  for (const file of files) {
    const data = JSON.parse(fs.readFileSync(path.join(localesDir, file), 'utf8'))
    for (const key of requiredKeys) {
      assert.equal(typeof data[key], 'string', `${file} missing ${key}`)
      assert.ok(data[key].trim().length > 0, `${file} empty ${key}`)
    }
    assert.match(data['automotion.beta.installing_runtime'], /\{\{percent\}\}/, `${file} missing {{percent}} placeholder`)
  }
})
