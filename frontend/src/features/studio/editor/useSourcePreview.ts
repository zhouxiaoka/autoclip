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

  const prepare = useCallback(async () => {
    if (!mounted.current || ['queued', 'running', 'completed'].includes(latest.current.status)) return
    applyPreview({ status: 'queued' })
    try {
      applyPreview(await studioApi.preparePreview(projectId))
    } catch (error) {
      applyPreview({ status: 'failed', error: errorText(error) })
    }
  }, [applyPreview, projectId])

  useEffect(() => {
    mounted.current = true
    const request = new AbortController()
    if (enabled && latest.current.status === 'idle') studioApi.previewStatus(projectId, request.signal).then(next => {
      // A user may already have pressed the button or triggered the stalled-playback path.
      if (request.signal.aborted || latest.current.status !== 'idle') return
      applyPreview(next)
      if (next.status === 'idle' && next.recommended) void prepare()
    }).catch(() => undefined)
    return () => {
      mounted.current = false
      request.abort()
      clearStall()
    }
  }, [applyPreview, clearStall, enabled, prepare, projectId])

  useEffect(() => {
    if (preview.status !== 'queued' && preview.status !== 'running') return
    const request = new AbortController()
    let timer: number
    const poll = async () => {
      try {
        const next = await studioApi.previewStatus(projectId, request.signal)
        if (request.signal.aborted) return
        // A POST can still be in flight. Wait for its status before exposing a new start.
        if (next.status !== 'idle') {
          applyPreview(next)
          if (next.status !== 'queued' && next.status !== 'running') return
        }
      } catch {
        if (request.signal.aborted) return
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
    if (!el || el.paused || stallTimer.current !== undefined || latest.current.status !== 'idle') return
    stallTimer.current = window.setTimeout(() => {
      stallTimer.current = undefined
      if (video.current === el && !el.paused && el.readyState < 3 && latest.current.status === 'idle') {
        void prepare()
      }
    }, STALL_MS)
  }, [prepare, video])

  return { preview, prepare, onStall, clearStall }
}
