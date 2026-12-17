import { useEffect, useRef, useState, type MutableRefObject } from 'react'
import { socialPublishErrorCode, socialPublishHttpStatus, socialPublishObserved, socialPublishOutcome, socialPublishPlatform } from '../../analytics/studio'
import { workflow } from '../../analytics/observer'
import { t } from '../../i18n'
import { projectApi } from '../../services/api'
import { bilibiliApi, type BilibiliJobView } from '../../publish/bilibiliApi'
import { connectorsApi, type BlueskyPublishJobView, type ZernioPublishJobView } from '../../publish/connectorsApi'
import { buildSchedule, privateExtra, readApiDetail, renderPreset, unsupportedPrivatePlatforms, type PublishVisibility } from '../../publish/uploadPost'
import { uploadPostApi, type PlatformResult, type PublishJobView } from '../../publish/uploadPostApi'
import { type PublishPhase, type SettledOutcome, type Track, settleJob, sleep } from './publishHelpers'

interface UsePublishExecutionOptions {
  projectId: string
  clipId: string
  embedded: boolean
  studioJobId: string | null
  variantTarget: { uploadPost?: string; bilibili?: string }
  runId: MutableRefObject<number>
  targetConfirmed: boolean
  selected: string[]
  bskyConfigured: boolean
  zernioPlatforms: string[]
  user: string
  visibility: PublishVisibility
  when: 'now' | 'later'
  whenValue: string
  tiktokConsent: boolean
  title: string
  description: string
  subtitles: boolean
  titleCard: boolean
  biliTid: number
  setError: (err: string | null) => void
}

