const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const React = require('react')
const ReactDOM = require('react-dom')
const { createRoot } = require('react-dom/client')
const { Window } = require('happy-dom')
const { loadTs } = require('./load-ts.cjs')

const FRONTEND_DIR = path.join(__dirname, '..')
const SRC_DIR = path.join(FRONTEND_DIR, 'src')
const UI_INDEX = path.join(SRC_DIR, 'ui/index.tsx')

const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms))

function setupDom() {
  const win = new Window()
  const prev = {
    window: global.window,
    document: global.document,
    HTMLElement: global.HTMLElement,
    Node: global.Node,
    IS_REACT_ACT_ENVIRONMENT: global.IS_REACT_ACT_ENVIRONMENT,
  }
  global.window = win
  global.document = win.document
  global.HTMLElement = win.HTMLElement
  global.Node = win.Node
  global.IS_REACT_ACT_ENVIRONMENT = true
  const container = win.document.createElement('div')
  win.document.body.appendChild(container)
  const root = createRoot(container)

  const toastMod = loadTs(path.join(SRC_DIR, 'ui/toast.ts'), {
    __globals: { window: win, document: win.document },
  })

  const ui = loadTs(UI_INDEX, {
    __globals: { window: win, document: win.document, HTMLElement: win.HTMLElement },
    react: { ...React, default: React },
    'react-dom': ReactDOM,
    antd: { ConfigProvider: ({ children }) => children },
    './ac.css': {},
    './toast': toastMod,
  })

  const cleanup = () => {
    React.act(() => {
      ui.destroyToasts()
      root.unmount()
    })
    win.close()
    global.window = prev.window
    global.document = prev.document
    global.HTMLElement = prev.HTMLElement
    global.Node = prev.Node
    global.IS_REACT_ACT_ENVIRONMENT = prev.IS_REACT_ACT_ENVIRONMENT
  }

  return { win, document: win.document, container, root, ui, toastMod, cleanup }
}

function listSourceFiles(dir) {
  const out = []
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name)
    if (entry.isDirectory()) out.push(...listSourceFiles(full))
    else if (/\.(ts|tsx)$/.test(entry.name)) out.push(full)
  }
  return out
}

test('acToast resets paused state when the last toast is dismissed while hovered so future toasts still auto-dismiss', async () => {
  const dom = setupDom()
  try {
    const { acToast, ToastHost, pauseToasts, dismissToast, destroyToasts, TOAST_EXIT_MS } = dom.toastMod
    const Host = dom.ui.ToastHost

    React.act(() => {
      dom.root.render(React.createElement(Host))
    })

    // Case 1: Dismiss last toast via close button / dismissToast while hovered (paused = true).
    let handle
    React.act(() => {
      handle = acToast.success('First toast', 0.1)
      pauseToasts()
    })
    assert.equal(dom.document.body.querySelectorAll('.ac-toast').length, 1)

    React.act(() => {
      dismissToast(handle.id)
    })
    await React.act(async () => { await wait(TOAST_EXIT_MS + 30) })
    assert.equal(dom.document.body.querySelector('.ac-toast-host'), null)

    // Subsequent toast must auto-dismiss without needing mouseleave.
    React.act(() => {
      acToast.info('Second toast', 0.08)
    })
    assert.equal(dom.document.body.querySelectorAll('.ac-toast').length, 1)
    await React.act(async () => { await wait(80 + TOAST_EXIT_MS + 60) })
    assert.equal(dom.document.body.querySelector('.ac-toast-host'), null, 'subsequent toast must auto-dismiss after empty queue')

    // Case 2: destroyToasts(key) on the last toast while hovered also resets paused.
    React.act(() => {
      acToast.loading({ key: 'op', content: 'Working', duration: 0 })
      pauseToasts()
      destroyToasts('op')
    })
    assert.equal(dom.document.body.querySelector('.ac-toast-host'), null)

    React.act(() => {
      acToast.success('Third toast', 0.08)
    })
    await React.act(async () => { await wait(80 + TOAST_EXIT_MS + 60) })
    assert.equal(dom.document.body.querySelector('.ac-toast-host'), null, 'toast after keyed destroy must auto-dismiss')
  } finally {
    dom.cleanup()
  }
})

