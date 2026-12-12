const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')

const root = path.join(__dirname, '..')
const read = file => fs.readFileSync(path.join(root, file), 'utf8')

test('AI settings exposes a bounded cloud concurrency control', () => {
  const ui = read('src/features/settings/AIModelSettings.tsx')
  assert.match(ui, /llm_max_concurrency/)
  assert.match(ui, /min=\{1\}/)
  assert.match(ui, /max=\{8\}/)
  assert.match(ui, /llm_max_concurrency_effective/)
  assert.match(ui, /llm_max_concurrency_range/)
})

test('model settings API persists concurrency for partial edits', () => {
  const api = read('src/features/settings/modelSettingsApi.ts')
  assert.match(api, /llm_max_concurrency\?: number/)
  assert.match(api, /'llm_max_concurrency'/)
})

test('all 21 locales define concurrency copy with matching interpolation', () => {
  const locales = fs.readdirSync(path.join(root, 'src/i18n/locales'))
    .filter(name => name.endsWith('.json'))
    .sort()
  assert.equal(locales.length, 21)
  const keys = [
    'settings.providers.llm_max_concurrency',
    'settings.providers.llm_max_concurrency_effective',
    'settings.providers.llm_max_concurrency_hint',
    'settings.providers.llm_max_concurrency_range',
    'settings.providers.llm_max_concurrency_safe',
  ]
  for (const name of locales) {
    const catalog = JSON.parse(fs.readFileSync(path.join(root, 'src/i18n/locales', name), 'utf8'))
    for (const key of keys) assert.ok(catalog[key]?.trim(), `${name}: ${key}`)
    const placeholders = [...catalog['settings.providers.llm_max_concurrency_effective']
      .matchAll(/{{\s*([^}]+)\s*}}/g)].map(match => match[1]).sort()
    assert.deepEqual(placeholders, ['effective', 'limit'], name)
  }
})
