const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { loadTs } = require('./load-ts.cjs')

const src = path.join(__dirname, '..', 'src')
const cache = loadTs(path.join(src, 'features/settings/setupStatusCache.ts'))

test('setupStatusCache persists confirmed setupNeeded across HomePage remounts', () => {
  cache.resetCachedSetupNeededForTests()
  assert.equal(cache.readCachedSetupNeeded(), null)
  cache.writeCachedSetupNeeded(true)
  assert.equal(cache.readCachedSetupNeeded(), true)
  cache.writeCachedSetupNeeded(false)
  assert.equal(cache.readCachedSetupNeeded(), false)
  cache.resetCachedSetupNeededForTests()
  assert.equal(cache.readCachedSetupNeeded(), null)
})

test('HomePage caches setupNeeded, blocks intermediate null-state flash, and shows curtain wall in welcome mode', () => {
  const homeSrc = fs.readFileSync(path.join(src, 'pages/HomePage.tsx'), 'utf8')
  const setupSrc = fs.readFileSync(path.join(src, 'features/settings/FirstRunSetup.tsx'), 'utf8')
  const wallCss = fs.readFileSync(path.join(src, 'features/home/HomeStyleCurtainWall.css'), 'utf8')

  // Module cache wired in both FirstRunSetup and HomePage + SETTINGS_SAVED_EVENT listener
  assert.match(setupSrc, /writeCachedSetupNeeded\(needed\)/)
  assert.match(homeSrc, /useState<boolean \| null>\(\(\) => readCachedSetupNeeded\(\)\)/)
  assert.match(homeSrc, /SETTINGS_SAVED_EVENT/)

  // Cold boot setupNeeded === null never flashes CreativeImport workbench or "我的项目 0"
  assert.match(homeSrc, /setupNeeded === null \?[\s\S]*home-setup-loading/)
  assert.match(homeSrc, /setupNeeded !== null && !\(setupNeeded && !projects\.length\)/)

  // Welcome mode (setupNeeded === true) ALSO shows HomeStyleCurtainWall below Hero with breathing room
  assert.match(homeSrc, /setupNeeded !== null && templatesOn/)
  assert.match(homeSrc, /ac-home-curtain--welcome/)
  assert.match(homeSrc, /onOpenClone=\{\(\) => \(setupNeeded \? setSetupRequest\(n => n \+ 1\) : setCloneOpen\(true\)\)\}/)
  assert.match(wallCss, /\.ac-home-curtain--welcome \.ac-glass-stream\s*\{[^}]*margin-top:\s*44px/)
})

test('posterForTemplate distributes offline/non-builtin IDs deterministically across all 5 built-in posters and applyPosterFallback guards loops', () => {
  const media = loadTs(path.join(src, 'features/studio/editingStyleMedia.ts'), {
    '../../assets/editing-style/editorial.poster.webp': { default: '/posters/editorial.webp' },
    '../../assets/editing-style/street.poster.webp': { default: '/posters/street.webp' },
    '../../assets/editing-style/news.poster.webp': { default: '/posters/news.webp' },
    '../../assets/editing-style/cinema.poster.webp': { default: '/posters/cinema.webp' },
    '../../assets/editing-style/classic.poster.webp': { default: '/posters/classic.webp' },
    './templateCatalogClient': {
      resolveTemplateAssetUrl: url => (url ? String(url) : ''),
    },
  })

  // Built-in 5 retain their exact poster
  assert.equal(media.posterForTemplate('editorial'), '/posters/editorial.webp')
  assert.equal(media.posterForTemplate('street'), '/posters/street.webp')
  assert.equal(media.posterForTemplate('news'), '/posters/news.webp')
  assert.equal(media.posterForTemplate('cinema'), '/posters/cinema.webp')
  assert.equal(media.posterForTemplate('classic'), '/posters/classic.webp')

  // Remote poster_url still takes priority when available
  assert.equal(
    media.posterForTemplate('remote_x', { id: 'remote_x', poster_url: 'https://cdn.example/x.webp' }),
    'https://cdn.example/x.webp',
  )

  // Non-builtin IDs without poster_url deterministically spread across all 5 built-in posters
  const seen = new Set()
  for (let i = 0; i < 30; i += 1) {
    const id = `remote_style_${i}`
    const first = media.posterForTemplate(id, { id, category: 'knowledge' })
    const second = media.posterForTemplate(id, { id, category: 'knowledge' })
    assert.equal(first, second, `posterForTemplate must be deterministic for ${id}`)
    seen.add(first)
  }
  assert.equal(seen.size, 5, `expected all 5 built-in posters to be used, got ${[...seen].join(', ')}`)

  // applyPosterFallback swaps broken remote src once and prevents onError loops
  const fakeImg = {
    src: 'https://cdn.example/broken.webp',
    dataset: {},
    getAttribute(attr) { return attr === 'src' ? this.src : null },
  }
  const expectedFallback = media.fallbackPosterForTemplate('remote_broken_1')
  media.applyPosterFallback(fakeImg, 'remote_broken_1')
  assert.equal(fakeImg.src, expectedFallback)
  assert.equal(fakeImg.dataset.posterFallbackApplied, '1')

  // Second onError call is a no-op
  fakeImg.src = '/mutated-after-fallback.webp'
  media.applyPosterFallback(fakeImg, 'remote_broken_1')
  assert.equal(fakeImg.src, '/mutated-after-fallback.webp')
})

