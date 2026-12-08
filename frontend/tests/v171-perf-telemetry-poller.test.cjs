const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { Window } = require('happy-dom')
const { loadTs } = require('./load-ts.cjs')

const ROOT = path.resolve(__dirname, '..')
const REPO = path.resolve(ROOT, '..')
const readSrc = (rel) => fs.readFileSync(path.join(ROOT, 'src', rel), 'utf8')
const EVENT_CATALOG = JSON.parse(fs.readFileSync(path.join(REPO, 'backend/core/event_catalog.json'), 'utf8'))

// ---------------------------------------------------------------------------
// 1. Bundle Diet + All 20 Locales (i18n/index.ts, main.tsx, App.tsx, posthog.ts)
// ---------------------------------------------------------------------------

test('i18n/index.ts lazy-loads all 20 locale JSONs without statically bundling them', () => {
  const src = readSrc('i18n/index.ts')
  // Must NOT statically import any locale JSON at top level
  assert.doesNotMatch(src, /^import\s+\w+\s+from\s+['"]\.\/locales\/[^'"]+\.json['"]/m)
  // Must dynamically import all 20 locale files
  const localeFiles = fs.readdirSync(path.join(ROOT, 'src/i18n/locales'))
    .filter((f) => f.endsWith('.json'))
    .map((f) => f.replace(/\.json$/, ''))
  assert.equal(localeFiles.length, 20)
  for (const lang of localeFiles) {
    assert.ok(
      src.includes(`./locales/${lang}.json`),
      `i18n/index.ts must provide a dynamic loader for locale ${lang}`,
    )
  }
  assert.match(src, /export\s+(?:async\s+)?function\s+ensureLocaleLoaded\b/)
  assert.match(src, /export\s+const\s+i18nReady\b/)
})

