import type { Draft } from '../types'

export interface DraftSaveLoopArgs {
  getLatestDraft: () => Draft | null
  getSavedSnapshot: () => string
  validateDraft: (draft: Draft) => string | null
  persist: (draft: Draft) => Promise<Draft>
  onSaving: () => void
  onCommitted: (serverDraft: Draft, sentSnapshot: string) => void
  onError: (err: unknown) => void
  /** Synchronously advance local refs on save commit so an immediate follow-up pass never sends a stale revision. */
  syncCommittedRefs: (serverDraft: Draft, sentSnapshot: string) => void
  inFlightRef: { current: Promise<Draft> | null }
  maxPasses?: number
}

/**
 * Serialize draft saves and drain any local edits made while an earlier autosave was in flight.
 *
 * Prevents #824 races where Export MP4 awaited a stale in-flight autosave promise (exporting the
 * pre-trim clip) or triggered a 409 revision conflict before React flushed `COMMIT_SAVED`.
 */
export async function flushDraftSave({
  getLatestDraft,
  getSavedSnapshot,
  validateDraft,
  persist,
  onSaving,
  onCommitted,
  onError,
  syncCommittedRefs,
  inFlightRef,
  maxPasses = 4,
}: DraftSaveLoopArgs): Promise<Draft> {
  let lastSaved: Draft | null = null

  for (let pass = 0; pass < maxPasses; pass += 1) {
    while (inFlightRef.current) {
      const pending = inFlightRef.current
      try {
        lastSaved = await pending
      } catch {
        // Prior in-flight save failed; fall through to attempt a clean save of the current draft.
      }
      if (inFlightRef.current === pending) break
    }

    const current = getLatestDraft()
    if (!current) throw new Error('草稿不存在')
    const invalid = validateDraft(current)
    if (invalid) throw new Error(invalid)

    const currentSnap = JSON.stringify(current)
    if (currentSnap === getSavedSnapshot()) {
      return lastSaved && JSON.stringify(lastSaved) === currentSnap ? lastSaved : current
    }

    const run = (async () => {
      onSaving()
      const result = await persist(current)
      syncCommittedRefs(result, currentSnap)
      onCommitted(result, currentSnap)
      return result
    })()

    inFlightRef.current = run
    try {
      lastSaved = await run
    } catch (err) {
      onError(err)
      throw err
    } finally {
      if (inFlightRef.current === run) {
        inFlightRef.current = null
      }
    }

    const after = getLatestDraft()
    if (!after || JSON.stringify(after) === getSavedSnapshot()) {
      return lastSaved
    }
  }

  return lastSaved ?? (getLatestDraft() as Draft)
}
