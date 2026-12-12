const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')

const V174_KEYS = [
  'settings.overview.connect_new_provider',
  'settings.overview.current_provider_badge',
  'settings.overview.switched_provider',
  'settings.providers.switch_to_use',
  'settings.providers.set_as_default_provider',
  'obs.connection_details',
  'obs.auto_uses_connected_provider',
]

test('AIModelSettings overview card provides 1-click monochrome provider switcher dropdown and passes onSwitchPrimary to catalog', () => {
  const src = fs.readFileSync(
    path.join(__dirname, '../src/features/settings/AIModelSettings.tsx'),
    'utf8',
  )
  assert.match(src, /data-testid="overview-switch-provider-trigger"/)
  assert.match(src, /data-testid="overview-switch-provider-menu"/)
  assert.match(src, /data-testid="overview-connect-new-provider"/)
  assert.match(src, /m\.switchPrimaryProvider\(/)
  assert.match(src, /onSwitchPrimary=/)

  const catalogSrc = fs.readFileSync(
    path.join(__dirname, '../src/features/settings/ProviderCatalog.tsx'),
    'utf8',
  )
  assert.match(catalogSrc, /settings\.providers\.switch_to_use/)
  assert.match(catalogSrc, /className="ac-provider-switch-btn"/)

  const detailSrc = fs.readFileSync(
    path.join(__dirname, '../src/features/settings/ProviderDetail.tsx'),
    'utf8',
  )
  assert.match(detailSrc, /data-testid="provider-set-as-default"/)
  assert.match(detailSrc, /makePrimary:/)
})

test('ObsSettings collapses details when OBS is off, drops redundant recipients model rows, and uses calm single-line hint', () => {
  const obsSrc = fs.readFileSync(
    path.join(__dirname, '../src/features/settings/ObsSettings.tsx'),
    'utf8',
  )
  assert.match(obsSrc, /data-testid="obs-connection-details"/)
  assert.match(obsSrc, /obs\.auto_uses_connected_provider/)
  assert.doesNotMatch(obsSrc, /recipients\s*\?\?/)
  assert.doesNotMatch(obsSrc, /recipients\.map/)
})

test('index.css fixes light-theme Ant Design InputNumber background to use theme variables instead of hardcoded dark #2d2d2d', () => {
  const css = fs.readFileSync(path.join(__dirname, '../src/index.css'), 'utf8')
  const numberBlock = css.slice(css.indexOf('/* 数字输入框 */'), css.indexOf('/* 选择器样式 */'))
  assert.ok(numberBlock.includes('var(--ac-card)'), 'InputNumber must use var(--ac-card)')
  assert.ok(numberBlock.includes('var(--ac-ink)'), 'InputNumber must use var(--ac-ink)')
  assert.ok(!numberBlock.includes('#2d2d2d'), 'InputNumber must not hardcode dark #2d2d2d background')
})

test('recommendProviderSetup with replaceExisting switches primary provider even when previous provider had user-locked slots', () => {
  const { loadTs } = require('./load-ts.cjs')
  const { recommendProviderSetup } = loadTs('providerModelSetup.ts')
  const settings = {
    connections: [
      { id: 'dash', name: '阿里云百炼', provider: 'dashscope', base_url: 'https://dashscope.aliyuncs.com/compatible-mode/v1', has_key: true },
      { id: 'ds', name: 'DeepSeek', provider: 'deepseek', base_url: 'https://api.deepseek.com/v1', has_key: true },
    ],
    analysis: { connection_id: 'dash', model: 'qwen-plus', capability: 'auto', model_source: 'user' },
    vision: { connection_id: 'dash', model: 'qwen-vl-max', capability: 'multimodal', model_source: 'user' },
    transcription: { provider: 'cloud', connection_id: 'dash', model: 'qwen-audio-3.1-asr-flash', model_source: 'user' },
    cover: { connection_id: 'dash', model: 'wanx-v1', capability: 'auto', model_source: 'user' },
    cover_enabled: true,
    cover_follows_analysis: true,
    analysis_mode: 'text',
    prefer_local_cover: false,
  }
  const deepseekList = {
    source: 'live',
    preview: false,
    models: [
      { id: 'deepseek-chat', analysis: true, capability: 'text', kind: 'language' },
    ],
  }

  // Without replaceExisting, user-pinned DashScope slots stay preserved
  const kept = recommendProviderSetup(settings, settings.connections[1], deepseekList)
  assert.equal(kept.analysis.connection_id, 'dash')

  // With replaceExisting: true (1-click switch primary), DeepSeek takes over cleanly and unsupported optional slots fall back
  const switched = recommendProviderSetup(settings, settings.connections[1], deepseekList, { replaceExisting: true })
  assert.equal(switched.analysis.connection_id, 'ds')
  assert.equal(switched.analysis.model, 'deepseek-chat')
  assert.equal(switched.vision, null)
  assert.equal(switched.transcription.provider, 'whisper_local')
  assert.equal(switched.cover, null)
  assert.equal(switched.cover_enabled, false)
})

test('all 20 UI locales define the 7 v1.7.4 provider-switch and OBS keys without routing jargon', () => {
  const localesDir = path.join(__dirname, '../src/i18n/locales')
  const files = fs.readdirSync(localesDir).filter(f => f.endsWith('.json'))
  assert.equal(files.length, 21)
  for (const file of files) {
    const data = JSON.parse(fs.readFileSync(path.join(localesDir, file), 'utf8'))
    for (const key of V174_KEYS) {
      assert.equal(typeof data[key], 'string', `Missing ${key} in ${file}`)
      assert.ok(data[key].trim().length > 0, `Empty ${key} in ${file}`)
      assert.doesNotMatch(data[key], /智能自动路由|自动路由|auto-router/i, `Forbidden jargon in ${file}:${key}`)
    }
  }
})
