import { getLocale, t } from '../i18n'
import { useTranslation } from 'react-i18next'
import { useState, useEffect, useMemo, useRef } from 'react'
import {
  Layout,
  Typography,
  Select,
} from 'antd'
import { useNavigate } from 'react-router-dom'
import ProjectCard from '../components/ProjectCard'
import '../components/ProjectCardProgress.css'
import CreativeImport from '../features/studio/CreativeImport'
import { needsImportConfirmation } from '../features/studio/importRouting'
import FirstRunSetup from '../features/settings/FirstRunSetup'
import { readCachedSetupNeeded, writeCachedSetupNeeded } from '../features/settings/setupStatusCache'
import { SETTINGS_SAVED_EVENT } from '../features/studio/settingsReturn'


import { projectApi } from '../services/api'
import { openExample as startExampleProject } from '../features/studio/openExample'
import { modelSettingsApi, type ModelSettings } from '../features/settings/modelSettingsApi'
import { forSave, needsSetup } from '../features/settings/modelSettingsLogic'
import { syncFollowingCover } from '../features/settings/modelDefaults'
import { recommendTimelineReplacement } from '../features/settings/timelineReplacement'
import { analysisProviderId, listSwitchModelOptions, usableConnectionCount } from '../features/studio/switchModelOptions'
import { studioApi } from '../features/studio/api'
import { Btn, Icon, SkeletonGrid, acToast } from '../ui'
import { useSimpleProgressStore } from '../stores/useSimpleProgressStore'
import { Project, useProjectStore } from '../store/useProjectStore'
import { useProjectPolling } from '../hooks/useProjectPolling'
import { apiConfigManager } from '../utils/apiConfig'
import FailureHint from '../features/diagnostics/FailureHint'
import { nextLiveFailure } from '../features/diagnostics/failureHintPolicy'
import { shouldShowProjectListLoading } from './projectListLoading'
import HomeStyleCurtainWall from '../features/home/HomeStyleCurtainWall'
import ReleaseCinemaCurtain from '../features/home/ReleaseCinemaCurtain'
import { useLocalVideoPreview } from '../features/home/LocalVideoPreviewHost'
import { acknowledgeWhatsNew, evaluateWhatsNew, type WhatsNewState } from '../features/home/whatsNew'
import TemplateCloneModal from '../features/studio/TemplateCloneModal'
import CreatorWrappedModal from '../features/share/CreatorWrappedModal'
import '../features/share/quietLuxuryShare.css'
import { chosenTemplate } from '../features/studio/editingStyle'
import { resolveTemplateDisplayName } from '../features/studio/editingStyleCatalogUtils'
import { posterForTemplate } from '../features/studio/editingStyleMedia'
import { importTemplateArchive, resolveTemplateAssetUrl, useTemplateCatalog } from '../features/studio/templateCatalogClient'
import { readRememberedTemplate, readRememberedTemplateForAspect, writeRememberedTemplate, writeRememberedTemplateForAspect } from '../features/studio/templateMemory'
import {
  consumePendingWrappedOpen,
  DEEPLINK_STYLE_EVENT,
  DEEPLINK_WRAPPED_EVENT,
} from '../features/studio/deepLinkRouter'
import { useFlag } from '../analytics/flags'
import { getAppVersion } from '../desktop/updater'

const { Content } = Layout
const { Title, Text } = Typography
const { Option } = Select

/** Stable identity for useProjectPolling restart binding (avoids resubscribe churn). */
function subscribeBackendRestart(onRestart: () => void) {
  return apiConfigManager.addListener(config => {
    if (config.isReady) onRestart()
  })
}

