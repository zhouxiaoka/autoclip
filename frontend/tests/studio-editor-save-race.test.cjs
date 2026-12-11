const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { loadTs } = require('./load-ts.cjs')

const makeDraft = (overrides = {}) => ({
  id: 'd1',
  title: 'Standup clip',
  hook: '',
  scenes: [{ id: 's1', label: 'Bit 1', start: 100, end: 159, evidence: '' }],
  language: 'source',
  aspect: 'portrait',
  layout: 'crop',
  subtitles: true,
  original_audio: true,
  revision: 2,
  updated_at: '2026-12-04T00:00:00Z',
  origin: 'ai',
  ...overrides,
})

test('#824: flushDraftSave waits for in-flight autosave and persists newer trimmed edits without stale export or 409 conflict', async () => {
  const { flushDraftSave } = loadTs(path.join(__dirname, '../src/features/studio/editor/saveQueue.ts'))

  let serverRevision = 2
  let latestDraft = makeDraft({ scenes: [{ id: 's1', label: 'Bit 1', start: 100, end: 159, evidence: '' }] })
  let savedSnapshot = JSON.stringify(makeDraft({ title: 'Initial' }))
  const inFlightRef = { current: null }
  const persistCalls = []
  let releaseFirstSave

  const persist = async draft => {
    // Backend strictly enforces optimistic concurrency (store.save_draft)
    if (draft.revision !== serverRevision) {
      const err = new Error('409 Conflict: stale revision')
      err.status = 409
      throw err
    }
    persistCalls.push({ revision: draft.revision, end: draft.scenes[0].end })
    if (persistCalls.length === 1) {
      await new Promise(resolve => { releaseFirstSave = resolve })
    }
    serverRevision += 1
    return {
      ...draft,
      revision: serverRevision,
      updated_at: `2026-12-04T00:00:0${serverRevision}Z`,
    }
  }

  const syncCommittedRefs = (serverDraft, sentSnapshot) => {
    const serverSnap = JSON.stringify(serverDraft)
    savedSnapshot = serverSnap
    if (latestDraft && JSON.stringify(latestDraft) !== sentSnapshot) {
      latestDraft = {
        ...latestDraft,
        revision: serverDraft.revision,
        updated_at: serverDraft.updated_at,
      }
    } else {
      latestDraft = serverDraft
    }
  }

  const opts = () => ({
    getLatestDraft: () => latestDraft,
    getSavedSnapshot: () => savedSnapshot,
    validateDraft: () => null,
    persist,
    onSaving: () => {},
    onCommitted: () => {},
    onError: () => {},
    syncCommittedRefs,
    inFlightRef,
  })

  // 1. Autosave starts saving rev=2 (end=159)
  const autosavePromise = flushDraftSave(opts())
  await new Promise(r => setImmediate(r))
  assert.equal(persistCalls.length, 1)

  // 2. While autosave is in flight, user fine-tunes end time to 164s and clicks Export MP4
  latestDraft = {
    ...latestDraft,
    scenes: [{ ...latestDraft.scenes[0], end: 164 }],
  }
  const exportSavePromise = flushDraftSave(opts())

  // 3. First autosave completes -> exportSavePromise must NOT return stale end=159;
  //    it must save end=164 with fresh revision=3 and return revision=4, end=164!
  releaseFirstSave()
  const [autoResult, exportResult] = await Promise.all([autosavePromise, exportSavePromise])

  assert.equal(autoResult.revision, 4)
  assert.equal(exportResult.revision, 4)
  assert.equal(exportResult.scenes[0].end, 164)
  assert.deepEqual(persistCalls, [
    { revision: 2, end: 159 },
    { revision: 3, end: 164 },
  ])
})

test('#824: StudioEditor wires flushDraftSave and rebases crop_track on sentence boundary trims', () => {
  const persistenceSrc = fs.readFileSync(path.join(__dirname, '../src/features/studio/editor/useDraftPersistence.ts'), 'utf8')
  const subtitlesSrc = fs.readFileSync(path.join(__dirname, '../src/features/studio/editor/useEditorSubtitles.ts'), 'utf8')
  assert.match(persistenceSrc, /flushDraftSave/)
  assert.match(subtitlesSrc, /trimSceneEdge/)
  // extendStartToCue / extendEndToCue / trimFirstCue / trimLastCue should all use trimSceneEdge so crop_track stays aligned
  const trimMatches = subtitlesSrc.match(/trimSceneEdge\(/g) || []
  assert.ok(trimMatches.length >= 4, `Expected >=4 trimSceneEdge calls in useEditorSubtitles, got ${trimMatches.length}`)
})