test('Disclosure and exiting Dialog set inert attribute, and Segmented remeasures thumb when options change', async () => {
  const dom = setupDom()
  try {
    const { Disclosure, Dialog, Segmented, DIALOG_EXIT_MS } = dom.ui

    // 1. Disclosure inert when collapsed, removed when open
    React.act(() => {
      dom.root.render(React.createElement(Disclosure, { trigger: 'More', defaultOpen: false }, 'Secret'))
    })
    const body = dom.container.querySelector('.ac-expand-body')
    assert.equal(body.hasAttribute('inert'), true, 'collapsed Disclosure body must have inert attribute')
    React.act(() => {
      dom.container.querySelector('.ac-expand-trigger').click()
    })
    assert.equal(body.hasAttribute('inert'), false, 'open Disclosure body must remove inert attribute')

    // 2. Dialog sets inert while exiting
    React.act(() => {
      dom.root.render(React.createElement(Dialog, { open: true, onClose: () => {}, title: 'Confirm' }, 'Hi'))
    })
    const openDialog = dom.document.body.querySelector('.ac-dialog')
    assert.equal(openDialog.hasAttribute('inert'), false)

    React.act(() => {
      dom.root.render(React.createElement(Dialog, { open: false, onClose: () => {}, title: 'Confirm' }, 'Hi'))
    })
    const exitingDialog = dom.document.body.querySelector('.ac-dialog')
    assert.equal(exitingDialog.getAttribute('data-state'), 'exiting')
    assert.equal(exitingDialog.hasAttribute('inert'), true, 'exiting Dialog must have inert attribute')
    await React.act(async () => { await wait(DIALOG_EXIT_MS + 30) })

    // 3. Segmented remeasures thumb when options change with the same length (e.g. locale switch)
    const optsA = [{ value: 'a', label: 'A' }, { value: 'b', label: 'B' }]
    React.act(() => {
      dom.root.render(React.createElement(Segmented, { value: 'a', onChange: () => {}, options: optsA }))
    })
    const buttons = dom.container.querySelectorAll('.ac-seg button')
    Object.defineProperty(buttons[0], 'offsetLeft', { configurable: true, value: 4 })
    Object.defineProperty(buttons[0], 'offsetTop', { configurable: true, value: 4 })
    Object.defineProperty(buttons[0], 'offsetWidth', { configurable: true, value: 50 })
    Object.defineProperty(buttons[0], 'offsetHeight', { configurable: true, value: 28 })

    // Update options array with wider label (same length = 2)
    Object.defineProperty(buttons[0], 'offsetWidth', { configurable: true, value: 92 })
    const optsB = [{ value: 'a', label: 'Longer Label A' }, { value: 'b', label: 'Longer B' }]
    React.act(() => {
      dom.root.render(React.createElement(Segmented, { value: 'a', onChange: () => {}, options: optsB }))
    })
    const thumb = dom.container.querySelector('.ac-seg-thumb')
    assert.ok(thumb)
    assert.equal(thumb.style.width, '92px', 'Segmented thumb must remeasure when options change')
  } finally {
    dom.cleanup()
  }
})

test('PublishKit copy button uses tactile in-button confirmation with zero toast spam on success and acToast.error on failure', async () => {
  const dom = setupDom()
  try {
    let copyShouldSucceed = true
    const toastCalls = []
    const acToastMock = {
      success: (arg) => toastCalls.push(['success', arg]),
      error: (arg) => toastCalls.push(['error', arg]),
      warning: (arg) => toastCalls.push(['warning', arg]),
      info: (arg) => toastCalls.push(['info', arg]),
    }

    const PublishKit = loadTs(path.join(SRC_DIR, 'features/studio/PublishKit.tsx'), {
      __globals: { window: dom.win, document: dom.document },
      react: { ...React, default: React },
      antd: {
        Select: ({ value, onChange, options = [], ...rest }) => React.createElement(
          'select',
          { value, onChange: e => onChange?.(e.target.value), 'aria-label': rest['aria-label'] },
          options.map(o => React.createElement('option', { key: o.value, value: o.value }, o.label)),
        ),
      },
      '../../ui/toast': { acToast: acToastMock },
      '../../i18n': { default: { language: 'zh' }, t: (k) => (k === 'studio.workbench.transcript_copied' ? '已复制' : k) },
      '../../ui': dom.ui,
      '../../utils/externalLinks': { openExternalLink: async () => {} },
      './api': { studioApi: { variantCover: () => '', kitUrl: () => '/kit', video: () => '/v.mp4' } },
      './outputLanguages': { useOutputLanguages: () => [{ code: 'zh', native_name: '中文' }] },
      './outputShare': { copyText: async () => copyShouldSucceed },
      './nativeDownload': { isDesktopDownload: () => false, revealInFolder: async () => {}, saveLocalFile: async () => '', saveStudioExport: async () => '' },
      './ExportCover': { ExportCoverButton: () => null },
      '../../analytics/studio': { studioDownloadRequested: () => {}, observeStudioDownload: async (fn) => fn(), trackAutoChoiceOverridden: () => {} },
      '../../analytics/flags': { flagAssigned: () => false, useFlag: () => 'default' },
      './overrides': { markOutputTaken: () => {} },
      './publishPack': { captionWithCredit: (s) => s, savePublishPack: async () => 'browser' },
      './platformRegistry': { creatorUploadUrl: () => null },
      './platformLabel': { platformLabel: (s) => s },
      './domesticLauncher': { launchDomesticPublish: async () => ({ copied: true, mode: 'browser' }) },
    }).default

    let copiedEvents = 0
    React.act(() => {
      dom.root.render(React.createElement(PublishKit, {
        projectId: 'p1',
        job: { job_id: 'j1', status: 'completed' },
        post: { title: 'Title', description: 'Desc', tags: ['tag1'] },
        onPostChange: () => {},
        coverStamp: 0,
        onCoverChanged: () => {},
        onCopied: () => { copiedEvents += 1 },
      }))
    })

    const copyBtn = Array.from(dom.container.querySelectorAll('button')).find((b) =>
      b.textContent.includes('publish.composer.copy_btn') || b.textContent.includes('复制发布文案'),
    )
    assert.ok(copyBtn, 'expected copy button')

    await React.act(async () => {
      copyBtn.click()
      await Promise.resolve()
    })

    assert.equal(copiedEvents, 1)
    assert.equal(toastCalls.length, 0, 'successful copy must not emit a toast')
    assert.equal(copyBtn.getAttribute('data-copied'), 'true')
    assert.ok(copyBtn.classList.contains('ac-btn--copied'))
    assert.ok(copyBtn.textContent.includes('已复制'))
    const liveStatus = dom.container.querySelector('[role="status"][aria-live="polite"]')
    assert.ok(liveStatus, 'expected polite live status region for assistive technology')
    assert.equal(liveStatus.textContent, '发布文案已复制')

    // Failure path still reports via acToast.error
    copyShouldSucceed = false
    await React.act(async () => {
      copyBtn.click()
      await Promise.resolve()
    })
    assert.equal(toastCalls.length, 1)
    assert.equal(toastCalls[0][0], 'error')
  } finally {
    dom.cleanup()
  }
})

