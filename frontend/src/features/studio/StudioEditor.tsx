import { useTranslation } from 'react-i18next'
import { t } from '../../i18n'
import StudioDownloadLink from './StudioDownloadLink'
import { useCallback, useEffect, useMemo, useReducer, useRef, useState } from 'react'
import { useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { Btn, Dialog, ProgressLine, Row, Segmented } from '../../ui'
import { studioApi, errorText, type SourcePreview } from './api'
import { useWorkspace } from './useWorkspace'
import StudioPublishPreview from './StudioPublishPreview'
import { outputAnalytics, studioPublishPreviewPath } from './outputVariantPublish'
import ExportCover, { ExportCoverButton } from './ExportCover'
import {
  CropPoint,
  Draft,
  Scene,
  SubtitleCue,
  languages,
  draftError,
  moveScene,
  applyCandidate,
  portraitDesign,
  cropAt,
  frameModeAt,
  patchShot,
} from './types'
import CandidatePicker from './CandidatePicker'
import TitleArtwork from './TitleArtwork'
import DraftVariantDialog from './DraftVariantDialog'
import { titlePresets, isArtworkStyle } from './titlePresets'
import type { FramingState, SilenceTrimState } from './DraftSettingsPanel'
import { draftExportState } from './draftExportState'
import { savedDraftOverrides } from './overrides'
import { flagAssigned, useFlag } from '../../analytics/flags'
import { trackAutoChoiceOverridden } from '../../analytics/studio'
import { effectiveSubtitles } from './subtitleState'
import { useProjectStore } from '../../store/useProjectStore'
import {
  buildTimeline,
  clipToSource,
  sourceToClip,
  splitSceneAt,
} from './editor/virtualTimeline'
import { editorReducer, initialEditorState, isDraftDirty } from './editor/editorReducer'
import EditorTopbar from './editor/EditorTopbar'
import ClipRail from './editor/ClipRail'
import TimelineStrip from './editor/TimelineStrip'
import EditorInspector, { type InspectorTab } from './editor/EditorInspector'
import NleExportPanel from './editor/NleExportPanel'
import './studio.css'
import './editor/editor-workbench.css'

const AUTOSAVE_DELAY_MS = 1500

const RailExpandIcon = () => (
  <svg width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true">
    <rect x="2" y="2.5" width="12" height="11" rx="2" stroke="currentColor" strokeWidth="1.4" />
    <path d="M6 2.5v11" stroke="currentColor" strokeWidth="1.4" />
  </svg>
)

export default function StudioEditor() {
  const { id, draftId } = useParams()
  if (!id) return null
  if (!draftId) return <StudioDraftRedirect projectId={id} />
  return <Editor key={`${id}:${draftId}`} projectId={id} draftId={draftId} />
}

/** Supports `/project/:id/studio` L2 direct entry by opening the first ready or newest draft. */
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
  const workbenchOn = useFlag('studio_workbench_v2') === true
  const nleExportOn = useFlag('studio_nle_export_v1') === true
  const hookStudioOn = useFlag('studio_hook_studio_v1') === true
  const variantId = searchParams.get('variant') || undefined
  const { workspace, error: loadError, loading, loaded, refresh } = useWorkspace(projectId)
  const currentProject = useProjectStore(s => s.currentProject)
  const projectName = currentProject?.id === projectId ? currentProject.name : ''

  const [state, dispatch] = useReducer(editorReducer, initialEditorState)
  const { draft, savedSnapshot, past, future, selectedScene, saveStatus } = state

  const [railCollapsed, setRailCollapsed] = useState(false)
  const [inspectorTab, setInspectorTab] = useState<InspectorTab>('frame')
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [instruction, setInstruction] = useState('')
  const [picker, setPicker] = useState<number | 'append' | null>(null)
  const [sourceDuration, setSourceDuration] = useState<number>()
  const [sourceSize, setSourceSize] = useState({ width: 1920, height: 1080 })
  const [showVariant, setShowVariant] = useState(false)
  const [showExport, setShowExport] = useState(false)
  const [exportMode, setExportMode] = useState<'mp4' | 'nle'>('mp4')
  const [nleBusy, setNleBusy] = useState(false)
  const [showRendered, setShowRendered] = useState(false)
  const [playbackError, setPlaybackError] = useState(false)
  const [sourcePreview, setSourcePreview] = useState<SourcePreview>({ status: 'idle' })
  const [cues, setCues] = useState<SubtitleCue[]>([])
  const [currentTime, setCurrentTime] = useState(0)
  const [clipTime, setClipTime] = useState(0)
  const [playing, setPlaying] = useState(false)
  const [muted, setMuted] = useState(false)
  const [renderedDuration, setRenderedDuration] = useState(0)
  const [framing, setFraming] = useState<FramingState>({ busy: false })
  const [suggestion, setSuggestion] = useState<Draft | null>(null)
  const [silenceTrim, setSilenceTrim] = useState<SilenceTrimState>({ busy: false })
  const [preTrimScenes, setPreTrimScenes] = useState<Scene[] | null>(null)
  const [draggingCrop, setDraggingCrop] = useState(false)

  const video = useRef<HTMLVideoElement>(null)
  const pendingSeekRef = useRef<{ sourceTime: number; autoPlay: boolean } | null>(null)
  const savingPromiseRef = useRef<Promise<Draft> | null>(null)
  const draftRef = useRef<Draft | null>(draft)
  const savedSnapshotRef = useRef(savedSnapshot)
  draftRef.current = draft
  savedSnapshotRef.current = savedSnapshot

  const localKey = `autoclip.studio.${projectId}.${draftId}`
  const dirty = isDraftDirty(state)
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
    setCues([])
    studioApi.subtitles(projectId, draftId, width, height, draft?.subtitle_style, controller.signal)
      .then(v => { if (!controller.signal.aborted) setCues(v.cues) })
      .catch(() => { if (!controller.signal.aborted) setCues([]) })
    return () => controller.abort()
  }, [projectId, draftId, aspect, width, height, draft?.subtitle_style, draft?.revision])

  useEffect(() => {
    if (framing.status?.status !== 'installing') return
    const timer = window.setInterval(() => {
      studioApi.framingStatus().then(status => setFraming(f => ({ ...f, status }))).catch(() => undefined)
    }, 2000)
    return () => window.clearInterval(timer)
  }, [framing.status?.status])

  useEffect(() => {
    if (!['queued', 'running'].includes(sourcePreview.status)) return
    let cancelled = false
    const timer = window.setInterval(() => {
      studioApi.previewStatus(projectId).then(next => {
        if (cancelled) return
        setSourcePreview(next)
        if (next.status === 'completed') setPlaybackError(false)
      }).catch(err => { if (!cancelled) setSourcePreview({ status: 'failed', error: errorText(err) }) })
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
        setNotice('已恢复本机暂存的修改')
        return
      }
    } catch { /* Damaged local cache never hides the server draft. */ }
    dispatch({ type: 'INIT', draft: server, serverSnapshot })
  }, [workspace, draftId, draft, localKey])

  // Crash-safe localStorage mirror + beforeunload warning while unsaved.
  useEffect(() => {
    if (!draft) return
    try {
      if (dirty) localStorage.setItem(localKey, JSON.stringify(draft))
      else localStorage.removeItem(localKey)
    } catch {
      setNotice('本机暂存不可用，请及时保存草稿')
    }
    const warn = (e: BeforeUnloadEvent) => { if (dirty) { e.preventDefault(); e.returnValue = '' } }
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [draft, dirty, localKey])

  const patch = useCallback((changes: Partial<Draft>, coalesceKey?: string) => {
    dispatch({ type: 'PATCH', changes, coalesceKey })
    setShowRendered(false)
    setError('')
  }, [])

  const saveNow = useCallback(async (): Promise<Draft> => {
    if (savingPromiseRef.current) return savingPromiseRef.current
    const current = draftRef.current
    if (!current) throw new Error(t('草稿不存在'))
    const invalid = draftError(current, sourceDuration)
    if (invalid) throw new Error(t(invalid))
    const submittedSnapshot = JSON.stringify(current)
    if (submittedSnapshot === savedSnapshotRef.current) return current

    const run = (async () => {
      dispatch({ type: 'MARK_SAVING' })
      let fields: ReturnType<typeof savedDraftOverrides> = []
      if (flagAssigned('track_overrides')) {
        try { fields = savedDraftOverrides(JSON.parse(savedSnapshotRef.current) as Draft, current) } catch { fields = [] }
      }
      const result = await studioApi.save(projectId, current)
      for (const field of fields) trackAutoChoiceOverridden({ field, stage: 'editor' }, true)
      dispatch({ type: 'COMMIT_SAVED', serverDraft: result, submittedSnapshot })
      refresh()
      return result
    })()

    savingPromiseRef.current = run
    try {
      return await run
    } catch (err) {
      dispatch({ type: 'MARK_SAVE_ERROR', error: t(errorText(err)) })
      throw err
    } finally {
      savingPromiseRef.current = null
    }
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
            ? { ...patchShot(sc, currentTime, changes, current.crop_x ?? 0.5), framing_source: sc.framing_source || 'manual', framing_adjusted: true }
            : sc,
        ),
      },
      coalesceKey,
    )
  }, [currentTime, patch])

  const applyPortrait = () => {
    if (!draft) return
    const next = portraitDesign(draft)
    dispatch({ type: 'REPLACE_DRAFT', draft: next })
    setShowRendered(false)
    setFraming(f => ({ ...f, result: undefined }))
    void autoFrame(next, 'portrait_preset')
  }

  const trimSilences = async () => {
    if (!draft) return
    setSilenceTrim({ busy: true })
    try {
      const res = await studioApi.trimSilences(projectId, draft)
      if (res.removed_count > 0 && res.scenes.length > 0) {
        setPreTrimScenes(draft.scenes)
        dispatch({ type: 'REPLACE_DRAFT', draft: { ...draft, scenes: res.scenes }, selectedScene: 0 })
        setShowRendered(false)
        setSilenceTrim({ busy: false, canUndo: true, result: { removed_count: res.removed_count, removed_sec: res.removed_sec } })
      } else {
        setSilenceTrim({ busy: false, canUndo: !!preTrimScenes, result: { removed_count: 0, removed_sec: 0 } })
      }
    } catch (e) {
      setSilenceTrim({ busy: false, canUndo: !!preTrimScenes, error: t(errorText(e)) })
    }
  }

  const undoSilenceTrim = () => {
    if (!draft || !preTrimScenes) return
    dispatch({ type: 'REPLACE_DRAFT', draft: { ...draft, scenes: preTrimScenes }, selectedScene: 0 })
    setPreTrimScenes(null)
    setShowRendered(false)
    setSilenceTrim({ busy: false })
  }

  // Seek on the unified virtual clip timeline (maps cleanly across all scenes).
  const seekClipTime = useCallback((nextClipSec: number) => {
    const v = video.current
    if (showRendered) {
      const clamped = Math.max(0, Math.min(nextClipSec, renderedDuration || nextClipSec))
      setClipTime(clamped)
      setCurrentTime(clamped)
      if (v) v.currentTime = clamped
      return
    }
    const loc = clipToSource(timeline, nextClipSec)
    if (!loc) return
    dispatch({ type: 'SELECT_SCENE', index: loc.sceneIndex })
    setClipTime(Math.max(0, Math.min(nextClipSec, timeline.totalDuration)))
    setCurrentTime(loc.sourceTime)
    if (v) v.currentTime = loc.sourceTime
  }, [showRendered, renderedDuration, timeline])

  const seekSourceTime = useCallback((sourceSec: number) => {
    if (showRendered) setShowRendered(false)
    const idx = timeline.segments.findIndex(seg => sourceSec >= seg.scene.start - 0.05 && sourceSec <= seg.scene.end + 0.05)
    const targetIdx = idx >= 0 ? idx : selectedScene
    dispatch({ type: 'SELECT_SCENE', index: targetIdx })
    setCurrentTime(sourceSec)
    setClipTime(sourceToClip(timeline, targetIdx, sourceSec))
    if (video.current) video.current.currentTime = sourceSec
  }, [showRendered, timeline, selectedScene])

  const togglePlay = useCallback(() => {
    const v = video.current
    if (!v) return
    if (v.paused) {
      if (!showRendered && scene && (v.currentTime < scene.start - 0.1 || v.currentTime >= scene.end - 0.05)) {
        v.currentTime = scene.start
      }
      void v.play().catch(() => undefined)
    } else {
      v.pause()
    }
  }, [showRendered, scene])

  const splitAtPlayhead = useCallback(() => {
    if (!draft || showRendered) return
    const res = splitSceneAt(draft.scenes, clipTime, crypto.randomUUID().replace(/-/g, '').slice(0, 12))
    if (!res.didSplit) {
      setNotice(t('studio.workbench.split_too_close'))
      return
    }
    dispatch({ type: 'REPLACE_DRAFT', draft: { ...draft, scenes: res.scenes }, selectedScene: res.selectedIndex })
    setShowRendered(false)
    setNotice(t('studio.workbench.split_done'))
  }, [draft, showRendered, clipTime])

  useEffect(() => {
    if (draft) setMuted(!draft.original_audio)
  }, [draft?.original_audio])

  // Keep video aligned when switching between source & rendered modes.
  useEffect(() => {
    const v = video.current
    if (!v || !scene) return
    if (!showRendered) {
      v.currentTime = scene.start
      setCurrentTime(scene.start)
      setClipTime(sourceToClip(timeline, selectedScene, scene.start))
    } else {
      setClipTime(0)
    }
  }, [showRendered])

  const switchDraft = useCallback((nextDraftId: string) => {
    if (!nextDraftId || nextDraftId === draftId) return
    const nextVariant = workspace.output_variants?.find(v => v.draft_id === nextDraftId)
    const params = new URLSearchParams()
    if (nextVariant) params.set('variant', nextVariant.id)
    if (nextVariant?.render_job_id) params.set('export', nextVariant.render_job_id)
    const qs = params.toString()
    navigate(`/project/${projectId}/studio/${nextDraftId}${qs ? `?${qs}` : ''}`)
  }, [draftId, workspace.output_variants, navigate, projectId])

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
        setShowRendered(false)
      } else if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'y') {
        e.preventDefault()
        dispatch({ type: 'REDO' })
        setShowRendered(false)
      } else if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 's') {
        e.preventDefault()
        void saveNow().catch(err => setError(t(errorText(err))))
      } else if ((e.metaKey || e.ctrlKey) && e.key === '\\') {
        e.preventDefault()
        setRailCollapsed(v => !v)
      } else if ((e.key === 's' || e.key === 'S') && !e.metaKey && !e.ctrlKey && !e.altKey) {
        e.preventDefault()
        splitAtPlayhead()
      } else if (e.key === 'ArrowRight') {
        e.preventDefault()
        seekClipTime(clipTime + (e.shiftKey ? 2 : 0.5))
      } else if (e.key === 'ArrowLeft') {
        e.preventDefault()
        seekClipTime(clipTime - (e.shiftKey ? 2 : 0.5))
      } else if (e.key === '[' || e.key === ']') {
        const idx = workspace.drafts.findIndex(d => d.id === draftId)
        if (idx >= 0) {
          const next = workspace.drafts[idx + (e.key === ']' ? 1 : -1)]
          if (next) {
            e.preventDefault()
            switchDraft(next.id)
          }
        }
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [publishJobId, togglePlay, saveNow, splitAtPlayhead, seekClipTime, clipTime, workspace.drafts, draftId, switchDraft])

  const perform = async (kind: string, action: () => Promise<void>) => {
    setBusy(kind)
    setError('')
    try { await action() }
    catch (e) { setError(t(errorText(e))) }
    finally { setBusy('') }
  }

  const render = async () => {
    await perform('render', async () => {
      const savedDraft = await saveNow()
      const job = await studioApi.export(projectId, savedDraft.id, savedDraft.revision, savedDraft, variantId)
      setSearchParams({ ...(variantId && { variant: variantId }), export: job.job_id }, { replace: true })
      refresh()
      setNotice('渲染已开始，可以离开页面，之后在导出记录查看')
    })
  }

  const rewrite = async () => {
    if (!draft || !instruction.trim()) return
    await perform('rewrite', async () => setSuggestion(await studioApi.rewrite(projectId, draft, instruction.trim())))
  }

  const jobs = workspace.jobs.filter(j => j.draft_id === draftId)
  const selectedVariant = variantId ? workspace.output_variants?.find(v => v.id === variantId && v.draft_id === draftId) : undefined
  const editJobId = searchParams.get('export') || selectedVariant?.render_job_id
  const versionJobs = editJobId ? jobs.filter(j => j.job_id === editJobId) : jobs
  const standalone = !workspace.output_variants?.some(item => item.draft_id === draftId)
  const exportState = draft ? draftExportState(draft, versionJobs, standalone) : undefined
  const currentJob = !dirty ? exportState?.completed || exportState?.failure : undefined
  const active = jobs.find(j => j.status === 'queued' || j.status === 'running')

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
  const previewUrl = currentJob?.status === 'completed' ? studioApi.video(projectId, currentJob.job_id) : ''
  const coverVariant = workspace.output_variants?.find(v => v.render_job_id === currentJob?.job_id && (!variantId || v.id === variantId))
  const effectiveCues = draft.packaging?.cues?.length ? draft.packaging.cues : cues
  const activeCue = effectiveCues.find(c => c.start <= currentTime && currentTime < c.end)
  const shotMode = frameModeAt(scene, currentTime)
  const currentCropX = cropAt(scene, currentTime, draft.crop_x ?? 0.5)
  const canDragCrop = !showRendered && cropping && shotMode !== 'fit' && !!scene

  // Direct-manipulation horizontal crop drag on the video stage (with 0.50 magnetic center snap).
  const onStagePointerDown = (e: React.PointerEvent<HTMLDivElement>) => {
    if (!canDragCrop || !scene) return
    const startX = e.clientX
    const startCrop = currentCropX
    const frameW = e.currentTarget.getBoundingClientRect().width || 300
    const coalesceKey = `drag-crop:${scene.id}:${Date.now()}`
    let moved = false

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

    const onUp = () => {
      window.removeEventListener('pointermove', onMove)
      window.removeEventListener('pointerup', onUp)
      if (moved) {
        window.setTimeout(() => setDraggingCrop(false), 60)
      }
    }

    window.addEventListener('pointermove', onMove)
    window.addEventListener('pointerup', onUp)
  }

  const handleTimeUpdate = () => {
    const v = video.current
    if (!v) return
    if (showRendered) {
      setCurrentTime(v.currentTime)
      setClipTime(v.currentTime)
      return
    }
    setCurrentTime(v.currentTime)
    if (!scene) return
    setClipTime(sourceToClip(timeline, selectedScene, v.currentTime))

    // Seamless continuous multi-scene playback: step smoothly to next scene at end!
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

  const showPkgTitle = !showRendered && !!draft.packaging && draft.packaging.title_enabled !== false && !!draft.packaging.title_lines?.some(l => l.trim())
  const aspectDims = draft.aspect === 'portrait' ? '9:16 · 1080×1920' : draft.aspect === 'landscape' ? '16:9 · 1920×1080' : `${sourceSize.width}×${sourceSize.height}`
  const effectiveExportMode: 'mp4' | 'nle' = nleExportOn ? exportMode : 'mp4'
  const effectiveRailCollapsed = !workbenchOn || railCollapsed

  return (
    <div className="studio-wb">
      <EditorTopbar
        projectName={projectName}
        draft={draft}
        drafts={workspace.drafts}
        showCompactSwitcher={workbenchOn && railCollapsed}
        saveStatus={saveStatus}
        canUndo={past.length > 0}
        canRedo={future.length > 0}
        busy={busy}
        exportLabel={previewUrl ? t("查看已导出") : t("导出成片")}
        exportCta={!previewUrl}
        canPublish={Boolean(previewUrl && currentJob)}
        onBackOverview={() => navigate(`/project/${projectId}`)}
        onSwitchDraft={switchDraft}
        onUndo={() => { dispatch({ type: 'UNDO' }); setShowRendered(false) }}
        onRedo={() => { dispatch({ type: 'REDO' }); setShowRendered(false) }}
        onSaveNow={() => void perform('save', async () => { await saveNow(); setNotice('草稿已保存') })}
        onDuplicate={() => setShowVariant(true)}
        onExport={() => setShowExport(true)}
        onPublish={previewUrl && currentJob ? () => navigate(studioPublishPreviewPath(projectId, draftId, currentJob.job_id, coverVariant?.id)) : undefined}
      />

      <fieldset disabled={!!busy} className="studio-fieldset" style={{ flex: '1 1 auto', minHeight: 0, display: 'flex', flexDirection: 'column' }}>
        <div className={`studio-wb-body${effectiveRailCollapsed ? ' is-rail-collapsed' : ''}`}>
          <ClipRail
            projectId={projectId}
            drafts={workspace.drafts}
            activeDraftId={draftId}
            variants={workspace.output_variants || []}
            jobs={workspace.jobs}
            onSelect={switchDraft}
            onCollapse={() => setRailCollapsed(true)}
            onNewFromCandidate={() => setPicker('append')}
          />

          <section className="studio-wb-center">
            <div className="studio-wb-stage-bar">
              <div className="studio-wb-stage-bar-group">
                {workbenchOn && railCollapsed && (
                  <button
                    type="button"
                    className="studio-wb-icon-btn"
                    aria-label={t('studio.workbench.expand_rail')}
                    title={`${t('studio.workbench.expand_rail')} (⌘\\)`}
                    onClick={() => setRailCollapsed(false)}
                  >
                    <RailExpandIcon />
                  </button>
                )}
                <Segmented
                  size="sm"
                  ariaLabel={t('studio.workbench.preview_mode')}
                  value={showRendered && previewUrl ? 'rendered' : 'source'}
                  options={[
                    { value: 'source', label: t('studio.workbench.mode_source') },
                    { value: 'rendered', label: previewUrl ? t('studio.workbench.mode_rendered') : t('studio.workbench.mode_not_rendered') },
                  ]}
                  onChange={val => {
                    if (val === 'rendered') {
                      if (previewUrl) setShowRendered(true)
                      else void render()
                    } else {
                      setShowRendered(false)
                    }
                  }}
                />
                {dirty && (
                  <span className="studio-wb-save-pill">
                    <span className="studio-wb-dot studio-wb-dot--warn" />
                    <span>{t('studio.workbench.unexported_changes')}</span>
                  </span>
                )}
              </div>
              <div className="studio-wb-stage-meta ac-mono">
                {aspectDims}{cropping ? ` · X ${Math.round(currentCropX * 100)}%` : ''}
              </div>
            </div>

            <div className="studio-wb-stage-area">
              <div
                className={`studio-wb-video-wrap studio-wb-video-wrap--${draft.aspect}${canDragCrop ? ' is-croppable' : ''}${draggingCrop ? ' is-dragging' : ''}`}
                style={{ aspectRatio: draft.aspect === 'portrait' ? '9/16' : draft.aspect === 'landscape' ? '16/9' : undefined }}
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
                    showRendered && previewUrl
                      ? previewUrl
                      : sourcePreview.status === 'completed' && sourcePreview.version
                        ? studioApi.compatibleSource(projectId, sourcePreview.version)
                        : studioApi.source(projectId)
                  }
                  style={{
                    objectFit: showRendered || draft.layout !== 'crop' || shotMode === 'fit' ? 'contain' : 'cover',
                    objectPosition: `${currentCropX * 100}% 50%`,
                  }}
                  onClick={() => { if (!draggingCrop) togglePlay() }}
                  onLoadedMetadata={() => {
                    const v = video.current
                    if (!v) return
                    if (showRendered) {
                      setRenderedDuration(v.duration)
                    } else {
                      setSourceDuration(v.duration)
                      if (v.videoWidth && v.videoHeight) setSourceSize({ width: v.videoWidth, height: v.videoHeight })
                      if (pendingSeekRef.current) {
                        v.currentTime = pendingSeekRef.current.sourceTime
                        if (pendingSeekRef.current.autoPlay) void v.play().catch(() => undefined)
                        pendingSeekRef.current = null
                      } else if (scene) {
                        v.currentTime = scene.start
                      }
                    }
                  }}
                  onTimeUpdate={handleTimeUpdate}
                />

                {!showRendered && subtitlesOn && activeCue && (
                  <div className={`studio-caption-overlay studio-caption studio-caption--${draft.subtitle_style || 'clean'}`}>
                    {activeCue.text}
                  </div>
                )}

                {!showRendered && scene?.role === 'hook' && (
                  <div className="studio-wb-hook-pill">
                    <i aria-hidden="true" />
                    <span>{t('studio.hook.stageBadge', { duration: (scene.end - scene.start).toFixed(1) })}</span>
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

                {!showRendered && !draft.packaging && selectedScene === 0 && draft.hook && !artworkStyle && (
                  <div className={`studio-hook studio-hook--${draft.title_style || 'plain'}`}>{draft.hook}</div>
                )}
                {!showRendered && !draft.packaging && selectedScene === 0 && draft.hook && artworkStyle && (
                  <TitleArtwork projectId={projectId} draft={draft} />
                )}

                {canDragCrop && (
                  <div className="studio-wb-crop-guide" aria-hidden="true">
                    <div className="studio-wb-crop-safe" />
                    <div className={`studio-wb-crop-center${Math.abs(currentCropX - 0.5) < 0.02 ? ' is-snapped' : ''}`} />
                    <div className="studio-wb-crop-hint">{t('studio.workbench.drag_crop_overlay')}</div>
                  </div>
                )}
              </div>
            </div>

            {(active || loadError || error || currentJob?.status === 'failed' || notice) && (
              <div className="studio-wb-banner">
                <div style={{ flex: 1, minWidth: 0 }}>
                  {active && (
                    <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                      <ProgressLine percent={active.percent} />
                      <span className="studio-muted">{active.status === 'queued' ? t('等待渲染') : t('渲染成片')} · {active.percent}%</span>
                    </div>
                  )}
                  {loadError && <span className="studio-error">{t('任务状态暂时无法更新：')}{t(loadError)}</span>}
                  {error && <span className="studio-error" role="alert">{error}</span>}
                  {currentJob?.status === 'failed' && <span className="studio-error" role="alert">{t(currentJob.error || '')}</span>}
                  {!error && !loadError && !active && notice && <span className="studio-muted" role="status">{t(notice)}</span>}
                </div>
                {currentJob?.result?.warnings?.map(w => (
                  <span className="studio-muted" key={w}>{t(w)}</span>
                ))}
              </div>
            )}

            <TimelineStrip
              timeline={timeline}
              scenes={draft.scenes}
              selectedScene={selectedScene}
              clipTime={clipTime}
              playing={playing}
              muted={muted}
              showRendered={showRendered}
              renderedDuration={renderedDuration}
              sourceDuration={sourceDuration}
              cues={effectiveCues}
              originalAudio={draft.original_audio}
              silenceTrim={silenceTrim}
              onTogglePlay={togglePlay}
              onToggleMute={() => setMuted(m => !m)}
              onSeekClipTime={seekClipTime}
              onSelectScene={idx => dispatch({ type: 'SELECT_SCENE', index: idx })}
              onTrimScenes={(nextScenes, coalesceKey) => patch({ scenes: nextScenes }, coalesceKey)}
              onSplitAtPlayhead={splitAtPlayhead}
              onTrimSilences={() => void trimSilences()}
              onUndoSilenceTrim={undoSilenceTrim}
              onAppendScene={() => setPicker('append')}
              onReplaceScene={idx => setPicker(idx)}
              onMoveScene={(idx, delta) => {
                const moved = moveScene(draft, idx, delta)
                dispatch({ type: 'REPLACE_DRAFT', draft: moved, selectedScene: idx + delta })
                setShowRendered(false)
              }}
              onDeleteScene={idx => {
                if (draft.scenes.length <= 1) return
                const nextScenes = draft.scenes.filter((_, i) => i !== idx)
                dispatch({ type: 'REPLACE_DRAFT', draft: { ...draft, scenes: nextScenes }, selectedScene: Math.max(0, idx - 1) })
                setShowRendered(false)
              }}
              onOpenHook={hookStudioOn ? () => {
                setInspectorTab('hook')
                setShowRendered(false)
                seekClipTime(0)
              } : undefined}
            />
          </section>

          <EditorInspector
            projectId={projectId}
            templateEditable={templatesOn}
            hookEnabled={hookStudioOn}
            activeTab={inspectorTab}
            onTabChange={setInspectorTab}
            onPreviewOpening={() => {
              setShowRendered(false)
              seekClipTime(0)
            }}
            onVersionsCreated={refresh}
            draft={draft}
            patch={patch}
            scene={scene}
            currentTime={currentTime}
            cues={cues}
            timeline={timeline}
            onSeekSourceTime={seekSourceTime}
            onShot={setShot}
            framing={framing}
            onAutoFrame={() => void autoFrame()}
            onInstallFraming={() => void installFraming()}
            onPortrait={applyPortrait}
            silenceTrim={silenceTrim}
            onTrimSilences={() => void trimSilences()}
            onUndoSilenceTrim={undoSilenceTrim}
            coverControl={previewUrl && currentJob ? <ExportCoverButton projectId={projectId} job={currentJob} variant={coverVariant} /> : undefined}
            instruction={instruction}
            onInstructionChange={setInstruction}
            onRewrite={() => void rewrite()}
            rewriteBusy={busy === 'rewrite'}
            sourcePreview={sourcePreview}
            playbackError={playbackError}
            showRendered={showRendered}
            onPreparePreview={() => void preparePreview()}
          />
        </div>
      </fieldset>

      {picker !== null && (
        <CandidatePicker
          projectId={projectId}
          mode={picker === 'append' ? 'append' : 'replace'}
          onClose={() => setPicker(null)}
          onChoose={candidate => {
            try {
              const next = applyCandidate(draft, candidate, picker, crypto.randomUUID())
              dispatch({
                type: 'REPLACE_DRAFT',
                draft: next,
                selectedScene: picker === 'append' ? draft.scenes.length : picker,
              })
              setShowRendered(false)
              setPicker(null)
              setNotice('镜头已更新，请保存后重新渲染。换镜头后请核对开头文案是否仍符合画面。')
            } catch (e) {
              setPicker(null)
              setError(t(errorText(e)))
            }
          }}
        />
      )}

      <DraftVariantDialog
        open={showVariant}
        projectId={projectId}
        draft={draft}
        onClose={() => setShowVariant(false)}
        onCreated={created => {
          try { localStorage.removeItem(localKey) } catch { /* The new server draft is already durable. */ }
          navigate(`/project/${projectId}/studio/${created.id}`)
        }}
      />

      <Dialog
        open={!!suggestion}
        onClose={() => setSuggestion(null)}
        title={t('查看文案修改')}
        description={t('确认后应用到当前草稿，镜头与声音保持原设置。')}
        footer={
          <div className="studio-actions">
            <Btn onClick={() => setSuggestion(null)}>{t('保留原稿')}</Btn>
            <Btn variant="cta" onClick={() => {
              if (suggestion) {
                dispatch({ type: 'REPLACE_DRAFT', draft: { ...suggestion, revision: draft.revision } })
                setSuggestion(null)
                setShowRendered(false)
              }
            }}>{t('应用修改')}</Btn>
          </div>
        }
      >
        <p>{suggestion?.title}</p>
        <p>{suggestion?.hook || t('无开头文字')}</p>
      </Dialog>

      <Dialog
        open={showExport}
        className="wb-export-dialog"
        onClose={() => { if (!busy && !nleBusy) { setShowExport(false); setExportMode('mp4') } }}
        title={previewUrl ? t("已导出成片") : t("导出成片")}
        description={previewUrl ? t("当前版本已渲染完成，可直接下载已有成片，或重新渲染新版本。") : t("保存当前修改并渲染；已有输出会保留在导出记录。")}
        footer={effectiveExportMode === 'mp4' ? (
          <div className="studio-actions">
            <Btn disabled={!!busy} onClick={() => setShowExport(false)}>{t('关闭')}</Btn>
            {previewUrl && <Btn loading={busy === 'render' || !!active} disabled={!!active} onClick={render}>{t("重新渲染")}</Btn>}
            {previewUrl && (
              <Btn onClick={() => { setShowExport(false); navigate(studioPublishPreviewPath(projectId, draftId, currentJob!.job_id, coverVariant?.id)) }}>
                {t('发布这版成片')}
              </Btn>
            )}
            {previewUrl
              ? <StudioDownloadLink className="ac-btn ac-btn--cta" projectId={projectId} jobId={currentJob!.job_id} />
              : <Btn variant="cta" loading={busy === 'render' || !!active} disabled={!!active} onClick={render}>{t('确认导出')}</Btn>}
          </div>
        ) : undefined}
      >
        {nleExportOn && (
          <div className="wb-export-mode">
            <Segmented
              value={effectiveExportMode}
              onChange={v => { if (!nleBusy) setExportMode(v) }}
              options={[
                { value: 'mp4', label: t('studio.nle.modeMp4') },
                { value: 'nle', label: t('studio.nle.modeNle') },
              ]}
            />
          </div>
        )}

        {effectiveExportMode === 'mp4' ? (
          <>
            <div className="ac-row studio-export-title"><b>{t('成片')}</b><span title={draft.title}>{draft.title}</span></div>
            <Row label={t('格式')}>MP4 · 30 fps</Row>
            <Row label={t('画幅')}>{draft.aspect === 'portrait' ? '1080 × 1920' : draft.aspect === 'landscape' ? '1920 × 1080' : t('保持原尺寸')}</Row>
            <Row label={t('文字语言')}>{draft.language === 'source' ? t('原语言') : languages.find(l => l.value === draft.language)?.label}</Row>
            <Row label={t('片头标题')}>{draft.hook ? t(titlePresets.find(preset => preset.value === (draft.title_style || 'plain'))?.label ?? '') : t('无开头文字')}</Row>
            <Row label={t('原声')}>{draft.original_audio ? t('保留') : t('已关闭')}</Row>
            <Row label={t("字幕")}>{subtitlesOn?t("字幕压进画面"):t("已关闭")}</Row>
            {showExport && previewUrl && currentJob
              ? <ExportCover key={currentJob.job_id} projectId={projectId} job={currentJob} variant={coverVariant} />
              : <Row label={t('封面')}>{t('导出时自动生成')}</Row>}
            {currentJob?.status === 'completed' && !!currentJob.result?.warnings?.length && (
              <div role="status" className="studio-muted">{currentJob.result.warnings.map(w => <p key={w}>{t(w)}</p>)}</div>
            )}
            {active && <ProgressLine percent={active.percent} />}
            {!previewUrl && <p className="studio-muted">{t('任务在后台继续，关闭面板不会取消渲染。')}</p>}
            {error && <p className="studio-error">{error}</p>}
            {currentJob?.status === 'failed' && <p className="studio-error">{t(currentJob.error || '')}</p>}
          </>
        ) : (
          <NleExportPanel
            projectId={projectId}
            draft={draft}
            subtitlesOn={subtitlesOn}
            cueCount={effectiveCues.length}
            onBeforeExport={saveNow}
            onClose={() => { setShowExport(false); setExportMode('mp4') }}
            onBusyChange={setNleBusy}
          />
        )}
      </Dialog>
    </div>
  )
}
