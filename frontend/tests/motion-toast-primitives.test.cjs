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
const UI_INDEX = path.join(FRONTEND_DIR, 'src/ui/index.tsx')
const INDEX_CSS = path.join(FRONTEND_DIR, 'src/index.css')
const AC_CSS = path.join(FRONTEND_DIR, 'src/ui/ac.css')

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

  const toastMod = loadTs(path.join(FRONTEND_DIR, 'src/ui/toast.ts'), {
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

  return { win, document: win.document, container, root, ui, cleanup }
}

const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms))

test('index.css defines unified motion tokens, cleans legacy neon bloat, and adds global reduced-motion safety net', () => {
  const css = fs.readFileSync(INDEX_CSS, 'utf8')
  for (const token of [
    '--ac-ease-spring:',
    '--ac-ease-snappy:',
    '--ac-ease-exit:',
    '--ac-dur-instant:',
    '--ac-dur-fast:',
    '--ac-dur-normal:',
    '--ac-dur-expand:',
  ]) {
    assert.ok(css.includes(token), `expected motion token ${token} in index.css`)
  }
  assert.ok(!css.includes('#4facfe'), 'legacy #4facfe neon blue must be removed from index.css')
  assert.ok(!css.includes('#00a8ff'), 'legacy #00a8ff hover blue must be removed from index.css')
  assert.ok(!css.includes('transition: all 0.3s ease'), 'legacy transition: all 0.3s ease must be removed from index.css')
  assert.match(css, /@media\s*\(prefers-reduced-motion:\s*reduce\)/)
})

