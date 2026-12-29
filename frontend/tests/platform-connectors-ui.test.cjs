const { test, before, after, afterEach } = require('node:test')
const assert = require('node:assert/strict')
const path = require('node:path')
const React = require('react')
const { loadTs } = require('./load-ts.cjs')

const src = file => path.resolve(__dirname, '../src', file)
let browser, ui, root, host

before(async () => {
  const { Window } = await import('happy-dom')
  browser = new Window()
  global.window = browser
  global.document = browser.document
  if (!global.navigator) global.navigator = browser.navigator
  global.IS_REACT_ACT_ENVIRONMENT = true
  ui = loadTs(src('ui/index.tsx'), {
    __globals: { document: browser.document, window: browser },
    react: { ...React, default: React },
    'react-dom': require('react-dom'),
    antd: { ConfigProvider: ({ children }) => children },
    './ac.css': {},
  })
})

afterEach(() => {
  if (root) React.act(() => root.unmount())
  host?.remove()
  root = null
})

after(() => {
  if (global.navigator === browser.navigator) delete global.navigator
  browser.close()
  delete global.IS_REACT_ACT_ENVIRONMENT
  delete global.document
  delete global.window
})

function makeOverview({ bili = false, bsky = false, zernio = [], up = [] } = {}) {
  const overseasList = ['youtube', 'tiktok', 'instagram', 'x', 'linkedin', 'threads']
  const platforms = [
    { platform: 'bilibili', strategy_ids: ['bilibili'], mode: 'direct', connected: bili, gateway: bili ? 'bilibili' : null, account_label: bili ? '小舟UP' : '', needs_reconnect: false, creator_upload_url: null },
    { platform: 'bluesky', strategy_ids: ['bluesky'], mode: 'direct', connected: bsky, gateway: bsky ? 'bluesky' : null, account_label: bsky ? '@alice.bsky.social' : '', needs_reconnect: false, creator_upload_url: null },
    ...overseasList.map(p => ({
      platform: p,
      strategy_ids: p === 'youtube' ? ['youtube_shorts', 'youtube_long'] : p === 'instagram' ? ['instagram_reels'] : [p],
      mode: 'overseas_gateway',
      connected: zernio.includes(p) || up.includes(p),
      gateway: zernio.includes(p) ? 'zernio' : (up.includes(p) ? 'upload_post' : null),
      account_label: zernio.includes(p) ? `Z-${p}` : (up.includes(p) ? 'up-main' : ''),
      needs_reconnect: false,
      creator_upload_url: null,
    })),
    { platform: 'douyin', strategy_ids: ['douyin'], mode: 'local_launcher', connected: true, gateway: 'local_launcher', account_label: '', needs_reconnect: false, creator_upload_url: 'https://creator.douyin.com/creator-micro/content/upload' },
    { platform: 'xiaohongshu', strategy_ids: ['xiaohongshu'], mode: 'local_launcher', connected: true, gateway: 'local_launcher', account_label: '', needs_reconnect: false, creator_upload_url: 'https://creator.xiaohongshu.com/publish/publish' },
    { platform: 'wechat_channels', strategy_ids: ['wechat_channels'], mode: 'local_launcher', connected: true, gateway: 'local_launcher', account_label: '', needs_reconnect: false, creator_upload_url: 'https://channels.weixin.qq.com/platform/post/create' },
    { platform: 'kuaishou', strategy_ids: ['kuaishou'], mode: 'local_launcher', connected: true, gateway: 'local_launcher', account_label: '', needs_reconnect: false, creator_upload_url: 'https://cp.kuaishou.com/article/publish/video' },
  ]
  const authorized = platforms.filter(p => p.mode !== 'local_launcher' && p.connected)
  return {
    connected_count: authorized.length,
    connected_strategy_ids: [...new Set(authorized.flatMap(p => p.strategy_ids))],
    overseas_preferred: up.length && !zernio.length ? 'upload_post' : 'zernio',
    platforms,
    channels: {
      bilibili: { configured: bili, source: bili ? 'file' : 'none', nickname: bili ? '小舟UP' : '', uid: bili ? '7' : '', partitions: [{ tid: 21, name: '生活 · 日常' }] },
      bluesky: { configured: bsky, source: bsky ? 'file' : 'none', handle: bsky ? 'alice.bsky.social' : '', did: bsky ? 'did:plc:1' : '', pds_url: 'https://bsky.social' },
      zernio: { configured: zernio.length > 0, source: zernio.length ? 'file' : 'none', api_key_masked: zernio.length ? 'sk_l…1234' : '', accounts: [], connected_platforms: zernio, reconnect_platforms: [] },
      upload_post: { configured: up.length > 0, source: up.length ? 'file' : 'none', api_key_masked: up.length ? 'up_k…9999' : '', user: up.length ? 'up-main' : '', profiles: up.length ? [{ username: 'up-main', connected_platforms: up, reconnect_platforms: [] }] : [], connected_platforms: up, reconnect_platforms: [] },
    },
  }
}