test('HomeStyleCurtainWall staggers adjacent duplicate offline posters and wires onError fallback in wall & library', () => {
  const wallSrc = fs.readFileSync(path.join(src, 'features/home/HomeStyleCurtainWall.tsx'), 'utf8')
  const libSrc = fs.readFileSync(path.join(src, 'pages/StylesLibraryPage.tsx'), 'utf8')

  assert.match(wallSrc, /onError=\{event => applyPosterFallback\?\.\(event\.currentTarget, item\.id, item\)\}/)
  assert.match(libSrc, /onError=\{event => applyPosterFallback\?\.\(event\.currentTarget, item\.id, item\)\}/)

  // Verify buildDualRows avoids adjacent identical fallback posters in both rows & loop seam
  const media = loadTs(path.join(src, 'features/studio/editingStyleMedia.ts'), {
    '../../assets/editing-style/editorial.poster.webp': { default: '/posters/editorial.webp' },
    '../../assets/editing-style/street.poster.webp': { default: '/posters/street.webp' },
    '../../assets/editing-style/news.poster.webp': { default: '/posters/news.webp' },
    '../../assets/editing-style/cinema.poster.webp': { default: '/posters/cinema.webp' },
    '../../assets/editing-style/classic.poster.webp': { default: '/posters/classic.webp' },
    './templateCatalogClient': {
      resolveTemplateAssetUrl: url => (url ? String(url) : ''),
    },
  })

  const wallMod = loadTs(path.join(src, 'features/home/HomeStyleCurtainWall.tsx'), {
    react: { useEffect: () => {}, useMemo: fn => fn(), useRef: v => ({ current: v }), useState: v => [v, () => {}] },
    'react-i18next': { useTranslation: () => ({ t: k => k }) },
    '../../i18n': { getLocale: () => 'zh-CN', t: k => k },
    '../../ui': { acToast: { error: () => {} } },
    '../../analytics/studio': {
      trackTemplateOverride: () => {},
      trackTemplatePickerShown: () => {},
      trackTemplatePreviewFailed: () => {},
      trackTemplatePreviewPlayed: () => {},
    },
    '../../analytics/workflow': { telemetryId: () => 'flow-1' },
    '../studio/editingStyle': { chosenTemplate: id => id || 'editorial' },
    '../studio/editingStyleCatalogUtils': {
      assignPreview: () => {},
      classifyPreviewError: () => null,
      fallbackPreviewUrl: () => '',
      previewUrl: () => '',
      resolveTemplateDisplayName: item => item.id,
      tryFallbackPreview: () => false,
    },
    '../studio/editingStyleMedia': media,
    '../studio/editingStyleSession': { readStyle: () => null },
    '../studio/templateCatalogClient': {
      installRemoteTemplate: async () => {},
      useTemplateCatalog: () => ({ items: [] }),
    },
    './HomeStyleCurtainWall.css': {},
  })

  // 20 offline items with no poster_url -> all fall back to the 5 built-in posters
  const offlineItems = [
    { id: 'editorial', installed: true, source: 'builtin' },
    { id: 'street', installed: true, source: 'builtin' },
    { id: 'news', installed: true, source: 'builtin' },
    { id: 'cinema', installed: true, source: 'builtin' },
    { id: 'classic', installed: true, source: 'builtin' },
    ...Array.from({ length: 15 }, (_, idx) => ({
      id: `cloud_style_${idx}`,
      installed: false,
      source: 'remote',
      poster_url: '',
    })),
  ]

  const { row1, row2 } = wallMod.buildDualRows(offlineItems, 'editorial')
  assert.equal(row1[3].item.id, 'editorial', 'selected anchor stays at slot 3 of row1')
  for (const [label, row] of [['row1', row1], ['row2', row2]]) {
    const posters = row.map(e => media.posterForTemplate(e.item.id, e.item))
    for (let i = 1; i < posters.length; i += 1) {
      assert.notEqual(
        posters[i],
        posters[i - 1],
        `${label} should not place identical fallback posters adjacent at index ${i - 1}/${i}`,
      )
    }
    assert.notEqual(
      posters[posters.length - 1],
      posters[0],
      `${label} should not repeat the same fallback poster across the loop seam`,
    )
  }
})
