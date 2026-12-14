const { test } = require('node:test')
const assert = require('node:assert/strict')
const path = require('node:path')
const { loadTs } = require('./load-ts.cjs')
const { quoteRows, arrangeQuotes, planRemix } = loadTs(path.join(__dirname, '../src/features/studio/editor/quoteRemix.ts'))
const scene = { id: 'parent', label: 'original', start: 10, end: 40, crop_x: .4, evidence: '' }
const cue = (start, end, text, source_page_id) => ({ start, end, text, source_page_id })
const rows = () => quoteRows([scene], [cue(10, 17, 'A'), cue(20, 25, 'B'), cue(30, 34, 'C')])
const names = result => Array.from(result.scenes, s => s.evidence).join('')

test('one source row stays together across preview pages, including edits and a repeated lead-in', () => {
  const main = { ...scene, crop_track: [{ start: 0, crop_x: .1 }, { start: 2, crop_x: .7 }, { start: 5, crop_x: .9 }] }
  const cues = [
    cue(15, 17, 'corrected.', 'abc:0:1'), cue(13.456, 15, 'Flight', 'abc:0:0'),
    cue(17, 19, 'Next', 'abc:1:0'), cue(8, 10.9, 'cut into'), cue(39, 42, 'cut off'),
    cue(21, 21.05, 'too short'), cue(22, 24, '  '), cue(25, NaN, 'invalid'),
  ]
  const { scenes } = planRemix(quoteRows([{ ...scene, id: 'hook', role: 'hook' }, main], cues), 0)
  assert.equal(scenes.length, 2)
  assert.equal(scenes[0].evidence, 'Flight corrected.')
  assert.equal(scenes[0].start, 13.456)
  assert.equal(scenes[0].end, 17)
  assert.equal(scenes[0].crop_track[0].crop_x, .7)
  assert.equal(scenes[0].crop_track[1].start, 1.54)
  assert.equal(main.crop_track[0].crop_x, .1)
  assert.notEqual(scenes[0].id, scenes[1].id)
  assert.equal(scenes[0].role, 'main')
})

test('overlapping speech is indivisible, no duplicate footage across overlapping scenes', () => {
  const result = planRemix(quoteRows([scene, { ...scene, id: 'again' }], [
    cue(11, 16, 'A'), cue(14, 17, 'B'), cue(17, 19, 'C'),
  ]), 0)
  assert.equal(result.scenes.length, 2)
  assert.equal(result.scenes[0].end, 17)
  assert.equal(result.scenes[1].start, 17)
})

test('a new opener moves once, locks keep priority without changing playback order, reset data stays intact', () => {
  const original = rows()
  const moved = arrangeQuotes(original, 2, 'open')
  const locked = arrangeQuotes(moved, 2, 'lock')
  assert.equal(names(planRemix(locked, 15)), 'CB')
  assert.equal(planRemix(locked, 15).skipped, 1)
  assert.equal(names(planRemix(locked, 30)), 'CAB')
  assert.equal(names(planRemix(original, 0)), 'ABC')
  assert.equal(names(planRemix(arrangeQuotes(moved, 0, 'later'), 0)), 'ACB')
  assert.equal(names(planRemix(arrangeQuotes(moved, 2, 'earlier'), 0)), 'CBA')
  assert.equal(names(planRemix(arrangeQuotes(moved, 0, 'include'), 0)), 'CAB')
  const excluded = arrangeQuotes(arrangeQuotes(moved, 0, 'lock'), 0, 'include')
  assert.equal(names(planRemix(excluded, 0)), 'AB')
})

test('over budget is explicit, locks are never silently dropped and the last frame has headroom', () => {
  const locked = rows().map(r => ({ ...r, locked: true }))
  assert.ok(Math.abs(planRemix(locked, 15).over - 1 - 1 / 24) < 1e-6)
  assert.equal(names(planRemix(locked, 15)), 'ABC')
  assert.ok(planRemix(locked, 16).over > 0)
  assert.equal(planRemix(locked, 16.05).over, 0)
  assert.equal(planRemix(rows(), 2).scenes.length, 0)
  assert.equal(planRemix(rows().map(r => ({ ...r, included: false })), 30).skipped, 0)
})

