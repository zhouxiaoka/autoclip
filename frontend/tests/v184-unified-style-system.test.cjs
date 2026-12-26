const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const React = require('react')
const { createRoot } = require('react-dom/client')
const { act } = require('react')
const { loadTs } = require('./load-ts.cjs')

const repoRoot = path.join(__dirname, '../..')
const srcRoot = path.join(__dirname, '../src')

function makeStorage() {
  const store = new Map()
  return {
    getItem: k => (store.has(k) ? store.get(k) : null),
    setItem: (k, v) => { store.set(k, String(v)) },
    removeItem: k => { store.delete(k) },
  }
}

async function withHappyDom(fn, url = 'http://localhost/') {
  const { Window } = await import('happy-dom')
  const win = new Window({ url })
  win.document.body.innerHTML = '<div id="root"></div>'
  const prevWindow = global.window
  const prevDocument = global.document
  const prevHTMLElement = global.HTMLElement
  const prevActEnv = global.IS_REACT_ACT_ENVIRONMENT
  const prevNavDesc = Object.getOwnPropertyDescriptor(globalThis, 'navigator')
  global.window = win
  global.document = win.document
  global.HTMLElement = win.HTMLElement
  global.IS_REACT_ACT_ENVIRONMENT = true
  Object.defineProperty(globalThis, 'navigator', {
    configurable: true,
    writable: true,
    value: win.navigator,
  })
  try {
    return await fn(win)
  } finally {
    global.window = prevWindow
    global.document = prevDocument
    global.HTMLElement = prevHTMLElement
    global.IS_REACT_ACT_ENVIRONMENT = prevActEnv
    if (prevNavDesc) {
      Object.defineProperty(globalThis, 'navigator', prevNavDesc)
    } else {
      delete globalThis.navigator
    }
    await win.happyDOM.close()
  }
}

test('dual-slot templateMemory isolates landscape and portrait slots without cross-pollution', () => {
  const box = makeStorage()
  const mod = loadTs(path.join(srcRoot, 'features/studio/templateMemory.ts'), {})
  assert.equal(mod.readRememberedTemplate(box), null)
  assert.equal(mod.readRememberedTemplateForAspect('landscape', box), null)

  assert.equal(mod.writeRememberedTemplate('editorial', box), true)
  assert.equal(mod.writeRememberedTemplateForAspect('landscape', 'studio_luxe_16x9', box), true)

  // Portrait slot stays editorial; landscape slot stays studio_luxe_16x9
  assert.equal(mod.readRememberedTemplate(box), 'editorial')
  assert.equal(mod.readRememberedTemplateForAspect('portrait', box), 'editorial')
  assert.equal(mod.readRememberedTemplateForAspect('landscape', box), 'studio_luxe_16x9')

  // Updating landscape never touches portrait
  mod.writeRememberedTemplateForAspect('landscape', 'silicon_16x9', box)
  assert.equal(mod.readRememberedTemplate(box), 'editorial')
  assert.equal(mod.readRememberedTemplateForAspect('landscape', box), 'silicon_16x9')

  // Clearing landscape keeps portrait intact
  mod.clearRememberedTemplateForAspect('landscape', box)
  assert.equal(mod.readRememberedTemplateForAspect('landscape', box), null)
  assert.equal(mod.readRememberedTemplate(box), 'editorial')
})

