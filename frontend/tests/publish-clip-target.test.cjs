const { test, before, after, afterEach } = require('node:test')
const assert = require('node:assert/strict')
const path = require('node:path')
const React = require('react')
const { loadTs } = require('./load-ts.cjs')

const src = file => path.resolve(__dirname, '../src', file)
const target = { id: 'target', project_id: 'project', title: 'Target clip' }
const other = { id: 'other', project_id: 'project', title: 'Other clip' }
const emptyCover = { ok: false, platform: 'bilibili', url: null }
const existingCover = { ok: true, platform: 'bilibili', url: 'data:image/png;base64,' }
const failure = (status, detail) => ({ response: { status, data: { detail } } })
const missing = failure(404, '项目 project 没有切片 target')
const button = label => [...host.querySelectorAll('button')].find(node => node.textContent === label)
let browser, ui, root, host, router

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
  if (root) React.act(() => root.unmount())
  router?.dispose()
  router = null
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

async function mount({ rows = [other], complete = false, cover = emptyCover, configured = true, recover = false, projectError, props = {}, routed = false } = {}) {
  const calls = {
    lists: 0, profiles: 0, coverReads: 0, publishes: 0,
    coverBodies: [],
    get covers() { return this.coverBodies.length },
  }
  const projectApi = {
    getProject: async () => {
      if (projectError) throw projectError
      return { id: 'project' }
    },
    getClips: async (_project, onIncomplete) => {
      calls.lists++
      if (recover && calls.lists > 1) return [other, target]
      if (!complete) onIncomplete()
      return rows
    },
    getClipVideoUrl: () => 'data:video/mp4;base64,',
  }
  const route = require('react-router-dom')
  const { PublishClip, default: PublishClipPage } = loadTs(src('pages/PublishClipPage.tsx'), {
    '../services/api': { projectApi },
    '../analytics/studio': {}, '../analytics/observer': { workflow: { generation: () => 1, active: () => false } },
    '../i18n': { default: { language: 'zh' }, t: key => key }, 'react-i18next': { useTranslation() {} },
    'react-router-dom': routed ? route : { useNavigate: () => () => {} },
    antd: {
      Select: ({ value, onChange, options = [], ...rest }) => React.createElement(
        'select',
        { value, onChange: (e) => onChange?.(e.target.value), 'aria-label': rest['aria-label'] },
        options.map(o => React.createElement('option', { key: o.value, value: o.value }, o.label)),
      ),
    },
    '../ui': ui, './publish-clip.css': {},
    '../features/studio/api': {}, '../utils/externalLinks': {},
    '../publish/uploadPostApi': { uploadPostApi: {
      getConfig: async () => ({ configured, user: 'test-profile' }),
      profiles: async () => { calls.profiles++; return { profiles: [{ username: 'test-profile', connected_platforms: ['youtube'] }] } },
      start: async () => { calls.publishes++; throw new Error('stub submission') },
    } },
    '../publish/bilibiliApi': { bilibiliApi: { getConfig: async () => ({ configured }) } },
    '../publish/connectorsApi': { connectorsApi: { getOverview: async () => { throw new Error('legacy stub') } } },
    '../publish/PlatformConnectors': { PlatformAuthDialog: () => null, PlatformConnectorsDialog: () => null },
    '../publish/coverApi': { coverApi: {
      get: async (projectId, clipId, platform) => {
        assert.deepEqual([projectId, platform], ['project', 'bilibili'])
        if (!routed) assert.equal(clipId, target.id)
        calls.coverReads++
        if (recover && calls.coverReads > 1) return emptyCover
        if (typeof cover === 'function') return cover(clipId)
        if (cover?.response) throw cover
        return cover
      },
      start: async (_projectId, _clipId, body) => {
        calls.coverBodies.push(JSON.parse(JSON.stringify(body)))
        return { ok: true, url: 'data:image/png;base64,' }
      },
    } },
  })
  host = document.body.appendChild(document.createElement('div'))
  root = require('react-dom/client').createRoot(host)
  let page = React.createElement(PublishClip, { projectId: 'project', clipId: target.id, search: '', ...props })
  if (routed) {
    router = route.createMemoryRouter([{ path: '/project/:id/publish/:clipId', element: React.createElement(PublishClipPage) }], {
      initialEntries: ['/project/project/publish/target'],
    })
    page = React.createElement(route.RouterProvider, { router, future: { v7_startTransition: true } })
  }
  await React.act(async () => root.render(page))
  return calls
}