test('reopening a remix keeps its edit order and stable source numbers', () => {
  const cuts = [{ ...scene, start: 30, end: 34 }, { ...scene, start: 10, end: 17 }, { ...scene, start: 20, end: 25 }]
  const reopened = quoteRows(cuts, [cue(10, 17, 'A'), cue(20, 25, 'B'), cue(30, 34, 'C')])
  assert.equal(names(planRemix(reopened, 0)), 'CAB')
  assert.equal(reopened.map(row => row.number).join(), '3,1,2')
})

test('edge trims after reordering cannot discard captions belonging to other scenes', () => {
  const { useEditorSubtitles } = loadTs(path.join(__dirname, '../src/features/studio/editor/useEditorSubtitles.ts'), {
    react: { useState: value => [value], useEffect() {}, useCallback: fn => fn, useMemo: fn => fn() },
    '../api': {},
  })
  const scenes = [{ ...scene, start: 30, end: 36 }, { ...scene, start: 10, end: 14 }]
  const cues = [cue(10, 11, 'A'), cue(11, 14, 'B'), cue(30, 32, 'C'), cue(32, 36, 'D')]
  const draft = { aspect: 'original', scenes, packaging: { cues } }
  let patched
  const hooks = useEditorSubtitles({
    draft, projectId: 'remix', sourceSize: { width: 960, height: 540 },
    patch: value => { patched = value }, seekSourceTime() {},
  })
  hooks.trimFirstCue()
  assert.equal(patched.scenes[0].start, 32)
  assert.equal(patched.packaging.cues.map(c => c.text).join(), 'A,B,D')
  hooks.trimLastCue()
  assert.equal(patched.scenes[1].end, 11)
  assert.equal(patched.packaging.cues.map(c => c.text).join(), 'A,C,D')
})

const { addProjectQuotes, suggestedRows, quoteRequest, remixDraft } = loadTs(path.join(__dirname, '../src/features/studio/editor/quoteRemix.ts'))
const draft = { id: 'd', language: 'source', scenes: [scene], title: 'Base' }
test('allow for per-cut rounding and the final frame, including locked quotes', () => {
  const rows = quoteRows([scene], [cue(10, 13.708, 'A'), cue(14, 18.5, 'B'), cue(19, 22.458, 'C'), cue(23, 29.791, 'D')])
  const keep = rows.map((r, i) => ({ ...r, locked: i === 0 || i === 3 }))
  assert.equal(names(planRemix(keep, 15)), 'ACD')
  assert.equal(names(planRemix(keep, 0)), 'ABCD')
  assert.equal(planRemix(keep, 15).skipped, 1)
  assert.ok(Math.abs(planRemix(arrangeQuotes(keep, 1, 'lock'), 15).over - .075) < 1e-6)
  assert.equal(quoteRequest(keep, 15, ' Space ').quotes[0].duration, 112 / 30)
})

test('add a sibling without repeating overlapping dialogue or changing either draft', () => {
  const cues = [cue(10, 12, 'A'), cue(12, 15, 'B'), cue(15, 19, 'C')]
  const current = quoteRows([{ ...scene, end: 15 }], cues)
  const other = { ...draft, id: 'other', title: 'Guest', scenes: [{ ...scene, start: 12 }] }
  const joined = addProjectQuotes(current, draft, other, cues).rows
  assert.equal(names(planRemix(joined, 0)), 'ABC')
  assert.equal(joined[2].fromDraft, 'Guest')
  assert.equal(joined[2].number, 3)
  assert.equal(addProjectQuotes(joined, draft, other, cues).rows.length, 3)
  assert.equal(current.length, 2)
  assert.equal(other.scenes[0].start, 12)
})

test('compatible packaged captions follow borrowed scenes only and preserve local edits', () => {
  const pack = { audience_language: 'en', style: 'pop', cues: [cue(10, 12, 'edited A')] }
  const current = quoteRows([scene], pack.cues)
  const base = { ...draft, packaging: pack }
  const other = { ...draft, id: 'sibling', packaging: { ...pack, style: 'boxed', cues: [cue(10, 12, 'A'), cue(12, 16, 'B'), cue(16, 20, 'C')] } }
  assert.equal(addProjectQuotes(current, base, { ...other, language: 'fr' }, []).rows.length, 1)
  const joined = addProjectQuotes(current, base, other, []).rows
  const copy = remixDraft(base, [joined[2], joined[0]], 30)
  assert.equal(copy.scenes.map(s => s.evidence).join(), 'C,edited A')
  assert.equal(copy.packaging.cues.map(c => c.text).join(), 'edited A,C')
  assert.equal(copy.packaging.style, 'pop')
  assert.equal(copy.remix_limit_seconds, 30)
  assert.equal(pack.cues.length, 1)
  assert.equal(remixDraft(copy, current, 0).remix_limit_seconds, null)
})

