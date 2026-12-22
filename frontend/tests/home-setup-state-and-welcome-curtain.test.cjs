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

const SHOWCASE_SLUGS = [
  'postmarked', 'sumi', 'magazine_issue', 'editorial_serif',
  'after_hours', 'drift', 'depth_zen', 'cobalt_gate',
  'sun_chaser', 'sea_level', 'depth_neon_glow', 'sound_clash',
  'city_blocks', 'silver_frame', 'highlight_note', 'bilingual_focus',
  'pixel_relay', 'vinyl_room', 'cut_and_paste', 'depth_billboard',
  'blueprint_demo', 'buttercream', 'pop_panel', 'kinetic_slam_pro',
]

function buildMediaMocks() {
  const mocks = {
    '../../assets/editing-style/editorial.poster.webp': { default: '/posters/editorial.webp' },
    '../../assets/editing-style/street.poster.webp': { default: '/posters/street.webp' },
    '../../assets/editing-style/news.poster.webp': { default: '/posters/news.webp' },
    '../../assets/editing-style/cinema.poster.webp': { default: '/posters/cinema.webp' },
    '../../assets/editing-style/classic.poster.webp': { default: '/posters/classic.webp' },
    './templateCatalogClient': {
      resolveTemplateAssetUrl: url => (url ? String(url) : ''),
    },
  }
  for (const slug of SHOWCASE_SLUGS) {
    mocks[`../../assets/editing-style/showcase/${slug}.poster.webp`] = {
      default: `/posters/showcase/${slug}.webp`,
    }
  }
  return mocks
}

test('24 curated showcase posters stay <= 450 KB, posterForTemplate uses local showcase covers, and applyPosterFallback guards loops', () => {
  const showcaseDir = path.join(src, 'assets/editing-style/showcase')
  let totalBytes = 0
  for (const slug of SHOWCASE_SLUGS) {
    const stat = fs.statSync(path.join(showcaseDir, `${slug}.poster.webp`))
    assert.ok(stat.size > 0, `showcase poster ${slug} must be non-empty`)
    totalBytes += stat.size
  }
  assert.ok(totalBytes <= 450 * 1024, `24 showcase posters must be <= 450 KB, got ${(totalBytes / 1024).toFixed(1)} KB`)

  const media = loadTs(path.join(src, 'features/studio/editingStyleMedia.ts'), buildMediaMocks())
  assert.equal(Object.keys(media.SHOWCASE_POSTERS).length, 24)
  assert.equal(media.SHOWCASE_POSTER_POOL.length, 24)

  // Built-in 5 retain their exact poster; curated 24 showcase IDs resolve to local WebP directly
  assert.equal(media.posterForTemplate('editorial'), '/posters/editorial.webp')
  assert.equal(media.posterForTemplate('classic'), '/posters/classic.webp')
  assert.equal(
    media.posterForTemplate('postmarked', { id: 'postmarked', poster_url: 'https://cdn.example/remote.webp' }),
    '/posters/showcase/postmarked.webp',
  )

  // Non-showcase remote poster_url still takes priority when available
  assert.equal(
    media.posterForTemplate('remote_x', { id: 'remote_x', poster_url: 'https://cdn.example/x.webp' }),
    'https://cdn.example/x.webp',
  )

  // Non-builtin IDs without poster_url deterministically spread across the 24-poster showcase pool
  const seen = new Set()
  for (let i = 0; i < 120; i += 1) {
    const id = `remote_style_${i}`
    const first = media.posterForTemplate(id, { id, category: 'knowledge' })
    const second = media.posterForTemplate(id, { id, category: 'knowledge' })
    assert.equal(first, second, `posterForTemplate must be deterministic for ${id}`)
    seen.add(first)
  }
  assert.ok(seen.size >= 20, `expected broad distribution across 24 showcase posters, got ${seen.size}`)

  // applyPosterFallback swaps broken remote src once (respecting optional override) and prevents onError loops
  const fakeImg = {
    src: 'https://cdn.example/broken.webp',
    dataset: {},
    getAttribute(attr) { return attr === 'src' ? this.src : null },
  }
  media.applyPosterFallback(fakeImg, 'remote_broken_1', undefined, '/posters/showcase/cobalt_gate.webp')
  assert.equal(fakeImg.src, '/posters/showcase/cobalt_gate.webp')
  assert.equal(fakeImg.dataset.posterFallbackApplied, '1')

  // Second onError call is a no-op
  fakeImg.src = '/mutated-after-fallback.webp'
  media.applyPosterFallback(fakeImg, 'remote_broken_1')
  assert.equal(fakeImg.src, '/mutated-after-fallback.webp')
})

test('HomeStyleCurtainWall delivers 20 unique posters across Row 1 + Row 2 offline and interleaves all 15 collections online', () => {
  const wallSrc = fs.readFileSync(path.join(src, 'features/home/HomeStyleCurtainWall.tsx'), 'utf8')
  const libSrc = fs.readFileSync(path.join(src, 'pages/StylesLibraryPage.tsx'), 'utf8')

  assert.match(wallSrc, /onError=\{event => applyPosterFallback\?\.\(event\.currentTarget, item\.id, item, fallbackPoster\)\}/)
  assert.match(libSrc, /onError=\{event => applyPosterFallback\?\.\(event\.currentTarget, item\.id, item\)\}/)

  const media = loadTs(path.join(src, 'features/studio/editingStyleMedia.ts'), buildMediaMocks())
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

  // Case A: Pure offline with only 5 built-ins -> padded to 20 tiles, all 20 have distinct posters
  const fiveBuiltins = [
    { id: 'editorial', installed: true, source: 'builtin' },
    { id: 'street', installed: true, source: 'builtin' },
    { id: 'news', installed: true, source: 'builtin' },
    { id: 'cinema', installed: true, source: 'builtin' },
    { id: 'classic', installed: true, source: 'builtin' },
  ]
  const offlineDual = wallMod.buildDualRows(fiveBuiltins, 'editorial')
  assert.equal(offlineDual.row1[2].item.id, 'editorial', 'selected anchor stays at focal slot of row1 for 5 built-ins')
  const all20Posters = [...offlineDual.row1, ...offlineDual.row2].map(e => e.posterSrc)
  assert.equal(all20Posters.length, 20)
  assert.equal(new Set(all20Posters).size, 20, 'all 20 visible offline tiles must have distinct posters')

  // Case B: Online catalog with 15 collections -> round-robin includes all 15 collections across row1+row2
  const collections = [
    'tokyo_journal', 'european_editorial', 'documentary_cinema', 'modern_luxury', 'california_diaries',
    'midnight_culture', 'swiss_international', 'analog_archive', 'knowledge', 'creator_gaming',
    'creator_podcast', 'creator_interview', 'creator_tech', 'creator_lifestyle', 'trending',
  ]
  const onlineItems = [
    ...fiveBuiltins,
    ...collections.flatMap(col => [1, 2, 3].map(n => ({
      id: `${col}_${n}`,
      collection: col,
      installed: false,
      source: 'remote',
      poster_url: `https://cdn.example/${col}_${n}.webp`,
    }))),
  ]
  const onlineDual = wallMod.buildDualRows(onlineItems, 'editorial')
  const representedCols = new Set(
    [...onlineDual.row1, ...onlineDual.row2].map(e => e.item.collection).filter(Boolean),
  )
  assert.equal(representedCols.size, 15, 'all 15 collections should be represented in the dual-row stream')
})
