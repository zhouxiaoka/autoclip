'use strict'

const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const React = require('react')
const ts = require('typescript')
const { loadTs } = require('./load-ts.cjs')
const { runInSandbox } = require('./vm-sandbox.cjs')

const root = path.resolve(__dirname, '..')
const src = path.join(root, 'src')
const studioDir = path.join(src, 'features/studio')

const t = (key, values) => (
  values
    ? String(key).replace(/\{\{(\w+)\}\}/g, (_, k) => String(values[k] ?? ''))
    : String(key)
)
const i18nStub = { t, getLocale: () => 'zh' }

function flatten(node, out = []) {
  if (!node || typeof node !== 'object') return out
  if (Array.isArray(node)) {
    for (const item of node) flatten(item, out)
    return out
  }
  out.push(node)
  if (node.props?.children !== undefined) flatten(node.props.children, out)
  return out
}

function textOf(node) {
  if (node == null || typeof node === 'boolean') return ''
  if (typeof node === 'string' || typeof node === 'number') return String(node)
  if (Array.isArray(node)) return node.map(textOf).join('')
  if (typeof node === 'object') {
    if (typeof node.type === 'function') return textOf(node.type(node.props || {}))
    return textOf(node.props?.children)
  }
  return ''
}

function installDom(window) {
  const saved = ['window', 'document', 'navigator', 'HTMLElement', 'FormData', 'File', 'URL'].map(key => [key, Object.getOwnPropertyDescriptor(globalThis, key)])
  Object.defineProperty(globalThis, 'window', { value: window, writable: true, configurable: true })
  Object.defineProperty(globalThis, 'document', { value: window.document, writable: true, configurable: true })
  Object.defineProperty(globalThis, 'navigator', { value: window.navigator, writable: true, configurable: true })
  Object.defineProperty(globalThis, 'HTMLElement', { value: window.HTMLElement, writable: true, configurable: true })
  Object.defineProperty(globalThis, 'FormData', { value: window.FormData, writable: true, configurable: true })
  Object.defineProperty(globalThis, 'File', { value: window.File, writable: true, configurable: true })
  Object.defineProperty(globalThis, 'URL', { value: window.URL, writable: true, configurable: true })
  globalThis.IS_REACT_ACT_ENVIRONMENT = true
  return () => {
    for (const [key, descriptor] of saved) {
      if (descriptor) Object.defineProperty(globalThis, key, descriptor)
      else delete globalThis[key]
    }
  }
}

