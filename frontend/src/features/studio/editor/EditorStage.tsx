import { useEffect, useRef, useState, type CSSProperties, type MutableRefObject, type RefObject } from 'react'
import { t } from '../../../i18n'
import { Btn, Segmented } from '../../../ui'
import { studioApi, exportPoster, type SourcePreview } from '../api'
import TitleArtwork from '../TitleArtwork'
import { isArtworkStyle } from '../titlePresets'
import { cueSecondaryText } from '../bilingualSrt'
import { captionAppearancePreviewStyle } from '../captionAppearance'
import { CropPoint, Draft, RenderJob, Scene, SubtitleCue, cropAt, frameModeAt } from '../types'
import { type EditorPreviewMode } from './useEditorPlayback'
import { withoutEndingPunctuation } from './virtualTimeline'

interface EditorStageProps {
  projectId: string
  draft: Draft
  scene?: Scene
  selectedScene: number
  showingExport: boolean
  previewJob?: RenderJob
  exportOutdated?: boolean
  exportBusy?: boolean
  onRerenderExport?: () => void
  sourcePreview: SourcePreview
  playbackError: boolean
  failedExportPreview?: string
  cropping: boolean
  subtitlesOn: boolean
  previewCues: SubtitleCue[]
  currentTime: number
  muted: boolean
  exportMuted: boolean
  sourceSize: { width: number; height: number }
  video: RefObject<HTMLVideoElement>
  exportVideo: RefObject<HTMLVideoElement>
  exportPosition: MutableRefObject<{ jobId: string; time: number } | undefined>
  pendingExportSeek: MutableRefObject<{ jobId: string; time: number; play: boolean } | undefined>
  pendingSeekRef: MutableRefObject<{ sourceTime: number; autoPlay: boolean } | null>
  onShowPreview: (next: EditorPreviewMode) => void
  onPreparePreview: () => Promise<void>
  onPreviewStall: () => void
  onClearPreviewStall: () => void
  onSetFailedExportPreview: (jobId?: string) => void
  onSetPlaybackError: (err: boolean) => void
  onSetPlaying: (playing: boolean) => void
  onSetSourceDuration: (duration: number) => void
  onSetSourceSize: (size: { width: number; height: number }) => void
  onTogglePlay: () => void
  onToggleExportPlay: () => void
  onSeekExport: (time: number, play?: boolean) => void
  onSyncExportPlayback: (v: HTMLVideoElement) => void
  onTimeUpdate: () => void
  onShot: (sceneId: string, changes: Partial<CropPoint>, coalesceKey?: string) => void
}

