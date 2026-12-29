import { useCallback, useLayoutEffect, useRef, useState, type MutableRefObject } from 'react'
import { t } from '../../../i18n'
import { errorText, studioApi } from '../api'
import type { SilenceTrimState } from '../DraftSettingsPanel'
import type { Draft } from '../types'

interface UseSilenceTrimOptions {
  projectId: string
  draft: Draft | null
  draftRef: MutableRefObject<Draft | null>
  framingBusy: boolean
  patch: (changes: Partial<Draft>, coalesceKey?: string) => void
}

/**
 * Coordinates async silence trimming (`POST /studio/{pid}/trim-silences`) with concurrent
 * scene edits and auto-framing so stale responses or post-trim edits never silently discard
 * user work.
 */
export function useSilenceTrim({
  projectId,
  draft,
  draftRef,
  framingBusy,
  patch,
}: UseSilenceTrimOptions) {
  const [silenceTrim, setSilenceTrim] = useState<SilenceTrimState>({ busy: false })
  const silenceUndoRef = useRef<{ prevScenes: Draft['scenes']; appliedScenesSnap: string } | null>(null)
  const inFlightRef = useRef(false)

  const draftScenesSnap = draft ? JSON.stringify(draft.scenes) : ''

  // Invalidate restore snapshot synchronously when scenes change after a silence trim
  // (keyed on serialized scenes so non-scene save commits never spuriously clear canUndo).
  useLayoutEffect(() => {
    const saved = silenceUndoRef.current
    if (!saved || !draftScenesSnap) return
    if (draftScenesSnap !== saved.appliedScenesSnap) {
      silenceUndoRef.current = null
      setSilenceTrim(prev => (prev.canUndo ? { ...prev, canUndo: false } : prev))
    }
  }, [draftScenesSnap])

  const trimSilences = useCallback(async () => {
    const current = draftRef.current
    if (!current || inFlightRef.current || framingBusy) return
    const prevScenes = current.scenes
    const requestScenesSnap = JSON.stringify(prevScenes)
    inFlightRef.current = true
    setSilenceTrim({ busy: true })
    try {
      const res = await studioApi.trimSilences(projectId, current)
      const latest = draftRef.current
      if (!latest || JSON.stringify(latest.scenes) !== requestScenesSnap) {
        setSilenceTrim({
          busy: false,
          error: t('studio.workbench.silence_trim_stale'),
          canUndo: Boolean(silenceUndoRef.current),
        })
        return
      }
      if (res.removed_count > 0 && Array.isArray(res.scenes) && res.scenes.length > 0) {
        silenceUndoRef.current = {
          prevScenes,
          appliedScenesSnap: JSON.stringify(res.scenes),
        }
        patch({ scenes: res.scenes })
        setSilenceTrim({
          busy: false,
          result: { removed_count: res.removed_count, removed_sec: res.removed_sec },
          canUndo: true,
        })
      } else {
        setSilenceTrim({
          busy: false,
          result: { removed_count: 0, removed_sec: 0 },
          canUndo: Boolean(silenceUndoRef.current),
        })
      }
    } catch (err) {
      setSilenceTrim({ busy: false, error: t(errorText(err)), canUndo: Boolean(silenceUndoRef.current) })
    } finally {
      inFlightRef.current = false
    }
  }, [draftRef, framingBusy, patch, projectId])

  const undoSilenceTrim = useCallback(() => {
    const saved = silenceUndoRef.current
    const latest = draftRef.current
    if (!saved || !latest || inFlightRef.current || framingBusy) return
    if (JSON.stringify(latest.scenes) !== saved.appliedScenesSnap) {
      silenceUndoRef.current = null
      setSilenceTrim(prev => ({ ...prev, canUndo: false }))
      return
    }
    silenceUndoRef.current = null
    patch({ scenes: saved.prevScenes })
    setSilenceTrim({ busy: false })
  }, [draftRef, framingBusy, patch])

  return {
    silenceTrim,
    trimSilences,
    undoSilenceTrim,
  }
}
