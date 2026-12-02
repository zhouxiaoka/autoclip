import { t } from '../i18n'
import { useTranslation } from 'react-i18next'
import React, { useState, useEffect } from 'react'
import { useNavigate } from 'react-router-dom'
import { message } from 'antd'
import { Clip } from '../store/useProjectStore'
import EditableTitle from './EditableTitle'
import ClipVideo from './ClipVideo'
import OutputFeedback from '../features/studio/OutputFeedback'
import StudioDownloadLink from '../features/studio/StudioDownloadLink'
import { exportPoster, studioApi } from '../features/studio/api'
import { draftDuration, type Draft, type RenderJob } from '../features/studio/types'
import { studioPublishPreviewPath } from '../features/studio/outputVariantPublish'
import { Btn, Icon, parseTimecode, fmtDuration, fmtClock } from '../ui'
import '../features/studio/quick-output.css'

interface ClipCardProps {
  onEdit?: () => void
  clip: Clip
  draft?: Draft
  completedJob?: RenderJob
  videoUrl?: string
  onDownload: (clipId: string) => void
  projectId?: string
  onClipUpdate?: (clipId: string, updates: Partial<Clip>) => void
}

// Unified VideoCard — identical visual hierarchy & action bar to OutputVariantCard / DraftResultCard,
// synced with the latest edited draft aspect/duration and exported video + cover.
const ClipCard: React.FC<ClipCardProps> = ({ clip, draft, completedJob, videoUrl, onDownload, projectId, onClipUpdate, onEdit }) => {
  useTranslation()
  const navigate = useNavigate()
  const [videoThumbnail, setVideoThumbnail] = useState<string | null>(null)
  const [feedbackOpen, setFeedbackOpen] = useState(false)
  const [feedbackSent, setFeedbackSent] = useState(false)

  const resolvedVideoUrl = completedJob && projectId
    ? studioApi.video(projectId, completedJob.job_id)
    : videoUrl
  const resolvedCoverUrl = completedJob && projectId
    ? exportPoster(projectId, completedJob)
    : undefined

  const openPublish = () => {
    if (!projectId) return
    if (completedJob && draft) {
      navigate(studioPublishPreviewPath(projectId, draft.id, completedJob.job_id))
      return
    }
    navigate(`/project/${projectId}/publish/${clip.id}`)
  }

  // Fallback thumbnail from 1s frame only when no generated cover exists yet.
  useEffect(() => {
    if (!resolvedVideoUrl || resolvedCoverUrl) return
    let cancelled = false
    const video = document.createElement('video')
    video.crossOrigin = 'anonymous'
    video.preload = 'auto'
    video.muted = true
    const draw = () => {
      if (cancelled || !video.videoWidth || !video.videoHeight) return
      const canvas = document.createElement('canvas')
      canvas.width = video.videoWidth
      canvas.height = video.videoHeight
      const ctx = canvas.getContext('2d')
      if (!ctx) return
      try {
        ctx.drawImage(video, 0, 0, canvas.width, canvas.height)
        setVideoThumbnail(canvas.toDataURL('image/jpeg', 0.82))
      } catch { /* ignore tainted canvas */ }
      cleanup()
    }
    const onLoaded = () => {
      if (cancelled) return
      const target = Number.isFinite(video.duration) && video.duration > 0 ? Math.min(1, video.duration / 2) : 0
      if (target > 0) {
        video.addEventListener('seeked', draw, { once: true })
        try { video.currentTime = target } catch { draw() }
      } else {
        draw()
      }
    }
    const cleanup = () => { video.src = ''; video.load() }
    video.addEventListener('loadeddata', onLoaded, { once: true })
    video.addEventListener('error', cleanup, { once: true })
    video.src = resolvedVideoUrl
    return () => { cancelled = true; cleanup() }
  }, [resolvedVideoUrl, resolvedCoverUrl])

  const handleDownload = async () => {
    try {
      await onDownload(clip.id)
    } catch (err) {
      console.error('下载失败:', err)
      message.error(t("下载失败"))
    }
  }

  const clipDurationSec = Math.max(0, parseTimecode(clip.end_time) - parseTimecode(clip.start_time))
  const durationSec = completedJob?.result?.duration ?? (draft ? draftDuration(draft) : clipDurationSec)
  const title = draft?.title || clip.title || clip.generated_title || t("未命名片段")
  const aspectLabel = draft?.aspect === 'portrait'
    ? t('9:16 竖屏')
    : draft?.aspect === 'landscape'
      ? t('16:9 横屏')
      : t('原画幅')
  const metaLine = draft
    ? `${aspectLabel} · ${fmtDuration(durationSec)}`
    : `${aspectLabel} · ${fmtClock(clip.start_time)}–${fmtClock(clip.end_time)}`

  return (
    <article className="ac-card studio-output-card" aria-label={title}>
      <div className="studio-variant-thumb">
        {resolvedVideoUrl ? (
          <ClipVideo
            url={resolvedVideoUrl}
            poster={resolvedCoverUrl || videoThumbnail || undefined}
            className="studio-variant-video"
          />
        ) : (
          <span className="play" aria-hidden="true">▷</span>
        )}
        {durationSec > 0 && <span className="ac-tag ac-tag--tr">{fmtDuration(durationSec)}</span>}
      </div>

      <div className="ac-card-body">
        <h2 className="ac-card-title">
          <EditableTitle
            title={title}
            clipId={clip.id}
            onTitleUpdate={(next) => onClipUpdate?.(clip.id, { title: next })}
            style={{ fontSize: 'inherit', fontWeight: 'inherit', lineHeight: 'inherit', color: 'inherit', width: '100%' }}
          />
        </h2>
        <p className="studio-result-meta">{metaLine}</p>
        <div className="ac-card-foot">
          <div className={`ac-card-actions${onEdit ? ' ac-card-actions--with-edit' : ''}`}>
            {completedJob && projectId ? (
              <StudioDownloadLink
                className="studio-output-download"
                projectId={projectId}
                jobId={completedJob.job_id}
              />
            ) : (
              <Btn size="sm" variant="cta" className="studio-output-download" onClick={handleDownload}>{t("下载")}</Btn>
            )}
            {projectId && <Btn size="sm" onClick={openPublish}>{t("发布")}</Btn>}
            {onEdit && (
              <Btn
                size="sm"
                className="studio-card-edit-btn"
                title={t("编辑")}
                aria-label={`${t("编辑")} · ${title}`}
                onClick={onEdit}
              >
                <Icon.Edit size={14} />
                <span>{t("编辑")}</span>
              </Btn>
            )}
            {projectId && (
              <Btn
                size="sm"
                variant="text"
                className={`studio-card-dislike-btn${feedbackOpen ? ' is-active' : ''}${feedbackSent ? ' is-sent' : ''}`}
                title={t('效果不好？点此反馈')}
                aria-label={`${t('效果不好？点此反馈')} · ${title}`}
                aria-pressed={feedbackOpen}
                onClick={() => setFeedbackOpen(v => !v)}
              >
                <Icon.ThumbsDown size={15} />
              </Btn>
            )}
          </div>
        </div>
        {projectId && feedbackOpen && (
          <OutputFeedback
            projectId={projectId}
            variant={{}}
            trigger="card_dislike"
            onSubmitted={() => setFeedbackSent(true)}
            onDone={() => setFeedbackOpen(false)}
          />
        )}
      </div>
    </article>
  )
}

export default ClipCard