export default function HomePage() {
  useTranslation()
  const navigate = useNavigate()
  const { projects, setProjects, deleteProject, loading, setLoading } = useProjectStore()
  const [statusFilter, setStatusFilter] = useState<string>('all')
  // Initialized from module cache so route switches (/ -> /styles -> /) never reset to null.
  // First cold boot stays null until model settings load, avoiding half-baked workbench flash.
  const [setupNeeded, setSetupNeeded] = useState<boolean | null>(() => readCachedSetupNeeded())
  const handleSetupStatus = (needed: boolean) => {
    writeCachedSetupNeeded(needed)
    setSetupNeeded(needed)
  }

  useEffect(() => {
    let live = true
    const syncSetupStatus = () => {
      void modelSettingsApi.get().then(doc => {
        if (!live || !doc) return
        const needed = needsSetup(doc)
        writeCachedSetupNeeded(needed)
        setSetupNeeded(needed)
      }).catch(() => undefined)
    }
    if (typeof window !== 'undefined') {
      window.addEventListener(SETTINGS_SAVED_EVENT, syncSetupStatus)
    }
    return () => {
      live = false
      if (typeof window !== 'undefined') {
        window.removeEventListener(SETTINGS_SAVED_EVENT, syncSetupStatus)
      }
    }
  }, [])
  const [setupRequest, setSetupRequest] = useState(0)
  const [cloneOpen, setCloneOpen] = useState(false)
  const [wrappedOpen, setWrappedOpen] = useState(false)
  const [selectedTemplate, setSelectedTemplate] = useState<string | null>(() => readRememberedTemplate())
  const [selectedLandscapeTemplate, setSelectedLandscapeTemplate] = useState<string | null>(() => readRememberedTemplateForAspect('landscape'))
  const [launcherAspectMode, setLauncherAspectMode] = useState<'portrait' | 'landscape' | 'dual'>('portrait')
  const clonerEnabled = useFlag('studio_template_cloner_v1') === true
  const templatesOn = useFlag('pkg_templates_v1') === true
  const [whatsNew, setWhatsNew] = useState<WhatsNewState>({ show: false, currentVersion: '', previousVersion: null })
  const [exampleBusy, setExampleBusy] = useState(false)
  const [aiSettings, setAiSettings] = useState<ModelSettings | null>(null)
  const locale = getLocale()
  const { items: allTemplates } = useTemplateCatalog()
  const activeTemplateId = chosenTemplate(selectedTemplate ?? undefined)
  const selectedStyleMeta = useMemo(() => {
    if (!templatesOn || !allTemplates.length) return null
    const match = allTemplates.find(item => item.id === activeTemplateId) || allTemplates[0]
    if (!match) return null
    return {
      id: match.id,
      name: resolveTemplateDisplayName(match, locale, match.id),
      poster: posterForTemplate(match.id, match),
      previewUrl: resolveTemplateAssetUrl(match.preview_mp4_url || match.preview_webm_url),
    }
  }, [templatesOn, allTemplates, activeTemplateId, locale])
  const selectedLandscapeStyleMeta = useMemo(() => {
    if (!templatesOn || !allTemplates.length) return null
    const targetId = selectedLandscapeTemplate || 'editorial_landscape'
    const match = allTemplates.find(item => item.id === targetId)
      || allTemplates.find(item => item.id === 'studio_luxe_16x9')
      || allTemplates.find(item => item.id === 'classic')
      || allTemplates[0]
    if (!match) return null
    return {
      id: match.id,
      name: resolveTemplateDisplayName(match, locale, match.id),
      poster: posterForTemplate(match.id, match, 'landscape'),
      previewUrl: resolveTemplateAssetUrl(match.preview_mp4_url || match.preview_webm_url),
    }
  }, [templatesOn, allTemplates, selectedLandscapeTemplate, locale])
  const importArea = useRef<HTMLDivElement>(null)
  const chooseAnotherVideo = () => {
    importArea.current?.scrollIntoView({ block: 'start' })
    importArea.current?.querySelector<HTMLElement>('textarea:not(:disabled), input[type="file"]:not(:disabled)')?.focus({ preventScroll: true })
  }
  const seenStatus = useRef<Record<string, string>>({})
  const [liveFailure, setLiveFailure] = useState<Project | null>(null)
  useEffect(() => {
    const step = nextLiveFailure(seenStatus.current, projects)
    seenStatus.current = step.previous
    if (step.failed) setLiveFailure(step.failed)
  }, [projects])

  // 使用项目轮询Hook
  const { refreshNow } = useProjectPolling({
    onProjectsUpdate: (updatedProjects) => {
      setProjects(updatedProjects || [])
      setLoading(false)
    },
    enabled: true,
    interval: 30000, // 30秒轮询一次，减少频繁请求
    // Mirror studio useWorkspace (#502): shell backend-started → refresh list now.
    // Module fn keeps the subscribe identity stable across HomePage re-renders.
    subscribeRestart: subscribeBackendRestart,
  })

  // 全局保险：当没有运行中的项目时，强制停止进度轮询并清空缓存
  useEffect(() => {
    const hasActive = projects.some(p => p.status === 'processing' || p.status === 'pending')
    if (!hasActive) {
      try {
        const { stopPolling, clearAllProgress } = useSimpleProgressStore.getState()
        stopPolling()
        clearAllProgress()
        console.log('无运行项目，已全局停止进度轮询并清空进度缓存')
      } catch (e) {
        console.warn('停止全局进度轮询时出现问题:', e)
      }
    }
  }, [projects])

  const loadProjects = async () => {
    // Returning from a project should refresh in the background, not turn the cached list into a spinner.
    setLoading(useProjectStore.getState().projects.length === 0)
    try {
      // 从后端API获取真实项目数据
      const projects = await projectApi.getProjects()
      // 确保projects是数组类型
      const safeProjects = Array.isArray(projects) ? projects : []
      setProjects(safeProjects)
    } catch (error) {
      acToast.error(t("加载项目失败"))
      console.error('Load projects error:', error)
      // 如果API调用失败，设置空数组
      setProjects([])
    } finally {
      setLoading(false)
    }
  }

  const handleDeleteProject = async (id: string) => {
    try {
      await projectApi.deleteProject(id)
      deleteProject(id)
      acToast.success(t("项目删除成功"))
    } catch (error) {
      acToast.error(t("删除项目失败"))
      console.error('Delete project error:', error)
    }
  }

  // 由 ProjectCard 在「用户手动点重试」且重试请求已成功后调用。
  // ProjectCard.handleRetry 已经发过 start/retryProcessing 请求，这里只负责
  // 提示 + 刷新列表，绝不能再发一次重试请求（会和卡片自身的请求叠加，并制造
  // loadProjects→重挂载→自动启动 的循环）。
  useEffect(() => {
    let live = true
    modelSettingsApi.get().then(value => { if (live) setAiSettings(value) }).catch(() => { if (live) setAiSettings(null) })
    return () => { live = false }
  }, [])

  useEffect(() => {
    let live = true
    const previewRequested = typeof window !== 'undefined' && (
      new URLSearchParams(window.location.search).get('previewWhatsNew') === '1'
      || new URLSearchParams(window.location.hash.split('?')[1] || '').get('previewWhatsNew') === '1'
    )
    getAppVersion()
      .then(version => {
        if (!live) return
        if (previewRequested) {
          setWhatsNew({ show: true, currentVersion: version || '1.7.9', previousVersion: '1.7.8' })
          return
        }
        setWhatsNew(evaluateWhatsNew(version))
      })
      .catch(() => {
        if (live && previewRequested) {
          setWhatsNew({ show: true, currentVersion: '1.7.9', previousVersion: '1.7.8' })
        }
      })
    return () => { live = false }
  }, [])

  const dismissWhatsNew = () => {
    acknowledgeWhatsNew(whatsNew.currentVersion)
    setWhatsNew(prev => ({ ...prev, show: false }))
  }

  const selectHomeTemplate = (id: string) => {
    writeRememberedTemplate(id)
    setSelectedTemplate(id)
  }

  useEffect(() => {
    if (consumePendingWrappedOpen()) {
      setWrappedOpen(true)
    }
    const onStyleDeepLink = (event: Event) => {
      const detail = (event as CustomEvent<{ templateId?: string }>).detail
      if (detail?.templateId) {
        selectHomeTemplate(detail.templateId)
        importArea.current?.scrollIntoView({ behavior: 'smooth', block: 'start' })
      }
    }
    const onWrappedDeepLink = () => {
      consumePendingWrappedOpen()
      setWrappedOpen(true)
    }
    window.addEventListener(DEEPLINK_STYLE_EVENT, onStyleDeepLink)
    window.addEventListener(DEEPLINK_WRAPPED_EVENT, onWrappedDeepLink)
    return () => {
      window.removeEventListener(DEEPLINK_STYLE_EVENT, onStyleDeepLink)
      window.removeEventListener(DEEPLINK_WRAPPED_EVENT, onWrappedDeepLink)
    }
  }, [])

  const completedProjectsCount = useMemo(
    () => projects.filter(p => p.status === 'completed').length,
    [projects],
  )
  const completedClipsCount = useMemo(
    () =>
      projects.reduce((acc, p) => {
        if (p.status !== 'completed') return acc
        return acc + Math.max(1, p.total_clips || p.clips?.length || 0)
      }, 0),
    [projects],
  )
  const fallbackTopStyles = useMemo(
    () =>
      allTemplates.slice(0, 3).map(item => ({
        id: item.id,
        name: resolveTemplateDisplayName(item, locale, item.id),
        poster_url: posterForTemplate(item.id, item),
        count: 1,
      })),
    [allTemplates, locale],
  )
  const handleStylePackDrop = async (event: React.DragEvent<HTMLDivElement>) => {
    const files = Array.from(event.dataTransfer?.files || [])
    const pack = files.find(f => /\.autoclip-style(\.zip)?$/i.test(f.name))
    if (!pack) return
    event.preventDefault()
    event.stopPropagation()
    try {
      const res = await importTemplateArchive(pack)
      if (res.installed) selectHomeTemplate(res.installed)
      acToast.success(t('style_share.imported_toast', { id: res.installed }))
    } catch (err) {
      acToast.error(err instanceof Error && err.message ? err.message : t('editing_style.install_failed'))
    }
  }

  const replacement = recommendTimelineReplacement(aiSettings)

  const switchOptions = listSwitchModelOptions(aiSettings, {
    connectionId: aiSettings?.analysis?.connection_id,
    model: aiSettings?.analysis?.model,
  })

  /** X2: accept the dialog's connectionId/model; fall back to timeline replacement only when omitted. */
  const handleSwitchModelAndRetry = async (
    projectId: string,
    choice?: { connectionId: string; model: string },
  ) => {
    const nextModel = choice || recommendTimelineReplacement(aiSettings)
    const project = projects.find(item => item.id === projectId)
    if (!aiSettings || !nextModel || !project) {
      acToast.error(t("重试失败，请稍后再试"))
      return
    }
    const managed = !!(project.settings?.smart_import || project.processing_config?.smart_import)
      || ['highlight', 'promo'].includes(project.settings?.creative?.goal || project.processing_config?.creative?.goal)
    try {
      const saved = await modelSettingsApi.save(forSave(syncFollowingCover(aiSettings, {
        ...aiSettings,
        analysis: {
          connection_id: nextModel.connectionId,
          model: nextModel.model,
          capability: aiSettings.analysis?.capability || 'auto',
          model_source: 'user',
        },
      })), forSave(aiSettings))
      setAiSettings(saved)
      if (managed) await studioApi.retry(projectId, { scope: 'project', retry_kind: 'switch_model' })
      else await projectApi.retryProcessing(projectId)
      await handleRetryProject()
    } catch (error) {
      acToast.error(t("重试失败，请稍后再试"))
      console.error('Switch model and retry error:', error)
    }
  }

  const handleRetryProject = async () => {
    acToast.success(t("已开始重试处理项目"))
    try {
      await refreshNow()
    } catch (error) {
      console.error('Refresh after retry error:', error)
    }
  }

  const openExample = async () => {
    setExampleBusy(true)
    try {
      await startExampleProject(navigate)
      void loadProjects().catch(() => undefined)
    } catch (error) {
      acToast.error(t("示例项目暂时不可用"))
      console.error('Example project error:', error)
    } finally {
      setExampleBusy(false)
    }
  }

  const handleProjectCardClick = (project: Project) => {
    // 导入中状态的项目不能点击进入详情页
    if (project.status === 'pending' && !project.settings?.smart_import && !project.processing_config?.smart_import) {
      acToast.warning(t("项目正在导入中，请稍后再查看详情"))
      return
    }
    
    // 其他状态可以正常进入详情页
    navigate(`/project/${project.id}`)
  }

  const pendingImports = projects.filter(needsImportConfirmation)
  const [resumingId, setResumingId] = useState<string>('')
  const filteredProjects = (projects || [])
    .filter(p => !needsImportConfirmation(p))
    .filter(project => {
      const matchesStatus = !statusFilter || statusFilter === 'all' || project.status === statusFilter || (statusFilter === 'error' && project.status === 'failed')
      return matchesStatus
    })
    .sort((a, b) => {
      // 按创建时间倒序排列，最新的在前面
      return new Date(b.created_at).getTime() - new Date(a.created_at).getTime()
    })
  const interruptedProjects = filteredProjects.filter(
    p => (p.status === 'failed' || p.status === 'error') && p.error_code === 'service_restarted',
  )
  const showProjectListLoading = shouldShowProjectListLoading(loading, projects.length)
  const resumeInterrupted = async (project: Project) => {
    if (resumingId) return
    setResumingId(project.id)
    try {
      const managed = !!(project.settings?.smart_import || project.processing_config?.smart_import)
        || !!(project.settings?.studio_generation_status || project.processing_config?.studio_generation_status)
      if (managed) await studioApi.retry(project.id, { scope: 'project', retry_kind: 'same' })
      else await projectApi.retryProcessing(project.id)
      await handleRetryProject()
    } catch {
      acToast.error(t('重试失败，请稍后再试'))
    } finally {
      setResumingId('')
    }
  }

  const weeklyCompletedCount = (projects || []).filter(p => {
    if (p.status !== 'completed') return false
    const ts = new Date(p.created_at).getTime()
    return Number.isFinite(ts) && (Date.now() - ts) <= 7 * 24 * 60 * 60 * 1000
  }).length

  const localPreview = useLocalVideoPreview({
    templateId: activeTemplateId,
    templateName: selectedStyleMeta?.name || activeTemplateId,
    onProjectCreated: () => { void loadProjects().catch(() => undefined) },
    onSetupApiKey: () => {
      if (setupNeeded === true) setSetupRequest(n => n + 1)
      else navigate('/settings?section=analysis')
    },
  })

  return (
    <Layout style={{
      minHeight: '100vh',
      background: 'var(--ac-bg)'
    }}>
      <Content className="ac-home-content" style={{ padding: '28px 56px 56px', position: 'relative' }}>
        <div
          style={{ maxWidth: '1200px', margin: '0 auto', position: 'relative' }}
          onDragOver={event => {
            if (Array.from(event.dataTransfer?.items || []).some(i => i.kind === 'file')) {
              event.preventDefault()
            }
          }}
          onDrop={event => void handleStylePackDrop(event)}
        >
          {liveFailure && <FailureHint active project={liveFailure} />}
          <FirstRunSetup
            onStatus={handleSetupStatus}
            openRequest={setupRequest}
            onTryLocalPreview={() => localPreview.pickAndRun('setup_modal')}
          />
          {setupNeeded === false && weeklyCompletedCount > 0 && (
            <div style={{ display: 'flex', justifyContent: 'flex-end', marginBottom: 10 }}>
              <span className="ac-home-weekly-pill" data-testid="home-weekly-pill">
                <span className="ac-home-weekly-dot" aria-hidden="true" />
                {t('home_wall.weekly_pill', { count: weeklyCompletedCount })}
              </span>
            </div>
          )}
          {setupNeeded === false && whatsNew.show && (
            <ReleaseCinemaCurtain
              version={whatsNew.currentVersion}
              onStartCreating={dismissWhatsNew}
              onDismiss={dismissWhatsNew}
            />
          )}
          {setupNeeded === null ? (
            <div className="ac-home-boot-placeholder" data-testid="home-setup-loading" aria-busy="true" />
          ) : (
            <div ref={importArea}><CreativeImport onImported={loadProjects} blocked={setupNeeded === true} onBlocked={() => setSetupRequest(n => n + 1)} onExample={() => void openExample()} exampleBusy={exampleBusy} externalTemplate={selectedTemplate} onTemplateChange={setSelectedTemplate} externalLandscapeTemplate={selectedLandscapeTemplate} onLandscapeTemplateChange={id => { setSelectedLandscapeTemplate(id); writeRememberedTemplateForAspect('landscape', id) }} onAspectModeChange={setLauncherAspectMode} selectedStyleMeta={selectedStyleMeta} selectedLandscapeStyleMeta={selectedLandscapeStyleMeta} onLocalPreviewFile={f => localPreview.runWithFile(f, 'import_blocked_card')} localPreviewBusy={localPreview.busy} /></div>
          )}
          {localPreview.renderHost()}
          {setupNeeded !== null && templatesOn && (
            <div className={setupNeeded ? 'ac-home-curtain--welcome' : undefined}>
              <HomeStyleCurtainWall
                aspectMode={launcherAspectMode}
                selectedId={selectedTemplate ?? undefined}
                selectedLandscapeId={selectedLandscapeTemplate ?? undefined}
                onSelect={selectHomeTemplate}
                onSelectLandscape={id => {
                  writeRememberedTemplateForAspect('landscape', id)
                  setSelectedLandscapeTemplate(id)
                }}
                onOpenClone={() => (setupNeeded ? setSetupRequest(n => n + 1) : setCloneOpen(true))}
                onOpenAllStyles={() => navigate('/styles')}
                onOpenStylesForAspect={aspect => navigate(`/styles?aspect=${aspect}`)}
                clonerEnabled={clonerEnabled}
              />
            </div>
          )}
          <TemplateCloneModal
            open={cloneOpen}
            onClose={() => setCloneOpen(false)}
            onSaved={id => {
              setCloneOpen(false)
              selectHomeTemplate(id)
            }}
          />
          <CreatorWrappedModal
            open={wrappedOpen}
            onClose={() => setWrappedOpen(false)}
            fallbackClips={completedClipsCount}
            fallbackProjects={completedProjectsCount}
            fallbackTopStyles={fallbackTopStyles}
            onSelectStyle={id => {
              selectHomeTemplate(id)
              importArea.current?.scrollIntoView({ behavior: 'smooth', block: 'start' })
            }}
          />
          {pendingImports.length>0&&<div className="studio-import-resume"><b>{t('未完成的导入')}</b>{pendingImports.map(p=><button key={p.id} className="studio-link" onClick={()=>navigate(`/import/${p.id}`)}>{p.name} · {t('继续导入确认')}</button>)}</div>}
          {interruptedProjects.length>0&&<div className="studio-import-resume" role="status" data-testid="interrupted-projects-resume"><b>{t('上次重启中断的制作')}</b>{interruptedProjects.slice(0, 3).map(p=><button key={p.id} type="button" className="studio-link" disabled={!!resumingId} onClick={()=>void resumeInterrupted(p)}>{p.name} · {resumingId === p.id ? t('正在恢复…') : t('继续制作')}</button>)}</div>}

          {setupNeeded !== null && !(setupNeeded && !projects.length) && <>
          {/* 项目管理区域 */}
          <div style={{
            background: 'transparent',
            padding: '0',
            marginBottom: '32px'
          }}>
            {/* 项目列表标题区域 */}
            <div style={{
              display: 'flex',
              justifyContent: 'space-between',
              alignItems: 'baseline',
              marginTop: '32px',
              marginBottom: '20px'
            }}>
              <div style={{ display: 'flex', alignItems: 'baseline', gap: '12px' }}>
                <Title
                  level={2}
                  style={{ margin: 0, color: 'var(--ac-ink)', fontSize: '16px', fontWeight: 600 }}
                >{t("我的项目")}</Title>
                <Text style={{ color: 'var(--ac-muted)', fontSize: '13px' }}>
                  {filteredProjects.length}
                </Text>
              </div>
              
              {/* 状态筛选与创作者战报入口移到右侧 */}
              <div style={{
                display: 'flex',
                alignItems: 'center',
                gap: '10px',
                flexWrap: 'wrap',
              }}>
                {completedClipsCount >= 1 && (
                  <button
                    type="button"
                    className="v4-wrapped-entry-pill"
                    onClick={() => setWrappedOpen(true)}
                  >
                    <span className="v4-wrapped-entry-dot" aria-hidden="true" />
                    <span>{t('share.v4.wrapped_entry_pill', { count: completedClipsCount })}</span>
                  </button>
                )}
                <Select
                  className="ac-status-filter-select"
                  placeholder={t("全部状态")}
                  value={statusFilter}
                  onChange={setStatusFilter}
                  variant="borderless"
                  style={{ minWidth: '120px', fontSize: '13px' }}
                  suffixIcon={
                    <span className="ac-status-filter-caret" aria-hidden="true">
                      <Icon.ChevronDown size={14} />
                    </span>
                  }
                  allowClear
                >
                  <Option value="all">{t("全部状态")}</Option>
                  <Option value="completed">{t("已完成")}</Option>
                  <Option value="processing">{t("处理中")}</Option>
                  <Option value="error">{t("处理失败")}</Option>
                </Select>
              </div>
            </div>

            {/* 项目列表内容 */}
             <div aria-busy={loading || undefined}>
               {showProjectListLoading ? (
                 <SkeletonGrid count={3} variant="project" ariaLabel={t("正在加载项目列表…")} />
               ) : filteredProjects.length === 0 ? (
                 projects.length === 0 ? (
                   /* 空态按 DESIGN.md：一句话 + 一件可做的事。示例项目不需要 Key，先看效果再导入自己的视频。 */
                   <div className="ac-empty">
                     <b>{t("还没有项目")}</b>
                     <span>{t("从上方导入一段视频，或者先用示例项目看看出片效果。")}</span>
                     <div style={{ marginTop: 18 }}>
                       <Btn size="sm" loading={exampleBusy} onClick={() => void openExample()}>{t("用示例项目看看效果")}</Btn>
                     </div>
                   </div>
                 ) : (
                   <div className="ac-empty"><b>{t("没有找到匹配的项目")}</b></div>
                 )
               ) : (
                 <div className="ac-project-grid" style={{
                   display: 'grid',
                   gridTemplateColumns: 'repeat(auto-fill, minmax(290px, 1fr))',
                   gap: '18px',
                   alignItems: 'start',
                   justifyContent: 'start'
                 }}>
                   {filteredProjects.map((project: Project) => (
                     <div key={project.id} style={{ position: 'relative', zIndex: 1 }}>
                       <ProjectCard 
                         project={project} 
                         onDelete={handleDeleteProject}
                         onRetry={() => handleRetryProject()}
                         onClick={() => handleProjectCardClick(project)}
                         onChangeVideo={chooseAnotherVideo}
                         replacement={replacement}
                         switchOptions={switchOptions}
                         connectionCount={usableConnectionCount(aiSettings)}
                         analysisProvider={analysisProviderId(aiSettings)}
                         onSwitchAndRetry={handleSwitchModelAndRetry}
                       />
                     </div>
                   ))}
                 </div>
               )}
             </div>
           </div>
           </>}
        </div>
      </Content>
    </Layout>
  )
}