async function mountCreativeImport({ launcherEnabled, templatesEnabled = true }) {
  const { Window } = await import('happy-dom')
  const { createRoot } = require('react-dom/client')
  const window = new Window({ url: 'http://localhost/' })
  const restore = installDom(window)
  const h = React.createElement
  const inspectCalls = []
  const importCalls = []
  const ready = {
    analysis_mode: 'auto',
    ready: true,
    checks: {
      analysis: { ok: true, code: 'ok', repair: 'none' },
      transcription: { ok: true, code: 'ok', repair: 'none' },
      visual: { ok: true, code: 'ok', repair: 'none' },
      ffmpeg: { ok: true, code: 'ok', repair: 'none' },
    },
  }
  const mocks = {
    'react-i18next': { useTranslation() {} },
    '../../i18n': { default: { language: 'zh' }, t, getLocale: () => 'zh' },
    antd: { Select: () => null },
    'react-router-dom': { useNavigate: () => () => {} },
    '../../ui': {
      Btn: ({ children, onClick, variant, disabled, loading, ...rest }) => h('button', { type: 'button', onClick, disabled: !!(disabled || loading), 'data-variant': variant || '', ...rest }, children),
      Segmented: ({ onChange, options, ariaLabel }) => h('div', { 'data-segmented': ariaLabel || '' }, (options || []).map(o => h('button', { type: 'button', key: o.value, onClick: () => onChange(o.value) }, o.label))),
      Dialog: ({ open, onClose, title, description, children, footer, closable, closeLabel, className }) => open
        ? h('div', { role: 'dialog', className: className || '', 'aria-label': String(title) },
            h('div', { className: 'ac-dialog-head' },
              h('h3', null, title),
              closable ? h('button', { type: 'button', className: 'ac-dialog-close', 'aria-label': closeLabel || 'Close', onClick: onClose }, '×') : null,
            ),
            description ? h('p', null, description) : null,
            children,
            footer ? h('div', { className: 'ac-dialog-foot' }, footer) : null,
          )
        : null,
      StatusDot: ({ label }) => h('span', null, label),
      Skeleton: () => h('span', null),
      SkeletonGrid: () => h('div', null),
      Icon: {
        ChevronDown: () => h('svg', { width: 14, height: 14 }),
        Settings: () => h('svg', { width: 14, height: 14 }),
      },
    },
    './LiveReplayPicker': { default: () => null },
    './PlatformPicker': { default: ({ hideLegend }) => h('fieldset', { 'data-testid': 'platform-picker-mock', 'data-hide-legend': String(Boolean(hideLegend)) }, hideLegend ? null : h('span', { className: 'studio-platform-legend' }, '准备发布到哪里？')) },
    './TemplatePicker': { default: ({ hideLegend }) => h('fieldset', { 'data-testid': 'template-picker-mock', 'data-hide-legend': String(Boolean(hideLegend)) }, hideLegend ? null : h('legend', null, '剪辑风格')), chosenTemplate: v => v || "editorial", templateImportFields: () => ({}) },
    './StyleProbeLine': { default: () => null },
    './editingStyleSession': { readStyle: () => ({ key: '', result: null }) },
    './types': { defaultImportOptions: { goal: 'auto', language: 'source', aspect: null, duration: null, instruction: '' }, FIRST_WINDOW_END_SEC: 1800 },
    './ImportPreferences': { default: () => h('div', { 'data-testid': 'import-preferences-mock' }) },
    './ImportSetupCard': { default: () => null },
    './TranscriptionGatePrompt': { default: () => null },
    './CalmAsrChoiceCard': { default: () => null },
    './transcriptionRecovery': { isRecoveryCode: () => false, probeConfig: () => ({}) },
    './useTranscriptionRecovery': { useTranscriptionRecovery: () => [{ phase: 'idle', percent: null }, { open() {}, close() {}, install: async () => {}, retry: async () => {} }] },
    './BatchVideoImport': { default: () => null, batchSession: { items: [] } },
    '../settings/OutputCaptionsSetting': { OutputCaptionsSwitch: () => h('div', { 'data-testid': 'captions-switch-mock' }) },
    '../settings/OutputBrandingSetting': { OutputBrandingSwitch: () => h('div', { 'data-testid': 'branding-switch-mock' }) },
    './api': {
      studioApi: {
        inspectUrl: async (payload) => {
          inspectCalls.push(payload)
          return { title: 'Auto Preview Demo', duration: 600, thumbnail: 'https://example.com/t.jpg', preview_route: 'platform_subtitle', has_manual_subtitle: true, has_audio: true }
        },
        readiness: async () => ready,
        readinessProbe: async () => ready,
        import: async body => { importCalls.push(body); return { project_id: 'p-1' } },
      },
      errorText: String,
      errorCode: () => undefined,
    },
    '../../services/api': { speechApi: {} },
    '../../analytics/studio': { trackQuickOutputPlatforms() {}, trackAsrReadiness() {}, trackOneClickStarted() {}, trackImportPreviewShown() {}, trackOneClickUndone() {}, trackAutoChoiceOverridden() {} },
    '../../analytics/workflow': { telemetryId: () => 't-launcher' },
    '../../analytics/experience': { trackExperience() {} },
    '../../analytics/flags': {
      useFlag: name => {
        if (name === 'studio_one_click_launcher_v1') return launcherEnabled
        if (name === 'pkg_templates_v1') return templatesEnabled
        return false
      },
      flagEnabled: name => name === 'studio_one_click_launcher_v1' ? launcherEnabled : false,
      flagValue: () => 'button',
      flagAssigned: () => false,
      featureSnapshot: () => ({ studio_one_click_launcher_v1: launcherEnabled }),
    },
    './platformLabel': { platformLabel: id => id === 'douyin' ? '抖音' : id },
    './platformMemory': { hasSuccessHistory: () => false, readRememberedPlatforms: () => null, resolvePlatforms: () => ({ platforms: ['douyin'], source: 'user' }), samePlatforms: () => true, takeReuseImport: () => null, writeRememberedPlatforms() {} },
    './importPreferencesStore': { readImportPreferences: () => null },
    './settingsReturn': { SETTINGS_SAVED_EVENT: 'autoclip:model-settings-saved' },
    './etaModel': { estimate: () => ({ etaMin: 1 }) },
    './studio.css': {},
    './quick-output.css': {},
  }

  function loadStudio(file) {
    const abs = path.join(studioDir, file)
    const { outputText } = ts.transpileModule(fs.readFileSync(abs, 'utf8'), {
      compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020, jsx: ts.JsxEmit.ReactJSX },
      fileName: abs,
    })
    const exports = {}
    const req = (id) => {
      if (id in mocks) return mocks[id]
      if (id === 'react' || id === 'react/jsx-runtime') return require(id)
      if (id.startsWith('./')) {
        const stem = id.slice(2)
        const ext = fs.existsSync(path.join(studioDir, stem + '.tsx')) ? '.tsx' : '.ts'
        return loadStudio(stem + ext)
      }
      throw new Error('unexpected import ' + id)
    }
    runInSandbox(outputText, {
      exports, require: req, console, window, document: window.document, navigator: window.navigator,
      HTMLElement: window.HTMLElement, FormData: window.FormData, URL: window.URL, File: window.File,
      Promise, setTimeout, clearTimeout, queueMicrotask, AbortController,
    })
    return exports
  }

  const CreativeImport = loadStudio('CreativeImport.tsx').default
  const host = window.document.createElement('div')
  window.document.body.appendChild(host)
  const root = createRoot(host)
  await React.act(async () => { root.render(h(CreativeImport, { onImported: async () => {} })) })
  await React.act(async () => { await new Promise(r => setTimeout(r, 0)) })

  return {
    window,
    host,
    inspectCalls,
    importCalls,
    unmount: async () => {
      await React.act(async () => { root.unmount() })
      host.remove()
      try { window.happyDOM.abort?.(); window.close() } finally { restore() }
    },
  }
}

