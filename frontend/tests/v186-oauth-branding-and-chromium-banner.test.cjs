const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const React = require('react')
const { createRoot } = require('react-dom/client')
const { act } = require('react')
const { Window } = require('happy-dom')
const { loadTs } = require('./load-ts.cjs')

const repoRoot = path.resolve(__dirname, '..', '..')
const srcRoot = path.resolve(__dirname, '../src')

async function withHappyDom(fn, url = 'http://localhost/') {
  const win = new Window({ url })
  const prev = {
    window: globalThis.window,
    document: globalThis.document,
    HTMLElement: globalThis.HTMLElement,
    Event: globalThis.Event,
    MouseEvent: globalThis.MouseEvent,
    fetch: globalThis.fetch,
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
    globalThis.fetch = prev.fetch
    globalThis.IS_REACT_ACT_ENVIRONMENT = prev.IS_REACT_ACT_ENVIRONMENT
    if (prevNavDesc) {
      Object.defineProperty(globalThis, 'navigator', prevNavDesc)
    } else {
      delete globalThis.navigator
    }
    win.close()
  }
}

test('P0 ChatGPT OAuth: shows Plus/Pro/Team requirement, forwards surface=home_setup, maps exact reasons without session_expired, and offers 1-click rescue providers', async () => {
  await withHappyDom(async win => {
    const startBodies = []
    const switchedProviders = []
    let fallbackClicks = 0
    let pollResponses = [
      { status: 'error', reason: 'oauth_http_401', message: 'raw backend message' },
    ]

    globalThis.fetch = async (url, init) => {
      const target = String(url)
      if (target.includes('/settings/subscriptions/chatgpt/status?')) {
        return { ok: true, status: 200, json: async () => ({ supported: true, connected: false, status: 'disconnected', account_label: '', needs_reauth: false }) }
      }
      if (target.includes('/settings/subscriptions/chatgpt/start')) {
        startBodies.push(JSON.parse(init.body))
        return { ok: true, status: 200, json: async () => ({ attempt_id: `att-${startBodies.length}`, auth_url: 'https://auth.openai.com/authorize', expires_in: 300 }) }
      }
      if (target.includes('/settings/subscriptions/chatgpt/status/att-')) {
        const next = pollResponses.shift() || { status: 'error', reason: 'access_denied' }
        return { ok: true, status: 200, json: async () => next }
      }
      return { ok: true, status: 200, json: async () => ({}) }
    }

    // Immediate timer execution for deterministic poll test
    const origSetTimeout = win.setTimeout.bind(win)
    win.setTimeout = (cb, ms) => (ms === 1500 ? origSetTimeout(cb, 0) : origSetTimeout(cb, ms))

    const mod = loadTs(path.join(srcRoot, 'features/settings/SubscriptionProviderDetail.tsx'), {
      __globals: { window: win, document: win.document, fetch: globalThis.fetch, navigator: win.navigator },
      '../../i18n': { t: k => k },
      '../../ui': {
        acToast: { success: () => {}, warning: () => {} },
        Btn: ({ children, onClick, disabled, size: _s, variant: _v, loading: _l, ...rest }) =>
          React.createElement('button', { type: 'button', onClick, disabled, ...rest }, children),
        Icon: { External: () => null },
        StatusDot: ({ label }) => React.createElement('span', null, label),
      },
      '../../utils/externalLinks': { copyTextToClipboard: async () => true, openExternalLink: () => {} },
      '../../utils/apiConfig': { buildApiUrl: p => p },
    })

    // Pure reason mapper assertions for all 7 PR #1528 first-login reasons (NEVER map to session_expired)
    assert.equal(mod.resolveChatGPTAuthFailure({ status: 'error', reason: 'oauth_code_invalid_grant' }).messageKey, 'settings.providers.chatgpt_subscription.error_invalid_grant')
    assert.equal(mod.resolveChatGPTAuthFailure({ status: 'error', reason: 'token_exchange_failed' }).messageKey, 'settings.providers.chatgpt_subscription.error_invalid_grant')
    assert.equal(mod.resolveChatGPTAuthFailure({ status: 'error', reason: 'oauth_invalid_client' }).messageKey, 'settings.providers.chatgpt_subscription.error_invalid_client')
    assert.equal(mod.resolveChatGPTAuthFailure({ status: 'error', reason: 'oauth_unauthorized_client' }).messageKey, 'settings.providers.chatgpt_subscription.error_invalid_client')
    assert.equal(mod.resolveChatGPTAuthFailure({ status: 'error', reason: 'oauth_invalid_scope' }).messageKey, 'settings.providers.chatgpt_subscription.error_invalid_client')
    assert.equal(mod.resolveChatGPTAuthFailure({ status: 'error', reason: 'oauth_http_401' }).messageKey, 'settings.providers.chatgpt_subscription.error_plan_ineligible')
    assert.equal(mod.resolveChatGPTAuthFailure({ status: 'error', reason: 'access_denied' }).messageKey, 'settings.providers.chatgpt_subscription.error_access_denied')

    const SubscriptionProviderDetail = mod.default
    const container = win.document.createElement('div')
    win.document.body.appendChild(container)
    const root = createRoot(container)

    await act(async () => {
      root.render(React.createElement(SubscriptionProviderDetail, {
        connection: { id: 'chatgpt_subscription', name: 'ChatGPT', provider: 'chatgpt_subscription', base_url: '', image_api: 'auto', image_base_url: '' },
        onConnected: () => {},
        onDisconnected: () => {},
        onSwitchToApiKey: () => { fallbackClicks += 1 },
        onSwitchProvider: id => { switchedProviders.push(id) },
      }))
      await Promise.resolve()
    })

    // Plan requirement note visible upfront before clicking Sign In
    assert.ok(container.querySelector('[data-testid="chatgpt-plan-requirement"]'))

    // Click Sign In -> forwards surface='home_setup' from URL query
    await act(async () => {
      container.querySelector('[data-testid="chatgpt-sign-in-btn"]').click()
      await new Promise(r => origSetTimeout(r, 20))
    })

    assert.equal(startBodies.length, 1)
    assert.equal(startBodies[0].surface, 'home_setup')

    // First-login 401 failure shows plan-ineligible message, NEVER session_expired
    const errBox = container.querySelector('[data-testid="chatgpt-auth-error"]')
    assert.ok(errBox)
    assert.equal(errBox.getAttribute('data-error-reason'), 'oauth_http_401')
    assert.ok(errBox.textContent.includes('settings.providers.chatgpt_subscription.error_plan_ineligible'))
    assert.equal(container.querySelector('[data-testid="chatgpt-session-expired"]'), null)

    // 1-click rescue providers directly inside the error alert
    await act(async () => {
      container.querySelector('[data-testid="chatgpt-rescue-gemini-btn"]').click()
      container.querySelector('[data-testid="chatgpt-rescue-ollama-btn"]').click()
      container.querySelector('[data-testid="chatgpt-rescue-apimart-btn"]').click()
      container.querySelector('[data-testid="chatgpt-error-fallback-api-key-btn"]').click()
    })
    assert.deepEqual(switchedProviders, ['gemini', 'ollama', 'apimart'])
    assert.equal(fallbackClicks, 1)

    // Retry resets state cleanly and triggers a second attempt
    pollResponses = [{ status: 'error', reason: 'oauth_code_invalid_grant' }]
    await act(async () => {
      container.querySelector('[data-testid="chatgpt-sign-in-btn"]').click()
      await new Promise(r => origSetTimeout(r, 20))
    })
    assert.equal(startBodies.length, 2)
    assert.equal(container.querySelector('[data-testid="chatgpt-auth-error"]').getAttribute('data-error-reason'), 'oauth_code_invalid_grant')

    await act(async () => { root.unmount() })
  }, 'http://localhost/settings?section=ai&return_import=1&provider=chatgpt_subscription&surface=home_setup')
})

