const { test } = require('node:test')
const assert = require('node:assert/strict')
const path = require('node:path')
const React = require('react')
const { act } = React
const { loadTs } = require('./load-ts.cjs')

async function mountPreview(t, api) {
  const { Window } = await import('happy-dom')
  const window = new Window()
  const globals = { window, document: window.document, navigator: window.navigator, IS_REACT_ACT_ENVIRONMENT: true }
  const originals = Object.fromEntries(Object.keys(globals).map(key => [key, Object.getOwnPropertyDescriptor(globalThis, key)]))
  for (const [key, value] of Object.entries(globals)) {
    Object.defineProperty(globalThis, key, { configurable: true, writable: true, value })
  }
  const timers = new Map()
  let nextTimer = 0
  const { useSourcePreview } = loadTs(path.resolve(__dirname, '../src/features/studio/editor/useSourcePreview.ts'), {
    '../api': { studioApi: api, errorText: error => error.message },
    __globals: { window: {
      setTimeout: fn => { timers.set(++nextTimer, fn); return nextTimer },
      clearTimeout: timer => timers.delete(timer),
    } },
  })
  let state
  function Harness() {
    state = useSourcePreview('p1', React.useRef(null), React.useRef(null))
    return null
  }
  const root = require('react-dom/client').createRoot(window.document.createElement('div'))
  t.after(async () => {
    await act(async () => root.unmount())
    window.close()
    for (const [key, descriptor] of Object.entries(originals)) {
      if (descriptor) Object.defineProperty(globalThis, key, descriptor)
      else delete globalThis[key]
    }
  })
  await act(async () => root.render(React.createElement(Harness)))
  return {
    status: () => state.preview.status,
    prepare: () => act(async () => state.prepare()),
    start: () => act(async () => { void state.prepare() }),
    poll: async () => {
      const callback = timers.values().next().value
      assert.ok(callback, 'preview status poll was scheduled')
      timers.clear()
      await act(async () => callback())
    },
  }
}

test('a lost preparation response keeps following the conversion accepted by the server', async t => {
  const statuses = ['idle', 'running', 'completed']
  const preview = await mountPreview(t, {
    previewStatus: async () => ({ status: statuses.shift(), version: 'preview' }),
    preparePreview: async () => { throw new Error('response lost') },
  })
  await preview.prepare()
  assert.equal(preview.status(), 'running')
  await preview.poll()
  assert.equal(preview.status(), 'completed')
})

test('a backend restart unlocks preparation and lets the user try again', async t => {
  let attempt = 0
  const preview = await mountPreview(t, {
    previewStatus: async () => ({ status: 'idle' }),
    preparePreview: async () => ({ status: ++attempt === 1 ? 'queued' : 'completed' }),
  })
  await preview.prepare()
  assert.equal(preview.status(), 'queued')
  await preview.poll()
  assert.equal(preview.status(), 'idle')
  await preview.prepare()
  assert.equal(preview.status(), 'completed')
})

test('a failed start remains retryable if the server never accepted it', async t => {
  const preview = await mountPreview(t, {
    previewStatus: async () => ({ status: 'idle' }),
    preparePreview: async () => { throw new Error('not accepted') },
  })
  await preview.prepare()
  assert.equal(preview.status(), 'failed')
})

test('status polls start only after preparation acknowledges the request', async t => {
  let acknowledge
  const response = new Promise(resolve => { acknowledge = resolve })
  let reads = 0
  const preview = await mountPreview(t, {
    previewStatus: async () => ({ status: ++reads === 1 ? 'idle' : 'running' }),
    preparePreview: () => response,
  })
  await preview.start()
  assert.equal(preview.status(), 'queued')
  await preview.poll()
  assert.equal(reads, 1)
  await act(async () => acknowledge({ status: 'queued' }))
  await preview.poll()
  assert.equal(preview.status(), 'running')
})