test('PlatformPicker shows locale-aware 6 primary platforms, auto-expands on folded selection, and displays green dots + connectors trigger', async () => {
  const overview = makeOverview({ bili: true, zernio: ['youtube', 'tiktok'] })
  const { default: PlatformPicker } = loadTs(src('features/studio/PlatformPicker.tsx'), {
    'react-i18next': { useTranslation() {} },
    '../../i18n': { default: { language: 'en' }, t: (k, v) => v?.count !== undefined ? `${k}:${v.count}` : k },
    '../../publish/PlatformConnectors': { PlatformConnectorsDialog: ({ open }) => open ? React.createElement('div', { 'data-testid': 'connectors-modal' }, 'open') : null },
    '../../publish/connectorsApi': {
      connectorsApi: { getOverview: async () => overview },
      onConnectorsChanged: () => () => {},
    },
    './api': { studioApi: { platformStrategies: async () => ({ strategies: [] }) } },
    './platformLabel': { platformLabel: id => id },
  })
  host = document.body.appendChild(document.createElement('div'))
  root = require('react-dom/client').createRoot(host)
  await React.act(async () => root.render(React.createElement(PlatformPicker, { value: ['tiktok'], onChange: () => {} })))

  // Overseas locale default 6 (grouped: 16:9 landscape then 9:16 portrait)
  const labels = [...host.querySelectorAll('.studio-platform-option b')].map(el => el.textContent)
  assert.deepEqual(labels, ['youtube_long', 'x', 'linkedin', 'tiktok', 'youtube_shorts', 'instagram_reels'])
  // Connected count trigger shows 3 (Bilibili + YouTube + TikTok)
  const trigger = host.querySelector('.studio-connectors-trigger')
  assert.ok(trigger && trigger.textContent.includes('publish.connectors.trigger_connected:3'))
  // Green dots appear on connected visible platforms (tiktok, youtube_shorts, youtube_long)
  assert.equal(host.querySelectorAll('.studio-platform-conn-dot').length, 3)

  // Clicking Connectors trigger opens modal
  await React.act(async () => trigger.click())
  assert.ok(host.querySelector('[data-testid="connectors-modal"]'))

  // Re-render with a folded platform selected ('bluesky') -> auto-expands to all 13
  await React.act(async () => root.render(React.createElement(PlatformPicker, { value: ['bluesky'], onChange: () => {} })))
  assert.equal(host.querySelectorAll('.studio-platform-option b').length, 13)
})

