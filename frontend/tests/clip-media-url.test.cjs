const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { runInSandbox } = require('./vm-sandbox.cjs')
const ts = require('typescript')

function loadApi({ baseUrl, tauri, invokes, get }) {
  const file = path.join(__dirname, '../src/services/api.ts')
  const source = fs.readFileSync(file, 'utf8').replaceAll('import.meta.env', '__env')
  const js = ts.transpileModule(source, { compilerOptions: {
    module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020, esModuleInterop: true,
  } }).outputText
  const gets = []
  const blob = new Blob(['video'])
  const window = {
    URL: { createObjectURL: () => 'blob:test', revokeObjectURL() {} },
    ...(tauri ? { __TAURI_INTERNALS__: {} } : {}),
  }
  const mocks = {
    '../i18n': { t: key => key },
    axios: {
      create: () => ({ get, defaults: {}, interceptors: { request: { use() {} }, response: { use() {} } } }),
      get: async (url) => { gets.push(url); return { data: blob, headers: { 'content-disposition': "attachment; filename*=UTF-8''clip.mp4" } } },
    },
    '../utils/errorHandler': { errorHandler: { handleError() {} } },
    '../utils/apiConfig': { apiConfigManager: {
      getBaseUrl: () => baseUrl,
      addListener() {},
      isReady: () => true,
      waitForReady: async () => true,
    } },
    '../analytics/workflow': { projectProperties: () => ({ material_origin: 'unknown' }) },
    '../analytics/operations': {
      observeOperation: async (_name, _props, action) => action(),
      observeDownload: async (_props, action) => action(),
      observeMediaResponse: async (_props, action) => action(),
    },
    '../analytics/observer': { workflow: { watch() {}, generation: () => 0, active: () => false } },
    '../analytics/posthog': { captureBusinessEvent() {} },
    '../analytics/events': { trackVideoImported() {}, trackClipsExported() {}, trackProcessingFailed() {} },
    '@tauri-apps/api/core': { invoke: async (_cmd, args) => { invokes.push(args); return { path: '/tmp/clip.mp4', sizeBytes: 5 } } },
    '../ui/toast': { acToast: { success() {} } },
    './apiToken': { getApiToken: () => '', isApiTokenAuthError: () => false, promptForApiToken: () => null },
  }
  const module = { exports: {} }
  runInSandbox(js, {
    exports: module.exports, module, Blob, console,
    require: (id) => {
      if (id in mocks) return mocks[id]
      throw new Error(`Unexpected dependency: ${id}`)
    },
    window,
    document: { createElement: () => ({ click() {} }), body: { appendChild() {}, removeChild() {} } },
  }, { filename: file })
  return { api: module.exports.projectApi, gets }
}

test('desktop clip playback and download use the local backend, not the webview origin', async () => {
  const invokes = []
  const { api, gets } = loadApi({ baseUrl: 'http://127.0.0.1:56101/api/v1', tauri: true, invokes })
  assert.equal(api.getClipVideoUrl('project', 'clip'), 'http://127.0.0.1:56101/api/v1/projects/project/clips/clip')
  assert.equal(
    api.getCollectionVideoUrl('project', 'collection'),
    'http://127.0.0.1:56101/api/v1/files/projects/project/collections/collection',
  )
  await api.downloadVideo('project', 'clip')
  assert.deepEqual(gets, [])
  assert.equal(invokes[0].url, 'http://127.0.0.1:56101/api/v1/projects/project/download?clip_id=clip')
})

test('browser playback keeps the dev-server relative API path', async () => {
  const invokes = []
  const { api, gets } = loadApi({ baseUrl: '/api/v1', tauri: false, invokes })
  assert.equal(api.getClipVideoUrl('project', 'clip'), '/api/v1/projects/project/clips/clip')
  await api.downloadVideo('project', 'clip')
  assert.deepEqual(invokes, [])
  assert.equal(gets[0], '/api/v1/projects/project/download?clip_id=clip')
})

