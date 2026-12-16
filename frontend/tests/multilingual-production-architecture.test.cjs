const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { loadTs } = require('./load-ts.cjs')

const ROOT = path.resolve(__dirname, '..')
const LOCALES_DIR = path.join(ROOT, 'src/i18n/locales')
const EXPECTED_LANGS = [
  'ar', 'de', 'en', 'es', 'fr', 'hi', 'id', 'it', 'ja', 'ko',
  'nl', 'pl', 'pt', 'ru', 'th', 'tr', 'uk', 'vi', 'zh-TW', 'zh',
]
const REQUIRED_KEYS = [
  '文案语言',
  '按此语言重新生成文案',
  '已按所选语言重新生成文案',
  '文案生成失败，请稍后重试',
]

test('prioritizeOutputLanguages promotes active UI locale to top and keeps all 21 languages', () => {
  const mod = loadTs(path.join(ROOT, 'src/features/studio/outputLanguages.ts'), {
    react: require('react'),
    './api': { studioApi: { capabilities: async () => ({ output_languages: [] }) } },
    './types': {},
  })

  assert.equal(mod.FALLBACK_OUTPUT_LANGUAGES.length, 21)

  const ruFirst = mod.prioritizeOutputLanguages(mod.FALLBACK_OUTPUT_LANGUAGES, 'ru-RU')
  assert.equal(ruFirst[0].code, 'ru')
  assert.equal(ruFirst.length, 21)

  const twFirst = mod.prioritizeOutputLanguages(mod.FALLBACK_OUTPUT_LANGUAGES, 'zh-TW')
  assert.equal(twFirst[0].code, 'zh-Hant')
  assert.equal(twFirst.length, 21)
})

test('ImportPreferences, PlanEditDialog, and PublishKit wire dynamic output languages and copy regeneration', () => {
  const importPrefSrc = fs.readFileSync(path.join(ROOT, 'src/features/studio/ImportPreferences.tsx'), 'utf8')
  assert.ok(importPrefSrc.includes('useOutputLanguages'), 'ImportPreferences must use backend-driven useOutputLanguages')
  assert.ok(importPrefSrc.includes('ui_locale'), 'ImportPreferences must pass ui_locale')

  const planEditSrc = fs.readFileSync(path.join(ROOT, 'src/features/studio/PlanEditDialog.tsx'), 'utf8')
  assert.ok(planEditSrc.includes('useOutputLanguages'), 'PlanEditDialog must use backend-driven useOutputLanguages')
  assert.ok(planEditSrc.includes('ui_locale'), 'PlanEditDialog must pass ui_locale')

  const publishKitSrc = fs.readFileSync(path.join(ROOT, 'src/features/studio/PublishKit.tsx'), 'utf8')
  assert.ok(publishKitSrc.includes('regenerateVariantPost'), 'PublishKit must call regenerateVariantPost')
  assert.ok(
    publishKitSrc.includes("t('publish.composer.regenerate_copy')") || publishKitSrc.includes("t('按此语言重新生成文案')"),
    'PublishKit must render copy-language regeneration CTA',
  )
})

test('all 20 UI locales carry non-empty translations for copy-language regeneration labels', () => {
  for (const lang of EXPECTED_LANGS) {
    const file = path.join(LOCALES_DIR, `${lang}.json`)
    assert.ok(fs.existsSync(file), `Missing locale file ${lang}.json`)
    const catalog = JSON.parse(fs.readFileSync(file, 'utf8'))
    for (const key of REQUIRED_KEYS) {
      assert.equal(typeof catalog[key], 'string', `${lang}: missing key "${key}"`)
      assert.ok(catalog[key].trim().length > 0, `${lang}: empty key "${key}"`)
    }
  }
})
