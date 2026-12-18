const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')

const srcRoot = path.join(__dirname, '../src')

test('Direction 2 Apple Liquid Glass dual-row stream: airy canvas, opposite drift, hover pause, in-place install', () => {
  const wallTsx = fs.readFileSync(path.join(srcRoot, 'features/home/HomeStyleCurtainWall.tsx'), 'utf8')
  const wallCss = fs.readFileSync(path.join(srcRoot, 'features/home/HomeStyleCurtainWall.css'), 'utf8')
  const catalogClient = fs.readFileSync(path.join(srcRoot, 'features/studio/templateCatalogClient.ts'), 'utf8')

  // Airy transparent container breathing on var(--ac-bg) with theme-adaptive edge fades
  assert.match(wallCss, /\.ac-glass-stream\s*\{[\s\S]*background:\s*transparent/)
  assert.match(wallCss, /linear-gradient\(90deg,\s*var\(--ac-bg\)/)
  assert.match(wallCss, /linear-gradient\(270deg,\s*var\(--ac-bg\)/)

  // Apple Liquid Glass selected lens sleeve & floating pill
  assert.match(wallCss, /\.ac-glass-tile-wrap\s*\{[\s\S]*backdrop-filter:\s*blur\(22px\)\s*saturate\(180%\)/)
  assert.match(wallCss, /\.ac-glass-pill\s*\{[\s\S]*backdrop-filter:\s*blur\(22px\)\s*saturate\(190%\)/)
  assert.match(wallTsx, /ac-glass-tile-wrap is-selected/)
  assert.match(wallTsx, /style-wall-active-badge/)

  // Dual-row opposite slow drift + hover pause + prefers-reduced-motion
  assert.match(wallCss, /ac-glass-drift-left/)
  assert.match(wallCss, /ac-glass-drift-right/)
  assert.match(wallCss, /animation-play-state:\s*paused/)
  assert.match(wallCss, /prefers-reduced-motion:\s*reduce/)

  // Top minimal control bar (share + clone + all styles)
  assert.match(wallTsx, /home-wall-share-btn/)
  assert.match(wallTsx, /home-wall-clone-btn/)
  assert.match(wallTsx, /home-wall-all-btn/)

  // Silent startup sync of full 70-template catalog & in-place remote install
  assert.match(catalogClient, /silentSyncedOnce/)
  assert.match(catalogClient, /syncTemplateCatalog\(\)/)
  assert.match(wallTsx, /installRemoteTemplate\(item\.id\)/)
  assert.match(wallTsx, /style-wall-installing-badge/)
})

test('ShareStyleStageModal close bug regression: one-shot previewShareAppliedRef + memoized useTemplateCatalog + Esc/backdrop/X close', () => {
  const home = fs.readFileSync(path.join(srcRoot, 'pages/HomePage.tsx'), 'utf8')
  const catalogClient = fs.readFileSync(path.join(srcRoot, 'features/studio/templateCatalogClient.ts'), 'utf8')
  const shareModal = fs.readFileSync(path.join(srcRoot, 'features/studio/ShareStyleStageModal.tsx'), 'utf8')

  // One-shot guard prevents ?previewShareStyle from reopening after setPreviewShareItem(null)
  assert.match(home, /const previewShareAppliedRef = useRef\(false\)/)
  assert.match(home, /if \(previewShareAppliedRef\.current/)
  assert.match(home, /previewShareAppliedRef\.current = true/)

  // useTemplateCatalog memoizes derived arrays so consumers never see unstable references per render
  assert.match(catalogClient, /const installed = useMemo\(\(\) => items\.filter\(item => item\.installed\), \[items\]\)/)
  assert.match(catalogClient, /const remote = useMemo\(\(\) => items\.filter\(item => !item\.installed\), \[items\]\)/)

  // Modal closes via X button, backdrop click, and Escape key
  assert.match(shareModal, /event\.key === 'Escape'/)
  assert.match(shareModal, /event\.target === event\.currentTarget/)
  assert.match(shareModal, /share-style-stage-close/)
})

test('ReleaseCinemaCurtain prioritizes newly published catalog posters & remote card install button clears preview mark', () => {
  const curtain = fs.readFileSync(path.join(srcRoot, 'features/home/ReleaseCinemaCurtain.tsx'), 'utf8')
  const pickerCss = fs.readFileSync(path.join(srcRoot, 'features/studio/styles/quick-output-style-picker.css'), 'utf8')

  assert.match(curtain, /item\.source !== 'builtin' && Boolean\(item\.poster_url\)/)
  assert.match(pickerCss, /\.studio-style-card--remote \.studio-style-preview-btn\s*\{[\s\S]*bottom:\s*36px/)
})
