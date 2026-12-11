const { test } = require('node:test')
const assert = require('node:assert/strict')
const { loadTs } = require('./load-ts.cjs')

const eta = loadTs('etaModel.ts', {}, require('node:path').join(__dirname, '../src/features/studio'))

function memory() {
  const map = new Map()
  return {
    getItem: key => (map.has(key) ? map.get(key) : null),
    setItem: (key, value) => { map.set(key, value) },
  }
}

test('median of last 5 same-provider successes beats builtin', () => {
  const storage = memory()
  for (const elapsed of [60, 120, 180, 240, 300]) {
    eta.recordSuccess({ provider: 'ollama', source_min: 10, elapsed_sec: elapsed }, storage)
  }
  // rates: 6,12,18,24,30 → median 18 sec/source_min
  assert.equal(eta.medianSecPerSourceMin('ollama', eta.readHistory(storage)), 18)
  const view = eta.estimate('ollama', 10, 1, 0, { storage, runKey: 'run-a' })
  assert.equal(view.initialMin, Math.max(1, Math.round((18 * 10) / 60)))
  assert.equal(view.overrun, false)
  assert.ok(view.etaMin >= 1)
})

test('builtin sec_per_source_min is used without history', () => {
  const storage = memory()
  const builtin = eta.builtinSecPerSourceMin('gemini')
  assert.ok(builtin > 0)
  const view = eta.estimate('gemini', 60, 1, 0, { storage, runKey: 'g1', builtin })
  assert.ok(view.initialMin >= 1)
  assert.equal(view.overrun, false)
})

test('overrun when elapsed exceeds 2× initial ETA', () => {
  const storage = memory()
  const view = eta.estimate('deepseek', 10, 1, 0, { storage, runKey: 'o1', builtin: 6 })
  // initial = max(1, round(60/60)) = 1 min = 60 sec; elapsed 121 → ratio > 2
  const later = eta.estimate('deepseek', 10, 1, 121, { storage, runKey: 'o1', builtin: 6 })
  assert.equal(later.overrun, true)
  assert.equal(later.etaMin, null)
  assert.equal(view.initialMin, later.initialMin)
})

test('history keeps at most 20 samples', () => {
  const storage = memory()
  for (let i = 0; i < 25; i++) {
    eta.recordSuccess({ provider: 'api88', source_min: 5, elapsed_sec: 50 + i }, storage)
  }
  assert.equal(eta.readHistory(storage).length, 20)
})

test('poisoned multi-day stale samples (10498-min bug) are rejected and auto-healed from storage', () => {
  const storage = memory()
  // Simulate poisoned localStorage written by reopening a 7-day-old completed project
  storage.setItem(eta.ETA_HISTORY_KEY, JSON.stringify([
    { provider: 'dashscope', source_min: 1, elapsed_sec: 604800 },
    { provider: 'dashscope', source_min: 10, elapsed_sec: 120 },
  ]))
  storage.setItem(eta.ETA_INITIAL_KEY, JSON.stringify({ 'stale-run': 10498 }))

  // Poisoned sample is filtered out; only plausible sample survives
  const history = eta.readHistory(storage)
  assert.equal(history.length, 1)
  assert.equal(history[0].elapsed_sec, 120)

  // recordSuccess also refuses new multi-day poisoned samples
  eta.recordSuccess({ provider: 'dashscope', source_min: 1, elapsed_sec: 629880 }, storage)
  assert.equal(eta.readHistory(storage).length, 1)

  // Poisoned locked initial ETA (10498 min) is ignored and replaced with a bounded estimate
  assert.equal(eta.readInitialEta('stale-run', storage), null)
  const view = eta.estimate('dashscope', 10, 1, 0, { storage, runKey: 'stale-run' })
  assert.ok(view.etaMin >= 1 && view.etaMin <= eta.MAX_INITIAL_ETA_MIN)
  assert.equal(view.initialMin, 2)
})

test('StudioResults only records ETA completion after observing an active run', () => {
  const fs = require('node:fs')
  const path = require('node:path')
  const src = fs.readFileSync(path.join(__dirname, '../src/features/studio/StudioResults.tsx'), 'utf8')
  assert.match(src, /observedActiveRun/)
  assert.match(src, /if \(!observedActiveRun\.current\) return/)
})
