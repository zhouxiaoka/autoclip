'use strict'

const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const React = require('react')
const ts = require('typescript')
const { runInSandbox } = require('./vm-sandbox.cjs')

const root = path.resolve(__dirname, '..')
const src = path.join(root, 'src')

const t = (key, values) => (
  values
    ? String(key).replace(/\{\{(\w+)\}\}/g, (_, k) => String(values[k] ?? ''))
    : String(key)
)

function installDom(window) {
  const saved = ['window', 'document', 'navigator', 'HTMLElement', 'HTMLInputElement', 'Event', 'FormData', 'File', 'URL'].map(key => [key, Object.getOwnPropertyDescriptor(globalThis, key)])
  Object.defineProperty(globalThis, 'window', { value: window, writable: true, configurable: true })
  Object.defineProperty(globalThis, 'document', { value: window.document, writable: true, configurable: true })
  Object.defineProperty(globalThis, 'navigator', { value: window.navigator, writable: true, configurable: true })
  Object.defineProperty(globalThis, 'HTMLElement', { value: window.HTMLElement, writable: true, configurable: true })
  Object.defineProperty(globalThis, 'HTMLInputElement', { value: window.HTMLInputElement, writable: true, configurable: true })
  Object.defineProperty(globalThis, 'Event', { value: window.Event, writable: true, configurable: true })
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

function loadModule(absPath, mocks, window) {
  const { outputText } = ts.transpileModule(fs.readFileSync(absPath, 'utf8'), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020, jsx: ts.JsxEmit.ReactJSX },
    fileName: absPath,
  })
  const exports = {}
  const req = (id) => {
    if (id in mocks) return mocks[id]
    if (id === 'react' || id === 'react/jsx-runtime') return require(id)
    if (id.endsWith('.css')) return {}
    if (id.startsWith('./') || id.startsWith('../')) {
      const base = path.resolve(path.dirname(absPath), id)
      for (const ext of ['', '.tsx', '.ts']) {
        if (fs.existsSync(base + ext) && fs.statSync(base + ext).isFile()) {
          return loadModule(base + ext, mocks, window)
        }
      }
    }
    throw new Error(`unexpected import ${id} from ${absPath}`)
  }
  runInSandbox(outputText, {
    exports,
    require: req,
    console,
    window,
    document: window.document,
    navigator: window.navigator,
    HTMLElement: window.HTMLElement,
    FormData: window.FormData,
    URL: window.URL,
    File: window.File,
    Promise,
    setTimeout,
    clearTimeout,
    queueMicrotask,
    AbortController,
    IntersectionObserver: globalThis.IntersectionObserver,
  })
  return exports
}

const SAMPLE_ITEMS = [
  {
    id: 'editorial',
    name: { zh: '酸橙跳词', en: 'Editorial' },
    desc: { zh: '杂志级干货口播字幕', en: 'Editorial talking head' },
    tags: ['knowledge'],
    category: 'knowledge',
    order: 10,
    version: '1.0.0',
    source: 'builtin',
    installed: true,
    removable: false,
    update_available: false,
    latest_version: '1.0.0',
    poster_url: '/api/v1/studio/templates/editorial/poster',
    preview_mp4_url: null,
    preview_webm_url: null,
  },
  {
    id: 'split_headline_pop',
    name: { zh: '分屏爆字', en: 'Split Headline Pop' },
    desc: { zh: '上下分屏强钩子标题', en: 'Split screen bold pop' },
    tags: ['knowledge', 'hook'],
    category: 'knowledge',
    order: 20,
    version: '1.0.0',
    source: 'installed',
    installed: true,
    removable: true,
    update_available: false,
    latest_version: '1.0.0',
    poster_url: '/api/v1/studio/templates/split_headline_pop/poster',
    preview_mp4_url: null,
    preview_webm_url: null,
  },
  {
    id: 'depth_cut',
    name: { zh: '穿影巨幕', en: 'Depth Cut' },
    desc: { zh: '景深巨字穿过人像', en: 'Depth title behind subject' },
    tags: ['interview', '3d'],
    category: 'interview',
    order: 30,
    version: '1.0.0',
    source: 'remote',
    installed: false,
    removable: false,
    update_available: false,
    latest_version: '1.0.0',
    poster_url: '/api/v1/studio/templates/depth_cut/poster',
    preview_mp4_url: null,
    preview_webm_url: null,
  },
  {
    id: 'pip_battle',
    name: { zh: '画中画战局', en: 'PiP Battle' },
    desc: { zh: '游戏直播高光画中画', en: 'Gaming highlight PiP' },
    tags: ['gaming'],
    category: 'gaming',
    order: 40,
    version: '1.0.0',
    source: 'remote',
    installed: false,
    removable: false,
    update_available: false,
    latest_version: '1.0.0',
    poster_url: '/api/v1/studio/templates/pip_battle/poster',
    preview_mp4_url: null,
    preview_webm_url: null,
  },
]

