import { useTranslation } from 'react-i18next'
import { message } from 'antd'
import { t } from '../../i18n'
import { useCallback, useEffect, useMemo, useReducer, useRef, useState } from 'react'
import { useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { Btn, Dialog, ProgressLine } from '../../ui'
import { studioApi, errorText, type SourcePreview } from './api'
import { useWorkspace } from './useWorkspace'
import StudioPublishPreview from './StudioPublishPreview'
import { outputAnalytics } from './outputVariantPublish'
import ExportCover from './ExportCover'
import { isDesktopDownload, saveStudioExport } from './nativeDownload'
import { markOutputTaken, savedDraftOverrides } from './overrides'
import {
  CropPoint,
  Draft,
  SubtitleCue,
  draftError,
  cropAt,
  frameModeAt,
  patchShot,
} from './types'
import TitleArtwork from './TitleArtwork'
import { isArtworkStyle } from './titlePresets'
import type { FramingState } from './DraftSettingsPanel'
import { draftExportState } from './draftExportState'
import { flagAssigned, useFlag } from '../../analytics/flags'
import { observeStudioDownload, studioDownloadRequested, trackAutoChoiceOverridden } from '../../analytics/studio'
import { effectiveSubtitles } from './subtitleState'
import {
  buildTimeline,
  clipToSource,
  cuesInScenes,
  sourceToClip,
  splitSceneAt,
  trimSceneEdge,
} from './editor/virtualTimeline'
import { editorReducer, initialEditorState } from './editor/editorReducer'
import { setQuitGuardSource } from './quitGuard'
import { flushDraftSave } from './editor/saveQueue'
import EditorTopbar from './editor/EditorTopbar'
import TimelineStrip from './editor/TimelineStrip'
import EditorInspector, { type InspectorTab } from './editor/EditorInspector'
import NleExportPanel from './editor/NleExportPanel'
import './studio.css'
import './editor/editor-workbench.css'

const AUTOSAVE_DELAY_MS = 1500
const LOCAL_BACKUP_DEBOUNCE_MS = 400

export default function StudioEditor() {
  const { id, draftId } = useParams()
  if (!id) return null
  if (!draftId) return <StudioDraftRedirect projectId={id} />
  return <Editor key={`${id}:${draftId}`} projectId={id} draftId={draftId} />
}

/** Supports `/project/:id/studio` direct entry by opening the first ready or newest draft. */
function StudioDraftRedirect({ projectId }: { projectId: string }) {
  useTranslation()
  const navigate = useNavigate()
  const { workspace, loading, loaded, error, refresh } = useWorkspace(projectId)

  useEffect(() => {
    if (!loaded || !workspace.drafts.length) return
    const firstCompletedVariant = workspace.output_variants?.find(v => v.status === 'completed' && v.draft_id)
    const targetDraft =
      (firstCompletedVariant && workspace.drafts.find(d => d.id === firstCompletedVariant.draft_id)) ||
      workspace.drafts[0]
    if (!targetDraft) return
    const variant = workspace.output_variants?.find(v => v.draft_id === targetDraft.id)
    const params = new URLSearchParams()
    if (variant) params.set('variant', variant.id)
    if (variant?.render_job_id) params.set('export', variant.render_job_id)
    const qs = params.toString()
    navigate(`/project/${projectId}/studio/${targetDraft.id}${qs ? `?${qs}` : ''}`, { replace: true })
  }, [loaded, workspace, projectId, navigate])

  if (loaded && !workspace.drafts.length) {
    return (
      <div className="ac-page">
        <button className="ac-back" onClick={() => navigate(`/project/${projectId}`)}>{t('‹ 返回项目')}</button>
        <div className="ac-empty">
          <b>{t('studio.workbench.no_drafts')}</b>
          {t('studio.workbench.no_drafts_hint')}
          <div style={{ marginTop: 14 }}>
            <Btn size="sm" onClick={() => navigate(`/project/${projectId}`)}>{t('‹ 返回项目')}</Btn>
          </div>
        </div>
      </div>
    )
  }

  return (
    <div className="ac-page">
      <button className="ac-back" onClick={() => navigate(`/project/${projectId}`)}>{t('‹ 返回项目')}</button>
      <div className="ac-empty">
        <b>{loading ? t('加载成片草稿…') : t('无法打开草稿')}</b>
        {error ? t(error) : ''}
        {error && <Btn onClick={refresh}>{t('重试')}</Btn>}
      </div>
    </div>
  )
}

function Editor({ projectId, draftId }: { projectId: string; draftId: string }) {
  useTranslation()
  const navigate = useNavigate()
  const [searchParams, setSearchParams] = useSearchParams()
  const publishJobId = searchParams.get('publish')
  const templatesOn = useFlag('pkg_templates_v1') === true
  const nleExportOn = useFlag('studio_nle_export_v1') === true
  const variantId = searchParams.get('variant') || undefined
  const { workspace, error: loadError, loading, loaded, refresh } = useWorkspace(projectId)

  const [state, dispatch] = useReducer(editorReducer, initialEditorState)
  const { draft, savedSnapshot, past, future, selectedScene, saveStatus } = state

  const [inspectorTab, setInspectorTab] = useState<InspectorTab>('frame')
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const [sourceDuration, setSourceDuration] = useState<number>()
  const [sourceSize, setSourceSize] = useState({ width: 1920, height: 1080 })
  const [showNleModal, setShowNleModal] = useState(false)
  const [nleBusy, setNleBusy] = useState(false)
  const [downloadingMp4, setDownloadingMp4] = useState(false)
  const [playbackError, setPlaybackError] = useState(false)
  const [sourcePreview, setSourcePreview] = useState<SourcePreview>({ status: 'idle' })
  const [cues, setCues] = useState<SubtitleCue[]>([])
  const [sourceCues, setSourceCues] = useState<SubtitleCue[]>([])
  const [currentTime, setCurrentTime] = useState(0)
  const [clipTime, setClipTime] = useState(0)
  const [playing, setPlaying] = useState(false)
  const [muted, setMuted] = useState(false)
  const [framing, setFraming] = useState<FramingState>({ busy: false })
  const [draggingCrop, setDraggingCrop] = useState(false)

  const video = useRef<HTMLVideoElement>(null)
  const pendingSeekRef = useRef<{ sourceTime: number; autoPlay: boolean } | null>(null)
  const pendingDownloadJobRef = useRef<string | null>(null)
  const savingPromiseRef = useRef<Promise<Draft> | null>(null)
  const draftRef = useRef<Draft | null>(draft)
  const savedSnapshotRef = useRef(savedSnapshot)
  const currentTimeRef = useRef(currentTime)
  const clipTimeRef = useRef(clipTime)
  const dragCleanupRef = useRef<(() => void) | null>(null)
  const localBackupTimerRef = useRef<number | null>(null)
  const localBackupPendingRef = useRef(false)
  draftRef.current = draft
  savedSnapshotRef.current = savedSnapshot
  currentTimeRef.current = currentTime
  clipTimeRef.current = clipTime

  const localKey = `autoclip.studio.${projectId}.${draftId}`
  const dirty = Boolean(draft) && saveStatus !== 'saved'
  const dirtyRef = useRef(dirty)
  dirtyRef.current = dirty
  const timeline = useMemo(() => buildTimeline(draft?.scenes || []), [draft?.scenes])
  const scene = draft?.scenes[selectedScene] || draft?.scenes[0]
  const artworkStyle = isArtworkStyle(draft?.title_style)

  useEffect(() => {
    studioApi.framingStatus().then(status => setFraming(f => ({ ...f, status }))).catch(() => undefined)
  }, [projectId])

  const aspect = draft?.aspect
  const width = aspect === 'original' ? sourceSize.width : aspect === 'portrait' ? 1080 : 1920
  const height = aspect === 'original' ? sourceSize.height : aspect === 'portrait' ? 1920 : 1080

  useEffect(() => {
    if (!aspect) return
    const controller = new AbortController()
    studioApi.subtitles(projectId, draftId, width, height, draft?.subtitle_style, controller.signal)
      .then(v => { if (!controller.signal.aborted) setCues(v.cues) })
      .catch(() => { if (!controller.signal.aborted) setCues([]) })
    return () => controller.abort()
  }, [projectId, draftId, aspect, width, height, draft?.subtitle_style])

  // Load full-source SRT cues once so user can extend/trim start & end by neighboring sentences.
  useEffect(() => {
    const controller = new AbortController()
    studioApi.subtitles(projectId, undefined, 1080, 1920, 'clean', controller.signal)
      .then(v => { if (!controller.signal.aborted) setSourceCues(v.cues) })
      .catch(() => { if (!controller.signal.aborted) setSourceCues([]) })
    return () => controller.abort()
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

  useEffect(() => {
    if (!['queued', 'running'].includes(sourcePreview.status)) return
    let cancelled = false
    let inFlight = false
    const timer = window.setInterval(() => {
      if (inFlight) return
      inFlight = true
      studioApi.previewStatus(projectId).then(next => {
        if (cancelled) return
        setSourcePreview(next)
        if (next.status === 'completed') setPlaybackError(false)
      }).catch(err => { if (!cancelled) setSourcePreview({ status: 'failed', error: errorText(err) }) })
        .finally(() => { inFlight = false })
    }, 1500)
    return () => { cancelled = true; window.clearInterval(timer) }
  }, [projectId, sourcePreview.status])

  const preparePreview = async () => {
    setSourcePreview({ status: 'queued' })
    try {
      const next = await studioApi.preparePreview(projectId)
      setSourcePreview(next)
      if (next.status === 'completed') setPlaybackError(false)
    } catch (err) {
      setSourcePreview({ status: 'failed', error: errorText(err) })
    }
  }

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
  }, [workspace, draftId, draft, localKey])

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

  // Ensure any active pointer drag listeners are always removed on unmount.
  useEffect(() => () => {
    dragCleanupRef.current?.()
  }, [])

  const patch = useCallback((changes: Partial<Draft>, coalesceKey?: string) => {
    dispatch({ type: 'PATCH', changes, coalesceKey })
    setError('')
  }, [])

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
  }, [projectId, refresh, sourceDuration])

  // 1.5s idle autosave when draft is dirty and valid.
  useEffect(() => {
    if (!draft || !dirty || busy || publishJobId) return
    if (draftError(draft, sourceDuration)) return
    const timer = window.setTimeout(() => {
      void saveNow().catch(() => undefined)
    }, AUTOSAVE_DELAY_MS)
    return () => window.clearTimeout(timer)
  }, [draft, dirty, busy, publishJobId, sourceDuration, saveNow])

  const autoFrame = async (target?: Draft, trigger: 'auto' | 'manual' | 'portrait_preset' = 'manual') => {
    const base = target || draft
    if (!base || framing.status?.status !== 'installed') return
    setFraming(f => ({ ...f, busy: true, error: undefined }))
    try {
      const result = await studioApi.autoFrame(projectId, base, trigger)
      const found = new Map(result.scenes.filter(s => s.crop_x !== null).map(s => [s.id, s]))
      const nextScenes = base.scenes.map(sc => {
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
      setFraming(f => ({ ...f, busy: false, error: t(errorText(e)) }))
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
  }, [patch])

  const seekClipTime = useCallback((nextClipSec: number) => {
    const v = video.current
    const loc = clipToSource(timeline, nextClipSec)
    if (!loc) return
    dispatch({ type: 'SELECT_SCENE', index: loc.sceneIndex })
    setClipTime(Math.max(0, Math.min(nextClipSec, timeline.totalDuration)))
    setCurrentTime(loc.sourceTime)
    if (v) v.currentTime = loc.sourceTime
  }, [timeline])

  const seekSourceTime = useCallback((sourceSec: number) => {
    const idx = timeline.segments.findIndex(seg => sourceSec >= seg.scene.start - 0.05 && sourceSec <= seg.scene.end + 0.05)
    const targetIdx = idx >= 0 ? idx : selectedScene
    dispatch({ type: 'SELECT_SCENE', index: targetIdx })
    setCurrentTime(sourceSec)
    setClipTime(sourceToClip(timeline, targetIdx, sourceSec))
    if (video.current) video.current.currentTime = sourceSec
  }, [timeline, selectedScene])

  const togglePlay = useCallback(() => {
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
  }, [])

  // Sentence-level start/end extension & trimming against full source SRT.
  const extendStartToCue = useCallback((cue: SubtitleCue) => {
    if (!draft || !draft.scenes.length) return
    const clampedStart = Math.min(Math.max(0, Number(cue.start.toFixed(2))), draft.scenes[0].end - 0.5)
    const nextScenes = trimSceneEdge(draft.scenes, 0, 'start', clampedStart, sourceDuration)
    const nextPkg = draft.packaging?.cues
      ? {
          ...draft.packaging,
          cues: [
            { start: cue.start, end: cue.end, text: cue.text, original: cue.text },
            ...draft.packaging.cues.filter(c => Math.abs(c.start - cue.start) >= 0.02 || Math.abs(c.end - cue.end) >= 0.02),
          ].sort((a, b) => a.start - b.start),
        }
      : draft.packaging
    patch({ scenes: nextScenes, ...(nextPkg ? { packaging: nextPkg } : {}) })
    seekSourceTime(nextScenes[0]?.start ?? clampedStart)
  }, [draft, sourceDuration, patch, seekSourceTime])

  const extendEndToCue = useCallback((cue: SubtitleCue) => {
    if (!draft || !draft.scenes.length) return
    const maxEnd = sourceDuration ?? cue.end
    const lastIdx = draft.scenes.length - 1
    const clampedEnd = Math.max(Math.min(maxEnd, Number(cue.end.toFixed(2))), draft.scenes[lastIdx].start + 0.5)
    const nextScenes = trimSceneEdge(draft.scenes, lastIdx, 'end', clampedEnd, sourceDuration)
    const nextPkg = draft.packaging?.cues
      ? {
          ...draft.packaging,
          cues: [
            ...draft.packaging.cues.filter(c => Math.abs(c.start - cue.start) >= 0.02 || Math.abs(c.end - cue.end) >= 0.02),
            { start: cue.start, end: cue.end, text: cue.text, original: cue.text },
          ].sort((a, b) => a.start - b.start),
        }
      : draft.packaging
    patch({ scenes: nextScenes, ...(nextPkg ? { packaging: nextPkg } : {}) })
    seekSourceTime(cue.start)
  }, [draft, sourceDuration, patch, seekSourceTime])

  const trimFirstCue = useCallback(() => {
    if (!draft || !draft.scenes.length) return
    const rawList = draft.packaging?.cues?.length ? draft.packaging.cues : cues
    const visible = cuesInScenes(rawList, draft.scenes)
    if (visible.length < 2) return
    const first = draft.scenes[0]
    const nextStart = Number(Math.max(first.start + 0.05, visible[1].start).toFixed(2))
    if (nextStart >= first.end - 0.5) return
    const nextScenes = trimSceneEdge(draft.scenes, 0, 'start', nextStart, sourceDuration)
    const nextPkg = draft.packaging?.cues?.length
      ? { ...draft.packaging, cues: draft.packaging.cues.filter(c => c.end > nextStart + 0.05) }
      : draft.packaging
    patch({ scenes: nextScenes, ...(nextPkg ? { packaging: nextPkg } : {}) })
    seekSourceTime(nextScenes[0]?.start ?? nextStart)
  }, [draft, cues, sourceDuration, patch, seekSourceTime])

  const trimLastCue = useCallback(() => {
    if (!draft || !draft.scenes.length) return
    const rawList = draft.packaging?.cues?.length ? draft.packaging.cues : cues
    const visible = cuesInScenes(rawList, draft.scenes)
    if (visible.length < 2) return
    const lastIdx = draft.scenes.length - 1
    const last = draft.scenes[lastIdx]
    const nextEnd = Number(Math.min(last.end - 0.05, visible[visible.length - 2].end).toFixed(2))
    if (nextEnd <= last.start + 0.5) return
    const nextScenes = trimSceneEdge(draft.scenes, lastIdx, 'end', nextEnd, sourceDuration)
    const nextPkg = draft.packaging?.cues?.length
      ? { ...draft.packaging, cues: draft.packaging.cues.filter(c => c.start < nextEnd - 0.05) }
      : draft.packaging
    patch({ scenes: nextScenes, ...(nextPkg ? { packaging: nextPkg } : {}) })
    seekSourceTime(Math.max(last.start, (nextScenes[lastIdx]?.end ?? nextEnd) - 1.5))
  }, [draft, cues, sourceDuration, patch, seekSourceTime])

  useEffect(() => {
    if (draft) setMuted(!draft.original_audio)
  }, [draft?.original_audio])

  // Global desktop keyboard shortcuts (skipped while typing in inputs).
  useEffect(() => {
    if (publishJobId) return
    const onKeyDown = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null
      if (target && (['INPUT', 'TEXTAREA', 'SELECT'].includes(target.tagName) || target.isContentEditable)) return
      if (e.code === 'Space') {
        e.preventDefault()
        togglePlay()
      } else if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'z') {
        e.preventDefault()
        dispatch({ type: e.shiftKey ? 'REDO' : 'UNDO' })
      } else if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'y') {
        e.preventDefault()
        dispatch({ type: 'REDO' })
      } else if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 's') {
        e.preventDefault()
        void saveNow().catch(err => setError(t(errorText(err))))
      } else if ((e.key === 's' || e.key === 'S') && !e.metaKey && !e.ctrlKey && !e.altKey) {
        e.preventDefault()
        splitAtPlayhead()
      } else if (e.key === 'ArrowRight') {
        e.preventDefault()
        seekClipTime(clipTimeRef.current + (e.shiftKey ? 1 : 0.1))
      } else if (e.key === 'ArrowLeft') {
        e.preventDefault()
        seekClipTime(clipTimeRef.current - (e.shiftKey ? 1 : 0.1))
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [publishJobId, togglePlay, saveNow, splitAtPlayhead, seekClipTime])

  const perform = async (kind: string, action: () => Promise<void>) => {
    setBusy(kind)
    setError('')
    try { await action() }
    catch (e) { setError(t(errorText(e))) }
    finally { setBusy('') }
  }

  const jobs = workspace.jobs.filter(j => j.draft_id === draftId)
  const selectedVariant = variantId ? workspace.output_variants?.find(v => v.id === variantId && v.draft_id === draftId) : undefined
  const fallbackVariant = (() => {
    if (selectedVariant) return selectedVariant
    const matched = (workspace.output_variants || []).filter(v => v.draft_id === draftId)
    if (matched.length <= 1) return matched[0]
    let pool = draft ? matched.filter(v => v.draft_revision === draft.revision) : matched
    if (!pool.length) pool = matched
    if (pool.length === 1) return pool[0]
    if (draft && draft.aspect !== 'original') {
      const landscapeIds = new Set(['bilibili', 'youtube_long'])
      const sided = pool.filter(v => {
        if (!v.strategy_id || v.strategy_id === 'original') return false
        return draft.aspect === 'landscape' ? landscapeIds.has(v.strategy_id) : !landscapeIds.has(v.strategy_id)
      })
      if (sided.length === 1) return sided[0]
      if (sided.length) pool = sided
    }
    const distinctTemplates = new Set(pool.map(v => v.html_template || ''))
    return distinctTemplates.size <= 1 ? pool[0] : undefined
  })()
  const effectiveTemplate = draft?.html_template || fallbackVariant?.html_template || 'classic'
  const editJobId = searchParams.get('export') || selectedVariant?.render_job_id
  const versionJobs = editJobId ? jobs.filter(j => j.job_id === editJobId) : jobs
  const standalone = !workspace.output_variants?.some(item => item.draft_id === draftId)
  const exportState = draft ? draftExportState(draft, versionJobs, standalone) : undefined
  const currentJob = !dirty ? exportState?.completed || exportState?.failure : undefined
  const active = jobs.find(j => j.status === 'queued' || j.status === 'running')

  const triggerDownloadJob = useCallback(async (jobId: string) => {
    setDownloadingMp4(true)
    try {
      if (isDesktopDownload()) {
        await observeStudioDownload(() => saveStudioExport(projectId, jobId), projectId, jobId)
        markOutputTaken(projectId)
        message.success(t('已保存到下载文件夹'))
      } else {
        markOutputTaken(projectId)
        studioDownloadRequested(projectId, jobId)
        const a = document.createElement('a')
        a.href = studioApi.video(projectId, jobId, true)
        a.download = ''
        document.body.appendChild(a)
        a.click()
        a.remove()
      }
    } catch (e) {
      setError(t(errorText(e)))
    } finally {
      setDownloadingMp4(false)
    }
  }, [projectId])

  // Auto-save to disk as soon as a newly triggered Export MP4 job completes!
  useEffect(() => {
    const pendingId = pendingDownloadJobRef.current
    if (!pendingId) return
    const finished = jobs.find(j => j.job_id === pendingId)
    if (!finished) return
    if (finished.status === 'completed') {
      pendingDownloadJobRef.current = null
      void triggerDownloadJob(finished.job_id)
    } else if (finished.status === 'failed') {
      pendingDownloadJobRef.current = null
      setError(t(finished.error || '渲染失败'))
    }
  }, [jobs, triggerDownloadJob])

  const exportAndSaveMp4 = async () => {
    if (!dirty && currentJob?.status === 'completed') {
      await triggerDownloadJob(currentJob.job_id)
      return
    }
    await perform('render', async () => {
      const savedDraft = await saveNow()
      const job = await studioApi.export(projectId, savedDraft.id, savedDraft.revision, savedDraft, variantId)
      pendingDownloadJobRef.current = job.job_id
      setSearchParams({ ...(variantId && { variant: variantId }), export: job.job_id }, { replace: true })
      refresh()
    })
  }

  if (publishJobId && loaded) {
    const publishedDraft = workspace.drafts.find(item => item.id === draftId)
    const job = jobs.find(j => j.job_id === publishJobId && j.status === 'completed')
    const edit = () => setSearchParams({ ...(variantId && { variant: variantId }), ...(job && { export: job.job_id }) })
    if (!job || (variantId && selectedVariant?.render_job_id !== job.job_id)) {
      return <div className="ac-page"><p>{t('成片暂不可用')}</p><Btn onClick={edit}>{t('预览与修改')}</Btn></div>
    }
    return (
      <StudioPublishPreview
        key={`${job.job_id}:${variantId || ''}`}
        projectId={projectId}
        draft={publishedDraft}
        job={job}
        variant={selectedVariant}
        onEdit={publishedDraft ? edit : undefined}
        onRefresh={refresh}
        analytics={selectedVariant ? outputAnalytics(selectedVariant, publishedDraft, job, workspace.generation || undefined) : {}}
      />
    )
  }

  if (!draft) {
    return (
      <div className="ac-page">
        <button className="ac-back" onClick={() => navigate(`/project/${projectId}`)}>{t('‹ 返回项目')}</button>
        <div className="ac-empty">
          <b>{loading ? t('加载成片草稿…') : t('无法打开草稿')}</b>
          {loadError || (!loading && t('草稿不存在或已移除'))}
          <Btn onClick={refresh}>{t('重试')}</Btn>
        </div>
      </div>
    )
  }

  const subtitlesOn = effectiveSubtitles(draft)
  const coverVariant = workspace.output_variants?.find(v => v.render_job_id === currentJob?.job_id && (!variantId || v.id === variantId))
  const effectiveCues = draft.packaging?.cues?.length ? draft.packaging.cues : cues
  const activeCue = effectiveCues.find(c => c.start <= currentTime && currentTime < c.end)
  const shotMode = frameModeAt(scene, currentTime)
  const currentCropX = cropAt(scene, currentTime, draft.crop_x ?? 0.5)
  const canDragCrop = cropping && shotMode !== 'fit' && !!scene

  const onStagePointerDown = (e: React.PointerEvent<HTMLDivElement>) => {
    if (!canDragCrop || !scene) return
    dragCleanupRef.current?.()
    const startX = e.clientX
    const startCrop = currentCropX
    const frameW = e.currentTarget.getBoundingClientRect().width || 300
    const coalesceKey = `drag-crop:${scene.id}:${Date.now()}`
    let moved = false
    let resetTimer: number | null = null

    const onMove = (ev: PointerEvent) => {
      const dx = ev.clientX - startX
      if (!moved && Math.abs(dx) < 4) return
      if (!moved) {
        moved = true
        setDraggingCrop(true)
      }
      let next = Math.max(0, Math.min(1, startCrop - dx / (frameW * 1.1)))
      if (Math.abs(next - 0.5) < 0.025) next = 0.5
      setShot(scene.id, { crop_x: Math.round(next * 100) / 100 }, coalesceKey)
    }

    const cleanup = (fromUnmount = false) => {
      window.removeEventListener('pointermove', onMove)
      window.removeEventListener('pointerup', onEnd)
      window.removeEventListener('pointercancel', onEnd)
      if (resetTimer !== null) {
        window.clearTimeout(resetTimer)
        resetTimer = null
      }
      if (dragCleanupRef.current === unmountCleanup) dragCleanupRef.current = null
      if (!fromUnmount && moved) {
        resetTimer = window.setTimeout(() => {
          resetTimer = null
          setDraggingCrop(false)
        }, 60)
      }
    }

    const onEnd = () => cleanup(false)
    const unmountCleanup = () => cleanup(true)
    dragCleanupRef.current = unmountCleanup

    window.addEventListener('pointermove', onMove)
    window.addEventListener('pointerup', onEnd)
    window.addEventListener('pointercancel', onEnd)
  }

  const handleTimeUpdate = () => {
    const v = video.current
    if (!v) return
    setCurrentTime(v.currentTime)
    if (!scene) return
    setClipTime(sourceToClip(timeline, selectedScene, v.currentTime))
    // Never auto-advance or bounce back to 0:00 while paused, scrubbing, or dragging trim handles.
    if (v.paused) return

    if (v.currentTime >= scene.end - 0.04) {
      const nextIdx = selectedScene + 1
      if (nextIdx < draft.scenes.length) {
        const nextScene = draft.scenes[nextIdx]
        dispatch({ type: 'SELECT_SCENE', index: nextIdx })
        v.currentTime = nextScene.start
        setCurrentTime(nextScene.start)
        setClipTime(sourceToClip(timeline, nextIdx, nextScene.start))
        if (!v.paused) void v.play().catch(() => undefined)
      } else {
        v.pause()
        dispatch({ type: 'SELECT_SCENE', index: 0 })
        v.currentTime = draft.scenes[0].start
        setCurrentTime(draft.scenes[0].start)
        setClipTime(0)
      }
    } else if (v.currentTime < scene.start - 0.25) {
      v.currentTime = scene.start
    }
  }

  const showPkgTitle = !!draft.packaging && draft.packaging.title_enabled !== false && !!draft.packaging.title_lines?.some(l => l.trim())
  const aspectDims = draft.aspect === 'portrait' ? '9:16 · 1080×1920' : draft.aspect === 'landscape' ? '16:9 · 1920×1080' : `${sourceSize.width}×${sourceSize.height}`

  return (
    <div className="studio-wb">
      <EditorTopbar
        draft={draft}
        saveStatus={saveStatus}
        canUndo={past.length > 0}
        canRedo={future.length > 0}
        busy={busy}
        exportBusy={busy === 'render' || !!active || downloadingMp4}
        nleEnabled={nleExportOn}
        onBackOverview={() => navigate(`/project/${projectId}`)}
        onRenameTitle={nextTitle => patch({ title: nextTitle }, 'title')}
        onUndo={() => dispatch({ type: 'UNDO' })}
        onRedo={() => dispatch({ type: 'REDO' })}
        onSaveNow={() => void perform('save', async () => { await saveNow() })}
        onExportMp4={() => void exportAndSaveMp4()}
        onExportNle={() => setShowNleModal(true)}
      />

      <fieldset disabled={!!busy} className="studio-fieldset" style={{ flex: '1 1 auto', minHeight: 0, display: 'flex', flexDirection: 'column' }}>
        <div className="studio-wb-body studio-wb-body--2col">
          <section className="studio-wb-center">
            <div className="studio-wb-stage-bar">
              <div className="studio-wb-stage-bar-group">
                {playbackError && (
                  <Btn
                    size="sm"
                    disabled={['queued', 'running'].includes(sourcePreview.status)}
                    onClick={() => void preparePreview()}
                  >
                    {['queued', 'running'].includes(sourcePreview.status) ? t('正在生成兼容预览…') : t('原片无法播放 · 生成兼容预览')}
                  </Btn>
                )}
              </div>
              <div className="studio-wb-stage-meta ac-mono">
                {aspectDims}{cropping ? ` · X ${Math.round(currentCropX * 100)}%` : ''}
              </div>
            </div>

            <div className="studio-wb-stage-area">
              <div
                className={`studio-wb-video-wrap studio-wb-video-wrap--${draft.aspect}${draft.aspect === 'original' && sourceSize.height > sourceSize.width ? ' is-original-portrait' : ''}${canDragCrop ? ' is-croppable' : ''}${draggingCrop ? ' is-dragging' : ''}`}
                style={{
                  aspectRatio: draft.aspect === 'portrait'
                    ? '9 / 16'
                    : draft.aspect === 'landscape'
                      ? '16 / 9'
                      : `${sourceSize.width || 16} / ${sourceSize.height || 9}`,
                  ['--stage-ratio' as string]: String((sourceSize.width || 16) / (sourceSize.height || 9)),
                }}
                onPointerDown={onStagePointerDown}
              >
                <video
                  ref={video}
                  preload="metadata"
                  playsInline
                  muted={muted}
                  onPlay={() => setPlaying(true)}
                  onPause={() => setPlaying(false)}
                  onError={() => setPlaybackError(true)}
                  onLoadedData={() => setPlaybackError(false)}
                  src={
                    sourcePreview.status === 'completed' && sourcePreview.version
                      ? studioApi.compatibleSource(projectId, sourcePreview.version)
                      : studioApi.source(projectId)
                  }
                  style={{
                    objectFit: draft.layout !== 'crop' || shotMode === 'fit' ? 'contain' : 'cover',
                    objectPosition: `${currentCropX * 100}% 50%`,
                  }}
                  onClick={() => { if (!draggingCrop) togglePlay() }}
                  onLoadedMetadata={() => {
                    const v = video.current
                    if (!v) return
                    setSourceDuration(v.duration)
                    if (v.videoWidth && v.videoHeight) setSourceSize({ width: v.videoWidth, height: v.videoHeight })
                    if (pendingSeekRef.current) {
                      v.currentTime = pendingSeekRef.current.sourceTime
                      if (pendingSeekRef.current.autoPlay) void v.play().catch(() => undefined)
                      pendingSeekRef.current = null
                    } else if (scene) {
                      v.currentTime = scene.start
                    }
                  }}
                  onTimeUpdate={handleTimeUpdate}
                />

                {subtitlesOn && activeCue && (
                  <div className={`studio-caption-overlay studio-caption studio-caption--${draft.subtitle_style || 'clean'}`}>
                    {activeCue.text}
                  </div>
                )}

                {showPkgTitle && (
                  <div className="studio-wb-pkg-title">
                    <div className="studio-wb-pkg-title-l1">{draft.packaging!.title_lines[0]}</div>
                    {draft.packaging!.title_lines[1] && (
                      <div className="studio-wb-pkg-title-l2">{draft.packaging!.title_lines[1]}</div>
                    )}
                  </div>
                )}

                {!draft.packaging && selectedScene === 0 && draft.hook && !artworkStyle && (
                  <div className={`studio-hook studio-hook--${draft.title_style || 'plain'}`}>{draft.hook}</div>
                )}
                {!draft.packaging && selectedScene === 0 && draft.hook && artworkStyle && (
                  <TitleArtwork projectId={projectId} draft={draft} />
                )}

                {canDragCrop && (
                  <div className="studio-wb-crop-guide" aria-hidden="true">
                    <div className="studio-wb-crop-safe" />
                    <div className={`studio-wb-crop-center${Math.abs(currentCropX - 0.5) < 0.02 ? ' is-snapped' : ''}`} />
                  </div>
                )}
              </div>
            </div>

            {(active || loadError || error || currentJob?.status === 'failed') && (
              <div className="studio-wb-banner">
                <div style={{ flex: 1, minWidth: 0 }}>
                  {active && (
                    <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                      <ProgressLine percent={active.percent} />
                      <span className="studio-muted">{active.status === 'queued' ? t('等待渲染') : t('渲染成片')} · {active.percent}%</span>
                    </div>
                  )}
                  {loadError && <span className="studio-error">{t(loadError)}</span>}
                  {error && <span className="studio-error" role="alert">{error}</span>}
                  {currentJob?.status === 'failed' && <span className="studio-error" role="alert">{t(currentJob.error || '')}</span>}
                </div>
              </div>
            )}

            <TimelineStrip
              timeline={timeline}
              scenes={draft.scenes}
              selectedScene={selectedScene}
              clipTime={clipTime}
              playing={playing}
              muted={muted}
              sourceDuration={sourceDuration}
              onTogglePlay={togglePlay}
              onPauseForDrag={() => { video.current?.pause() }}
              onToggleMute={() => setMuted(m => !m)}
              onSeekClipTime={seekClipTime}
              onSeekSourceTime={seekSourceTime}
              onSelectScene={idx => dispatch({ type: 'SELECT_SCENE', index: idx })}
              onTrimScenes={(nextScenes, coalesceKey) => patch({ scenes: nextScenes }, coalesceKey)}
              onSplitAtPlayhead={splitAtPlayhead}
              onDeleteScene={idx => {
                if (draft.scenes.length <= 1) return
                const nextScenes = draft.scenes.filter((_, i) => i !== idx)
                dispatch({ type: 'REPLACE_DRAFT', draft: { ...draft, scenes: nextScenes }, selectedScene: Math.max(0, idx - 1) })
              }}
            />
          </section>

          <EditorInspector
            templateEditable={templatesOn}
            effectiveTemplate={effectiveTemplate}
            activeTab={inspectorTab}
            onTabChange={setInspectorTab}
            draft={draft}
            patch={patch}
            scene={scene}
            currentTime={currentTime}
            cues={cues}
            sourceCues={sourceCues}
            onSeekSourceTime={seekSourceTime}
            onShot={setShot}
            framing={framing}
            onAutoFrame={() => void autoFrame()}
            onInstallFraming={() => void installFraming()}
            coverControl={currentJob?.status === 'completed' ? <ExportCover key={currentJob.job_id} projectId={projectId} job={currentJob} variant={coverVariant} currentTime={currentTime} onCoverChanged={refresh} /> : undefined}
            onExportForCover={() => void exportAndSaveMp4()}
            exportBusy={busy === 'render' || !!active || downloadingMp4}
            onExtendStartToCue={extendStartToCue}
            onExtendEndToCue={extendEndToCue}
            onTrimFirstCue={trimFirstCue}
            onTrimLastCue={trimLastCue}
          />
        </div>
      </fieldset>

      {nleExportOn && (
        <Dialog
          open={showNleModal}
          className="wb-export-dialog"
          onClose={() => { if (!nleBusy) setShowNleModal(false) }}
          title={t('studio.nle.modeNle')}
        >
          <NleExportPanel
            projectId={projectId}
            draft={draft}
            subtitlesOn={subtitlesOn}
            cueCount={effectiveCues.length}
            onBeforeExport={saveNow}
            onClose={() => setShowNleModal(false)}
            onBusyChange={setNleBusy}
          />
        </Dialog>
      )}
    </div>
  )
}