test('model sees checked quotes only and cannot replace cuts, remove locks or resurrect excluded rows', () => {
  const current = arrangeQuotes(arrangeQuotes(rows(), 2, 'open'), 1, 'include')
  const request = quoteRequest(current, 15, '  Aviation ')
  assert.equal(request.topic, 'Aviation')
  assert.equal(request.quotes.map(r => r.number).join(), '3,2')
  assert.equal(request.quotes[0].locked, true)
  assert.equal(request.quotes[0].text, 'C')
  for (const ids of [[], [2], [3,1], [3,12], [3,2,2], ['3'], [3,null]]) assert.equal(suggestedRows(current, ids, 15), null)
  assert.equal(suggestedRows(rows(), [1,2,3], 15), null)
  const suggested = suggestedRows(current, [2,3], 15)
  assert.equal(names(planRemix(suggested, 15)), 'CB')
  assert.equal(suggested[0].scene, current[0].scene)
  assert.equal(suggested.length, 3)
  assert.equal(suggested[2].included, false)
  assert.equal(names(planRemix(suggestedRows(rows(), [2,1], 15), 15)), 'BA')
  assert.equal(names(planRemix(rows(), 0)), 'ABC')
})

test('changing cut points clears a saved limit, undo restores it and crop edits keep it', () => {
  const { editorReducer, initialEditorState } = loadTs(path.join(__dirname, '../src/features/studio/editor/editorReducer.ts'))
  const limited = { ...draft, remix_limit_seconds: 15 }
  const s = { ...initialEditorState, draft: limited }
  const edited = editorReducer(s, { type: 'PATCH', changes: { scenes: [{ ...scene, end: 42 }] } })
  assert.equal(edited.draft.remix_limit_seconds, null)
  assert.equal(editorReducer(edited, { type: 'UNDO' }).draft.remix_limit_seconds, 15)
  assert.equal(editorReducer(s, { type: 'PATCH', changes: { scenes: [{ ...scene, crop_x: .6 }] } }).draft.remix_limit_seconds, 15)
})

test('a saved remix retains source numbers across a second edit without reusing an ID', () => {
  const fromDraft = rows()
  const copy = remixDraft(draft, [fromDraft[2], fromDraft[0]], 15)
  const cues = [cue(10, 17, 'A'), cue(20, 25, 'B'), cue(30, 34, 'C')]
  const reopened = quoteRows(copy.scenes, cues)
  assert.equal(reopened.map(r => r.number).join(), '3,1')
  const more = addProjectQuotes(reopened, copy, { ...draft, id: 'donor' }, cues).rows
  assert.equal(new Set(more.map(r => r.number)).size, 3)
  assert.equal(new Set(more.map(r => r.scene.id)).size, 3)
  assert.equal(names(planRemix(more, 0)), 'CAB')
})

test('source-only neighbors fill gaps in a packaged source draft without overriding captions or importing partial pages', () => {
  const pages = [cue(10, 12, 'A'), cue(12, 14, 'B', 'bb:0:0'), cue(14, 16, 'part two', 'bb:0:1')]
  const pack = { audience_language: 'en', cues: [cue(10, 12, 'edited A')] }
  const base = { ...draft, packaging: pack }
  const current = quoteRows([scene], pack.cues)
  const other = { ...draft, id: 'other', scenes: [{ ...scene, start: 12 }] }
  const joined = addProjectQuotes(current, base, other, pack.cues, pages).rows
  assert.equal(names(planRemix(joined, 0)), 'edited AB part two')
  assert.equal(remixDraft(base, joined, 15).packaging.cues.map(c => c.text).join(), 'edited A,B,part two')
  const partial = { ...other, scenes: [{ ...scene, start: 14 }] }
  assert.equal(addProjectQuotes(current, base, partial, pack.cues, pages).rows.length, 1)
  assert.equal(addProjectQuotes(current, { ...base, language: 'en' }, { ...other, language: 'en' }, pack.cues, pages).rows.length, 1)
})

