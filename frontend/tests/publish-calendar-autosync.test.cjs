const { test, before, after, afterEach } = require('node:test')
const assert = require('node:assert/strict')
const path = require('node:path')
const React = require('react')
const { loadTs } = require('./load-ts.cjs')

const src = (file) => path.resolve(__dirname, '../src', file)

let browser, root, host

before(async () => {
  const { Window } = await import('happy-dom')
  browser = new Window()
  global.window = browser
  global.document = browser.document
  if (!global.navigator) global.navigator = browser.navigator
  global.IS_REACT_ACT_ENVIRONMENT = true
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

function record(overrides) {
  return {
    record_id: 'rec-1',
    request_id: 'rec-1',
    project_id: 'proj-1',
    project_name: 'Project',
    clip_id: 'clip-1',
    channel: 'upload_post',
    provider: 'upload_post',
    platforms: ['youtube'],
    title: 'Clip',
    visibility: 'public',
    mode: 'instant',
    status: 'pending',
    created_at: '2026-12-13T10:00:00Z',
    submitted_at: '2026-12-13T10:00:00Z',
    results: [],
    ...overrides,
  }
}

async function mountCalendar(records) {
  const calls = { list: 0, sync: 0 }
  // Stable t reference: the page's loadRecords callback depends on it.
  const t = (key) => key
  const useTranslation = () => ({ t })
  const { default: PublishCalendarPage } = loadTs(src('pages/PublishCalendarPage.tsx'), {
    __globals: { document: browser.document, window: browser },
    react: { ...React, default: React },
    'react-dom': require('react-dom'),
    'react-i18next': { useTranslation },
    'react-router-dom': {
      useNavigate: () => () => {},
      useSearchParams: () => [new URLSearchParams(), () => {}],
    },
    antd: {
      Select: ({ value, options = [] }) => React.createElement(
        'select',
        { value, onChange: () => {} },
        options.map((o) => React.createElement('option', { key: o.value, value: o.value }, o.label)),
      ),
    },
    '@ant-design/icons': { LeftOutlined: () => null, RightOutlined: () => null },
    '../ui': { Icon: { ChevronDown: () => null } },
    '../features/publish/PublishDetailDrawer': { default: () => null },
    '../features/publish/BatchScheduleDrawer': { default: () => null },
    '../publish/uploadPost': { platformLabel: (id) => id, readApiDetail: (_err, fallback) => fallback },
    '../ui/toast': { acToast: { success() {}, error() {} } },
    '../styles/publish-calendar.css': {},
    '../publish/publishRecordsApi': {
      publishRecordsApi: {
        list: async () => {
          calls.list += 1
          return { records, total: records.length }
        },
        sync: async () => {
          calls.sync += 1
          return { ok: true, synced_count: 0, records: [] }
        },
        retry: async () => ({}),
        cancel: async () => ({}),
      },
    },
  })
  host = document.body.appendChild(document.createElement('div'))
  root = require('react-dom/client').createRoot(host)
  await React.act(async () => root.render(React.createElement(PublishCalendarPage)))
  await React.act(async () => { await Promise.resolve() })
  return calls
}

test('recordNeedsSync stays true for intermediate remote states and respects scheduled time', () => {
  const { recordNeedsSync } = loadTs(src('publish/recordSync.ts'), {})
  const now = Date.parse('2026-12-13T12:00:00Z')
  for (const status of ['submitted', 'pending', 'processing', 'publishing', 'queued', 'uploading']) {
    assert.equal(recordNeedsSync(record({ status }), now), true, status)
  }
  for (const status of ['completed', 'partial', 'failed', 'interrupted', 'cancelled', 'not_found', '']) {
    assert.equal(recordNeedsSync(record({ status }), now), false, status)
  }
  assert.equal(recordNeedsSync(record({ status: 'scheduled', scheduled_at: '2026-12-13T11:59:00Z' }), now), true)
  assert.equal(recordNeedsSync(record({ status: 'scheduled', scheduled_at: '2026-12-13T12:01:00Z' }), now), false)
  assert.equal(recordNeedsSync(record({ status: 'scheduled', scheduled_at: null }), now), false)
})

test('calendar auto-sync runs when every loaded record is in an intermediate state', async () => {
  const calls = await mountCalendar([
    record({ record_id: 'rec-pending', status: 'pending' }),
    record({ record_id: 'rec-processing', status: 'processing' }),
  ])
  assert.ok(calls.list >= 1)
  assert.equal(calls.sync, 1)
})

test('calendar auto-sync does not run for terminal or future scheduled records only', async () => {
  const calls = await mountCalendar([
    record({ record_id: 'rec-done', status: 'completed' }),
    record({ record_id: 'rec-failed', status: 'failed' }),
    record({ record_id: 'rec-later', status: 'scheduled', scheduled_at: '2999-01-01T00:00:00Z' }),
  ])
  assert.ok(calls.list >= 1)
  assert.equal(calls.sync, 0)
})