test('StylesLibraryPage renders three-view gallery with 16:9 landscape cards and dual-slot isolation', async () => {
  await withHappyDom(async win => {
    const writes = { portrait: [], landscape: [] }
    const SAMPLE = [
      {
        id: 'studio_luxe_16x9',
        name: { zh: 'Studio Luxe', en: 'Studio Luxe' },
        desc: { zh: '暖光访谈', en: 'Warm interview' },
        tags: ['interview'],
        category: 'interview',
        aspects: ['landscape'],
        featured: true,
        order: 1,
        version: '1.0.0',
        source: 'builtin',
        installed: true,
        removable: false,
        update_available: false,
        latest_version: '1.0.0',
        poster_url: '/poster/studio_luxe.jpg',
        preview_mp4_url: null,
        preview_webm_url: null,
      },
      {
        id: 'classic',
        name: { zh: '经典白字', en: 'Classic' },
        desc: { zh: '通用字幕', en: 'Classic' },
        tags: [],
        category: 'general',
        aspects: ['portrait', 'landscape'],
        order: 10,
        version: '1.0.0',
        source: 'builtin',
        installed: true,
        removable: false,
        update_available: false,
        latest_version: '1.0.0',
        poster_url: '/poster/classic.jpg',
        preview_mp4_url: null,
        preview_webm_url: null,
      },
      {
        id: 'editorial',
        name: { zh: '杂志访谈', en: 'Editorial' },
        desc: { zh: '竖屏访谈', en: 'Portrait editorial' },
        tags: ['interview'],
        category: 'interview',
        aspects: ['portrait'],
        featured: true,
        order: 2,
        version: '1.0.0',
        source: 'builtin',
        installed: true,
        removable: false,
        update_available: false,
        latest_version: '1.0.0',
        poster_url: '/poster/editorial.jpg',
        preview_mp4_url: null,
        preview_webm_url: null,
      },
    ]

    const StylesLibraryPage = loadTs(path.join(srcRoot, 'pages/StylesLibraryPage.tsx'), {
      'react-i18next': { useTranslation: () => ({ t: k => k }) },
      '../i18n': { getLocale: () => 'zh', t: k => k },
      '../ui': { acToast: { success: () => {}, error: () => {} }, Icon: { Trash: () => null } },
      '../analytics/flags': { useFlag: () => false },
      '../analytics/studio': {
        trackTemplateOverride: () => {},
        trackTemplatePickerShown: () => {},
        trackTemplatePreviewFailed: () => {},
        trackTemplatePreviewPlayed: () => {},
      },
      '../features/studio/editingStyle': { chosenTemplate: v => v || 'classic' },
      '../features/studio/editingStyleCatalogUtils': {
        assignPreview: () => {},
        CATEGORY_ORDER: ['knowledge', 'interview', 'gaming', 'general'],
        categoryLabel: c => c,
        classifyPreviewError: () => 'decode',
        fallbackPreviewUrl: () => '',
        itemCategory: it => it.category || 'general',
        previewUrl: () => '',
        resolveTemplateDisplayName: it => it.name.zh,
        tryFallbackPreview: () => false,
      },
      '../features/studio/editingStyleMedia': {
        applyPosterFallback: () => {},
        loadStylePreview: async () => ({ mp4: '', webm: '' }),
        posterForTemplate: id => `/poster/${id}.jpg`,
      },
      '../features/studio/editingStyleSession': { readStyle: () => ({ key: null, result: null, latencyMs: 0 }) },
      '../features/studio/templateCatalogClient': {
        useTemplateCatalog: () => ({ items: SAMPLE, installed: SAMPLE, remote: [] }),
        installRemoteTemplate: async () => SAMPLE,
        uninstallUserTemplate: async () => SAMPLE,
        importTemplateArchive: async () => ({ installed: 'editorial' }),
        resolveLocalizedCopy: c => c?.zh || '',
      },
      '../features/studio/templateMemory': {
        readRememberedTemplate: () => 'editorial',
        readRememberedTemplateForAspect: a => (a === 'landscape' ? 'classic' : 'editorial'),
        writeRememberedTemplate: id => { writes.portrait.push(id); return true },
        writeRememberedTemplateForAspect: (a, id) => { writes[a].push(id); return true },
      },
      '../features/studio/stylesLibraryPagination': {
        STYLES_LIBRARY_BATCH_SIZE: 60,
        nextProgressiveCount: c => c + 60,
        sliceProgressiveItems: list => ({ visibleItems: list, remainingCount: 0, hasMore: false }),
      },
      '../features/studio/templateExploration': {
        applyColdStartExplorationSlots: list => ({ items: list, explorationIds: new Set() }),
      },
      '../features/studio/TemplateCloneModal': { __esModule: true, default: () => null },
      './StylesLibraryPage.css': {},
      __globals: { window: win, document: win.document, navigator: win.navigator },
    }).default

    const container = win.document.getElementById('root')
    const root = createRoot(container)
    await act(async () => { root.render(React.createElement(StylesLibraryPage)) })

    // Default Featured view splits 16:9 landscape flagship & 9:16 portrait sections
    assert.ok(container.querySelector('[data-testid="styles-lib-featured-landscape"]'))
    assert.ok(container.querySelector('[data-testid="styles-lib-featured-portrait"]'))

    // Switch to Landscape 16:9 tab -> only studio_luxe_16x9 and classic
    await act(async () => {
      container.querySelector('[data-testid="styles-lib-aspect-landscape"]').click()
    })
    const lsCards = [...container.querySelectorAll('[data-testid="styles-lib-card"]')]
    assert.deepEqual(lsCards.map(c => c.getAttribute('data-style-id')), ['studio_luxe_16x9', 'classic'])
    assert.equal(lsCards[0].getAttribute('data-card-aspect'), 'landscape')

    // Selecting a landscape template writes ONLY to landscape slot, never portrait
    await act(async () => {
      container.querySelector('[data-testid="styles-lib-use-btn"][data-style-id="studio_luxe_16x9"]').click()
    })
    assert.deepEqual(writes.landscape, ['studio_luxe_16x9'])
    assert.deepEqual(writes.portrait, [])

    // Switch to Portrait 9:16 tab -> only classic and editorial (no studio_luxe_16x9)
    await act(async () => {
      container.querySelector('[data-testid="styles-lib-aspect-portrait"]').click()
    })
    const ptCards = [...container.querySelectorAll('[data-testid="styles-lib-card"]')]
    assert.deepEqual(ptCards.map(c => c.getAttribute('data-style-id')), ['classic', 'editorial'])

    await act(async () => { root.unmount() })
  })
})

