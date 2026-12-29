import { useCallback, useEffect, useRef, useState, type MutableRefObject } from 'react'
import { t } from '../../../i18n'
import { studioApi, errorText } from '../api'
import type { FramingState } from '../DraftSettingsPanel'
import { CropPoint, Draft, patchShot } from '../types'

function isAbortError(err: unknown): boolean {
  if (!err || typeof err !== 'object') return false
  const e = err as { name?: unknown; code?: unknown }
  return e.name === 'AbortError' || e.name === 'CanceledError' || e.code === 'ERR_CANCELED'
}

interface UseEditorFramingOptions {
  projectId: string
  draft: Draft | null
  draftRef: MutableRefObject<Draft | null>
  currentTimeRef: MutableRefObject<number>
  publishJobId: string | null
  patch: (changes: Partial<Draft>, coalesceKey?: string) => void
}

export function useEditorFraming({
  projectId,
  draft,
  draftRef,
  currentTimeRef,
  publishJobId,
  patch,
}: UseEditorFramingOptions) {
  const [framing, setFraming] = useState<FramingState>({ busy: false })
  const abortRef = useRef<AbortController | null>(null)
  const inFlightRef = useRef(false)
  const draftId = draft?.id

  // Abort any in-flight auto-frame request on unmount or when switching project/draft.
  useEffect(() => () => {
    abortRef.current?.abort()
    abortRef.current = null
    inFlightRef.current = false
  }, [projectId, draftId])

  useEffect(() => {
    studioApi.framingStatus().then(status => setFraming(f => ({ ...f, status }))).catch(() => undefined)
  }, [projectId])

  useEffect(() => {
    if (framing.status?.status !== 'installing') return
    let cancelled = false
    let inFlight = false
    const timer = window.setInterval(() => {
      if (inFlight) return
      inFlight = true
      studioApi.framingStatus()
        .then(status => { if (!cancelled) setFraming(f => ({ ...f, status })) })
        .catch(() => undefined)
        .finally(() => { inFlight = false })
    }, 2000)
    return () => { cancelled = true; window.clearInterval(timer) }
  }, [framing.status?.status])

  const cancelAutoFrame = useCallback(() => {
    const controller = abortRef.current
    if (!controller) return
    abortRef.current = null
    inFlightRef.current = false
    controller.abort()
    setFraming(f => ({ ...f, busy: false, error: undefined }))
  }, [])

  const autoFrame = async (target?: Draft, trigger: 'auto' | 'manual' | 'portrait_preset' = 'manual') => {
    const base = target || draftRef.current || draft
    if (!base || framing.status?.status !== 'installed' || inFlightRef.current) return
    const requestSnap = JSON.stringify({ scenes: base.scenes, aspect: base.aspect, layout: base.layout })
    const controller = new AbortController()
    abortRef.current = controller
    inFlightRef.current = true
    setFraming(f => ({ ...f, busy: true, error: undefined }))
    try {
      const result = await studioApi.autoFrame(projectId, base, trigger, controller.signal)
      if (controller.signal.aborted || abortRef.current !== controller) return
      const latest = draftRef.current
      if (!latest || JSON.stringify({ scenes: latest.scenes, aspect: latest.aspect, layout: latest.layout }) !== requestSnap) {
        setFraming(f => ({
          ...f,
          busy: false,
          error: t('studio.workbench.auto_frame_stale'),
        }))
        return
      }
      const found = new Map(result.scenes.filter(s => s.crop_x !== null).map(s => [s.id, s]))
      const nextScenes = latest.scenes.map(sc => {
        const f = found.get(sc.id)
        return f ? { ...sc, crop_x: f.crop_x, crop_track: f.crop_track, framing_source: 'auto' as const, framing_adjusted: false } : sc
      })
      patch({ scenes: nextScenes })
      setFraming(f => ({
        ...f,
        busy: false,
        result: {
          framed: found.size,
          total: result.scenes.length,
          shots: result.scenes.reduce((n, s) => n + (s.crop_track?.length ?? 0), 0),
          fit: result.scenes.reduce((n, s) => n + s.fit_shots, 0),
        },
      }))
    } catch (e) {
      if (controller.signal.aborted || abortRef.current !== controller || isAbortError(e)) {
        setFraming(f => ({ ...f, busy: false }))
        return
      }
      setFraming(f => ({ ...f, busy: false, error: t(errorText(e)) }))
    } finally {
      if (abortRef.current === controller) {
        abortRef.current = null
        inFlightRef.current = false
      }
    }
  }

  const installFraming = async () => {
    try { const status = await studioApi.framingInstall(); setFraming(f => ({ ...f, status })) }
    catch (e) { setFraming(f => ({ ...f, error: t(errorText(e)) })) }
  }

  const cropping = !!draft && draft.aspect !== 'original' && draft.layout === 'crop'
  useEffect(() => {
    if (publishJobId || !cropping || framing.busy || framing.result || framing.status?.status !== 'installed') return
    if (draft?.scenes.some(s => s.crop_x != null || s.crop_track?.length)) return
    void autoFrame(undefined, 'auto')
  }, [cropping, framing.status?.status, publishJobId])

  const setShot = useCallback((sceneId: string, changes: Partial<CropPoint>, coalesceKey?: string) => {
    const current = draftRef.current
    if (!current) return
    patch(
      {
        scenes: current.scenes.map(sc =>
          sc.id === sceneId
            ? { ...patchShot(sc, currentTimeRef.current, changes, current.crop_x ?? 0.5), framing_source: sc.framing_source || 'manual', framing_adjusted: true }
            : sc,
        ),
      },
      coalesceKey,
    )
  }, [currentTimeRef, draftRef, patch])

  return {
    framing,
    cropping,
    autoFrame,
    cancelAutoFrame,
    installFraming,
    setShot,
  }
}
