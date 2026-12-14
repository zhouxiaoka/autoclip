// Settings -> Labs manages experimental AutoMotion and Style Clone toggles.
const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')
const React = require('react')
const { runInSandbox } = require('./vm-sandbox.cjs')

const LANGS = ['zh', 'zh-TW', 'en', 'ja', 'ko', 'es', 'pt', 'ru', 'fr', 'id', 'tr', 'vi', 'de', 'it', 'pl', 'th', 'nl', 'uk', 'hi', 'ar']
const LABS_KEYS = [
  'settings.labs.nav',
  'settings.labs.title',
  'settings.labs.description',
  'settings.labs.automotion.title',
  'settings.labs.automotion.hint',
  'settings.labs.style_clone.title',
  'settings.labs.style_clone.hint',
]
const h = React.createElement
const { act } = React
const labsFile = path.resolve(__dirname, '../src/features/settings/LabsSettings.tsx')
const settingsPageFile = path.resolve(__dirname, '../src/pages/SettingsPage.tsx')

const state = {
  automotion_enabled: false,
  style_clone_enabled: false,
  failReads: false,
  failWrites: false,
  writes: [],
  flagOverrides: [],
  flagEnabledValue: false,
  errors: [],
}

const settingsApi = {
  getLabs: async () => {
    if (state.failReads) throw new Error('read failed')
    return {
      automotion_enabled: state.automotion_enabled,
      style_clone_enabled: state.style_clone_enabled,
    }
  },
  setLabs: async (body) => {
    state.writes.push({ ...body })
    if (state.failWrites) throw new Error('save failed')
    state.automotion_enabled = Boolean(body.automotion_enabled)
    state.style_clone_enabled = Boolean(body.style_clone_enabled)
    return {
      automotion_enabled: state.automotion_enabled,
      style_clone_enabled: state.style_clone_enabled,
    }
  },
}

function Switch({ checked, disabled, loading, onChange, 'aria-label': label }) {
  return h('button', {
    type: 'button',
    role: 'switch',
    'aria-label': label,
    'aria-checked': checked ? 'true' : 'false',
    disabled: !!(disabled || loading),
    onClick: () => { if (!disabled && !loading) onChange(!checked) },
  })
}

function Section({ title, description, children }) {
  return h('section', { 'data-title': title, 'data-description': description }, children)
}

function Row({ label, hint, children }) {
  return h('div', { className: 'ac-row' },
    h('div', { className: 'ac-row-label' }, h('b', null, label), hint ? h('small', null, hint) : null),
    h('div', { className: 'ac-row-control' }, children))
}

function Btn({ children, onClick }) {
  return h('button', { type: 'button', onClick }, children)
}

const message = {
  error(text) {
    state.errors.push(text)
  },
}

function loadLabsModule() {
  const { outputText } = ts.transpileModule(fs.readFileSync(labsFile, 'utf8'), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020, jsx: ts.JsxEmit.ReactJSX },
    fileName: labsFile,
  })
  const exports = {}
  const req = (id) => {
    if (id === 'react' || id === 'react/jsx-runtime') return require(id)
    if (id === 'react-i18next') return { useTranslation() {} }
    if (id === 'antd') return { Switch }
    if (id === '../../ui/toast') return { acToast: message }
    if (id === '../../i18n') return { t: value => value }
    if (id === '../../ui') return { Btn, Row, Section }
    if (id === '../../services/api') return { settingsApi }
    if (id === '../../analytics/flags') {
      return {
        flagEnabled: (name) => name === 'studio_template_cloner_v1' ? state.flagEnabledValue : false,
        setFlagOverride: (name, value) => {
          state.flagOverrides.push([name, value])
          if (name === 'studio_template_cloner_v1') state.flagEnabledValue = Boolean(value)
        },
      }
    }
    throw new Error('unexpected import ' + id)
  }
  runInSandbox(outputText, { exports, require: req, console })
  return exports.default
}

const LabsSettings = loadLabsModule()

let window
function installGlobals(values) {
  const saved = Object.keys(values).map(key => [key, Object.getOwnPropertyDescriptor(globalThis, key)])
  for (const [key, value] of Object.entries(values)) {
    Object.defineProperty(globalThis, key, { value, writable: true, configurable: true, enumerable: true })
  }
  return () => {
    for (const [key, descriptor] of saved) {
      if (descriptor) Object.defineProperty(globalThis, key, descriptor)
      else delete globalThis[key]
    }
  }
}

async function openDom() {
  const Window = (await import('happy-dom')).Window
  window = new Window({ url: 'http://localhost/' })
  return installGlobals({
    window,
    document: window.document,
    navigator: window.navigator,
    HTMLElement: window.HTMLElement,
    IS_REACT_ACT_ENVIRONMENT: true,
  })
}

