const { test } = require('node:test')
const assert = require('node:assert/strict')
const path = require('node:path')
const React = require('react')
const { createRoot } = require('react-dom/client')
const { act } = require('react')
const { loadTs } = require('./load-ts.cjs')

const srcRoot = path.join(__dirname, '../src')

async function withHappyDom(fn) {
  const { Window } = await import('happy-dom')
  const win = new Window({ url: 'http://localhost/' })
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
    value: win.navigator,
    configurable: true,
    writable: true,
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
    win.close()
  }
}

test('editingStyleCatalogUtils: assignPreview skips empty src and recovers cleanly after a prior error', () => {
  const utils = loadTs(path.join(srcRoot, 'features/studio/editingStyleCatalogUtils.ts'), {
    '../../i18n': { t: k => k },
    './editingStyle': { isBuiltinTemplate: () => false },
    './templateCatalogClient': { resolveLocalizedCopy: v => String(v || '') },
  })

  let loadCount = 0
  const attrs = new Map()
  const node = {
    preload: '',
    muted: false,
    src: '',
    error: null,
    dataset: {},
    getAttribute: k => attrs.get(k) ?? null,
    setAttribute: (k, v) => attrs.set(k, v),
    load: () => { loadCount += 1 },
    canPlayType: mime => (mime.includes('mp4') ? 'probably' : ''),
  }

  // Empty src must never be assigned to <video> (prevents bogus MEDIA_ERR_SRC_NOT_SUPPORTED)
  utils.assignPreview(node, '', '')
  assert.equal(node.src, '')

  // Normal assignment + fallback
  utils.assignPreview(node, '/a.mp4', '/a.webm')
  assert.equal(node.src, '/a.mp4')
  assert.equal(utils.tryFallbackPreview(node), true)
  assert.equal(node.src, '/a.webm')
  assert.equal(node.dataset.fallbackTried, '1')

  // Re-hovering after prior failure must reset fallbackTried and reload
  utils.assignPreview(node, '/a.mp4', '/a.webm')
  assert.equal(node.src, '/a.mp4')
  assert.equal(node.dataset.fallbackTried, undefined)
  assert.ok(loadCount >= 2)

  // Codec check: falls back to webm when mp4 is explicitly unsupported
  const webmOnlyNode = { canPlayType: mime => (mime.includes('mp4') ? '' : 'probably') }
  assert.equal(utils.previewUrl(webmOnlyNode, { mp4: '/x.mp4', webm: '/x.webm' }), '/x.webm')
  assert.equal(utils.previewUrl(node, { mp4: '/x.mp4', webm: '/x.webm' }), '/x.mp4')
})