test('useModelSettings and modelSettingsCatalogActions use keyed acToast and avoid duplicate warning toasts', () => {
  const hookSrc = fs.readFileSync(path.join(SRC_DIR, 'features/settings/useModelSettings.ts'), 'utf8')
  const catalogSrc = fs.readFileSync(path.join(SRC_DIR, 'features/settings/modelSettingsCatalogActions.ts'), 'utf8')

  const uiIndexSrc = fs.readFileSync(UI_INDEX, 'utf8')
  assert.match(uiIndexSrc, /element\.closest\('\[inert\]'\)/, 'Dialog focus trap must exclude inert descendants')
  assert.match(hookSrc, /if\s*\(warned\s*&&\s*\(placement\s*!==\s*'settings_model'\s*\|\|\s*returned\)\)/, 'useModelSettings must only emit save warning toast when no persistent inline banner remains visible')

  for (const [name, src] of [['useModelSettings.ts', hookSrc], ['modelSettingsCatalogActions.ts', catalogSrc]]) {
    assert.doesNotMatch(src, /from\s+['"]antd['"]/, `${name} must not import message from antd`)
    assert.match(src, /MODEL_SETTINGS_SAVE_TOAST_KEY\s*=\s*['"]model-settings-save['"]/)
    assert.match(src, /MODEL_SETTINGS_TEST_TOAST_KEY\s*=\s*['"]model-settings-test['"]/)
    assert.doesNotMatch(src, /if\s*\(warn(?:ed)?\)\s*(?:message|acToast)\.warning/, `${name} must not emit unconditional duplicate warning toast when acceptWarning renders inline status`)
  }
})

test('no in-scope frontend source file imports or calls AntD message.*', () => {
  const excluded = new Set([
    'pages/HomePage.tsx',
    'pages/ProjectDetailPage.tsx',
    'components/ProjectCard.tsx',
    'features/studio/editor/EditorInspector.tsx',
  ])

  const offenders = []
  for (const file of listSourceFiles(SRC_DIR)) {
    const rel = path.relative(SRC_DIR, file).replace(/\\/g, '/')
    if (excluded.has(rel)) continue
    const content = fs.readFileSync(file, 'utf8')
    if (/\bmessage\.(success|error|warning|info|loading|destroy|open)\s*\(/.test(content)) {
      offenders.push(rel)
    }
    if (/import\s*\{[^}]*\bmessage\b[^}]*\}\s*from\s*['"]antd['"]/.test(content)) {
      offenders.push(rel)
    }
  }
  assert.deepEqual(offenders, [], `Found unmigrated AntD message usage in: ${offenders.join(', ')}`)
})