test('1-Click Launcher: StyleProbeLine hides placeholder unknown signals while loading or unresolved', () => {
  let snap = {
    key: 'url:https://youtu.be/abc',
    status: 'loading',
    result: null,
  }
  const StyleProbeLine = loadTs(path.join(src, 'features/studio/StyleProbeLine.tsx'), {
    '../../i18n': i18nStub,
    './editingStyle': {
      sceneKey: s => `editing_style.scene.${s}`,
      durationKey: s => `editing_style.duration.${s}`,
      paceKey: s => `editing_style.pace.${s}`,
      captionsKey: s => `editing_style.captions.${s}`,
    },
    './editingStyleSession': {
      readStyle: () => snap,
      subscribeStyle: () => () => {},
    },
  }, studioDir).default

  const origUseState = React.useState
  const origUseEffect = React.useEffect
  React.useState = init => [typeof init === 'function' ? init() : init, () => {}]
  React.useEffect = () => {}
  try {
    assert.equal(StyleProbeLine({ sourceKey: 'url:https://youtu.be/abc' }), null, 'loading state must not render noisy placeholder')

    snap = {
      key: 'url:https://youtu.be/abc',
      status: 'ready',
      result: {
        template: 'editorial',
        reason_code: 'default',
        signals: { scene: 'unknown', duration_bucket: 'unknown', pace: 'unknown', captions: 'unknown', people: 'unknown' },
      },
    }
    assert.equal(StyleProbeLine({ sourceKey: 'url:https://youtu.be/abc' }), null, 'all-unknown signals must not render 待定 text')

    snap = {
      key: 'url:https://youtu.be/abc',
      status: 'ready',
      result: {
        template: 'editorial',
        reason_code: 'seated_interview',
        signals: { scene: 'seated_interview', duration_bucket: 'medium', pace: 'calm', captions: 'zh', people: 'duo' },
      },
    }
    const resolved = StyleProbeLine({ sourceKey: 'url:https://youtu.be/abc' })
    assert.ok(resolved, 'resolved real signals render cleanly')
  } finally {
    React.useState = origUseState
    React.useEffect = origUseEffect
  }
})

