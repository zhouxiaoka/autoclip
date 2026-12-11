import { trackExperience } from '../analytics/experience'
import { workflow } from '../analytics/observer'
import { t } from '../i18n'
import { useTranslation } from 'react-i18next'
import React, { useState, useEffect, useRef } from 'react'
import { useParams, useNavigate, Navigate } from 'react-router-dom'
import dayjs from 'dayjs'
import { useProjectStore } from '../store/useProjectStore'
import api, { projectApi, speechApi } from '../services/api'
import StudioResults from '../features/studio/StudioResults'
import { needsImportConfirmation } from '../features/studio/importRouting'
import { errorText } from '../features/studio/api'
import LlmKeyFailureEmpty from '../components/LlmKeyFailureEmpty'
import { classifyLlmKeyFailure, llmFailureText } from '../utils/llmFailure'
import { classifyTimelineEmpty } from '../utils/timelineFailure'
import SubtitleFailureEmpty from '../components/SubtitleFailureEmpty'
import { classifySubtitleFailure, type SubtitleFailureKind } from '../utils/subtitleFailure'
import { failureAction, isTranscriptionInstall } from '../features/studio/failureAction'
import FeedbackDialog from '../components/FeedbackDialog'
import DiagnosticsDialog from '../features/diagnostics/DiagnosticsDialog'
import FailureHint from '../features/diagnostics/FailureHint'
import { nextLiveFailure } from '../features/diagnostics/failureHintPolicy'
import { Btn, Icon, Segmented, Skeleton, SkeletonGrid, acToast } from '../ui'
import { openExternalLink } from '../utils/externalLinks'
import { flagAssigned, useFlag } from '../analytics/flags'
import { trackLegacyEntry } from '../analytics/studio'