export default function EditorStage({
  projectId,
  draft,
  scene,
  selectedScene,
  showingExport,
  previewJob,
  exportOutdated = false,
  exportBusy = false,
  onRerenderExport,
  sourcePreview,
  playbackError,
  failedExportPreview,
  cropping,
  subtitlesOn,
  previewCues,
  currentTime,
  muted,
  exportMuted,
  sourceSize,
  video,
  exportVideo,
  exportPosition,
  pendingExportSeek,
  pendingSeekRef,
  onShowPreview,
  onPreparePreview,
  onPreviewStall,
  onClearPreviewStall,
  onSetFailedExportPreview,
  onSetPlaybackError,
  onSetPlaying,
  onSetSourceDuration,
  onSetSourceSize,
  onTogglePlay,
  onToggleExportPlay,
  onSeekExport,
  onSyncExportPlayback,
  onTimeUpdate,
  onShot,
}: EditorStageProps) {
  const [draggingCrop, setDraggingCrop] = useState(false)
  const dragCleanupRef = useRef<(() => void) | null>(null)

  // Ensure any active pointer drag listeners are always removed on unmount.
  useEffect(() => () => {
    dragCleanupRef.current?.()
  }, [])

  const preparingPreview = sourcePreview.status === 'queued' || sourcePreview.status === 'running'
  const artworkStyle = isArtworkStyle(draft.title_style)
  const activeCaptionCues = previewCues.filter(cue => cue.start <= currentTime && currentTime < cue.end)
  const activeCaption = activeCaptionCues
    .map(cue => draft.strip_caption_punctuation ? withoutEndingPunctuation(cue.text) : cue.text)
    .join('\n')
  const activeSecondaryCaption = draft.subtitle_mode === 'bilingual'
    ? activeCaptionCues
      .map(cue => {
        const primary = (draft.strip_caption_punctuation ? withoutEndingPunctuation(cue.text) : cue.text).trim()
        const rawSec = cueSecondaryText(cue)
        const sec = (draft.strip_caption_punctuation ? withoutEndingPunctuation(rawSec) : rawSec).trim()
        return sec && sec !== primary ? sec : ''
      })
      .filter(Boolean)
      .join('\n')
    : ''
  const shotMode = frameModeAt(scene, currentTime)
  const currentCropX = cropAt(scene, currentTime, draft.crop_x ?? 0.5)
  const canDragCrop = cropping && shotMode !== 'fit' && !!scene
  const showPkgTitle = !!draft.packaging && draft.packaging.title_enabled !== false && !!draft.packaging.title_lines?.some(l => l.trim())
  const exportWidth = previewJob?.result?.width || sourceSize.width
  const exportHeight = previewJob?.result?.height || sourceSize.height
  const aspectDims = draft.aspect === 'portrait' ? '9:16 · 1080×1920' : draft.aspect === 'landscape' ? '16:9 · 1920×1080' : `${sourceSize.width}×${sourceSize.height}`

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
      onShot(scene.id, { crop_x: Math.round(next * 100) / 100 }, coalesceKey)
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

  return (
    <>
      <div className="studio-wb-stage-bar">
        <div className="studio-wb-stage-bar-group">
          <Segmented<EditorPreviewMode>
            size="sm"
            ariaLabel={t('studio.workbench.preview_mode')}
            value={showingExport ? 'export' : 'source'}
            options={[
              { value: 'source', label: t('studio.workbench.source_preview') },
              { value: 'export', label: t('studio.workbench.exported_preview'), disabled: !previewJob },
            ]}
            onChange={next => { if (next !== (showingExport ? 'export' : 'source')) onShowPreview(next) }}
          />
          {!showingExport && sourcePreview.status !== 'completed' && (
            <Btn size="sm" disabled={preparingPreview} onClick={() => void onPreparePreview()}>
              {preparingPreview ? t('正在生成兼容预览…') : playbackError ? t('原片无法播放 · 生成兼容预览') : t('生成兼容预览')}
            </Btn>
          )}
          {!showingExport && sourcePreview.status === 'failed' && sourcePreview.error && (
            <span className="studio-muted" role="status">{t(sourcePreview.error)}</span>
          )}
          {showingExport && previewJob?.job_id === failedExportPreview && (
            <span className="studio-muted" role="status">{t('成片暂不可用')}</span>
          )}
        </div>
        <div className="studio-wb-stage-meta ac-mono">
          {showingExport && previewJob
            ? (
              <>
                {`V${previewJob.revision} · ${exportWidth}×${exportHeight}`}
                {exportOutdated && (
                  <span className="studio-wb-stale-chip" data-testid="editor-export-outdated-chip">
                    {t('studio.workbench.outdated_badge')}
                  </span>
                )}
              </>
            )
            : <>{aspectDims}{cropping ? ` · X ${Math.round(currentCropX * 100)}%` : ''}</>}
        </div>
      </div>

      {showingExport && previewJob && exportOutdated && (
        <div className="studio-wb-stale-export-banner" role="status" data-testid="editor-stale-export-banner">
          <span className="studio-wb-stale-export-text">
            {t('studio.workbench.export_preview_outdated')}
          </span>
          {onRerenderExport && (
            <Btn
              size="sm"
              variant="cta"
              disabled={exportBusy}
              data-testid="editor-rerender-stale-preview-btn"
              onClick={onRerenderExport}
            >
              {exportBusy ? t('正在导出…') : t('studio.workbench.rerender_export_preview')}
            </Btn>
          )}
        </div>
      )}

      <div className="studio-wb-stage-area">
        {showingExport && previewJob ? (
          <div className={`studio-wb-video-wrap studio-wb-video-wrap--original${exportHeight > exportWidth ? ' is-original-portrait' : ''}`}
            style={{ aspectRatio: `${exportWidth} / ${exportHeight}`, '--stage-ratio': String(exportWidth / exportHeight) } as CSSProperties}>
            <video
              key={previewJob.job_id}
              ref={exportVideo}
              muted={exportMuted}
              preload="metadata"
              playsInline
              aria-label={t('播放成片')}
              poster={exportPoster(projectId, previewJob)}
              src={studioApi.video(projectId, previewJob.job_id)}
              style={{ objectFit: 'contain' }}
              onClick={onToggleExportPlay}
              onLoadedMetadata={event => {
                const v = event.currentTarget
                const seek = pendingExportSeek.current
                pendingExportSeek.current = undefined
                const savedPos = exportPosition.current
                if (seek && seek.jobId === previewJob.job_id) onSeekExport(seek.time, seek.play)
                else if (savedPos && savedPos.jobId === previewJob.job_id) onSeekExport(savedPos.time)
                else onSyncExportPlayback(v)
              }}
              onTimeUpdate={event => onSyncExportPlayback(event.currentTarget)}
              onPlay={event => onSyncExportPlayback(event.currentTarget)}
              onPause={event => onSyncExportPlayback(event.currentTarget)}
              onEnded={event => onSyncExportPlayback(event.currentTarget)}
              onError={() => onSetFailedExportPreview(previewJob.job_id)}
              onLoadedData={() => onSetFailedExportPreview(undefined)}
            />
          </div>
        ) : (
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
              onPlay={() => onSetPlaying(true)}
              onPause={() => { onSetPlaying(false); onClearPreviewStall() }}
              onWaiting={onPreviewStall}
              onStalled={onPreviewStall}
              onPlaying={onClearPreviewStall}
              onError={() => { onSetPlaybackError(true); onClearPreviewStall() }}
              onLoadedData={() => onSetPlaybackError(false)}
              src={
                sourcePreview.status === 'completed' && sourcePreview.version
                  ? studioApi.compatibleSource(projectId, sourcePreview.version)
                  : studioApi.source(projectId)
              }
              style={{
                objectFit: draft.layout !== 'crop' || shotMode === 'fit' ? 'contain' : 'cover',
                objectPosition: `${currentCropX * 100}% 50%`,
              }}
              onClick={() => { if (!draggingCrop) onTogglePlay() }}
              onLoadedMetadata={() => {
                const v = video.current
                if (!v) return
                onSetSourceDuration(v.duration)
                if (v.videoWidth && v.videoHeight) onSetSourceSize({ width: v.videoWidth, height: v.videoHeight })
                if (pendingSeekRef.current) {
                  v.currentTime = pendingSeekRef.current.sourceTime
                  if (pendingSeekRef.current.autoPlay) void v.play().catch(() => undefined)
                  pendingSeekRef.current = null
                } else if (scene) {
                  v.currentTime = scene.start
                }
              }}
              onTimeUpdate={onTimeUpdate}
            />

            {subtitlesOn && activeCaption && (
              <div
                className={`studio-caption-overlay studio-caption studio-caption--${draft.subtitle_style || 'clean'}${activeSecondaryCaption ? ' studio-caption--bilingual' : ''}`}
                style={captionAppearancePreviewStyle(draft.caption_appearance)}
              >
                <div className="studio-caption-primary">{activeCaption}</div>
                {activeSecondaryCaption && (
                  <div className="studio-caption-secondary">{activeSecondaryCaption}</div>
                )}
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
        )}
      </div>
    </>
  )
}