test('HomeStyleCurtainWall: remote tile requires explicit download button click (no accidental download) and guards concurrent selection race', async () => {
  const { Window } = await import('happy-dom')
  const window = new Window({ url: 'http://localhost/' })
  const restore = installDom(window)
  const { createRoot } = require('react-dom/client')
  const h = React.createElement

  const installCalls = []
  let resolveInstall = null
  const selectedCalls = []

  const mocks = {
    'react-i18next': { useTranslation() {} },
    '../../i18n': { t, getLocale: () => 'zh' },
    '../../ui': { acToast: { error() {}, success() {} } },
    '../../analytics/studio': {
      trackTemplateOverride() {},
      trackTemplatePickerShown() {},
      trackTemplatePreviewFailed() {},
      trackTemplatePreviewPlayed() {},
    },
    '../../analytics/workflow': { telemetryId: () => 'flow_test_1' },
    '../studio/editingStyle': {
      chosenTemplate: id => id || 'editorial',
      isBuiltinTemplate: id => id === 'editorial',
    },
    '../studio/editingStyleCatalogUtils': {
      assignPreview() {},
      classifyPreviewError: () => 'decode',
      fallbackPreviewUrl: () => '',
      previewUrl: (_n, u) => u.mp4 || u.webm || '',
      resolveTemplateDisplayName: item => item.name.zh,
      tryFallbackPreview: () => false,
    },
    '../studio/editingStyleSession': { readStyle: () => ({ key: null, result: null, latencyMs: 0 }) },
    '../studio/editingStyleMedia': {
      loadStylePreview: async () => ({ mp4: '', webm: '' }),
      posterForTemplate: id => `/poster/${id}.jpg`,
    },
    '../studio/templateCatalogClient': {
      useTemplateCatalog: () => ({
        items: SAMPLE_ITEMS,
        installed: SAMPLE_ITEMS.filter(i => i.installed),
        remote: SAMPLE_ITEMS.filter(i => !i.installed),
        loaded: true,
      }),
      installRemoteTemplate: id => new Promise(resolve => {
        installCalls.push(id)
        resolveInstall = resolve
      }),
    },
  }

  const HomeStyleCurtainWall = loadModule(path.join(src, 'features/home/HomeStyleCurtainWall.tsx'), mocks, window).default
  const host = window.document.createElement('div')
  window.document.body.appendChild(host)
  const root = createRoot(host)

  try {
    await React.act(async () => {
      root.render(h(HomeStyleCurtainWall, {
        selectedId: 'editorial',
        onSelect: id => selectedCalls.push(id),
        onOpenClone: () => {},
        onOpenAllStyles: () => {},
      }))
    })

    // Clicking the remote tile container itself must NOT trigger install
    const remoteTile = host.querySelector('[data-style-id="depth_cut"][data-installed="false"]')
    assert.ok(remoteTile, 'remote tile renders')
    await React.act(async () => { remoteTile.click() })
    assert.equal(installCalls.length, 0, 'clicking remote tile body must not trigger accidental download')

    // Clicking the explicit hover download button DOES trigger install
    const downloadBtn = remoteTile.querySelector('[data-testid="style-wall-download-btn"]')
    assert.ok(downloadBtn, 'explicit download button renders inside remote tile dock')
    await React.act(async () => { downloadBtn.click() })
    assert.deepEqual(installCalls, ['depth_cut'], 'explicit download button triggers installRemoteTemplate')

    // Record initial tile order before selection changes — order must stay frozen!
    const orderBefore = Array.from(host.querySelectorAll('.ac-glass-stream__row--r1 > [data-style-id]'))
      .map(el => el.getAttribute('data-style-id'))

    // Simulate a newer selection arriving while depth_cut is still installing
    await React.act(async () => {
      root.render(h(HomeStyleCurtainWall, {
        selectedId: 'split_headline_pop',
        onSelect: id => selectedCalls.push(id),
        onOpenClone: () => {},
        onOpenAllStyles: () => {},
      }))
    })

    const orderAfter = Array.from(host.querySelectorAll('.ac-glass-stream__row--r1 > [data-style-id]'))
      .map(el => el.getAttribute('data-style-id'))
    assert.deepEqual(orderAfter, orderBefore, 'selecting a style must not reorder or yank cards from under the cursor')

    // Now finish installation — must NOT overwrite split_headline_pop!
    await React.act(async () => {
      resolveInstall(SAMPLE_ITEMS)
      await Promise.resolve()
    })
    assert.equal(selectedCalls.includes('depth_cut'), false, 'superseded installation must not overwrite newer selection')
  } finally {
    await React.act(async () => { root.unmount() })
    host.remove()
    try { window.happyDOM.abort?.(); window.close() } finally { restore() }
  }
})

