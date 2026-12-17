const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { loadTs } = require('./load-ts.cjs')

function memoryStorage(initial = {}) {
  const data = new Map(Object.entries(initial))
  return {
    getItem: key => data.get(key) ?? null,
    setItem: (key, value) => { data.set(key, String(value)) },
    removeItem: key => { data.delete(key) },
    dump: () => Object.fromEntries(data.entries()),
  }
}

const templateMemory = loadTs(path.join(__dirname, '../src/features/studio/templateMemory.ts'))
const whatsNew = loadTs(path.join(__dirname, '../src/features/home/whatsNew.ts'))

test('templateMemory: persists and restores builtin and custom Style Clone templates', () => {
  const box = memoryStorage()
  templateMemory.bindTemplateStorage(box)

  assert.equal(templateMemory.readRememberedTemplate(), null)
  assert.equal(templateMemory.writeRememberedTemplate('street'), true)
  assert.equal(templateMemory.readRememberedTemplate(), 'street')

  assert.equal(templateMemory.writeRememberedTemplate('founder_clip_v2'), true)
  assert.equal(templateMemory.readRememberedTemplate(), 'founder_clip_v2')

  assert.equal(templateMemory.writeRememberedTemplate('../etc/passwd'), false)
  assert.equal(templateMemory.writeRememberedTemplate('<script>alert(1)</script>'), false)
  assert.equal(templateMemory.writeRememberedTemplate(''), false)
  assert.equal(templateMemory.readRememberedTemplate(), 'founder_clip_v2')

  templateMemory.clearRememberedTemplate()
  assert.equal(templateMemory.readRememberedTemplate(), null)
})

test('templateMemory: resolveRememberedTemplate keeps installed clones and drops uninstalled ones', () => {
  assert.equal(templateMemory.resolveRememberedTemplate('cinema', ['editorial', 'street']), 'cinema')
  assert.equal(templateMemory.resolveRememberedTemplate('my_clone_1', ['editorial', 'my_clone_1']), 'my_clone_1')
  assert.equal(templateMemory.resolveRememberedTemplate('my_clone_1', ['editorial', 'street']), undefined)
  assert.equal(templateMemory.resolveRememberedTemplate('my_clone_1', []), 'my_clone_1')
  assert.equal(templateMemory.resolveRememberedTemplate(null, ['editorial']), undefined)
})

test('whatsNew: fresh install seeds silently and does not show curtain', () => {
  const box = memoryStorage()
  const state = whatsNew.evaluateWhatsNew('v1.7.9', box)
  assert.equal(state.show, false)
  assert.equal(state.currentVersion, '1.7.9')
  assert.equal(state.previousVersion, null)
  assert.equal(box.getItem(whatsNew.LAST_SEEN_VERSION_KEY), '1.7.9')
})

test('whatsNew: same version stays hidden, upgrade shows once until acknowledged', () => {
  const box = memoryStorage({ [whatsNew.LAST_SEEN_VERSION_KEY]: '1.7.8' })

  assert.equal(whatsNew.evaluateWhatsNew('1.7.8', box).show, false)

  const upgraded = whatsNew.evaluateWhatsNew('v1.7.9', box)
  assert.equal(upgraded.show, true)
  assert.equal(upgraded.previousVersion, '1.7.8')
  assert.equal(upgraded.currentVersion, '1.7.9')

  assert.equal(whatsNew.acknowledgeWhatsNew('v1.7.9', box), true)
  const afterAck = whatsNew.evaluateWhatsNew('1.7.9', box)
  assert.equal(afterAck.show, false)
  assert.equal(afterAck.previousVersion, '1.7.9')
})

test('whatsNew: handles empty/unknown versions and storage errors safely', () => {
  const box = memoryStorage({ [whatsNew.LAST_SEEN_VERSION_KEY]: '1.7.8' })
  assert.equal(whatsNew.evaluateWhatsNew('', box).show, false)
  assert.equal(whatsNew.evaluateWhatsNew('unknown', box).show, false)
  assert.equal(whatsNew.evaluateWhatsNew('0.0.0', box).show, false)

  const broken = {
    getItem() { throw new Error('blocked') },
    setItem() { throw new Error('blocked') },
    removeItem() { throw new Error('blocked') },
  }
  assert.equal(whatsNew.evaluateWhatsNew('1.7.9', broken).show, false)
  assert.equal(whatsNew.acknowledgeWhatsNew('1.7.9', broken), false)
})

test('V4 design contract: HomeStyleCurtainWall, ReleaseCinemaCurtain, and HomePage wiring', () => {
  const home = fs.readFileSync(path.join(__dirname, '../src/pages/HomePage.tsx'), 'utf8')
  const importer = fs.readFileSync(path.join(__dirname, '../src/features/studio/CreativeImport.tsx'), 'utf8')
  const wall = fs.readFileSync(path.join(__dirname, '../src/features/home/HomeStyleCurtainWall.tsx'), 'utf8')
  const curtain = fs.readFileSync(path.join(__dirname, '../src/features/home/ReleaseCinemaCurtain.tsx'), 'utf8')

  assert.match(home, /<HomeStyleCurtainWall/)
  assert.match(home, /<ReleaseCinemaCurtain/)
  assert.match(home, /<TemplateCloneModal/)
  assert.match(home, /home-weekly-pill/)
  assert.match(importer, /readRememberedTemplate/)
  assert.match(importer, /writeRememberedTemplate/)
  assert.match(importer, /!flagEnabled\('autoclip_safe_mode'\)/)

  // Bottom-bezel label placement (zero corner overlay inside video frame)
  assert.match(wall, /ac-style-wall__bezel/)
  assert.match(wall, /style-wall-active-badge/)

  // Founder requirement: zero "升级后仅展示一次" filler copy & zero banned gacha/card jargon
  assert.doesNotMatch(curtain, /升级后仅展示一次/)
  for (const src of [wall, curtain, home]) {
    assert.doesNotMatch(src, /闪卡|HOLO LOOK|收集册/)
  }
})
