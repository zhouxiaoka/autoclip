const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const React = require('react')
const { createRoot } = require('react-dom/client')
const { act } = require('react')
const { loadTs } = require('./load-ts.cjs')

const srcRoot = path.join(__dirname, '../src')

async function mountImportPreferences({
  value = {
    goal: 'auto',
    language: 'source',
    aspect: null,
    duration: null,
    instruction: '',
  },
  onChange = () => {},
  getAutoMotion = async () => ({ auto_motion_mode: 'top1' }),
  setAutoMotion = async mode => ({ auto_motion_mode: mode }),
} = {}) {
  const { Window } = await import('happy-dom')
  const win = new Window({ url: 'http://localhost/' })
  win.document.body.innerHTML = '<div id="root"></div>'
  const prevWindow = global.window
  const prevDocument = global.document
  const prevHTMLElement = global.HTMLElement
  const prevActEnv = global.IS_REACT_ACT_ENVIRONMENT
  global.window = win
  global.document = win.document
  global.HTMLElement = win.HTMLElement
  global.IS_REACT_ACT_ENVIRONMENT = true

  const toasts = []

  const Comp = loadTs(path.join(srcRoot, 'features/studio/ImportPreferences.tsx'), {
    'react-i18next': { useTranslation: () => ({ t: k => k }) },
    antd: {
      Select: () => null,
      Switch: () => null,
    },
    '../../i18n': {
      __esModule: true,
      default: { language: 'zh-CN' },
      t: k => k,
    },
    '../../ui': {
      acToast: {
        success: msg => toasts.push(['success', msg]),
        warning: msg => toasts.push(['warning', msg]),
      },
      Row: ({ label, hint, children }) =>
        React.createElement('div', { className: 'mock-row' },
          React.createElement('div', { className: 'mock-label' }, label),
          hint ? React.createElement('div', { className: 'mock-hint' }, hint) : null,
          children,
        ),
      Segmented: ({ value: activeVal, onChange: onSegChange, options, disabled }) =>
        React.createElement('div', { role: 'radiogroup' },
          options.map(opt =>
            React.createElement('button', {
              key: opt.value,
              type: 'button',
              role: 'radio',
              'aria-checked': activeVal === opt.value,
              'data-mode': opt.value,
              disabled,
              onClick: () => onSegChange(opt.value),
            }, opt.label),
          ),
        ),
    },
    '../../analytics/flags': { useFlag: () => true },
    '../../services/api': {
      settingsApi: {
        getAutoMotion,
        setAutoMotion,
      },
    },
    './outputLanguages': {
      useOutputLanguages: () => [],
    },
    __globals: { window: win, document: win.document },
  }).default

  const container = win.document.getElementById('root')
  const root = createRoot(container)
  await act(async () => {
    root.render(React.createElement(Comp, { value, onChange }))
  })

  const unmount = () => {
    act(() => { root.unmount() })
    global.window = prevWindow
    global.document = prevDocument
    global.HTMLElement = prevHTMLElement
    global.IS_REACT_ACT_ENVIRONMENT = prevActEnv
    win.close()
  }

  return { container, toasts, unmount }
}

test('ImportPreferences hydrates auto_motion_mode from GET /settings/automotion and persists via PUT on click', async () => {
  const putCalls = []
  const changes = []
  const { container, toasts, unmount } = await mountImportPreferences({
    onChange: next => changes.push(next),
    getAutoMotion: async () => ({ auto_motion_mode: 'all' }),
    setAutoMotion: async mode => {
      putCalls.push(mode)
      return { auto_motion_mode: mode }
    },
  })
  try {
    const seg = container.querySelector('[data-testid="automotion-mode-segmented"]')
    assert.ok(seg, 'automotion-mode-segmented must render in Preferences')
    assert.equal(seg.querySelector('[data-mode="all"]').getAttribute('aria-checked'), 'true')
    assert.ok(container.textContent.includes('automotion.mode.hint_all'))

    await act(async () => {
      seg.querySelector('[data-mode="off"]').click()
    })

    assert.deepEqual(putCalls, ['off'])
    assert.equal(changes.at(-1).auto_motion_mode, 'off')
    assert.equal(seg.querySelector('[data-mode="off"]').getAttribute('aria-checked'), 'true')
    assert.ok(container.textContent.includes('automotion.mode.hint_off'))
    assert.deepEqual(toasts, [['success', 'automotion.mode.saved']])
  } finally {
    unmount()
  }
})

test('ImportPreferences gracefully falls back to top1 when older backend returns 404 for /settings/automotion', async () => {
  const changes = []
  const { container, toasts, unmount } = await mountImportPreferences({
    onChange: next => changes.push(next),
    getAutoMotion: async () => { throw new Error('404 Not Found') },
    setAutoMotion: async () => { throw new Error('404 Not Found') },
  })
  try {
    const seg = container.querySelector('[data-testid="automotion-mode-segmented"]')
    assert.equal(seg.querySelector('[data-mode="top1"]').getAttribute('aria-checked'), 'true')
    assert.ok(container.textContent.includes('automotion.mode.hint_top1'))

    await act(async () => {
      seg.querySelector('[data-mode="all"]').click()
    })

    // Local selection still updates cleanly without throwing or emitting noisy error toasts
    assert.equal(changes.at(-1).auto_motion_mode, 'all')
    assert.equal(toasts.length, 0)
  } finally {
    unmount()
  }
})

test('CreativeImport passes optional auto_motion_mode in FormData and all 21 UI locales define automotion.mode.*', () => {
  const apiSrc = fs.readFileSync(path.join(srcRoot, 'services/api.ts'), 'utf8')
  const importSrc = fs.readFileSync(path.join(srcRoot, 'features/studio/CreativeImport.tsx'), 'utf8')
  assert.match(apiSrc, /getAutoMotion:[\s\S]*api\.get\('\/settings\/automotion'\)/)
  assert.match(apiSrc, /setAutoMotion:[\s\S]*api\.put\('\/settings\/automotion', \{ auto_motion_mode \}\)/)
  assert.match(importSrc, /if \(options\.auto_motion_mode\) body\.append\('auto_motion_mode', options\.auto_motion_mode\)/)

  const requiredKeys = [
    'automotion.mode.title',
    'automotion.mode.top1',
    'automotion.mode.all',
    'automotion.mode.off',
    'automotion.mode.hint_top1',
    'automotion.mode.hint_all',
    'automotion.mode.hint_off',
    'automotion.mode.saved',
  ]
  const localesDir = path.join(srcRoot, 'i18n/locales')
  const files = fs.readdirSync(localesDir).filter(f => f.endsWith('.json'))
  assert.equal(files.length, 21)
  for (const file of files) {
    const dict = JSON.parse(fs.readFileSync(path.join(localesDir, file), 'utf8'))
    for (const key of requiredKeys) {
      assert.ok(typeof dict[key] === 'string' && dict[key].trim().length > 0, `${file} missing ${key}`)
    }
  }
})
