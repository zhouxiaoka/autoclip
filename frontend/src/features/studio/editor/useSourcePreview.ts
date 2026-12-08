import { useCallback, useEffect, useRef, useState, type MutableRefObject, type RefObject } from 'react'
import { errorText, studioApi, type SourcePreview } from '../api'

const POLL_MS = 1000
const STALL_MS = 1500

export function useSourcePreview(
  projectId: string,
  video: RefObject<HTMLVideoElement>,
  pendingSeek: MutableRefObject<{ sourceTime: number; autoPlay: boolean } | null>,
  enabled = true,
) {
  const [preview, setPreview] = useState<SourcePreview>({ status: 'idle' })
  const latest = useRef(preview)
  const mounted = useRef(false)
  const startRequest = useRef<AbortController>()
  const triedAutomatic = useRef(false)
  const stallTimer = useRef<number>()

  const clearStall = useCallback(() => {
    window.clearTimeout(stallTimer.current)
    stallTimer.current = undefined
  }, [])

  const applyPreview = useCallback((next: SourcePreview) => {
    if (!mounted.current || (latest.current.status === 'completed' && next.status !== 'completed')) return
    if (next.status === 'completed' && next.version && latest.current.version !== next.version) {
      const el = video.current
      if (el && el.readyState >= 1 && !pendingSeek.current) {
        pendingSeek.current = { sourceTime: el.currentTime, autoPlay: !el.paused && !el.ended }
      }
      clearStall()
    }
    latest.current = next
    setPreview(next)
  }, [clearStall, pendingSeek, video])

  const prepare = useCallback(async (automatic = false) => {
    if (!mounted.current || startRequest.current || ['queued', 'running', 'completed'].includes(latest.current.status)) return
    if (automatic && triedAutomatic.current) return
    triedAutomatic.current = true
    const request = new AbortController()
    startRequest.current = request
    applyPreview({ status: 'queued' })
    try {
      const next = await studioApi.preparePreview(projectId, automatic, request.signal)
      if (!request.signal.aborted) applyPreview(next)
    } catch (error) {
      if (request.signal.aborted) return
      const observed = await studioApi.previewStatus(projectId, request.signal).catch(() => undefined)
      if (!request.signal.aborted) {
        applyPreview(observed && observed.status !== 'idle' ? observed : { status: 'failed', error: errorText(error) })
      }
    } finally {
      if (startRequest.current === request) startRequest.current = undefined
    }
  }, [applyPreview, projectId])

  useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
      startRequest.current?.abort()
      startRequest.current = undefined
    }
  }, [])

  useEffect(() => {
    if (!enabled || latest.current.status !== 'idle') return
    const request = new AbortController()
    studioApi.previewStatus(projectId, request.signal).then(next => {
      // A user may already have pressed the button or triggered the stalled-playback path.
      if (request.signal.aborted || latest.current.status !== 'idle') return
      applyPreview(next)
      if (next.status === 'idle' && next.recommended) void prepare(true)
    }).catch(() => undefined)
    return () => {
      request.abort()
      clearStall()
    }
  }, [applyPreview, clearStall, enabled, prepare, projectId])

  useEffect(() => {
    if (preview.status !== 'queued' && preview.status !== 'running') return
    const request = new AbortController()
    let timer: number
    const poll = async () => {
      // A status request made before the POST completes could report a stale idle.
      if (!startRequest.current) {
        try {
          const next = await studioApi.previewStatus(projectId, request.signal)
          if (request.signal.aborted) return
          applyPreview(next)
          if (next.status !== 'queued' && next.status !== 'running') return
        } catch {
          if (request.signal.aborted) return
        }
      }
      timer = window.setTimeout(poll, POLL_MS)
    }
    timer = window.setTimeout(poll, POLL_MS)
    return () => {
      request.abort()
      window.clearTimeout(timer)
    }
  }, [applyPreview, preview.status, projectId])

  const onStall = useCallback(() => {
    const el = video.current
    if (!enabled || !el || el.paused || triedAutomatic.current || stallTimer.current !== undefined || latest.current.status !== 'idle') return
    stallTimer.current = window.setTimeout(() => {
      stallTimer.current = undefined
      if (video.current === el && !el.paused && el.readyState < 3 && latest.current.status === 'idle') {
        void prepare(true)
      }
    }, STALL_MS)
  }, [enabled, prepare, video])

  return { preview, prepare, onStall, clearStall }
}
