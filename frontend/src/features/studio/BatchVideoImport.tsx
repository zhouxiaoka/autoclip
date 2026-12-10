import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router-dom'
import { t } from '../../i18n'
import { Btn } from '../../ui'
import { featureSnapshot, flagAssigned, flagEnabled } from '../../analytics/flags'
import { telemetryId } from '../../analytics/workflow'
import { errorText, studioApi } from './api'
import { isLowSpecHardware, submissionBlock } from './importReadiness'
import {
  batchImportBody, BatchImportQueue, hasImportOperationRandom, importOperationId, isBatchProjectId,
  type BatchItem, type DurableImportQueue, type DurableQueueItem,
} from './batchImportQueue'
import PlatformPicker from './PlatformPicker'
import ImportPreferences from './ImportPreferences'
import { templateImportFields } from './TemplatePicker'
import { hasSuccessHistory } from './platformMemory'
import type { GenerationState } from './types'
import {
  discardNativeImportSelections,
  linkNativeImportItem,
  nativeDesktopAvailable,
  pickNativeImportFiles,
} from './nativeImport'

export const batchSession = new BatchImportQueue()
const guard = (event: BeforeUnloadEvent) => {
  if (!batchSession.items.some(item => ['waiting', 'blocked', 'uploading', 'unknown'].includes(item.status))) return
  event.preventDefault(); event.returnValue = ''
}
// The guard outlives the route, just like the in-memory File objects. A restart requires re-selection.
if (typeof window !== 'undefined') window.addEventListener('beforeunload', guard)

function duration(file: File): Promise<number | null> {
  return new Promise(resolve => {
    let url = '', done = false
    const video = document.createElement('video')
    const finish = (seconds: number | null) => {
      if (done) return; done = true
      clearTimeout(timer); video.onloadedmetadata = null; video.onerror = null
      video.removeAttribute('src'); video.load()
      if (url) URL.revokeObjectURL(url)
      resolve(seconds)
    }
    const timer = setTimeout(() => finish(null), 5000)
    video.onloadedmetadata = () => finish(Number.isFinite(video.duration) && video.duration > 0 ? video.duration : null)
    video.onerror = () => finish(null)
    try { url = URL.createObjectURL(file); video.preload = 'metadata'; video.src = url }
    catch { finish(null) }
  })
}

