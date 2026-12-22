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
