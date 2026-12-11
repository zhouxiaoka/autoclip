const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')

const LOCALES_DIR = path.resolve(__dirname, '../src/i18n/locales')
const EXPECTED_LANGS = [
  'ar', 'de', 'en', 'es', 'fr', 'hi', 'id', 'it', 'ja', 'ko',
  'nl', 'pl', 'pt', 'ru', 'th', 'tr', 'uk', 'vi', 'zh-TW', 'zh',
]
const REQUIRED_KEYS = [
  '本机推荐',
  '极高',
  '接近 large-v3 准确度，速度提升 4–6 倍，推荐高配电脑使用',
]

test('WHISPER_MODELS and SpeechRecognitionConfig include large-v3-turbo and recommended badge', () => {
  const slotsSrc = fs.readFileSync(path.resolve(__dirname, '../src/features/settings/defaultModelSlots.ts'), 'utf8')
  assert.match(slotsSrc, /WHISPER_MODELS\s*=\s*\[[^\]]*'large-v3-turbo'[^\]]*\]/)

  const configSrc = fs.readFileSync(path.resolve(__dirname, '../src/components/SpeechRecognitionConfig.tsx'), 'utf8')
  assert.ok(configSrc.includes("'large-v3-turbo'"), 'SpeechRecognitionConfig fallback must include large-v3-turbo')
  assert.ok(configSrc.includes("t('本机推荐')"), 'SpeechRecognitionConfig must render localized recommended badge')

  const apiSrc = fs.readFileSync(path.resolve(__dirname, '../src/services/api.ts'), 'utf8')
  assert.ok(apiSrc.includes('recommended?: boolean'), 'WhisperModel type must expose recommended metadata')
  assert.ok(apiSrc.includes('getAsrCatalog'), 'speechApi must expose getAsrCatalog endpoint')
})

test('all 20 UI locales carry non-empty translations for large-v3-turbo and recommendation copy', () => {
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