test('loadStylePreview: built-in editorial uses bundled local asset instead of remote proxy URL', async () => {
  const media = loadTs(path.join(srcRoot, 'features/studio/editingStyleMedia.ts'), {
    '../../assets/editing-style/editorial.poster.webp': { default: '/bundled/editorial.poster.webp' },
    '../../assets/editing-style/street.poster.webp': { default: '/bundled/street.poster.webp' },
    '../../assets/editing-style/news.poster.webp': { default: '/bundled/news.poster.webp' },
    '../../assets/editing-style/cinema.poster.webp': { default: '/bundled/cinema.poster.webp' },
    '../../assets/editing-style/classic.poster.webp': { default: '/bundled/classic.poster.webp' },
    '../../assets/editing-style/editorial_landscape.poster.webp': { default: '/bundled/editorial_landscape.poster.webp' },
    '../../assets/editing-style/classic_landscape.poster.webp': { default: '/bundled/classic_landscape.poster.webp' },
    '../../assets/editing-style/showcase/postmarked.poster.webp': { default: '/p.webp' },
    '../../assets/editing-style/showcase/sumi.poster.webp': { default: '/p.webp' },
    '../../assets/editing-style/showcase/magazine_issue.poster.webp': { default: '/p.webp' },
    '../../assets/editing-style/showcase/editorial_serif.poster.webp': { default: '/p.webp' },
    '../../assets/editing-style/showcase/after_hours.poster.webp': { default: '/p.webp' },
    '../../assets/editing-style/showcase/drift.poster.webp': { default: '/p.webp' },
    '../../assets/editing-style/showcase/depth_zen.poster.webp': { default: '/p.webp' },
    '../../assets/editing-style/showcase/cobalt_gate.poster.webp': { default: '/p.webp' },
    '../../assets/editing-style/showcase/sun_chaser.poster.webp': { default: '/p.webp' },
    '../../assets/editing-style/showcase/sea_level.poster.webp': { default: '/p.webp' },
    '../../assets/editing-style/showcase/depth_neon_glow.poster.webp': { default: '/p.webp' },
    '../../assets/editing-style/showcase/sound_clash.poster.webp': { default: '/p.webp' },
    '../../assets/editing-style/showcase/city_blocks.poster.webp': { default: '/p.webp' },
    '../../assets/editing-style/showcase/silver_frame.poster.webp': { default: '/p.webp' },
    '../../assets/editing-style/showcase/highlight_note.poster.webp': { default: '/p.webp' },
    '../../assets/editing-style/showcase/bilingual_focus.poster.webp': { default: '/p.webp' },
    '../../assets/editing-style/showcase/pixel_relay.poster.webp': { default: '/p.webp' },
    '../../assets/editing-style/showcase/vinyl_room.poster.webp': { default: '/p.webp' },
    '../../assets/editing-style/showcase/cut_and_paste.poster.webp': { default: '/p.webp' },
    '../../assets/editing-style/showcase/depth_billboard.poster.webp': { default: '/p.webp' },
    '../../assets/editing-style/showcase/blueprint_demo.poster.webp': { default: '/p.webp' },
    '../../assets/editing-style/showcase/buttercream.poster.webp': { default: '/p.webp' },
    '../../assets/editing-style/showcase/pop_panel.poster.webp': { default: '/p.webp' },
    '../../assets/editing-style/showcase/kinetic_slam_pro.poster.webp': { default: '/p.webp' },
    '../../assets/editing-style/editorial.preview.mp4?url': { default: '/bundled/editorial.preview.mp4' },
    '../../assets/editing-style/editorial.preview.webm?url': { default: '/bundled/editorial.preview.webm' },
    './templateCatalogClient': {
      resolveTemplateAssetUrl: u => (u ? `http://127.0.0.1:8000${u}` : null),
    },
  })

  // Built-in editorial MUST use bundled local asset even if catalog item carries a proxy URL
  const edUrls = await media.loadStylePreview('editorial', {
    id: 'editorial',
    preview_mp4_url: '/api/v1/studio/templates/editorial/assets/preview.mp4',
    preview_webm_url: '/api/v1/studio/templates/editorial/assets/preview.webm',
  })
  assert.equal(edUrls.mp4, '/bundled/editorial.preview.mp4')
  assert.equal(edUrls.webm, '/bundled/editorial.preview.webm')

  // Remote template with only mp4 must not duplicate mp4 into webm
  const remoteUrls = await media.loadStylePreview('highlight_note', {
    id: 'highlight_note',
    preview_mp4_url: '/api/v1/studio/templates/highlight_note/assets/preview.mp4',
    preview_webm_url: null,
  })
  assert.equal(remoteUrls.mp4, 'http://127.0.0.1:8000/api/v1/studio/templates/highlight_note/assets/preview.mp4')
  assert.equal(remoteUrls.webm, '')
})

test('EditingStylePicker: template with no preview video URLs never calls play() or emits preview_failed', async () => {
  await withHappyDom(async win => {
    const failedEvents = []
    let playCalls = 0
    win.HTMLMediaElement.prototype.play = function () {
      playCalls += 1
      return Promise.reject(Object.assign(new Error('no source'), { name: 'NotSupportedError' }))
    }

    const EditingStylePicker = loadTs(path.join(srcRoot, 'features/studio/EditingStylePicker.tsx'), {
      __globals: { window: win, document: win.document, navigator: win.navigator, performance: globalThis.performance },
      antd: { Tooltip: ({ children }) => children },
      '../../i18n': { getLocale: () => 'en', t: k => k },
      '../../ui': { Btn: ({ children, onClick }) => React.createElement('button', { type: 'button', onClick }, children), Icon: {} },
      '../../analytics/studio': {
        trackTemplatePreviewFailed: payload => failedEvents.push(payload),
        trackTemplatePreviewPlayed: () => {},
      },
      './editingStyleMedia': {
        loadStylePreview: async () => ({ mp4: '', webm: '' }),
        posterForTemplate: () => '/poster.webp',
      },
      './templateCatalogClient': {
        resolveLocalizedCopy: v => (typeof v === 'string' ? v : v?.en || ''),
      },
      './useEditingStyleCatalog': {
        useEditingStyleCatalog: () => {
          const item = {
            id: 'undertone_16x9',
            name: { zh: '低饱和横屏', en: 'Undertone 16:9' },
            desc: { zh: '横屏', en: 'Landscape' },
            source: 'installed',
            installed: true,
            category: 'general',
            aspects: ['landscape'],
          }
          return {
            installedIds: ['undertone_16x9'],
            itemById: new Map([['undertone_16x9', item]]),
            visibleAll: [item],
            categories: ['all'],
            activeCategory: 'all',
            setActiveCategory: () => {},
            locale: 'en',
            installed: [item],
            remote: [],
            installingId: null,
            syncing: false,
            styleName: id => id,
            styleDesc: () => '',
            catalogError: '',
            refreshCatalog: () => {},
            onInstallRemote: async () => {},
            onSync: async () => {},
            onUninstall: async () => {},
          }
        },
      },
      './EditingStyleGalleryModal': { default: () => null },
      './EditingStyleRemoteGrid': { default: () => null },
      './EditingStyleVarsBar': { default: () => null },
      './TemplateCloneModal': { default: () => null },
      '../../analytics/flags': { useFlag: () => false },
    }).default

    const container = win.document.getElementById('root')
    const root = createRoot(container)
    await act(async () => {
      root.render(React.createElement(EditingStylePicker, {
        value: 'undertone_16x9',
        aspect: 'landscape',
        onChange: () => {},
      }))
    })
    await act(async () => {
      await new Promise(r => setTimeout(r, 20))
    })

    assert.equal(playCalls, 0, 'must not call video.play() when preview URLs are empty')
    assert.equal(failedEvents.length, 0, 'must not emit studio_template_preview_failed when template has no preview video')

    await act(async () => {
      root.unmount()
    })
  })
})

