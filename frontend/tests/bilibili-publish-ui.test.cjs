const { test, before, after, afterEach } = require('node:test')
const assert = require('node:assert/strict')
const path = require('node:path')
const React = require('react')
const { loadTs } = require('./load-ts.cjs')

const src = file => path.resolve(__dirname, '../src', file)
let browser, ui, root, host
const antdStub = {
  Select: ({ value, onChange, options = [], disabled, ...rest }) => React.createElement(
    'select',
    { value, disabled, onChange: (e) => onChange?.(e.target.value), 'aria-label': rest['aria-label'] },
    options.map(o => React.createElement('option', { key: o.value, value: o.value }, o.label)),
  ),
}

before(async () => {
  const { Window } = await import('happy-dom')
  browser = new Window()
  global.window = browser
  global.document = browser.document
  if (!global.navigator) global.navigator = browser.navigator
  global.IS_REACT_ACT_ENVIRONMENT = true
  ui = loadTs(src('ui/index.tsx'), { __globals: { document: browser.document, window: browser }, react: { ...React, default: React }, 'react-dom': require('react-dom'), antd: { ConfigProvider: ({ children }) => children }, './ac.css': {} })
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

const findButton = text => [...host.querySelectorAll('button')].find(node => node.textContent.includes(text))

test('PlatformPicker offline fallback includes instagram_reels when expanded and defaults to 6 platforms', async () => {
  const { default: PlatformPicker } = loadTs(src('features/studio/PlatformPicker.tsx'), {
    'react-i18next': { useTranslation() {} },
    '../../i18n': { default: { language: 'zh' }, t: key => key },
    '../../publish/PlatformConnectors': { PlatformConnectorsDialog: () => null },
    '../../publish/connectorsApi': {
      connectorsApi: { getOverview: async () => { throw new Error('offline') } },
      onConnectorsChanged: () => () => {},
    },
    './api': { studioApi: { platformStrategies: async () => { throw new Error('offline') } } },
    './platformLabel': { platformLabel: id => id },
  })
  host = document.body.appendChild(document.createElement('div'))
  root = require('react-dom/client').createRoot(host)
  await React.act(async () => root.render(React.createElement(PlatformPicker, { value: ['douyin'], onChange: () => {} })))
  assert.equal(host.querySelectorAll('.studio-platform-option b').length, 6)
  await React.act(async () => host.querySelector('.studio-platform-more-btn').click())
  const labels = [...host.querySelectorAll('.studio-platform-option b')].map(el => el.textContent)
  assert.ok(labels.includes('instagram_reels'), `expected instagram_reels in ${labels.join(', ')}`)
  assert.equal(labels.length, 13)
})

test('PublishSettings QR login via PlatformConnectors polls pending -> scanned -> confirmed and updates connected status', async () => {
  const polls = [
    { status: 'scanned', session_id: 'qr1' },
    { status: 'confirmed', session_id: 'qr1', configured: true, nickname: '扫码UP', uid: '42', source: 'file' },
  ]
  const successes = []
  let biliConnected = false
  const origSetTimeout = global.setTimeout
  const origClearTimeout = global.clearTimeout
  const queued = []
  global.setTimeout = (fn) => { queued.push(fn); return queued.length }
  global.clearTimeout = () => {}

  const makeOverview = () => ({
    connected_count: biliConnected ? 1 : 0,
    connected_strategy_ids: biliConnected ? ['bilibili'] : [],
    overseas_preferred: 'zernio',
    platforms: [
      { platform: 'bilibili', strategy_ids: ['bilibili'], mode: 'direct', connected: biliConnected, gateway: biliConnected ? 'bilibili' : null, account_label: biliConnected ? '扫码UP' : '', needs_reconnect: false, creator_upload_url: null },
      { platform: 'bluesky', strategy_ids: ['bluesky'], mode: 'direct', connected: false, gateway: null, account_label: '', needs_reconnect: false, creator_upload_url: null },
    ],
    channels: {
      bilibili: { configured: biliConnected, source: biliConnected ? 'file' : 'none', nickname: biliConnected ? '扫码UP' : '', uid: biliConnected ? '42' : '' },
      bluesky: { configured: false, source: 'none', handle: '', did: '', pds_url: 'https://bsky.social' },
      zernio: { configured: false, source: 'none', api_key_masked: '', accounts: [], connected_platforms: [], reconnect_platforms: [] },
      upload_post: { configured: false, source: 'none', api_key_masked: '', user: '', profiles: [], connected_platforms: [], reconnect_platforms: [] },
    },
  })

  try {
    const { PlatformConnectors } = loadTs(src('publish/PlatformConnectors.tsx'), {
      '../i18n': { default: { language: 'zh' }, t: (key, vars) => vars?.name ? `${key}:${vars.name}` : key },
      'react-i18next': { useTranslation() {} },
      '../ui/toast': { acToast: { success: msg => successes.push(msg) } },
      antd: antdStub,
    '../ui': ui,
      '../utils/externalLinks': { openExternalLink: () => {} },
      './guide': { publishGuideHref: () => 'https://example.com' },
      './connectors.css': {},
      './connectorsApi': {
        connectorsApi: { getOverview: async () => makeOverview() },
        onConnectorsChanged: () => () => {},
        notifyConnectorsChanged: () => {},
      },
      './uploadPostApi': { uploadPostApi: {} },
      './bilibiliApi': { bilibiliApi: {
        startQrLogin: async () => ({ session_id: 'qr1', qr_image: 'data:image/png;base64,AA', expires_in: 180 }),
        pollQrLogin: async () => {
          const next = polls.shift() || { status: 'pending', session_id: 'qr1' }
          if (next.status === 'confirmed') biliConnected = true
          return next
        },
      } },
    })

    host = document.body.appendChild(document.createElement('div'))
    root = require('react-dom/client').createRoot(host)
    await React.act(async () => root.render(React.createElement(PlatformConnectors, { variant: 'settings' })))

    const qrBtn = findButton('publish.connectors.qr_connect')
    assert.ok(qrBtn)
    await React.act(async () => qrBtn.click())
    const img = document.body.querySelector('.ac-auth-qr-img')
    assert.ok(img && img.getAttribute('src').startsWith('data:image/png;base64,'))
    assert.match(document.body.textContent, /publish\.bili\.qr_waiting/)

    const firstTick = queued.shift()
    assert.ok(firstTick)
    await React.act(async () => { await firstTick() })
    assert.match(document.body.textContent, /publish\.bili\.qr_scanned/)

    const secondTick = queued.shift()
    assert.ok(secondTick)
    await React.act(async () => { await secondTick() })
    assert.match(host.textContent, /扫码UP/)
    assert.ok(successes.some(m => m.includes('扫码UP')))
  } finally {
    global.setTimeout = origSetTimeout
    global.clearTimeout = origClearTimeout
  }
})

test('PublishClip passes selected Bilibili partition tid when publishing to bilibili', async () => {
  const biliStarts = []
  const { PublishClip } = loadTs(src('pages/PublishClipPage.tsx'), {
    '../services/api': { projectApi: {
      getProject: async () => ({ id: 'p1' }),
      getClips: async () => [{ id: 'c1', project_id: 'p1', title: 'Clip 1' }],
      getClipVideoUrl: () => 'data:video/mp4;base64,',
    } },
    '../analytics/studio': {},
    '../analytics/observer': { workflow: { generation: () => 1, active: () => false } },
    '../i18n': { default: { language: 'zh' }, t: key => key },
    'react-i18next': { useTranslation() {} },
    'react-router-dom': { useNavigate: () => () => {} },
    antd: antdStub,
    '../ui': ui,
    './publish-clip.css': {},
    '../features/studio/api': {},
    '../utils/externalLinks': {},
    '../publish/uploadPostApi': { uploadPostApi: {
      getConfig: async () => ({ configured: false, user: '' }),
      profiles: async () => ({ profiles: [] }),
    } },
    '../publish/bilibiliApi': {
      DEFAULT_BILIBILI_PARTITIONS: [{ tid: 21, name: '生活 · 日常' }, { tid: 188, name: '科技 · 科普' }],
      bilibiliApi: {
        getConfig: async () => ({
          configured: true,
          nickname: '测试UP',
          partitions: [{ tid: 21, name: '生活 · 日常' }, { tid: 188, name: '科技 · 科普' }],
        }),
        start: async (_projectId, _clipId, body) => {
          biliStarts.push(body)
          return { job_id: 'b1' }
        },
        job: async () => ({ status: 'completed', percent: 100, record: { status: 'completed', bvid: 'BV1x', url: 'https://www.bilibili.com/video/BV1x' } }),
      },
    },
    '../publish/coverApi': { coverApi: {
      get: async () => ({ ok: true, platform: 'bilibili', url: 'data:image/png;base64,' }),
      start: async () => ({ ok: true, url: 'data:image/png;base64,' }),
    } },
    '../publish/connectorsApi': { connectorsApi: { getOverview: async () => { throw new Error('legacy stub') } } },
    '../publish/PlatformConnectors': { PlatformAuthDialog: () => null, PlatformConnectorsDialog: () => null },
  })

  host = document.body.appendChild(document.createElement('div'))
  root = require('react-dom/client').createRoot(host)
  await React.act(async () => root.render(React.createElement(PublishClip, { projectId: 'p1', clipId: 'c1', search: '' })))

  const select = host.querySelector('select[aria-label="视频分区"]')
  assert.ok(select, 'expected Bilibili partition selector')
  await React.act(async () => {
    Object.getOwnPropertyDescriptor(browser.HTMLSelectElement.prototype, 'value').set.call(select, '188')
    select.dispatchEvent(new browser.Event('change', { bubbles: true }))
  })

  await React.act(async () => findButton('开始发布').click())
  assert.equal(biliStarts.length, 1)
  assert.equal(biliStarts[0].tid, 188)
})

const RealDate = Date
const FIXED_SUNDAY_MS = new RealDate(2026, 8, 20, 12, 0, 0).getTime()
class FixedSundayDate extends RealDate {
  constructor(...args) {
    super(...(args.length ? args : [FIXED_SUNDAY_MS]))
  }
  static now() {
    return FIXED_SUNDAY_MS
  }
}

test('PublishWeekPage supports Bilibili-only accounts and schedules via bilibiliApi with tid', async () => {
  const biliStarts = []
  const { default: PublishWeekPage } = loadTs(src('pages/PublishWeekPage.tsx'), {
    __globals: { Date: FixedSundayDate },
    '../i18n': { getLocale: () => 'zh-CN', t: key => key },
    'react-i18next': { useTranslation() {} },
    'react-router-dom': { useParams: () => ({ id: 'p1' }), useNavigate: () => () => {} },
    '../services/api': { projectApi: {
      getClips: async () => [
        { id: 'c1', title: '高分切片1', final_score: 0.95 },
        { id: 'c2', title: '高分切片2', final_score: 0.85 },
      ],
    } },
    antd: antdStub,
    '../ui': ui,
    './publish-week.css': {},
    '../publish/uploadPostApi': { uploadPostApi: {
      getConfig: async () => ({ configured: false, user: '' }),
      profiles: async () => ({ profiles: [] }),
      records: async () => ({ records: [] }),
    } },
    '../publish/connectorsApi': { connectorsApi: { getOverview: async () => { throw new Error('legacy stub') } } },
    '../publish/PlatformConnectors': { PlatformAuthDialog: () => null, PlatformConnectorsDialog: () => null },
    '../publish/bilibiliApi': {
      DEFAULT_BILIBILI_PARTITIONS: [{ tid: 21, name: '生活 · 日常' }, { tid: 188, name: '科技 · 科普' }],
      bilibiliApi: {
        getConfig: async () => ({
          configured: true,
          nickname: '周排期UP',
          partitions: [{ tid: 21, name: '生活 · 日常' }, { tid: 188, name: '科技 · 科普' }],
        }),
        start: async (_projectId, _clipId, body) => {
          biliStarts.push(body)
          return { job_id: 'bw-' + biliStarts.length }
        },
        job: async () => ({ status: 'completed', percent: 100 }),
      },
    },
  })

  host = document.body.appendChild(document.createElement('div'))
  root = require('react-dom/client').createRoot(host)
  await React.act(async () => root.render(React.createElement(PublishWeekPage)))

  assert.doesNotMatch(host.textContent, /publish\.week\.no_account/)
  const select = host.querySelector('select[aria-label="视频分区"]')
  assert.ok(select)
  await React.act(async () => {
    Object.getOwnPropertyDescriptor(browser.HTMLSelectElement.prototype, 'value').set.call(select, '188')
    select.dispatchEvent(new browser.Event('change', { bubbles: true }))
  })
  const confirmBtn = findButton('确认排期')
  assert.ok(confirmBtn && !confirmBtn.disabled)
})

test('PublishWeekPage keeps Bilibili selectable when Upload-Post profile loading fails', async () => {
  const { default: PublishWeekPage } = loadTs(src('pages/PublishWeekPage.tsx'), {
    __globals: { Date: FixedSundayDate },
    '../i18n': { getLocale: () => 'zh-CN', t: key => key },
    'react-i18next': { useTranslation() {} },
    'react-router-dom': { useParams: () => ({ id: 'p1' }), useNavigate: () => () => {} },
    '../services/api': { projectApi: {
      getClips: async () => [{ id: 'c1', title: '高分切片1', final_score: 0.95 }],
    } },
    antd: antdStub,
    '../ui': ui,
    './publish-week.css': {},
    '../publish/uploadPostApi': { uploadPostApi: {
      getConfig: async () => ({ configured: true, user: 'u1' }),
      profiles: async () => { throw new Error('Upload-Post key expired') },
      records: async () => ({ records: [] }),
    } },
    '../publish/connectorsApi': { connectorsApi: { getOverview: async () => { throw new Error('legacy stub') } } },
    '../publish/PlatformConnectors': { PlatformAuthDialog: () => null, PlatformConnectorsDialog: () => null },
    '../publish/bilibiliApi': {
      DEFAULT_BILIBILI_PARTITIONS: [{ tid: 21, name: '生活 · 日常' }],
      bilibiliApi: {
        getConfig: async () => ({ configured: true, nickname: '周排期UP', partitions: [{ tid: 21, name: '生活 · 日常' }] }),
      },
    },
  })

  host = document.body.appendChild(document.createElement('div'))
  root = require('react-dom/client').createRoot(host)
  await React.act(async () => root.render(React.createElement(PublishWeekPage)))

  assert.ok(findButton('B站'))
  assert.equal(findButton('确认排期').disabled, false)
})

test('PublishWeekPage retry after Bilibili failure skips already-accepted Upload-Post slots', async () => {
  const upStarts = []
  const biliStarts = []
  let biliFailOnce = true
  const origSetTimeout = global.setTimeout
  global.setTimeout = (fn) => origSetTimeout(fn, 0)
  try {
    const { default: PublishWeekPage } = loadTs(src('pages/PublishWeekPage.tsx'), {
      __globals: { Date: FixedSundayDate },
      '../i18n': { getLocale: () => 'zh-CN', t: key => key },
      'react-i18next': { useTranslation() {} },
      'react-router-dom': { useParams: () => ({ id: 'p1' }), useNavigate: () => () => {} },
      '../services/api': { projectApi: {
        getClips: async () => [{ id: 'c1', title: '高分切片1', final_score: 0.95 }],
      } },
      antd: antdStub,
    '../ui': ui,
      './publish-week.css': {},
      '../publish/uploadPostApi': { uploadPostApi: {
        getConfig: async () => ({ configured: true, user: 'u1' }),
        profiles: async () => ({ profiles: [{ username: 'u1', connected_platforms: ['youtube'] }] }),
        records: async () => ({ records: [] }),
        start: async (_p, clipId, body) => { upStarts.push({ clipId, body }); return { job_id: 'up-1' } },
        job: async () => ({ status: 'submitted' }),
      } },
      '../publish/connectorsApi': { connectorsApi: { getOverview: async () => { throw new Error('legacy stub') } } },
      '../publish/PlatformConnectors': { PlatformAuthDialog: () => null, PlatformConnectorsDialog: () => null },
      '../publish/bilibiliApi': {
        DEFAULT_BILIBILI_PARTITIONS: [{ tid: 21, name: '生活 · 日常' }],
        bilibiliApi: {
          getConfig: async () => ({ configured: true, nickname: '周排期UP', partitions: [{ tid: 21, name: '生活 · 日常' }] }),
          start: async (_p, clipId, body) => { biliStarts.push({ clipId, body }); return { job_id: 'b-' + biliStarts.length } },
          job: async () => {
            if (biliFailOnce) { biliFailOnce = false; return { status: 'failed', error: 'B站临时失败' } }
            return { status: 'scheduled' }
          },
        },
      },
    })

    host = document.body.appendChild(document.createElement('div'))
    root = require('react-dom/client').createRoot(host)
    await React.act(async () => root.render(React.createElement(PublishWeekPage)))

    const waitUntil = async (predicate, timeoutMs = 1000) => {
      const deadline = Date.now() + timeoutMs
      while (!predicate() && Date.now() < deadline) {
        await React.act(async () => {
          await new Promise(resolve => origSetTimeout(resolve, 10))
        })
      }
    }

    // Select Bilibili alongside YouTube
    await React.act(async () => findButton('B站').click())
    // First attempt: Upload-Post succeeds, Bilibili fails
    await React.act(async () => {
      findButton('确认排期').click()
    })
    await waitUntil(() => upStarts.length === 1 && biliStarts.length === 1 && !findButton('确认排期').disabled)
    assert.equal(upStarts.length, 1)
    assert.equal(biliStarts.length, 1)

    // Retry: Upload-Post must NOT be called again for the accepted slot; only Bilibili retries
    await React.act(async () => {
      findButton('确认排期').click()
    })
    await waitUntil(() => biliStarts.length === 2)
    assert.equal(upStarts.length, 1)
    assert.equal(biliStarts.length, 2)
  } finally {
    global.setTimeout = origSetTimeout
  }
})

test('PublishWeekPage resumes polling an in-flight Bilibili job after a poll error without duplicate start', async () => {
  const biliStarts = []
  const polledJobIds = []
  let pollErrorOnce = true
  const origSetTimeout = global.setTimeout
  global.setTimeout = (fn) => origSetTimeout(fn, 0)
  try {
    const { default: PublishWeekPage } = loadTs(src('pages/PublishWeekPage.tsx'), {
      __globals: { Date: FixedSundayDate },
      '../i18n': { getLocale: () => 'zh-CN', t: key => key },
      'react-i18next': { useTranslation() {} },
      'react-router-dom': { useParams: () => ({ id: 'p1' }), useNavigate: () => () => {} },
      '../services/api': { projectApi: {
        getClips: async () => [{ id: 'c1', title: '高分切片1', final_score: 0.95 }],
      } },
      antd: antdStub,
    '../ui': ui,
      './publish-week.css': {},
      '../publish/uploadPostApi': { uploadPostApi: {
        getConfig: async () => ({ configured: false, user: '' }),
        profiles: async () => ({ profiles: [] }),
        records: async () => ({ records: [] }),
      } },
      '../publish/connectorsApi': { connectorsApi: { getOverview: async () => { throw new Error('legacy stub') } } },
      '../publish/PlatformConnectors': { PlatformAuthDialog: () => null, PlatformConnectorsDialog: () => null },
      '../publish/bilibiliApi': {
        DEFAULT_BILIBILI_PARTITIONS: [{ tid: 21, name: '生活 · 日常' }],
        bilibiliApi: {
          getConfig: async () => ({ configured: true, nickname: '周排期UP', partitions: [{ tid: 21, name: '生活 · 日常' }] }),
          start: async () => { biliStarts.push(1); return { job_id: 'b-inflight-1' } },
          job: async (jobId) => {
            polledJobIds.push(jobId)
            if (pollErrorOnce) { pollErrorOnce = false; throw new Error('network blip') }
            return { status: 'scheduled' }
          },
        },
      },
    })

    host = document.body.appendChild(document.createElement('div'))
    root = require('react-dom/client').createRoot(host)
    await React.act(async () => root.render(React.createElement(PublishWeekPage)))

    // First confirm: start creates b-inflight-1, poll throws network blip
    await React.act(async () => {
      findButton('确认排期').click()
      await new Promise(resolve => origSetTimeout(resolve, 30))
    })
    assert.equal(biliStarts.length, 1)
    assert.deepEqual(polledJobIds, ['b-inflight-1'])

    // Retry confirm: must resume polling b-inflight-1 without calling start a second time
    await React.act(async () => {
      findButton('确认排期').click()
      await new Promise(resolve => origSetTimeout(resolve, 30))
    })
    assert.equal(biliStarts.length, 1)
    assert.deepEqual(polledJobIds, ['b-inflight-1', 'b-inflight-1'])
  } finally {
    global.setTimeout = origSetTimeout
  }
})

test('PlatformAuthDialog handles partial/missing channels in initialOverview without TypeError (AUTOCLIP-FRONTEND-W)', async () => {
  const { PlatformAuthDialog } = loadTs(src('publish/PlatformConnectors.tsx'), {
    '../i18n': { default: { language: 'zh' }, t: key => key },
    'react-i18next': { useTranslation() {} },
    '../ui/toast': { acToast: { success: () => {} } },
    antd: antdStub,
    '../ui': ui,
    '../utils/externalLinks': { openExternalLink: () => {} },
    './guide': { publishGuideHref: () => 'https://example.com' },
    './connectors.css': {},
    './connectorsApi': {
      connectorsApi: { getOverview: async () => ({ platforms: [], channels: {} }) },
      onConnectorsChanged: () => () => {},
      notifyConnectorsChanged: () => {},
    },
    './uploadPostApi': { uploadPostApi: {} },
    './bilibiliApi': { bilibiliApi: { startQrLogin: async () => ({ session_id: 'qr1', qr_image: '', expires_in: 60 }) } },
  })
  host = document.body.appendChild(document.createElement('div'))
  root = require('react-dom/client').createRoot(host)
  await React.act(async () => {
    root.render(React.createElement(PlatformAuthDialog, {
      open: true,
      platform: 'youtube',
      initialOverview: { connected_count: 0, connected_strategy_ids: [], overseas_preferred: 'zernio', platforms: [] },
      onClose: () => {},
    }))
  })
  assert.ok(document.body.textContent.includes('Zernio'))
})