test('PlatformConnectors authorizes Zernio once and lights up multiple overseas platform cards simultaneously', async () => {
  let zernioLinked = []
  const successes = []
  const { PlatformConnectors } = loadTs(src('publish/PlatformConnectors.tsx'), {
    '../i18n': { default: { language: 'zh' }, t: (k, v) => v?.count !== undefined ? `${k}:${v.count}` : (v?.platform ? `${k}:${v.platform}` : k) },
    'react-i18next': { useTranslation() {} },
    '../ui/toast': { acToast: { success: msg => successes.push(msg) } },
    '../ui': ui,
    '../utils/externalLinks': { openExternalLink: () => {} },
    './guide': { publishGuideHref: () => 'https://example.com' },
    './connectors.css': {},
    './connectorsApi': {
      connectorsApi: {
        getOverview: async () => makeOverview({ zernio: zernioLinked }),
        saveZernioConfig: async (apiKey) => {
          assert.equal(apiKey, 'sk_live_demo')
          zernioLinked = ['youtube', 'tiktok']
          return { ok: true, configured: true, source: 'file', api_key_masked: 'sk_l…demo', accounts: [], connected_platforms: zernioLinked, reconnect_platforms: [] }
        },
      },
      onConnectorsChanged: () => () => {},
      notifyConnectorsChanged: () => {},
    },
    './uploadPostApi': { uploadPostApi: {} },
    './bilibiliApi': { bilibiliApi: {} },
  })
  host = document.body.appendChild(document.createElement('div'))
  root = require('react-dom/client').createRoot(host)
  await React.act(async () => root.render(React.createElement(PlatformConnectors, { variant: 'modal' })))

  // Domestic 4 cards always lit as local_launcher
  assert.equal(host.querySelectorAll('.ac-connector-card.is-local').length, 4)
  assert.equal(host.querySelectorAll('.ac-connector-card.is-connected').length, 0)

  // Click Connect on TikTok card -> opens unified overseas auth dialog with Zernio recommended
  const ttCard = host.querySelector('[data-platform="tiktok"]')
  await React.act(async () => ttCard.querySelector('button').click())
  const keyInput = document.body.querySelector('input[name="zernio-api-key"]')
  assert.ok(keyInput, 'expected Zernio API key input in overseas auth dialog')
  await React.act(async () => {
    Object.getOwnPropertyDescriptor(browser.HTMLInputElement.prototype, 'value').set.call(keyInput, 'sk_live_demo')
    keyInput.dispatchEvent(new browser.Event('input', { bubbles: true }))
  })
  const saveBtn = [...document.body.querySelectorAll('.ac-auth-dialog button')].find(b => b.textContent.includes('保存并校验'))
  await React.act(async () => saveBtn.click())

  // Both YouTube and TikTok cards light up simultaneously!
  assert.equal(host.querySelectorAll('.ac-connector-card.is-connected').length, 2)
  assert.ok(host.querySelector('[data-platform="youtube"]').classList.contains('is-connected'))
  assert.ok(host.querySelector('[data-platform="tiktok"]').classList.contains('is-connected'))
  assert.ok(successes.some(m => m.includes('publish.connectors.zernio_connected_count:2')))
})

