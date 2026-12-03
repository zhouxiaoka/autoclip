const { test } = require('node:test')
const assert = require('node:assert/strict')
const path = require('node:path')
const { loadTs } = require('./load-ts.cjs')

const mod = loadTs(path.join(__dirname, '../src/features/studio/editor/editorReducer.ts'))

const baseDraft = {
  id: 'd1',
  title: 'Original',
  hook: '',
  scenes: [{ id: 's1', label: 'A', start: 0, end: 10, evidence: '' }],
  language: 'source',
  aspect: 'portrait',
  layout: 'crop',
  subtitles: true,
  original_audio: true,
  revision: 2,
  updated_at: '2026-12-01T00:00:00Z',
  origin: 'ai',
}

test('editorReducer supports 30-step undo/redo and preserves latest server revision on undo', () => {
  let st = mod.editorReducer(mod.initialEditorState, {
    type: 'INIT',
    draft: baseDraft,
    serverSnapshot: JSON.stringify(baseDraft),
  })
  assert.equal(mod.isDraftDirty(st), false)

  st = mod.editorReducer(st, { type: 'PATCH', changes: { title: 'Edit 1' } })
  st = mod.editorReducer(st, { type: 'PATCH', changes: { title: 'Edit 2' } })
  assert.equal(st.past.length, 2)
  assert.equal(mod.isDraftDirty(st), true)

  // Simulate autosave bumping server revision to 3
  st = mod.editorReducer(st, {
    type: 'COMMIT_SAVED',
    submittedSnapshot: JSON.stringify(st.draft),
    serverDraft: { ...st.draft, revision: 3 },
  })
  assert.equal(st.saveStatus, 'saved')
  assert.equal(st.draft.revision, 3)

  // Undo restores Edit 1 while preserving revision 3!
  st = mod.editorReducer(st, { type: 'UNDO' })
  assert.equal(st.draft.title, 'Edit 1')
  assert.equal(st.draft.revision, 3)
  assert.equal(st.future.length, 1)

  st = mod.editorReducer(st, { type: 'REDO' })
  assert.equal(st.draft.title, 'Edit 2')
  assert.equal(st.draft.revision, 3)
})

const draftWithTitleLines = { ...baseDraft, packaging: { title_lines: ['First', 'Second'] } }

test('clearing both title lines settles after the server drops the empty line', () => {
  let st = mod.editorReducer(mod.initialEditorState, {
    type: 'INIT',
    draft: draftWithTitleLines,
    serverSnapshot: JSON.stringify(draftWithTitleLines),
  })
  st = mod.editorReducer(st, { type: 'PATCH', changes: { packaging: { title_lines: [''] } } })
  const submitted = st.draft
  st = mod.editorReducer(st, { type: 'MARK_SAVING' })
  st = mod.editorReducer(st, {
    type: 'COMMIT_SAVED',
    submittedSnapshot: JSON.stringify(submitted),
    serverDraft: { ...submitted, revision: 3, packaging: { title_lines: [] } },
  })

  assert.equal(st.draft.revision, 3)
  assert.equal(st.saveStatus, 'saved')
  assert.equal(mod.isDraftDirty(st), false)
  assert.deepEqual(st.draft.packaging.title_lines, [])
})

test('save replies preserve edits made while the request was in flight', () => {
  let st = mod.editorReducer(mod.initialEditorState, {
    type: 'INIT',
    draft: draftWithTitleLines,
    serverSnapshot: JSON.stringify(draftWithTitleLines),
  })
  st = mod.editorReducer(st, { type: 'PATCH', changes: { packaging: { title_lines: [''] } } })
  const submitted = st.draft
  st = mod.editorReducer(st, { type: 'MARK_SAVING' })
  st = mod.editorReducer(st, { type: 'PATCH', changes: { packaging: { title_lines: ['New title'] } } })
  const serverDraft = {
    ...submitted,
    revision: 3,
    updated_at: '2026-12-01T00:01:00Z',
    packaging: { title_lines: [] },
  }
  st = mod.editorReducer(st, {
    type: 'COMMIT_SAVED',
    submittedSnapshot: JSON.stringify(submitted),
    serverDraft,
  })

  assert.equal(st.draft.revision, 3)
  assert.equal(st.draft.updated_at, serverDraft.updated_at)
  assert.equal(st.savedSnapshot, JSON.stringify(serverDraft))
  assert.equal(st.saveStatus, 'dirty')
  assert.equal(mod.isDraftDirty(st), true)
  assert.deepEqual(st.draft.packaging.title_lines, ['New title'])

  st = mod.editorReducer(st, {
    type: 'COMMIT_SAVED',
    submittedSnapshot: JSON.stringify(st.draft),
    serverDraft: { ...st.draft, revision: 4 },
  })
  assert.equal(st.draft.revision, 4)
  assert.equal(st.saveStatus, 'saved')
  assert.equal(mod.isDraftDirty(st), false)
})

test('editorReducer coalesces continuous slider/drag patches into one undo entry', () => {
  let st = mod.editorReducer(mod.initialEditorState, {
    type: 'INIT',
    draft: baseDraft,
    serverSnapshot: JSON.stringify(baseDraft),
  })
  st = mod.editorReducer(st, { type: 'PATCH', changes: { crop_x: 0.51 }, coalesceKey: 'crop:s1' })
  st = mod.editorReducer(st, { type: 'PATCH', changes: { crop_x: 0.55 }, coalesceKey: 'crop:s1' })
  st = mod.editorReducer(st, { type: 'PATCH', changes: { crop_x: 0.62 }, coalesceKey: 'crop:s1' })
  assert.equal(st.past.length, 1)
  assert.equal(st.draft.crop_x, 0.62)

  st = mod.editorReducer(st, { type: 'UNDO' })
  assert.equal(st.draft.crop_x, undefined)
})

test('editorReducer caps history at MAX_HISTORY (30)', () => {
  let st = mod.editorReducer(mod.initialEditorState, {
    type: 'INIT',
    draft: baseDraft,
    serverSnapshot: JSON.stringify(baseDraft),
  })
  for (let i = 1; i <= 40; i += 1) {
    st = mod.editorReducer(st, { type: 'PATCH', changes: { title: `T${i}` } })
  }
  assert.equal(st.past.length, mod.MAX_HISTORY)
})
