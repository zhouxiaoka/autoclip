const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')

const root = path.join(__dirname, '..')
const read = (file) => fs.readFileSync(path.join(root, file), 'utf8')

test('Header exposes primary /calendar nav entry and App mounts PublishCalendarPage', () => {
  const header = read('src/components/Header.tsx')
  const app = read('src/App.tsx')
  assert.match(header, /navigate\('\/calendar'\)/)
  assert.match(header, /publish\.calendar\.title/)
  assert.match(app, /path="\/calendar"/)
  assert.match(app, /PublishCalendarPage/)
})

test('PublishCalendarPage supports month/week/list views, auto-sync, and detail drawer actions', () => {
  const page = read('src/pages/PublishCalendarPage.tsx')
  const drawer = read('src/features/publish/PublishDetailDrawer.tsx')
  const api = read('src/publish/publishRecordsApi.ts')

  assert.match(page, /'month', 'week', 'list'/)
  assert.match(page, /publishRecordsApi\.sync/)
  assert.match(page, /PublishDetailDrawer/)
  assert.match(drawer, /onRetryPlatforms/)
  assert.match(drawer, /onCancelRecord/)
  assert.match(drawer, /openExternalLink/)
  assert.match(api, /\/publish\/records\/sync/)
  assert.match(api, /\/retry/)
})

test('all 21 locales define publish.calendar.title and publish.calendar.sync_done with {{count}}', () => {
  const locales = fs.readdirSync(path.join(root, 'src/i18n/locales')).filter((n) => n.endsWith('.json')).sort()
  assert.equal(locales.length, 21)
  for (const name of locales) {
    const data = JSON.parse(fs.readFileSync(path.join(root, 'src/i18n/locales', name), 'utf8'))
    assert.ok(data['publish.calendar.title']?.trim(), `${name}: title`)
    assert.match(data['publish.calendar.sync_done'] || '', /\{\{count\}\}/, `${name}: sync_done`)
  }
})
