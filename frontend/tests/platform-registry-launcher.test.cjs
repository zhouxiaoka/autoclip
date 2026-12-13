const { test, before, after, afterEach } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const React = require('react')
const { loadTs } = require('./load-ts.cjs')

const src = file => path.resolve(__dirname, '../src', file)
const root = path.resolve(__dirname, '../..')
let browser, ui, rootNode, host

before(async () => {
  const { Window } = await import('happy-dom')
  browser = new Window()
  global.window = browser
  global.document = browser.document
  if (!global.navigator) global.navigator = browser.navigator
  global.IS_REACT_ACT_ENVIRONMENT = true
  ui = loadTs(src('ui/index.tsx'), { 'react-dom': require('react-dom'), antd: {}, './ac.css': {} })
})

afterEach(() => {
  if (rootNode) React.act(() => rootNode.unmount())
  host?.remove()
  rootNode = null
})

after(() => {
  if (global.navigator === browser.navigator) delete global.navigator
  browser.close()
  delete global.IS_REACT_ACT_ENVIRONMENT
  delete global.document
  delete global.window
})

test('platformRegistry matches event_catalog.json and workflow telemetry allowlists', () => {
  const registry = loadTs(src('features/studio/platformRegistry.ts'))
  const workflow = loadTs(src('analytics/workflow.ts'))
  const catalog = JSON.parse(fs.readFileSync(path.join(root, 'docs/analytics/event_catalog.json'), 'utf8'))

  assert.equal(registry.SELECTABLE_PLATFORM_IDS.length, 13)
  assert.deepEqual([...registry.ALL_STRATEGY_IDS], catalog.enums.strategy_id)

  for (const id of registry.ALL_STRATEGY_IDS) {
    const props = workflow.safeStudioProperties({ strategy_id: id })
    assert.equal(props.strategy_id, id, `expected workflow to allow strategy_id=${id}`)
  }
  assert.equal(
    workflow.safeStudioProperties({ share_target: 'creator_launcher' }).share_target,
    'creator_launcher',
  )
  for (const domestic of ['douyin', 'xiaohongshu', 'wechat_channels', 'kuaishou']) {
    assert.match(registry.creatorUploadUrl(domestic) || '', /^https:\/\//)
  }
  assert.equal(registry.creatorUploadUrl('tiktok'), null)
  assert.equal(registry.creatorUploadUrl('bilibili'), null)
  assert.equal(registry.isZhLocale('zh'), true)
  assert.equal(registry.isZhLocale('zh-TW'), true)
  assert.equal(registry.isZhLocale('en'), false)
  assert.equal(registry.isZhLocale(''), false)
  assert.equal(registry.isZhLocale(undefined), false)
})

test('PlatformPicker offline fallback defaults to 6 primary platforms and expands to all 13', async () => {
  const { default: PlatformPicker } = loadTs(src('features/studio/PlatformPicker.tsx'), {
    'react-i18next': { useTranslation() {} },
    '../../i18n': { default: { language: 'zh' }, t: (key, vars) => vars?.count !== undefined ? `${key}:${vars.count}` : key },
    '../../publish/PlatformConnectors': { PlatformConnectorsDialog: () => null },
    '../../publish/connectorsApi': {
      connectorsApi: { getOverview: async () => { throw new Error('offline') } },
      onConnectorsChanged: () => () => {},
    },
    './api': { studioApi: { platformStrategies: async () => { throw new Error('offline') } } },
    './platformLabel': { platformLabel: id => id },
  })
  host = document.body.appendChild(document.createElement('div'))
  rootNode = require('react-dom/client').createRoot(host)
  await React.act(async () => rootNode.render(React.createElement(PlatformPicker, { value: ['douyin'], onChange: () => {} })))
  const initialLabels = [...host.querySelectorAll('.studio-platform-option b')].map(el => el.textContent)
  assert.deepEqual(initialLabels, ['douyin', 'xiaohongshu', 'bilibili', 'youtube_shorts', 'tiktok', 'youtube_long'])
  const moreBtn = host.querySelector('.studio-platform-more-btn')
  assert.ok(moreBtn, 'expected + more platforms button')
  await React.act(async () => moreBtn.click())
  const expandedLabels = [...host.querySelectorAll('.studio-platform-option b')].map(el => el.textContent)
  assert.equal(expandedLabels.length, 13)
  for (const expected of ['wechat_channels', 'kuaishou', 'x', 'linkedin', 'threads', 'bluesky', 'instagram_reels']) {
    assert.ok(expandedLabels.includes(expected), `expected ${expected} in offline fallback`)
  }
})

test('launchDomesticPublish desktop mode copies caption, saves once, reveals folder, and opens creator URL', async () => {
  const { launchDomesticPublish } = loadTs(src('features/studio/domesticLauncher.ts'))
  const events = []
  const first = await launchDomesticPublish({
    strategyId: 'wechat_channels',
    caption: '标题\n\n正文\n\n#标签',
    desktop: true,
    copyCaption: async (text) => { events.push(['copy', text]); return true },
    saveVideo: async () => { events.push(['save']); return '/tmp/video.mp4' },
    revealVideo: async (p) => { events.push(['reveal', p]) },
    downloadInBrowser: () => { events.push(['browser_dl']) },
    openCreatorPage: async (url) => { events.push(['open', url]) },
  })
  assert.equal(first.copied, true)
  assert.equal(first.savedPath, '/tmp/video.mp4')
  assert.equal(first.revealed, true)
  assert.equal(first.openedUrl, 'https://channels.weixin.qq.com/platform/post/create')
  assert.deepEqual(events.map(e => e[0]), ['copy', 'save', 'reveal', 'open'])

  // Second launch with cachedVideoPath skips saveVideo
  const secondEvents = []
  const second = await launchDomesticPublish({
    strategyId: 'kuaishou',
    caption: '快手文案',
    desktop: true,
    cachedVideoPath: '/tmp/video.mp4',
    copyCaption: async () => { secondEvents.push('copy'); return true },
    saveVideo: async () => { secondEvents.push('save'); return '/tmp/other.mp4' },
    revealVideo: async () => { secondEvents.push('reveal') },
    downloadInBrowser: () => { secondEvents.push('browser_dl') },
    openCreatorPage: async () => { secondEvents.push('open') },
  })
  assert.equal(second.openedUrl, 'https://cp.kuaishou.com/article/publish/video')
  assert.deepEqual(secondEvents, ['copy', 'reveal', 'open'])

  // Unsupported platform throws cleanly
  await assert.rejects(() => launchDomesticPublish({
    strategyId: 'youtube_shorts',
    caption: 'x',
    desktop: true,
    copyCaption: async () => true,
    saveVideo: async () => '/tmp/v.mp4',
    revealVideo: async () => {},
    downloadInBrowser: () => {},
    openCreatorPage: () => {},
  }), /No creator upload URL/)
})

test('PublishKit renders domestic One-Click Publish Launcher for domestic platforms and executes closed loop', async () => {
  const calls = { copied: [], saved: 0, revealed: [], opened: [], launched: 0, toasts: [] }
  const { default: PublishKit } = loadTs(src('features/studio/PublishKit.tsx'), {
    '../../i18n': { t: (key, vars) => vars?.platform ? `${key}:${vars.platform}` : key },
    antd: {
      message: { success: m => calls.toasts.push(m), warning: m => calls.toasts.push(m), error: m => calls.toasts.push(m) },
      Select: ({ value, onChange, options = [], ...rest }) => React.createElement(
        'select',
        { value, onChange: e => onChange?.(e.target.value), 'aria-label': rest['aria-label'] },
        options.map(o => React.createElement('option', { key: o.value, value: o.value }, o.label)),
      ),
    },
    '../../ui': { ...ui, Dialog: () => null },
    '../../utils/externalLinks': { openExternalLink: async (url) => { calls.opened.push(url) } },
    './api': { studioApi: { variantCover: () => '/c.jpg', video: () => '/v.mp4', kitUrl: p => p } },
    './outputShare': { copyText: async (text) => { calls.copied.push(text); return true }, REPO_URL: 'https://example.com' },
    './nativeDownload': {
      isDesktopDownload: () => true,
      saveStudioExport: async () => { calls.saved += 1; return '/Users/test/Downloads/clip.mp4' },
      revealInFolder: async (p) => { calls.revealed.push(p) },
      saveLocalFile: async () => '/tmp/kit.zip',
    },
    './ExportCover': { ExportCoverButton: () => React.createElement('div', null, 'cover') },
    '../../analytics/studio': {
      studioDownloadRequested: () => {},
      observeStudioDownload: async (fn) => { await fn() },
      trackAutoChoiceOverridden: () => {},
    },
    '../../analytics/flags': { flagAssigned: () => false, useFlag: () => 'control' },
    './overrides': { markOutputTaken: () => {} },
  })

  host = document.body.appendChild(document.createElement('div'))
  rootNode = require('react-dom/client').createRoot(host)
  const props = {
    projectId: 'p1',
    job: { job_id: 'j1', status: 'completed', title: 't' },
    variant: { id: 'v1', strategy_id: 'douyin', status: 'completed', render_job_id: 'j1' },
    post: { title: '爆款标题', description: '核心看点', tags: ['创业', 'AI'] },
    onPostChange: () => {},
    coverStamp: 0,
    onCoverChanged: () => {},
    onCopied: () => {},
    onLaunched: () => { calls.launched += 1 },
  }
  await React.act(async () => rootNode.render(React.createElement(PublishKit, props)))

  const btn = [...host.querySelectorAll('button')].find(el => el.textContent.includes('publish.launcher.cta'))
  assert.ok(btn, 'expected domestic launcher button for douyin')
  await React.act(async () => { await btn.click() })
  assert.equal(calls.copied.length, 1)
  assert.match(calls.copied[0], /爆款标题/)
  assert.match(calls.copied[0], /#创业 #AI/)
  assert.equal(calls.saved, 1)
  assert.deepEqual(calls.revealed, ['/Users/test/Downloads/clip.mp4'])
  assert.deepEqual(calls.opened, ['https://creator.douyin.com/creator-micro/content/upload'])
  assert.equal(calls.launched, 1)

  // Overseas upload_post variant hides the domestic launcher button
  await React.act(async () => rootNode.render(React.createElement(PublishKit, {
    ...props,
    variant: { id: 'v2', strategy_id: 'tiktok', status: 'completed', render_job_id: 'j1' },
  })))
  const hiddenBtn = [...host.querySelectorAll('button')].find(el => el.textContent.includes('publish.launcher.cta'))
  assert.equal(hiddenBtn, undefined)
})
