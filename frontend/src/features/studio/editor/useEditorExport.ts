import { useCallback, useEffect, useMemo, useState } from 'react'
import { acToast } from '../../../ui/toast'
import type { SetURLSearchParams } from 'react-router-dom'
import { t } from '../../../i18n'
import { observeStudioDownload, studioDownloadRequested, type VariantProperties } from '../../../analytics/studio'
import { studioApi, errorText } from '../api'
import { draftExportState, isExportPreviewOutdated, latestCompletedDraftExport } from '../draftExportState'
import { isDesktopDownload, saveStudioExport } from '../nativeDownload'
import { studioPublishPreviewPath } from '../outputVariantPublish'
import { markOutputTaken } from '../overrides'
import { Draft, Workspace } from '../types'

interface UseEditorExportOptions {
  projectId: string
  draftId: string
  variantId?: string
  openedExportId?: string
  workspace: Workspace
  draft: Draft | null
  dirty: boolean
  setBusy: (busy: string) => void
  setError: (error: string) => void
  setSearchParams: SetURLSearchParams
  navigateToPublish: (path: string) => void
  saveNow: () => Promise<Draft>
  refresh: () => void
}

export function useEditorExport({
  projectId,
  draftId,
  variantId,
  openedExportId,
  workspace,
  draft,
  dirty,
  setBusy,
  setError,
  setSearchParams,
  navigateToPublish,
  saveNow,
  refresh,
}: UseEditorExportOptions) {
  const [showNleModal, setShowNleModal] = useState(false)
  const [nleBusy, setNleBusy] = useState(false)
  const [downloadingMp4, setDownloadingMp4] = useState(false)
  const [pendingDownloadJobId, setPendingDownloadJobId] = useState<string | null>(null)
  const [pendingPublishJobId, setPendingPublishJobId] = useState<string | null>(null)

  const jobs = useMemo(
    () => workspace.jobs.filter(j => j.draft_id === draftId),
    [workspace.jobs, draftId],
  )
  const selectedVariant = variantId
    ? workspace.output_variants?.find(v => v.id === variantId && v.draft_id === draftId)
    : undefined
  const previewJob = useMemo(
    () => latestCompletedDraftExport(draftId, workspace.jobs, workspace.output_variants, variantId, openedExportId),
    [draftId, workspace.jobs, workspace.output_variants, variantId, openedExportId],
  )

  const perform = useCallback(async (kind: string, action: () => Promise<void>) => {
    setBusy(kind)
    setError('')
    try { await action() }
    catch (e) { setError(t(errorText(e))) }
    finally { setBusy('') }
  }, [setBusy, setError])

  const fallbackVariant = (() => {
    if (selectedVariant) return selectedVariant
    const matched = (workspace.output_variants || []).filter(v => v.draft_id === draftId)
    if (matched.length <= 1) return matched[0]
    let pool = draft ? matched.filter(v => v.draft_revision === draft.revision) : matched
    if (!pool.length) pool = matched
    if (pool.length === 1) return pool[0]
    if (draft && draft.aspect !== 'original') {
      const landscapeIds = new Set(['bilibili', 'youtube_long'])
      const sided = pool.filter(v => {
        if (!v.strategy_id || v.strategy_id === 'original') return false
        return draft.aspect === 'landscape' ? landscapeIds.has(v.strategy_id) : !landscapeIds.has(v.strategy_id)
      })
      if (sided.length === 1) return sided[0]
      if (sided.length) pool = sided
    }
    const distinctTemplates = new Set(pool.map(v => v.html_template || ''))
    return distinctTemplates.size <= 1 ? pool[0] : undefined
  })()

  const effectiveTemplate = draft?.html_template || fallbackVariant?.html_template || 'classic'
  const packagedJobs = jobs.filter(j => !j.clean_source)
  const editJobId = packagedJobs.some(job => job.job_id === openedExportId) ? openedExportId : previewJob?.job_id || selectedVariant?.render_job_id
  const versionJobs = editJobId ? packagedJobs.filter(j => j.job_id === editJobId) : packagedJobs
  const standalone = !workspace.output_variants?.some(item => item.draft_id === draftId)
  const exportState = draft ? draftExportState(draft, versionJobs, standalone) : undefined
  const exportOutdated = isExportPreviewOutdated(draft, previewJob, exportState, dirty)
  const currentJob = !dirty ? exportState?.completed || exportState?.failure : undefined
  const active = jobs.find(j => j.status === 'queued' || j.status === 'running')
  const coverVariant = workspace.output_variants?.find(v => v.render_job_id === currentJob?.job_id && (!variantId || v.id === variantId))

  const triggerDownloadJob = useCallback(async (jobId: string) => {
    setDownloadingMp4(true)
    const matchedJob = jobs.find(j => j.job_id === jobId)
    const matchedVariant = workspace.output_variants?.find(v => v.render_job_id === jobId || v.automotion_beta?.enhanced_job_id === jobId) || selectedVariant
    const automotionAvailable = Boolean(matchedVariant?.automotion_beta?.status === 'enhanced' && matchedVariant.automotion_beta.enhanced_job_id)
    const renderedTemplate = matchedJob?.result?.template_render?.template
    const downloadVariant: VariantProperties = {
      strategy_id: matchedVariant?.strategy_id,
      framing: matchedVariant?.framing,
      template: renderedTemplate || draft?.packaging?.template || effectiveTemplate || undefined,
      outro_applied: matchedJob?.result?.outro_applied,
      render_variant: matchedVariant?.automotion_beta?.enhanced_job_id === jobId
        ? 'automotion_enhanced'
        : (renderedTemplate || draft?.packaging ? 'packaging_only' : 'raw'),
      automotion_available: automotionAvailable,
    }
    try {
      if (isDesktopDownload()) {
        await observeStudioDownload(() => saveStudioExport(projectId, jobId), projectId, jobId, downloadVariant)
        markOutputTaken(projectId)
        acToast.success(t('已保存到下载文件夹'))
      } else {
        markOutputTaken(projectId)
        studioDownloadRequested(projectId, jobId, downloadVariant)
        const a = document.createElement('a')
        a.href = studioApi.video(projectId, jobId, true)
        a.download = ''
        document.body.appendChild(a)
        a.click()
        a.remove()
      }
    } catch (e) {
      setError(t(errorText(e)))
    } finally {
      setDownloadingMp4(false)
    }
  }, [draft?.packaging, effectiveTemplate, jobs, projectId, selectedVariant, setError, workspace.output_variants])

  // Auto-save to disk as soon as a newly triggered Export MP4 job completes!
  useEffect(() => {
    if (!pendingDownloadJobId) return
    const finished = jobs.find(j => j.job_id === pendingDownloadJobId)
    if (!finished) return
    if (finished.status === 'completed') {
      setPendingDownloadJobId(null)
      void triggerDownloadJob(finished.job_id)
    } else if (finished.status === 'failed') {
      setPendingDownloadJobId(null)
      setError(t(finished.error || '渲染失败'))
    }
  }, [jobs, pendingDownloadJobId, triggerDownloadJob, setError])

  // Auto-open Publish Preview once a re-render triggered by Publish finishes.
  useEffect(() => {
    if (!pendingPublishJobId) return
    const finished = jobs.find(j => j.job_id === pendingPublishJobId)
    if (!finished) return
    if (finished.status === 'completed') {
      setPendingPublishJobId(null)
      navigateToPublish(studioPublishPreviewPath(projectId, draftId, finished.job_id, variantId))
    } else if (finished.status === 'failed') {
      setPendingPublishJobId(null)
      setError(t(finished.error || '渲染失败'))
    }
  }, [jobs, pendingPublishJobId, navigateToPublish, projectId, draftId, variantId, setError])

  const exportAndSaveMp4 = useCallback(async (opts?: { cleanSource?: boolean }) => {
    const cleanSource = Boolean(opts?.cleanSource)
    if (!cleanSource && !exportOutdated) {
      if (!dirty && currentJob?.status === 'completed' && !currentJob.clean_source) {
        await triggerDownloadJob(currentJob.job_id)
        return
      }
    }
    await perform('render', async () => {
      const savedDraft = await saveNow()
      const job = await studioApi.export(projectId, savedDraft.id, savedDraft.revision, savedDraft, cleanSource ? undefined : variantId, cleanSource ? { cleanSource: true } : undefined)
      setPendingDownloadJobId(job.job_id)
      if (!cleanSource) {
        setSearchParams({ ...(variantId && { variant: variantId }), export: job.job_id }, { replace: true })
      }
      refresh()
    })
  }, [exportOutdated, dirty, currentJob, triggerDownloadJob, perform, saveNow, projectId, variantId, setSearchParams, refresh])

  const rerenderForPreview = useCallback(async () => {
    await perform('render', async () => {
      const savedDraft = await saveNow()
      const job = await studioApi.export(projectId, savedDraft.id, savedDraft.revision, savedDraft, variantId)
      setSearchParams({ ...(variantId && { variant: variantId }), export: job.job_id }, { replace: true })
      refresh()
    })
  }, [perform, saveNow, projectId, variantId, setSearchParams, refresh])

  const openPublish = useCallback(async () => {
    if (!draft || !previewJob) return
    if (!exportOutdated && !dirty) {
      navigateToPublish(studioPublishPreviewPath(projectId, draft.id, previewJob.job_id, variantId))
      return
    }
    await perform('render', async () => {
      const savedDraft = await saveNow()
      const job = await studioApi.export(projectId, savedDraft.id, savedDraft.revision, savedDraft, variantId)
      setPendingPublishJobId(job.job_id)
      setSearchParams({ ...(variantId && { variant: variantId }), export: job.job_id }, { replace: true })
      refresh()
    })
  }, [draft, previewJob, exportOutdated, dirty, navigateToPublish, projectId, variantId, perform, saveNow, setSearchParams, refresh])

  return {
    jobs,
    selectedVariant,
    previewJob,
    effectiveTemplate,
    exportOutdated,
    currentJob,
    active,
    coverVariant,
    downloadingMp4,
    showNleModal,
    setShowNleModal,
    nleBusy,
    setNleBusy,
    perform,
    exportAndSaveMp4,
    rerenderForPreview,
    openPublish,
  }
}