test('EditorInspector locks template pool to draft.aspect and never flips landscape drafts to portrait', async () => {
  await withHappyDom(async win => {
    const patches = []
    const CATALOG = [
      { id: 'studio_luxe_16x9', name: { zh: 'Studio Luxe', en: 'Studio Luxe' }, aspects: ['landscape'], installed: true },
      { id: 'classic', name: { zh: '经典白字', en: 'Classic' }, aspects: ['portrait', 'landscape'], installed: true },
      { id: 'editorial', name: { zh: '杂志访谈', en: 'Editorial' }, aspects: ['portrait'], installed: true },
    ]
    const EditorInspector = loadTs(path.join(srcRoot, 'features/studio/editor/EditorInspector.tsx'), {
      antd: { Switch: () => null },
      '../../../i18n': { getLocale: () => 'zh', t: k => k },
      '../../../utils/pipInstallError': { pipInstallErrorText: () => '' },
      '../../../ui': {
        Btn: ({ children, onClick }) => React.createElement('button', { type: 'button', onClick }, children),
        Dialog: () => null,
        ProgressLine: () => null,
        Row: ({ children }) => React.createElement('div', null, children),
        Segmented: () => null,
        StatusDot: () => null,
        acToast: { success: () => {}, error: () => {} },
        fmtDuration: s => `${s}s`,
      },
      '../../../analytics/flags': { useFlag: () => false },
      '../types': { frameModeAt: () => 'fit', shotIndexAt: () => 0 },
      '../editingStyle': { isBuiltinTemplate: id => id === 'classic' || id === 'editorial' },
      '../bilingualSrt': { hasBilingualCapability: () => false },
      '../captionAppearance': {
        CAPTION_COLOR_OPTIONS: [],
        CAPTION_FONT_OPTIONS: [],
        CAPTION_POSITION_OPTIONS: [],
        CAPTION_SIZE_OPTIONS: [],
        isDefaultCaptionAppearance: () => true,
        normalizeCaptionAppearance: () => ({ font_preset: 'default', size_preset: 'medium', position_preset: 'bottom', color_preset: 'white' }),
      },
      '../editingStyleMedia': { posterForTemplate: id => `/poster/${id}.jpg` },
      '../templateCatalogClient': {
        installRemoteTemplate: async () => {},
        resolveLocalizedCopy: c => c?.zh || '',
        useTemplateCatalog: () => ({ items: CATALOG, installed: CATALOG }),
      },
      '../TemplateCloneModal': { __esModule: true, default: () => null },
      '../outputShare': { copyText: async () => true },
      './FullTranscriptEditor': { __esModule: true, default: () => null },
      './virtualTimeline': {
        buildOpeningHeadlinePatch: () => ({}),
        captionKey: () => 'k',
        cuesInPlaybackOrder: () => [],
        cuesInScenes: () => [],
        formatOpeningHeadlineInput: () => '',
        formatTranscriptText: () => '',
        replaceTranscriptText: () => ({ status: 'unchanged' }),
        upsertEditableCueText: () => null,
        withoutEndingPunctuation: s => s,
      },
      __globals: { window: win, document: win.document, navigator: win.navigator },
    }).default

    const container = win.document.getElementById('root')
    const root = createRoot(container)
    await act(async () => {
      root.render(React.createElement(EditorInspector, {
        draft: { id: 'd1', aspect: 'landscape', layout: 'fit', html_template: 'classic', scenes: [], hook: '', subtitles: true },
        patch: changes => patches.push({ ...changes }),
        templateEditable: true,
        effectiveTemplate: 'classic',
        getSubtitlePosition: () => null,
        editableTimeline: false,
        currentTime: 0,
        cues: [],
        sourceCues: [],
        onSeekSubtitle: () => {},
        onPlaySubtitle: () => {},
        onShot: () => {},
        framing: { status: { status: 'installed' } },
        onAutoFrame: () => {},
        onInstallFraming: () => {},
        onExtendStartToCue: () => {},
        onExtendEndToCue: () => {},
        onTrimFirstCue: () => {},
        onTrimLastCue: () => {},
      }))
    })

    const grid = container.querySelector('[data-testid="editor-template-grid"]')
    assert.ok(grid)
    assert.equal(grid.getAttribute('data-aspect'), 'landscape')
    assert.ok(grid.className.includes('studio-wb-tpl-grid-169'))
    const cards = [...grid.querySelectorAll('[data-style-id]')]
    assert.deepEqual(cards.map(c => c.getAttribute('data-style-id')), ['studio_luxe_16x9', 'classic'])

    // Clicking studio_luxe_16x9 patches ONLY html_template, preserving landscape aspect
    await act(async () => { cards[0].click() })
    assert.deepEqual(patches, [{ html_template: 'studio_luxe_16x9' }])

    await act(async () => { root.unmount() })
  })
})