test('project clips retain fractional source bounds for timeline seeks', async () => {
  const sample = require('../../backend/assets/example/manifest.json').clips[1]
  const { api } = loadApi({ get: async () => [
    { id: sample.id, start_time: 202, end_time: 431, clip_metadata: sample },
    { id: 'numeric', start_time: 59.875, end_time: 3600.025 },
    { id: 'older', start_time: 5, end_time: 65, clip_metadata: { start_time: '00:00:05,000' } },
    { id: 'stale', start_time: 7, end_time: 9, clip_metadata: { start_time: '00:00:05,250', end_time: 'bad' } },
  ] })
  const clips = await api.getClips('project')
  assert.deepEqual(Array.from(clips, c => [c.start_time, c.end_time]), [
    ['00:03:22.452', '00:07:11.471'],
    ['00:00:59.875', '01:00:00.025'],
    ['00:00:05', '00:01:05'],
    ['00:00:07', '00:00:09'],
  ])
})

test('project clips include later pages once and keep the first page count as the read boundary', async () => {
  const rows = Array.from({ length: 105 }, (_, i) => ({
    id: String(i), title: `Clip ${i}`, start_time: 60 + i, end_time: 70 + i,
    duration: 10, score: 8, clip_metadata: { outline: 'Outline', content: ['Cue'] },
  }))
  const pages = []
  const { api } = loadApi({ get: async (path, config) => {
    const url = new URL(path, 'http://localhost')
    for (const [key, value] of Object.entries(config?.params || {})) url.searchParams.set(key, value)
    const page = Number(url.searchParams.get('page') || 1)
    const size = Number(url.searchParams.get('size') || 20)
    assert.equal(url.pathname, '/clips/')
    assert.equal(url.searchParams.get('project_id'), 'project')
    assert.ok(size >= 1 && size <= 100)
    pages.push(page)
    assert.ok(page <= 2)
    const items = rows.slice((page - 1) * size, page * size)
    if (page === 2) items.unshift(rows[size - 1])
    return { items, pagination: { pages: page === 1 ? Math.ceil(rows.length / size) : 3, has_next: true } }
  } })
  const clips = await api.getClips('project')
  assert.deepEqual(pages, [1, 2])
  assert.deepEqual(Array.from(clips, clip => clip.id), rows.map(clip => clip.id))
  assert.equal(clips[104].start_time, '00:02:44')
  assert.equal(clips[104].generated_title, 'Clip 104')
  assert.equal(clips[104].outline, 'Outline')
})

test('project clips accept an unpaginated response from older backends', async () => {
  let requests = 0
  const { api } = loadApi({ get: async () => {
    requests++
    return [{ id: 'old', start_time: 5, end_time: 65 }]
  } })
  const clips = await api.getClips('project')
  assert.equal(requests, 1)
  assert.equal(clips.length, 1)
  assert.equal(clips[0].end_time, '00:01:05')
})

test('a server that returns the entire filtered project on page one needs no second request', async () => {
  const items = Array.from({ length: 103 }, (_, i) => ({ id: String(i), start_time: i, end_time: i + 1 }))
  let requests = 0
  const { api } = loadApi({ get: async () => {
    requests++
    return { items, pagination: { total: items.length, pages: 2, has_next: true } }
  } })
  const clips = await api.getClips('project')
  assert.equal(clips.length, 103)
  assert.equal(requests, 1)
})

for (const scenario of ['first page failure', 'later page failure', 'missing rows']) {
  test(`project clips report ${scenario} and retain available rows for partial views`, async () => {
    const row = { id: 'saved', start_time: 5, end_time: 15 }
    const { api } = loadApi({ get: async (_url, { params }) => {
      if (scenario === 'first page failure') throw new Error('offline')
      if (params.page === 1) return { items: [row], pagination: { total: 2, pages: 2, has_next: true } }
      if (scenario === 'later page failure') throw new Error('offline')
      return { items: [row], pagination: { total: 2, pages: 2, has_next: false } }
    } })
    let incomplete = false
    const clips = await api.getClips('project', () => { incomplete = true })
    assert.equal(incomplete, true)
    assert.deepEqual(Array.from(clips, clip => clip.id), scenario === 'first page failure' ? [] : ['saved'])
    await assert.rejects(api.getClips('project'))
  })
}
