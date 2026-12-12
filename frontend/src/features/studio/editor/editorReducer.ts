import type { Draft } from '../types'

export const MAX_HISTORY = 30

export type SaveStatus = 'saved' | 'dirty' | 'saving' | 'error'

export interface EditorState {
  draft: Draft | null
  savedSnapshot: string
  past: Draft[]
  future: Draft[]
  lastCoalesceKey: string | null
  selectedScene: number
  saveStatus: SaveStatus
  saveError: string
}

export type EditorAction =
  | { type: 'INIT'; draft: Draft; serverSnapshot: string }
  | { type: 'PATCH'; changes: Partial<Draft>; coalesceKey?: string }
  | { type: 'REPLACE_DRAFT'; draft: Draft; selectedScene?: number }
  | { type: 'UNDO' }
  | { type: 'REDO' }
  | { type: 'SELECT_SCENE'; index: number }
  | { type: 'MARK_SAVING' }
  | { type: 'COMMIT_SAVED'; serverDraft: Draft; preserveLocalIfChanged?: boolean; sentSnapshot?: string }
  | { type: 'MARK_SAVE_ERROR'; error: string }

export const initialEditorState: EditorState = {
  draft: null,
  savedSnapshot: '',
  past: [],
  future: [],
  lastCoalesceKey: null,
  selectedScene: 0,
  saveStatus: 'saved',
  saveError: '',
}

function clampSceneIndex(draft: Draft | null, idx: number): number {
  if (!draft || !draft.scenes.length) return 0
  return Math.max(0, Math.min(idx, draft.scenes.length - 1))
}

function computeStatus(draft: Draft | null, savedSnapshot: string): SaveStatus {
  if (!draft) return 'saved'
  return JSON.stringify(draft) === savedSnapshot ? 'saved' : 'dirty'
}

// A limit belongs to the original montage. Subsequent timeline edits are free-form.
function changedCuts(previous: Draft, next: Draft): boolean {
  if (!previous.remix_limit_seconds || !next.remix_limit_seconds || previous.scenes === next.scenes) return false
  return previous.scenes.length !== next.scenes.length || previous.scenes.some((s, i) =>
    s.start !== next.scenes[i].start || s.end !== next.scenes[i].end)
}

export function editorReducer(state: EditorState, action: EditorAction): EditorState {
  switch (action.type) {
    case 'INIT': {
      const nextStatus = computeStatus(action.draft, action.serverSnapshot)
      return {
        draft: action.draft,
        savedSnapshot: action.serverSnapshot,
        past: [],
        future: [],
        lastCoalesceKey: null,
        selectedScene: 0,
        saveStatus: nextStatus,
        saveError: '',
      }
    }

    case 'PATCH': {
      if (!state.draft) return state
      const nextDraft: Draft = { ...state.draft, ...action.changes }
      if (changedCuts(state.draft, nextDraft)) nextDraft.remix_limit_seconds = null
      const sameCoalesce = Boolean(action.coalesceKey && action.coalesceKey === state.lastCoalesceKey)
      const past = sameCoalesce
        ? state.past
        : [...state.past.slice(-(MAX_HISTORY - 1)), state.draft]
      return {
        ...state,
        draft: nextDraft,
        past,
        future: [],
        lastCoalesceKey: action.coalesceKey ?? null,
        selectedScene: clampSceneIndex(nextDraft, state.selectedScene),
        saveStatus: computeStatus(nextDraft, state.savedSnapshot),
        saveError: '',
      }
    }

    case 'REPLACE_DRAFT': {
      if (!state.draft) {
        return {
          ...state,
          draft: action.draft,
          selectedScene: clampSceneIndex(action.draft, action.selectedScene ?? 0),
          saveStatus: computeStatus(action.draft, state.savedSnapshot),
          saveError: '',
        }
      }
      const replacement = changedCuts(state.draft, action.draft) ? { ...action.draft, remix_limit_seconds: null } : action.draft
      const past = [...state.past.slice(-(MAX_HISTORY - 1)), state.draft]
      return {
        ...state,
        draft: replacement,
        past,
        future: [],
        lastCoalesceKey: null,
        selectedScene: clampSceneIndex(replacement, action.selectedScene ?? state.selectedScene),
        saveStatus: computeStatus(replacement, state.savedSnapshot),
        saveError: '',
      }
    }

    case 'UNDO': {
      if (!state.draft || !state.past.length) return state
      const prev = state.past[state.past.length - 1]
      // Keep the latest server revision so undoing after an autosave never sends a stale revision.
      const restored: Draft = { ...prev, revision: state.draft.revision }
      const past = state.past.slice(0, -1)
      const future = [state.draft, ...state.future].slice(0, MAX_HISTORY)
      return {
        ...state,
        draft: restored,
        past,
        future,
        lastCoalesceKey: null,
        selectedScene: clampSceneIndex(restored, state.selectedScene),
        saveStatus: computeStatus(restored, state.savedSnapshot),
        saveError: '',
      }
    }

    case 'REDO': {
      if (!state.draft || !state.future.length) return state
      const next = state.future[0]
      const restored: Draft = { ...next, revision: state.draft.revision }
      const past = [...state.past.slice(-(MAX_HISTORY - 1)), state.draft]
      const future = state.future.slice(1)
      return {
        ...state,
        draft: restored,
        past,
        future,
        lastCoalesceKey: null,
        selectedScene: clampSceneIndex(restored, state.selectedScene),
        saveStatus: computeStatus(restored, state.savedSnapshot),
        saveError: '',
      }
    }

    case 'SELECT_SCENE':
      return {
        ...state,
        selectedScene: clampSceneIndex(state.draft, action.index),
      }

    case 'MARK_SAVING':
      return {
        ...state,
        saveStatus: 'saving',
        saveError: '',
      }

    case 'COMMIT_SAVED': {
      const snapshot = JSON.stringify(action.serverDraft)
      const localChangedDuringSave = Boolean(
        action.preserveLocalIfChanged
        && state.draft
        && (
          action.sentSnapshot !== undefined
            ? JSON.stringify(state.draft) !== action.sentSnapshot
            : JSON.stringify({ ...state.draft, revision: action.serverDraft.revision, updated_at: action.serverDraft.updated_at }) !== snapshot
        ),
      )
      if (localChangedDuringSave && state.draft) {
        const merged: Draft = {
          ...state.draft,
          revision: action.serverDraft.revision,
          updated_at: action.serverDraft.updated_at,
        }
        if (computeStatus(merged, snapshot) === 'dirty') {
          return {
            ...state,
            draft: merged,
            savedSnapshot: snapshot,
            saveStatus: 'dirty',
            saveError: '',
          }
        }
      }
      return {
        ...state,
        draft: action.serverDraft,
        savedSnapshot: snapshot,
        lastCoalesceKey: null,
        selectedScene: clampSceneIndex(action.serverDraft, state.selectedScene),
        saveStatus: 'saved',
        saveError: '',
      }
    }

    case 'MARK_SAVE_ERROR':
      return {
        ...state,
        saveStatus: 'error',
        saveError: action.error,
      }

    default:
      return state
  }
}

export function isDraftDirty(state: EditorState): boolean {
  return !!state.draft && JSON.stringify(state.draft) !== state.savedSnapshot
}
