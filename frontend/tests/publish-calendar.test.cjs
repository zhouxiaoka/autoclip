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

test('PublishCalendarPage, PublishClipPage, and PublishWeekPage use AntD Select and thin chevron arrows (no native <select> or crude triangles)', () => {
  const calSrc = fs.readFileSync(path.join(root, 'src/pages/PublishCalendarPage.tsx'), 'utf8')
  const clipSrc = fs.readFileSync(path.join(root, 'src/pages/PublishClipPage.tsx'), 'utf8')
  const weekSrc = fs.readFileSync(path.join(root, 'src/pages/PublishWeekPage.tsx'), 'utf8')

  for (const [name, src] of [
    ['PublishCalendarPage.tsx', calSrc],
    ['PublishClipPage.tsx', clipSrc],
    ['PublishWeekPage.tsx', weekSrc],
  ]) {
    assert.ok(!/<select[\s>]/.test(src), `${name} must not render native <select>`)
    assert.ok(src.includes('<Select'), `${name} must use AntD <Select>`)
    assert.ok(src.includes('popupMatchSelectWidth={false}'), `${name} must set popupMatchSelectWidth={false}`)
  }
  assert.ok(!calSrc.includes('◀') && !calSrc.includes('▶'), 'PublishCalendarPage must not use crude triangle characters')
  assert.ok(calSrc.includes('<LeftOutlined') && calSrc.includes('<RightOutlined'), 'PublishCalendarPage must use LeftOutlined/RightOutlined')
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
