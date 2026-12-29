const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const React = require('react')
const { renderToStaticMarkup } = require('react-dom/server')
const { runInSandbox } = require('./vm-sandbox.cjs')

const h = React.createElement

function loadTsModule(relPath, mocks = {}) {
  const abs = path.resolve(__dirname, relPath)
  const { outputText } = ts.transpileModule(fs.readFileSync(abs, 'utf8'), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020, jsx: ts.JsxEmit.ReactJSX },
    fileName: abs,
  })
  const exports = {}
  const req = (id) => {
    if (id in mocks) return mocks[id]
    if (id === 'react' || id === 'react/jsx-runtime') return require(id)
    throw new Error('unexpected import ' + id)
  }
  runInSandbox(outputText, { exports, require: req, console })
  return exports
}

const bilingualMod = loadTsModule('../src/features/studio/bilingualSrt.ts')

test('detectBilingualSrtText detects EN+ZH and AR+EN bilingual SRTs and ignores monolingual wrapped SRTs', () => {
  const bilingualSrt = [
    '1',
    '00:00:00,000 --> 00:00:03,000',
    'Hello everyone, welcome back.',
    '大家好，欢迎回来。',
  ].join('\n')
  assert.equal(bilingualMod.detectBilingualSrtText(bilingualSrt), true)

  const arEnSrt = [
    '1',
    '00:00:00,000 --> 00:00:03,000',
    'مرحبا بكم جميعا',
    'Welcome everyone',
  ].join('\n')
  assert.equal(bilingualMod.detectBilingualSrtText(arEnSrt), true)

  const esEnSrt = [
    '1',
    '00:00:00,000 --> 00:00:03,000',
    '¡Hola a todos, bienvenidos hoy!',
    'Hello everyone, welcome back today!',
  ].join('\n')
  assert.equal(bilingualMod.detectBilingualSrtText(esEnSrt), true)

  const ruEnSrt = [
    '1',
    '00:00:00,000 --> 00:00:03,000',
    'Привет всем, добро пожаловать!',
    'Hello everyone, welcome back!',
  ].join('\n')
  assert.equal(bilingualMod.detectBilingualSrtText(ruEnSrt), true)

  const monoWrappedSrt = [
    '1',
    '00:00:00,000 --> 00:00:03,000',
    'This is a long English sentence',
    'wrapped onto two lines.',
  ].join('\n')
  assert.equal(bilingualMod.detectBilingualSrtText(monoWrappedSrt), false)
})

test('hasBilingualCapability gates StudioEditor bilingual switch via progressive disclosure', () => {
  const baseDraft = {
    id: 'd1',
    title: 'Clip',
    hook: '',
    scenes: [{ id: 's1', label: 's1', start: 0, end: 5, evidence: '' }],
    language: 'source',
    aspect: 'portrait',
    layout: 'crop',
    subtitles: true,
    subtitle_mode: 'single',
    original_audio: true,
    revision: 1,
    updated_at: '',
    origin: 'manual',
  }
  const monoCues = [{ start: 0, end: 3, text: 'Hello world' }]
  assert.equal(bilingualMod.hasBilingualCapability(baseDraft, monoCues), false)

  const biCues = [{ start: 0, end: 3, text: '你好世界', source_text: 'Hello world' }]
  assert.equal(bilingualMod.hasBilingualCapability(baseDraft, biCues), true)

  assert.equal(bilingualMod.hasBilingualCapability({ ...baseDraft, language: 'zh' }, monoCues), true)
})

test('ImportPreferences hides bilingual switch for default source language and reveals it for target language or bilingual SRT', () => {
  let lastSwitchProps = null
  const ImportPreferences = loadTsModule('../src/features/studio/ImportPreferences.tsx', {
    'react-i18next': { useTranslation: () => ({ t: s => s }) },
    antd: {
      Select: (props) => h('select', { 'aria-label': props['aria-label'], value: props.value, onChange: () => {} }),
      Switch: (props) => {
        lastSwitchProps = props
        return h('button', { role: 'switch', 'aria-label': props['aria-label'], 'aria-checked': String(Boolean(props.checked)) })
      },
    },
    '../../i18n': { default: { language: 'zh' }, t: s => s },
    '../../ui': {
      acToast: { success: () => {} },
      Row: ({ label, children }) => h('div', null, h('span', null, label), children),
      Segmented: () => null,
    },
    '../../analytics/flags': { useFlag: () => true },
    '../../services/api': {
      settingsApi: {
        getAutoMotion: async () => ({ auto_motion_mode: 'top1' }),
        setAutoMotion: async () => ({ auto_motion_mode: 'top1' }),
      },
    },
    './types': { goalLabels: { auto: 'AI 自动匹配', content: '内容切片' } },
    './outputLanguages': { useOutputLanguages: () => [{ code: 'zh', native_name: '简体中文' }, { code: 'en', native_name: 'English' }] },
  }).default

  const baseValue = { goal: 'auto', language: 'source', subtitle_mode: 'single', aspect: null, duration: null, instruction: '' }

  // Hidden on default source language without bilingual SRT
  lastSwitchProps = null
  const htmlDefault = renderToStaticMarkup(h(ImportPreferences, { value: baseValue, onChange: () => {} }))
  assert.equal(lastSwitchProps, null)
  assert.ok(!htmlDefault.includes('studio.subtitle_mode.keep_original'))

  // Revealed when target language != 'source'
  const changes = []
  lastSwitchProps = null
  const htmlTranslated = renderToStaticMarkup(h(ImportPreferences, {
    value: { ...baseValue, language: 'zh' },
    onChange: next => changes.push(next),
  }))
  assert.ok(htmlTranslated.includes('studio.subtitle_mode.keep_original'))
  assert.ok(lastSwitchProps)
  lastSwitchProps.onChange(true)
  assert.equal(changes[0].subtitle_mode, 'bilingual')

  // Revealed when bilingualSrtDetected is true even if language === 'source'
  lastSwitchProps = null
  const htmlSrt = renderToStaticMarkup(h(ImportPreferences, {
    value: { ...baseValue, subtitle_mode: 'bilingual' },
    onChange: () => {},
    bilingualSrtDetected: true,
  }))
  assert.ok(htmlSrt.includes('studio.subtitle_mode.keep_original'))
  assert.equal(lastSwitchProps.checked, true)
})

test('all 20 UI locales include bilingual subtitle keys', () => {
  const localesDir = path.resolve(__dirname, '../src/i18n/locales')
  const files = fs.readdirSync(localesDir).filter(f => f.endsWith('.json')).sort()
  assert.equal(files.length, 21)
  for (const file of files) {
    const data = JSON.parse(fs.readFileSync(path.join(localesDir, file), 'utf8'))
    assert.ok(typeof data['studio.subtitle_mode.keep_original'] === 'string' && data['studio.subtitle_mode.keep_original'].length > 0, file)
    assert.ok(typeof data['studio.subtitle_mode.bilingual_toggle'] === 'string' && data['studio.subtitle_mode.bilingual_toggle'].length > 0, file)
  }
})
