import { useCallback, useEffect, useRef, useState, type Dispatch, type MutableRefObject } from 'react'
import { acToast } from '../../../ui/toast'
import { t } from '../../../i18n'
import { errorText } from '../api'
import { Draft, RenderJob, Scene, SubtitleCue } from '../types'
import { type EditorAction } from './editorReducer'
import { useSourcePreview } from './useSourcePreview'
import {
  type VirtualTimeline,
  clipToSource,
  exportedSourceTime,
  exportedSubtitlePosition,
  sourceToClip,
  splitSceneAt,
  subtitlePlaybackLocation,
} from './virtualTimeline'

export type EditorPreviewMode = 'source' | 'export'

interface UseEditorPlaybackOptions {
  projectId: string
  draft: Draft | null
  draftRef: MutableRefObject<Draft | null>
  timeline: VirtualTimeline
  selectedScene: number
  scene?: Scene
  previewJob?: RenderJob
  remixOpen: boolean
  loaded: boolean
  publishJobId: string | null
  dispatch: Dispatch<EditorAction>
  saveNow: () => Promise<Draft>
  setError: (error: string) => void
}

export function useEditorPlayback({
  projectId,
  draft,
  draftRef,
  timeline,
  selectedScene,
  scene,
  previewJob,
  remixOpen,
  loaded,
  publishJobId,
  dispatch,
  saveNow,
  setError,
}: UseEditorPlaybackOptions) {
  const [previewMode, setPreviewMode] = useState<EditorPreviewMode | null>(null)
  const [failedExportPreview, setFailedExportPreview] = useState<string>()
  const [exportMuted, setExportMuted] = useState(false)
  const [exportPlayback, setExportPlayback] = useState<{ jobId: string; time: number; duration: number; playing: boolean }>()
  const [playbackError, setPlaybackError] = useState(false)
  const [currentTime, setCurrentTime] = useState(0)
  const [clipTime, setClipTime] = useState(0)
  const [playing, setPlaying] = useState(false)
  const [muted, setMuted] = useState(false)
  const [auditionScene, setAuditionScene] = useState<Scene | undefined>(undefined)

  const showingExport = Boolean(previewJob && previewMode !== 'source')
  const exportSpans = previewJob?.preview_timeline
  const currentExportPlayback = exportPlayback?.jobId === previewJob?.job_id ? exportPlayback : undefined

  const video = useRef<HTMLVideoElement>(null)
  const exportVideo = useRef<HTMLVideoElement>(null)
  const exportPosition = useRef<{ jobId: string; time: number }>()
  const pendingExportSeek = useRef<{ jobId: string; time: number; play: boolean }>()
  const pendingSeekRef = useRef<{ sourceTime: number; autoPlay: boolean } | null>(null)
  const auditionQueueRef = useRef<Scene[]>([])
  const currentTimeRef = useRef(currentTime)
  const clipTimeRef = useRef(clipTime)
  currentTimeRef.current = currentTime
  clipTimeRef.current = clipTime

  const { preview: sourcePreview, prepare: preparePreview, onStall: onPreviewStall, clearStall: clearPreviewStall } =
    useSourcePreview(projectId, video, pendingSeekRef, !!draft && !publishJobId && (!showingExport || remixOpen))

  useEffect(() => {
    if (loaded && previewMode === null) setPreviewMode(previewJob ? 'export' : 'source')
  }, [loaded, previewJob, previewMode])

  useEffect(() => {
    if (draft) setMuted(!draft.original_audio)
  }, [draft?.original_audio])

  const showPreview = useCallback((next: EditorPreviewMode) => {
    if (next === 'export') {
      auditionQueueRef.current = []
      setAuditionScene(undefined)
      const v = video.current
      if (v?.readyState) pendingSeekRef.current = { sourceTime: v.currentTime, autoPlay: false }
      v?.pause()
      clearPreviewStall()
      setPlaying(false)
    } else {
      const v = exportVideo.current
      if (v && previewJob) exportPosition.current = { jobId: previewJob.job_id, time: v.currentTime }
      v?.pause()
    }
    setPreviewMode(next)
  }, [clearPreviewStall, previewJob])

  const stopSequence = useCallback(() => {
    auditionQueueRef.current = []
    setAuditionScene(undefined)
    video.current?.pause()
  }, [])

  const playSequence = useCallback((scenes: Scene[]) => {
    if (!scenes.length) {
      stopSequence()
      return
    }
    auditionQueueRef.current = [...scenes]
    const first = scenes[0]
    setAuditionScene(first)
    setCurrentTime(first.start)
    if (showingExport) showPreview('source')
    const v = video.current
    if (!v || v.readyState < 1) {
      pendingSeekRef.current = { sourceTime: first.start, autoPlay: true }
      return
    }
    v.currentTime = first.start
    void v.play().catch(() => undefined)
  }, [showingExport, showPreview, stopSequence])

  useEffect(() => {
    if (!remixOpen && auditionQueueRef.current.length > 0) {
      stopSequence()
    }
  }, [remixOpen, stopSequence])

  const seekClipTime = useCallback((nextClipSec: number) => {
    auditionQueueRef.current = []
    setAuditionScene(undefined)
    const v = video.current
    const loc = clipToSource(timeline, nextClipSec)
    if (!loc) return
    dispatch({ type: 'SELECT_SCENE', index: loc.sceneIndex })
    setClipTime(Math.max(0, Math.min(nextClipSec, timeline.totalDuration)))
    setCurrentTime(loc.sourceTime)
    if (v) v.currentTime = loc.sourceTime
  }, [timeline, dispatch])

  const seekSourceTime = useCallback((sourceSec: number, sceneIndex?: number, autoPlay = false) => {
    auditionQueueRef.current = []
    setAuditionScene(undefined)
    const idx = sceneIndex ?? timeline.segments.findIndex(seg => sourceSec >= seg.scene.start - 0.05 && sourceSec <= seg.scene.end + 0.05)
    const targetIdx = idx >= 0 ? idx : selectedScene
    dispatch({ type: 'SELECT_SCENE', index: targetIdx })
    setCurrentTime(sourceSec)
    setClipTime(sourceToClip(timeline, targetIdx, sourceSec))
    const v = video.current
    if (!v || v.readyState < 1) {
      pendingSeekRef.current = { sourceTime: sourceSec, autoPlay: autoPlay || Boolean(v && !v.paused) }
      if (!v) showPreview('source')
      return
    }
    v.currentTime = sourceSec
    if (autoPlay) void v.play().catch(() => undefined)
  }, [timeline, selectedScene, showPreview, dispatch])

  const syncExportPlayback = useCallback((v: HTMLVideoElement) => {
    if (!previewJob) return
    setExportPlayback({
      jobId: previewJob.job_id,
      time: v.currentTime,
      duration: Number.isFinite(v.duration) ? v.duration : previewJob.result?.duration || 0,
      playing: !v.paused && !v.ended,
    })
  }, [previewJob])

  const seekExport = useCallback((time: number, play = false) => {
    const v = exportVideo.current
    if (!v || !previewJob || !Number.isFinite(time)) return
    if (v.readyState < 1 || !Number.isFinite(v.duration)) {
      pendingExportSeek.current = { jobId: previewJob.job_id, time, play }
      return
    }
    v.currentTime = Math.max(0, Math.min(v.duration, time))
    if (play) void v.play().catch(() => undefined)
    syncExportPlayback(v)
  }, [previewJob, syncExportPlayback])

  const toggleExportPlay = useCallback(() => {
    const v = exportVideo.current
    if (!v) return
    if (v.paused) {
      if (v.ended) v.currentTime = 0
      void v.play().catch(() => undefined)
    } else v.pause()
  }, [])

  const getSubtitlePosition = useCallback((cue: SubtitleCue) => {
    if (showingExport) return exportedSubtitlePosition(exportSpans ?? [], cue)
    const target = subtitlePlaybackLocation(timeline, cue)
    return target && {
      sourceTime: target.sourceTime,
      clipTime: sourceToClip(timeline, target.sceneIndex, target.sourceTime),
    }
  }, [exportSpans, showingExport, timeline])

  const jumpSubtitle = useCallback((cue: SubtitleCue, play: boolean) => {
    if (showingExport) {
      const target = getSubtitlePosition(cue)
      if (target) seekExport(target.clipTime, play)
      else acToast.info(t('studio.workbench.subtitle_outside_export'))
      return
    }
    const target = subtitlePlaybackLocation(timeline, cue)
    if (target) seekSourceTime(target.sourceTime, target.sceneIndex, play)
  }, [getSubtitlePosition, seekExport, seekSourceTime, showingExport, timeline])

  const togglePlay = useCallback(() => {
    auditionQueueRef.current = []
    setAuditionScene(undefined)
    const v = video.current
    if (!v) return
    if (v.paused) {
      if (scene && (v.currentTime < scene.start - 0.1 || v.currentTime >= scene.end - 0.05)) {
        v.currentTime = scene.start
      }
      void v.play().catch(() => undefined)
    } else {
      v.pause()
    }
  }, [scene])

  const splitAtPlayhead = useCallback(() => {
    const currentDraft = draftRef.current
    if (!currentDraft) return
    const res = splitSceneAt(currentDraft.scenes, clipTimeRef.current, crypto.randomUUID().replace(/-/g, '').slice(0, 12))
    if (!res.didSplit) return
    dispatch({ type: 'REPLACE_DRAFT', draft: { ...currentDraft, scenes: res.scenes }, selectedScene: res.selectedIndex })
  }, [draftRef, dispatch])

  const handleTimeUpdate = useCallback(() => {
    const v = video.current
    const currentDraft = draftRef.current
    if (!v) return
    setCurrentTime(v.currentTime)
    if (auditionQueueRef.current.length > 0) {
      if (v.paused || v.seeking) return
      const activeAudition = auditionQueueRef.current[0]
      if (v.currentTime >= activeAudition.end - 0.04) {
        auditionQueueRef.current.shift()
        const nextAudition = auditionQueueRef.current[0]
        if (nextAudition) {
          setAuditionScene(nextAudition)
          v.currentTime = nextAudition.start
          setCurrentTime(nextAudition.start)
          void v.play().catch(() => undefined)
        } else {
          v.pause()
          setAuditionScene(undefined)
        }
      }
      return
    }
    if (!scene || !currentDraft) return
    setClipTime(sourceToClip(timeline, selectedScene, v.currentTime))
    // Let the explicit seek finish before advancing scenes.
    if (v.paused || v.seeking) return

    if (v.currentTime >= scene.end - 0.04) {
      const nextIdx = selectedScene + 1
      if (nextIdx < currentDraft.scenes.length) {
        const nextScene = currentDraft.scenes[nextIdx]
        dispatch({ type: 'SELECT_SCENE', index: nextIdx })
        v.currentTime = nextScene.start
        setCurrentTime(nextScene.start)
        setClipTime(sourceToClip(timeline, nextIdx, nextScene.start))
        if (!v.paused) void v.play().catch(() => undefined)
      } else {
        v.pause()
        dispatch({ type: 'SELECT_SCENE', index: 0 })
        v.currentTime = currentDraft.scenes[0].start
        setCurrentTime(currentDraft.scenes[0].start)
        setClipTime(0)
      }
    } else if (v.currentTime < scene.start - 0.25) {
      v.currentTime = scene.start
    }
  }, [draftRef, scene, timeline, selectedScene, dispatch])

  // Global desktop keyboard shortcuts (skipped while typing in inputs).
  useEffect(() => {
    if (publishJobId) return
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.defaultPrevented || document.querySelector('.ac-dialog[aria-modal="true"]')) return
      const target = e.target as HTMLElement | null
      if (target && (['INPUT', 'TEXTAREA', 'SELECT'].includes(target.tagName) || target.isContentEditable)) return
      if (e.code === 'Space') {
        if (target?.closest('button, [role="button"], [role="switch"]')) return
        e.preventDefault()
        if (showingExport) toggleExportPlay()
        else togglePlay()
      } else if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'z') {
        e.preventDefault()
        dispatch({ type: e.shiftKey ? 'REDO' : 'UNDO' })
      } else if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'y') {
        e.preventDefault()
        dispatch({ type: 'REDO' })
      } else if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 's') {
        e.preventDefault()
        void saveNow().catch(err => setError(t(errorText(err))))
      } else if (!showingExport && (e.key === 's' || e.key === 'S') && !e.metaKey && !e.ctrlKey && !e.altKey) {
        e.preventDefault()
        splitAtPlayhead()
      } else if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') {
        e.preventDefault()
        const delta = (e.key === 'ArrowRight' ? 1 : -1) * (e.shiftKey ? 1 : 0.1)
        if (showingExport) seekExport((exportVideo.current?.currentTime ?? 0) + delta)
        else seekClipTime(clipTimeRef.current + delta)
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [publishJobId, showingExport, togglePlay, toggleExportPlay, saveNow, splitAtPlayhead, seekClipTime, seekExport, dispatch, setError])

  const exportTime = currentExportPlayback?.time ?? 0
  const inspectorTime = showingExport ? exportedSourceTime(exportSpans ?? [], exportTime) ?? -1 : currentTime

  return {
    video,
    exportVideo,
    exportPosition,
    pendingExportSeek,
    pendingSeekRef,
    showingExport,
    showPreview,
    sourcePreview,
    preparePreview,
    onPreviewStall,
    clearPreviewStall,
    failedExportPreview,
    setFailedExportPreview,
    exportMuted,
    setExportMuted,
    currentExportPlayback,
    exportTime,
    inspectorTime,
    playbackError,
    setPlaybackError,
    currentTime,
    currentTimeRef,
    clipTime,
    playing,
    setPlaying,
    muted,
    setMuted,
    seekClipTime,
    seekSourceTime,
    syncExportPlayback,
    seekExport,
    toggleExportPlay,
    getSubtitlePosition,
    jumpSubtitle,
    togglePlay,
    splitAtPlayhead,
    handleTimeUpdate,
    auditionScene,
    playSequence,
    stopSequence,
  }
}
