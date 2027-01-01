import { useTranslation } from 'react-i18next'
import { getLocale, t } from '../../i18n'
import { useEffect, useRef, useState } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { Project } from '../../store/useProjectStore'
import { Btn, Section, Dialog, fmtDuration } from '../../ui'
import { studioApi, errorCode, errorText, exportPoster } from './api'
import StudioTranscriptionRecovery, { type RecoveryTrigger } from './StudioTranscriptionRecovery'
import { sourceFailure } from './importReadiness'
import { browserCookieRecovery, stageBrowserCookieRecovery } from './browserCookieRecovery'
import { diagnoseInsteadOfRetry, pageFailureAction, presentedFailure, RECHARGE_LABEL, receiptFailureInfo } from './failureAction'
import { countPreservedResults, presentFailure, resolveFailureCause } from './failurePresentation'
import { openExternalLink } from '../../utils/externalLinks'
import { trackSponsorLinkOpened } from '../../analytics/events'
import { recordRecentFailure } from '../../analytics/feedbackDraft'
import { hasTrackingParam } from '../../analytics/trackingUrl'
import DiagnosePanel from './DiagnosePanel'
import SwitchModelDialog from './SwitchModelDialog'
import { listSwitchModelOptions, usableConnectionCount } from './switchModelOptions'
import { modelSettingsApi, type ModelSettings } from '../settings/modelSettingsApi'
import { forSave } from '../settings/modelSettingsLogic'
import { syncFollowingCover } from '../settings/modelDefaults'
import { displayedProgress, studioRunProgress } from './studioProgress'
import { recordSuccess } from './etaModel'
import { settingsReturnUrl } from './settingsReturn'
import { useWorkspace } from './useWorkspace'
import { Scene, Draft, type OutputVariant, type RenderJob } from './types'
import ExportHistory from './ExportHistory'
import PlanEditDialog from './PlanEditDialog'
import PlanSummary from './PlanSummary'
import DraftResultCard from './DraftResultCard'
import OutputVariantCard from './OutputVariantCard'
import ChromiumMissingBanner from './ChromiumMissingBanner'
import BatchScheduleDrawer from '../publish/BatchScheduleDrawer'
import CompletionScreeningModal from '../share/CompletionScreeningModal'
import type { ScreeningClipItem } from '../share/shareApi'
import { platformLabel } from './platformLabel'
import { flagAssigned, flagEnabled } from '../../analytics/flags'
import { trackLegacyEntry } from '../../analytics/studio'
import { workflow } from '../../analytics/observer'
import { legacyEntrypointsHidden } from './legacyEntrypoints'
import { clearCompletionBadge, subscribeCompletionNotice, type NoticeKind } from './noticeRuntime'
import { noticeCopy } from './completionNotice'
import { dismissMorePlatformBanner, morePlatformBannerSeen, suggestAnotherPlatform } from './platformMemory'
import { followOutputLeave } from './overrides'
import FailureHint from '../diagnostics/FailureHint'
import { nextLiveFailure } from '../diagnostics/failureHintPolicy'

import './studio.css'
import './quick-output.css'

const REPLAY_SOURCE_LABELS: Record<string, string> = {
  obs: 'OBS Studio',
  twitch_archive: 'Twitch',
  twitch_file: 'Twitch',
  youtube_file: 'YouTube',
  kick_file: 'Kick',
  discord_file: 'Discord',
}

function GameplayReview({ projectId, variants, drafts }: { projectId: string; variants: OutputVariant[]; drafts: Draft[] }) {
  const navigate = useNavigate()
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [failedVideo, setFailedVideo] = useState('')
  const playable = variants.filter(variant => variant.status === 'completed' && variant.render_job_id)
  // Group variants by draft so Next/Previous moves between distinct highlight moments
  // instead of making the user watch the same clip once per selected platform.
  const groups: { draftId: string; items: OutputVariant[] }[] = []
  for (const variant of playable) {
    const group = groups.find(item => item.draftId === variant.draft_id)
    if (group) group.items.push(variant)
    else groups.push({ draftId: variant.draft_id, items: [variant] })
  }
  const groupIndex = groups.findIndex(group => group.items.some(item => item.id === selectedId))
  const activeGroup = groups[groupIndex]
  const selected = activeGroup?.items.find(item => item.id === selectedId)
  const draft = selected && drafts.find(item => item.id === selected.draft_id)
  const title = selected?.post?.title || draft?.title || t('精彩高光')
  const sourceScenes = draft?.revision === selected?.draft_revision ? draft?.scenes : undefined
  const choose = (id: string) => {
    setFailedVideo('')
    setSelectedId(id)
  }
  if (!groups.length) return null
  return <>
    <Btn size="sm" onClick={event => {
      event.currentTarget.closest('.studio-results')?.querySelectorAll('video').forEach(video => video.pause())
      choose(groups[0].items[0].id)
    }}>{t('回看游戏高光')}</Btn>
    {selected?.render_job_id && <Dialog open onClose={() => setSelectedId(null)} title={title}
      description={`${groupIndex + 1} / ${groups.length} · ${platformLabel(selected.strategy_id)}`}
      footer={<div className="studio-actions">
        {groups.length > 1 && <>
          <Btn disabled={groupIndex === 0} onClick={() => choose(groups[groupIndex - 1].items[0].id)}>{t('上一个切片')}</Btn>
          <Btn disabled={groupIndex === groups.length - 1} onClick={() => choose(groups[groupIndex + 1].items[0].id)}>{t('下一个切片')}</Btn>
        </>}
        {draft && <Btn onClick={() => navigate(`/project/${projectId}/studio/${draft.id}?variant=${encodeURIComponent(selected.id)}`)}>{t('预览与修改')}</Btn>}
      </div>}>
      {activeGroup && activeGroup.items.length > 1 && <div className="studio-actions" style={{ marginBottom: 8 }}>
        {activeGroup.items.map(variant => <Btn key={variant.id} size="sm" variant={variant.id === selected.id ? 'cta' : undefined}
          onClick={() => choose(variant.id)}>{platformLabel(variant.strategy_id)}</Btn>)}
      </div>}
      <video key={selected.render_job_id} className="studio-source-video" controls playsInline preload="metadata"
        aria-label={title} src={studioApi.video(projectId, selected.render_job_id)} onError={() => setFailedVideo(selected.id)} />
      {failedVideo === selected.id && <p role="alert">{t('这个切片当前播放器无法解码，请下载后用系统播放器打开。')}</p>}
      {!!sourceScenes?.length && <p className="studio-muted">{t('原片')} · {sourceScenes.map(scene => `${fmtDuration(scene.start)}–${fmtDuration(scene.end)}`).join(' / ')}</p>}
    </Dialog>}
  </>
}

