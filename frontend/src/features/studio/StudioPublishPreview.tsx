import { useCallback, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { Btn, Icon, fmtDuration } from '../../ui'
import { acToast } from '../../ui/toast'
import { flagAssigned } from '../../analytics/flags'
import { observeStudioDownload, studioDownloadRequested, trackOutputShare, type VariantProperties } from '../../analytics/studio'
import { exportPoster, studioApi } from './api'
import { PublishClip } from '../../pages/PublishClipPage'
import { outputVariantPublishQuery } from './outputVariantPublish'
import { platformLabel } from './platformLabel'
import PublishKit, { postCaption } from './PublishKit'
import { copyText } from './outputShare'
import { isDesktopDownload, revealInFolder, saveStudioExport } from './nativeDownload'
import { launchDomesticPublish } from './domesticLauncher'
import { markOutputTaken } from './overrides'
import type { Draft, OutputVariant, RenderJob } from './types'
import './quick-output.css'

export default function StudioPublishPreview({ projectId, job, draft, variant, analytics, onEdit, onRefresh }: {
  projectId: string; job: RenderJob; draft?: Draft; variant?: OutputVariant; analytics: VariantProperties; onEdit?: () => void; onRefresh: () => void
}) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const [editedPost, setEditedPost] = useState<typeof job.post>()
  const [coverStamp, setCoverStamp] = useState(0)
  const [downloading, setDownloading] = useState(false)
  const [domesticBusy, setDomesticBusy] = useState<string | null>(null)
  const savedVideoPathRef = useRef<{ jobId: string; path: string } | null>(null)
  const coverChanged = useCallback(() => { setCoverStamp(Date.now()); onRefresh() }, [onRefresh])
  const post = editedPost ?? variant?.post ?? job.post ?? { title: job.title, description: draft && job.revision === draft.revision ? draft.hook || '' : '', tags: [] }
  const poster = variant && (variant.cover || coverStamp) ? studioApi.variantCover(projectId, variant.id, coverStamp) : exportPoster(projectId, job, coverStamp)
  const videoAspect = job.result?.width && job.result?.height
    ? (job.result.width > job.result.height ? '16:9' : job.result.width < job.result.height ? '9:16' : '1:1')
    : undefined
  const rawStrategyLabel = variant && variant.strategy_id && variant.strategy_id !== 'original' ? platformLabel(variant.strategy_id) : undefined
  const safeStrategyLabel = rawStrategyLabel && rawStrategyLabel !== t('所选平台') ? rawStrategyLabel : undefined
  const metaSummary = [
    videoAspect,
    fmtDuration(job.result?.duration || 0),
    safeStrategyLabel,
    t('publish.composer.rendered_badge'),
  ].filter(Boolean).join(' · ')

  const handleDownloadMp4 = async () => {
    if (downloading) return
    setDownloading(true)
    try {
      if (isDesktopDownload()) {
        let saved = ''
        await observeStudioDownload(
          async () => { saved = await saveStudioExport(projectId, job.job_id) },
          projectId,
          job.job_id,
          { ...analytics, artifact_type: 'video' },
        )
        if (saved) savedVideoPathRef.current = { jobId: job.job_id, path: saved }
        markOutputTaken(projectId)
        acToast.success({ key: 'composer-dl', content: t('已保存到下载文件夹') })
      } else {
        studioDownloadRequested(projectId, job.job_id, { ...analytics, artifact_type: 'video' })
        const link = document.createElement('a')
        link.href = studioApi.video(projectId, job.job_id, true)
        link.download = ''
        document.body.appendChild(link)
        link.click()
        link.remove()
        markOutputTaken(projectId)
      }
    } catch {
      acToast.error({ key: 'composer-dl', content: t('下载失败，请稍后重试') })
    } finally {
      setDownloading(false)
    }
  }

  const handleDomesticLaunch = async (strategyId: 'douyin' | 'xiaohongshu' | 'wechat_channels' | 'kuaishou') => {
    if (domesticBusy) return
    setDomesticBusy(strategyId)
    try {
      const cached = savedVideoPathRef.current?.jobId === job.job_id ? savedVideoPathRef.current.path : ''
      const result = await launchDomesticPublish({
        strategyId,
        caption: postCaption(post),
        desktop: isDesktopDownload(),
        cachedVideoPath: cached,
        copyCaption: copyText,
        saveVideo: async () => {
          let saved = ''
          await observeStudioDownload(
            async () => { saved = await saveStudioExport(projectId, job.job_id) },
            projectId,
            job.job_id,
            { ...analytics, strategy_id: strategyId, artifact_type: 'video' },
          )
          if (saved) savedVideoPathRef.current = { jobId: job.job_id, path: saved }
          return saved
        },
        revealVideo: revealInFolder,
        downloadInBrowser: () => {
          studioDownloadRequested(projectId, job.job_id, { ...analytics, strategy_id: strategyId, artifact_type: 'video' })
          const link = document.createElement('a')
          link.href = studioApi.video(projectId, job.job_id, true)
          link.download = ''
          document.body.appendChild(link)
          link.click()
          link.remove()
        },
        openCreatorPage: async (url) => {
          const { openExternalLink } = await import('../../utils/externalLinks')
          await openExternalLink(url)
        },
      })
      if (result.savedPath) savedVideoPathRef.current = { jobId: job.job_id, path: result.savedPath }
      markOutputTaken(projectId)
      trackOutputShare(projectId, { share_target: 'creator_launcher', ...analytics })
      const name = platformLabel(strategyId)
      if (result.copied) {
        acToast.success({
          key: 'composer-domestic-launch',
          content: result.mode === 'native'
            ? t('publish.launcher.done_native', { platform: name })
            : t('publish.launcher.done_browser', { platform: name }),
        })
      } else {
        acToast.warning({ key: 'composer-domestic-launch', content: t('publish.launcher.copy_failed', { platform: name }) })
      }
    } catch {
      acToast.error({ key: 'composer-domestic-launch', content: t('publish.launcher.failed') })
    } finally {
      setDomesticBusy(null)
    }
  }

  return (
    <div className="ac-page studio-editor-page studio-composer-page">
      <header className="studio-composer-head">
        <div className="studio-composer-head-left">
          <button type="button" className="studio-composer-back" onClick={() => navigate(`/project/${projectId}`)}>
            <Icon.Back size={13} />
            <span>{t('返回项目')}</span>
          </button>
          <h1 className="studio-composer-title">{t('publish.composer.page_title')}</h1>
          <span className="studio-composer-meta-pill">{metaSummary}</span>
        </div>
        <div className="studio-composer-head-right">
          {onEdit && <Btn size="sm" onClick={onEdit}>{t('预览与修改')}</Btn>}
          <Btn size="sm" loading={downloading} onClick={() => void handleDownloadMp4()}>
            {t('publish.composer.download_mp4')}
          </Btn>
          <Btn size="sm" onClick={() => navigate(`/calendar?project_id=${encodeURIComponent(projectId)}`)}>
            {t('publish.calendar.title')}
          </Btn>
        </div>
      </header>

      <div className="studio-publish-grid studio-publish-grid--split">
        <section className="studio-composer-left-card" aria-label={t('成片')}>
          <div className="studio-composer-video-stage">
            <video
              width={job.result?.width}
              height={job.result?.height}
              controls
              playsInline
              preload="metadata"
              poster={poster}
              src={studioApi.video(projectId, job.job_id)}
              aria-label={t('播放成片')}
            />
            <span className="studio-composer-video-badge" aria-hidden="true">
              <i className="dot" />
              {t('publish.composer.reuse_rendered_hint')}
            </span>
          </div>
          <PublishKit projectId={projectId} job={job} variant={variant} post={post} onPostChange={value => { setEditedPost(value); onRefresh() }}
            coverStamp={coverStamp} onCoverChanged={coverChanged} analytics={analytics}
            onCopied={() => trackOutputShare(projectId, { share_target: 'copy_caption', ...analytics })}
            onCombined={() => { if (flagAssigned('publish_pack_v2')) trackOutputShare(projectId, { share_target: 'copy_and_save', ...analytics }) }}
            onLaunched={() => trackOutputShare(projectId, { share_target: 'creator_launcher', ...analytics })} />
        </section>

        <aside className="studio-publish-panel studio-publish-panel--sticky" aria-label={t('发布工具')}>
          <PublishClip projectId={projectId} clipId={`studio-${job.job_id}`} search={variant ? outputVariantPublishQuery(variant) : ''} preparedPost={post} aspect={videoAspect} onDomesticLaunch={handleDomesticLaunch} domesticBusy={domesticBusy} />
        </aside>
      </div>
    </div>
  )
}
