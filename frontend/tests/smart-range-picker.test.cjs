const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { loadTs } = require('./load-ts.cjs')

const root = path.join(__dirname, '..')
const read = (rel) => fs.readFileSync(path.join(root, rel), 'utf8')
const plain = (v) => JSON.parse(JSON.stringify(v))

const mod = loadTs('../studio/smartRange.ts', {})

test('extractUrlTimestampSec parses YouTube & Bilibili timestamp query and hash formats', () => {
  assert.equal(mod.extractUrlTimestampSec('https://youtu.be/karpathy-agents-2026?t=4215'), 4215)
  assert.equal(mod.extractUrlTimestampSec('https://www.youtube.com/watch?v=abc&t=1h10m15s'), 4215)
  assert.equal(mod.extractUrlTimestampSec('https://www.bilibili.com/video/BV1xx411c7mD?t=70m'), 4200)
  assert.equal(mod.extractUrlTimestampSec('https://www.youtube.com/watch?v=abc&start=120'), 120)
  assert.equal(mod.extractUrlTimestampSec('https://www.youtube.com/watch?v=abc'), null)
  assert.equal(mod.extractUrlTimestampSec('not-a-url'), null)
})

test('parseRangeInput supports natural time formats and clamps to duration', () => {
  assert.equal(mod.parseRangeInput('1:07:12', 9600), 4032)
  assert.equal(mod.parseRangeInput('14:20', 9600), 860)
  assert.equal(mod.parseRangeInput('70m', 9600), 4200)
  assert.equal(mod.parseRangeInput('99999', 3600), 3600)
  assert.equal(mod.parseRangeInput('bad', 3600), null)
})

test('toggleChapterSelection supports single click, contiguous multi-select, and reset', () => {
  const chapters = [
    { title: 'Intro', start_sec: 0, end_sec: 600 },
    { title: 'Why AI Fails', start_sec: 600, end_sec: 1800 },
    { title: 'Growth', start_sec: 1800, end_sec: 3000 },
  ]
  const first = plain(mod.toggleChapterSelection(chapters, null, 1))
  assert.deepEqual(first, { firstIdx: 1, lastIdx: 1, range: { start: 600, end: 1800 } })

  const span = plain(mod.toggleChapterSelection(chapters, { firstIdx: 1, lastIdx: 1 }, 2))
  assert.deepEqual(span, { firstIdx: 1, lastIdx: 2, range: { start: 600, end: 3000 } })

  const cleared = mod.toggleChapterSelection(chapters, { firstIdx: 1, lastIdx: 1 }, 1)
  assert.equal(cleared, null)
})

test('computeSavingsMeta calculates selected minutes, percentage saved, and speedup', () => {
  const meta = plain(mod.computeSavingsMeta(860, 4920, 8060))
  assert.equal(meta.selectedMin, 68)
  assert.equal(meta.pct, 50)
  assert.equal(meta.savedPct, 50)
  assert.equal(meta.speedup, '2.0')
})

test('SmartRangePicker uses zero-modal inline grid-template-rows reveal and warm-gray #eae8e1 pills', () => {
  const css = read('src/features/studio/styles/smart-range.css')
  assert.match(css, /grid-template-rows:\s*0fr/)
  assert.match(css, /380ms cubic-bezier\(0\.22, 1, 0\.36, 1\)/)
  assert.match(css, /blur\(6px\)/)
  assert.match(css, /#eae8e1/i)
  assert.match(css, /\.ac-range-drawer\.is-open\.is-settled\s+\.ac-range-drawer-clip\s*\{\s*overflow:\s*visible/)
  assert.match(css, /\.ac-range-filmstrip-frames/)
  assert.match(css, /\.ac-range-filmstrip-mask/)

  const importSrc = read('src/features/studio/CreativeImport.tsx')
  assert.match(importSrc, /<SmartRangePicker/)
  assert.match(importSrc, /launcher-range-pill/)
  assert.match(importSrc, /rangeManaged=/)

  const previewSrc = read('src/features/studio/UrlPreview.tsx')
  assert.match(previewSrc, /!rangeManaged\s*&&\s*suggestFirstWindow/)
})

test('computeBubbleDimensions adapts to portrait, square, and landscape video aspect ratios without stretching', () => {
  const portrait = plain(mod.computeBubbleDimensions(1080, 1920))
  assert.equal(portrait.orientation, 'portrait')
  assert.ok(portrait.height > portrait.width)
  assert.equal(portrait.width, 81)
  assert.equal(portrait.height, 144)

  const landscape = plain(mod.computeBubbleDimensions(1920, 1080))
  assert.equal(landscape.orientation, 'landscape')
  assert.ok(landscape.width > landscape.height)
  assert.equal(landscape.width, 148)
  assert.equal(landscape.height, 83)

  const square = plain(mod.computeBubbleDimensions(1080, 1080))
  assert.equal(square.orientation, 'square')
  assert.equal(square.width, 104)
  assert.equal(square.height, 104)
})

test('computeFilmstripTimestamps distributes 12 frames evenly across local video duration', () => {
  const ts = plain(mod.computeFilmstripTimestamps(120, 12))
  assert.equal(ts.length, 12)
  assert.equal(ts[0], 5)
  assert.equal(ts[11], 115)
  assert.deepEqual(plain(mod.computeFilmstripTimestamps(0, 12)), [])
})
