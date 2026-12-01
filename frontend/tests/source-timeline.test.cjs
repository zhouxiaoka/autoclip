const { test, before, after, afterEach } = require('node:test')
const assert = require('node:assert/strict')
const path = require('node:path')
const React = require('react')
const { loadTs } = require('./load-ts.cjs')

let browser, host, root, SourceTimeline
const source = id => `/api/v1/studio/${id}/source`
const scene = (id, start, end) => ({ id, label: id, start, end, evidence: '' })
const clip = (id, start_time, end_time) => ({ id, title: id, start_time, end_time })
const t = (key, values) => key.replace(/{{(\w+)}}/g, (_, name) => String(values[name]))

before(async () => {
  const { Window } = await import('happy-dom')
  browser = new Window({ url: 'http://localhost/' })
  global.window = browser
  global.document = browser.document
  if (!global.navigator) global.navigator = browser.navigator
  global.IS_REACT_ACT_ENVIRONMENT = true
  const ui = loadTs(path.resolve(__dirname, '../src/ui/index.tsx'), {
    'react-dom': require('react-dom'), antd: {}, './ac.css': {},
  })
  SourceTimeline = loadTs(path.resolve(__dirname, '../src/features/studio/SourceTimeline.tsx'), {
    'react-i18next': { useTranslation: () => ({ t }) },
    '../../ui': ui, '../../i18n': { t }, './api': { studioApi: { source } },
  }).default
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

function mount(drafts, clips = []) {
  const { createRoot } = require('react-dom/client')
  host = document.body.appendChild(document.createElement('div'))
  root = createRoot(host)
  React.act(() => root.render(React.createElement(SourceTimeline, { projectId: 'project', drafts, clips })))
  React.act(() => host.querySelector('summary').click())
  return host.querySelector('video')
}

function loadMetadata(video, duration) {
  Object.defineProperties(video, {
    duration: { configurable: true, value: duration },
    readyState: { configurable: true, value: 1 },
  })
  React.act(() => video.dispatchEvent(new browser.Event('loadedmetadata')))
}

function rangeButtons() {
  return Array.from(host.querySelectorAll('button[aria-pressed]'))
}

test('current draft scenes seek the same original video in source order, keeping the edit order intact', () => {
  const scenes = Object.freeze([scene('ending', 205, 211), scene('opening', 13, 19)])
  const drafts = [{ id: 'story', title: 'Story', scenes }, { id: 'other', title: 'Other', scenes: [scene('other', 16, 25)] }]
  const video = mount(drafts, [clip('unused candidate', '00:00:01', '00:00:08')])
  assert.equal(video.getAttribute('src'), source('project'))
  const buttons = rangeButtons()
  assert.equal(buttons.length, 3)
  React.act(() => buttons[0].click())
  React.act(() => buttons[2].click())
  loadMetadata(video, 240)
  assert.equal(video.currentTime, 205, 'the last selection before metadata wins')
  assert.equal(buttons[2].getAttribute('aria-pressed'), 'true')
  const marker = buttons[2].querySelector('.studio-timeline-track i')
  assert.ok(Math.abs(parseFloat(marker.style.left) - 100 * 205 / 240) < 0.001)
  assert.ok(Math.abs(parseFloat(marker.style.width) - 100 * 6 / 240) < 0.001)
  React.act(() => buttons[1].click())
  assert.equal(video.currentTime, 16)
  React.act(() => buttons[0].click())
  assert.equal(video.currentTime, 13)
  assert.equal(host.querySelector('video'), video)
  assert.deepEqual(scenes.map(item => item.id), ['ending', 'opening'])

  const select = host.querySelector('select')
  assert.equal(select.value, 'drafts')
  React.act(() => {
    select.value = 'clips'
    select.dispatchEvent(new browser.Event('change', { bubbles: true }))
  })
  const candidates = rangeButtons()
  assert.equal(candidates.length, 1)
  React.act(() => candidates[0].click())
  assert.equal(video.currentTime, 1)
})

test('old projects seek by legacy timecode and omit malformed or inverted intervals', () => {
  const video = mount([{ id: 'broken', title: 'Broken', scenes: [scene('invalid', 8, 7)] }], [
    clip('later', '01:00:12,500', '01:02:00,000'),
    clip('past EOF', '01:02:10', '01:02:20'),
    clip('invalid', 'bad', '00:00:09'),
    clip('backwards', '00:00:05', '00:00:02'),
    clip('first', '00:00:00.250', '00:00:04'),
  ])
  loadMetadata(video, 3700)
  const buttons = rangeButtons()
  assert.equal(buttons.length, 2)
  assert.match(buttons[1].textContent, /60:12\.5–61:40/)
  assert.equal(host.querySelector('select'), null)
  for (const [i, at] of [0.25, 3612.5].entries()) {
    React.act(() => buttons[i].click())
    assert.equal(video.currentTime, at)
  }
})

test('the original remains playable even when no cut can be located', () => {
  const video = mount([], [])
  assert.ok(video.controls)
  assert.equal(video.getAttribute('src'), source('project'))
  assert.deepEqual(rangeButtons(), [])
})