const ProjectDetailPage: React.FC = () => {
  useTranslation()
  const { id } = useParams<{ id: string }>()
  const navigate = useNavigate()
  const workbenchOn = useFlag('studio_workbench_v2') === true
  const { currentProject, setCurrentProject, upsertProject } = useProjectStore()

  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const loadVersion = useRef(0)
  const seenStatus = useRef<Record<string, string>>({})
  const [liveFailure, setLiveFailure] = useState(false)
  useEffect(() => {
    if (!currentProject?.id) return
    const step = nextLiveFailure(seenStatus.current, [currentProject])
    seenStatus.current = step.previous
    if (step.failed) setLiveFailure(true)
  }, [currentProject])
  const exampleView = useRef('')
  const exampleVisible = !loading && !error && currentProject?.id === id && !!(currentProject?.settings?.example || currentProject?.processing_config?.example)
  useEffect(() => {
    if (!exampleVisible || !id) { exampleView.current = ''; return }
    if (exampleView.current === id) return
    exampleView.current = id
    trackExperience('example_project_viewed', { ...workflow.context(id), material_origin: 'sample' })
  }, [exampleVisible, id])
  const [statusLoading, setStatusLoading] = useState(false)
  const [feedbackOpen, setFeedbackOpen] = useState(false)
  const [diagnosticsOpen, setDiagnosticsOpen] = useState(false)
  const [legacyProgress, setLegacyProgress] = useState<{ percent: number; message: string } | null>(null)
  const isNonSmartLegacyRunning = currentProject?.id === id && currentProject?.status === 'processing' && !currentProject?.processing_config?.smart_import && currentProject?.project_type !== 'visual'

  useEffect(() => {
    if (!isNonSmartLegacyRunning || !id) { setLegacyProgress(null); return }
    let cancelled = false
    let projectTimer: number | undefined
    let snapTimer: number | undefined
    const pollProject = async () => {
      await loadProject().catch(() => undefined)
      if (!cancelled) projectTimer = window.setTimeout(() => { void pollProject() }, 3000)
    }
    const pollSnap = async () => {
      await api.get<unknown, { percent?: number; message?: string }>(`/simple-progress/snapshot/${id}`, { timeout: 4000 })
        .then(snap => {
          if (!cancelled && snap) setLegacyProgress({ percent: Math.max(0, Math.min(100, Number(snap.percent || 0))), message: snap.message || '' })
        })
        .catch(() => undefined)
      if (!cancelled) snapTimer = window.setTimeout(() => { void pollSnap() }, 3000)
    }
    void pollProject()
    void pollSnap()
    return () => {
      cancelled = true
      if (projectTimer !== undefined) window.clearTimeout(projectTimer)
      if (snapTimer !== undefined) window.clearTimeout(snapTimer)
    }
  }, [isNonSmartLegacyRunning, id])

  useEffect(() => {
    if (!id) return
    void loadProject()
    return () => { loadVersion.current += 1 }
  }, [id])

  const timelineEmpty = classifyTimelineEmpty(currentProject?.error_message, currentProject?.error_code)
  const subtitleKind = timelineEmpty
    ? null
    : classifySubtitleFailure(currentProject?.error_message, currentProject?.error_code)
  const [refinedSubtitle, setRefinedSubtitle] = useState<{ id?: string; kind: SubtitleFailureKind } | null>(null)
  useEffect(() => {
    if (subtitleKind !== 'subtitle_unknown' || !currentProject?.id) return
    const projectId = currentProject.id
    let cancelled = false
    speechApi.getRuntimeStatus()
      .then((rt) => {
        if (cancelled) return
        const kind: SubtitleFailureKind | null = rt.status === 'error'
          ? 'whisper_install_failed'
          : rt.status === 'installed'
            ? 'transcription_empty'
            : rt.status === 'not_installed'
              ? 'whisper_not_installed'
              : null
        if (kind) setRefinedSubtitle({ id: projectId, kind })
      })
      .catch(() => { /* 问不到状态时保留通用说明 */ })
    return () => { cancelled = true }
  }, [subtitleKind, currentProject?.id])
  const refinedKind = refinedSubtitle && refinedSubtitle.id === currentProject?.id ? refinedSubtitle.kind : null
  const shownSubtitleKind = subtitleKind === 'subtitle_unknown'
    ? (refinedKind || subtitleKind)
    : subtitleKind

  const loadProject = async () => {
    if (!id) return
    const version = ++loadVersion.current
    setError('')
    if (currentProject?.id !== id) setLoading(true)
    try {
      const project = await projectApi.getProject(id)
      if (version !== loadVersion.current) return
      setCurrentProject(project)
      upsertProject(project)
    } catch (err) {
      if (version !== loadVersion.current) return
      setError(errorText(err))
    } finally {
      if (version === loadVersion.current) setLoading(false)
    }
  }

  const handleStartProcessing = async () => {
    if (!id) return
    setStatusLoading(true)
    try {
      await projectApi.startProcessing(id)
      acToast.success(t("开始处理"))
      await loadProject()
    } catch (err) {
      console.error('Failed to start processing:', err)
      acToast.error(t("启动处理失败"))
    } finally {
      setStatusLoading(false)
    }
  }

  const handleRetryProcessing = async () => {
    if (!id) return
    setStatusLoading(true)
    try {
      await projectApi.retryProcessing(id)
      acToast.success(t("已重新开始处理"))
      await loadProject()
    } catch (err) {
      console.error('Failed to retry processing:', err)
      acToast.error(t("重试失败，请稍后再试"))
    } finally {
      setStatusLoading(false)
    }
  }

  if (loading) {
    return (
      <div className="ac-page" aria-busy="true" aria-label={t("加载中")}>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 12, marginBottom: 28 }}>
          <Skeleton variant="text" width={88} height={14} />
          <Skeleton variant="text" width="42%" height={28} />
          <Skeleton variant="text" width="28%" height={14} />
        </div>
        <SkeletonGrid count={3} variant="project" ariaLabel={t("加载中")} />
      </div>
    )
  }

  if (error || !currentProject || currentProject.id !== id) {
    return (
      <div className="ac-page">
        <div className="ac-empty">
          <b>{t("加载失败")}</b>
          {error || t("项目不存在")}
          <div style={{ marginTop: 16 }}>
            <Btn size="sm" onClick={() => navigate('/')}>{t("返回首页")}</Btn>
          </div>
        </div>
      </div>
    )
  }

  if (needsImportConfirmation(currentProject)) return <Navigate to={`/import/${id}`} replace />

  const isExample = !!(currentProject.settings?.example || currentProject.processing_config?.example)
  const sourceHost = (() => { try { return currentProject.source_url ? new URL(currentProject.source_url).hostname.replace(/^www\./, '') : '' } catch { return '' } })()
  const isVisual = !!currentProject.settings?.smart_import || !!currentProject.processing_config?.smart_import || ['highlight', 'promo'].includes(currentProject.settings?.creative?.goal || currentProject.processing_config?.creative?.goal)
  const isCompleted = currentProject.status === 'completed'
  const isFailed = currentProject.status === 'failed' || (currentProject.status as string) === 'error'
  const llmKeyFailure = !timelineEmpty && classifyLlmKeyFailure(currentProject.error_message, currentProject.error_code)
  const failureUpstream = currentProject.upstream_error_type || currentProject.processing_config?.upstream_error_type || currentProject.settings?.upstream_error_type
  const recoveryAction = failureAction(currentProject.error_code, typeof failureUpstream === 'string' ? failureUpstream : null)
  const installTranscription = isTranscriptionInstall(recoveryAction) ? recoveryAction : null
  const bodyOwnsInstall = shownSubtitleKind === 'whisper_not_installed' || shownSubtitleKind === 'whisper_install_failed'
  const failureContext = {
    source: 'failure' as const,
    project_id: currentProject.id,
    error_message: currentProject.error_message || undefined,
    error_code: currentProject.error_code || undefined,
    unexpected_type: (typeof currentProject.unexpected_type === 'string' ? currentProject.unexpected_type
      : typeof currentProject.processing_config?.unexpected_type === 'string' ? currentProject.processing_config.unexpected_type
      : typeof currentProject.settings?.unexpected_type === 'string' ? currentProject.settings.unexpected_type
      : undefined) || undefined,
  }

  return (
    <div className="ac-page">
      <header>
        <button className="ac-back" onClick={() => navigate('/')}>
          <Icon.Back />{t("项目")}</button>
        <div style={{ display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', gap: 24 }}>
          <div style={{ minWidth: 0 }}>
            <h1 className="ac-title">{currentProject.name}</h1>
            <div className="ac-meta">
              {isVisual || isCompleted ? (
                <span>{t('智能制作')}</span>
              ) : (
                <span>{currentProject.status === 'pending' ? t("等待处理") : isFailed ? t("处理失败") : t("处理中")}</span>
              )}
              {currentProject.created_at && (
                <>
                  <span className="dot" />
                  <span>{dayjs(currentProject.created_at).fromNow()}</span>
                </>
              )}
              {sourceHost && (
                <>
                  <span className="dot" />
                  <a className="ac-link" href={currentProject.source_url} onClick={e => { e.preventDefault(); openExternalLink(currentProject.source_url!) }}>
                    {t("来源")} {sourceHost} ↗
                  </a>
                </>
              )}
              {isExample && (
                <>
                  <span className="dot" />
                  <span>{t("示例项目 · 原片只保留了三段")}</span>
                </>
              )}
            </div>
          </div>
          {isCompleted && (
            <div style={{ display: 'flex', alignItems: 'center', gap: 10, flex: '0 0 auto' }}>
              {workbenchOn && (
                <Segmented
                  size="sm"
                  ariaLabel={t('studio.workbench.view_switch')}
                  value="overview"
                  options={[
                    { value: 'overview', label: t('studio.workbench.view_overview') },
                    { value: 'studio', label: t('studio.workbench.view_studio') },
                  ]}
                  onChange={value => { if (value === 'studio') navigate(`/project/${currentProject.id}/studio`) }}
                />
              )}
              <Btn onClick={() => navigate(`/project/${currentProject.id}/publish`)}>{t("发布记录")}</Btn>
            </div>
          )}
          {!isVisual && currentProject.status === 'pending' && (
            <Btn variant="cta" onClick={() => { trackLegacyEntry({ legacy_action: 'start_processing' }, flagAssigned('hide_legacy_entrypoints')); void handleStartProcessing() }} loading={statusLoading}>{t("开始处理")}</Btn>
          )}
          {!isVisual && isFailed && (
            <div style={{ display: 'flex', gap: 8, flex: '0 0 auto', flexWrap: 'wrap', justifyContent: 'flex-end' }}>
              <Btn onClick={() => setDiagnosticsOpen(true)}>{t("提交诊断")}</Btn>
              <Btn onClick={() => setFeedbackOpen(true)}>{t("反馈问题")}</Btn>
              {installTranscription && !bodyOwnsInstall && <Btn variant="cta" onClick={() => navigate(installTranscription.destination)}>{t(installTranscription.label)}</Btn>}
              <Btn variant={llmKeyFailure || shownSubtitleKind || installTranscription ? undefined : 'cta'} onClick={handleRetryProcessing} loading={statusLoading}>{t("重试")}</Btn>
            </div>
          )}
        </div>
      </header>

      {liveFailure && <FailureHint active project={currentProject} />}
      {isCompleted || isVisual ? (
        <StudioResults
          key={currentProject.id}
          project={currentProject}
          onReload={loadProject}
        />
      ) : isFailed && shownSubtitleKind ? (
        <SubtitleFailureEmpty
          kind={shownSubtitleKind}
          errorMessage={currentProject.error_message}
          onOpenSettings={() => navigate('/settings?section=speech')}
        />
      ) : isFailed && llmKeyFailure ? (
        <LlmKeyFailureEmpty
          errorMessage={currentProject.error_message}
          onOpenSettings={() => navigate('/settings?section=model')}
        />
      ) : isFailed ? (
        <div className="ac-empty" style={{ marginTop: 32 }}>
          <b>{t("这次处理没有成功")}</b>
          {currentProject.error_message ? (
            <span className="ac-mono" style={{ display: 'block', marginTop: 6, color: 'var(--ac-muted)', wordBreak: 'break-word' }}>
              {t(llmFailureText(
                currentProject.error_message,
                currentProject.error_code,
                typeof failureUpstream === 'string' ? failureUpstream : null,
                [currentProject.processing_config?.failure_stage, currentProject.settings?.failure_stage].find((value): value is string => typeof value === 'string'),
              ))}
            </span>
          ) : (
            t("可以直接重试；如果反复失败，点「反馈问题」，运行环境与错误会自动附上。")
          )}
        </div>
      ) : isNonSmartLegacyRunning ? (
        <div className="ac-empty studio-processing" style={{ marginTop: 32 }}>
          <div className="studio-progress" role="progressbar" aria-valuenow={legacyProgress?.percent ?? 0} aria-valuemin={0} aria-valuemax={100}>
            <div className="studio-progress-track"><div className="studio-progress-fill" style={{ width: `${legacyProgress?.percent ?? 0}%` }} /></div>
            <div className="studio-progress-meta"><span>{legacyProgress?.message ? t(legacyProgress.message) : t("处理中")}</span><span className="ac-mono">{legacyProgress?.percent ?? 0}%</span></div>
          </div>
          <div className="studio-actions" style={{ marginTop: 12 }}>
            <Btn size="sm" onClick={() => void loadProject()}>{t("刷新")}</Btn>
          </div>
        </div>
      ) : (
        <StudioResults
          key={currentProject.id}
          project={currentProject}
          onReload={loadProject}
        />
      )}

      <FeedbackDialog open={feedbackOpen} onClose={() => setFeedbackOpen(false)} context={failureContext} />
      <DiagnosticsDialog open={diagnosticsOpen} onClose={() => setDiagnosticsOpen(false)} projectId={currentProject.id} />
    </div>
  )
}

export default ProjectDetailPage