test('an unconfirmed target keeps the profile visible and blocks cover generation and publishing until retry succeeds', async () => {
  const calls = await mount({ recover: true, cover: failure(503, 'temporary outage') })
  assert.equal(calls.profiles, 1)
  assert.match(host.textContent, /test-profile/)
  assert.ok(button('B站'))
  assert.match(host.textContent, /切片列表未加载完整/)
  assert.equal(button('开始发布').disabled, true)
  assert.equal(button('生成封面')?.disabled ?? true, true)
  await React.act(async () => button('开始发布').click())
  assert.deepEqual([calls.coverReads, calls.covers, calls.publishes], [1, 0, 0])

  await React.act(async () => button('重试').click())
  assert.doesNotMatch(host.textContent, /切片列表未加载完整/)
  assert.deepEqual([calls.lists, calls.profiles, calls.coverReads, calls.covers], [2, 1, 2, 1])
  assert.equal(button('开始发布').disabled, false)
  await React.act(async () => button('开始发布').click())
  assert.equal(calls.publishes, 1)
})

test('an unconfigured account can still open account setup alongside the retryable warning', async () => {
  const calls = await mount({ configured: false, cover: failure(503, 'temporary outage') })
  assert.ok(button('配置发布账号'))
  assert.ok(button('重试'))
  assert.deepEqual([calls.profiles, calls.coverReads, calls.covers, calls.publishes], [0, 1, 0, 0])
})

for (const [name, options, generated] of [
  ['a target in a partial list', { rows: [target], cover: failure(503, 'cover unavailable') }, 1],
  ['a scoped match without a cover', { cover: emptyCover }, 1],
  ['a scoped match with an existing cover', { cover: existingCover }, 0],
]) {
  test(name + ' enables publishing', async () => {
    const calls = await mount(options)
    assert.equal(button('开始发布')?.disabled, false)
    assert.ok(host.querySelector('video'))
    assert.deepEqual([calls.coverReads, calls.covers, calls.publishes], [1, generated, 0])
  })
}

for (const [name, options, reads] of [
  ['complete list', { complete: true }, 0],
  ['an absent project', { projectError: failure(404, 'Project not found') }, 0],
  ['project-scoped clip not found', { cover: missing }, 1],
  ['a listed clip missing its publish metadata', { rows: [target], cover: missing }, 1],
]) {
  test(name + ' shows the missing target and blocks cover and publish requests', async () => {
    const calls = await mount(options)
    assert.match(host.textContent, /该项目中没有这个切片/)
    assert.equal(button('重试'), undefined)
    assert.equal(button('开始发布').disabled, true)
    await React.act(async () => button('开始发布').click())
    assert.deepEqual([calls.coverReads, calls.covers, calls.publishes], [reads, 0, 0])
  })
}

for (const [name, cover] of [
  ['a generic route 404', failure(404, 'Not Found')],
  ['a malformed success', {}],
]) {
  test(name + ' leaves an unlisted target unconfirmed and retryable', async () => {
    const calls = await mount({ cover })
    assert.ok(button('重试'))
    assert.equal(button('开始发布').disabled, true)
    assert.deepEqual([calls.profiles, calls.coverReads, calls.covers, calls.publishes], [1, 1, 0, 0])
  })
}

test('the embedded Studio export keeps its existing publish confirmation and skips legacy target checks', async () => {
  const calls = await mount({ props: {
    clipId: 'studio-' + 'a'.repeat(32),
    preparedPost: { title: 'Studio export', description: '', tags: [] },
  } })
  assert.equal(button('开始发布').disabled, false)
  await React.act(async () => button('开始发布').click())
  assert.deepEqual([calls.lists, calls.profiles, calls.coverReads, calls.covers, calls.publishes], [0, 1, 0, 0, 1])
})