test('StylesLibraryPage: supports search, category & status filters, explicit remote download, and clean metadata row', async () => {
  const { Window } = await import('happy-dom')
  const window = new Window({ url: 'http://localhost/' })
  const restore = installDom(window)
  const { createRoot } = require('react-dom/client')
  const h = React.createElement

  const installCalls = []
  const remembered = []

  const mocks = {
    'react-i18next': { useTranslation() {} },
    '../i18n': { t, getLocale: () => 'zh' },
    '../ui': {
      acToast: { error() {}, success() {} },
      Icon: { Trash: () => h('svg', { width: 14, height: 14 }) },
    },
    '../analytics/flags': { useFlag: () => true },
    '../analytics/studio': {
      trackTemplateOverride() {},
      trackTemplatePickerShown() {},
      trackTemplatePreviewFailed() {},
      trackTemplatePreviewPlayed() {},
    },
    '../features/studio/editingStyle': {
      chosenTemplate: id => id || 'editorial',
      isBuiltinTemplate: id => id === 'editorial',
    },
    '../features/studio/editingStyleCatalogUtils': {
      assignPreview() {},
      CATEGORY_ORDER: ['gaming', 'interview', 'knowledge', 'general'],
      categoryLabel: cat => ({ all: '全部', knowledge: '干货', interview: '访谈', gaming: '游戏直播', general: '通用', mine: '我的模板' }[cat] || cat),
      classifyPreviewError: () => 'decode',
      fallbackPreviewUrl: () => '',
      itemCategory: item => item.category || 'general',
      previewUrl: (_n, u) => u.mp4 || u.webm || '',
      resolveTemplateDisplayName: item => item.name.zh,
      tryFallbackPreview: () => false,
    },
    '../features/studio/editingStyleSession': { readStyle: () => ({ key: null, result: null, latencyMs: 0 }) },
    '../features/studio/editingStyleMedia': {
      loadStylePreview: async () => ({ mp4: '', webm: '' }),
      posterForTemplate: id => `/poster/${id}.jpg`,
    },
    '../features/studio/templateCatalogClient': {
      useTemplateCatalog: () => ({
        items: SAMPLE_ITEMS,
        installed: SAMPLE_ITEMS.filter(i => i.installed),
        remote: SAMPLE_ITEMS.filter(i => !i.installed),
        loaded: true,
      }),
      installRemoteTemplate: async id => { installCalls.push(id); return SAMPLE_ITEMS },
      uninstallUserTemplate: async () => SAMPLE_ITEMS,
      importTemplateArchive: async () => ({ installed: 'split_headline_pop', templates: SAMPLE_ITEMS }),
      resolveLocalizedCopy: (copy, _loc, fb) => copy?.zh || copy?.en || fb,
    },
    '../features/studio/templateMemory': {
      readRememberedTemplate: () => 'editorial',
      writeRememberedTemplate: id => remembered.push(id),
    },
    '../features/studio/TemplateCloneModal': {
      default: ({ open }) => open ? h('div', { 'data-testid': 'clone-modal-open' }) : null,
    },
  }

  const StylesLibraryPage = loadModule(path.join(src, 'pages/StylesLibraryPage.tsx'), mocks, window).default
  const host = window.document.createElement('div')
  window.document.body.appendChild(host)
  const root = createRoot(host)

  try {
    await React.act(async () => { root.render(h(StylesLibraryPage)) })

    // Initially renders all 4 cards
    assert.equal(host.querySelectorAll('[data-testid="styles-lib-card"]').length, 4)

    // Metadata row displays clean localized name + status below card (no bare IDs)
    const splitCard = host.querySelector('[data-testid="styles-lib-card"][data-style-id="split_headline_pop"]')
    assert.ok(splitCard.textContent.includes('分屏爆字'), 'displays localized Chinese name for remote-installed template')
    assert.equal(splitCard.textContent.includes('split_headline_pop'), false, 'never shows bare slug ID')

    // Status filter: remote only -> 2 cards
    await React.act(async () => { host.querySelector('[data-testid="styles-lib-status-remote"]').click() })
    assert.equal(host.querySelectorAll('[data-testid="styles-lib-card"]').length, 2)

    // Clicking remote card frame does NOT auto-download
    const depthFrame = host.querySelector('[data-style-id="depth_cut"] .ac-styles-card__frame')
    await React.act(async () => { depthFrame.click() })
    assert.equal(installCalls.length, 0, 'clicking remote card frame does not trigger download')

    // Clicking explicit download button DOES install and remember template
    const depthDownloadBtn = host.querySelector('[data-testid="styles-lib-download-btn"][data-style-id="depth_cut"]')
    await React.act(async () => { depthDownloadBtn.click() })
    assert.deepEqual(installCalls, ['depth_cut'])
    assert.equal(remembered[remembered.length - 1], 'depth_cut')

    // Reset to all & filter by category: gaming -> 1 card
    await React.act(async () => { host.querySelector('[data-testid="styles-lib-status-all"]').click() })
    await React.act(async () => { host.querySelector('[data-testid="styles-lib-cat-gaming"]').click() })
    assert.equal(host.querySelectorAll('[data-testid="styles-lib-card"]').length, 1)
    assert.equal(host.querySelector('[data-testid="styles-lib-card"]').getAttribute('data-style-id'), 'pip_battle')

    // Reset category & search by English/Chinese keyword
    await React.act(async () => { host.querySelector('[data-testid="styles-lib-cat-all"]').click() })
    const searchInput = host.querySelector('[data-testid="styles-lib-search"]')
    await React.act(async () => {
      const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set
      if (searchInput._valueTracker) searchInput._valueTracker.setValue('')
      setter.call(searchInput, '爆字')
      searchInput.dispatchEvent(new window.Event('input', { bubbles: true }))
    })
    assert.equal(host.querySelectorAll('[data-testid="styles-lib-card"]').length, 1)
    assert.equal(host.querySelector('[data-testid="styles-lib-card"]').getAttribute('data-style-id'), 'split_headline_pop')
    assert.equal(host.querySelector('[data-testid="styles-lib-share-btn"]'), null, 'social share icon removed from /styles cards')
    assert.equal(host.querySelector('.ac-styles-card__poster').getAttribute('decoding'), 'async')
  } finally {
    await React.act(async () => { root.unmount() })
    host.remove()
    try { window.happyDOM.abort?.(); window.close() } finally { restore() }
  }
})

