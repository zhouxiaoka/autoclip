import { trackExperience } from '../analytics/experience'
import { workflow } from '../analytics/observer'
import { t } from '../i18n'
import { useTranslation } from 'react-i18next'
import React, { useState, useEffect, useRef } from 'react'
import { useParams, useNavigate, Navigate } from 'react-router-dom'
import { message } from 'antd'
import dayjs from 'dayjs'
import { useProjectStore, Collection } from '../store/useProjectStore'
import { projectApi, speechApi } from '../services/api'
import StudioResults from '../features/studio/StudioResults'
import { needsImportConfirmation } from '../features/studio/importRouting'
import { studioApi, errorText } from '../features/studio/api'
import LlmKeyFailureEmpty from '../components/LlmKeyFailureEmpty'
import { classifyLlmKeyFailure, llmFailureText } from '../utils/llmFailure'
import { classifyTimelineEmpty } from '../utils/timelineFailure'
import SubtitleFailureEmpty from '../components/SubtitleFailureEmpty'
import { classifySubtitleFailure, type SubtitleFailureKind } from '../utils/subtitleFailure'
import { failureAction, isTranscriptionInstall } from '../features/studio/failureAction'
import ClipCard from '../components/ClipCard'
import CollectionCard from '../components/CollectionCard'
import CollectionPreviewModal from '../components/CollectionPreviewModal'
import CreateCollectionModal from '../components/CreateCollectionModal'
import { useCollectionVideoDownload } from '../hooks/useCollectionVideoDownload'
import { ProjectTaskManager } from '../components/ProjectTaskManager'
import FeedbackDialog from '../components/FeedbackDialog'
import DiagnosticsDialog from '../features/diagnostics/DiagnosticsDialog'
import FailureHint from '../features/diagnostics/FailureHint'
import { nextLiveFailure } from '../features/diagnostics/failureHintPolicy'
import { Btn, Icon, Segmented, parseTimecode, fmtDuration } from '../ui'
import { openExternalLink } from '../utils/externalLinks'
import { flagAssigned, useFlag } from '../analytics/flags'
import { trackLegacyEntry } from '../analytics/studio'

