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

test('COMMIT_SAVED with sentSnapshot settles to saved even when backend normalizes or reorders fields (no V253 autosave loop)', () => {
  let st = mod.editorReducer(mod.initialEditorState, {
    type: 'INIT',
    draft: baseDraft,
    serverSnapshot: JSON.stringify(baseDraft),
  })
  st = mod.editorReducer(st, { type: 'PATCH', changes: { title: 'Edited Title' } })
  const sentSnapshot = JSON.stringify(st.draft)

  // Backend returns normalized fields in a different key order with extra default properties
  const normalizedServerDraft = {
    updated_at: '2026-12-02T00:00:01Z',
    revision: 3,
    id: 'd1',
    title: 'Edited Title',
    hook: '',
    scenes: [{ id: 's1', label: 'A', start: 0, end: 10, evidence: '' }],
    language: 'source',
    aspect: 'portrait',
    layout: 'crop',
    subtitles: true,
    original_audio: true,
    origin: 'ai',
    html_template: 'classic',
  }

  st = mod.editorReducer(st, {
    type: 'COMMIT_SAVED',
    serverDraft: normalizedServerDraft,
    preserveLocalIfChanged: true,
    sentSnapshot,
  })
  assert.equal(st.saveStatus, 'saved')
  assert.equal(mod.isDraftDirty(st), false)
  assert.equal(st.draft.revision, 3)

  // If user DOES edit locally while save is in flight, preserve their newer local edit
  st = mod.editorReducer(st, { type: 'PATCH', changes: { title: 'In-flight 1' } })
  const sent2 = JSON.stringify(st.draft)
  st = mod.editorReducer(st, { type: 'PATCH', changes: { title: 'In-flight 2' } })
  st = mod.editorReducer(st, {
    type: 'COMMIT_SAVED',
    serverDraft: { ...normalizedServerDraft, title: 'In-flight 1', revision: 4 },
    preserveLocalIfChanged: true,
    sentSnapshot: sent2,
  })
  assert.equal(st.saveStatus, 'dirty')
  assert.equal(st.draft.title, 'In-flight 2')
  assert.equal(st.draft.revision, 4)
})

test('COMMIT_SAVED settles to saved when in-flight local edits converge back to serverDraft (PR #814 boundary)', () => {
  const withPkg = {
    ...baseDraft,
    packaging: {
      version: 1,
      template: 'interview_zh',
      audience_language: 'zh',
      source_language: 'zh',
      title_lines: ['Line 1', 'Line 2'],
      title_accent_line: 0,
      cues: [],
      speakers: [],
      tags: [],
      tags_enabled: false,
      highlights: [],
      burned_captions: false,
      fallback: false,
    },
  }
  let st = mod.editorReducer(mod.initialEditorState, {
    type: 'INIT',
    draft: withPkg,
    serverSnapshot: JSON.stringify(withPkg),
  })

  // User clears both title lines -> autosave starts with sentSnapshot having ['', '']
  st = mod.editorReducer(st, {
    type: 'PATCH',
    changes: { packaging: { ...withPkg.packaging, title_lines: ['', ''] } },
  })
  const sentSnapshot = JSON.stringify(st.draft)

  // While save is in flight, local state edits to match what server normalized ([])
  const serverDraft = {
    ...st.draft,
    revision: 3,
    updated_at: '2026-12-04T09:00:00Z',
    packaging: { ...withPkg.packaging, title_lines: [] },
  }
  st = mod.editorReducer(st, {
    type: 'PATCH',
    changes: { packaging: { ...withPkg.packaging, title_lines: [] } },
  })
  assert.notEqual(JSON.stringify(st.draft), sentSnapshot)

  // Merged local draft now matches serverDraft exactly -> must settle to 'saved', not re-dirty
  st = mod.editorReducer(st, {
    type: 'COMMIT_SAVED',
    serverDraft,
    preserveLocalIfChanged: true,
    sentSnapshot,
  })
  assert.equal(st.saveStatus, 'saved')
  assert.equal(mod.isDraftDirty(st), false)
  assert.equal(st.draft.revision, 3)
})