test('PublishClipPage authorizes an unconnected platform in place without navigating to /settings and publishes via Zernio + Bluesky', async () => {
  const navigated = []
  const zernioStarts = []
  const bskyStarts = []
  let authTargetSeen = null
  let triggerAuthorized = null
  let currentOverview = makeOverview({ zernio: ['youtube'] })

  const { PublishClip } = loadTs(src('pages/PublishClipPage.tsx'), {
    '../services/api': { projectApi: {
      getProject: async () => ({ id: 'p1' }),
      getClips: async () => [{ id: 'c1', project_id: 'p1', title: 'Clip 1' }],
      getClipVideoUrl: () => 'data:video/mp4;base64,',
    } },
    '../analytics/studio': { socialPublishObserved: () => {}, socialPublishOutcome: () => 'success' },
    '../analytics/observer': { workflow: { generation: () => 1, active: () => false, context: () => ({}) } },
    '../i18n': { default: { language: 'zh' }, t: key => key },
    'react-i18next': { useTranslation() {} },
    'react-router-dom': { useNavigate: () => (to) => navigated.push(to) },
    antd: {
      Select: ({ value, onChange, options = [], ...rest }) => React.createElement(
        'select',
        { value, onChange: (e) => onChange?.(e.target.value), 'aria-label': rest['aria-label'] },
        options.map(o => React.createElement('option', { key: o.value, value: o.value }, o.label)),
      ),
    },
    '../ui': ui,
    './publish-clip.css': {},
    '../features/studio/api': {},
    '../utils/externalLinks': {},
    '../publish/coverApi': { coverApi: { get: async () => ({ ok: true, platform: 'bilibili', url: 'data:image/png;base64,' }) } },
    '../publish/bilibiliApi': { DEFAULT_BILIBILI_PARTITIONS: [{ tid: 21, name: '生活 · 日常' }], bilibiliApi: {} },
    '../publish/uploadPostApi': { uploadPostApi: {} },
    '../publish/connectorsApi': { connectorsApi: {
      getOverview: async () => currentOverview,
      startZernio: async (_p, _c, body) => { zernioStarts.push(body); return { ok: true, job_id: 'zj-1', status: 'queued' } },
      zernioJob: async () => ({ job_id: 'zj-1', status: 'completed', results: [{ platform: 'youtube', success: true, status: 'completed', url: 'https://youtu.be/abc' }] }),
      startBluesky: async (_p, _c, body) => { bskyStarts.push(body); return { ok: true, job_id: 'bj-1', status: 'queued' } },
      blueskyJob: async () => ({ job_id: 'bj-1', status: 'completed', results: [{ platform: 'bluesky', success: true, status: 'completed', url: 'https://bsky.app/profile/alice.bsky.social/post/1' }] }),
    } },
    '../publish/PlatformConnectors': {
      PlatformAuthDialog: ({ open, platform, onAuthorized, onClose }) => {
        if (open) {
          authTargetSeen = platform
          triggerAuthorized = () => {
            currentOverview = makeOverview({ zernio: ['youtube'], bsky: true })
            onAuthorized('bluesky', currentOverview)
            onClose()
          }
        }
        return null
      },
      PlatformConnectorsDialog: () => null,
    },
  })

  const origSetTimeout = global.setTimeout
  global.setTimeout = (fn) => origSetTimeout(fn, 0)
  try {
    host = document.body.appendChild(document.createElement('div'))
    root = require('react-dom/client').createRoot(host)
    await React.act(async () => root.render(React.createElement(PublishClip, { projectId: 'p1', clipId: 'c1', search: '' })))

    // Click unconnected '+ Bluesky' pill -> opens in-place auth dialog instead of navigating away
    const bskyPill = [...host.querySelectorAll('button')].find(b => b.textContent.includes('Bluesky'))
    assert.ok(bskyPill)
    await React.act(async () => bskyPill.click())
    assert.equal(authTargetSeen, 'bluesky')
    assert.deepEqual(navigated, [])

    // Complete in-place authorization -> stays on page and auto-selects Bluesky alongside YouTube
    await React.act(async () => triggerAuthorized())
    assert.deepEqual(navigated, [])

    // Default visibility is 'private'; Bluesky requires explicit 'public' visibility
    const publishBtn = [...host.querySelectorAll('button')].find(b => b.textContent === '开始发布')
    await React.act(async () => publishBtn.click())
    assert.equal(bskyStarts.length, 0)
    assert.match(host.textContent, /publish\.connectors\.public_only_hint/)

    // Switch visibility to '公开' -> now both Zernio (YouTube) and Bluesky publish cleanly
    const publicBtn = [...host.querySelectorAll('button')].find(b => b.textContent === '公开')
    await React.act(async () => publicBtn.click())
    await React.act(async () => {
      publishBtn.click()
      await new Promise(resolve => origSetTimeout(resolve, 30))
    })
    assert.equal(zernioStarts.length, 1)
    assert.deepEqual(Array.from(zernioStarts[0].platforms), ['youtube'])
    assert.equal(bskyStarts.length, 1)
    assert.equal(bskyStarts[0].visibility, 'public')
  } finally {
    global.setTimeout = origSetTimeout
  }
})

test('PlatformConnectors renders native SVG brand logos for all 12 platforms', async () => {
  const { PlatformConnectors } = loadTs(src('publish/PlatformConnectors.tsx'), {
    '../i18n': { default: { language: 'zh' }, t: key => key },
    'react-i18next': { useTranslation() {} },
    '../ui/toast': { acToast: { success() {}, error() {} } },
    '../ui': ui,
    '../utils/externalLinks': { openExternalLink: async () => {} },
    './guide': { publishGuideHref: () => 'https://example.com/guide' },
    './bilibiliApi': { bilibiliApi: {} },
    './uploadPostApi': { uploadPostApi: {} },
    './connectors.css': {},
    './connectorsApi': {
      connectorsApi: { getOverview: async () => makeOverview() },
      notifyConnectorsChanged: () => {},
      onConnectorsChanged: () => () => {},
    },
  })

  host = document.body.appendChild(document.createElement('div'))
  root = require('react-dom/client').createRoot(host)
  await React.act(async () => root.render(React.createElement(PlatformConnectors, { variant: 'modal' })))

  const cards = host.querySelectorAll('.ac-connector-card')
  assert.equal(cards.length, 12)
  for (const card of cards) {
    const svg = card.querySelector('.ac-platform-logo svg')
    assert.ok(svg, `Expected native SVG logo on platform card ${card.getAttribute('data-platform')}`)
  }
})