const ProjectDetailPage: React.FC = () => {
  useTranslation()
  const { id } = useParams<{ id: string }>()
  const navigate = useNavigate()
  const workbenchOn = useFlag('studio_workbench_v2') === true
  const {
    currentProject,
    setCurrentProject,
    upsertProject,
    updateCollection,
    addCollection,
    deleteCollection,
    removeClipFromCollection,
    reorderCollectionClips,
    addClipToCollection
  } = useProjectStore()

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
  const [showCreateCollection, setShowCreateCollection] = useState(false)
  const [feedbackOpen, setFeedbackOpen] = useState(false)
  const [diagnosticsOpen, setDiagnosticsOpen] = useState(false)
  const [showCollectionDetail, setShowCollectionDetail] = useState(false)
  const [selectedCollection, setSelectedCollection] = useState<Collection | null>(null)
  const { generateAndDownloadCollectionVideo } = useCollectionVideoDownload()

  useEffect(() => {
    if (!id) return
    loadProject()
    loadProcessingStatus()
    return () => { loadVersion.current += 1 }
  }, [id])

  const timelineEmpty = classifyTimelineEmpty(currentProject?.error_message, currentProject?.error_code)
  const subtitleKind = timelineEmpty
    ? null
    : classifySubtitleFailure(currentProject?.error_message, currentProject?.error_code)
  const [refinedSubtitle, setRefinedSubtitle] = useState<{ id?: string; kind: SubtitleFailureKind } | null>(null)
  useEffect(() => {
    // 1.3.2 只留下一句「本地转写没有生成结果」。升级后按这台机器现在的 Whisper 状态说清楚下一步。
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
      if (project.status === 'completed') {
        try {
          let clipsIncomplete = false
          const [clips, collections] = await Promise.all([
            projectApi.getClips(id, () => { clipsIncomplete = true }),
            projectApi.getCollections(id)
          ])
          if (version !== loadVersion.current) return
          const previousClips = currentProject?.id === id ? currentProject.clips : project.clips
          const projectWithData = {
            ...project, clips: clipsIncomplete && !clips.length ? previousClips || [] : clips,
            clipsIncomplete, collections: collections || [],
          }
          setCurrentProject(projectWithData)
          // 同步更新项目列表，避免页面与列表状态漂移
          upsertProject(projectWithData)
        } catch (err) {
          if (version !== loadVersion.current) return
          console.error('Failed to load clips/collections:', err)
          setCurrentProject(project)
          upsertProject(project)
        }
      } else {
        setCurrentProject(project)
        upsertProject(project)
      }
    } catch (err) {
      if (version !== loadVersion.current) return
      setError(errorText(err))
    } finally {
      if (version === loadVersion.current) setLoading(false)
    }
  }

  const loadProcessingStatus = async () => {
    if (!id) return
    setStatusLoading(true)
    try {
      await projectApi.getProcessingStatus(id)
    } catch (err) {
      console.error('Failed to load processing status:', err)
    } finally {
      setStatusLoading(false)
    }
  }

  const handleStartProcessing = async () => {
    if (!id) return
    try {
      await projectApi.startProcessing(id)
      message.success(t("开始处理"))
      loadProcessingStatus()
    } catch (err) {
      console.error('Failed to start processing:', err)
      message.error(t("启动处理失败"))
    }
  }

  const handleRetryProcessing = async () => {
    if (!id) return
    setStatusLoading(true)
    try {
      await projectApi.retryProcessing(id)
      message.success(t("已重新开始处理"))
      loadProcessingStatus()
      await loadProject()
    } catch (err) {
      console.error('Failed to retry processing:', err)
      message.error(t("重试失败，请稍后再试"))
    } finally {
      setStatusLoading(false)
    }
  }

  const handleCreateCollection = async (title: string, summary: string, clipIds: string[]) => {
    if (!id) return
    try {
      await addCollection(id, {
        id: `collection_${Date.now()}`,
        collection_title: title,
        collection_summary: summary,
        clip_ids: clipIds,
        collection_type: 'manual',
        created_at: new Date().toISOString()
      })
      setShowCreateCollection(false)
      message.success(t("合集创建成功"))
    } catch (err) {
      console.error('Failed to create collection:', err)
      message.error(t("创建合集失败"))
    }
  }

  const handleViewCollection = (collection: Collection) => {
    setSelectedCollection(collection)
    setShowCollectionDetail(true)
  }

  const handleRemoveClipFromCollection = async (collectionId: string, clipId: string): Promise<void> => {
    if (!id) return
    try {
      await removeClipFromCollection(id, collectionId, clipId)
      message.success(t("切片已从合集中移除"))
    } catch (err) {
      console.error('Failed to remove clip from collection:', err)
      message.error(t("移除切片失败"))
    }
  }

  const handleDeleteCollection = async (collectionId: string) => {
    if (!id) return
    try {
      await deleteCollection(id, collectionId)
      setShowCollectionDetail(false)
      setSelectedCollection(null)
      message.success(t("合集已删除"))
    } catch (err) {
      console.error('Failed to delete collection:', err)
      message.error(t("删除合集失败"))
    }
  }

  const handleReorderCollectionClips = async (collectionId: string, newClipIds: string[]): Promise<void> => {
    if (!id) return
    try {
      await reorderCollectionClips(id, collectionId, newClipIds)
      message.success(t("合集顺序已更新"))
    } catch (err) {
      console.error('Failed to reorder collection clips:', err)
      message.error(t("更新合集顺序失败"))
    }
  }

  const handleAddClipToCollection = async (collectionId: string, clipIds: string[]): Promise<void> => {
    if (!id) return
    try {
      await addClipToCollection(id, collectionId, clipIds)
      message.success(t("切片已添加到合集"))
    } catch (err) {
      console.error('Failed to add clip to collection:', err)
      message.error(t("添加切片失败"))
    }
  }

  const createDraft = async (clipIds: string[], title: string) => {
    try {
      const draft = await studioApi.create(id!, clipIds, title, true)
      navigate(`/project/${id}/studio/${draft.id}`)
    } catch (e) { message.error(errorText(e)) }
  }

  const getSortedClips = () => {
    if (!currentProject?.clips) return []
    const clips = [...currentProject.clips]
    return clips.sort((a, b) => b.final_score - a.final_score)
  }

  if (loading) {
    return (
      <div className="ac-page" style={{ display: 'flex', justifyContent: 'center', paddingTop: 120 }}>
        <span className="ac-btn ac-btn--text" style={{ color: 'var(--ac-muted)' }}><span className="spin" />{t("加载中")}</span>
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

  const clips = currentProject.clips || []
  const collections = currentProject.collections || []
  const totalClipSec = clips.reduce((s, c) => s + Math.max(0, parseTimecode(c.end_time) - parseTimecode(c.start_time)), 0)
  const sortedCollections = [...collections].sort((a, b) => {
    const ta = a.created_at ? new Date(a.created_at).getTime() : 0
    const tb = b.created_at ? new Date(b.created_at).getTime() : 0
    return tb - ta
  })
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
      {/* 页头：返回 · 标题 · mono 元信息 */}
      <header>
        <button className="ac-back" onClick={() => navigate('/')}>
          <Icon.Back />{t("项目")}</button>
        <div style={{ display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', gap: 24 }}>
          <div style={{ minWidth: 0 }}>
            <h1 className="ac-title">{currentProject.name}</h1>
            <div className="ac-meta">
              {isVisual ? <span>{t('智能制作')}</span> : isCompleted ? (
                <>
                  {!currentProject.clipsIncomplete && <><span>{t("切片数量", { count: clips.length })}</span><span className="dot" /></>}
                  <span>{t("合集数量", { count: collections.length })}</span>
                  {!currentProject.clipsIncomplete && totalClipSec > 0 && (
                    <>
                      <span className="dot" />
                      <span>{t("共")} <span className="ac-mono">{fmtDuration(totalClipSec)}</span></span>
                    </>
                  )}
                </>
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

      {currentProject.clipsIncomplete && <div role="status" className="studio-actions">
        <span>{t('切片列表未加载完整。')}</span>
        <Btn size="sm" onClick={() => void loadProject()}>{t('重试')}</Btn>
      </div>}
      {liveFailure && <FailureHint active project={currentProject} />}
      {isCompleted || isVisual ? (
        <StudioResults
          key={currentProject.id}
          project={currentProject}
          onCreateCollection={() => setShowCreateCollection(true)}
          onReload={loadProject}
          renderClipList={workspace => (
            <>
              {sortedCollections.map(collection => <CollectionCard key={collection.id} collection={collection} clips={clips}
                onView={handleViewCollection}
                onEdit={() => createDraft(collection.clip_ids, collection.collection_title)}
                onUpdate={(collectionId, updates) => updateCollection(currentProject.id, collectionId, updates)}
                onGenerateVideo={async collectionId => { const c = collections.find(x => x.id === collectionId); if(c) await generateAndDownloadCollectionVideo(currentProject.id, collectionId, c.collection_title) }}
                onDelete={handleDeleteCollection} />)}
              {getSortedClips().map(clip => {
                const clipTitle = clip.title || clip.generated_title || ''
                const matchedDraft = [...workspace.drafts]
                  .sort((a, b) => (b.updated_at || '').localeCompare(a.updated_at || ''))
                  .find(d => d.scenes.some(sc => sc.label === clip.title) || (clipTitle && d.title === clipTitle))
                const matchedJob = matchedDraft
                  ? [...workspace.jobs]
                    .filter(j => j.draft_id === matchedDraft.id && j.status === 'completed')
                    .sort((a, b) => (b.created_at || '').localeCompare(a.created_at || ''))[0]
                  : undefined
                return (
                  <ClipCard
                    key={clip.id}
                    clip={clip}
                    projectId={currentProject.id}
                    draft={matchedDraft}
                    completedJob={matchedJob}
                    onEdit={() => {
                      if (matchedDraft) {
                        navigate(`/project/${currentProject.id}/studio/${matchedDraft.id}${matchedJob ? `?export=${encodeURIComponent(matchedJob.job_id)}` : ''}`)
                      } else {
                        void createDraft([clip.id], clip.generated_title || clip.title || t('新成片'))
                      }
                    }}
                    videoUrl={projectApi.getClipVideoUrl(currentProject.id, clip.id, clip.title || clip.generated_title)}
                    onDownload={clipId => projectApi.downloadVideo(currentProject.id, clipId)}
                    onClipUpdate={(clipId, updates) => setCurrentProject({...currentProject, clips: clips.map(c => c.id === clipId ? {...c, ...updates} : c)})}
                  />
                )
              })}
            </>
          )}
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
      ) : (
        <div style={{ marginTop: 32 }}>
          <ProjectTaskManager projectId={currentProject.id} projectName={currentProject.name} />
          <div className="ac-empty" style={{ marginTop: 24 }}>
            <b>{t("还在处理中")}</b>{t("完成后这里会出现切片与合集。")}</div>
        </div>
      )}

      <FeedbackDialog open={feedbackOpen} onClose={() => setFeedbackOpen(false)} context={failureContext} />
      <DiagnosticsDialog open={diagnosticsOpen} onClose={() => setDiagnosticsOpen(false)} projectId={currentProject.id} />

      <CreateCollectionModal
        visible={showCreateCollection}
        clips={clips}
        onCancel={() => setShowCreateCollection(false)}
        onCreate={handleCreateCollection}
      />

      <CollectionPreviewModal
        visible={showCollectionDetail}
        collection={selectedCollection}
        clips={clips}
        projectId={currentProject.id}
        onClose={() => {
          setShowCollectionDetail(false)
          setSelectedCollection(null)
        }}
        onUpdateCollection={(collectionId, updates) => updateCollection(currentProject.id, collectionId, updates)}
        onRemoveClip={handleRemoveClipFromCollection}
        onReorderClips={handleReorderCollectionClips}
        onDelete={handleDeleteCollection}
        onAddClip={handleAddClipToCollection}
      />
    </div>
  )
}

export default ProjectDetailPage