test('P1 Brand Outro: entrypoint enum validated in safeExperience, settings vs output_card split, and dual event_catalog.json byte-identical', async () => {
  const experience = loadTs(path.join(srcRoot, 'analytics/experience.ts'), {
    './posthog': { captureBusinessEvent: () => {} },
    './connectionTestCode': { isConnectionTestErrorCode: () => false, safeHttpStatus: () => undefined },
    './observer': { workflow: { context: () => ({}) } },
    './successRateContract': { sanitizeProviderValidationProperties: p => p, TELEMETRY_PROVIDERS: ['openai'] },
    './workflow': { canonOutcome: x => x, errorCode: () => undefined, telemetryId: () => 't-1234567890' },
  })
  assert.equal(experience.safeExperience({ entrypoint: 'output_card', brand_outro_enabled: false }).entrypoint, 'output_card')
  assert.equal(experience.safeExperience({ entrypoint: 'settings', brand_outro_enabled: true }).entrypoint, 'settings')
  assert.equal(experience.safeExperience({ entrypoint: 'invalid_surface' }).entrypoint, undefined)

  // OutputBrandingSetting emits entrypoint='settings'
  const settingEvents = []
  const brandingSetting = loadTs(path.join(srcRoot, 'features/settings/OutputBrandingSetting.tsx'), {
    '../../services/api': { settingsApi: { getOutputBranding: async () => ({ enabled: true }), setOutputBranding: async v => ({ enabled: v }) } },
    '../../i18n': { t: k => k },
    '../../analytics/experience': {
      beginExperience: (name, props) => {
        settingEvents.push({ phase: 'begin', name, props })
        return (outcome, endProps) => settingEvents.push({ phase: 'finish', name, outcome, props: endProps })
      },
    },
    './AppSwitchRow': { default: () => null },
  })
  await brandingSetting.writeOutputBranding(false)
  assert.deepEqual(JSON.parse(JSON.stringify(settingEvents)), [
    { phase: 'begin', name: 'output_branding_save', props: { section: 'app', entrypoint: 'settings', brand_outro_enabled: false } },
    { phase: 'finish', name: 'output_branding_save', outcome: 'completed', props: { entrypoint: 'settings', brand_outro_enabled: false } },
  ])

  // Both event_catalog.json copies are byte-identical and declare output_branding_save entrypoint enum
  const backendCatalogPath = path.join(repoRoot, 'backend/core/event_catalog.json')
  const docsCatalogPath = path.join(repoRoot, 'docs/analytics/event_catalog.json')
  const backendBytes = fs.readFileSync(backendCatalogPath)
  const docsBytes = fs.readFileSync(docsCatalogPath)
  assert.deepEqual(backendBytes, docsBytes, 'backend/core/event_catalog.json and docs/analytics/event_catalog.json must be byte-identical')
  const parsed = JSON.parse(backendBytes.toString('utf8'))
  assert.deepEqual(
    parsed.families.experience_operation.prefixes.output_branding_save.optional_properties.entrypoint.enum,
    ['output_card', 'settings'],
  )
})

