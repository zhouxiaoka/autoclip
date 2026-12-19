'use strict'

const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { loadTs } = require('./load-ts.cjs')

const root = path.resolve(__dirname, '..')
const repoRoot = path.resolve(root, '..')
const src = path.join(root, 'src')

test('deepLinkRouter: parses autoclip://style/<id>, autoclip://wrapped, and query params with strict slug validation', () => {
  const router = loadTs(path.join(src, 'features/studio/deepLinkRouter.ts'), {}, path.join(src, 'features/studio'))

  assert.deepEqual({ ...router.parseAppDeepLink('autoclip://style/depth_billboard') }, {
    kind: 'style',
    templateId: 'depth_billboard',
    source: 'protocol',
  })
  assert.deepEqual({ ...router.parseAppDeepLink('autoclip://wrapped') }, {
    kind: 'wrapped',
    source: 'protocol',
  })
  assert.deepEqual({ ...router.parseAppDeepLink('autoclip://wrapped/') }, {
    kind: 'wrapped',
    source: 'protocol',
  })

  // Strict slug validation rejects traversal, nested paths, invalid schemes, and injection
  assert.equal(router.parseAppDeepLink('autoclip://style/../etc/passwd'), null)
  assert.equal(router.parseAppDeepLink('autoclip://style/a/b'), null)
  assert.equal(router.parseAppDeepLink('autoclip://style/has%20space'), null)
  assert.equal(router.parseAppDeepLink('autoclip://style/123bad'), null)
  assert.equal(router.parseAppDeepLink('https://autoclip.tv/style/editorial'), null)
  assert.equal(router.parseAppDeepLink('autoclip://unknown/foo'), null)

  // Dev/E2E query param parsing
  assert.deepEqual({ ...router.parseQueryDeepLink('?deeplink_style=magazine_issue', '') }, {
    kind: 'style',
    templateId: 'magazine_issue',
    source: 'query',
  })
  assert.deepEqual({ ...router.parseQueryDeepLink('', '#/?deeplink_wrapped=1') }, {
    kind: 'wrapped',
    source: 'query',
  })
  assert.equal(router.parseQueryDeepLink('?deeplink_style=../bad', ''), null)
})

test('K-Factor telemetry contracts: share_card_exported and deeplink_style_activated exist in inventory, catalog, and studio producer', () => {
  const inventory = JSON.parse(fs.readFileSync(path.join(repoRoot, 'docs/analytics/event_inventory.json'), 'utf8'))
  const catalog = JSON.parse(fs.readFileSync(path.join(repoRoot, 'docs/analytics/event_catalog.json'), 'utf8'))
  const studioTs = fs.readFileSync(path.join(src, 'analytics/studio.ts'), 'utf8')

  assert.ok(inventory.events.share_card_exported, 'share_card_exported registered in event_inventory.json')
  assert.ok(inventory.events.deeplink_style_activated, 'deeplink_style_activated registered in event_inventory.json')
  assert.ok(catalog.events.share_card_exported, 'share_card_exported registered in event_catalog.json')
  assert.ok(catalog.events.deeplink_style_activated, 'deeplink_style_activated registered in event_catalog.json')
  assert.deepEqual(catalog.enums.share_card_kind, ['clip_card_png', 'clip_card_mp4', 'wrapped_link', 'wrapped_png', 'comment_copy'])
  assert.deepEqual(catalog.enums.deeplink_source, ['protocol', 'query'])
  assert.match(studioTs, /export function trackShareCardExported/)
  assert.match(studioTs, /export function trackDeeplinkStyleActivated/)
})

test('All 21 UI locales carry deeplink toast keys with intact placeholders', () => {
  const localesDir = path.join(src, 'i18n/locales')
  const files = fs.readdirSync(localesDir).filter(f => f.endsWith('.json'))
  assert.equal(files.length, 21)
  for (const file of files) {
    const json = JSON.parse(fs.readFileSync(path.join(localesDir, file), 'utf8'))
    for (const key of ['deeplink.style_applied', 'deeplink.style_installed', 'deeplink.style_failed']) {
      assert.ok(typeof json[key] === 'string' && json[key].trim().length > 0, `${file} missing ${key}`)
      if (key !== 'deeplink.style_failed') {
        assert.match(json[key], /\{\{name\}\}/, `${file} missing {{name}} in ${key}`)
      }
    }
  }
})

test('ensureTemplateInstalled waits for cold-start sidecar, sends X-AutoClip-Token, and retries once on transient failure', async () => {
  const waitCalls = []
  const fetchCalls = []
  let attempt = 0
  const mod = loadTs(path.join(src, 'features/studio/templateCatalogClient.ts'), {
    '../../i18n': { getLocale: () => 'zh' },
    '../../utils/apiConfig': {
      buildApiUrl: (p) => `http://127.0.0.1:8000/api/v1${p}`,
      isApiReady: () => false,
      waitForApiReady: async (ms) => { waitCalls.push(ms) },
    },
    '../../services/apiToken': {
      apiTokenHeaders: () => ({ 'X-AutoClip-Token': 'cold-start-secret' }),
    },
    './editingStyle': { HTML_TEMPLATE_CHOICES: ['editorial'] },
    __globals: {
      window: { __TAURI_INTERNALS__: {} },
      fetch: async (url, init) => {
        attempt += 1
        fetchCalls.push({ url, headers: init?.headers || {} })
        if (attempt === 1) {
          throw new Error('ECONNREFUSED')
        }
        return {
          ok: true,
          status: 200,
          json: async () => ({
            id: 'depth_billboard',
            status: 'installed',
            auto_installed: true,
            name: { zh: '景深海报', en: 'Depth Billboard' },
          }),
        }
      },
    },
  })

  const result = await mod.ensureTemplateInstalled('depth_billboard', { retryBackoffMs: 1 })
  assert.equal(result.id, 'depth_billboard')
  assert.equal(result.auto_installed, true)
  assert.equal(waitCalls[0], 15000)
  assert.ok(fetchCalls.length >= 2)
  assert.equal(fetchCalls[0].headers['X-AutoClip-Token'], 'cold-start-secret')
  assert.equal(fetchCalls[1].headers['X-AutoClip-Token'], 'cold-start-secret')
})

test('Cold-start Deep-Link deduplication and Rust PendingDeepLinks buffer contract', () => {
  const hostSrc = fs.readFileSync(path.join(src, 'features/studio/DeepLinkHost.tsx'), 'utf8')
  const onOpenIdx = hostSrc.indexOf('await onOpenUrl(')
  const getCurrentIdx = hostSrc.indexOf('await getCurrent()')
  assert.ok(onOpenIdx > 0 && getCurrentIdx > onOpenIdx, 'onOpenUrl must be registered before getCurrent()')
  assert.match(hostSrc, /take_pending_deep_links/)
  assert.match(hostSrc, /claimColdStartDeepLinkUrl/)

  const libRs = fs.readFileSync(path.join(root, '..', 'src-tauri/src/lib.rs'), 'utf8')
  assert.match(libRs, /struct PendingDeepLinks/)
  assert.match(libRs, /fn take_pending_deep_links/)
  assert.match(libRs, /\.manage\(PendingDeepLinks::new\(\)\)/)
})