test('main.tsx dynamically loads AntD and Day.js locales for all 20 UI locales including the 7 previously missing ones', () => {
  const src = readSrc('main.tsx')
  // Must NOT statically import antd/locale/* or dayjs/locale/*
  assert.doesNotMatch(src, /^import\s+.+\s+from\s+['"]antd\/locale\//m)
  assert.doesNotMatch(src, /^import\s+['"]dayjs\/locale\//m)
  // Must cover all 7 previously missing locales in both AntD and Day.js loaders
  for (const antdLoc of ['it_IT', 'pl_PL', 'th_TH', 'nl_NL', 'uk_UA', 'hi_IN', 'ar_EG']) {
    assert.ok(src.includes(`antd/locale/${antdLoc}`), `main.tsx missing dynamic AntD locale ${antdLoc}`)
  }
  for (const dayjsLoc of ['it', 'pl', 'th', 'nl', 'uk', 'hi', 'ar']) {
    assert.ok(src.includes(`dayjs/locale/${dayjsLoc}`), `main.tsx missing dynamic Day.js locale ${dayjsLoc}`)
  }
  // Must hydrate i18nReady before mounting React
  assert.match(src, /i18nReady/)
})

test('App.tsx uses React.lazy + Suspense for heavy secondary routes', () => {
  const src = readSrc('App.tsx')
  assert.match(src, /Suspense/)
  assert.match(src, /lazy\(\(\)\s*=>\s*import\(['"]\.\/features\/studio\/StudioEditor['"]\)\)/)
  assert.match(src, /lazy\(\(\)\s*=>\s*import\(['"]\.\/pages\/PublishClipPage['"]\)\)/)
  assert.match(src, /lazy\(\(\)\s*=>\s*import\(['"]\.\/pages\/SettingsPage['"]\)\)/)
  assert.match(src, /lazy\(\(\)\s*=>\s*import\(['"]\.\/pages\/ProjectDetailPage['"]\)\)/)
})

test('posthog.ts does not dynamically import desktop/sentry (eliminates Rollup mixed static+dynamic warning)', () => {
  const posthogSrc = readSrc('analytics/posthog.ts')
  assert.doesNotMatch(posthogSrc, /import\(['"]\.\.\/desktop\/sentry['"]\)/)
  const mainSrc = readSrc('main.tsx')
  assert.match(mainSrc, /registerSentryUserSync/)
})

// ---------------------------------------------------------------------------
// 2. Desktop Relative /api/v1 Fetches & Ref-Counted Progress Poller
// ---------------------------------------------------------------------------

test('useSimpleProgressStore uses apiConfigManager.buildUrl, batches ref-counted project subscriptions, and checks stage === FAILED', async () => {
  const storeSrc = readSrc('stores/useSimpleProgressStore.ts')
  assert.doesNotMatch(storeSrc, /fetch\(\s*`\/api\/v1\//)
  assert.match(storeSrc, /apiConfigManager\.buildUrl/)

  const fetchedUrls = []
  const intervals = []
  const clearedIntervals = []
  let nextIntervalId = 1
  const fakeWindow = {
    setInterval(fn, ms) {
      const id = nextIntervalId++
      intervals.push({ id, fn, ms })
      return id
    },
    clearInterval(id) {
      clearedIntervals.push(id)
    },
  }
  const fakeZustand = {
    create(initializer) {
      let state
      const set = (partial) => {
        const next = typeof partial === 'function' ? partial(state) : partial
        state = { ...state, ...next }
      }
      const get = () => state
      state = initializer(set, get)
      const hook = (selector) => (typeof selector === 'function' ? selector(state) : state)
      hook.getState = get
      hook.setState = set
      return hook
    },
  }
  const fakeApiConfig = {
    isReady: () => true,
    buildUrl: (p) => `http://127.0.0.1:45678/api/v1${p.startsWith('/') ? p : `/${p}`}`,
  }
  const mod = loadTs(path.join(ROOT, 'src/stores/useSimpleProgressStore.ts'), {
    '../i18n': { t: (k) => k },
    zustand: fakeZustand,
    '../utils/apiConfig': { apiConfigManager: fakeApiConfig },
    __globals: {
      window: fakeWindow,
      clearInterval: fakeWindow.clearInterval,
      fetch: async (url) => {
        fetchedUrls.push(url)
        return {
          ok: true,
          json: async () => [
            { project_id: 'p1', stage: 'ANALYZE', percent: 40, message: 'Analyzing', ts: 1 },
            { project_id: 'p2', stage: 'FAILED', percent: 0, message: 'Network timeout', ts: 2 },
          ],
        }
      },
    },
  })

  // Structured stage === FAILED detection works regardless of locale/message language
  assert.equal(mod.isFailed('FAILED', 'Network timeout'), true)
  assert.equal(mod.isFailed('FAILED'), true)
  assert.equal(mod.isFailed('ANALYZE', 'Running'), false)

  // Ref-counted multi-card subscription: subscribing p1 and p2 keeps ONE coalesced poll timer
  const store = mod.useSimpleProgressStore.getState()
  assert.equal(typeof store.subscribeProject, 'function')
  const unsub1 = store.subscribeProject('p1', 5000)
  const unsub2 = store.subscribeProject('p2', 5000)
  await new Promise((r) => setImmediate(r))

  // Must hit absolute desktop URL, never relative /api/v1
  assert.ok(fetchedUrls.length >= 1)
  for (const url of fetchedUrls) {
    assert.ok(url.startsWith('http://127.0.0.1:45678/api/v1/simple-progress/snapshot?'), `Unexpected URL: ${url}`)
  }

  // Trigger interval tick: p2 reached FAILED (auto-dropped), p1 stays active
  const activeInterval = intervals[intervals.length - 1]
  fetchedUrls.length = 0
  await activeInterval.fn()
  assert.equal(fetchedUrls.length, 1)
  assert.ok(fetchedUrls[0].includes('project_ids=p1'))
  assert.ok(!fetchedUrls[0].includes('project_ids=p2'), 'Terminal FAILED project must stop polling')

  // Unsubscribing p1 clears timer cleanly
  unsub2()
  assert.equal(mod.useSimpleProgressStore.getState().isPolling, true)
  unsub1()
  assert.equal(mod.useSimpleProgressStore.getState().isPolling, false)
  assert.ok(clearedIntervals.includes(activeInterval.id))
})

test('UnifiedStatusBar does not put progress in polling useEffect deps and checks structured stage failure', () => {
  const src = readSrc('components/UnifiedStatusBar.tsx')
  assert.match(src, /subscribeProject/)
  assert.doesNotMatch(src, /\[status,\s*projectId,\s*isPolling,\s*startPolling,\s*stopPolling,\s*progress\]/)
  assert.match(src, /isFailed\(progress\.stage,\s*progress\.message\)/)
})

test('useTaskStatus uses apiConfigManager.buildUrl and useWebSocket derives URL from apiConfigManager', () => {
  const taskSrc = readSrc('hooks/useTaskStatus.ts')
  assert.doesNotMatch(taskSrc, /fetch\(\s*`\/api\/v1\//)
  assert.match(taskSrc, /apiConfigManager\.buildUrl/)

  const wsSrc = readSrc('hooks/useWebSocket.ts')
  assert.doesNotMatch(wsSrc, /ws:\/\/localhost:8000\/api\/v1\/ws\//)
  const wsMod = loadTs(path.join(ROOT, 'src/hooks/useWebSocket.ts'), {
    '../i18n': { t: (k) => k },
    react: require('react'),
    '../utils/apiConfig': {
      apiConfigManager: {
        getBaseUrl: () => 'http://127.0.0.1:51234/api/v1',
      },
    },
  })
  assert.equal(wsMod.buildWebSocketUrl('u1'), 'ws://127.0.0.1:51234/api/v1/ws/u1')
})

// ---------------------------------------------------------------------------
// 3. StudioEditor Re-Render Storm & Window Listener Leak Fixes
// ---------------------------------------------------------------------------

test('StudioEditor avoids render-time JSON.stringify, removes clipTime from keydown deps, cleans up pointercancel/unmount, and debounces localStorage', () => {
  const src = readSrc('features/studio/StudioEditor.tsx')
  // 1. No render-time isDraftDirty(state) JSON.stringify on every timeupdate
  assert.doesNotMatch(src, /\bisDraftDirty\(state\)/)
  assert.match(src, /saveStatus\s*!==\s*'saved'/)
  // 2. clipTimeRef used in keydown & splitAtPlayhead, clipTime NOT in keydown effect deps
  assert.match(src, /clipTimeRef/)
  const keydownBlock = src.slice(src.indexOf("window.addEventListener('keydown'"), src.indexOf("window.addEventListener('keydown'") + 400)
  assert.doesNotMatch(keydownBlock, /\bclipTime\b/)
  // 3. pointercancel + unmount cleanup for stage drag listeners
  assert.match(src, /pointercancel/)
  assert.match(src, /dragCleanupRef/)
  // 4. Debounced localStorage mirror (no direct synchronous setItem in every-edit effect)
  assert.match(src, /LOCAL_BACKUP_DEBOUNCE_MS|setTimeout\(\(\)\s*=>\s*\{[\s\S]{0,160}localStorage\.setItem/)
  // 5. Dirty draft wired into QuitGuard
  assert.match(src, /setQuitGuardSource/)
})

// ---------------------------------------------------------------------------
// 4. Telemetry Completeness: import_preview_shown & social_publish_finished
// ---------------------------------------------------------------------------

test('safeStudioProperties preserves all import_preview_shown required & enum properties from event_catalog.json', () => {
  const wf = loadTs(path.join(ROOT, 'src/analytics/workflow.ts'), { __globals: { Date, Math } })
  const def = EVENT_CATALOG.events.import_preview_shown
  assert.ok(def, 'import_preview_shown must exist in event_catalog.json')

  for (const route of EVENT_CATALOG.enums.import_preview_route) {
    for (const bucket of EVENT_CATALOG.enums.import_duration_bucket) {
      for (const hasSub of [true, false]) {
        const sanitized = wf.safeStudioProperties({
          route,
          duration_bucket: bucket,
          has_platform_subtitle: hasSub,
          secret_url: 'https://private.example/video',
        })
        assert.equal(sanitized.route, route, `route=${route} must survive safeStudioProperties`)
        assert.equal(sanitized.duration_bucket, bucket, `duration_bucket=${bucket} must survive safeStudioProperties`)
        assert.equal(sanitized.has_platform_subtitle, hasSub, `has_platform_subtitle=${hasSub} must survive safeStudioProperties`)
        assert.equal('secret_url' in sanitized, false, 'non-allowlisted property must still be stripped')
      }
    }
  }
})

test('socialPublishErrorCode classifies publish failures to allowlisted error_code values and PublishClipPage wires error_code', () => {
  const captured = []
  const wf = loadTs(path.join(ROOT, 'src/analytics/workflow.ts'), { __globals: { Date, Math } })
  const studio = loadTs(path.join(ROOT, 'src/analytics/studio.ts'), {
    './flags': { flagAssigned: () => false },
    './posthog': { captureBusinessEvent: (name, props) => { captured.push({ name, props }); return true } },
    './observer': { workflow: { generation: () => 1, active: () => true, list: () => [], context: () => ({}), rememberProject() {}, noteFirstClip() {}, observeStudio() {} } },
    './workflow': wf,
  })

  assert.equal(typeof studio.socialPublishErrorCode, 'function')
  assert.equal(studio.socialPublishErrorCode({ status: 'failed', error: 'HTTP 401 unauthorized cookie expired' }, { failed: true, results: [] }), 'authentication')
  assert.equal(studio.socialPublishErrorCode({ status: 'failed', error: 'HTTP 429 too many requests' }, { failed: true, results: [] }), 'rate_limited')
  assert.equal(studio.socialPublishErrorCode({ status: 'failed', error: 'Request timed out after 30s' }, { failed: true, results: [] }), 'timeout')
  assert.equal(studio.socialPublishErrorCode({ status: 'failed', error: 'HTTP 502 bad gateway' }, { failed: true, results: [] }), 'http_502')
  assert.equal(studio.socialPublishErrorCode({ status: 'failed', error: 'some opaque vendor error' }, { failed: true, results: [] }), 'unknown')

  studio.socialPublishObserved(1, {
    source_type: 'studio',
    gateway: 'bilibili',
    outcome: 'error',
    error_code: 'authentication',
  })
  assert.equal(captured.length, 1)
  assert.equal(captured[0].name, 'social_publish_finished')
  assert.equal(captured[0].props.error_code, 'authentication')

  const publishPageSrc = readSrc('pages/PublishClipPage.tsx')
  assert.match(publishPageSrc, /socialPublishErrorCode/)
  assert.match(publishPageSrc, /error_code/)
})

// ---------------------------------------------------------------------------
// 5. HomePage double-fetch, SettingsPage hidden poller, CrashBanner/apiConfig, QuitGuard
// ---------------------------------------------------------------------------

test('HomePage does not schedule a duplicate 1s setTimeout(loadProjects) on mount', () => {
  const src = readSrc('pages/HomePage.tsx')
  assert.doesNotMatch(src, /setTimeout\(\(\)\s*=>\s*\{\s*loadProjects\(\)\s*\},\s*1000\)/)
})

test('SettingsPage unmounts AIModelSettings when another tab is active (no hidden 15s background poller)', () => {
  const src = readSrc('pages/SettingsPage.tsx')
  assert.doesNotMatch(src, /<div\s+hidden=\{active\s*!==\s*'ai'\}>/)
  assert.match(src, /\{active\s*===\s*'ai'\s*&&/)
})

test('apiConfigManager resets isReady on backend-crashed and hydrates early boot crash state for BackendCrashBanner', async () => {
  const listeners = new Map()
  const statusResponse = { is_running: false, port: 0, pid: null, start_time: null, crashed: true, last_error: 'startup timeout' }
  let currentStatus = { ...statusResponse }

  const { apiConfigManager, isBackendCrashedStatus } = loadTs(path.join(ROOT, 'src/utils/apiConfig.ts'), {
    '@tauri-apps/api/event': {
      listen: async (event, cb) => {
        listeners.set(event, cb)
        return () => listeners.delete(event)
      },
    },
    '@tauri-apps/api/core': {
      invoke: async (cmd) => {
        assert.equal(cmd, 'get_service_status')
        return currentStatus
      },
    },
    __globals: { window: { __TAURI_INTERNALS__: {} } },
  })

  await new Promise((r) => setImmediate(r))
  assert.equal(typeof isBackendCrashedStatus, 'function')
  assert.equal(isBackendCrashedStatus(statusResponse), true)
  assert.equal(apiConfigManager.isCrashed(), true)
  assert.equal(apiConfigManager.isReady(), false)

  // Backend starts -> ready=true, crashed=false
  listeners.get('backend-started')?.({ payload: { is_running: true, port: 43210 } })
  assert.equal(apiConfigManager.isReady(), true)
  assert.equal(apiConfigManager.isCrashed(), false)
  assert.equal(apiConfigManager.getBaseUrl(), 'http://127.0.0.1:43210/api/v1')

  // Backend crashes later -> isReady resets to false, crashed becomes true
  listeners.get('backend-crashed')?.({ payload: { error: 'exited unexpectedly' } })
  assert.equal(apiConfigManager.isReady(), false)
  assert.equal(apiConfigManager.isCrashed(), true)

  // BackendCrashBanner hydrates from apiConfigManager on mount
  const bannerSrc = readSrc('desktop/BackendCrashBanner.tsx')
  assert.match(bannerSrc, /apiConfigManager/)
  assert.match(bannerSrc, /syncServiceStatus/)
})

test('QuitGuard protects dirty Studio drafts and active batchSession beforeunload uploads', () => {
  const win = new Window()
  try {
    const quitGuard = loadTs(path.join(ROOT, 'src/features/studio/quitGuard.tsx'), {
      react: require('react'),
      'react-i18next': { useTranslation() {} },
      '../../analytics/posthog': { captureBusinessEvent() {} },
      '../../analytics/workflow': { safeStudioProperties: (v) => v },
      '../../utils/desktopMode': { isDesktopMode: async () => false },
      '../../store/useProjectStore': { useProjectStore: Object.assign(() => [], { getState: () => ({ projects: [] }) }) },
      '../../ui': { Btn: () => null, Dialog: () => null },
      '../../i18n': { t: (k) => k },
      './keepAwake': loadTs(path.join(ROOT, 'src/features/studio/keepAwake.ts')),
      __globals: { window: win, Event: win.Event },
    })

    // 1. Registered dirty Studio draft blocks silent quit
    assert.equal(typeof quitGuard.setQuitGuardSource, 'function')
    quitGuard.__resetQuitGuardSourcesForTests()
    assert.equal(quitGuard.runningCount([], new Map()), 0)
    quitGuard.setQuitGuardSource('studio-draft:p1:d1', true)
    assert.equal(quitGuard.runningCount([], new Map(), { extraSources: quitGuard.getQuitGuardSources() }), 1)
    quitGuard.setQuitGuardSource('studio-draft:p1:d1', false)
    assert.equal(quitGuard.runningCount([], new Map(), { extraSources: quitGuard.getQuitGuardSources() }), 0)

    // 2. Active batchSession items block silent quit
    assert.equal(
      quitGuard.runningCount([], new Map(), { batchItems: [{ status: 'uploading' }, { status: 'done' }] }),
      1,
    )

    // 3. Synthetic beforeunload probe detects active BatchVideoImport beforeunload guard
    assert.equal(quitGuard.probeBeforeUnloadGuard(), false)
    const listener = (e) => { e.preventDefault() }
    win.addEventListener('beforeunload', listener)
    assert.equal(quitGuard.probeBeforeUnloadGuard(), true)
    assert.equal(quitGuard.runningCount([], new Map(), { hasBeforeUnloadGuard: true }), 1)
    win.removeEventListener('beforeunload', listener)
    assert.equal(quitGuard.probeBeforeUnloadGuard(), false)
  } finally {
    win.close()
  }
})