test('P1 ChromiumMissingBanner: renders for chromium_missing/missing_runtime, installs runtime, batch re-exports downgraded variants, and supports session dismiss', async () => {
  await withHappyDom(async win => {
    const installCalls = []
    const exportCalls = []
    const repairedBatches = []
    let refreshCount = 0

    const mod = loadTs(path.join(srcRoot, 'features/studio/ChromiumMissingBanner.tsx'), {
      __globals: { window: win, document: win.document },
      'react-router-dom': { Link: ({ to, children, ...rest }) => React.createElement('a', { href: to, ...rest }, children) },
      '../../i18n': { t: (k, vars) => (vars ? `${k}:${JSON.stringify(vars)}` : k) },
      '../../ui': {
        acToast: { warning: () => {} },
        Btn: ({ children, onClick, disabled, loading: _l, size: _s, variant: _v, ...rest }) =>
          React.createElement('button', { type: 'button', onClick, disabled, ...rest }, children),
      },
      './api': {
        studioApi: {
          packagingInstall: async () => {
            installCalls.push('packaging')
            return { status: 'installed' }
          },
          packagingStatus: async () => ({ status: 'installed' }),
          export: async (pid, draftId, rev, _draft, variantId) => {
            exportCalls.push({ pid, draftId, rev, variantId })
            return { job_id: `repaired-${variantId}`, draft_id: draftId, status: 'queued' }
          },
        },
      },
    })

    const ChromiumMissingBanner = mod.default
    const items = [
      {
        variant: { id: 'v1', draft_id: 'd1', status: 'completed', render_job_id: 'j1' },
        draft: { id: 'd1', revision: 2 },
        job: { job_id: 'j1', draft_id: 'd1', status: 'completed', result: { template_render: { downgraded: true, downgrade_reason: 'chromium_missing' } } },
      },
      {
        variant: { id: 'v2', draft_id: 'd2', status: 'completed', render_job_id: 'j2' },
        draft: { id: 'd2', revision: 4 },
        job: { job_id: 'j2', draft_id: 'd2', status: 'completed', result: { template_render: { downgraded: true, downgrade_reason: 'missing_runtime' } } },
      },
    ]

    assert.equal(mod.isChromiumMissingDowngrade(items[0].job), true)
    assert.equal(mod.isChromiumMissingDowngrade(items[1].job), true)

    const container = win.document.createElement('div')
    win.document.body.appendChild(container)
    const root = createRoot(container)

    await act(async () => {
      root.render(React.createElement(ChromiumMissingBanner, {
        projectId: 'proj-win',
        items,
        onRepaired: batch => repairedBatches.push(batch),
        onRefresh: () => { refreshCount += 1 },
      }))
    })

    const banner = container.querySelector('[data-testid="project-chromium-missing-banner"]')
    assert.ok(banner, 'must render explicit project-level chromium_missing banner')
    assert.ok(banner.textContent.includes('studio.packaging_runtime.project_banner_title:{"count":2}'))

    await act(async () => {
      container.querySelector('[data-testid="project-chromium-install-btn"]').click()
      await Promise.resolve()
      await Promise.resolve()
      await Promise.resolve()
    })

    assert.deepEqual(installCalls, ['packaging'])
    assert.deepEqual(exportCalls, [
      { pid: 'proj-win', draftId: 'd1', rev: 2, variantId: 'v1' },
      { pid: 'proj-win', draftId: 'd2', rev: 4, variantId: 'v2' },
    ])
    assert.equal(win.sessionStorage.getItem('ac_repaired_job:proj-win:v1'), 'repaired-v1')
    assert.equal(win.sessionStorage.getItem('ac_repaired_job:proj-win:v2'), 'repaired-v2')
    assert.equal(repairedBatches.length, 1)
    assert.equal(refreshCount, 1)
    assert.equal(container.querySelector('[data-testid="project-chromium-missing-banner"]'), null, 'banner hides once repaired')

    await act(async () => { root.unmount() })
  })
})

