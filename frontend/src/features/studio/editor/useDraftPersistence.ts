import { useCallback, useEffect, useRef, type Dispatch } from 'react'
import { t } from '../../../i18n'
import { flagAssigned } from '../../../analytics/flags'
import { trackAutoChoiceOverridden } from '../../../analytics/studio'
import { studioApi, errorText } from '../api'
import { savedDraftOverrides } from '../overrides'
import { setQuitGuardSource } from '../quitGuard'
import { Draft, Workspace, draftError } from '../types'
import { type EditorAction, type SaveStatus } from './editorReducer'
import { flushDraftSave } from './saveQueue'

const AUTOSAVE_DELAY_MS = 1500
const LOCAL_BACKUP_DEBOUNCE_MS = 400

interface UseDraftPersistenceOptions {
  projectId: string
  draftId: string
  workspace: Workspace
  draft: Draft | null
  savedSnapshot: string
  saveStatus: SaveStatus
  busy: string
  publishJobId: string | null
  sourceDuration?: number
  dispatch: Dispatch<EditorAction>
  refresh: () => void
}

export function useDraftPersistence({
  projectId,
  draftId,
  workspace,
  draft,
  savedSnapshot,
  saveStatus,
  busy,
  publishJobId,
  sourceDuration,
  dispatch,
  refresh,
}: UseDraftPersistenceOptions) {
  const savingPromiseRef = useRef<Promise<Draft> | null>(null)
  const draftRef = useRef<Draft | null>(draft)
  const savedSnapshotRef = useRef(savedSnapshot)
  const localBackupTimerRef = useRef<number | null>(null)
  const localBackupPendingRef = useRef(false)

  draftRef.current = draft
  savedSnapshotRef.current = savedSnapshot

  const localKey = `autoclip.studio.${projectId}.${draftId}`
  const dirty = Boolean(draft) && saveStatus !== 'saved'
  const dirtyRef = useRef(dirty)
  dirtyRef.current = dirty

  // Initialize from server draft (or recover uncommitted localStorage edit for same revision).
  useEffect(() => {
    if (draft) return
    const server = workspace.drafts.find(d => d.id === draftId)
    if (!server) return
    const serverSnapshot = JSON.stringify(server)
    try {
      const cached = JSON.parse(localStorage.getItem(localKey) || 'null') as Draft | null
      if (cached && cached.revision === server.revision && cached.id === server.id && !draftError(cached)) {
        dispatch({ type: 'INIT', draft: { ...server, ...cached }, serverSnapshot })
        return
      }
    } catch { /* Damaged local cache never hides the server draft. */ }
    dispatch({ type: 'INIT', draft: server, serverSnapshot })
  }, [workspace, draftId, draft, localKey, dispatch])

  const flushPendingLocalBackup = useCallback(() => {
    if (localBackupTimerRef.current !== null) {
      window.clearTimeout(localBackupTimerRef.current)
      localBackupTimerRef.current = null
    }
    if (!localBackupPendingRef.current) return
    localBackupPendingRef.current = false
    if (!dirtyRef.current || !draftRef.current) return
    try {
      localStorage.setItem(localKey, JSON.stringify(draftRef.current))
    } catch {
      /* ignore unavailable localStorage */
    }
  }, [localKey])

  // Debounced crash-safe localStorage mirror (avoids synchronous JSON.stringify on every drag frame).
  useEffect(() => {
    if (!draft) return
    if (!dirty) {
      if (localBackupTimerRef.current !== null) {
        window.clearTimeout(localBackupTimerRef.current)
        localBackupTimerRef.current = null
      }
      localBackupPendingRef.current = false
      try { localStorage.removeItem(localKey) } catch { /* ignore unavailable localStorage */ }
      return
    }
    localBackupPendingRef.current = true
    if (localBackupTimerRef.current !== null) {
      window.clearTimeout(localBackupTimerRef.current)
    }
    const timer = window.setTimeout(() => {
      if (localBackupTimerRef.current === timer) {
        localBackupTimerRef.current = null
      }
      flushPendingLocalBackup()
    }, LOCAL_BACKUP_DEBOUNCE_MS)
    localBackupTimerRef.current = timer
    return () => {
      if (localBackupTimerRef.current === timer) {
        window.clearTimeout(timer)
        localBackupTimerRef.current = null
      }
    }
  }, [draft, dirty, localKey, flushPendingLocalBackup])

  // Flush unsaved draft mirror on unmount so crash recovery never loses the latest edit.
  useEffect(() => () => {
    flushPendingLocalBackup()
  }, [flushPendingLocalBackup])

  // Protect unsaved drafts against browser refresh/exit AND Tauri desktop QuitGuard,
  // synchronously flushing any pending <400ms debounced backup before exit or quit confirmation.
  useEffect(() => {
    const guardKey = `studio-draft:${projectId}:${draftId}`
    setQuitGuardSource(guardKey, dirty, dirty ? flushPendingLocalBackup : undefined)
    const flushOnPageHide = () => { flushPendingLocalBackup() }
    window.addEventListener('pagehide', flushOnPageHide)
    if (!dirty) {
      return () => {
        setQuitGuardSource(guardKey, false)
        window.removeEventListener('pagehide', flushOnPageHide)
      }
    }
    const warn = (e: BeforeUnloadEvent) => {
      flushPendingLocalBackup()
      e.preventDefault()
      e.returnValue = ''
    }
    window.addEventListener('beforeunload', warn)
    return () => {
      setQuitGuardSource(guardKey, false)
      window.removeEventListener('pagehide', flushOnPageHide)
      window.removeEventListener('beforeunload', warn)
    }
  }, [dirty, projectId, draftId, flushPendingLocalBackup])

  const saveNow = useCallback(async (): Promise<Draft> => {
    return flushDraftSave({
      getLatestDraft: () => draftRef.current,
      getSavedSnapshot: () => savedSnapshotRef.current,
      validateDraft: current => {
        const invalid = draftError(current, sourceDuration)
        return invalid ? t(invalid) : null
      },
      persist: async current => {
        let fields: ReturnType<typeof savedDraftOverrides> = []
        if (flagAssigned('track_overrides')) {
          try { fields = savedDraftOverrides(JSON.parse(savedSnapshotRef.current) as Draft, current) } catch { fields = [] }
        }
        const result = await studioApi.save(projectId, current)
        for (const field of fields) trackAutoChoiceOverridden({ field, stage: 'editor' }, true)
        return result
      },
      onSaving: () => dispatch({ type: 'MARK_SAVING' }),
      syncCommittedRefs: (serverDraft, sentSnapshot) => {
        const serverSnap = JSON.stringify(serverDraft)
        savedSnapshotRef.current = serverSnap
        if (draftRef.current && JSON.stringify(draftRef.current) !== sentSnapshot) {
          draftRef.current = {
            ...draftRef.current,
            revision: serverDraft.revision,
            updated_at: serverDraft.updated_at,
          }
        } else {
          draftRef.current = serverDraft
        }
      },
      onCommitted: (serverDraft, currentSnap) => {
        dispatch({ type: 'COMMIT_SAVED', serverDraft, preserveLocalIfChanged: true, sentSnapshot: currentSnap })
        refresh()
      },
      onError: err => dispatch({ type: 'MARK_SAVE_ERROR', error: t(errorText(err)) }),
      inFlightRef: savingPromiseRef,
    })
  }, [projectId, refresh, sourceDuration, dispatch])

  // 1.5s idle autosave when draft is dirty and valid.
  useEffect(() => {
    if (!draft || !dirty || busy || publishJobId) return
    if (draftError(draft, sourceDuration)) return
    const timer = window.setTimeout(() => {
      void saveNow().catch(() => undefined)
    }, AUTOSAVE_DELAY_MS)
    return () => window.clearTimeout(timer)
  }, [draft, dirty, busy, publishJobId, sourceDuration, saveNow])

  return {
    dirty,
    draftRef,
    saveNow,
  }
}
