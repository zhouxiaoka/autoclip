const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { loadTs } = require('./load-ts.cjs')

const exploration = loadTs(path.join(__dirname, '../src/features/studio/templateExploration.ts'))
const workflow = loadTs(path.join(__dirname, '../src/analytics/workflow.ts'))

function makeCatalog(count = 355) {
  return Array.from({ length: count }, (_, idx) => ({
    id: `tpl_${String(idx).padStart(3, '0')}`,
    collection: idx >= 24 && idx < 34 ? 'trending' : 'editorial',
    ordinary_footage_verified: idx % 17 === 0 ? false : true,
  }))
}

test('anchors 0..2 never move, 6 slots at [3,11,19,27,35,43] = exact 12.5% of top 48, zero duplicate IDs', () => {
  const catalog = makeCatalog(355)
  const result = exploration.applyColdStartExplorationSlots(catalog, {
    seed: 'device_alpha_01',
    dateKey: '2026-12-19',
    statusFilter: 'all',
    category: 'all',
    searchQuery: '',
  })

  assert.equal(result.items.length, catalog.length)
  // Top 3 anchors untouched
  assert.deepEqual(
    Array.from(result.items.slice(0, 3), x => x.id),
    ['tpl_000', 'tpl_001', 'tpl_002'],
  )
  // Exact 6 exploration slots in top 48 (6 / 48 = 12.5%)
  const slots = [3, 11, 19, 27, 35, 43]
  assert.equal(result.explorationIds.size, 6)
  for (const pos of slots) {
    const item = result.items[pos]
    assert.ok(result.explorationIds.has(item.id), `index ${pos} must be an exploration card`)
    const origIdx = Number(item.id.replace('tpl_', ''))
    assert.ok(origIdx >= 24, `exploration item ${item.id} must come from tail index >= 24`)
    assert.notEqual(item.collection, 'trending', 'trending collection must be excluded outside trending view')
  }
  const exploredInTop48 = result.items.slice(0, 48).filter(x => result.explorationIds.has(x.id)).length
  assert.equal(exploredInTop48 / 48, 0.125)

  // Zero duplicate IDs and every original ID preserved
  const idSet = new Set(result.items.map(x => x.id))
  assert.equal(idSet.size, catalog.length)
  // Non-explored items preserve exact relative order
  const nonExploredOutput = Array.from(result.items.filter(x => !result.explorationIds.has(x.id)), x => x.id)
  const nonExploredOriginal = catalog.filter(x => !result.explorationIds.has(x.id)).map(x => x.id)
  assert.deepEqual(nonExploredOutput, nonExploredOriginal)
})

test('same device + same day is 100% deterministic; different days & devices rotate across the long tail', () => {
  const catalog = makeCatalog(355)
  const a = exploration.applyColdStartExplorationSlots(catalog, { seed: 'dev_a', dateKey: '2026-12-19' })
  const b = exploration.applyColdStartExplorationSlots(catalog, { seed: 'dev_a', dateKey: '2026-12-19' })
  assert.deepEqual(Array.from(a.items, x => x.id), Array.from(b.items, x => x.id))

  // Across 20 days on one device, exploration picks rotate broadly
  const seenAcrossDays = new Set()
  for (let day = 1; day <= 20; day += 1) {
    const res = exploration.applyColdStartExplorationSlots(catalog, {
      seed: 'dev_a',
      dateKey: `2026-12-${String(day).padStart(2, '0')}`,
    })
    for (const id of res.explorationIds) seenAcrossDays.add(id)
  }
  assert.ok(seenAcrossDays.size >= 60, `expected broad multi-day coverage, got ${seenAcrossDays.size}`)

  // Across 20 devices on the same day, exploration picks also diverge broadly
  const seenAcrossDevices = new Set()
  for (let d = 1; d <= 20; d += 1) {
    const res = exploration.applyColdStartExplorationSlots(catalog, {
      seed: `dev_user_${d}`,
      dateKey: '2026-12-19',
    })
    for (const id of res.explorationIds) seenAcrossDevices.add(id)
  }
  assert.ok(seenAcrossDevices.size >= 60, `expected broad cross-device coverage, got ${seenAcrossDevices.size}`)
})

test('search query, installed-only filter, and short lists bypass exploration cleanly', () => {
  const catalog = makeCatalog(60)
  const searched = exploration.applyColdStartExplorationSlots(catalog, {
    seed: 'dev_a',
    dateKey: '2026-12-19',
    searchQuery: 'editorial',
  })
  assert.equal(searched.explorationIds.size, 0)
  assert.deepEqual(Array.from(searched.items, x => x.id), catalog.map(x => x.id))

  const installedOnly = exploration.applyColdStartExplorationSlots(catalog, {
    seed: 'dev_a',
    dateKey: '2026-12-19',
    statusFilter: 'installed',
  })
  assert.equal(installedOnly.explorationIds.size, 0)
  assert.deepEqual(Array.from(installedOnly.items, x => x.id), catalog.map(x => x.id))

  const shortList = makeCatalog(11)
  const shortRes = exploration.applyColdStartExplorationSlots(shortList, {
    seed: 'dev_a',
    dateKey: '2026-12-19',
  })
  assert.equal(shortRes.explorationIds.size, 0)
  assert.deepEqual(Array.from(shortRes.items, x => x.id), shortList.map(x => x.id))
})

test('trending collection is allowed when category === trending, and ordinary_footage_verified !== false is prioritized', () => {
  const catalog = Array.from({ length: 40 }, (_, idx) => ({
    id: `tpl_${idx}`,
    collection: 'trending',
    ordinary_footage_verified: idx >= 34, // only indices 34..39 (6 items) are verified
  }))
  const nonTrending = exploration.applyColdStartExplorationSlots(catalog, {
    seed: 'dev_x',
    dateKey: '2026-12-19',
    category: 'all',
  })
  assert.equal(nonTrending.explorationIds.size, 0)

  const inTrending = exploration.applyColdStartExplorationSlots(catalog, {
    seed: 'dev_x',
    dateKey: '2026-12-19',
    category: 'trending',
  })
  assert.equal(inTrending.explorationIds.size, 5) // slots < 40: [3, 11, 19, 27, 35]
  for (const id of inTrending.explorationIds) {
    const idx = Number(id.replace('tpl_', ''))
    assert.ok(idx >= 34, `verified item should be prioritized over unverified, got ${id}`)
  }
})

test('exploration_slot telemetry property passes safeStudioProperties and is wired in StylesLibraryPage with zero visual tags', () => {
  const sanitized = workflow.safeStudioProperties({
    template: 'editorial',
    candidate_rank: 4,
    exploration_slot: true,
    trigger: 'hover',
  })
  assert.equal(sanitized.exploration_slot, true)
  assert.equal(sanitized.candidate_rank, 4)

  const pageSrc = fs.readFileSync(path.join(__dirname, '../src/pages/StylesLibraryPage.tsx'), 'utf8')
  assert.match(pageSrc, /applyColdStartExplorationSlots/)
  assert.match(pageSrc, /trackTemplatePreviewPlayed/)
  assert.match(pageSrc, /trackTemplateOverride/)
  assert.match(pageSrc, /exploration_slot/)
  // Zero visual badge/tag noise for exploration slots
  assert.doesNotMatch(pageSrc, /EXPLORE|NEW PICK|探索位/)
})