test('borrowing bilingual pages skips the whole incompatible quote and preserves valid secondary text', () => {
  const pack = { audience_language: 'en', cues: [cue(10, 12, 'edited')] }
  const base = { ...draft, packaging: pack }
  const current = quoteRows([scene], pack.cues)
  const donor = { ...draft, id: 'other', scenes: [{ ...scene, start: 12 }] }
  const boundary = '𠮷'.repeat(900)
  const pages = [
    cue(12, 13, 'one', 'a:0:0'),
    { ...cue(13, 14, 'two', 'a:0:1'), source_text: '字'.repeat(901) },
    { ...cue(14, 16, 'valid'), source_text: boundary },
    { ...cue(16, 18, 'single'), source_text: null },
  ]
  const { rows: joined, skippedLongCaptions } = addProjectQuotes(current, base, donor, pack.cues, pages)
  const copy = remixDraft(base, joined, 0)
  assert.equal(skippedLongCaptions, true)
  assert.equal(copy.scenes.map(s => s.evidence).join(), 'edited,valid,single')
  assert.equal(copy.packaging.cues.map(c => c.text).join(), 'edited,valid,single')
  assert.equal(copy.packaging.cues[1].source_text, boundary)
  assert.equal(copy.packaging.cues[2].source_text, null)
  assert.equal(pages[1].source_text.length, 901)
  assert.equal(pack.cues.length, 1)
})

test('an incompatible donor reports skipped captions even when none can be added', () => {
  const pack = { audience_language: 'en', cues: [cue(10, 12, 'edited')] }
  const base = { ...draft, packaging: pack }
  const donor = { ...draft, id: 'other', scenes: [{ ...scene, start: 12 }] }
  const current = quoteRows([scene], pack.cues)
  for (const invalid of [{ text: 'x'.repeat(601) }, { original: 'y'.repeat(901) }, { source_text: '𠮷'.repeat(901) }]) {
    const { rows, skippedLongCaptions } = addProjectQuotes(current, base, donor, pack.cues, [
      { ...cue(12, 13, 'short'), ...invalid },
    ])
    assert.equal(rows.length, 1)
    assert.equal(skippedLongCaptions, true)
  }
  const text = 'a' + '𠮷'.repeat(599)
  const valid = addProjectQuotes(current, base, donor, pack.cues, [cue(12, 13, text)])
  assert.equal(valid.skippedLongCaptions, false)
  assert.equal(valid.rows[1].scene.label, 'a' + '𠮷'.repeat(119))
  assert.equal(valid.rows[1].scene.evidence, text)
  assert.equal(remixDraft(base, valid.rows, 0).packaging.cues[1].text, text)
})

test('export mode checks the source preview only for an open remix without switching players', () => {
  const { useEditorPlayback } = loadTs(path.join(__dirname, '../src/features/studio/editor/useEditorPlayback.ts'), {
    react: { useState: value => [value], useEffect() {}, useCallback: fn => fn, useRef: current => ({ current }) },
    '../../../ui/toast': {}, '../../../i18n': {}, '../api': {},
    './useSourcePreview': { useSourcePreview: (_id, _video, _seek, enabled) => ({
      preview: enabled ? { status: 'completed', version: 'cached' } : { status: 'idle' },
    }) },
  })
  const options = { draft, previewJob: { job_id: 'done' }, loaded: true }
  assert.equal(useEditorPlayback(options).sourcePreview.status, 'idle')
  const open = useEditorPlayback({ ...options, remixOpen: true })
  assert.equal(open.showingExport, true)
  assert.equal(open.sourcePreview.version, 'cached')
  assert.equal(useEditorPlayback({ ...options, remixOpen: true, publishJobId: 'done' }).sourcePreview.status, 'idle')
})

test('saving a remix only persists picked rows and drops unchecked or over-budget rows', () => {
  const cues = [cue(0, 8, 'first'), cue(8, 16, 'second'), cue(16, 24, 'third')]
  const initial = quoteRows([{ id: 's1', label: 'a', start: 0, end: 24, evidence: '' }], cues)
  // Uncheck the first quote; under a 15s limit only the second quote fits and third is skipped.
  const toggled = arrangeQuotes(initial, 0, 'include')
  const { picked, skipped } = planRemix(toggled, 15)
  assert.equal(skipped, 1)
  const saved = remixDraft(draft, picked, 15)
  assert.equal(saved.scenes.map(s => s.evidence).join(), 'second')
  const panelSource = require('node:fs').readFileSync(
    path.join(__dirname, '../src/features/studio/editor/QuoteRemixPanel.tsx'),
    'utf8',
  )
  assert.match(panelSource, /remixDraft\(\s*draft\s*,\s*picked\s*,\s*limit\s*\)/)
})
