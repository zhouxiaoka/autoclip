const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { loadTs } = require('./load-ts.cjs')

const certified = loadTs('certifiedPresets.ts', { '../../i18n': { t: text => text } })
const providers = loadTs('providers.ts', { '../../i18n': { t: text => text } })

test('certified providers include deepseek, dashscope, seed, and active sponsor apimart without demoting apimart', () => {
  for (const id of ['deepseek', 'dashscope', 'apimart', 'seed']) {
    assert.equal(certified.isCertifiedProvider(id), true, id)
  }
  assert.equal(certified.isCertifiedProvider('poyo'), false)
  // Active sponsor apimart must stay in recommendedSetupProviders()
  assert.ok(providers.recommendedSetupProviders().includes('apimart'))
})

test('certified models float to the top of picker options without dropping non-certified models', () => {
  const input = [
    { id: 'qwen-turbo' },
    { id: 'qwen-max' },
    { id: 'qwen-long' },
    { id: 'qwen-plus-latest' },
  ]
  const sorted = certified.sortModelsCertifiedFirst('dashscope', input)
  assert.deepEqual([...sorted.map(m => m.id)], ['qwen-max', 'qwen-plus-latest', 'qwen-turbo', 'qwen-long'])
  assert.equal(certified.isCertifiedModel('deepseek', 'deepseek-chat'), true)
  assert.equal(certified.isCertifiedModel('apimart', 'qwen3.8-flash'), true)
  assert.equal(certified.isCertifiedModel('apimart', 'gemini-3.8-flash'), true)
  assert.equal(certified.isCertifiedModel('apimart', 'gpt-4o-mini'), true)
  assert.equal(certified.isCertifiedModel('ollama', 'qwen2.5:14b'), true)
  assert.equal(certified.isCertifiedModel('ollama', 'qwen2.5:3b'), false)

  // #6a: apimart certified models must stay aligned with backend/presets/provider_presets.json default candidate
  const presetsJson = JSON.parse(
    fs.readFileSync(path.join(__dirname, '../../backend/presets/provider_presets.json'), 'utf8'),
  )
  const apimartDefault = presetsJson.providers.apimart.candidates.analysis[0]
  assert.equal(apimartDefault, 'qwen3.8-flash')
  assert.equal(certified.isCertifiedModel('apimart', apimartDefault), true)
})

test('active sponsor cards always surface an explicit Sponsor badge across all 20 locales (#6d)', () => {
  const catalogSrc = fs.readFileSync(path.join(__dirname, '../src/features/settings/ProviderCatalog.tsx'), 'utf8')
  const setupSrc = fs.readFileSync(path.join(__dirname, '../src/features/settings/FirstRunSetup.tsx'), 'utf8')
  assert.match(catalogSrc, /data-promo="sponsor"[^]*settings\.providers\.badge\.sponsor/)
  assert.match(setupSrc, /data-promo="sponsor"[^]*settings\.providers\.badge\.sponsor/)

  const localesDir = path.join(__dirname, '../src/i18n/locales')
  const localeFiles = fs.readdirSync(localesDir).filter(f => f.endsWith('.json')).sort()
  assert.equal(localeFiles.length, 21)
  for (const file of localeFiles) {
    const catalog = JSON.parse(fs.readFileSync(path.join(localesDir, file), 'utf8'))
    assert.ok(catalog['settings.providers.badge.sponsor'] && catalog['settings.providers.badge.sponsor'].trim(), `${file} missing sponsor badge`)
    assert.ok(catalog['settings.providers.badge.sponsor_offer'] && catalog['settings.providers.badge.sponsor_offer'].trim(), `${file} missing sponsor_offer badge`)
  }
})

test('cautionModelHint gently warns on tiny/experimental/low-tier models and stays quiet on certified models', () => {
  assert.equal(certified.cautionModelHint('deepseek', 'deepseek-chat'), null)
  assert.equal(certified.cautionModelHint('dashscope', 'qwen-plus'), null)
  assert.equal(certified.cautionModelHint('apimart', 'gpt-4o'), null)
  assert.equal(certified.cautionModelHint('gemini', 'gemini-2.5-flash'), null)

  assert.equal(certified.cautionModelHint('ollama', 'qwen2.5:3b'), 'settings.certified.weak_model_hint')
  assert.equal(certified.cautionModelHint('compatible', 'some-model-exp'), 'settings.certified.weak_model_hint')
  assert.equal(certified.cautionModelHint('gemini', 'gemini-1.5-pro-experimental'), 'settings.certified.weak_model_hint')
})

test('certified preset UI wiring and all 20 locale translations exist', () => {
  const settingsDir = path.join(__dirname, '../src/features/settings')
  for (const file of ['ModelPicker.tsx', 'ProviderCatalog.tsx', 'ProviderDetail.tsx']) {
    const src = fs.readFileSync(path.join(settingsDir, file), 'utf8')
    assert.match(src, /certifiedPresets/, file)
  }

  const localesDir = path.join(__dirname, '../src/i18n/locales')
  const localeFiles = fs.readdirSync(localesDir).filter(f => f.endsWith('.json')).sort()
  assert.equal(localeFiles.length, 21)
  for (const file of localeFiles) {
    const catalog = JSON.parse(fs.readFileSync(path.join(localesDir, file), 'utf8'))
    assert.ok(catalog['settings.certified.badge'] && catalog['settings.certified.badge'].trim(), `${file} missing badge`)
    assert.ok(catalog['settings.certified.weak_model_hint'] && catalog['settings.certified.weak_model_hint'].trim(), `${file} missing hint`)
  }
})
