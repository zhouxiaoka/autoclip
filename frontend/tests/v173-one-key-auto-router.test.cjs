const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')

const OVERVIEW_KEYS = [
  'settings.overview.connected_provider',
  'settings.overview.switch_provider',
  'settings.overview.analysis_ready',
  'settings.overview.vision_ready',
  'settings.overview.vision_subtitle_only',
  'settings.overview.transcription_cloud',
  'settings.overview.transcription_local',
  'settings.overview.cover_ai',
  'settings.overview.cover_local_frame',
  'settings.overview.advanced_custom_models',
]

test('AIModelSettings renders calm connected overview card, collapses DefaultModels under advanced disclosure, and avoids routing jargon', () => {
  const src = fs.readFileSync(
    path.join(__dirname, '../src/features/settings/AIModelSettings.tsx'),
    'utf8',
  )
  assert.match(src, /data-section="connected-overview"/)
  assert.match(src, /className="ac-overview-card ac-model-section"/)
  assert.match(src, /settings\.overview\.advanced_custom_models/)
  assert.doesNotMatch(src, /智能自动路由|自动路由|auto-router/i)

  const css = fs.readFileSync(
    path.join(__dirname, '../src/ui/ac.css'),
    'utf8',
  )
  assert.match(css, /\.ac-overview-card\s*\{\s*border:\s*1px solid var\(--ac-line\)/)
})

test('all 20 UI locales carry calm overview keys with zero routing jargon', () => {
  const localesDir = path.join(__dirname, '../src/i18n/locales')
  const localeFiles = fs.readdirSync(localesDir).filter(f => f.endsWith('.json'))
  assert.equal(localeFiles.length, 20)
  for (const file of localeFiles) {
    const data = JSON.parse(fs.readFileSync(path.join(localesDir, file), 'utf8'))
    for (const key of OVERVIEW_KEYS) {
      assert.equal(typeof data[key], 'string', `Missing ${key} in ${file}`)
      assert.ok(data[key].trim().length > 0, `Empty ${key} in ${file}`)
      assert.doesNotMatch(data[key], /智能自动路由|自动路由|auto-router/i, `Forbidden jargon in ${file}:${key}`)
    }
  }
})
