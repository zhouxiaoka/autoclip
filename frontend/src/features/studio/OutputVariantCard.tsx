import { useEffect, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { t } from '../../i18n'
import { acToast, Btn, Icon, fmtDuration } from '../../ui'
import { useFlag } from '../../analytics/flags'
import {
  trackAutoMotionRequested,
  trackAutoMotionVersionSwitched,
  trackOutputPlayEnded,
  trackOutputPlayed,
  type VariantProperties,
} from '../../analytics/studio'
import StudioDownloadLink from './StudioDownloadLink'
import OutputFeedback from './OutputFeedback'
import { AutoMotionBetaState, Draft, OutputVariant, RenderJob, languages } from './types'
import { exportPoster, studioApi } from './api'
import { outputAnalytics, studioPublishPreviewPath } from './outputVariantPublish'
import { markRatingAsked, markStarPrompted, shouldAskRating, shouldAskStar } from './outputShare'
import { platformLabel } from './platformLabel'
import { LANDSCAPE_STRATEGY_IDS, PORTRAIT_STRATEGY_IDS } from './platformRegistry'
import { packagingLabel, packagingFallbackHint } from './packagingLabel'
import './quick-output.css'
import { effectiveSubtitles } from './subtitleState'
import { readableFailure, failureStep, BILLING_GUIDANCE } from './failureAction'
import { isAutoMotionTemplateEligible, normalizeAutoMotionAspect } from './automotionEligibility'

const framingHints: Record<NonNullable<OutputVariant['framing']>, string> = {
  speaker: '已按说话人重新取景',
  full_frame: '画面里没有可跟随的人物，保留完整画面',
  full_frame_pending: '人物识别组件准备中，这条先保留完整画面',
  full_frame_captions: '原片自带字幕，保留完整画面以免裁掉字幕',
}

const PORTRAIT_STRATEGIES = PORTRAIT_STRATEGY_IDS
const LANDSCAPE_STRATEGIES = LANDSCAPE_STRATEGY_IDS

let sharedOutroEnabled: boolean | null = null
let sharedOutroVersion = 0
let outroSaveQueue: Promise<unknown> = Promise.resolve()
const outroListeners = new Set<(enabled: boolean) => void>()

function broadcastOutroEnabled(enabled: boolean, bumpVersion = true) {
  if (bumpVersion) sharedOutroVersion += 1
  sharedOutroEnabled = enabled
  outroListeners.forEach(listener => listener(enabled))
}

function repairedJobStorageKey(projectId: string, variantId: string) {
  return `ac_repaired_job:${projectId}:${variantId}`
}

function readStoredRepairedJobId(projectId: string, variantId: string): string | null {
  try {
    return window.sessionStorage?.getItem(repairedJobStorageKey(projectId, variantId)) || null
  } catch {
    return null
  }
}

function writeStoredRepairedJobId(projectId: string, variantId: string, jobId: string | null) {
  try {
    const key = repairedJobStorageKey(projectId, variantId)
    if (jobId) window.sessionStorage?.setItem(key, jobId)
    else window.sessionStorage?.removeItem(key)
  } catch { /* ignore storage quota/privacy errors */ }
}

function variantAspectLabel(variant: OutputVariant, draft?: Draft, job?: RenderJob): string {
  if (draft?.aspect) {
    return t(draft.aspect === 'portrait' ? '9:16 竖屏' : draft.aspect === 'landscape' ? '16:9 横屏' : '原画幅')
  }
  if (job?.result?.width && job?.result?.height) {
    return t(job.result.height > job.result.width ? '9:16 竖屏' : '16:9 横屏')
  }
  if (PORTRAIT_STRATEGIES.has(variant.strategy_id)) return t('9:16 竖屏')
  if (LANDSCAPE_STRATEGIES.has(variant.strategy_id)) return t('16:9 横屏')
  return t('原画幅')
}

export default function OutputVariantCard({ projectId, variant, draft, job: initialJob, jobs, externalRepairedJob, onRetry, onProduce, onViewed, onRefresh, recommendation, billable, autoMotionQueued = false }: { projectId: string; variant: OutputVariant; draft?: Draft; job?: RenderJob; jobs?: RenderJob[]; externalRepairedJob?: RenderJob; onRetry: () => void; onProduce: () => void; onViewed?: () => void; onRefresh?: () => void; recommendation?: { recommended_template?: VariantProperties['recommended_template']; accepted_recommendation?: boolean }; billable?: boolean; autoMotionQueued?: boolean }) {
  const navigate = useNavigate()
  const post = variant.post
  const [feedbackMode, setFeedbackMode] = useState<'post_download' | 'card_dislike' | 'star_prompt' | null>(null)
  const [feedbackSent, setFeedbackSent] = useState(false)
  const [localAutoMotion, setLocalAutoMotion] = useState<AutoMotionBetaState | null>(variant.automotion_beta ?? null)
  const [autoMotionBusy, setAutoMotionBusy] = useState(false)
  const [runtimeInstall, setRuntimeInstall] = useState<{ kind: 'framing' | 'packaging'; mode: 'automotion' | 'rerender'; percent: number | null; error?: string } | null>(null)
  const runtimePollRef = useRef<number | null>(null)
  const runtimeInstallRunRef = useRef(0)
  const repairExportRunRef = useRef(0)
  const mountedRef = useRef(true)
  const [repairedJob, setRepairedJob] = useState<RenderJob | null>(null)
  const [storedRepairedJobId, setStoredRepairedJobId] = useState<string | null>(() => readStoredRepairedJobId(projectId, variant.id))
  const [outroEnabled, setOutroEnabled] = useState<boolean>(sharedOutroEnabled ?? true)
  const [outroBusy, setOutroBusy] = useState(false)
  const [switchingVersion, setSwitchingVersion] = useState(false)
  const [revealPhase, setRevealPhase] = useState<'idle' | 'celebrating' | 'exhaling'>('idle')
  const [stagePulsing, setStagePulsing] = useState(false)
  const playedRef = useRef(false)
  const playStartRef = useRef<number | null>(null)
  const watchMsRef = useRef(0)
  const playEndedSentRef = useRef(false)
  const prevRunningRef = useRef(false)
  const prevStageRef = useRef<string | undefined>(variant.automotion_beta?.stage)
  const lastStageLabelRef = useRef<string>('')
  const serverAutoMotionKey = variant.automotion_beta
    ? `${variant.automotion_beta.status}:${variant.automotion_beta.stage || ''}:${variant.automotion_beta.active_version}:${variant.automotion_beta.enhanced_job_id || ''}:${variant.automotion_beta.reason || ''}:${variant.automotion_beta.updated_at || ''}`
    : ''
  const lastServerAutoMotionKeyRef = useRef(serverAutoMotionKey)
  useEffect(() => {
    if (serverAutoMotionKey !== lastServerAutoMotionKeyRef.current) {
      lastServerAutoMotionKeyRef.current = serverAutoMotionKey
      setLocalAutoMotion(variant.automotion_beta ?? null)
    }
  }, [serverAutoMotionKey, variant.automotion_beta])

  const effectiveRepairedJob = repairedJob ?? externalRepairedJob ?? null
  const trackedRepairedJobId = effectiveRepairedJob?.job_id ?? storedRepairedJobId
  const trackedRepairedJob = trackedRepairedJobId
    ? (jobs?.find(item => item.job_id === trackedRepairedJobId) ?? (effectiveRepairedJob?.job_id === trackedRepairedJobId ? effectiveRepairedJob : null))
    : null
  const job = trackedRepairedJob ?? initialJob
  const packaging = draft?.packaging
  const completed = trackedRepairedJob
    ? trackedRepairedJob.status === 'completed'
    : (variant.status === 'completed' && job?.status === 'completed')
  const hasOutro = completed && job?.result?.outro_applied === true
  const failed = trackedRepairedJob
    ? trackedRepairedJob.status === 'failed'
    : variant.status === 'failed'
  const onDemand = !trackedRepairedJob && variant.status === 'on_demand'
  const autoMotion = localAutoMotion ?? variant.automotion_beta ?? null
  const analytics = outputAnalytics(variant, draft, job, recommendation, autoMotion)
  const autoMotionRunning = autoMotionBusy || autoMotion?.status === 'running'
  const hasEnhancedVideo = Boolean(completed && autoMotion?.status === 'enhanced' && autoMotion.enhanced_job_id)
  const showingEnhanced = Boolean(hasEnhancedVideo && autoMotion?.active_version === 'enhanced')
  const baseJobId = trackedRepairedJob ? trackedRepairedJob.job_id : variant.render_job_id
  const activeJobId = showingEnhanced ? (autoMotion?.enhanced_job_id || baseJobId) : baseJobId
  const duration = job?.result?.duration ?? (draft ? draft.scenes.reduce((sum, scene) => sum + scene.end - scene.start, 0) : 0)
  const latestPlaybackRef = useRef({ projectId, activeJobId, analytics, duration })
  latestPlaybackRef.current = { projectId, activeJobId, analytics, duration }
  const flushWatchSummary = (ended: boolean) => {
    if (!playedRef.current || playEndedSentRef.current) return
    if (playStartRef.current !== null) {
      watchMsRef.current += Math.max(0, Date.now() - playStartRef.current)
      playStartRef.current = null
    }
    const { projectId: pid, activeJobId: jid, analytics: props, duration: durSec } = latestPlaybackRef.current
    const clipDurationMs = durSec > 0 ? Math.round(durSec * 1000) : undefined
    const watchDurationMs = Math.max(0, Math.round(watchMsRef.current))
    const watchRatio = clipDurationMs ? Math.min(1, Math.round((watchDurationMs / clipDurationMs) * 100) / 100) : undefined
    playEndedSentRef.current = true
    trackOutputPlayEnded(pid, {
      ...props,
      ...(clipDurationMs !== undefined ? { clip_duration_ms: clipDurationMs } : {}),
      watch_duration_ms: watchDurationMs,
      ...(watchRatio !== undefined ? { watch_ratio: watchRatio } : {}),
      completed_playback: ended || (watchRatio !== undefined && watchRatio >= 0.9),
    }, jid)
  }
  useEffect(() => {
    playedRef.current = false
    playStartRef.current = null
    watchMsRef.current = 0
    playEndedSentRef.current = false
    return () => {
      flushWatchSummary(false)
    }
  }, [activeJobId])
  const title = post?.title || draft?.title || t('正在准备成片')
  const aspect = variantAspectLabel(variant, draft, job)
  const language = draft?.language
    ? (draft.language === 'source' ? t('原语言') : languages.find(l => l.value === draft.language)?.label ?? draft.language)
    : ''
  const metaLine = [aspect, language].filter(Boolean).join(' · ')
  const hasEdit = completed && !!baseJobId && !!draft
  const packagingHint = packaging ? packagingFallbackHint(packaging, job?.result?.warnings, effectiveSubtitles(draft)) : ''
  const productionDetails = [packaging && packagingLabel(packaging), variant.framing && t(framingHints[variant.framing])].filter(Boolean).join(' · ')
  const downloaded = () => {
    onViewed?.()
    if (!shouldAskRating(projectId)) {
      if (shouldAskStar()) {
        markStarPrompted(false)
        setFeedbackMode('star_prompt')
      }
      return
    }
    markRatingAsked(projectId)
    setFeedbackMode('post_download')
  }
  const toggleDislike = () => {
    setFeedbackMode(prev => (prev === 'card_dislike' ? null : 'card_dislike'))
  }
  const autoMotionFlagOn = useFlag('studio_automotion_beta_v1') !== false
  const autoMotionEligible = isAutoMotionTemplateEligible(variant, draft, job, autoMotion)
  const handleTriggerAutoMotion = async () => {
    if (!autoMotionFlagOn || !autoMotionEligible || !completed || !baseJobId || autoMotionRunning) return
    setAutoMotionBusy(true)
    setLocalAutoMotion(prev => ({
      ...(prev || { active_version: 'original' }),
      status: 'running',
      active_version: prev?.active_version === 'enhanced' ? 'enhanced' : 'original',
    }))
    const strategyFallback = PORTRAIT_STRATEGIES.has(variant.strategy_id)
      ? 'portrait'
      : LANDSCAPE_STRATEGIES.has(variant.strategy_id)
        ? 'landscape'
        : undefined
    const variantAspect = normalizeAutoMotionAspect(draft?.aspect, job?.result, strategyFallback)
    trackAutoMotionRequested(projectId, {
      aspect: variantAspect,
      template_id: analytics.template,
      source_surface: 'output_variant_card',
    })
    try {
      const res = await studioApi.triggerAutoMotion(projectId, variant.id)
      if (res?.automotion_beta) {
        setLocalAutoMotion(res.automotion_beta)
      }
      onRefresh?.()
    } catch {
      setLocalAutoMotion({ status: 'failed', active_version: 'original', reason: 'request_failed' })
      if (typeof acToast?.warning === 'function') {
        acToast.warning(t('automotion.beta.fallback'))
      }
    } finally {
      setAutoMotionBusy(false)
    }
  }
  useEffect(() => {
    mountedRef.current = true
    return () => {
      mountedRef.current = false
      runtimeInstallRunRef.current += 1
      if (runtimePollRef.current !== null) {
        window.clearInterval(runtimePollRef.current)
        runtimePollRef.current = null
      }
    }
  }, [])
  useEffect(() => {
    setStoredRepairedJobId(readStoredRepairedJobId(projectId, variant.id))
  }, [projectId, variant.id])
  useEffect(() => {
    if (externalRepairedJob?.job_id) {
      setRepairedJob(externalRepairedJob)
      setStoredRepairedJobId(externalRepairedJob.job_id)
    }
  }, [externalRepairedJob])
  useEffect(() => {
    if (!hasOutro) return
    let cancelled = false
    const listener = (enabled: boolean) => {
      if (mountedRef.current) setOutroEnabled(enabled)
    }
    outroListeners.add(listener)
    if (sharedOutroEnabled !== null) {
      setOutroEnabled(sharedOutroEnabled)
    }
    if (typeof studioApi.getOutputBranding === 'function') {
      const readVersion = sharedOutroVersion
      void studioApi.getOutputBranding()
        .then(enabled => {
          if (cancelled || readVersion !== sharedOutroVersion) return
          broadcastOutroEnabled(enabled, false)
        })
        .catch(() => { /* keep default optimistic state when settings read fails */ })
    }
    return () => {
      cancelled = true
      outroListeners.delete(listener)
    }
  }, [hasOutro])
  const handleToggleOutro = async () => {
    if (outroBusy) return
    const nextValue = !outroEnabled
    setOutroBusy(true)
    const saveTask = outroSaveQueue
      .catch(() => {})
      .then(() => studioApi.setOutputBranding(nextValue))
    outroSaveQueue = saveTask
    try {
      const saved = await saveTask
      broadcastOutroEnabled(saved, true)
    } catch {
      if (mountedRef.current && typeof acToast?.warning === 'function') {
        acToast.warning(t('studio.outro.toggle_failed'))
      }
    } finally {
      if (mountedRef.current) setOutroBusy(false)
    }
  }
  const triggerRepairExport = () => {
    const targetDraftId = draft?.id || variant.draft_id || job?.draft_id
    if (targetDraftId && typeof studioApi.export === 'function') {
      const exportRunId = ++repairExportRunRef.current
      void studioApi.export(projectId, targetDraftId, draft?.revision ?? 0, draft, variant.id)
        .then(newJob => {
          if (!mountedRef.current || repairExportRunRef.current !== exportRunId) return
          if (newJob?.job_id) {
            setRepairedJob(newJob)
            setStoredRepairedJobId(newJob.job_id)
            writeStoredRepairedJobId(projectId, variant.id, newJob.job_id)
          }
          onRefresh?.()
        })
        .catch(() => {
          if (!mountedRef.current || repairExportRunRef.current !== exportRunId) return
          if (typeof acToast?.warning === 'function') {
            acToast.warning(t('studio.packaging_runtime.rerender_failed'))
          }
        })
    } else {
      onRefresh?.()
    }
  }
  const handleInlineRuntimeInstall = async (kind: 'framing' | 'packaging', mode: 'automotion' | 'rerender' = 'automotion') => {
    if (mode === 'automotion' && !autoMotionFlagOn) return
    if (runtimeInstall && !runtimeInstall.error) return
    const runId = ++runtimeInstallRunRef.current
    if (runtimePollRef.current !== null) {
      window.clearInterval(runtimePollRef.current)
      runtimePollRef.current = null
    }
    setRuntimeInstall({ kind, mode, percent: 0 })
    const startInstall = kind === 'framing' ? studioApi.framingInstall : studioApi.packagingInstall
    const readStatus = kind === 'framing' ? studioApi.framingStatus : studioApi.packagingStatus
    if (typeof startInstall !== 'function' || typeof readStatus !== 'function') {
      setRuntimeInstall({ kind, mode, percent: null, error: t('automotion.beta.install_failed') })
      return
    }
    const finishInstalled = () => {
      if (!mountedRef.current || runtimeInstallRunRef.current !== runId) return
      runtimeInstallRunRef.current += 1
      if (runtimePollRef.current !== null) {
        window.clearInterval(runtimePollRef.current)
        runtimePollRef.current = null
      }
      setRuntimeInstall(null)
      if (mode === 'rerender') {
        triggerRepairExport()
        return
      }
      void handleTriggerAutoMotion()
    }
    try {
      const initial = await startInstall()
      if (!mountedRef.current || runtimeInstallRunRef.current !== runId) return
      if (initial?.status === 'installed') {
        finishInstalled()
        return
      }
      if (initial?.status === 'error') {
        setRuntimeInstall({ kind, mode, percent: null, error: t('automotion.beta.install_failed') })
        return
      }
      setRuntimeInstall({ kind, mode, percent: typeof initial?.progress === 'number' ? Math.round(initial.progress) : 0 })
      runtimePollRef.current = window.setInterval(() => {
        if (!mountedRef.current || runtimeInstallRunRef.current !== runId) return
        void readStatus()
          .then(next => {
            if (!mountedRef.current || runtimeInstallRunRef.current !== runId) return
            if (next?.status === 'installed') {
              finishInstalled()
            } else if (next?.status === 'error') {
              runtimeInstallRunRef.current += 1
              if (runtimePollRef.current !== null) {
                window.clearInterval(runtimePollRef.current)
                runtimePollRef.current = null
              }
              setRuntimeInstall({ kind, mode, percent: null, error: t('automotion.beta.install_failed') })
            } else if (typeof next?.progress === 'number') {
              setRuntimeInstall({ kind, mode, percent: Math.round(next.progress) })
            }
          })
          .catch(() => { /* keep polling transient errors */ })
      }, 1500)
    } catch {
      if (!mountedRef.current || runtimeInstallRunRef.current !== runId) return
      setRuntimeInstall({ kind, mode, percent: null, error: t('automotion.beta.install_failed') })
    }
  }
  const handleSwitchVersion = async (nextVersion: 'original' | 'enhanced') => {
    if (!hasEnhancedVideo || switchingVersion || autoMotion?.active_version === nextVersion) return
    const previous = autoMotion
    setSwitchingVersion(true)
    setLocalAutoMotion(prev => (prev ? { ...prev, active_version: nextVersion } : prev))
    trackAutoMotionVersionSwitched(projectId, nextVersion)
    try {
      const res = await studioApi.switchAutoMotionVersion(projectId, variant.id, nextVersion)
      if (res?.automotion_beta) {
        setLocalAutoMotion(res.automotion_beta)
      }
      onRefresh?.()
    } catch {
      setLocalAutoMotion(previous)
      if (typeof acToast?.warning === 'function') {
        acToast.warning(t('automotion.beta.switch_failed'))
      }
    } finally {
      setSwitchingVersion(false)
    }
  }
  const timedOutKeptLive = autoMotion?.status === 'kept_live' && autoMotion?.reason === 'llm_timeout'
  const autoTriggerSilent = autoMotion?.trigger === 'auto'
    && (autoMotion.status === 'kept_live' || autoMotion.status === 'fallback' || autoMotion.status === 'failed')
  const showAutoMotionTrigger = autoMotionFlagOn && completed && autoMotionEligible && !!baseJobId && !hasEnhancedVideo && !autoMotionRunning && !autoMotionQueued && (autoMotion?.status !== 'kept_live' || timedOutKeptLive)
  const showAutoMotionNote = completed && !autoMotionRunning && !autoTriggerSilent && (autoMotion?.status === 'kept_live' || autoMotion?.status === 'fallback' || autoMotion?.status === 'failed')
  const hasAutoMotionMissingPackagingBanner = Boolean(autoMotionFlagOn && showAutoMotionNote && autoMotion?.reason === 'missing_packaging_runtime')
  const showPackagingRuntimeRepair = Boolean(
    completed
    && job?.result?.template_render?.downgraded
    && (job.result.template_render.downgrade_reason === 'missing_runtime' || job.result.template_render.downgrade_reason === 'chromium_missing')
    && !hasAutoMotionMissingPackagingBanner
    && (draft?.id || variant.draft_id || job?.draft_id),
  )
  const runningStageLabel = autoMotion?.stage === 'analyzing'
    ? t('automotion.beta.stage_analyzing')
    : autoMotion?.stage === 'designing'
      ? t('automotion.beta.stage_designing')
      : autoMotion?.stage === 'rendering'
        ? t('automotion.beta.stage_rendering')
        : t('automotion.beta.running')
  if (autoMotionRunning) {
    lastStageLabelRef.current = runningStageLabel
  }

  useEffect(() => {
    const wasRunning = prevRunningRef.current
    prevRunningRef.current = autoMotionRunning
    if (autoMotionRunning) {
      setRevealPhase('idle')
      return
    }
    if (!wasRunning) return
    if (completed && autoMotion?.status === 'enhanced' && autoMotion.enhanced_job_id) {
      setRevealPhase('celebrating')
      const timer = window.setTimeout(() => setRevealPhase('idle'), 2400)
      return () => window.clearTimeout(timer)
    }
    setRevealPhase('exhaling')
    const timer = window.setTimeout(() => setRevealPhase('idle'), 780)
    return () => window.clearTimeout(timer)
  }, [autoMotionRunning, completed, autoMotion?.status, autoMotion?.enhanced_job_id])

  useEffect(() => {
    const currentStage = autoMotion?.stage
    const prevStage = prevStageRef.current
    prevStageRef.current = currentStage
    if (!autoMotionRunning || !currentStage || currentStage === prevStage) return
    setStagePulsing(true)
    const timer = window.setTimeout(() => setStagePulsing(false), 450)
    return () => window.clearTimeout(timer)
  }, [autoMotionRunning, autoMotion?.stage])

  const isCelebrating = revealPhase === 'celebrating'
  const isExhaling = revealPhase === 'exhaling'
  const haloExhaling = !autoMotionRunning && (isCelebrating || isExhaling)

  return <article className={`ac-card studio-output-card${completed && autoMotionRunning ? ' is-automotion-glowing' : ''}${completed && isCelebrating ? ' is-automotion-celebrating' : ''}`} aria-label={title}>
    {completed && (
      <div
        className={`studio-automotion-halo${autoMotionRunning ? ' is-active' : ''}${autoMotionRunning && stagePulsing ? ' is-stage-pulsing' : ''}${haloExhaling ? ' is-exhaling' : ''}${isExhaling ? ' is-silent-exhale' : ''}`}
        aria-hidden="true"
        data-testid="automotion-halo"
        data-automotion-glowing={autoMotionRunning ? 'true' : 'false'}
        data-automotion-phase={autoMotionRunning ? 'running' : revealPhase}
      >
        <span className="studio-automotion-halo__wash">
          <span className="studio-automotion-halo__wash-ring" />
        </span>
        <span className="studio-automotion-halo__ribbon">
          <span className="studio-automotion-halo__ribbon-ring" />
        </span>
        <span className="studio-automotion-halo__edge">
          <span className="studio-automotion-halo__edge-ring" />
        </span>
      </div>
    )}
    <div className={`studio-variant-thumb${completed && isCelebrating ? ' is-automotion-revealing' : ''}`} title={productionDetails}>
      {completed && activeJobId ? <video className="studio-variant-video" key={activeJobId} aria-label={t('播放成片')} onPlay={() => { playStartRef.current = Date.now(); if (!playedRef.current) { playedRef.current = true; trackOutputPlayed(projectId, analytics, activeJobId) } onViewed?.() }} onPause={() => { if (playStartRef.current !== null) { watchMsRef.current += Math.max(0, Date.now() - playStartRef.current); playStartRef.current = null } }} onEnded={() => flushWatchSummary(true)} controls preload="metadata" poster={variant.cover ? studioApi.variantCover(projectId, variant.id) : (job ? exportPoster(projectId, job) : undefined)} src={studioApi.video(projectId, activeJobId)}/> : <div className="ac-variant-skel-wrap" aria-hidden="true" />}
      {completed && isCelebrating && (
        <div className="studio-automotion-sweep" aria-hidden="true" data-testid="automotion-sweep" />
      )}
      <span className="ac-tag ac-tag--tl">{(() => { const lbl = variant.strategy_id && variant.strategy_id !== 'original' ? platformLabel(variant.strategy_id) : ''; return !lbl || lbl === t('所选平台') ? aspect : lbl })()}</span>
      {duration > 0 && <span className="ac-tag ac-tag--br">{fmtDuration(duration)}</span>}
      {!completed && <span className="ac-tag studio-output-progress" role="status">{failed ? t('生成失败') : onDemand ? t('备选片段 · 需要时再生成') : variant.status === 'preparing' ? t('正在准备取景与包装') : job?.status === 'running' ? t('正在生成') : t('排队生成中')}</span>}
    </div>
    <div className="ac-card-body">
      <h2 className="ac-card-title">{title}</h2>
      {metaLine && <p className="studio-result-meta">{metaLine}</p>}
      {completed && autoMotionRunning && (
        <div
          className="studio-automotion-bar studio-automotion-status"
          role="status"
          aria-live="polite"
          data-testid="automotion-stage-status"
          data-automotion-stage={autoMotion?.stage || 'running'}
        >
          <span key={autoMotion?.stage || 'running'} className="studio-automotion-shimmer">
            {runningStageLabel}
          </span>
        </div>
      )}
      {completed && isExhaling && !showAutoMotionNote && !showAutoMotionTrigger && (
        <div
          className="studio-automotion-bar studio-automotion-status is-leaving"
          aria-hidden="true"
          data-testid="automotion-stage-status-leaving"
        >
          <span className="studio-automotion-shimmer">
            {lastStageLabelRef.current || runningStageLabel}
          </span>
        </div>
      )}
      {hasEnhancedVideo && (
        <div className="studio-automotion-bar">
          <div className={`studio-automotion-toggle${isCelebrating ? ' is-just-revealed' : ''}`} role="group" aria-label={t('automotion.beta.version_group')} data-testid="automotion-version-toggle">
            <button
              type="button"
              className={`studio-automotion-seg${!showingEnhanced ? ' is-active' : ''}`}
              aria-pressed={!showingEnhanced}
              disabled={switchingVersion}
              data-testid="automotion-version-original"
              onClick={() => void handleSwitchVersion('original')}
            >
              {t('automotion.beta.version_original')}
            </button>
            <button
              type="button"
              className={`studio-automotion-seg${showingEnhanced ? ' is-active' : ''}`}
              aria-pressed={showingEnhanced}
              disabled={switchingVersion}
              data-testid="automotion-version-enhanced"
              onClick={() => void handleSwitchVersion('enhanced')}
            >
              <span>✨ {t('automotion.beta.version_enhanced')}</span>
              {(autoMotion?.cutaway_count ?? 0) > 0 && (
                <span className="studio-automotion-count">{autoMotion?.cutaway_count}</span>
              )}
            </button>
          </div>
        </div>
      )}
      {showAutoMotionTrigger && (
        <div className="studio-automotion-bar">
          <button
            type="button"
            className="studio-automotion-trigger"
            title={t('automotion.beta.tooltip')}
            data-testid="automotion-beta-btn"
            data-automotion-status={autoMotion?.status || 'idle'}
            onClick={() => void handleTriggerAutoMotion()}
          >
            <span className="studio-automotion-trigger__main">
              <span className="studio-automotion-trigger__label">
                {autoMotion?.status === 'fallback' || autoMotion?.status === 'failed' || timedOutKeptLive
                  ? `✨ ${t('automotion.beta.retry')}`
                  : `✨ ${t('automotion.beta.cta')}`}
              </span>
              <span className="studio-automotion-pill">{t('automotion.beta.badge')}</span>
            </span>
            <span className="studio-automotion-trigger__meta">{t('automotion.beta.keeps_original')}</span>
          </button>
        </div>
      )}
      {showAutoMotionNote && (
        <p className="studio-output-hint studio-automotion-note" role="status" data-testid="automotion-beta-note">
          {autoMotion?.reason === 'llm_timeout'
            ? t('automotion.beta.timeout')
            : autoMotion?.status === 'kept_live'
              ? t('automotion.beta.kept_live')
              : autoMotion?.reason === 'llm_not_configured'
                ? <>
                    {t('automotion.beta.missing_llm')}{' · '}
                    <Link className="ac-link" to="/settings?section=ai">{t('automotion.beta.configure_llm')}</Link>
                  </>
                : autoMotion?.reason === 'missing_packaging_runtime' || autoMotion?.reason === 'missing_framing_runtime'
                  ? (() => {
                      const kind = autoMotion.reason === 'missing_packaging_runtime' ? 'packaging' : 'framing'
                      const installing = runtimeInstall?.kind === kind && !runtimeInstall.error
                      const failedMsg = runtimeInstall?.kind === kind ? runtimeInstall.error : ''
                      return <>
                        {t(kind === 'packaging' ? 'automotion.beta.missing_runtime' : 'automotion.beta.missing_framing')}
                        {autoMotionFlagOn && (
                          <>
                            {' · '}
                            <button
                              type="button"
                              className="ac-link"
                              style={{ background: 'none', border: 'none', padding: 0, cursor: installing ? 'wait' : 'pointer', font: 'inherit' }}
                              disabled={installing}
                              data-testid="automotion-inline-install-btn"
                              data-runtime-kind={kind}
                              onClick={() => void handleInlineRuntimeInstall(kind)}
                            >
                              {installing
                                ? t('automotion.beta.installing_runtime', { percent: runtimeInstall?.percent ?? 0 })
                                : failedMsg
                                  ? t('automotion.beta.install_retry')
                                  : t('automotion.beta.install_and_run')}
                            </button>
                          </>
                        )}
                        {' · '}
                        <Link className="ac-link" to="/settings?section=app">{t('automotion.beta.install_runtime')}</Link>
                        {failedMsg && <> ({failedMsg})</>}
                      </>
                    })()
                    : t('automotion.beta.fallback')}
        </p>
      )}
      {hasOutro && <p className="studio-output-hint studio-outro-bar" data-testid="variant-outro-hint" style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 6 }}>
        {outroEnabled ? t('包含 Made with AutoClip 片尾') : t('studio.outro.disabled_for_future')}
        <button
          type="button"
          role="switch"
          aria-checked={outroEnabled}
          aria-label={t('自动添加品牌片尾')}
          className="ac-link studio-outro-pill-btn"
          style={{
            background: outroEnabled ? 'rgba(90, 139, 255, 0.10)' : 'rgba(128, 128, 128, 0.12)',
            border: '1px solid currentColor',
            borderRadius: 999,
            padding: '1px 8px',
            cursor: outroBusy ? 'wait' : 'pointer',
            font: 'inherit',
            fontWeight: 500,
          }}
          disabled={outroBusy}
          data-testid="variant-outro-toggle-btn"
          onClick={() => void handleToggleOutro()}
        >
          {outroEnabled ? t('studio.outro.disable_inline') : t('studio.outro.enable_inline')}
        </button>
        <Link className="ac-link" to="/settings?section=outro">{t('设置')}</Link>
      </p>}
      {draft?.fallback_origin === 'local_quick_cut' && <p className="studio-output-hint">{t('快速保底成片 · 可编辑导出')}</p>}
      {variant.trimmed_to_sec && <p className="studio-output-hint">{t('平台上限 {{seconds}} 秒，已在句子结束处截断', { seconds: variant.trimmed_to_sec })}</p>}
      {showPackagingRuntimeRepair
        ? (() => {
            const installing = runtimeInstall?.kind === 'packaging' && runtimeInstall.mode === 'rerender' && !runtimeInstall.error
            const failedMsg = runtimeInstall?.kind === 'packaging' && runtimeInstall.mode === 'rerender' ? runtimeInstall.error : ''
            return <p className="studio-output-hint" role="status" data-testid="packaging-runtime-repair">
              {packagingHint || t('studio.packaging_runtime.downgraded_hint')}
              {' · '}
              <button
                type="button"
                className="ac-link"
                style={{ background: 'none', border: 'none', padding: 0, cursor: installing ? 'wait' : 'pointer', font: 'inherit' }}
                disabled={installing}
                data-testid="packaging-runtime-install-btn"
                onClick={() => void handleInlineRuntimeInstall('packaging', 'rerender')}
              >
                {installing
                  ? t('automotion.beta.installing_runtime', { percent: runtimeInstall?.percent ?? 0 })
                  : failedMsg
                    ? t('automotion.beta.install_retry')
                    : t('studio.packaging_runtime.install_and_rerender')}
              </button>
              {' · '}
              <Link className="ac-link" to="/settings?section=app">{t('automotion.beta.install_runtime')}</Link>
              {failedMsg && <> ({failedMsg})</>}
            </p>
          })()
        : packagingHint && <p className="studio-output-hint">{packagingHint}</p>}
      {failed && <p className="studio-output-hint studio-error">{(() => { const step = failureStep('render', null, variant.error_code); const text = readableFailure(variant.error || job?.error, variant.error_code); return step ? `${t(step)}：${t(text)}` : t(text) })()}</p>}
      {failed && billable && <p className="studio-billing">{t(BILLING_GUIDANCE)}</p>}
      <div className="ac-card-foot"><div className={`ac-card-actions${hasEdit ? ' ac-card-actions--with-edit' : ''}`}>
        {completed && activeJobId && <StudioDownloadLink className="studio-output-download" projectId={projectId} jobId={activeJobId} draftId={draft?.id || job?.draft_id} onSaved={downloaded} variant={analytics}/>}
        {completed && activeJobId && job
          ? <Btn size="sm" onClick={() => navigate(studioPublishPreviewPath(projectId, job.draft_id, activeJobId, variant.id))}>{t('发布')}</Btn>
          : draft && <Btn variant="text" onClick={() => navigate(`/project/${projectId}/studio/${draft.id}?variant=${encodeURIComponent(variant.id)}`)}>{t('预览与修改')}</Btn>}
        {hasEdit && <Btn size="sm" className="studio-card-edit-btn" title={t('编辑')} aria-label={`${t('编辑')} · ${title}`} onClick={() => navigate(`/project/${projectId}/studio/${draft.id}?variant=${encodeURIComponent(variant.id)}&export=${encodeURIComponent(activeJobId!)}`)}><Icon.Edit size={14} /><span>{t('编辑')}</span></Btn>}
        {completed && variant.render_job_id && <Btn size="sm" variant="text" className={`studio-card-dislike-btn${feedbackMode === 'card_dislike' ? ' is-active' : ''}${feedbackSent ? ' is-sent' : ''}`} title={t('效果不好？点此反馈')} aria-label={`${t('效果不好？点此反馈')} · ${title}`} aria-pressed={feedbackMode === 'card_dislike'} onClick={toggleDislike}><Icon.ThumbsDown size={15} /></Btn>}
        {failed && <Btn variant="text" onClick={trackedRepairedJob ? triggerRepairExport : onRetry}>{t('重试这条')}</Btn>}
        {onDemand && <Btn variant="text" onClick={onProduce}>{t('生成这条')}</Btn>}
      </div></div>
      {feedbackMode && <OutputFeedback key={feedbackMode} projectId={projectId} variant={analytics} trigger={feedbackMode} onSubmitted={() => setFeedbackSent(true)} onDone={() => setFeedbackMode(null)}/>}
    </div>
  </article>
}