function closeDom(restore) {
  try { window.happyDOM.abort?.(); window.close() } finally { restore(); window = undefined }
}

function reset() {
  state.automotion_enabled = false
  state.style_clone_enabled = false
  state.failReads = false
  state.failWrites = false
  state.writes = []
  state.flagOverrides = []
  state.flagEnabledValue = false
  state.errors = []
}

async function flush() {
  await act(async () => { await new Promise(resolve => setTimeout(resolve, 0)) })
}

function switchByLabel(host, label) {
  return [...host.querySelectorAll('button[role="switch"]')].find(node => node.getAttribute('aria-label') === label)
}

async function mountLabs() {
  const { createRoot } = require('react-dom/client')
  const host = document.createElement('div')
  document.body.appendChild(host)
  const root = createRoot(host)
  await act(async () => { root.render(h(LabsSettings)) })
  await flush()
  return {
    host,
    unmount: async () => {
      await act(async () => { root.unmount() })
      host.remove()
    },
  }
}

let gate = Promise.resolve()
function serial(name, fn) {
  test(name, async () => {
    const previous = gate
    let release
    gate = new Promise(resolve => { release = resolve })
    await previous
    const restore = await openDom()
    try {
      reset()
      await fn()
    } finally {
      closeDom(restore)
      release()
    }
  })
}

serial('toggling AutoMotion and Style Clone persists labs settings and syncs studio_template_cloner_v1', async () => {
  const view = await mountLabs()
  const section = view.host.querySelector('section')
  assert.equal(section.getAttribute('data-title'), 'settings.labs.title')
  assert.equal(section.getAttribute('data-description'), 'settings.labs.description')

  const autoSwitch = switchByLabel(view.host, 'settings.labs.automotion.title')
  const cloneSwitch = switchByLabel(view.host, 'settings.labs.style_clone.title')
  assert.ok(autoSwitch && cloneSwitch)
  assert.equal(autoSwitch.getAttribute('aria-checked'), 'false')
  assert.equal(cloneSwitch.getAttribute('aria-checked'), 'false')
  assert.deepEqual(state.flagOverrides, [])

  await act(async () => { autoSwitch.click() })
  await flush()
  assert.deepEqual(state.writes, [{ automotion_enabled: true, style_clone_enabled: false }])
  assert.equal(switchByLabel(view.host, 'settings.labs.automotion.title').getAttribute('aria-checked'), 'true')
  assert.deepEqual(state.flagOverrides, [])

  await act(async () => { switchByLabel(view.host, 'settings.labs.style_clone.title').click() })
  await flush()
  assert.deepEqual(state.writes, [
    { automotion_enabled: true, style_clone_enabled: false },
    { automotion_enabled: true, style_clone_enabled: true },
  ])
  assert.equal(switchByLabel(view.host, 'settings.labs.style_clone.title').getAttribute('aria-checked'), 'true')
  assert.deepEqual(state.flagOverrides, [
    ['studio_template_cloner_v1', true],
  ])
  await view.unmount()
})

serial('failed save rolls back optimistic state, preserves flag origin, and shows error toast', async () => {
  state.failWrites = true
  const view = await mountLabs()
  const cloneSwitch = switchByLabel(view.host, 'settings.labs.style_clone.title')
  await act(async () => { cloneSwitch.click() })
  await flush()

  assert.equal(switchByLabel(view.host, 'settings.labs.style_clone.title').getAttribute('aria-checked'), 'false')
  assert.deepEqual(state.flagOverrides, [])
  assert.deepEqual(state.errors, ['保存失败，请稍后重试'])
  await view.unmount()
})

serial('failed initial read offers retry and recovers when backend responds', async () => {
  state.failReads = true
  const view = await mountLabs()
  assert.equal(view.host.querySelector('[role="switch"]'), null)
  const retryButtons = [...view.host.querySelectorAll('button')].filter(b => b.textContent === '重试')
  assert.equal(retryButtons.length, 2)

  state.failReads = false
  state.automotion_enabled = true
  state.style_clone_enabled = true
  state.flagEnabledValue = true
  await act(async () => { retryButtons[0].click() })
  await flush()

  assert.equal(switchByLabel(view.host, 'settings.labs.automotion.title').getAttribute('aria-checked'), 'true')
  assert.equal(switchByLabel(view.host, 'settings.labs.style_clone.title').getAttribute('aria-checked'), 'true')
  assert.deepEqual(state.flagOverrides, [])
  await view.unmount()
})