test('Composer thumb-chip, Header /styles tab, App route, and 21 UI locales are cleanly wired', () => {
  const creativeImport = fs.readFileSync(path.join(src, 'features/studio/CreativeImport.tsx'), 'utf8')
  const homePage = fs.readFileSync(path.join(src, 'pages/HomePage.tsx'), 'utf8')
  const header = fs.readFileSync(path.join(src, 'components/Header.tsx'), 'utf8')
  const app = fs.readFileSync(path.join(src, 'App.tsx'), 'utf8')

  // Composer thumb-chip, hover preview popover, in-place pin (no /styles navigation), & localized name resolution
  assert.match(creativeImport, /ac-launcher-pill--style-thumb/)
  assert.match(creativeImport, /data-testid="launcher-style-thumb"/)
  assert.match(creativeImport, /data-testid="launcher-style-name"/)
  assert.match(creativeImport, /data-testid="launcher-style-popover"/)
  assert.match(creativeImport, /setStyleHoverPinned\(prev => !prev\)/)
  assert.match(homePage, /selectedStyleMeta=\{selectedStyleMeta\}/)
  assert.doesNotMatch(homePage, /onOpenStyles=\{templatesOn/)
  assert.match(homePage, /onOpenAllStyles=\{\(\) => navigate\('\/styles'\)\}/)

  // Dialog scrollbar containment: rounded shell clips overflow, inner .ac-dialog-body scrolls cleanly
  const acCss = fs.readFileSync(path.join(src, 'ui/ac.css'), 'utf8')
  const uiIndex = fs.readFileSync(path.join(src, 'ui/index.tsx'), 'utf8')
  assert.match(acCss, /\.ac-dialog\s*\{[\s\S]*display:\s*flex;[\s\S]*flex-direction:\s*column;[\s\S]*overflow:\s*hidden;/)
  assert.match(acCss, /\.ac-dialog-body\s*\{[\s\S]*flex:\s*1 1 auto;[\s\S]*min-height:\s*0;[\s\S]*overflow-y:\s*auto;[\s\S]*scrollbar-width:\s*thin;/)
  assert.match(uiIndex, /className="ac-dialog-header"/)
  assert.match(uiIndex, /className="ac-dialog-body"/)

  // Social share modal removed cleanly from HomePage
  assert.doesNotMatch(homePage, /ShareStyleStageModal/)
  assert.doesNotMatch(homePage, /previewShareStyle/)

  // Top-level Header tab, responsive CSS (no vertical text wrap), & /styles route
  assert.match(header, /data-testid="nav-styles-tab"/)
  assert.match(header, /data-testid="nav-styles-count"/)
  assert.match(header, /navigate\('\/styles'\)/)
  assert.match(app, /path="\/styles"/)
  const headerCss = fs.readFileSync(path.join(src, 'components/Header.css'), 'utf8')
  assert.match(headerCss, /white-space:\s*nowrap/)
  assert.match(headerCss, /@media \(max-width:\s*900px\)/)
  assert.match(headerCss, /@media \(max-width:\s*720px\)/)

  // /styles responsive 5-6 column gallery & frameless Apple TV+ scrim + glass chip
  const stylesCss = fs.readFileSync(path.join(src, 'pages/StylesLibraryPage.css'), 'utf8')
  const indexCss = fs.readFileSync(path.join(src, 'index.css'), 'utf8')
  const launcherCss = fs.readFileSync(path.join(src, 'features/studio/styles/quick-output-launcher.css'), 'utf8')
  assert.match(indexCss, /\.ant-layout-content,\s*\.ac-route-stage\s*\{\s*width:\s*100%/)
  assert.match(launcherCss, /\.ac-launcher-style-popover\s*\{[\s\S]*top:\s*calc\(100% \+ 10px\)[\s\S]*bottom:\s*auto/)
  assert.match(stylesCss, /max-width:\s*1240px/)
  assert.match(stylesCss, /repeat\(auto-fill,\s*minmax\(175px,\s*1fr\)\)/)
  assert.match(stylesCss, /\.ac-styles-card__scrim\s*\{[\s\S]*linear-gradient\(180deg,\s*transparent 52%/)
  assert.match(stylesCss, /\.ac-styles-card__chip\s*\{[\s\S]*backdrop-filter:\s*blur\(18px\)/)

  // Home curtain wall: minimal "风格库" heading, frozen order, 60fps 30-tile cap, smoked top-right chip
  const wallTsx = fs.readFileSync(path.join(src, 'features/home/HomeStyleCurtainWall.tsx'), 'utf8')
  const wallCss = fs.readFileSync(path.join(src, 'features/home/HomeStyleCurtainWall.css'), 'utf8')
  assert.match(wallTsx, /initialAnchorIdRef/)
  assert.match(wallTsx, /MAX_STREAM_TILES = 30/)
  assert.doesNotMatch(wallTsx, /home_wall\.stream_count/)
  assert.doesNotMatch(wallTsx, /home_wall\.stream_hint/)
  assert.match(wallCss, /\.ac-glass-chip\s*\{[\s\S]*background:\s*rgba\(16,\s*16,\s*20,\s*0\.48\)/)

  // All 21 locales contain every styles_lib.* key with intact placeholders
  const localesDir = path.join(src, 'i18n/locales')
  const files = fs.readdirSync(localesDir).filter(f => f.endsWith('.json'))
  assert.equal(files.length, 21)
  const required = [
    'styles_lib.nav_title',
    'styles_lib.title',
    'styles_lib.subtitle',
    'styles_lib.current_style',
    'styles_lib.action_get',
    'styles_lib.action_use',
    'styles_lib.load_more',
    'styles_lib.download_and_use',
    'styles_lib.use_style',
    'styles_lib.share_style',
    'styles_lib.uninstall_style',
    'styles_lib.search_placeholder',
    'styles_lib.import_pack',
    'styles_lib.clone_cta',
    'styles_lib.category_filter',
    'styles_lib.status_filter',
    'styles_lib.status_all',
    'styles_lib.status_installed',
    'styles_lib.status_remote',
    'styles_lib.badge_installed',
    'styles_lib.badge_cloud',
    'styles_lib.empty_title',
    'styles_lib.empty_hint',
    'styles_lib.reset_filters',
    'styles_lib.installed_toast',
    'styles_lib.uninstalled_toast',
    'styles_lib.uninstall_failed',
  ]
  for (const file of files) {
    const json = JSON.parse(fs.readFileSync(path.join(localesDir, file), 'utf8'))
    for (const key of required) {
      assert.ok(typeof json[key] === 'string' && json[key].trim().length > 0, `${file} missing ${key}`)
      if (key === 'styles_lib.status_installed' || key === 'styles_lib.status_remote') {
        assert.match(json[key], /\{\{count\}\}/, `${file} missing {{count}} in ${key}`)
      }
      if (key === 'styles_lib.installed_toast' || key === 'styles_lib.uninstalled_toast') {
        assert.match(json[key], /\{\{name\}\}/, `${file} missing {{name}} in ${key}`)
      }
      if (key === 'styles_lib.load_more') {
        assert.match(json[key], /\{\{remaining\}\}/, `${file} missing {{remaining}} in ${key}`)
      }
    }
  }
})

test('StylesLibraryPage: progressive 60-card batch rendering for 1,000+ templates with IntersectionObserver, load-more button, and filter reset', async () => {
  const { Window } = await import('happy-dom')
  const window = new Window({ url: 'http://localhost/' })
  const restore = installDom(window)
  const { createRoot } = require('react-dom/client')
  const h = React.createElement

  let ioCallback = null
  class FakeIntersectionObserver {
    constructor(cb) {
      ioCallback = cb
    }
    observe() {}
    disconnect() {}
  }
  const savedIO = Object.getOwnPropertyDescriptor(globalThis, 'IntersectionObserver')
  Object.defineProperty(globalThis, 'IntersectionObserver', { value: FakeIntersectionObserver, writable: true, configurable: true })

  const categories = ['knowledge', 'interview', 'gaming', 'general']
  const LARGE_ITEMS = Array.from({ length: 1050 }, (_, idx) => {
    const id = `style_${String(idx).padStart(4, '0')}`
    const cat = categories[idx % categories.length]
    return {
      id,
      name: { zh: `风格 ${idx}`, en: `Style ${idx}` },
      desc: { zh: `说明 ${idx}`, en: `Desc ${idx}` },
      tags: [cat],
      category: cat,
      order: idx,
      version: '1.0.0',
      source: idx === 0 ? 'builtin' : 'remote',
      installed: idx === 0,
      removable: false,
      update_available: false,
      latest_version: '1.0.0',
      poster_url: `/poster/${id}.jpg`,
      preview_mp4_url: null,
      preview_webm_url: null,
    }
  })

  const mocks = {
    'react-i18next': { useTranslation() {} },
    '../i18n': { t, getLocale: () => 'zh' },
    '../ui': {
      acToast: { error() {}, success() {} },
      Icon: { Trash: () => h('svg', { width: 14, height: 14 }) },
    },
    '../analytics/flags': { useFlag: () => false },
    '../analytics/studio': {
      trackTemplateOverride() {},
      trackTemplatePickerShown() {},
      trackTemplatePreviewFailed() {},
      trackTemplatePreviewPlayed() {},
    },
    '../features/studio/editingStyle': {
      chosenTemplate: id => id || 'style_0000',
      isBuiltinTemplate: id => id === 'style_0000',
    },
    '../features/studio/editingStyleSession': { readStyle: () => ({ key: null, result: null, latencyMs: 0 }) },
    '../features/studio/editingStyleCatalogUtils': {
      CATEGORY_ORDER: ['gaming', 'interview', 'knowledge', 'general'],
      categoryLabel: cat => cat,
      itemCategory: item => item.category || 'general',
      resolveTemplateDisplayName: item => item.name.zh,
    },
    '../features/studio/editingStyleMedia': {
      loadStylePreview: async () => ({ mp4: '', webm: '' }),
      posterForTemplate: id => `/poster/${id}.jpg`,
    },
    '../features/studio/templateCatalogClient': {
      useTemplateCatalog: () => ({
        items: LARGE_ITEMS,
        installed: LARGE_ITEMS.filter(i => i.installed),
        remote: LARGE_ITEMS.filter(i => !i.installed),
        loaded: true,
      }),
      installRemoteTemplate: async () => LARGE_ITEMS,
      uninstallUserTemplate: async () => LARGE_ITEMS,
      importTemplateArchive: async () => ({ installed: 'style_0000', templates: LARGE_ITEMS }),
      resolveLocalizedCopy: (copy, _loc, fb) => copy?.zh || copy?.en || fb,
    },
    '../features/studio/templateMemory': {
      readRememberedTemplate: () => 'style_0000',
      writeRememberedTemplate: () => {},
    },
    '../features/studio/TemplateCloneModal': {
      default: () => null,
    },
  }

  const StylesLibraryPage = loadModule(path.join(src, 'pages/StylesLibraryPage.tsx'), mocks, window).default
  const host = window.document.createElement('div')
  window.document.body.appendChild(host)
  const root = createRoot(host)

  try {
    await React.act(async () => { root.render(h(StylesLibraryPage)) })

    // 1. Initial render caps DOM at 60 cards even with 1,050 items in memory
    assert.equal(host.querySelectorAll('[data-testid="styles-lib-card"]').length, 60)
    assert.ok(host.querySelector('[data-testid="styles-lib-load-more-btn"]'), 'explicit load-more fallback button renders')

    // 2. Clicking load-more loads next batch of 60 -> 120 cards
    await React.act(async () => { host.querySelector('[data-testid="styles-lib-load-more-btn"]').click() })
    assert.equal(host.querySelectorAll('[data-testid="styles-lib-card"]').length, 120)

    // 3. IntersectionObserver trigger loads another batch of 60 -> 180 cards
    assert.ok(typeof ioCallback === 'function', 'IntersectionObserver attached to sentinel')
    await React.act(async () => { ioCallback([{ isIntersecting: true }]) })
    assert.equal(host.querySelectorAll('[data-testid="styles-lib-card"]').length, 180)

    // 4. In-memory search finds item #999 instantly across all 1,050 items
    const searchInput = host.querySelector('[data-testid="styles-lib-search"]')
    await React.act(async () => {
      const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set
      if (searchInput._valueTracker) searchInput._valueTracker.setValue('')
      setter.call(searchInput, 'style_0999')
      searchInput.dispatchEvent(new window.Event('input', { bubbles: true }))
    })
    assert.equal(host.querySelectorAll('[data-testid="styles-lib-card"]').length, 1)
    assert.equal(host.querySelector('[data-testid="styles-lib-card"]').getAttribute('data-style-id'), 'style_0999')
    assert.equal(host.querySelector('[data-testid="styles-lib-load-more-btn"]'), null)

    // 5. Clearing search resets visible batch back to 60
    await React.act(async () => {
      const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set
      setter.call(searchInput, '')
      searchInput.dispatchEvent(new window.Event('input', { bubbles: true }))
    })
    assert.equal(host.querySelectorAll('[data-testid="styles-lib-card"]').length, 60)

    // 6. Expanding to 120 then switching category resets back to 60
    await React.act(async () => { host.querySelector('[data-testid="styles-lib-load-more-btn"]').click() })
    assert.equal(host.querySelectorAll('[data-testid="styles-lib-card"]').length, 120)
    await React.act(async () => { host.querySelector('[data-testid="styles-lib-cat-knowledge"]').click() })
    assert.equal(host.querySelectorAll('[data-testid="styles-lib-card"]').length, 60)
  } finally {
    await React.act(async () => { root.unmount() })
    host.remove()
    if (savedIO) Object.defineProperty(globalThis, 'IntersectionObserver', savedIO)
    else delete globalThis.IntersectionObserver
    try { window.happyDOM.abort?.(); window.close() } finally { restore() }
  }
})