export default function BatchVideoImport({ onClose, onImported }: { onClose: () => void; onImported: () => Promise<void> }) {
  useTranslation()
  const navigate = useNavigate()
  const [, refresh] = useState(0)
  const [agreed, setAgreed] = useState(false)
  const [longAgreed, setLongAgreed] = useState(false)
  const [error, setError] = useState('')
  const [states, setStates] = useState<Record<string, GenerationState['status']>>({})
  const [remote, setRemote] = useState<DurableImportQueue | null>(null)
  const [persistentBusy, setPersistentBusy] = useState(false)
  const [uploadProgress, setUploadProgress] = useState<Record<string, number>>({})
  const persistentBatchKey = useRef('')
  const submissionLock = useRef(false)
  const durableSubmission = useRef(false)
  const pauseRequested = useRef(false)
  const queue = batchSession
  const settings = queue.settings
  useEffect(() => {
    const unsubscribe = queue.subscribe(() => refresh(value => value + 1))
    return () => { unsubscribe(); queue.pause() }
  }, [queue])
  const refreshQueue = async () => {
    try { setRemote(await studioApi.importQueue()) } catch { /* web/old backend keeps the window queue */ }
  }
  useEffect(() => {
    let active = true
    const load = async () => {
      try {
        const next = await studioApi.importQueue()
        if (active) setRemote(next)
      } catch { /* capability-gated by readiness; no user-facing error here */ }
    }
    void load()
    const timer = setInterval(() => void load(), 3000)
    return () => { active = false; clearInterval(timer) }
  }, [])
  useEffect(() => {
    let active = true
    for (const item of queue.items.filter(value => value.status === 'waiting' && value.duration === null && !value.nativeSelectionId)) {
      void duration(item.file).then(seconds => { if (active) queue.change(item.id, { duration: seconds }) })
    }
    return () => { active = false }
  }, [queue])
  useEffect(() => {
    let active = true, inFlight = false
    let controller: AbortController | null = null
    const poll = async () => {
      if (inFlight) return
      inFlight = true; controller = new AbortController()
      const signal = controller.signal
      const timeout = setTimeout(() => controller?.abort(), 10000)
      const submitted = queue.items.filter(item => item.status === 'submitted' && item.projectId)
      try { await Promise.all(submitted.map(async item => {
        try {
          const workspace = await studioApi.get(item.projectId!, signal)
          if (active && workspace.generation?.status) setStates(previous => ({ ...previous, [item.projectId!]: workspace.generation!.status }))
        } catch { /* A failed read is not a failed production or permission to re-import. */ }
      })) } finally { clearTimeout(timeout); inFlight = false }
    }
    void poll()
    const timer = setInterval(() => void poll(), 5000)
    return () => { active = false; controller?.abort(); clearInterval(timer) }
  }, [queue])

  const start = async () => {
    if (!agreed || queue.running || submissionLock.current || !settings) return
    if (!settings.platforms.length) { setError('batchImport.platforms'); return }
    if (settings.platforms.includes('youtube_long') && !longAgreed) { setError('batchImport.longConfirm'); return }
    setError('')
    submissionLock.current = true
    pauseRequested.current = false
    queue.resumeSubmission()
    queue.running = true
    queue.notify()
    setPersistentBusy(true)
    try {
      let report
      try { report = await studioApi.readiness() }
      catch { setError('batchImport.readinessUnknown'); return }
      if (pauseRequested.current) { setError('batchImport.paused'); return }
      durableSubmission.current = report?.persistent_batch_import === true
      if (durableSubmission.current) {
        let queueBefore
        try { queueBefore = await studioApi.importQueue() }
        catch { setError('batchImport.persistentQueueUnavailable'); return }
        if (!queueBefore || !Array.isArray(queueBefore.batches)) {
          setError('batchImport.persistentQueueUnavailable'); return
        }
        if (queueBefore.coordinator && queueBefore.coordinator !== 'running') {
          try { queueBefore = await studioApi.controlImportQueue('recover') }
          catch { setError('batchImport.persistentQueueUnavailable'); return }
          if (queueBefore?.coordinator && queueBefore.coordinator !== 'running') {
            setError('batchImport.persistentQueueUnavailable'); return
          }
        }
        if (!report.checks?.analysis || !report.checks.transcription || !report.checks.visual || !report.checks.ffmpeg) {
          setError('batchImport.readinessUnknown'); return
        }
        if (!hasImportOperationRandom()) { setError('batchImport.secureRandomUnavailable'); return }
        queue.revalidate()
        const items = queue.items.filter(item => item.status === 'waiting')
        let invalid = false
        for (const item of items) {
          const first = !hasSuccessHistory() && (item.duration === null || item.duration > 1800)
          if (item.window === 'review' && first) { queue.block(item.id, 'batchImport.windowRequired'); invalid = true; continue }
          if (settings.platforms.every(platform => platform === 'youtube_long') && item.duration !== null && item.duration < 180) {
            queue.block(item.id, 'batchImport.tooShort'); invalid = true; continue
          }
          const reason = submissionBlock(report, !!item.subtitle || !!item.nativeSubtitleName, true, { source: 'file' })
          if (reason) { queue.block(item.id, `batchImport.${reason}`); invalid = true }
        }
        if (invalid || !items.length) return
        const snapshot = {
          options: { ...settings.options, source_window: null },
          platforms: [...settings.platforms],
        }
        const template = templateImportFields(flagEnabled('pkg_templates_v1'), snapshot.options.html_template, undefined).html_template
        const baseFeatures = featureSnapshot()
        const features = isLowSpecHardware() && !flagAssigned('render_top_first')
          ? { ...baseFeatures, render_top_first: 'top3' as const }
          : baseFeatures
        const options = {
          ...snapshot.options,
          platforms: snapshot.platforms,
          auto_start: true,
          source_window: null,
          ...(template ? { html_template: template } : {}),
        }
        const waitingIds = new Set(items.map(item => item.clientId))
        const acceptedBatch = queueBefore.batches.find(batch => Array.isArray(batch.items) &&
          items.every(item => batch.items.some(remote => remote.id === item.clientId)))
        const partiallyAccepted = !acceptedBatch && queueBefore.batches.some(batch => Array.isArray(batch.items) &&
          batch.items.some(remote => waitingIds.has(remote.id)))
        if (partiallyAccepted) {
          setError('batchImport.persistentQueueUnavailable'); return
        }
        const unfinished = (batch: DurableImportQueue['batches'][number]) => Array.isArray(batch.items) &&
          batch.items.some(item => !['completed', 'partial', 'failed', 'cancelled'].includes(item.status))
        const hasOtherBacklog = acceptedBatch
          ? queueBefore.batches.some(batch => batch.id !== acceptedBatch.id && unfinished(batch))
          : queueBefore.batches.some(unfinished)
        let batch: DurableImportQueue['batches'][number]
        const effectiveWindow = (item: BatchItem) =>
          item.window === 'review' && hasSuccessHistory() ? 'full' as const : item.window
        if (acceptedBatch) {
          batch = acceptedBatch
          const remoteById = new Map(batch.items.map(item => [item.id, item]))
          for (const item of items) {
            if (pauseRequested.current) break
            const remoteItem = remoteById.get(item.clientId)
            const sourceWindow = effectiveWindow(item)
            if (remoteItem && remoteItem.source_window !== sourceWindow) {
              await studioApi.patchImportQueueItem(remoteItem.id, { source_window: sourceWindow })
            }
          }
          if (!hasOtherBacklog && queueBefore.desired_state !== 'running' && !pauseRequested.current) {
            queueBefore = await studioApi.controlImportQueue('start')
            if (pauseRequested.current) await studioApi.controlImportQueue('pause')
          }
        } else {
          if (!persistentBatchKey.current) persistentBatchKey.current = importOperationId()
          batch = await studioApi.createImportQueueBatch({
            batch_key: persistentBatchKey.current,
            name: `${items[0].file.name.replace(/\.[^.]+$/, '').slice(0, 170)}${items.length > 1 ? ` +${items.length - 1}` : ''}`,
            options,
            features,
            items: items.map(item => ({
              id: item.clientId,
              name: item.file.name,
              extension: (item.file.name.match(/\.[^.]+$/)?.[0] || '').toLowerCase(),
              size: item.nativeSize ?? item.file.size,
              duration: item.duration,
              // "Review" means "ask only the first-time long-source user"; an
              // experienced user has already opted into full long jobs.
              source_window: effectiveWindow(item),
            })),
            start_immediately: !hasOtherBacklog && !pauseRequested.current,
          })
          if (pauseRequested.current) await studioApi.controlImportQueue('pause')
        }
        const remoteById = new Map(batch.items.map(item => [item.id, item]))
        let uploadFailure = ''
        for (const snapshotItem of items) {
          if (pauseRequested.current || !queue.maySubmit()) break
          const item = queue.items.find(value => value.id === snapshotItem.id)
          if (!item || item.status !== 'waiting') {
            const remoteItem = remoteById.get(snapshotItem.clientId)
            if (remoteItem && item?.status === 'cancelled') {
              await studioApi.deleteImportQueueItem(remoteItem.id).catch(() => undefined)
            }
            continue
          }
          const remoteItem = remoteById.get(item.clientId)
          if (!remoteItem) continue
          queue.items = queue.items.map(value => value.id === item.id ? { ...value, status: 'uploading', issue: undefined } : value)
          queue.notify()
          try {
            if (item.nativeSelectionId && !['ready', 'importing', 'processing', 'completed', 'partial'].includes(remoteItem.status)) {
              await linkNativeImportItem(remoteItem.id, item.nativeSelectionId, { deferReady: Boolean(item.subtitle) })
              if (item.subtitle) await studioApi.uploadImportQueueSubtitle(remoteItem.id, item.subtitle)
            } else if (!item.nativeSelectionId) {
              await studioApi.uploadImportQueueSource(remoteItem.id, item.file, item.subtitle, ratio => {
                setUploadProgress(previous => ({ ...previous, [remoteItem.id]: ratio }))
              })
            }
            queue.items = queue.items.map(value => value.id === item.id ? { ...value, status: 'submitted', issue: undefined } : value)
            setUploadProgress(previous => ({ ...previous, [remoteItem.id]: 1 }))
            void onImported().catch(() => undefined)
          } catch {
            uploadFailure ||= 'batchImport.failedHint'
            // Metadata is already durable. The remote item now owns re-selection;
            // starting this local batch again must not conflict with its batch key.
            queue.items = queue.items.map(value => value.id === item.id ? { ...value, status: 'submitted', issue: 'batchImport.failedHint' } : value)
          }
          queue.notify()
        }
        await refreshQueue()
        if (uploadFailure) setError(uploadFailure)
        else if (pauseRequested.current) setError('batchImport.paused')
        else if (hasOtherBacklog && queueBefore.desired_state !== 'running') setError('batchImport.existingQueuePaused')
        return
      }
      if (report.batch_import_receipts !== true) {
        for (const item of queue.items.filter(value => value.status === 'waiting')) {
          queue.block(item.id, 'batchImport.backendUpgradeRequired')
        }
        setError('batchImport.backendUpgradeRequired')
        return
      }
      if (queue.items.some(item => item.nativeSelectionId)) {
        for (const item of queue.items.filter(value => value.nativeSelectionId)) {
          queue.block(item.id, 'batchImport.nativeUnavailable')
        }
        setError('batchImport.nativeUnavailable')
        return
      }
      queue.running = false
      queue.notify()
      await queue.start(async (item, snapshot) => {
        // Each file has its own window decision. Unknown metadata never means automatic whole-file consent.
        const first = !hasSuccessHistory() && (item.duration === null || item.duration > 1800)
        if (item.window === 'review' && first) return { status: 'blocked', issue: 'batchImport.windowRequired' }
        if (snapshot.platforms.every(platform => platform === 'youtube_long') && item.duration !== null && item.duration < 180) {
          return { status: 'blocked', issue: 'batchImport.tooShort' }
        }
        let itemReport
        try { itemReport = await studioApi.readiness() }
        catch { return { status: 'blocked', issue: 'batchImport.readinessUnknown' } }
        if (!itemReport?.checks?.analysis || !itemReport.checks.transcription || !itemReport.checks.visual || !itemReport.checks.ffmpeg) {
          return { status: 'blocked', issue: 'batchImport.readinessUnknown' }
        }
        if (itemReport.persistent_batch_import === true) {
          return { status: 'blocked', issue: 'batchImport.persistentQueueUnavailable' }
        }
        if (itemReport.batch_import_receipts !== true) return { status: 'blocked', issue: 'batchImport.backendUpgradeRequired' }
        const reason = submissionBlock(itemReport, !!item.subtitle || !!item.nativeSubtitleName, true, { source: 'file' })
        if (reason) return { status: 'blocked', issue: `batchImport.${reason}` }
        if (!queue.maySubmit()) return { status: 'blocked', issue: 'batchImport.paused' }
        if (!hasImportOperationRandom()) return { status: 'blocked', issue: 'batchImport.secureRandomUnavailable' }
        const template = templateImportFields(flagEnabled('pkg_templates_v1'), snapshot.options.html_template, undefined).html_template
        const baseFeatures = featureSnapshot()
        const features = isLowSpecHardware() && !flagAssigned('render_top_first')
          ? { ...baseFeatures, render_top_first: 'top3' as const }
          : baseFeatures
        const body = batchImportBody(item, snapshot, telemetryId(), features, template)
        try {
          const receipt = await studioApi.import(body)
          if (!isBatchProjectId(receipt?.project_id)) return { status: 'unknown', issue: 'batchImport.unknownHint' }
          void onImported().catch(() => undefined)
          return { projectId: receipt.project_id }
        } catch (error) {
          const response = (error as { response?: { status?: number; data?: { detail?: { import_state?: unknown } } } } | null)?.response
          if (response?.data?.detail?.import_state === 'unknown') return { status: 'unknown', issue: 'batchImport.unknownHint' }
          if (typeof response?.status === 'number') return { status: 'failed', issue: 'batchImport.failedHint' }
          return { status: 'unknown', issue: 'batchImport.unknownHint' }
        }
      })
    } catch (cause) {
      const response = (cause as { response?: { data?: { detail?: { message?: string } } } })?.response
      setError(response?.data?.detail?.message || errorText(cause))
    } finally {
      submissionLock.current = false
      durableSubmission.current = false
      queue.running = false
      queue.notify()
      setPersistentBusy(false)
    }
  }
  const chooseSubtitle = (item: BatchItem, picked?: File) => {
    if (!picked) return
    if (!picked.name.toLowerCase().endsWith('.srt') || !picked.size || picked.size > 2 * 1024 * 1024) {
      setError('batchImport.subtitleInvalid'); return
    }
    setError(''); queue.change(item.id, { subtitle: picked })
  }
  const editable = (item: BatchItem) => !queue.running && ['waiting', 'blocked'].includes(item.status)
  const acceptedLocalBatch = Boolean(remote?.batches?.some(batch => Array.isArray(batch.items) &&
    queue.items.some(item => batch.items.some(remoteItem => remoteItem.id === item.clientId))))
  const remoteItems = Array.isArray(remote?.batches)
    ? remote.batches.flatMap(batch => Array.isArray(batch.items) ? batch.items : [])
    : []
  const terminalCount = remoteItems.filter(item => ['completed', 'partial', 'failed', 'cancelled'].includes(item.status)).length
  const refreshAfterRemoteAction = async (
    action: () => Promise<unknown>,
    isCurrent: () => boolean = () => true,
  ) => {
    setPersistentBusy(true)
    try {
      await action()
      if (isCurrent()) await refreshQueue()
    } catch (cause) {
      if (isCurrent()) setError(errorText(cause))
    }
    finally { setPersistentBusy(false) }
  }
  const pauseSubmission = async () => {
    pauseRequested.current = true
    queue.pause()
    if (!durableSubmission.current) return
    try { await studioApi.controlImportQueue('pause') }
    catch (cause) { setError(errorText(cause)) }
  }
  const reselectRemoteSource = async (item: DurableQueueItem, picked?: File) => {
    if (!picked) return
    if (!picked.name || !picked.size) { setError('batchImport.invalid'); return }
    setError('')
    await refreshAfterRemoteAction(() => studioApi.uploadImportQueueSource(item.id, picked, null, ratio => {
      setUploadProgress(previous => ({ ...previous, [item.id]: ratio }))
    }))
  }
  const reselectLinkedSource = async (item: DurableQueueItem) => {
    try {
      const candidates = await pickNativeImportFiles()
      if (!candidates.length) return
      if (candidates.length !== 1) {
        setError('batchImport.oneVideo')
        await discardNativeImportSelections(candidates.map(candidate => candidate.selection_id))
        return
      }
      setPersistentBusy(true)
      try {
        await linkNativeImportItem(item.id, candidates[0].selection_id)
        await refreshQueue()
      } finally {
        setPersistentBusy(false)
      }
    } catch (cause) {
      setError(errorText(cause))
    }
  }
  const remoteIssue = (issue: string) => {
    if (issue === 'restart_paused') return t('batchImport.restartPaused')
    if (issue === 'source_window_required') return t('batchImport.windowRequired')
    if (issue === 'transcription_not_ready') return t('batchImport.transcription')
    if (issue === 'queue_result_unknown') return t('batchImport.unknownHint')
    if (issue === 'missing_source') return t('batchImport.sourceMissing')
    if (issue === 'source_changed') return t('batchImport.sourceChanged')
    return issue
  }
  return <section className="ac-creative-import" aria-labelledby="batch-import-title">
    <h1 id="batch-import-title" className="ac-title">{t('batchImport.title')}</h1>
    <p className="studio-muted">{t('batchImport.hint')}</p>
    <p className="studio-muted" role="note">{t('batchImport.lifecycle')}</p>
    {settings && <div className="studio-import-box">
      <PlatformPicker value={settings.platforms} disabled={queue.running || acceptedLocalBatch} onChange={platforms => {
        if (queue.running || acceptedLocalBatch) return
        settings.platforms = [...platforms]; setAgreed(false); setLongAgreed(false); queue.notify()
      }} />
      <fieldset disabled={queue.running || acceptedLocalBatch} style={{ border: 0, padding: 0, margin: 0 }}>
        <details className="studio-details"><summary>{t('batchImport.options')}</summary>
          <div className="batch-import-preferences">
            <ImportPreferences value={settings.options} onChange={options => {
              if (queue.running || acceptedLocalBatch) return
              settings.options = { ...options, source_window: null }; setAgreed(false); queue.notify()
            }} />
          </div>
        </details>
        <details className="studio-details batch-import-instructions">
          <summary>{t('有特别要求？（选填）')}</summary>
          <label className="studio-field">
            <span className="studio-sr">{t('制作要求')}</span>
            <textarea
              aria-label={t('制作要求')}
              placeholder={t('例如：保留完整观点或挑战过程')}
              maxLength={1000}
              value={settings.options.instruction}
              onChange={event => {
                if (queue.running || acceptedLocalBatch) return
                settings.options = { ...settings.options, instruction: event.target.value }
                setAgreed(false)
                queue.notify()
              }}
            />
          </label>
        </details>
      </fieldset>
      <ol className="batch-import-list">
        {queue.items.map(item => <li key={item.id} data-batch-id={item.id} className="batch-import-item">
          <div className="batch-import-summary">
            <strong className="batch-import-name" title={item.file.name}>{item.file.name}</strong>
            <span className="batch-import-status" role="status">{t(`batchImport.status.${item.status}`)}{item.projectId && states[item.projectId] ? ` · ${t(`batchImport.production.${states[item.projectId]}`)}` : ''}</span>
            {item.nativeSubtitleName && <small className="studio-muted">{t('batchImport.siblingSubtitle', { name: item.nativeSubtitleName })}</small>}
          </div>
          <div className="batch-import-controls">
            {editable(item) && <>
              <label className="studio-field batch-import-window">{t('batchImport.window')}
                <select value={item.window} onChange={event => queue.change(item.id, { window: event.target.value as BatchItem['window'] })}>
                  <option value="review">{t('batchImport.windowAuto')}</option><option value="first">{t('batchImport.windowFirst')}</option><option value="full">{t('batchImport.windowFull')}</option>
                </select>
              </label>
              <label className="studio-link batch-import-subtitle" title={item.subtitle?.name}>{item.subtitle ? item.subtitle.name : t('batchImport.subtitle')}<input type="file" aria-label={t('batchImport.subtitle')} accept=".srt" onChange={event => { chooseSubtitle(item, event.target.files?.[0]); event.target.value = '' }} /></label>
              {item.subtitle && <Btn size="sm" onClick={() => queue.change(item.id, { subtitle: null })}>{t('batchImport.removeSubtitle')}</Btn>}
            </>}
            {['waiting', 'blocked'].includes(item.status) && <Btn size="sm" onClick={() => {
              if (item.nativeSelectionId) void discardNativeImportSelections([item.nativeSelectionId])
              queue.cancel(item.id)
            }}>{t('batchImport.cancelItem')}</Btn>}
            {item.projectId && <Btn size="sm" onClick={() => { queue.pause(); navigate(`/project/${item.projectId}`) }}>{t('batchImport.project')}</Btn>}
          </div>
          {item.issue && <p className="studio-error batch-import-issue" role="alert">{t(item.issue)}</p>}
        </li>)}
      </ol>
      <label className="studio-field"><span><input type="checkbox" checked={agreed} disabled={queue.running} onChange={event => setAgreed(event.target.checked)} /> {t('batchImport.consent')}</span></label>
      {settings.platforms.includes('youtube_long') && <label className="studio-field"><span><input type="checkbox" checked={longAgreed} disabled={queue.running} onChange={event => setLongAgreed(event.target.checked)} /> {t('batchImport.longConfirm')}</span></label>}
      <div className="studio-actions">
        <Btn variant="cta" loading={queue.running || persistentBusy} disabled={!agreed || queue.running || persistentBusy || !queue.items.some(item => ['waiting', 'blocked'].includes(item.status))} onClick={() => void start()}>{t('batchImport.start')}</Btn>
        {queue.running && <Btn onClick={() => void pauseSubmission()}>{t('batchImport.pause')}</Btn>}
        <Btn disabled={queue.running || persistentBusy} onClick={() => navigate('/settings?section=ai&return_import=1')}>{t('batchImport.settings')}</Btn>
        <Btn disabled={queue.running || persistentBusy} onClick={() => {
          void discardNativeImportSelections(queue.items.flatMap(item => item.nativeSelectionId ? [item.nativeSelectionId] : []))
          queue.clear(); onClose()
        }}>{t('batchImport.clear')}</Btn>
      </div>
    </div>}
    {remoteItems.length > 0 && <div className="studio-import-box batch-persistent-queue" data-testid="persistent-import-queue">
      <div className="batch-persistent-head">
        <div>
          <h2>{t('batchImport.persistentTitle')}</h2>
          <p className="studio-muted">{t('batchImport.persistentHint')}</p>
        </div>
        <span className={`batch-persistent-state ${remote?.desired_state || 'paused'}`} role="status">
          {t(remote?.desired_state === 'running' ? 'batchImport.queueRunning' : 'batchImport.queuePaused')}
        </span>
      </div>
      {remote?.last_error && <p className="studio-muted" role="note">{remoteIssue(remote.last_error)}</p>}
      <ol className="batch-import-list">
        {remoteItems.map(item => <li key={item.id} data-durable-id={item.id} className="studio-file batch-persistent-item">
          <div className="batch-persistent-name">
            <strong title={item.name}>{item.name}</strong>
            <span role="status">{t(`batchImport.durable.${item.status}`)}</span>
            {uploadProgress[item.id] !== undefined && item.status === 'needs_source' && <small>{Math.round(uploadProgress[item.id] * 100)}%</small>}
            {item.subtitle_origin === 'attached_sibling' && <small>{t('batchImport.siblingSubtitleBadge')}</small>}
          </div>
          {item.issue && <p className="studio-error" role="alert">{remoteIssue(item.issue)}</p>}
          <div className="batch-persistent-actions">
            {!['importing', 'processing', 'completed', 'partial', 'cancelled'].includes(item.status) &&
              <select aria-label={t('batchImport.window')} value={item.source_window} disabled={persistentBusy}
                onChange={event => {
                  const sourceWindow = event.target.value as DurableQueueItem['source_window']
                  const requestRevision = queue.bumpWindowRevision(item.id)
                  void refreshAfterRemoteAction(
                    async () => {
                      await studioApi.patchImportQueueItem(item.id, { source_window: sourceWindow })
                      queue.syncWindow(item.id, sourceWindow, requestRevision)
                    },
                    () => queue.windowRevision(item.id) === requestRevision,
                  )
                }}>
                <option value="review">{t('batchImport.windowAuto')}</option>
                <option value="first">{t('batchImport.windowFirst')}</option>
                <option value="full">{t('batchImport.windowFull')}</option>
              </select>}
            {['needs_source', 'missing_source', 'blocked'].includes(item.status) &&
              <label className="studio-link batch-reselect">{t('batchImport.reselect')}
                <input type="file" accept="video/mp4,video/webm,video/quicktime,.mkv,.avi,.m4v,.flv,.ts,.mts,.m2ts,.mpg,.mpeg,.wmv"
                  disabled={persistentBusy} onChange={event => { void reselectRemoteSource(item, event.target.files?.[0]); event.target.value = '' }} />
              </label>}
            {nativeDesktopAvailable() && ['needs_source', 'missing_source', 'blocked'].includes(item.status) &&
              <Btn size="sm" disabled={persistentBusy} onClick={() => void reselectLinkedSource(item)}>{t('batchImport.reselectNative')}</Btn>}
            {item.has_source && (item.status === 'uploading' || !item.has_subtitle) &&
              ['blocked', 'ready', 'uploading'].includes(item.status) &&
              <label className="studio-link batch-reselect">{t('batchImport.subtitle')}
                <input type="file" accept=".srt" disabled={persistentBusy}
                  onChange={event => {
                    const picked = event.target.files?.[0]
                    event.target.value = ''
                    if (picked) void refreshAfterRemoteAction(() => studioApi.uploadImportQueueSubtitle(item.id, picked))
                  }} />
              </label>}
            {['failed', 'partial', 'blocked', 'missing_source'].includes(item.status) &&
              <Btn size="sm" disabled={persistentBusy} onClick={() => void refreshAfterRemoteAction(() => studioApi.retryImportQueueItem(item.id))}>{t('batchImport.retry')}</Btn>}
            {item.project_id &&
              <Btn size="sm" onClick={() => navigate(`/project/${item.project_id}`)}>{t('batchImport.project')}</Btn>}
            {!['importing', 'processing'].includes(item.status) &&
              <Btn size="sm" disabled={persistentBusy} onClick={() => void refreshAfterRemoteAction(() => studioApi.deleteImportQueueItem(item.id))}>{t('batchImport.remove')}</Btn>}
          </div>
        </li>)}
      </ol>
      <div className="studio-actions">
        <Btn variant="cta" disabled={persistentBusy}
          onClick={() => void refreshAfterRemoteAction(() => studioApi.controlImportQueue(remote?.desired_state === 'running' ? 'pause' : 'start'))}>
          {t(remote?.desired_state === 'running' ? 'batchImport.pauseQueue' : 'batchImport.resumeQueue')}
        </Btn>
        {terminalCount > 0 && <Btn disabled={persistentBusy} onClick={() => void refreshAfterRemoteAction(() => studioApi.clearImportQueueTerminal())}>{t('batchImport.clearFinished')}</Btn>}
        <Btn disabled={persistentBusy} onClick={() => navigate('/settings?section=ai&return_import=1')}>{t('batchImport.settings')}</Btn>
        <Btn disabled={persistentBusy} onClick={onClose}>{t('batchImport.closeQueue')}</Btn>
      </div>
    </div>}
    {!settings && remoteItems.length === 0 && <div className="studio-import-box studio-actions">
      <Btn onClick={onClose}>{t('batchImport.closeQueue')}</Btn>
    </div>}
    {error && <p className="studio-error" role="alert">{t(error)}</p>}
  </section>
}