export function usePublishExecution({
  projectId,
  clipId,
  embedded,
  studioJobId,
  variantTarget,
  runId,
  targetConfirmed,
  selected,
  bskyConfigured,
  zernioPlatforms,
  user,
  visibility,
  when,
  whenValue,
  tiktokConsent,
  title,
  description,
  subtitles,
  titleCard,
  biliTid,
  setError,
}: UsePublishExecutionOptions) {
  const [savingFile, setSavingFile] = useState(false)
  const [phase, setPhase] = useState<PublishPhase>('idle')
  const [percent, setPercent] = useState(0)
  const [results, setResults] = useState<PlatformResult[]>([])
  const [pendingRecovery, setPendingRecovery] = useState(false)

  const activeTracksRef = useRef<Map<Track['kind'], Track>>(new Map())
  const settledOutcomesRef = useRef<Map<string, SettledOutcome>>(new Map())
  const startupFailuresRef = useRef<PlatformResult[]>([])
  const startupErrorsRef = useRef<string[]>([])

  useEffect(() => {
    activeTracksRef.current.clear()
    settledOutcomesRef.current.clear()
    startupFailuresRef.current = []
    startupErrorsRef.current = []
    setPendingRecovery(false)
    setPhase('idle')
    setResults([])
    setError(null)
  }, [projectId, clipId, embedded, setError])

  const busy = phase === 'running' || phase === 'waiting' || savingFile
  const preset = renderPreset(selected)

  const pollTracks = async (session: number) => {
    const telemetryGeneration = workflow.generation()
    const telemetryEnabled = workflow.active(telemetryGeneration)
    const observed = new Set<string>(settledOutcomesRef.current.keys())
    const deadline = Date.now() + 30 * 60 * 1000
    let waitMs = 2000
    let sawPending = false
    let consecutivePollErrors = 0
    setPendingRecovery(false)
    while (Date.now() < deadline) {
      if (runId.current !== session) return
      await sleep(waitMs)
      if (runId.current !== session) return
      const unresolved = Array.from(activeTracksRef.current.values())
      let pollErr: string | null = null
      for (const track of unresolved) {
        let job: PublishJobView | BilibiliJobView | ZernioPublishJobView | BlueskyPublishJobView
        try {
          job = track.kind === 'upload-post'
            ? await uploadPostApi.job(track.jobId)
            : track.kind === 'zernio'
              ? await connectorsApi.zernioJob(track.jobId)
              : track.kind === 'bluesky'
                ? await connectorsApi.blueskyJob(track.jobId)
                : await bilibiliApi.job(track.jobId)
        } catch (err) {
          if (runId.current !== session) return
          pollErr = readApiDetail(err, t('发布失败'))
          continue
        }
        if (runId.current !== session) return
        const settled = settleJob(job, track.later)
        if (!settled.pending) {
          activeTracksRef.current.delete(track.kind)
          settledOutcomesRef.current.set(track.jobId, {
            failed: settled.failed,
            scheduled: settled.scheduled,
            accepted: settled.accepted,
            results: settled.results,
            error: settled.error,
          })
          if (!observed.has(track.jobId)) {
            observed.add(track.jobId)
            const publishOutcome = socialPublishOutcome(job.status, settled.scheduled, settled.results)
            const publishErrorCode = (publishOutcome === 'error' || publishOutcome === 'partial')
              && typeof socialPublishErrorCode === 'function'
              ? socialPublishErrorCode(job, settled)
              : undefined
            const publishHttpStatus = (publishOutcome === 'error' || publishOutcome === 'partial')
              && typeof socialPublishHttpStatus === 'function'
              ? socialPublishHttpStatus(job, settled)
              : undefined
            const publishPlatform = typeof socialPublishPlatform === 'function'
              ? socialPublishPlatform(job, settled, track.kind)
              : undefined
            if (telemetryEnabled) socialPublishObserved(telemetryGeneration, {
              ...workflow.context(projectId, studioJobId || undefined), source_type: studioJobId ? 'studio' : 'legacy', gateway: track.kind,
              outcome: publishOutcome,
              ...(publishPlatform ? { platform: publishPlatform } : {}),
              ...(publishErrorCode ? { error_code: publishErrorCode } : {}),
              ...(publishHttpStatus ? { http_status: publishHttpStatus } : {}),
            })
          }
        }
      }
      const startupFailures = startupFailuresRef.current
      const startupErrors = startupErrorsRef.current
      let failed = startupFailures.length > 0
      let scheduled = false
      let anyAccepted = false
      let msg = startupErrors[0] || ''
      const merged: PlatformResult[] = [...startupFailures]
      for (const outcome of settledOutcomesRef.current.values()) {
        if (outcome.failed) failed = true
        if (outcome.scheduled) scheduled = true
        if (outcome.accepted || outcome.scheduled || outcome.results.some((r) => r.success || r.fallback_to_inbox)) {
          anyAccepted = true
        }
        if (outcome.error) msg = outcome.error
        merged.push(...outcome.results)
      }
      const stillPending = activeTracksRef.current.size > 0
      setResults(merged)
      if (pollErr && stillPending) {
        consecutivePollErrors += 1
        if (consecutivePollErrors >= 3) {
          setError(pollErr)
          setPendingRecovery(true)
          setPhase(anyAccepted ? 'partial' : 'failed')
          return
        }
        setError(pollErr)
        waitMs = Math.min(waitMs * 2, 10000)
        continue
      }
      consecutivePollErrors = 0
      setError(msg || null)
      if (stillPending) {
        sawPending = true
        setPhase(merged.length ? 'waiting' : 'running')
        setPercent(merged.length ? 72 : 36)
        waitMs = merged.length ? 10000 : 2000
        continue
      }
      setPercent(100)
      setPendingRecovery(false)
      if (failed && !anyAccepted) setPhase('failed')
      else if (failed) setPhase('partial')
      else if (scheduled) setPhase('scheduled')
      else setPhase('done')
      return
    }
    setError(sawPending ? t('已提交，正在等各平台结果') : t('正在渲成片并提交'))
    setPendingRecovery(activeTracksRef.current.size > 0)
    setPhase('partial')
  }

  const checkPendingStatus = async () => {
    if (activeTracksRef.current.size === 0 || busy) return
    const session = runId.current
    setError(null)
    setPhase('waiting')
    await pollTracks(session)
  }

  const publish = async () => {
    if (!targetConfirmed) return
    if (activeTracksRef.current.size > 0) {
      await checkPendingStatus()
      return
    }
    const sendBili = selected.includes('bilibili')
    const sendBskyDirect = selected.includes('bluesky') && bskyConfigured
    const remaining = selected.filter((item) => item !== 'bilibili' && !(item === 'bluesky' && sendBskyDirect))
    const zernioSet = new Set(zernioPlatforms)
    const zernioTargets = remaining.filter((item) => zernioSet.has(item))
    const upTargets = remaining.filter((item) => !zernioSet.has(item))

    if (!sendBili && !sendBskyDirect && !zernioTargets.length && !upTargets.length) {
      setError(t('至少选一个平台'))
      return
    }
    if (visibility === 'private' && (sendBskyDirect || upTargets.includes('bluesky') || zernioTargets.some((p) => p !== 'youtube' && p !== 'tiktok'))) {
      setError(t('publish.connectors.public_only_hint'))
      return
    }
    if (zernioTargets.includes('tiktok') && !tiktokConsent) {
      setError(t('publish.connectors.tiktok_consent_required'))
      return
    }
    if (upTargets.length && !user) {
      setError(t('还没有 profile。到 Upload-Post 创建一个，并连接要发布的账号。'))
      return
    }
    const schedule = buildSchedule(when, whenValue, Intl.DateTimeFormat().resolvedOptions().timeZone, Date.now())
    if (!schedule.ok) {
      setError(schedule.reason === 'empty' ? t('选择发出的时间') : t('时间要晚于现在'))
      return
    }
    if (sendBskyDirect && when === 'later') {
      setError(t('publish.connectors.bsky_no_schedule'))
      return
    }

    const session = runId.current
    const later = when === 'later'
    settledOutcomesRef.current.clear()
    startupFailuresRef.current = []
    startupErrorsRef.current = []
    setPendingRecovery(false)
    setError(null)
    setResults([])
    setPhase('running')
    setPercent(12)
    const recordStartFailure = (failedPlatforms: string[], err: unknown) => {
      const detail = readApiDetail(err, t('发布失败'))
      startupErrorsRef.current.push(detail)
      for (const plat of failedPlatforms) {
        startupFailuresRef.current.push({ platform: plat, success: false, error: detail })
      }
    }
    if (zernioTargets.length && runId.current === session) {
      try {
        const started = await connectorsApi.startZernio(projectId, clipId, {
          platforms: zernioTargets,
          preset: renderPreset(zernioTargets),
          output_variant_id: variantTarget.uploadPost,
          title: title.trim() || undefined,
          description: description.trim() || undefined,
          subtitles,
          title_card: titleCard,
          scheduled_date: schedule.scheduled_date,
          timezone: schedule.timezone,
          visibility,
          tiktok_consent: zernioTargets.includes('tiktok') ? tiktokConsent : false,
        })
        if (runId.current !== session) return
        activeTracksRef.current.set('zernio', { kind: 'zernio', jobId: started.job_id, later })
      } catch (err) {
        if (runId.current !== session) return
        recordStartFailure(zernioTargets, err)
      }
    }
    if (upTargets.length && runId.current === session) {
      if (visibility === 'private' && unsupportedPrivatePlatforms(upTargets).length > 0) {
        setError(t('publish.private_x_blocked'))
        setPhase('failed')
        return
      }
      try {
        const started = await uploadPostApi.start(projectId, clipId, {
          platforms: upTargets,
          user,
          preset: renderPreset(upTargets),
          output_variant_id: variantTarget.uploadPost,
          title: title.trim() || undefined,
          description: description.trim() || undefined,
          subtitles,
          title_card: titleCard,
          scheduled_date: schedule.scheduled_date,
          timezone: schedule.timezone,
          visibility,
          extra: privateExtra(upTargets, visibility),
        })
        if (runId.current !== session) return
        activeTracksRef.current.set('upload-post', { kind: 'upload-post', jobId: started.job_id, later })
      } catch (err) {
        if (runId.current !== session) return
        recordStartFailure(upTargets, err)
      }
    }
    if (sendBskyDirect && runId.current === session) {
      try {
        const started = await connectorsApi.startBluesky(projectId, clipId, {
          preset: renderPreset(['bluesky']),
          output_variant_id: variantTarget.uploadPost,
          title: title.trim() || undefined,
          description: description.trim() || undefined,
          subtitles,
          title_card: titleCard,
          visibility,
        })
        if (runId.current !== session) return
        activeTracksRef.current.set('bluesky', { kind: 'bluesky', jobId: started.job_id, later: false })
      } catch (err) {
        if (runId.current !== session) return
        recordStartFailure(['bluesky'], err)
      }
    }
    if (sendBili && runId.current === session) {
      try {
        const started = await bilibiliApi.start(projectId, clipId, {
          output_variant_id: variantTarget.bilibili,
          title: title.trim() || undefined,
          description: description.trim() || undefined,
          subtitles,
          title_card: titleCard,
          scheduled_date: schedule.scheduled_date,
          timezone: schedule.timezone,
          visibility,
          tid: biliTid,
        })
        if (runId.current !== session) return
        activeTracksRef.current.set('bilibili', { kind: 'bilibili', jobId: started.job_id, later })
      } catch (err) {
        if (runId.current !== session) return
        recordStartFailure(['bilibili'], err)
      }
    }
    if (runId.current !== session) return
    if (activeTracksRef.current.size === 0) {
      setResults([...startupFailuresRef.current])
      setError(startupErrorsRef.current[0] || t('发布失败'))
      setPhase('failed')
      return
    }
    if (startupErrorsRef.current.length) {
      setResults([...startupFailuresRef.current])
      setError(startupErrorsRef.current[0])
    }
    await pollTracks(session)
  }

  const downloadFile = async () => {
    if (savingFile || phase === 'running' || phase === 'waiting') return
    setSavingFile(true)
    setError(null)
    setPercent(8)
    try {
      const started = await projectApi.startClipExport(projectId, clipId, {
        preset,
        subtitles,
        title_card: titleCard,
      })
      for (let i = 0; i < 180; i++) {
        await sleep(1000)
        const job = await projectApi.getExportJob(projectId, started.job_id)
        setPercent(job.percent ?? 20)
        if (job.status === 'completed') {
          await projectApi.downloadExport(projectId, started.job_id)
          setPercent(100)
          return
        }
        if (job.status === 'failed') {
          setError(job.error || t('导出失败'))
          return
        }
      }
      setError(t('导出超时，请稍后在输出目录查看'))
    } catch (err) {
      setError(readApiDetail(err, t('导出失败')))
    } finally {
      setSavingFile(false)
    }
  }

  const summary = phase === 'done'
    ? t('各平台都已完成')
    : phase === 'partial'
      ? t('有的平台没有发出去')
      : phase === 'scheduled'
        ? t('已排期。到点会自动发出，可以关掉应用。')
        : phase === 'waiting'
          ? t('已提交，正在等各平台结果')
          : phase === 'running'
            ? t('正在渲成片并提交')
            : null

  return {
    savingFile,
    phase,
    percent,
    results,
    pendingRecovery,
    hasActiveTracks: activeTracksRef.current.size > 0,
    busy,
    summary,
    publish,
    checkPendingStatus,
    downloadFile,
  }
}
