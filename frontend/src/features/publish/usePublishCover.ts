import { useEffect, useRef, useState } from 'react'
import { t } from '../../i18n'
import { mediaUrl, projectApi } from '../../services/api'
import { coverApi, type CoverView } from '../../publish/coverApi'
import { readApiDetail } from '../../publish/uploadPost'
import { coverPlatform, isNotFound, sleep, translatedCoverHint } from './publishHelpers'

interface UsePublishCoverOptions {
  projectId: string
  clipId: string
  embedded: boolean
  studioJobId: string | null
  loading: boolean
  ready: boolean
  error: string | null
  selected: string[]
  title: string
}

export function usePublishCover({
  projectId,
  clipId,
  embedded,
  studioJobId,
  loading,
  ready,
  error,
  selected,
  title,
}: UsePublishCoverOptions) {
  const [clipTitle, setClipTitle] = useState('')
  const [target, setTarget] = useState<'checking' | 'confirmed' | 'unverified' | 'missing'>('checking')
  const [clipAttempt, setClipAttempt] = useState(0)
  const targetConfirmed = embedded || target === 'confirmed'
  const [cover, setCover] = useState<CoverView | null>(null)
  const [defaultCoverTitle, setDefaultCoverTitle] = useState('')
  const [editedCoverTitle, setEditedCoverTitle] = useState<string>()
  const coverTitle = editedCoverTitle ?? defaultCoverTitle
  const [coverSubtitle = '', setCoverSubtitle] = useState<string>()
  const [coverBadge = '', setCoverBadge] = useState<string>()
  const [coverBusy, setCoverBusy] = useState(false)
  const [coverHint, setCoverHint] = useState<string | null>(null)
  const coverJob = useRef(0)
  const autoCover = useRef(false)

  useEffect(() => {
    return () => { coverJob.current++ }
  }, [projectId, clipId, embedded])

  useEffect(() => {
    if (embedded) return
    let active = true
    const loadTarget = async () => {
      setTarget('checking')
      try {
        const project = await projectApi.getProject(projectId)
        if (!active) return
        let incomplete = !!project.clipsIncomplete
        const clips = project.clips?.length ? project.clips
          : await projectApi.getClips(projectId, () => { incomplete = true })
        if (!active) return
        const clip = clips.find(item => item.id === clipId)
        if (!clip && !incomplete) {
          setTarget('missing')
          return
        }

        let existing: CoverView | undefined
        try {
          existing = await coverApi.get(projectId, clipId, 'bilibili')
        } catch (err) {
          if (!active) return
          if (isNotFound(err, `项目 ${projectId} 没有切片 ${clipId}`)) {
            setTarget('missing')
            return
          }
        }
        if (!active) return
        const hasCover = existing?.ok === true && typeof existing.url === 'string' && !!existing.url
        const targetInMetadata = existing?.platform === 'bilibili' && (hasCover || (existing.ok === false && existing.url === null))
        if (!clip && !targetInMetadata) {
          setTarget('unverified')
          return
        }
        const nextTitle = clip?.generated_title || clip?.title || ''
        setClipTitle(nextTitle)
        setDefaultCoverTitle(existing?.title || nextTitle)
        if (existing && hasCover) {
          setCover(existing)
          const { subtitle, badge } = existing
          if (subtitle) setCoverSubtitle(current => current ?? subtitle)
          if (badge) setCoverBadge(current => current ?? badge)
        }
        setTarget('confirmed')
      } catch (err) {
        if (active) setTarget(isNotFound(err, 'Project not found') ? 'missing' : 'unverified')
      }
    }
    void loadTarget()
    return () => { active = false }
  }, [projectId, clipId, embedded, clipAttempt])

  const generateCover = async (automatic = false) => {
    if (!targetConfirmed || !projectId || !clipId || coverBusy) return
    const session = ++coverJob.current
    setCoverBusy(true)
    setCoverHint(null)
    try {
      const started = await coverApi.start(projectId, clipId, {
        platform: coverPlatform(selected),
        title: automatic ? editedCoverTitle?.trim() : (coverTitle || title).trim() || undefined,
        subtitle: coverSubtitle.trim() || undefined,
        badge: coverBadge.trim() || undefined,
      })
      if (coverJob.current !== session) return
      if ('url' in started && started.url) {
        setCover(started as CoverView)
        if (started.warning) setCoverHint(translatedCoverHint(String(started.warning), started.warning_detail))
        return
      }
      const jobId = (started as { job_id: string }).job_id
      for (let i = 0; i < 90; i++) {
        await sleep(1000)
        if (coverJob.current !== session) return
        const job = await coverApi.job(jobId)
        if (job.status === 'completed' && job.result) {
          setCover(job.result)
          if (job.result.warning) setCoverHint(translatedCoverHint(job.result.warning, job.result.warning_detail))
          return
        }
        if (job.status === 'failed' || job.status === 'cancelled') {
          setCoverHint(t(job.error || '封面生成失败，发布时会用截帧'))
          return
        }
      }
      setCoverHint(t('封面还在生成，发布时会用截帧兜底'))
    } catch (err) {
      setCoverHint(readApiDetail(err, t('封面生成失败，发布时会用截帧')))
    } finally {
      if (coverJob.current === session) setCoverBusy(false)
    }
  }

  useEffect(() => {
    if (!targetConfirmed || studioJobId || loading || !ready || error || cover || coverBusy || autoCover.current) return
    autoCover.current = true
    void generateCover(true)
  }, [targetConfirmed, studioJobId, loading, ready, error, cover, coverBusy])

  const coverImage = cover?.url?.startsWith('/api/v1/') ? mediaUrl(cover.url.slice('/api/v1'.length)) : cover?.url

  return {
    clipTitle,
    target,
    targetConfirmed,
    retryTarget: () => setClipAttempt(n => n + 1),
    cover,
    coverImage,
    coverTitle,
    setEditedCoverTitle,
    coverSubtitle,
    setCoverSubtitle,
    coverBadge,
    setCoverBadge,
    coverBusy,
    coverHint,
    generateCover,
  }
}