test('selected_platforms telemetry whitelist, byte-identical event_catalog, and 21-locale parity', () => {
  const workflow = loadTs(path.join(srcRoot, 'analytics/workflow.ts'), {})
  const safe = workflow.safeStudioProperties({
    platform_count: 2,
    selected_platforms: ['bilibili', 'douyin', 'not_a_platform', 'bilibili'],
  })
  assert.deepEqual([...safe.selected_platforms], ['bilibili', 'douyin'])

  const backendCat = fs.readFileSync(path.join(repoRoot, 'backend/core/event_catalog.json'), 'utf8')
  const docsCat = fs.readFileSync(path.join(repoRoot, 'docs/analytics/event_catalog.json'), 'utf8')
  assert.equal(backendCat, docsCat, 'backend/core/event_catalog.json and docs/analytics/event_catalog.json must be byte-identical')
  const parsed = JSON.parse(backendCat)
  assert.equal(parsed.events.studio_platforms_selected.optional_properties.selected_platforms.type, 'array')
  assert.equal(parsed.events.studio_platforms_selected.optional_properties.selected_platforms.items_enum, 'strategy_id')

  const creativeSrc = fs.readFileSync(path.join(srcRoot, 'features/studio/CreativeImport.tsx'), 'utf8')
  assert.match(creativeSrc, /launcher-style-dual-thumbs/)
  assert.match(creativeSrc, /landscape_template/)
  assert.match(creativeSrc, /selected_platforms:\s*platforms/)
  assert.match(creativeSrc, /queryParamFromLocation\('aspect'\)/)

  const planDialogSrc = fs.readFileSync(path.join(srcRoot, 'features/studio/PlanEditDialog.tsx'), 'utf8')
  assert.match(planDialogSrc, /landscape_template/)

  const requiredKeys = [
    'studio.platforms.group_landscape',
    'studio.platforms.group_portrait',
    'styles_lib.aspect_landscape_kicker',
    'styles_lib.aspect_portrait_kicker',
    'styles_lib.dual_aspect_kicker',
    'styles_lib.dual_aspect_summary',
    'styles_lib.open_all_link',
    'styles_lib.aspect_switcher',
    'styles_lib.tab_featured',
    'styles_lib.tab_landscape',
    'styles_lib.tab_portrait',
    'styles_lib.section_featured_landscape',
    'styles_lib.section_featured_portrait',
    'styles_lib.see_all_landscape',
    'styles_lib.see_all_portrait',
    'styles_lib.action_use_landscape',
    'styles_lib.action_use_portrait',
    'styles_lib.action_go_create',
    'editor.aspect_lock_16_9',
    'editor.aspect_lock_9_16',
    'editor.more_landscape_templates',
    'editor.more_portrait_templates',
  ]
  const localesDir = path.join(srcRoot, 'i18n/locales')
  const files = fs.readdirSync(localesDir).filter(f => f.endsWith('.json'))
  assert.equal(files.length, 21)
  for (const file of files) {
    const data = JSON.parse(fs.readFileSync(path.join(localesDir, file), 'utf8'))
    for (const key of requiredKeys) {
      assert.equal(typeof data[key], 'string', `${file} missing ${key}`)
      assert.ok(data[key].trim().length > 0, `${file} empty ${key}`)
    }
  }
})

