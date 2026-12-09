import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { t } from '../../i18n'
import { studioApi } from '../studio/api'
import { outputVariantPublishTarget, studioPublishPreviewPath } from '../studio/outputVariantPublish'
import { readApiDetail } from '../../publish/uploadPost'

/** Older history links identify the export without its draft. Resolve them to the same studio workspace. */
export default function StudioPublishLink({ projectId, jobId, search }: { projectId: string; jobId: string; search: string }) {
  const navigate = useNavigate()
  const [error, setError] = useState('')
  useEffect(() => {
    let active = true
    studioApi.get(projectId).then(workspace => {
      if (!active) return
      const job = workspace.jobs.find(item => item.job_id === jobId && item.status === 'completed')
      if (job) navigate(studioPublishPreviewPath(projectId, job.draft_id, jobId, outputVariantPublishTarget(search).uploadPost), { replace: true })
      else setError(t('成片尚未完成或不存在，请返回项目重新导出'))
    }).catch(err => { if (active) setError(readApiDetail(err, t('发布失败'))) })
    return () => { active = false }
  }, [projectId, jobId, search, navigate])
  return (
    <div className="ac-page">
      <button className="ac-back" onClick={() => navigate(`/project/${projectId}`)}>{t('‹ 返回项目')}</button>
      <p role={error ? 'alert' : 'status'}>{error || t('还在处理中')}</p>
    </div>
  )
}
