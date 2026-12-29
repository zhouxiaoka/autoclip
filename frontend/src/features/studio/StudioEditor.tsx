import { useTranslation } from 'react-i18next'
import { t } from '../../i18n'
import { useCallback, useMemo, useReducer, useRef, useState, type CSSProperties } from 'react'
import { useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { Btn, Dialog, ProgressLine, Skeleton } from '../../ui'
import { useWorkspace } from './useWorkspace'
import { errorText, studioApi } from './api'
import type { SilenceTrimState } from './DraftSettingsPanel'
import StudioPublishPreview from './StudioPublishPreview'
import { outputAnalytics } from './outputVariantPublish'
import ExportCover from './ExportCover'
import { Draft, draftDuration } from './types'
import { useFlag } from '../../analytics/flags'
import { effectiveSubtitles } from './subtitleState'
import QuoteRemixPanel from './editor/QuoteRemixPanel'
import { quoteRows } from './editor/quoteRemix'
import { buildTimeline } from './editor/virtualTimeline'
import { editorReducer, initialEditorState } from './editor/editorReducer'
import StudioDraftRedirect from './editor/StudioDraftRedirect'
import { useDraftPersistence } from './editor/useDraftPersistence'
import { useEditorExport } from './editor/useEditorExport'
import { useEditorPlayback } from './editor/useEditorPlayback'
import { useEditorSubtitles } from './editor/useEditorSubtitles'
import { useEditorFraming } from './editor/useEditorFraming'
import EditorTopbar from './editor/EditorTopbar'
import EditorPanelDivider from './editor/EditorPanelDivider'
import EditorStage from './editor/EditorStage'
import TimelineStrip, { ExportTimelineStrip } from './editor/TimelineStrip'
import EditorInspector, { type InspectorTab } from './editor/EditorInspector'
import NleExportPanel from './editor/NleExportPanel'
import './studio.css'
import './editor/editor-workbench.css'

export default function StudioEditor() {
  const { id, draftId } = useParams()
  if (!id) return null
  if (!draftId) return <StudioDraftRedirect projectId={id} />
  return <Editor key={`${id}:${draftId}`} projectId={id} draftId={draftId} />
}

function Editor({ projectId, draftId }: { projectId: string; draftId: string }) {
  useTranslation()
  const navigate = useNavigate()
  const [searchParams, setSearchParams] = useSearchParams()
  const publishJobId = searchParams.get('publish')
  const openedExportId = searchParams.get('export') || undefined
  const templatesOn = useFlag('pkg_templates_v1') === true
  const nleExportOn = useFlag('studio_nle_export_v1') === true
  const variantId = searchParams.get('variant') || undefined
  const { workspace, error: loadError, loading, loaded, refresh } = useWorkspace(projectId)

  const [state, dispatch] = useReducer(editorReducer, initialEditorState)
  const { draft, savedSnapshot, past, future, selectedScene, saveStatus } = state

  const [remixActive, setRemixActive] = useState(false)
  const [inspectorWidth, setInspectorWidth] = useState(372)
  const [inspectorTab, setInspectorTab] = useState<InspectorTab>('frame')
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const [sourceDuration, setSourceDuration] = useState<number>()
  const [sourceSize, setSourceSize] = useState({ width: 1920, height: 1080 })
  const [silenceTrim, setSilenceTrim] = useState<SilenceTrimState>({ busy: false })
  const silenceUndoRef = useRef<Draft['scenes'] | null>(null)

  const timeline = useMemo(() => buildTimeline(draft?.scenes || []), [draft?.scenes])
  const scene = draft?.scenes[selectedScene] || draft?.scenes[0]

  const patch = useCallback((changes: Partial<Draft>, coalesceKey?: string) => {
    dispatch({ type: 'PATCH', changes, coalesceKey })
    setError('')
  }, [])

  const { dirty, draftRef, saveNow } = useDraftPersistence({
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
  })

  const {
    jobs,
    selectedVariant,
    previewJob,
    effectiveTemplate,
    exportOutdated,
    currentJob,
    active,
    coverVariant,
    downloadingMp4,
    showNleModal,
    setShowNleModal,
    nleBusy,
    setNleBusy,
    perform,
    exportAndSaveMp4,
    rerenderForPreview,
    openPublish,
  } = useEditorExport({
    projectId,
    draftId,
    variantId,
    openedExportId,
    workspace,
    draft,
    dirty,
    setBusy,
    setError,
    setSearchParams,
    navigateToPublish: path => navigate(path),
    saveNow,
    refresh,
  })

  const playback = useEditorPlayback({
    projectId,
    draft,
    draftRef,
    timeline,
    selectedScene,
    scene,
    previewJob,
    remixOpen: remixActive,
    loaded,
    publishJobId,
    dispatch,
    saveNow,
    setError,
  })

  const {
    captionPages,
    sourceCues,
    effectiveCues,
    previewCues,
    extendStartToCue,
    extendEndToCue,
    trimFirstCue,
    trimLastCue,
  } = useEditorSubtitles({
    projectId,
    draft,
    sourceSize,
    sourceDuration,
    patch,
    seekSourceTime: playback.seekSourceTime,
  })

  const quotes = useMemo(() => draft && inspectorTab === 'captions'
    ? quoteRows(draft.scenes, effectiveCues) : [], [draft?.scenes, effectiveCues, inspectorTab])

  const { framing, cropping, autoFrame, installFraming, setShot } = useEditorFraming({
    projectId,
    draft,
    draftRef,
    currentTimeRef: playback.currentTimeRef,
    publishJobId,
    patch,
  })

  const handleTrimSilences = useCallback(async () => {
    const current = draftRef.current
    if (!current || silenceTrim.busy) return
    const prevScenes = current.scenes
    setSilenceTrim({ busy: true })
    try {
      const res = await studioApi.trimSilences(projectId, current)
      if (res.removed_count > 0 && Array.isArray(res.scenes) && res.scenes.length > 0) {
        silenceUndoRef.current = prevScenes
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
    }
  }, [draftRef, patch, projectId, silenceTrim.busy])

  const handleUndoSilenceTrim = useCallback(() => {
    const prevScenes = silenceUndoRef.current
    if (!prevScenes) return
    silenceUndoRef.current = null
    patch({ scenes: prevScenes })
    setSilenceTrim({ busy: false })
  }, [patch])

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
        {loading ? (
          <div style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 1fr) 320px', gap: 24, marginTop: 20 }} role="status" aria-busy="true" aria-label={t('加载成片草稿…')}>
            <Skeleton height={440} radius={16} />
            <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
              <Skeleton variant="text" width="60%" height={20} />
              <Skeleton height={110} radius={12} />
              <Skeleton height={180} radius={12} />
            </div>
          </div>
        ) : (
          <div className="ac-empty">
            <b>{t('无法打开草稿')}</b>
            {loadError || t('草稿不存在或已移除')}
            <Btn onClick={refresh}>{t('重试')}</Btn>
          </div>
        )}
      </div>
    )
  }

  const subtitlesOn = effectiveSubtitles(draft)
  const exportBusy = busy === 'render' || !!active || downloadingMp4
  const otherDraftCount = Math.max(0, workspace.drafts.filter(d => d.id !== draft.id).length)

  const handleApplyCaptionStyleToProject = async () => {
    const saved = await saveNow()
    const res = await studioApi.applyCaptionStyle(projectId, {
      source_draft_id: saved.id,
      caption_appearance: saved.caption_appearance ?? {
        font_preset: 'default',
        size_preset: 'medium',
        color_preset: 'classic_white',
        position_preset: 'bottom',
      },
      subtitle_mode: saved.subtitle_mode ?? 'single',
      subtitles: effectiveSubtitles(saved),
      strip_caption_punctuation: Boolean(saved.strip_caption_punctuation),
    })
    refresh()
    return res.updated_count
  }

  return (
    <div className="studio-wb">
      <EditorTopbar
        draft={draft}
        saveStatus={saveStatus}
        canUndo={past.length > 0}
        canRedo={future.length > 0}
        busy={busy}
        exportBusy={exportBusy}
        exportOutdated={exportOutdated}
        nleEnabled={nleExportOn}
        sourcePreviewMode={!playback.showingExport}
        onBackOverview={() => navigate(`/project/${projectId}`)}
        onRenameTitle={nextTitle => patch({ title: nextTitle }, 'title')}
        onUndo={() => dispatch({ type: 'UNDO' })}
        onRedo={() => dispatch({ type: 'REDO' })}
        onSaveNow={() => void perform('save', async () => { await saveNow() })}
        onExportMp4={() => void exportAndSaveMp4()}
        onExportCleanSource={() => void exportAndSaveMp4({ cleanSource: true })}
        onExportNle={() => setShowNleModal(true)}
        onOpenPublish={previewJob ? () => void openPublish() : undefined}
      />

      <fieldset disabled={!!busy} className="studio-fieldset" style={{ flex: '1 1 auto', minHeight: 0, display: 'flex', flexDirection: 'column' }}>
        <div className="studio-wb-body studio-wb-body--2col"
          style={{ '--studio-inspector-width': `${inspectorWidth}px` } as CSSProperties}>
          <section className="studio-wb-center">
            <EditorStage
              projectId={projectId}
              draft={draft}
              scene={scene}
              selectedScene={selectedScene}
              showingExport={playback.showingExport}
              previewJob={previewJob}
              exportOutdated={exportOutdated}
              exportBusy={exportBusy}
              onRerenderExport={() => void rerenderForPreview()}
              sourcePreview={playback.sourcePreview}
              playbackError={playback.playbackError}
              failedExportPreview={playback.failedExportPreview}
              cropping={cropping}
              subtitlesOn={subtitlesOn}
              previewCues={previewCues}
              currentTime={playback.currentTime}
              muted={playback.muted}
              exportMuted={playback.exportMuted}
              sourceSize={sourceSize}
              video={playback.video}
              exportVideo={playback.exportVideo}
              exportPosition={playback.exportPosition}
              pendingExportSeek={playback.pendingExportSeek}
              pendingSeekRef={playback.pendingSeekRef}
              onShowPreview={playback.showPreview}
              onPreparePreview={playback.preparePreview}
              onPreviewStall={playback.onPreviewStall}
              onClearPreviewStall={playback.clearPreviewStall}
              onSetFailedExportPreview={playback.setFailedExportPreview}
              onSetPlaybackError={playback.setPlaybackError}
              onSetPlaying={playback.setPlaying}
              onSetSourceDuration={setSourceDuration}
              onSetSourceSize={setSourceSize}
              onTogglePlay={playback.togglePlay}
              onToggleExportPlay={playback.toggleExportPlay}
              onSeekExport={playback.seekExport}
              onSyncExportPlayback={playback.syncExportPlayback}
              onTimeUpdate={playback.handleTimeUpdate}
              onShot={setShot}
            />

            {(active || loadError || error || currentJob?.status === 'failed') && (
              <div className="studio-wb-banner studio-wb-banner--float">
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

            {playback.showingExport ? <ExportTimelineStrip
              time={playback.exportTime}
              duration={playback.currentExportPlayback?.duration ?? previewJob?.result?.duration ?? 0}
              playing={playback.currentExportPlayback?.playing ?? false}
              muted={playback.exportMuted}
              onTogglePlay={playback.toggleExportPlay}
              onToggleMute={() => playback.setExportMuted(value => !value)}
              onSeek={playback.seekExport}
            /> : <TimelineStrip
              timeline={timeline}
              scenes={draft.scenes}
              selectedScene={selectedScene}
              clipTime={playback.clipTime}
              playing={playback.playing}
              muted={playback.muted}
              sourceDuration={sourceDuration}
              onTogglePlay={playback.togglePlay}
              onPauseForDrag={() => { playback.video.current?.pause() }}
              onToggleMute={() => playback.setMuted(m => !m)}
              onSeekClipTime={playback.seekClipTime}
              onSeekSourceTime={playback.seekSourceTime}
              onSelectScene={idx => dispatch({ type: 'SELECT_SCENE', index: idx })}
              onTrimScenes={(nextScenes, coalesceKey) => patch({ scenes: nextScenes }, coalesceKey)}
              onSplitAtPlayhead={playback.splitAtPlayhead}
              onDeleteScene={idx => {
                if (draft.scenes.length <= 1) return
                const nextScenes = draft.scenes.filter((_, i) => i !== idx)
                dispatch({ type: 'REPLACE_DRAFT', draft: { ...draft, scenes: nextScenes }, selectedScene: Math.max(0, idx - 1) })
              }}
            />}
          </section>

          <EditorPanelDivider width={inspectorWidth} onResize={setInspectorWidth} />
          <EditorInspector
            templateEditable={templatesOn}
            effectiveTemplate={effectiveTemplate}
            activeTab={inspectorTab}
            onTabChange={setInspectorTab}
            getSubtitlePosition={playback.getSubtitlePosition}
            editableTimeline={!playback.showingExport}
            draft={draft}
            patch={patch}
            scene={playback.showingExport ? undefined : scene}
            currentTime={playback.inspectorTime}
            cues={effectiveCues}
            sourceLineLimit={captionPages.line_limit}
            sourceCues={sourceCues}
            onSeekSubtitle={cue => playback.jumpSubtitle(cue, false)}
            onPlaySubtitle={cue => playback.jumpSubtitle(cue, true)}
            onShot={setShot}
            framing={framing}
            onAutoFrame={() => void autoFrame()}
            onInstallFraming={() => void installFraming()}
            silenceTrim={silenceTrim}
            onTrimSilences={() => void handleTrimSilences()}
            onUndoSilenceTrim={handleUndoSilenceTrim}
            coverControl={currentJob?.status === 'completed' ? <ExportCover key={currentJob.job_id} projectId={projectId} job={currentJob} variant={coverVariant} currentTime={playback.inspectorTime} onCoverChanged={refresh} /> : undefined}
            onExportForCover={() => void exportAndSaveMp4()}
            exportBusy={exportBusy}
            onExtendStartToCue={extendStartToCue}
            onExtendEndToCue={extendEndToCue}
            onTrimFirstCue={trimFirstCue}
            onTrimLastCue={trimLastCue}
            canRemix={quotes.length >= 2 || (quotes.length === 1 && otherDraftCount > 0)}
            onRemixModeChange={activeMode => {
              setRemixActive(activeMode)
              if (!activeMode) playback.stopSequence()
            }}
            remixPanel={
              <QuoteRemixPanel
                key={`${draft.id}:${draft.revision}`}
                initial={quotes}
                draft={draft}
                projectId={projectId}
                transcript={effectiveCues}
                sourcePages={captionPages.cues}
                siblings={workspace.drafts.filter(d => d.id !== draft.id && d.language === draft.language)}
                auditionScene={playback.auditionScene}
                onPlaySequence={playback.playSequence}
                onStopAudition={playback.stopSequence}
                onCreate={async (snapshot, copySession) => {
                  const length = t('studio.remix.seconds', { seconds: Number(draftDuration(snapshot).toFixed(3)) })
                  const title = Array.from([t('studio.remix.title'), length, draft.title].join(' · ')).slice(0, 200).join('')
                  const copy = await studioApi.duplicate(projectId, snapshot, title, draft.language, copySession)
                  navigate(`/project/${projectId}/studio/${copy.id}`)
                }}
              />
            }
            otherDraftCount={otherDraftCount}
            onApplyCaptionStyleToProject={handleApplyCaptionStyleToProject}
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