function deferred() {
  let resolve
  const promise = new Promise(done => { resolve = done })
  return { promise, resolve }
}

const textInput = label => host.querySelector('input[aria-label="' + label + '"]')
const coverLabels = ['封面标题', '封面副标题', '封面角标']
const coverValues = () => coverLabels.map(label => textInput(label).value)
const savedText = { ...existingCover, title: 'Saved title', subtitle: 'Saved subtitle', badge: 'Saved badge' }

async function editInput(label, value) {
  const input = textInput(label)
  await React.act(async () => {
    Object.getOwnPropertyDescriptor(browser.HTMLInputElement.prototype, 'value').set.call(input, value)
    input.dispatchEvent(new browser.Event('input', { bubbles: true }))
  })
}

test('late cover text preserves edits in all three fields, including an intentional clear', async () => {
  const pending = deferred()
  const calls = await mount({ cover: pending.promise })
  assert.equal(calls.profiles, 1)
  assert.ok(button('生成封面').disabled)
  assert.ok(button('开始发布').disabled)
  await editInput('封面标题', 'My title')
  await editInput('封面副标题', 'Temporary subtitle')
  await editInput('封面副标题', '')
  await editInput('封面角标', 'My badge')
  await React.act(async () => { button('生成封面').click(); button('开始发布').click() })
  assert.deepEqual([calls.coverReads, calls.covers, calls.publishes], [1, 0, 0])
  await React.act(async () => pending.resolve(savedText))
  assert.deepEqual(coverValues(), ['My title', '', 'My badge'])
  assert.equal(button('开始发布').disabled, false)
  assert.deepEqual([calls.covers, calls.publishes], [0, 0])
})

test('a delayed response populates only untouched fields, including the clip title fallback', async () => {
  const pending = deferred()
  await mount({ rows: [target], cover: pending.promise })
  await editInput('封面副标题', 'My subtitle')
  await React.act(async () => pending.resolve({ ...savedText, title: '' }))
  assert.deepEqual(coverValues(), [target.title, 'My subtitle', savedText.badge])
})

test('navigating to a new publish route resets edits and ignores the old clip response', async () => {
  const first = deferred()
  const second = deferred()
  const calls = await mount({ rows: [target, other], routed: true, cover: id => id === target.id ? first.promise : second.promise })
  await editInput('封面标题', 'First clip edit')
  await React.act(async () => router.navigate('/project/project/publish/other'))
  await React.act(async () => first.resolve({ ...savedText, title: 'First clip result' }))
  assert.deepEqual(coverValues(), ['', '', ''])
  assert.ok(button('开始发布').disabled)
  assert.deepEqual([calls.coverReads, calls.covers, calls.publishes], [2, 0, 0])
  await React.act(async () => second.resolve(savedText))
  assert.deepEqual(coverValues(), [savedText.title, savedText.subtitle, savedText.badge])
  assert.equal(button('开始发布').disabled, false)
})

for (const [name, edits, expectedTitle] of [
  ['untouched', [], undefined],
  ['edited', ['  My cover title  '], 'My cover title'],
  ['cleared', ['Temporary title', ''], ''],
]) {
  test('first automatic cover request with ' + name + ' cover title', async () => {
    const pending = deferred()
    const calls = await mount({ rows: [target], cover: pending.promise })
    assert.equal(calls.profiles, 1)
    await editInput('标题', 'Title for publishing')
    for (const value of edits) await editInput('封面标题', value)
    assert.ok(button('生成封面').disabled)
    assert.ok(button('开始发布').disabled)
    assert.deepEqual([calls.coverReads, calls.covers, calls.publishes], [1, 0, 0])

    await React.act(async () => pending.resolve(emptyCover))
    assert.equal(textInput('封面标题').value, edits.length ? edits.at(-1) : target.title)
    assert.equal(textInput('标题').value, 'Title for publishing')
    assert.deepEqual([calls.covers, calls.publishes], [1, 0])
    assert.equal(Object.hasOwn(calls.coverBodies[0], 'title'), expectedTitle !== undefined)
    assert.equal(calls.coverBodies[0].title, expectedTitle)
  })
}
