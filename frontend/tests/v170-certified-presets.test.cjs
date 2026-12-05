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
  assert.equal(certified.isCertifiedModel('apimart', 'gpt-4o-mini'), true)
  assert.equal(certified.isCertifiedModel('ollama', 'qwen2.5:14b'), true)
  assert.equal(certified.isCertifiedModel('ollama', 'qwen2.5:3b'), false)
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
  assert.equal(localeFiles.length, 20)
  for (const file of localeFiles) {
    const catalog = JSON.parse(fs.readFileSync(path.join(localesDir, file), 'utf8'))
    assert.ok(catalog['settings.certified.badge'] && catalog['settings.certified.badge'].trim(), `${file} missing badge`)
    assert.ok(catalog['settings.certified.weak_model_hint'] && catalog['settings.certified.weak_model_hint'].trim(), `${file} missing hint`)
  }
})
