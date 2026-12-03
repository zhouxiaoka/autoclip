import { useTranslation } from 'react-i18next'
import { getLocale } from '../../i18n'
import StudioDownloadLink from './StudioDownloadLink'
import { Link } from 'react-router-dom'
import { studioPublishPreviewPath } from './outputVariantPublish'
import type { OutputVariant, RenderJob } from './types'
import { Dialog, Icon, ProgressLine } from '../../ui'

export default function ExportHistory({ projectId, jobs, variants, open, onClose }: { projectId: string; jobs: RenderJob[]; variants?: OutputVariant[]; open: boolean; onClose: () => void }) {
  const { t } = useTranslation()
  const locale = getLocale()
  return (
    <Dialog open={open} onClose={onClose} title={t('导出记录')} className="studio-history-dialog">
      {jobs.length === 0 ? <p className="studio-muted">{t('还没有导出记录，选一条成片即可导出。')}</p> : (
        <ul className="studio-history-list" role="list">
          {jobs.map(job => {
            const matched = variants?.find(variant => variant.render_job_id === job.job_id)
            const displayTitle = matched?.post?.title || job.title
            const warnings = job.status === 'completed' ? job.result?.warnings : undefined
            return (
              <li key={job.job_id} className="studio-history-row">
                <div className="studio-history-entry">
                  <span className="studio-history-icon" aria-hidden="true"><Icon.Film size={21} /></span>
                  <div>
                    <b>{displayTitle}</b>
                    <span className="studio-history-meta">
                      V{job.revision} · <time dateTime={job.created_at}>{new Date(job.created_at).toLocaleString(locale)}</time>
                    </span>
                  </div>
                </div>
                {job.status === 'completed' ? (
                  <div className="studio-history-actions">
                    <StudioDownloadLink className="ac-btn studio-history-download" icon={<Icon.Down size={15} />}
                      projectId={projectId} jobId={job.job_id} />
                    <Link className="ac-btn studio-history-publish" to={studioPublishPreviewPath(projectId, job.draft_id, job.job_id, matched?.id)}>
                      <Icon.External size={15} />{t('发布这版成片')}
                    </Link>
                  </div>
                ) : job.status === 'failed' ? (
                  <p className="studio-history-status studio-error">{t(job.error || '')}</p>
                ) : (
                  <div className="studio-history-status">
                    <ProgressLine percent={job.percent} />
                    <span className="studio-muted">{t(job.status === 'queued' ? '排队中' : '正在渲染')} · {job.percent}%</span>
                  </div>
                )}
                {!!warnings?.length && (
                  <div className="studio-history-notes">
                    {warnings.map(warning => <p key={warning}>{t(warning)}</p>)}
                  </div>
                )}
              </li>
            )
          })}
        </ul>
      )}
    </Dialog>
  )
}