test('PlatformAuthDialog shows peer Zernio and Upload-Post tabs and defaults to Upload-Post when only Upload-Post is configured', async () => {
  const savedUpCalls = []
  const { PlatformAuthDialog } = loadTs(src('publish/PlatformConnectors.tsx'), {
    '../i18n': { default: { language: 'zh' }, t: key => key },
    'react-i18next': { useTranslation() {} },
    '../ui/toast': { acToast: { success() {}, error() {} } },
    '../ui': ui,
    '../utils/externalLinks': { openExternalLink: async () => {} },
    './guide': { publishGuideHref: () => 'https://example.com/guide' },
    './bilibiliApi': { bilibiliApi: {} },
    './uploadPostApi': {
      uploadPostApi: {
        saveConfig: async (body) => {
          savedUpCalls.push(body)
          return { ok: true, account: { email: 'demo@upload-post.com' } }
        },
      },
    },
    './connectors.css': {},
    './connectorsApi': {
      connectorsApi: { getOverview: async () => makeOverview() },
      notifyConnectorsChanged: () => {},
      onConnectorsChanged: () => () => {},
    },
  })

  // Case 1: neither configured -> defaults to Zernio, peer Upload-Post tab available (no <details> hiding it)
  host = document.body.appendChild(document.createElement('div'))
  root = require('react-dom/client').createRoot(host)
  await React.act(async () => root.render(
    React.createElement(PlatformAuthDialog, {
      open: true,
      platform: 'overseas',
      overview: makeOverview(),
      onClose: () => {},
    }),
  ))
  assert.equal(document.body.querySelectorAll('details').length, 0)
  assert.ok(document.body.querySelector('#ac-zernio-key'))
  assert.equal(document.body.querySelector('#ac-up-key'), null)

  // Switch to Upload-Post tab -> shows Upload-Post key input and saves
  const upTab = [...document.body.querySelectorAll('button')].find(b => b.textContent.includes('Upload-Post'))
  assert.ok(upTab)
  await React.act(async () => upTab.click())
  const upInput = document.body.querySelector('#ac-up-key')
  assert.ok(upInput)
  assert.equal(document.body.querySelector('#ac-zernio-key'), null)
  const setVal = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set
  await React.act(async () => {
    setVal.call(upInput, 'up_live_peer_tab_key')
    upInput.dispatchEvent(new window.Event('input', { bubbles: true }))
  })
  const saveBtn = [...document.body.querySelectorAll('button')].find(b => b.textContent === '保存并校验')
  await React.act(async () => saveBtn.click())
  assert.equal(savedUpCalls.length, 1)
  assert.equal(savedUpCalls[0].api_key, 'up_live_peer_tab_key')

  // Case 2: only Upload-Post configured -> defaults directly to Upload-Post tab
  const upOnly = makeOverview()
  upOnly.channels.upload_post.configured = true
  upOnly.channels.upload_post.api_key_masked = 'up_***123'
  await React.act(async () => root.render(
    React.createElement(PlatformAuthDialog, {
      open: false,
      platform: null,
      overview: upOnly,
      onClose: () => {},
    }),
  ))
  await React.act(async () => root.render(
    React.createElement(PlatformAuthDialog, {
      open: true,
      platform: 'youtube',
      overview: upOnly,
      onClose: () => {},
    }),
  ))
  assert.ok(document.body.querySelector('#ac-up-key'))
  assert.equal(document.body.querySelector('#ac-zernio-key'), null)
})