const RESCREEN_ANGLES = [
  'sharper_hook',
  'golden_quote',
  'practical_takeaway',
  'different_topic',
  'shorter_punchy',
] as const
type RescreenAngle = (typeof RESCREEN_ANGLES)[number]

export default function StudioResults({ project, onReload }: { project: Project; onCreateCollection?: () => void; onReload: () => void }) {
  useTranslation()
  const navigate = useNavigate()
  const location = useLocation()
  const resumeAfterSettings = new URLSearchParams(location.search || '').get('continue') === '1'
  const {workspace,error,loading,loaded,refresh} = useWorkspace(project.id)
  const [remaking, setRemaking] = useState<{ platforms?: string[] } | null>(null)
  const [repairedJobsByVariant, setRepairedJobsByVariant] = useState<Record<string, RenderJob>>({})
  const [rescreenMenuOpen, setRescreenMenuOpen] = useState(false)
  const [rescreenPrepend, setRescreenPrepend] = useState(false)
  const [history, setHistory] = useState(false)
  const [batchOpen, setBatchOpen] = useState(false)
  const [screeningOpen, setScreeningOpen] = useState(false)
  const [busy,setBusy] = useState('')
  const busyRef = useRef('')
  const [actionError,setActionError] = useState('')
  const [preview,setPreview] = useState<Scene|null>(null)
  const [exporting,setExporting] = useState<Draft|null>(null)
  const [aiSettings, setAiSettings] = useState<ModelSettings | null>(null)
  useEffect(() => {
    let live = true
    modelSettingsApi.get().then(v => { if (live) setAiSettings(v) }).catch(() => { if (live) setAiSettings(null) })
    return () => { live = false }
  }, [])
  const goal = project.settings?.creative?.goal || project.processing_config?.creative?.goal || 'content'
  const visual = goal !== 'content'
  const sourceDuration=workspace.plan?.source_duration ?? workspace.analysis?.coverage?.duration
  const managed = visual || !!project.settings?.smart_import || !!project.processing_config?.smart_import
  const automatic = !!workspace.generation?.auto_start
  const variants = workspace.output_variants || []
  const variantDraftIds = new Set(variants.map(v => v.draft_id).filter(Boolean))
  const shortHighlightsOnly = workspace.generation?.status === 'partial'
    && workspace.generation?.error_code === 'validation'
    && (workspace.generation?.completed_variant_count ?? 0) === 0
    && (workspace.drafts.length > 0 || workspace.events.length > 0)
  const standaloneDrafts = (!automatic || variants.length === 0 || shortHighlightsOnly)
    ? workspace.drafts.filter(d => !variantDraftIds.has(d.id))
    : []
  const showDraftList = standaloneDrafts.length > 0 || (!automatic && variants.length > 0)
  const visibleStandaloneDrafts = showDraftList ? standaloneDrafts : []
  const completedExportCount = (workspace.jobs || []).filter(j => j.status === 'completed').length
  const resultCount = variants.length > 0
    ? (automatic && !shortHighlightsOnly ? variants.length : variants.length + standaloneDrafts.length)
    : standaloneDrafts.length
  const sourceCount = workspace.events.length
  const hideLegacy = legacyEntrypointsHidden(flagEnabled('hide_legacy_entrypoints'), managed || automatic)
  const noteLegacy = (action: 'plan_adjust' | 'export_confirm') => trackLegacyEntry({ legacy_action: action }, flagAssigned('hide_legacy_entrypoints'))
  const taskFailed = workspace.analysis?.status === 'failed' || workspace.generation?.status === 'failed'
  const seenStatus = useRef<Record<string, string>>({})
  const [liveFailure, setLiveFailure] = useState(false)
  useEffect(() => {
    const step = nextLiveFailure(seenStatus.current, [{ id: project.id, status: taskFailed ? 'failed' : 'running' }])
    seenStatus.current = step.previous
    if (step.failed) setLiveFailure(true)
  }, [project.id, taskFailed])
  const failedCode = workspace.analysis?.error_code || workspace.generation?.error_code
  const failedStage = workspace.analysis?.failure_stage || workspace.analysis?.phase || undefined
  useEffect(() => {
    if (taskFailed && failedCode) recordRecentFailure(failedCode, failedStage)
  }, [taskFailed, failedCode, failedStage])
  const sourceUnusable = workspace.analysis?.status === 'failed' && sourceFailure(failedCode)
  const cookieRecovery = workspace.analysis?.status === 'failed' && browserCookieRecovery(failedCode, workspace.analysis?.error)
  // the generation status covers this round only; earlier rounds' failures stay listed (count from settle)
  const notRedone = workspace.generation?.not_redone_failed_count || 0
  const attemptId = workspace.generation?.attempt_id
  const fallbackCount = workspace.attempts?.find(receipt => receipt.attempt_id === attemptId)?.summary?.packaging_fallback_count
  const incompletePackaging = (workspace.generation?.status === 'completed' || workspace.generation?.status === 'partial') &&
    (attemptId ? typeof fallbackCount === 'number' && fallbackCount > 0 : workspace.output_variants?.some(variant =>
      variant.status === 'completed' && workspace.drafts.some(draft =>
        draft.id === variant.draft_id && draft.revision === variant.draft_revision && draft.packaging?.fallback)))
  const outputStatus = workspace.generation?.status === 'completed' && notRedone > 0 ? t('本次重跑已完成，之前还有 {{count}} 条未完成版本可重试。', { count: notRedone })
    : workspace.generation?.status === 'completed' ? t(incompletePackaging ? '已导出 · 可下载' : '已按所选平台生成可发布成片。')
    : shortHighlightsOnly ? t('只找到适合作为素材的短高光，已保存在下方片段列表中，可继续剪辑。')
    : workspace.generation?.status === 'partial' ? t('部分成片已完成，未完成版本可稍后重试。')
      : workspace.generation?.status === 'failed' ? t(sourceUnusable ? '这个素材无法使用' : '这次制作未完成') : t('AI 正在按所选平台制作成片。')
  const generationDescription = incompletePackaging ? `${outputStatus} ${t('部分包装未完整生成，详情见下方成片。')}` : outputStatus
  const variantDraft = (draftId: string) => workspace.drafts.find(draft => draft.id === draftId)
  const variantJob = (jobId?: string) => workspace.jobs.find(job => job.job_id === jobId)
  const latest = useRef(workspace)
  latest.current = workspace
  const [doneNote, setDoneNote] = useState<NoticeKind | null>(null)
  useEffect(() => subscribeCompletionNotice((key, kind) => {
    if (key === project.id) setDoneNote(kind)
  }), [project.id])
  useEffect(() => {
    const clear = () => { if (document.visibilityState === 'visible') void clearCompletionBadge() }
    window.addEventListener('focus', clear)
    document.addEventListener('visibilitychange', clear)
    const stopLeave = followOutputLeave(project.id, () => {
      const current = latest.current
      return {
        createdAt: current.generation?.created_at,
        status: current.generation?.status,
        completed: (current.output_variants || []).filter(item => item.status === 'completed').length,
      }
    })
    return () => {
      window.removeEventListener('focus', clear)
      document.removeEventListener('visibilitychange', clear)
      stopLeave()
    }
  }, [project.id])
  // A retry whose response was lost is still watched: the open generation attempt on the snapshot is the source.
  useEffect(()=>{workflow.adoptOpenAttempt(project.id, workspace)},[project.id, workspace.attempts])
  useEffect(() => {
    const status = workspace.analysis?.status
    if (status === 'awaiting_confirmation' || (status && status !== 'running' && project.status !== 'completed')) onReload()
  }, [workspace.analysis?.status])
  const [asrRecovery, setAsrRecovery] = useState<RecoveryTrigger | null>(null)
  const isAsrRecoveryCode = (code?: string | null) => !!code && [
    'whisper_not_installed',
    'whisper_install_failed',
    'whisper_model_missing',
    'whisper_model_failed',
    'whisper_installing',
    'whisper_model_downloading',
  ].includes(code)
  const openAsrRecovery = (code: string, fresh?: boolean) => setAsrRecovery(prev => ({ code, seq: (prev?.seq || 0) + 1, fresh }))
  const act = async (key: string, fn:()=>Promise<void>, opts?: { fresh?: boolean }) => {
    if (busyRef.current) return
    busyRef.current = key
    setBusy(key);setActionError('');try{await fn();refresh()}catch(e){
      const detail = (e as { response?: { data?: { detail?: { code?: string } } } })?.response?.data?.detail
      const code = typeof detail?.code === 'string' ? detail.code : null
      if (isAsrRecoveryCode(code)) openAsrRecovery(code as string, opts?.fresh)
      else setActionError(t(errorText(e)))
    }finally{busyRef.current = '';setBusy('')}
  }
  const [progressNow, setProgressNow] = useState(() => Date.now())
  const progressRun = workspace.analysis?.status === 'running' || workspace.jobs.some(job => job.status === 'queued' || job.status === 'running')
  useEffect(() => {
    if (!progressRun) return
    const timer = window.setInterval(() => setProgressNow(Date.now()), 1000)
    return () => window.clearInterval(timer)
  }, [progressRun])
  const progressFloor = useRef(0)
  const progressKey = `${project.id}:${workspace.analysis?.run_id || ''}:${workspace.analysis?.status || ''}`
  const progressKeySeen = useRef(progressKey)
  if (progressKeySeen.current !== progressKey) {
    progressKeySeen.current = progressKey
    progressFloor.current = 0
  }
  const progressRaw = studioRunProgress({
    analysis: workspace.analysis,
    generation: workspace.generation,
    jobs: workspace.jobs,
    source_duration_sec: typeof sourceDuration === 'number' ? sourceDuration : null,
    concurrency: 1,
  }, progressNow)
  const progressShown = progressRaw && displayedProgress(progressRaw, progressFloor.current)
  if (progressShown) progressFloor.current = progressShown.floor
  const progress = progressShown?.view ?? null
  const etaPosted = useRef('')
  useEffect(() => {
    const initial = progress?.etaInitialMin
    const attempt = workspace.generation?.attempt_id || workspace.analysis?.run_id || ''
    if (!initial || !attempt || etaPosted.current === attempt) return
    etaPosted.current = attempt
    void studioApi.reportEta(project.id, initial).catch(() => undefined)
  }, [progress?.etaInitialMin, workspace.generation?.attempt_id, workspace.analysis?.run_id, project.id])
  const observedActiveRun = useRef(false)
  useEffect(() => {
    const status = workspace.generation?.status
    if (status === 'screening' || status === 'production' || status === 'rendering' || workspace.analysis?.status === 'running') {
      observedActiveRun.current = true
      return
    }
    if (!observedActiveRun.current) return
    if (status !== 'completed' && status !== 'partial') return
    const provider = workspace.generation?.provider || workspace.analysis?.provider
    const sourceMin = typeof sourceDuration === 'number' && sourceDuration > 0 ? sourceDuration / 60 : 0
    const started = workspace.generation?.created_at || workspace.analysis?.created_at
    const stamp = workspace.generation?.attempt_id || started || ''
    if (!provider || !(sourceMin > 0) || !started || !stamp) return
    const storageKey = `autoclip.eta.recorded.${project.id}`
    try { if (sessionStorage.getItem(storageKey) === stamp) return } catch { /* ignore */ }
    const elapsed = Math.max(0, (Date.now() - Date.parse(started)) / 1000)
    if (!(elapsed > 0)) return
    try { sessionStorage.setItem(storageKey, stamp) } catch { /* ignore */ }
    recordSuccess({ provider, source_min: sourceMin, elapsed_sec: elapsed })
  }, [workspace.generation?.status, workspace.generation?.attempt_id, workspace.generation?.provider, workspace.generation?.created_at, workspace.analysis?.status, workspace.analysis?.provider, workspace.analysis?.created_at, sourceDuration, project.id])

  const billable = Math.max(workspace.analysis?.billable_calls_before_failure || 0, workspace.generation?.billable_calls_before_failure || 0)
  const switchOptions = listSwitchModelOptions(aiSettings, {
    connectionId: aiSettings?.analysis?.connection_id,
    model: aiSettings?.analysis?.model,
  })
  const [diagnoseOpen, setDiagnoseOpen] = useState(false)
  const [switchOpen, setSwitchOpen] = useState(false)
  const receiptCause = receiptFailureInfo(workspace.attempts, workspace.analysis?.run_id)
  const resolvedCause = resolveFailureCause({
    analysis: workspace.analysis,
    generation: workspace.generation,
    receipt: receiptCause,
  })
  const completedVariants = (workspace.output_variants || []).filter(item => item.status === 'completed')
  const failedVariants = (workspace.output_variants || []).filter(item => item.status === 'failed')
  const canResumeFailedVariants = failedVariants.length > 0 && !progressRun
  const representedJobs = new Set(completedVariants.map(item => item.render_job_id).filter(Boolean))
  const preservedCount = countPreservedResults({
    drafts: workspace.drafts?.length,
    completedVariants: completedVariants.length,
    clips: project.clips?.length,
    collections: project.collections?.length,
    completedJobs: (workspace.jobs || []).filter(job => job.status === 'completed' && !representedJobs.has(job.job_id)).length,
  })
  const presented = presentFailure({
    ...resolvedCause,
    error: resolvedCause.error || workspace.analysis?.error,
    preservedCount,
    connectionCount: usableConnectionCount(aiSettings),
  })
  const detailView = resumeAfterSettings && presented.primary && (presented.primary.id === 'settings' || presented.primary.id === 'quota_check' || presented.primary.id === 'install_transcription')
    ? { ...presented, primary: { id: 'retry_production' as const, label: '重试制作' } }
    : presented
  const activeAnalysisConnection = aiSettings?.connections?.find(c => c.id === aiSettings?.analysis?.connection_id)
  const genHost = (workspace.generation as { base_url_host?: string } | undefined)?.base_url_host
  const analysisHost = (workspace.analysis as { base_url_host?: string } | undefined)?.base_url_host
  const failureInfo = {
    ...resolvedCause,
    error: resolvedCause.error || workspace.analysis?.error,
    base_url_host: genHost || analysisHost || activeAnalysisConnection?.base_url || null,
  }
  const failureBilling = presentedFailure(failureInfo, detailView.reason).billing
  const rawFailureAction = pageFailureAction(failureInfo)
  const rechargeUrl = preservedCount === 0 && detailView.primary?.id === 'quota_check' && rawFailureAction.kind === 'recharge' && /^https?:\/\//i.test(rawFailureAction.destination || '')
    ? (rawFailureAction.destination as string)
    : ''
  const rechargeLabel = (() => {
    if (rawFailureAction.kind === 'recharge' && rawFailureAction.sponsor && rawFailureAction.displayName) {
      const translated = t('quota.recharge_provider', { name: rawFailureAction.displayName })
      return translated === 'quota.recharge_provider' ? (rawFailureAction.label || RECHARGE_LABEL) : translated
    }
    return t(rawFailureAction.kind === 'recharge' ? (rawFailureAction.label || RECHARGE_LABEL) : RECHARGE_LABEL)
  })()
  const showSponsorRechargeHint = Boolean(rechargeUrl && rawFailureAction.kind === 'recharge' && rawFailureAction.sponsor)
  const isRetryPrimary = preservedCount === 0 && (detailView.primary?.id === 'retry' || detailView.primary?.id === 'retry_production')
  const resumePoint = isRetryPrimary && workspace.resume_point?.point && workspace.resume_point.point !== 'none'
    ? workspace.resume_point
    : null
  const escalateDiagnose = isRetryPrimary && diagnoseInsteadOfRetry(workspace.generation?.repeat_failure)
  const switchModelAndRetry = async (choice: { connectionId: string; model: string }) => {
    if (!aiSettings) return
    const saved = await modelSettingsApi.save(forSave(syncFollowingCover(aiSettings, {
      ...aiSettings,
      analysis: {
        connection_id: choice.connectionId,
        model: choice.model,
        capability: aiSettings.analysis?.capability || 'auto',
        model_source: 'user',
      },
    })), forSave(aiSettings))
    setAiSettings(saved)
    await studioApi.retry(project.id, { retry_kind: 'switch_model' })
  }
  const genDone = workspace.generation?.status === 'completed' || workspace.generation?.status === 'partial'
  const [bannerDismissed, setBannerDismissed] = useState(false)
  const showMorePlatform = automatic && genDone && !bannerDismissed && !morePlatformBannerSeen()
  const usedFirstWindow = Boolean(workspace.plan?.overrides?.source_window)
  const [showFullImportTip, setShowFullImportTip] = useState(() => genDone && usedFirstWindow)
  useEffect(() => {
    if (!genDone) return
    if (usedFirstWindow) setShowFullImportTip(true)
  }, [genDone, workspace.generation?.status, usedFirstWindow])
  const alreadyPlatforms = [...new Set([...(workspace.generation?.requested_platforms || []), ...variants.map(v => v.strategy_id)])]
  const morePlatformId = suggestAnotherPlatform(getLocale(), alreadyPlatforms)
  const morePlatformLabel = morePlatformId === 'xiaohongshu' ? t('小红书')
    : morePlatformId === 'youtube_shorts' ? 'Shorts'
    : platformLabel(morePlatformId)
  const openRemake = (platforms?: string[]) => {
    dismissMorePlatformBanner()
    setBannerDismissed(true)
    setRemaking({ platforms })
  }
  const canRemake = loaded && workspace.analysis?.status !== 'awaiting_confirmation'
    && (automatic ? genDone : (managed && (!hideLegacy || variants.length > 0)))
  const canRescreen = loaded && !taskFailed && workspace.analysis?.status !== 'awaiting_confirmation'
    && (variants.length > 0 || workspace.drafts.length > 0)
  const rescreening = busy === 'rescreen' || workspace.analysis?.status === 'running'
  const handleRescreen = async (angleHint?: RescreenAngle) => {
    setRescreenMenuOpen(false)
    if (busyRef.current || workspace.analysis?.status === 'running') return
    busyRef.current = 'rescreen'
    setBusy('rescreen')
    setActionError('')
    try {
      await studioApi.rescreen(project.id, angleHint ? { angle_hint: angleHint } : {})
      setRescreenPrepend(true)
      refresh()
    } catch (e) {
      const code = errorCode(e)
      setActionError(code === 'transcript_missing' ? t('studio.rescreen.transcript_missing') : t(errorText(e)))
    } finally {
      busyRef.current = ''
      setBusy('')
    }
  }
  const variantScreeningClips: ScreeningClipItem[] = variants
    .filter(v => v.status === 'completed' && v.render_job_id)
    .map((v, idx) => {
      const draft = variantDraft(v.draft_id)
      const job = variantJob(v.render_job_id)
      const scenes = draft?.scenes || []
      const startSec = scenes.length > 0 ? scenes[0].start : 0
      const endSec = scenes.length > 0 ? scenes[scenes.length - 1].end : startSec + (job?.result?.duration || 0)
      const durationSec = job?.result?.duration || Math.max(0, endSec - startSec)
      return {
        id: v.id,
        index: idx + 1,
        title: v.post?.title || draft?.title || project.name,
        videoUrl: typeof studioApi?.video === 'function' ? studioApi.video(project.id, v.render_job_id!) : '',
        coverUrl: job && typeof exportPoster === 'function' ? exportPoster(project.id, job) : undefined,
        startSec,
        endSec,
        durationSec,
        templateId: draft?.packaging?.template || workspace.generation?.recommended_template || 'editorial',
        strategyId: v.strategy_id,
        draftId: v.draft_id,
        recommended: idx === 0,
      }
    })
  const screeningClips: ScreeningClipItem[] = variantScreeningClips.length > 0
    ? variantScreeningClips
    : (workspace.jobs || [])
        .filter(job => job.status === 'completed' && job.job_id)
        .map((job, idx) => {
          const draft = variantDraft(job.draft_id)
          const scenes = draft?.scenes || []
          const startSec = scenes.length > 0 ? scenes[0].start : 0
          const endSec = scenes.length > 0 ? scenes[scenes.length - 1].end : startSec + (job.result?.duration || 0)
          const durationSec = job.result?.duration || Math.max(0, endSec - startSec)
          return {
            id: job.job_id,
            index: idx + 1,
            title: job.post?.title || job.title || draft?.title || project.name,
            videoUrl: typeof studioApi?.video === 'function' ? studioApi.video(project.id, job.job_id) : '',
            coverUrl: typeof exportPoster === 'function' ? exportPoster(project.id, job) : undefined,
            startSec,
            endSec,
            durationSec,
            templateId: job.html_template || job.requested_template || draft?.packaging?.template || workspace.generation?.recommended_template || 'editorial',
            draftId: job.draft_id,
            recommended: idx === 0,
          }
        })
  return <div className="studio-results">
    <FailureHint active={liveFailure} project={project} />
    {doneNote && <p className="studio-done-note ac-results-mist" role="status">{t(noticeCopy(doneNote))}</p>}
    {showFullImportTip && genDone && usedFirstWindow && <div className="studio-more-platform ac-results-mist" role="status" data-testid="t2-full-import-tip">
      <p className="studio-muted">{t('配置没问题，可以重新导入全片')}</p>
      <div className="studio-actions">
        <Btn size="sm" variant="cta" onClick={() => { setShowFullImportTip(false); navigate('/') }}>{t('重新导入全片')}</Btn>
        <Btn size="sm" variant="text" onClick={() => setShowFullImportTip(false)}>{t('知道了')}</Btn>
      </div>
    </div>}
    {remaking && <PlanEditDialog remake projectId={project.id} plan={workspace.plan}
      initialPlatforms={remaking.platforms} existingPlatforms={alreadyPlatforms}
      onClose={() => setRemaking(null)}
      onSubmitted={() => { setRemaking(null); refresh() }} />}
    {(managed || !!workspace.plan) && !automatic && workspace.analysis?.status === 'awaiting_confirmation' && workspace.plan &&
      <PlanSummary key={workspace.plan.id} projectId={project.id} plan={workspace.plan} remake
        status={workspace.analysis.status} onChanged={refresh} />}
    {automatic && workspace.generation?.skipped?.map(item=><p key={item.strategy_id} className="studio-output-hint">{t('未生成 {{platform}}：{{reason}}', { platform: platformLabel(item.strategy_id), reason: t(item.reason) })}</p>)}
    {!(workspace.analysis?.status==='awaiting_confirmation' && !variants.length && !workspace.drafts.length && !project.clips?.length && !project.collections?.length) && <Section title={t("剪辑与成片")} count={project.clipsIncomplete && !automatic && !showDraftList ? undefined : resultCount} description={[REPLAY_SOURCE_LABELS[workspace.import_source || (workspace.material_origin === 'obs' ? 'obs' : '')], automatic ? ((incompletePackaging || shortHighlightsOnly || (workspace.generation?.status === 'completed' && (workspace.generation?.not_redone_failed_count ?? 0) > 0)) ? generationDescription : undefined) : showDraftList ? (sourceDuration != null ? t('原素材 {{duration}}', { duration: fmtDuration(sourceDuration) }) : undefined) : undefined].filter(Boolean).join(' · ') || undefined} right={<div className="studio-actions">
        {automatic && workspace.plan?.content_type === 'gameplay' && <GameplayReview key={project.id} projectId={project.id} variants={variants} drafts={workspace.drafts} />}
        {screeningClips.length > 0 && <Btn size="sm" onClick={() => setScreeningOpen(true)}>{t('share.v4.open_screening_room')}</Btn>}
        {variants.some(v => v.status === 'completed' && v.render_job_id) && <Btn size="sm" onClick={() => setBatchOpen(true)}>{t('publish.batch.open_btn')}</Btn>}
        {canRescreen && (
          <div
            className="studio-rescreen-split"
            onBlur={event => {
              if (!event.currentTarget.contains(event.relatedTarget)) setRescreenMenuOpen(false)
            }}
            onKeyDown={event => {
              if (event.key === 'Escape') setRescreenMenuOpen(false)
            }}
          >
            <Btn
              size="sm"
              data-testid="studio-rescreen-btn"
              disabled={rescreening || !!busy || loading}
              loading={busy === 'rescreen'}
              onClick={() => void handleRescreen()}
            >
              {rescreening ? t('studio.rescreen.running') : t('studio.rescreen.button')}
            </Btn>
            <button
              type="button"
              className="studio-rescreen-caret"
              aria-label={t('studio.rescreen.angle_menu')}
              aria-expanded={rescreenMenuOpen}
              data-testid="studio-rescreen-angle-toggle"
              disabled={rescreening || !!busy || loading}
              onClick={() => setRescreenMenuOpen(v => !v)}
            >
              <svg width="12" height="12" viewBox="0 0 16 16" fill="none" aria-hidden="true">
                <path d="M4.5 6.25L8 9.75l3.5-3.5" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
              </svg>
            </button>
            {rescreenMenuOpen && (
              <div className="studio-rescreen-menu" role="menu" data-testid="studio-rescreen-angles">
                {RESCREEN_ANGLES.map(angle => (
                  <button
                    key={angle}
                    type="button"
                    role="menuitem"
                    className="studio-rescreen-menu-item"
                    data-testid={`studio-rescreen-angle-${angle}`}
                    onClick={() => void handleRescreen(angle)}
                  >
                    {t(`studio.rescreen.angle.${angle}`)}
                  </button>
                ))}
              </div>
            )}
          </div>
        )}
        {canRemake && <Btn size="sm" disabled={loading || workspace.analysis?.status === 'running'} onClick={() => openRemake(alreadyPlatforms.length ? alreadyPlatforms : [morePlatformId])}>{t('重做')}</Btn>}
        {!automatic && completedExportCount > 0 && <Btn size="sm" onClick={()=>setHistory(true)}>{t("导出记录")} <span className="ac-mono">{completedExportCount}</span></Btn>}</div>}>
      {progress && <div className="ac-empty studio-processing ac-results-mist">
        <div className="studio-progress" role="progressbar" aria-busy={progress.indeterminate || undefined} aria-valuenow={progress.indeterminate ? undefined : progress.percent} aria-valuemin={progress.indeterminate ? undefined : 0} aria-valuemax={progress.indeterminate ? undefined : 100} aria-valuetext={t(progress.label)}>
          <div className="studio-progress-track"><div className={`studio-progress-fill${progress.indeterminate ? ' studio-progress-fill--busy' : ''}`} style={progress.indeterminate ? undefined : { width: `${progress.percent}%` }} /></div>
          <div className="studio-progress-meta"><span>{t(progress.label)}</span>{!progress.indeterminate && <span className="ac-mono">{progress.percent}%</span>}</div>
        </div>
        {(() => {
          const validElapsed = progress.elapsedMinutes != null && progress.elapsedMinutes <= 180
          const line = [
            !validElapsed ? '' : progress.elapsedMinutes! < 1 ? t('已进行不到 1 分钟') : t('已进行约 {{minutes}} 分钟', { minutes: progress.elapsedMinutes }),
            validElapsed && !progress.etaOverrun && progress.etaMin != null ? t('预计还需约 {{minutes}} 分钟', { minutes: progress.etaMin }) : '',
          ].filter(Boolean).join(' · ')
          return line ? <p className="studio-muted">{line}</p> : null
        })()}
        {workspace.analysis?.phase==='screening'&&!automatic ? t("识别完成后，请确认要制作的类型；现在还不会开始剪辑。") : null}
        <div className="studio-actions" style={{ marginTop: 8 }}>
          <Btn size="sm" variant="text" disabled={!!busy} loading={busy === 'cancel-project'} onClick={() => void act('cancel-project', async () => { await studioApi.cancel(project.id); onReload() })}>
            {t('停止制作')}
          </Btn>
        </div>
      </div>}
      {taskFailed && <div className="ac-failure-summary" role="alert">
        <b>{t(detailView.status)}</b>
        <p className="ac-failure-reason">{detailView.step ? <>{t(detailView.step)}：{t(detailView.reason)}</> : t(detailView.reason)}</p>
        <p className="ac-failure-outcome">{t(detailView.outcome, { count: preservedCount })}</p>
        {cookieRecovery && <p className="ac-note" data-testid="source-blocked-not-ai-hint">{t('studio.source_blocked.not_ai_hint')}</p>}
        {failureBilling && <p className="studio-billing">{t(failureBilling)}</p>}
        {showSponsorRechargeHint && <p className="ac-note ac-note--warn" data-testid="quota-recharge-resume-hint">{t('quota.recharge_resume_hint')}</p>}
        <div className="studio-actions">
          {escalateDiagnose && <Btn variant="cta" disabled={!!busy} onClick={() => setDiagnoseOpen(true)}>{t('看看哪里不对')}</Btn>}
          {detailView.primary && <Btn variant={escalateDiagnose ? undefined : 'cta'} disabled={!!busy} loading={busy==='retry-analysis'} onClick={() => {
            const action = detailView.primary
            if (!action || busy) return
            if (action.id === 'view_results') { document.querySelector('.studio-result-grid')?.scrollIntoView({ block: 'start' }); return }
            if (action.id === 'settings' || action.id === 'quota_check' || action.id === 'install_transcription') { navigate(settingsReturnUrl(action.destination || '/settings?section=analysis', project.id)); return }
            if (action.id === 'browser') { navigate(stageBrowserCookieRecovery(project.source_url)); return }
            if (action.id === 'change_video') { navigate('/'); return }
            if (action.id === 'switch_model') { setSwitchOpen(true); return }
            void act('retry-analysis', async () => { await studioApi.retry(project.id, { retry_kind: 'same' }) })
          }}>{t(resumePoint?.label || detailView.primary.label)}</Btn>}
          {cookieRecovery && <Btn disabled={!!busy} data-testid="source-blocked-upload-local-btn" onClick={() => navigate('/?source=file')}>{t('studio.source_blocked.upload_local')}</Btn>}
          {rechargeUrl && <Btn disabled={!!busy} data-testid="studio-quota-recharge-btn" onClick={() => {
            if (rawFailureAction.kind === 'recharge') {
              trackSponsorLinkOpened({
                sponsor: rawFailureAction.provider,
                target: 'register',
                placement: 'settings_model',
                has_tracking_param: hasTrackingParam(rechargeUrl),
              })
            }
            void openExternalLink(rechargeUrl)
          }}>{rechargeLabel}</Btn>}
          {canResumeFailedVariants && detailView.primary?.id === 'view_results' && <Btn variant="cta" disabled={!!busy} loading={busy === 'retry-failed-variants'} onClick={() => void act('retry-failed-variants', async () => { await studioApi.retryFailedVariants(project.id) })}>{t('继续渲染未完成版本')}</Btn>}
          {resumePoint && <Btn disabled={!!busy} loading={busy==='retry-fresh'} onClick={() => void act('retry-fresh', async () => { await studioApi.retry(project.id, { retry_kind: 'same', fresh: true }) }, { fresh: true })}>{t('从头重做')}</Btn>}
        </div>
        {!escalateDiagnose && <div className="ac-failure-weak"><Btn variant="text" disabled={!!busy} onClick={() => setDiagnoseOpen(true)}>{t('看看哪里不对')}</Btn></div>}
      </div>}
      {asrRecovery && <StudioTranscriptionRecovery request={asrRecovery} busy={!!busy} onClose={() => setAsrRecovery(null)} onReady={() => { const fresh = !!asrRecovery.fresh; setAsrRecovery(null); void act(fresh ? 'retry-fresh' : 'retry-analysis', async () => { await studioApi.retry(project.id, fresh ? { retry_kind: 'same', fresh: true } : { retry_kind: 'same' }) }, { fresh }) }} navigate={navigate} />}
      {!taskFailed && canResumeFailedVariants && <div className="studio-more-platform" role="status" data-testid="partial-render-resume">
        <p className="studio-muted">{t('还有 {{count}} 条未完成版本，已完成成片已保留。', { count: failedVariants.length })}</p>
        <div className="studio-actions">
          <Btn size="sm" variant="cta" disabled={!!busy} loading={busy === 'retry-failed-variants'} onClick={() => void act('retry-failed-variants', async () => { await studioApi.retryFailedVariants(project.id) })}>{t('继续渲染未完成版本')}</Btn>
        </div>
      </div>}
      {error && <div className="ac-empty"><b>{t("成片草稿加载失败")}</b>{t(error)}<Btn onClick={refresh}>{t("重试")}</Btn></div>}
      {(() => {
        const downgradedItems = variants
          .filter(v => {
            if (v.status !== 'completed' || repairedJobsByVariant[v.id]) return false
            const j = variantJob(v.render_job_id)
            const tr = j?.result?.template_render
            return Boolean(j?.status === 'completed' && tr?.downgraded && (tr.downgrade_reason === 'missing_runtime' || tr.downgrade_reason === 'chromium_missing'))
          })
          .map(v => ({ variant: v, draft: variantDraft(v.draft_id), job: variantJob(v.render_job_id) }))
        return downgradedItems.length > 0
          ? <ChromiumMissingBanner
              projectId={project.id}
              items={downgradedItems}
              onRepaired={batch => setRepairedJobsByVariant(prev => {
                const next = { ...prev }
                for (const item of batch) next[item.variantId] = item.job
                return next
              })}
              onRefresh={refresh}
            />
          : null
      })()}
      <div className="ac-grid-3 studio-result-grid">{(rescreenPrepend ? variants : [...variants].sort((a, b) => Number(a.status === 'on_demand') - Number(b.status === 'on_demand'))).map(variant => <OutputVariantCard key={variant.id} projectId={project.id} variant={variant} draft={variantDraft(variant.draft_id)} job={variantJob(variant.render_job_id)} jobs={workspace.jobs} externalRepairedJob={repairedJobsByVariant[variant.id]} billable={billable > 0} autoMotionQueued={Boolean(workspace.generation?.automotion_auto_pending_ids?.includes(variant.id))} recommendation={{ recommended_template: workspace.generation?.recommended_template, accepted_recommendation: workspace.generation?.accepted_recommendation }} onRefresh={refresh} onRetry={()=>act(`retry-${variant.id}`, async()=>{await studioApi.retryOutputVariant(project.id, variant.id)})} onProduce={()=>act(`produce-${variant.id}`, async()=>{await studioApi.produceOutputVariant(project.id, variant.id, variant.strategy_id)})}/>)}{visibleStandaloneDrafts.map(d => <DraftResultCard key={d.id} projectId={project.id} draft={d} jobs={workspace.jobs}
        onEdit={()=>navigate(`/project/${project.id}/studio/${d.id}`)} allowExport={!hideLegacy} onExport={()=>{ noteLegacy('export_confirm'); setExporting(d) }} onHistory={()=>setHistory(true)} />)}</div>
      {project.status!=='processing'&&!project.clipsIncomplete&&!loading&&!error&&!taskFailed&&workspace.generation?.status!=='rendering'&&!variants.length&&!workspace.drafts.length&&!project.clips?.length&&!project.collections?.length&&workspace.analysis?.status!=='running'&&!sourceUnusable&&!cookieRecovery&&<div className="ac-empty"><b>{t("暂时没有可用成片")}</b>{managed?t("可以重试，或修改制作方案。"):t("可调整最低评分后重试内容处理。")}</div>}
    </Section>}
    {showMorePlatform && genDone && <div className="studio-more-platform studio-more-platform--hint" role="status" data-testid="t1-more-platform">
      <p className="studio-muted">{morePlatformId === 'xiaohongshu' ? t('也可以再做一个小红书版本') : morePlatformId === 'youtube_shorts' ? t('也可以再做一个 Shorts 版本') : t('也可以再做一个{{platform}}版本', { platform: morePlatformLabel })}</p>
      <div className="studio-actions">
        <Btn size="sm" onClick={() => openRemake([morePlatformId])}>{t('studio.more_platform.create')}</Btn>
        <Btn size="sm" variant="text" onClick={() => { dismissMorePlatformBanner(); setBannerDismissed(true) }}>{t('知道了')}</Btn>
      </div>
    </div>}
    {actionError&&<p className="studio-error" role="alert">{actionError}</p>}
    {((!automatic && !(variants.length || workspace.drafts.length)) || (automatic && (variants.length === 0 || shortHighlightsOnly) && workspace.events.length > 0)) && (sourceCount > 0 || workspace.analysis?.coverage) && <details className="studio-details studio-source-details" open={workspace.events.length > 0}><summary>{visual ? t('高光片段') : t('来源片段')} <span className="ac-mono">{sourceCount}</span></summary>
      {workspace.analysis?.coverage && <p className="studio-muted">{workspace.analysis.coverage.note}</p>}
      {workspace.events.map(e=><div className="studio-source-row" key={e.id}><div><b>{e.label}</b><p className="studio-muted">{t('{{start}}–{{end}} 秒', { start: (Number.isFinite(e.start) ? e.start : 0).toFixed(1), end: (Number.isFinite(e.end) ? e.end : 0).toFixed(1) })} · {e.evidence}</p></div><div className="studio-actions"><Btn size="sm" onClick={()=>setPreview(e)}>{t("查看原片")}</Btn><Btn size="sm" disabled={!!busy} loading={busy===e.id} onClick={()=>act(e.id,async()=>{const d=await studioApi.eventDraft(project.id,e.id);navigate(`/project/${project.id}/studio/${d.id}`)})}>{t("用于新成片")}</Btn></div></div>)}
    </details>}
    <ExportHistory projectId={project.id} jobs={workspace.jobs} variants={workspace.output_variants} open={history} onClose={()=>setHistory(false)}/>
    {batchOpen && <BatchScheduleDrawer open={batchOpen} onClose={() => setBatchOpen(false)} projectId={project.id} variants={variants} drafts={workspace.drafts} jobs={workspace.jobs} />}
    {screeningOpen && <CompletionScreeningModal
      open={screeningOpen}
      onClose={() => setScreeningOpen(false)}
      sourceName={project.name}
      sourceDurationSec={sourceDuration || 0}
      clips={screeningClips}
      onPublishOrExport={() => {
        setScreeningOpen(false)
        setBatchOpen(true)
      }}
    />}
    <Dialog open={!!preview} title={preview?.label||t("原片")} onClose={()=>setPreview(null)}>{preview&&<video key={preview.id} controls preload="metadata" className="studio-source-video" src={`${studioApi.source(project.id)}#t=${preview.start},${preview.end}`}/>}<p className="studio-muted">{preview?.evidence}</p></Dialog>
    <Dialog open={!!exporting} title={t("导出成片")} onClose={()=>!busy&&setExporting(null)} description={t("按当前草稿设置渲染，完成后在导出记录下载。")} footer={<div className="studio-actions"><Btn disabled={!!busy} onClick={()=>setExporting(null)}>{t("关闭")}</Btn><Btn variant="cta" disabled={!!busy} loading={busy==='export'} onClick={()=>exporting&&act('export',async()=>{await studioApi.export(project.id,exporting.id,exporting.revision, exporting);setExporting(null);setHistory(true)})}>{t("确认导出")}</Btn></div>}><p>{exporting?.title}</p><p className="studio-muted">{exporting?.aspect==='portrait'?t("9:16 竖屏"):exporting?.aspect==='landscape'?t("16:9 横屏"):t("原画幅")} · MP4 · 30 fps</p>{actionError&&<p className="studio-error">{actionError}</p>}</Dialog>
    <DiagnosePanel open={diagnoseOpen} onClose={() => setDiagnoseOpen(false)} info={{ ...resolvedCause, error: resolvedCause.error || workspace.analysis?.error }} reason={detailView.reason} onSettings={destination => navigate(settingsReturnUrl(destination, project.id))} />
    <SwitchModelDialog open={switchOpen} options={switchOptions} busy={busy==='retry-analysis'} onClose={() => setSwitchOpen(false)} onConfirm={choice => { setSwitchOpen(false); void act('retry-analysis', async () => { await switchModelAndRetry(choice) }) }} />
  </div>
}