test('1-Click Launcher: UrlPreview renders compact single-row strip with platform subtitle ETA pill and no second primary CTA', () => {
  const UrlPreview = loadTs(path.join(src, 'features/studio/UrlPreview.tsx'), {
    '../../i18n': i18nStub,
    '../../ui': { Btn: props => React.createElement('button', { 'data-variant': props.variant || '', ...props }, props.children) },
    './etaModel': { estimate: () => ({ etaMin: 1 }) },
    './importReadiness': { transcriptionEtaMinutes: () => 2 },
    './planningCopy': { VISUAL_SOURCE_TOO_LONG_MESSAGE: 'too_long' },
    './types': { FIRST_WINDOW_END_SEC: 1800 },
  }, studioDir).default

  const tree = UrlPreview({
    preview: {
      title: 'How AI Agents Work',
      duration: 600,
      thumbnail: 'https://example.com/thumb.jpg',
      preview_route: 'platform_subtitle',
      has_manual_subtitle: true,
    },
    onDismiss: () => {},
  })

  const fullText = textOf(tree)
  assert.match(fullText, /How AI Agents Work/)
  assert.match(fullText, /10:00/)
  assert.match(fullText, /有平台字幕 · 约 1 分钟/)

  const buttons = flatten(tree).filter(n => n.type === 'button' || typeof n.type === 'function')
  const ctaButtons = buttons.filter(b => b.props?.variant === 'cta')
  assert.equal(ctaButtons.length, 0, 'inline preview strip must not duplicate primary black CTA')
  assert.equal(buttons.length, 1, 'only subtle dismiss action renders on normal preview')
})

test('1-Click Launcher (flag ON): renders single-box launcher, auto-previews on paste, and polishes all 3 dialogs', async () => {
  const view = await mountCreativeImport({ launcherEnabled: true })
  try {
    assert.ok(view.host.querySelector('[data-testid="one-click-launcher"]'), 'single-box launcher should render when flag is true')
    assert.ok(view.host.querySelector('[data-testid="launcher-platform-pill"]'))
    assert.ok(view.host.querySelector('[data-testid="launcher-style-pill"]'))
    const langPill = view.host.querySelector('[data-testid="launcher-language-pill"]')
    assert.ok(langPill, 'output language pill renders on Home launcher toolbar')
    assert.ok(view.host.querySelector('[data-testid="launcher-options-pill"]'))
    assert.ok(view.host.querySelector('[data-testid="launcher-submit-btn"]'))
    assert.equal(view.host.querySelector('[data-testid="platform-picker-mock"]'), null, 'platform grid stays collapsed until pill clicked')
    assert.equal(view.host.querySelector('[data-testid="captions-switch-mock"]'), null, 'captions switch stays in options dialog')

    // Auto-preview immediately on paste without needing blur
    const textarea = view.host.querySelector('textarea')
    const pasteEvent = new view.window.Event('paste', { bubbles: true, cancelable: true })
    Object.defineProperty(pasteEvent, 'clipboardData', { value: { getData: () => 'https://www.youtube.com/watch?v=dQw4w9WgXcQ' } })
    await React.act(async () => { textarea.dispatchEvent(pasteEvent) })
    await React.act(async () => { await new Promise(r => setTimeout(r, 0)) })
    assert.equal(view.inspectCalls.length, 1, 'pasting a valid URL immediately triggers inspectUrl')
    assert.equal(view.inspectCalls[0].url, 'https://www.youtube.com/watch?v=dQw4w9WgXcQ')
    assert.ok(view.host.querySelector('[data-testid="url-preview"]'), 'inline URL preview strip renders after paste')

    // Platform dialog: closable ×, hideLegend=true (no duplicate heading), right-aligned footer
    await React.act(async () => { view.host.querySelector('[data-testid="launcher-platform-pill"]').click() })
    let dialog = view.host.querySelector('[role="dialog"]')
    assert.ok(dialog, 'platform dialog opens')
    assert.ok(dialog.querySelector('.ac-dialog-close[aria-label="关闭"]'), 'platform dialog has top-right close button')
    assert.equal(dialog.querySelector('[data-testid="platform-picker-mock"]').getAttribute('data-hide-legend'), 'true', 'platform dialog suppresses duplicate inner legend')
    assert.ok(dialog.querySelector('.ac-launcher-dialog-foot.is-end'), 'platform dialog right-aligns 完成 button')
    await React.act(async () => { dialog.querySelector('.ac-dialog-close').click() })
    assert.equal(view.host.querySelector('[role="dialog"]'), null, 'clicking × closes platform dialog')

    // Style dialog: closable ×, hideLegend=true (no duplicate heading), right-aligned footer
    await React.act(async () => { view.host.querySelector('[data-testid="launcher-style-pill"]').click() })
    dialog = view.host.querySelector('[role="dialog"]')
    assert.ok(dialog, 'style dialog opens')
    assert.ok(dialog.querySelector('.ac-dialog-close[aria-label="关闭"]'), 'style dialog has top-right close button')
    assert.equal(dialog.querySelector('[data-testid="template-picker-mock"]').getAttribute('data-hide-legend'), 'true', 'style dialog suppresses duplicate inner legend')
    assert.ok(dialog.querySelector('.ac-launcher-dialog-foot.is-end'), 'style dialog right-aligns 完成 button')
    await React.act(async () => { dialog.querySelector('.ac-dialog-close').click() })

    // Language dialog: 1-click output language switch updates pill mode & code
    await React.act(async () => { view.host.querySelector('[data-testid="launcher-language-pill"]').click() })
    dialog = view.host.querySelector('[role="dialog"]')
    assert.ok(dialog && dialog.querySelector('[data-testid="launcher-language-dialog"]'), 'output language dialog opens')
    const enOpt = dialog.querySelector('[data-testid="launcher-language-option-en"]')
    assert.ok(enOpt, 'English output language option renders')
    await React.act(async () => { enOpt.click() })
    assert.equal(view.host.querySelector('[role="dialog"]'), null, 'picking an output language closes dialog')
    assert.equal(view.host.querySelector('[data-testid="launcher-language-pill"]').getAttribute('data-output-language-mode'), 'explicit')
    assert.equal(view.host.querySelector('[data-testid="launcher-language-pill"]').getAttribute('data-output-language-code'), 'en')

    // Options dialog: closable ×, space-between footer (恢复自动 left, 完成 right)
    await React.act(async () => { view.host.querySelector('[data-testid="launcher-options-pill"]').click() })
    dialog = view.host.querySelector('[role="dialog"]')
    assert.ok(dialog, 'options dialog opens')
    assert.ok(dialog.querySelector('.ac-dialog-close[aria-label="关闭"]'), 'options dialog has top-right close button')
    assert.ok(dialog.querySelector('[data-testid="captions-switch-mock"]'))
    assert.ok(dialog.querySelector('[data-testid="branding-switch-mock"]'))
    assert.ok(dialog.querySelector('.ac-launcher-dialog-foot:not(.is-end)'), 'options dialog uses space-between footer')
  } finally {
    await view.unmount()
  }
})