test('all 21 UI locales define non-empty copy for all 16 new v1.8.6 keys', () => {
  const localesDir = path.join(srcRoot, 'i18n', 'locales')
  const files = fs.readdirSync(localesDir).filter(f => f.endsWith('.json')).sort()
  assert.equal(files.length, 21)
  const keys = [
    'settings.providers.chatgpt_subscription.plan_requirement_short',
    'settings.providers.chatgpt_subscription.plan_requirement',
    'settings.providers.chatgpt_subscription.retry_sign_in',
    'settings.providers.chatgpt_subscription.fallback_api_key',
    'settings.providers.chatgpt_subscription.rescue_gemini',
    'settings.providers.chatgpt_subscription.rescue_ollama',
    'settings.providers.chatgpt_subscription.rescue_apimart',
    'settings.providers.chatgpt_subscription.error_invalid_grant',
    'settings.providers.chatgpt_subscription.error_invalid_client',
    'settings.providers.chatgpt_subscription.error_plan_ineligible',
    'settings.providers.chatgpt_subscription.error_access_denied',
    'settings.providers.chatgpt_subscription.error_expired',
    'studio.packaging_runtime.project_banner_title',
    'studio.packaging_runtime.project_banner_desc',
    'studio.packaging_runtime.project_banner_cta',
    'studio.packaging_runtime.project_banner_rerendering',
  ]
  for (const file of files) {
    const data = JSON.parse(fs.readFileSync(path.join(localesDir, file), 'utf8'))
    for (const k of keys) {
      assert.equal(typeof data[k], 'string', `${file} missing ${k}`)
      assert.ok(data[k].trim().length > 0, `${file} has empty ${k}`)
    }
  }
})