test('SettingsPage gates labs nav and LabsSettings behind studio_labs_visible flag and labs_ui_forced', () => {
  const source = fs.readFileSync(settingsPageFile, 'utf8')
  const appIdx = source.indexOf("key: 'app'")
  const labsIdx = source.indexOf("key: 'labs'")
  const feedbackIdx = source.indexOf("key: 'feedback'")
  assert.ok(appIdx > 0 && labsIdx > appIdx && feedbackIdx > labsIdx, 'labs nav must sit between app and feedback')
  assert.ok(source.includes("useFlag('studio_labs_visible')"), 'SettingsPage must subscribe to studio_labs_visible')
  assert.ok(source.includes("labs_ui_forced"), 'SettingsPage must honor AUTOCLIP_LABS_UI backend override')
  assert.ok(source.includes("{active === 'labs' && labsVisible && <LabsSettings />}"), 'SettingsPage must gate LabsSettings render')
})

test('studio_labs_visible defaults fail-closed false, opens on PostHog remote flag, and closes on analytics opt-out', () => {
  const defaults = JSON.parse(fs.readFileSync(path.resolve(__dirname, '../src/analytics/flags.defaults.json'), 'utf8'))
  assert.equal(defaults.studio_labs_visible, false)

  const flagsFile = path.resolve(__dirname, '../src/analytics/flags.ts')
  const flagsSource = fs.readFileSync(flagsFile, 'utf8').replace(/import\.meta\.env/g, '({ VITE_APP_VERSION: "1.7.1" })')
  const { outputText } = ts.transpileModule(flagsSource, {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 },
    fileName: flagsFile,
  })
  const flagEnv = { analyticsOn: true, remoteFlags: {}, remoteListeners: new Set(), prefListeners: new Set() }
  const exports = {}
  const req = (id) => {
    if (id === 'react') return require('react')
    if (id === './flags.defaults.json') return { __esModule: true, default: defaults, ...defaults }
    if (id === './posthog') {
      return {
        isAnalyticsEnabled: () => flagEnv.analyticsOn,
        readLoadedFlag: (name) => flagEnv.remoteFlags[name],
        subscribeRemoteFlags: (cb) => { flagEnv.remoteListeners.add(cb); return () => flagEnv.remoteListeners.delete(cb) },
        onAnalyticsPreferenceChange: (cb) => { flagEnv.prefListeners.add(cb); return () => flagEnv.prefListeners.delete(cb) },
      }
    }
    throw new Error('unexpected import ' + id)
  }
  runInSandbox(outputText, { exports, require: req, console })
  const storeMap = new Map()
  exports.bindFlagStorage({
    getItem: (k) => storeMap.get(k) ?? null,
    setItem: (k, v) => { storeMap.set(k, v) },
    removeItem: (k) => { storeMap.delete(k) },
  })

  // 1. Default / offline: fail-closed false
  assert.equal(exports.flagEnabled('studio_labs_visible'), false)

  // 2. PostHog remote flag turns true -> Labs visible immediately
  flagEnv.remoteFlags.studio_labs_visible = true
  for (const cb of flagEnv.remoteListeners) cb()
  assert.equal(exports.flagEnabled('studio_labs_visible'), true)

  // 3. Analytics opt-out -> fail-closed false even if remote flag was previously true
  flagEnv.analyticsOn = false
  for (const cb of flagEnv.prefListeners) cb(false)
  assert.equal(exports.flagEnabled('studio_labs_visible'), false)

  // 4. Local override turns Labs on for local QA even when analytics is off
  exports.setFlagOverride('studio_labs_visible', true)
  assert.equal(exports.flagEnabled('studio_labs_visible'), true)
})

test('all 20 locale files contain non-empty translations for all settings.labs keys', () => {
  for (const lang of LANGS) {
    const catalog = JSON.parse(fs.readFileSync(path.join(__dirname, `../src/i18n/locales/${lang}.json`), 'utf8'))
    for (const key of LABS_KEYS) {
      assert.equal(typeof catalog[key], 'string', `${lang}: missing ${key}`)
      assert.ok(catalog[key].trim().length > 0, `${lang}: empty ${key}`)
    }
  }
})

serial('opening Labs cannot hide an enabled Studio clone entry or write an override', async () => {
  state.flagEnabledValue = true
  const view = await mountLabs()
  assert.equal(switchByLabel(view.host, 'settings.labs.style_clone.title').getAttribute('aria-checked'), 'true')
  assert.deepEqual(state.flagOverrides, [])
  assert.deepEqual(state.writes, [])
  await act(async () => { switchByLabel(view.host, 'settings.labs.automotion.title').click() })
  await flush()
  assert.equal(state.writes[0].style_clone_enabled, false)
  assert.equal(state.flagEnabledValue, true)
  await view.unmount()
})