test('1-Click Launcher (flag OFF): cleanly falls back to classic full-form layout', async () => {
  const view = await mountCreativeImport({ launcherEnabled: false })
  try {
    assert.equal(view.host.querySelector('[data-testid="one-click-launcher"]'), null, 'launcher does not render when flag is false')
    assert.ok(view.host.querySelector('[data-segmented="导入来源"]'), 'classic source segmented control renders')
    assert.ok(view.host.querySelector('[data-testid="platform-picker-mock"]'), 'classic expanded platform picker renders')
    assert.ok(view.host.querySelector('[data-testid="captions-switch-mock"]'), 'classic inline captions switch renders')
  } finally {
    await view.unmount()
  }
})

test('1-Click Launcher: flag default is true and all 20 locales carry all launcher + flag keys', () => {
  const defaults = JSON.parse(fs.readFileSync(path.join(src, 'analytics/flags.defaults.json'), 'utf8'))
  assert.equal(defaults.studio_one_click_launcher_v1, true)

  const localesDir = path.join(src, 'i18n/locales')
  const files = fs.readdirSync(localesDir).filter(f => f.endsWith('.json'))
  assert.equal(files.length, 21)
  const requiredKeys = [
    '自动匹配',
    '风格：{{name}}',
    '松开鼠标以导入视频',
    '粘贴 B 站 / YouTube 链接，或拖拽本地视频到这里',
    '本地文件',
    '偏好',
    '可选：附带 SRT 字幕文件',
    '有平台字幕',
    '约 {{minutes}} 分钟',
    '一键单框启动器',
    '关闭',
  ]
  for (const file of files) {
    const data = JSON.parse(fs.readFileSync(path.join(localesDir, file), 'utf8'))
    for (const key of requiredKeys) {
      assert.ok(typeof data[key] === 'string' && data[key].trim().length > 0, `${file} missing ${key}`)
      if (key.includes('{{name}}')) assert.match(data[key], /\{\{name\}\}/, `${file} missing {{name}} placeholder`)
      if (key.includes('{{minutes}}')) assert.match(data[key], /\{\{minutes\}\}/, `${file} missing {{minutes}} placeholder`)
    }
  }
})
