const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')

const srcRoot = path.join(__dirname, '../src')

test('Option A ShareStyleStageModal matches founder V4 visual & copy rules', () => {
  const modal = fs.readFileSync(path.join(srcRoot, 'features/studio/ShareStyleStageModal.tsx'), 'utf8')
  const css = fs.readFileSync(path.join(srcRoot, 'features/studio/ShareStyleStageModal.css'), 'utf8')

  // 3 backdrop textures (darkroom / warm-paper / aurora)
  assert.match(modal, /'darkroom'/)
  assert.match(modal, /'warm-paper'/)
  assert.match(modal, /'aurora'/)
  assert.match(css, /\.ac-share-stage--darkroom/)
  assert.match(css, /\.ac-share-stage--warm-paper/)
  assert.match(css, /\.ac-share-stage--aurora/)

  // 3D mouse-tilt parallax + bottom bezel + 3 frosted dock actions
  assert.match(modal, /perspective\(1100px\)/)
  assert.match(modal, /ac-share-stage__bezel/)
  assert.match(modal, /\.autoclip-style/)
  assert.match(modal, /share-style-export-btn/)
  assert.match(modal, /share-style-poster-btn/)
  assert.match(modal, /share-style-copy-btn/)

  // Strict founder bans: zero gacha/card jargon & zero explanatory filler below dock
  assert.doesNotMatch(modal, /闪卡|HOLO LOOK|收集册|对方拖进/)
})

test('Style pack wiring: toolbar import, vars bar export-pack, and HomePage .autoclip-style drop (without social share modal)', () => {
  const toolbar = fs.readFileSync(path.join(srcRoot, 'features/studio/EditingStyleToolbar.tsx'), 'utf8')
  const varsBar = fs.readFileSync(path.join(srcRoot, 'features/studio/EditingStyleVarsBar.tsx'), 'utf8')
  const picker = fs.readFileSync(path.join(srcRoot, 'features/studio/EditingStylePicker.tsx'), 'utf8')
  const client = fs.readFileSync(path.join(srcRoot, 'features/studio/templateCatalogClient.ts'), 'utf8')
  const home = fs.readFileSync(path.join(srcRoot, 'pages/HomePage.tsx'), 'utf8')

  assert.match(client, /export function exportStylePackUrl/)
  assert.match(client, /export async function importTemplateArchive/)
  assert.match(toolbar, /style-import-pack-btn/)
  assert.match(toolbar, /\.autoclip-style\.zip/)
  assert.match(varsBar, /exportStylePackUrl/)
  assert.doesNotMatch(varsBar, /style-open-share-btn/)
  assert.doesNotMatch(picker, /<ShareStyleStageModal/)
  assert.doesNotMatch(home, /<ShareStyleStageModal/)
  assert.match(home, /handleStylePackDrop/)
  assert.match(home, /\.autoclip-style/)
})