test('ProviderFields: built-in compatible catalog preset renders docs_url key link and placeholder', async () => {
  await withHappyDom(async win => {
    const opened = []
    const ProviderFields = loadTs(path.join(srcRoot, 'features/settings/ProviderFields.tsx'), {
      antd: {
        Select: () => null,
        Input: Object.assign(
          props => React.createElement('input', { 'aria-label': props['aria-label'], value: props.value, placeholder: props.placeholder, onChange: () => {} }),
          {
            Password: props => React.createElement('input', { type: 'password', 'aria-label': props['aria-label'], value: props.value, placeholder: props.placeholder, onChange: () => {} }),
          },
        ),
      },
      '../../i18n': { t: k => k },
      '../../ui': {
        Btn: ({ children, onClick }) => React.createElement('button', { type: 'button', onClick }, children),
        Row: ({ label, hint, children }) => React.createElement('div', null, React.createElement('span', null, label), hint ? React.createElement('small', null, hint) : null, children),
      },
      '../../utils/externalLinks': { openExternalLink: url => opened.push(url) },
      '../../analytics/events': { trackSponsorLinkOpened: () => {} },
      '../../analytics/trackingUrl': { hasTrackingParam: () => false },
      './providers': {
        PROVIDERS: { compatible: { short: 'Compatible', placeholder: 'sk-…' } },
        contextHintFor: () => '',
        providerPickerOptions: () => [],
      },
      './modelSettingsLogic': { presetKey: () => 'compatible' },
      './providerAccess': {
        canEditAddress: () => false,
        hintProviderForKey: () => null,
        keyHintCopy: () => '',
        normalizeCompatibleUrl: u => ({ url: u, warnings: [] }),
        sponsorKeyLink: () => null,
        validationCopy: () => '',
      },
      './keyGuideWatch': { offerPastedKey: () => false },
      './providerUrl': { collapseSpaces: s => s, normalizeProviderBaseUrl: u => u },
      './sponsorPromoState': {
        NEUTRAL_PROVIDER_COPY: 'neutral',
        isTrustedSponsorId: () => false,
        promotionAllowsUpsell: () => false,
        promotionRegisterUrl: () => null,
      },
      '../studio/failureAction': { rechargeTarget: () => null },
    }).default

    const container = win.document.getElementById('root')
    const root = createRoot(container)
    await act(async () => {
      root.render(React.createElement(ProviderFields, {
        connection: { id: 'c1', provider: 'compatible', base_url: 'https://api.groq.com/openai/v1', api_key: '', has_key: false },
        catalogPreset: {
          id: 'groq',
          dynamic: false,
          docs_url: 'https://console.groq.com/keys',
          placeholder: 'gsk_…',
        },
        onEdit: () => {},
        onChoose: () => {},
        label: s => s,
      }))
    })

    const link = win.document.querySelector('[data-testid="catalog-provider-key-link"]')
    assert.ok(link, 'should render Get API Key link from catalogPreset.docs_url')
    assert.equal(link.getAttribute('href'), 'https://console.groq.com/keys')
    assert.equal(win.document.querySelector('input[type="password"]').getAttribute('placeholder'), 'gsk_…')

    await act(async () => {
      link.click()
    })
    assert.deepEqual(opened, ['https://console.groq.com/keys'])

    await act(async () => {
      root.unmount()
    })
  })
})