test('editingStyleSession isolates portrait and landscape recommendations concurrently, and landscape popover CSS overrides portrait height', async () => {
  const session = loadTs(path.join(srcRoot, 'features/studio/editingStyleSession.ts'), {})
  session.beginStyleRecommendation(
    'url:https://example.com/v1',
    async () => ({ template: 'editorial', reason_code: 'seated_interview', signals: {} }),
    'portrait',
  )
  session.beginStyleRecommendation(
    'landscape:url:https://example.com/v1',
    async () => ({ template: 'studio_luxe_16x9', reason_code: 'seated_interview', signals: {} }),
    'landscape',
  )
  await new Promise(resolve => setTimeout(resolve, 10))
  assert.equal(session.readStyle('portrait').result.template, 'editorial')
  assert.equal(session.readStyle('landscape').result.template, 'studio_luxe_16x9')

  const launcherCss = fs.readFileSync(path.join(srcRoot, 'features/studio/styles/quick-output-launcher.css'), 'utf8')
  assert.match(launcherCss, /\.ac-launcher-style-popover\.is-landscape\s*\{[\s\S]*height:\s*auto;[\s\S]*aspect-ratio:\s*16\s*\/\s*9;/)
})

test('Round 2 P1: StylesLibraryPage scopes category & installed/remote counts to active aspect tab and resets empty category', async () => {
  await withHappyDom(async win => {
    const SAMPLE = [
      { id: 'editorial_landscape', name: { zh: '横屏杂志', en: 'Landscape Editorial' }, desc: { zh: '', en: '' }, tags: [], category: 'interview', aspects: ['landscape'], order: 1, version: '1.0.0', source: 'builtin', installed: true, removable: false, update_available: false, latest_version: '1.0.0', poster_url: null, preview_mp4_url: null, preview_webm_url: null },
      { id: 'classic', name: { zh: '经典白字', en: 'Classic' }, desc: { zh: '', en: '' }, tags: [], category: 'general', aspects: ['portrait', 'landscape'], order: 2, version: '1.0.0', source: 'builtin', installed: true, removable: false, update_available: false, latest_version: '1.0.0', poster_url: null, preview_mp4_url: null, preview_webm_url: null },
      { id: 'gaming_pt', name: { zh: '游戏竖屏', en: 'Gaming' }, desc: { zh: '', en: '' }, tags: [], category: 'gaming', aspects: ['portrait'], order: 3, version: '1.0.0', source: 'remote', installed: false, removable: false, update_available: false, latest_version: '1.0.0', poster_url: null, preview_mp4_url: null, preview_webm_url: null },
    ]
    const StylesLibraryPage = loadTs(path.join(srcRoot, 'pages/StylesLibraryPage.tsx'), {
      'react-i18next': { useTranslation: () => ({ t: k => k }) },
      '../i18n': { getLocale: () => 'zh', t: (k, p) => (p && typeof p.count === 'number' ? `${k}:${p.count}` : k) },
      '../ui': { acToast: { success: () => {}, error: () => {} }, Icon: { Trash: () => null } },
      '../analytics/flags': { useFlag: () => false },
      '../analytics/studio': {
        trackTemplateOverride: () => {},
        trackTemplatePickerShown: () => {},
        trackTemplatePreviewFailed: () => {},
        trackTemplatePreviewPlayed: () => {},
      },
      '../features/studio/editingStyle': { chosenTemplate: v => v || 'classic' },
      '../features/studio/editingStyleCatalogUtils': {
        assignPreview: () => {},
        CATEGORY_ORDER: ['knowledge', 'interview', 'gaming', 'general'],
        categoryLabel: c => c,
        classifyPreviewError: () => 'decode',
        fallbackPreviewUrl: () => '',
        itemCategory: it => it.category || 'general',
        previewUrl: () => '',
        resolveTemplateDisplayName: it => it.name.zh,
        tryFallbackPreview: () => false,
      },
      '../features/studio/editingStyleMedia': {
        applyPosterFallback: () => {},
        loadStylePreview: async () => ({ mp4: '', webm: '' }),
        posterForTemplate: (id, _item, aspect) => `/poster/${id}${aspect === 'landscape' ? '_ls' : ''}.jpg`,
      },
      '../features/studio/editingStyleSession': { readStyle: () => ({ key: null, result: null, latencyMs: 0 }) },
      '../features/studio/templateCatalogClient': {
        useTemplateCatalog: () => ({ items: SAMPLE, installed: SAMPLE.filter(i => i.installed), remote: SAMPLE.filter(i => !i.installed) }),
        installRemoteTemplate: async () => SAMPLE,
        uninstallUserTemplate: async () => SAMPLE,
        importTemplateArchive: async () => ({ installed: 'classic' }),
        resolveLocalizedCopy: c => c?.zh || '',
      },
      '../features/studio/templateMemory': {
        readRememberedTemplate: () => 'classic',
        readRememberedTemplateForAspect: () => 'editorial_landscape',
        writeRememberedTemplate: () => true,
        writeRememberedTemplateForAspect: () => true,
      },
      '../features/studio/stylesLibraryPagination': {
        STYLES_LIBRARY_BATCH_SIZE: 60,
        nextProgressiveCount: c => c + 60,
        sliceProgressiveItems: list => ({ visibleItems: list, remainingCount: 0, hasMore: false }),
      },
      '../features/studio/templateExploration': {
        applyColdStartExplorationSlots: list => ({ items: list, explorationIds: new Set() }),
      },
      '../features/studio/TemplateCloneModal': { __esModule: true, default: () => null },
      './StylesLibraryPage.css': {},
      __globals: { window: win, document: win.document, navigator: win.navigator },
    }).default

    const container = win.document.getElementById('root')
    const root = createRoot(container)
    await act(async () => { root.render(React.createElement(StylesLibraryPage)) })

    // Select gaming category (exists in portrait/featured), then switch to Landscape tab where gaming has 0 templates
    await act(async () => { container.querySelector('[data-testid="styles-lib-cat-gaming"]').click() })
    await act(async () => { container.querySelector('[data-testid="styles-lib-aspect-landscape"]').click() })

    // Counts reflect ONLY the 2 landscape items (2 installed, 0 remote, gaming category hidden & reset to all)
    assert.equal(container.querySelector('[data-testid="styles-lib-cat-all"]').textContent.includes('2'), true)
    assert.equal(container.querySelector('[data-testid="styles-lib-cat-gaming"]'), null)
    assert.equal(container.querySelector('[data-testid="styles-lib-status-installed"]').textContent, 'styles_lib.status_installed:2')
    assert.equal(container.querySelector('[data-testid="styles-lib-status-remote"]').textContent, 'styles_lib.status_remote:0')
    assert.equal(container.querySelectorAll('[data-testid="styles-lib-card"]').length, 2)

    await act(async () => { root.unmount() })
  })
})

test('Round 2 P1: HomeStyleCurtainWall syncs with landscape and dual aspect modes', async () => {
  await withHappyDom(async win => {
    const selectedLs = []
    const openedAspects = []
    const ITEMS = [
      { id: 'editorial_landscape', name: { zh: '横屏杂志', en: 'Editorial 16:9' }, desc: { zh: '', en: '' }, tags: [], category: 'interview', aspects: ['landscape'], order: 1, version: '1.0.0', source: 'builtin', installed: true, removable: false, update_available: false, latest_version: '1.0.0', poster_url: null, preview_mp4_url: null, preview_webm_url: null },
      { id: 'classic', name: { zh: '经典白字', en: 'Classic' }, desc: { zh: '', en: '' }, tags: [], category: 'general', aspects: ['portrait', 'landscape'], order: 2, version: '1.0.0', source: 'builtin', installed: true, removable: false, update_available: false, latest_version: '1.0.0', poster_url: null, preview_mp4_url: null, preview_webm_url: null },
      { id: 'editorial', name: { zh: '杂志访谈', en: 'Editorial' }, desc: { zh: '', en: '' }, tags: [], category: 'interview', aspects: ['portrait'], order: 3, version: '1.0.0', source: 'builtin', installed: true, removable: false, update_available: false, latest_version: '1.0.0', poster_url: null, preview_mp4_url: null, preview_webm_url: null },
    ]
    const Wall = loadTs(path.join(srcRoot, 'features/home/HomeStyleCurtainWall.tsx'), {
      'react-i18next': { useTranslation: () => ({ t: k => k }) },
      '../../i18n': { getLocale: () => 'zh', t: (k, p) => (p && typeof p.count === 'number' ? `${k}:${p.count}` : k) },
      '../../ui': { acToast: { success: () => {}, error: () => {} } },
      '../../analytics/studio': {
        trackTemplateOverride: () => {},
        trackTemplatePickerShown: () => {},
        trackTemplatePreviewFailed: () => {},
        trackTemplatePreviewPlayed: () => {},
      },
      '../../analytics/workflow': { telemetryId: () => 't-test' },
      '../studio/editingStyle': { chosenTemplate: v => v || 'classic' },
      '../studio/editingStyleCatalogUtils': {
        assignPreview: () => {},
        classifyPreviewError: () => 'decode',
        fallbackPreviewUrl: () => '',
        previewUrl: () => '',
        resolveTemplateDisplayName: it => it.name.zh,
        tryFallbackPreview: () => false,
      },
      '../studio/editingStyleMedia': {
        applyPosterFallback: () => {},
        fallbackPosterForTemplate: id => `/fb/${id}.webp`,
        loadStylePreview: async () => ({ mp4: '', webm: '' }),
        posterForTemplate: (id, _it, aspect) => `/poster/${id}${aspect === 'landscape' ? '_16x9' : ''}.webp`,
        SHOWCASE_POSTER_POOL: [],
      },
      '../studio/editingStyleSession': { readStyle: () => ({ key: null, result: null, latencyMs: 0 }) },
      '../studio/templateCatalogClient': {
        installRemoteTemplate: async () => ITEMS,
        useTemplateCatalog: () => ({ items: ITEMS, installed: ITEMS, remote: [] }),
      },
      './HomeStyleCurtainWall.css': {},
      __globals: { window: win, document: win.document, navigator: win.navigator },
    }).default

    const container = win.document.getElementById('root')
    const root = createRoot(container)
    await act(async () => {
      root.render(React.createElement(Wall, {
        aspectMode: 'landscape',
        selectedId: 'classic',
        selectedLandscapeId: 'editorial_landscape',
        onSelect: () => {},
        onSelectLandscape: id => selectedLs.push(id),
        onOpenClone: () => {},
        onOpenStylesForAspect: a => openedAspects.push(a),
      }))
    })

    const lsGrid = container.querySelector('[data-testid="home-wall-landscape-grid"]')
    assert.ok(lsGrid, 'landscape mode renders 16:9 widescreen grid')
    const lsCards = [...lsGrid.querySelectorAll('[data-testid="home-wall-landscape-card"]')]
    assert.deepEqual(lsCards.map(c => c.getAttribute('data-style-id')), ['editorial_landscape', 'classic'])
    assert.equal(lsCards[0].getAttribute('data-selected'), 'true')

    await act(async () => { lsCards[1].click() })
    assert.deepEqual(selectedLs, ['classic'])

    await act(async () => { container.querySelector('[data-testid="home-wall-all-btn"]').click() })
    assert.deepEqual(openedAspects, ['landscape'])

    // Dual mode renders both 16:9 landscape row and 9:16 portrait row
    await act(async () => {
      root.render(React.createElement(Wall, {
        aspectMode: 'dual',
        selectedId: 'editorial',
        selectedLandscapeId: 'editorial_landscape',
        onSelect: () => {},
        onSelectLandscape: id => selectedLs.push(id),
        onOpenClone: () => {},
        onOpenStylesForAspect: a => openedAspects.push(a),
      }))
    })
    assert.ok(container.querySelector('[data-testid="home-wall-dual-wrap"]'))
    assert.ok(container.querySelector('[data-testid="home-wall-landscape-grid"]'))

    await act(async () => { root.unmount() })
  })
})

test('Round 2 P2: editorial_landscape & classic 16:9 covers, VarsBar cleanup, dual-tab dialog, and 21 locales', () => {
  const mediaMod = loadTs(path.join(srcRoot, 'features/studio/editingStyleMedia.ts'), {
    '../../assets/editing-style/editorial.poster.webp': { default: '/assets/editorial.poster.webp' },
    '../../assets/editing-style/street.poster.webp': { default: '/assets/street.poster.webp' },
    '../../assets/editing-style/news.poster.webp': { default: '/assets/news.poster.webp' },
    '../../assets/editing-style/cinema.poster.webp': { default: '/assets/cinema.poster.webp' },
    '../../assets/editing-style/classic.poster.webp': { default: '/assets/classic.poster.webp' },
    '../../assets/editing-style/editorial_landscape.poster.webp': { default: '/assets/editorial_landscape.poster.webp' },
    '../../assets/editing-style/classic_landscape.poster.webp': { default: '/assets/classic_landscape.poster.webp' },
    './templateCatalogClient': { resolveTemplateAssetUrl: () => null },
  })
  const edLsPoster = mediaMod.posterForTemplate('editorial_landscape')
  assert.match(edLsPoster, /editorial_landscape\.poster\.webp$/)
  assert.doesNotMatch(edLsPoster, /sea_level/)
  const classicLsPoster = mediaMod.posterForTemplate('classic', undefined, 'landscape')
  assert.match(classicLsPoster, /classic_landscape\.poster\.webp$/)
  const classicPtPoster = mediaMod.posterForTemplate('classic', undefined, 'portrait')
  assert.match(classicPtPoster, /classic\.poster\.webp$/)

  const varsBarSrc = fs.readFileSync(path.join(srcRoot, 'features/studio/EditingStyleVarsBar.tsx'), 'utf8')
  assert.match(varsBarSrc, /if \(vars\.length === 0 && !isRemovableUserPack\) return null/)

  const creativeSrc = fs.readFileSync(path.join(srcRoot, 'features/studio/CreativeImport.tsx'), 'utf8')
  assert.match(creativeSrc, /data-testid="launcher-dual-style-tabs"/)
  assert.match(creativeSrc, /data-testid="launcher-dual-tab-landscape"/)
  assert.match(creativeSrc, /data-testid="launcher-dual-tab-portrait"/)

  const headerCss = fs.readFileSync(path.join(srcRoot, 'components/Header.css'), 'utf8')
  assert.match(headerCss, /color-mix\(in srgb, var\(--ac-bg\) 94%, transparent\)/)

  const localesDir = path.join(srcRoot, 'i18n/locales')
  for (const file of fs.readdirSync(localesDir).filter(f => f.endsWith('.json'))) {
    const data = JSON.parse(fs.readFileSync(path.join(localesDir, file), 'utf8'))
    for (const key of ['styles_lib.dual_tab_landscape', 'styles_lib.dual_tab_portrait']) {
      assert.equal(typeof data[key], 'string', `${file} missing ${key}`)
      assert.match(data[key], /\{\{name\}\}/, `${file} ${key} missing {{name}} placeholder`)
    }
  }
})

test('Round 2 hotfix: remote style install pill sits top-right with nowrap (never blocks captions) and dual-tab uses :focus-visible', async () => {
  await withHappyDom(async win => {
    const installed = []
    const RemoteCard = loadTs(path.join(srcRoot, 'features/studio/EditingStyleRemoteCard.tsx'), {
      '../../i18n': { t: k => k },
      './editingStyleMedia': { posterForTemplate: id => `/poster/${id}.webp` },
      './templateCatalogClient': { resolveLocalizedCopy: c => c?.zh || '' },
      __globals: { window: win, document: win.document, navigator: win.navigator },
    }).default

    const container = win.document.getElementById('root')
    const root = createRoot(container)
    await act(async () => {
      root.render(React.createElement(RemoteCard, {
        item: { id: 'depth_zen', name: { zh: '禅意景深', en: 'Depth Zen' }, desc: { zh: '云端模板', en: 'Remote' }, badge: null, preview_mp4_url: null, preview_webm_url: null },
        locale: 'zh',
        reducedMotion: true,
        installingId: null,
        onInstall: id => installed.push(id),
      }))
    })

    const btn = container.querySelector('[data-testid="remote-style-install-btn"]')
    assert.ok(btn, 'top-right install pill should render')
    assert.match(btn.textContent, /↓\s*styles_lib\.action_get/)

    // Clicking pill invokes onInstall once (stopPropagation prevents double call from card)
    await act(async () => { btn.click() })
    assert.deepEqual(installed, ['depth_zen'])

    // Clicking card itself also triggers install
    await act(async () => { container.querySelector('.studio-style-card--remote').click() })
    assert.deepEqual(installed, ['depth_zen', 'depth_zen'])

    await act(async () => { root.unmount() })
  })

  const pickerCss = fs.readFileSync(path.join(srcRoot, 'features/studio/styles/quick-output-style-picker.css'), 'utf8')
  assert.match(
    pickerCss,
    /\.studio-style-card--remote\s+\.studio-style-preview-btn,\s*\.studio-style-install-btn\s*\{[\s\S]*top:\s*8px;[\s\S]*right:\s*8px;[\s\S]*bottom:\s*auto;[\s\S]*left:\s*auto;[\s\S]*transform:\s*none;[\s\S]*white-space:\s*nowrap;/,
  )
  assert.doesNotMatch(pickerCss, /bottom:\s*36px/)

  const launcherCss = fs.readFileSync(path.join(srcRoot, 'features/studio/styles/quick-output-launcher.css'), 'utf8')
  assert.match(launcherCss, /\.ac-launcher-dual-tab:focus\s*\{\s*outline:\s*none;\s*\}/)
  assert.match(launcherCss, /\.ac-launcher-dual-tab:focus-visible\s*\{/)
  assert.match(launcherCss, /\.ac-launcher-dual-thumbs\s*\{[\s\S]*display:\s*inline-flex;[\s\S]*gap:\s*3px;/)
  assert.match(launcherCss, /\.ac-launcher-dual-thumb\s*\{[\s\S]*position:\s*static;/)

  const wallCss = fs.readFileSync(path.join(srcRoot, 'features/home/HomeStyleCurtainWall.css'), 'utf8')
  assert.match(wallCss, /\.ac-glass-stream__row--landscape/)
  assert.match(wallCss, /\.ac-glass-tile--landscape\s*\{[\s\S]*width:\s*264px\s*!important;[\s\S]*height:\s*148px\s*!important;/)
})