test('Btn keeps label in DOM for fixed-width stability while loading and declares tactile press rule', () => {
  const acCss = fs.readFileSync(AC_CSS, 'utf8')
  assert.match(acCss, /\.ac-btn:active:not\(:disabled\)\s*\{\s*transform:\s*scale\(0\.985\)/)
  assert.match(acCss, /\.ac-btn--loading\s+\.ac-btn-label\s*\{\s*opacity:\s*0/)

  const dom = setupDom()
  try {
    const { Btn } = dom.ui
    React.act(() => {
      dom.root.render(React.createElement(Btn, { variant: 'cta', loading: false }, 'Save changes'))
    })
    const btn = dom.container.querySelector('button.ac-btn')
    assert.ok(btn)
    assert.equal(btn.disabled, false)
    assert.equal(btn.getAttribute('aria-busy'), null)
    assert.equal(btn.querySelector('.ac-btn-label').textContent, 'Save changes')
    assert.equal(btn.querySelector('.ac-btn-spinner'), null)

    React.act(() => {
      dom.root.render(React.createElement(Btn, { variant: 'cta', loading: true }, 'Save changes'))
    })
    assert.equal(btn.disabled, true)
    assert.equal(btn.getAttribute('aria-busy'), 'true')
    assert.ok(btn.classList.contains('ac-btn--loading'))
    // Label stays rendered in layout so button width never shifts.
    assert.equal(btn.querySelector('.ac-btn-label').textContent, 'Save changes')
    assert.ok(btn.querySelector('.ac-btn-spinner .spin'))
  } finally {
    dom.cleanup()
  }
})

test('Dialog transitions through entering -> open -> exiting -> unmounted and ignores backdrop clicks while exiting', async () => {
  const dom = setupDom()
  try {
    const { Dialog, DIALOG_ENTER_MS, DIALOG_EXIT_MS } = dom.ui
    let closes = 0
    const onClose = () => { closes += 1 }

    React.act(() => {
      dom.root.render(React.createElement(Dialog, { open: true, onClose, title: 'Settings' }, 'Body'))
    })
    const backdrop = dom.document.body.querySelector('.ac-dialog-backdrop')
    const dialog = dom.document.body.querySelector('.ac-dialog')
    assert.ok(backdrop && dialog)
    assert.equal(dialog.getAttribute('data-state'), 'entering')
    assert.equal(dialog.getAttribute('aria-modal'), 'true')

    await React.act(async () => { await wait(DIALOG_ENTER_MS + 30) })
    assert.equal(dialog.getAttribute('data-state'), 'open')

    // Trigger close -> enters exiting phase instead of hard-unmounting immediately.
    React.act(() => {
      dom.root.render(React.createElement(Dialog, { open: false, onClose, title: 'Settings' }, 'Body'))
    })
    const exitingBackdrop = dom.document.body.querySelector('.ac-dialog-backdrop')
    const exitingDialog = dom.document.body.querySelector('.ac-dialog')
    assert.ok(exitingBackdrop && exitingDialog, 'dialog stays mounted during exit transition')
    assert.equal(exitingDialog.getAttribute('data-state'), 'exiting')
    assert.equal(exitingDialog.getAttribute('aria-modal'), null, 'exiting dialog must release aria-modal')

    // Clicking backdrop while exiting must not fire onClose again.
    React.act(() => {
      exitingBackdrop.dispatchEvent(new dom.win.MouseEvent('mousedown', { bubbles: true }))
    })
    assert.equal(closes, 0)

    await React.act(async () => { await wait(DIALOG_EXIT_MS + 30) })
    assert.equal(dom.document.body.querySelector('.ac-dialog'), null, 'dialog unmounts after exit duration')
  } finally {
    dom.cleanup()
  }
})

test('Segmented gracefully falls back when offsetWidth is 0 and slides thumb when measured', () => {
  const dom = setupDom()
  try {
    const { Segmented } = dom.ui
    let selected = 'url'
    const options = [
      { value: 'url', label: 'Link' },
      { value: 'file', label: 'File' },
      { value: 'live', label: 'Live' },
    ]
    React.act(() => {
      dom.root.render(React.createElement(Segmented, {
        value: selected,
        onChange: (v) => { selected = v },
        options,
        ariaLabel: 'Import mode',
      }))
    })
    const group = dom.container.querySelector('.ac-seg')
    assert.ok(group)
    // In happy-dom default layout, offsetWidth === 0 -> graceful CSS fallback without thumb.
    assert.equal(group.classList.contains('ac-seg--measured'), false)
    assert.equal(group.querySelector('.ac-seg-thumb'), null)
    const buttons = group.querySelectorAll('button')
    assert.equal(buttons[0].getAttribute('aria-pressed'), 'true')

    // Simulate real browser layout measurements and re-render to verify sliding thumb.
    buttons.forEach((btn, idx) => {
      Object.defineProperty(btn, 'offsetLeft', { configurable: true, value: 3 + idx * 60 })
      Object.defineProperty(btn, 'offsetTop', { configurable: true, value: 3 })
      Object.defineProperty(btn, 'offsetWidth', { configurable: true, value: 58 })
      Object.defineProperty(btn, 'offsetHeight', { configurable: true, value: 28 })
    })

    React.act(() => {
      dom.root.render(React.createElement(Segmented, {
        value: 'file',
        onChange: (v) => { selected = v },
        options,
        ariaLabel: 'Import mode',
      }))
    })
    assert.equal(group.classList.contains('ac-seg--measured'), true)
    const thumb = group.querySelector('.ac-seg-thumb')
    assert.ok(thumb)
    assert.equal(thumb.style.width, '58px')
    assert.equal(thumb.style.transform, 'translate3d(63px, 3px, 0)')
  } finally {
    dom.cleanup()
  }
})

test('Skeleton, SkeletonCard variants, and SkeletonGrid render accessible shimmer structure', () => {
  const dom = setupDom()
  try {
    const { Skeleton, SkeletonCard, SkeletonGrid } = dom.ui
    React.act(() => {
      dom.root.render(
        React.createElement(
          React.Fragment,
          null,
          React.createElement(Skeleton, { variant: 'pill', width: 80, height: 24 }),
          React.createElement(SkeletonCard, { variant: 'row' }),
          React.createElement(SkeletonCard, { variant: 'video9x16' }),
          React.createElement(SkeletonGrid, { count: 3, variant: 'project', ariaLabel: 'Loading projects' }),
        ),
      )
    })
    assert.ok(dom.container.querySelector('.ac-skel--pill'))
    assert.ok(dom.container.querySelector('.ac-skel-row'))
    assert.ok(dom.container.querySelector('.ac-skel-card--video9x16'))
    const grid = dom.container.querySelector('[role="status"][aria-busy="true"]')
    assert.ok(grid)
    assert.equal(grid.getAttribute('aria-label'), 'Loading projects')
    assert.equal(grid.querySelectorAll('.ac-skel-card').length, 3)
  } finally {
    dom.cleanup()
  }
})

test('Disclosure supports uncontrolled toggle, controlled open, and triggerless soft-mist reveal', () => {
  const dom = setupDom()
  try {
    const { Disclosure } = dom.ui
    React.act(() => {
      dom.root.render(
        React.createElement(Disclosure, { trigger: 'Advanced options', defaultOpen: false }, 'Hidden panel'),
      )
    })
    const trigger = dom.container.querySelector('.ac-expand-trigger')
    const body = dom.container.querySelector('.ac-expand-body')
    assert.equal(trigger.getAttribute('aria-expanded'), 'false')
    assert.equal(body.getAttribute('data-open'), 'false')
    assert.equal(body.getAttribute('aria-hidden'), 'true')

    React.act(() => { trigger.click() })
    assert.equal(trigger.getAttribute('aria-expanded'), 'true')
    assert.equal(body.getAttribute('data-open'), 'true')
    assert.equal(body.getAttribute('aria-hidden'), null)

    // Triggerless controlled mode (e.g. UrlPreview / SmartRange drawer)
    React.act(() => {
      dom.root.render(React.createElement(Disclosure, { open: true }, 'Expanded content'))
    })
    assert.equal(dom.container.querySelector('.ac-expand-trigger'), null)
    assert.equal(dom.container.querySelector('.ac-expand-body').getAttribute('data-open'), 'true')
  } finally {
    dom.cleanup()
  }
})

test('acToast + ToastHost enforces max stack of 3, supports keyed upsert, hover-to-pause, and auto-dismiss', async () => {
  const dom = setupDom()
  try {
    const { acToast, ToastHost, MAX_VISIBLE_TOASTS } = dom.ui
    assert.equal(MAX_VISIBLE_TOASTS, 3)

    React.act(() => {
      dom.root.render(React.createElement(ToastHost))
    })
    assert.equal(dom.document.body.querySelector('.ac-toast-host'), null)

    // Push 4 toasts -> oldest transitions to exiting, leaving 3 active.
    React.act(() => {
      acToast.info('First', 0)
      acToast.success('Second', 0)
      acToast.warning('Third', 0)
      acToast.error('Fourth', 0)
    })
    const activeAfterFour = Array.from(dom.document.body.querySelectorAll('.ac-toast')).filter(
      (el) => el.getAttribute('data-state') !== 'exiting',
    )
    assert.equal(activeAfterFour.length, 3)
    assert.deepEqual(
      activeAfterFour.map((el) => el.querySelector('.ac-toast-content').textContent),
      ['Second', 'Third', 'Fourth'],
    )
    assert.equal(activeAfterFour[2].getAttribute('role'), 'alert')

    // Keyed upsert: loading -> success updates in place.
    React.act(() => {
      acToast.destroy()
      acToast.loading({ key: 'export', content: 'Exporting...', duration: 0 })
    })
    assert.ok(dom.document.body.querySelector('.ac-toast--loading .ac-toast-spin'))
    React.act(() => {
      acToast.success({ key: 'export', content: 'Export complete', duration: 0 })
    })
    const toasts = dom.document.body.querySelectorAll('.ac-toast')
    assert.equal(toasts.length, 1)
    assert.ok(toasts[0].classList.contains('ac-toast--success'))
    assert.equal(toasts[0].querySelector('.ac-toast-content').textContent, 'Export complete')

    // Auto-dismiss + hover-to-pause.
    React.act(() => {
      acToast.destroy()
      acToast.success('Quick note', 0.12)
    })
    const host = dom.document.body.querySelector('.ac-toast-host')
    assert.ok(host)
    // Pause on hover before auto-dismiss fires.
    React.act(() => {
      host.dispatchEvent(new dom.win.MouseEvent('mouseover', { bubbles: true }))
    })
    await React.act(async () => { await wait(160) })
    assert.equal(dom.document.body.querySelectorAll('.ac-toast').length, 1, 'toast stays open while hovered')

    // Resume on mouseleave -> auto-dismisses and unmounts after exit transition.
    React.act(() => {
      host.dispatchEvent(new dom.win.MouseEvent('mouseout', { bubbles: true }))
    })
    await React.act(async () => { await wait(360) })
    assert.equal(dom.document.body.querySelector('.ac-toast-host'), null, 'toast auto-dismisses after mouseleave')
  } finally {
    dom.cleanup()
  }
})

test('Calm Toast host is anchored top-right below navbar and slides gently from above', () => {
  const css = fs.readFileSync(path.join(__dirname, '..', 'src', 'ui', 'ac.css'), 'utf8')
  const hostMatch = css.match(/\.ac-toast-host\s*\{[^}]+\}/)
  assert.ok(hostMatch, '.ac-toast-host rule exists')
  assert.match(hostMatch[0], /top:\s*68px/)
  assert.match(hostMatch[0], /right:\s*20px/)
  assert.match(hostMatch[0], /flex-direction:\s*column/)
  assert.doesNotMatch(hostMatch[0], /bottom:/)
  assert.match(css, /@keyframes ac-toast-in[\s\S]*?translateY\(-8px\)\s*scale\(0\.97\)/)
})
