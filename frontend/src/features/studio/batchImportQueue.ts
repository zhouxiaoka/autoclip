import type { ImportOptions } from './types'
import { isVideoFile } from './pasteStart'
import type { NativeImportCandidate } from './nativeImport'

export type BatchStatus = 'waiting' | 'uploading' | 'submitted' | 'invalid' | 'blocked' | 'unknown' | 'failed' | 'cancelled'
export type BatchItem = {
  id: number; clientId: string; file: File; subtitle: File | null; status: BatchStatus; projectId?: string
  duration: number | null; window: 'review' | 'full' | 'first'; issue?: string
  nativeSelectionId?: string
  nativeSubtitleName?: string | null
  nativeSize?: number
}
export type BatchSettings = { options: ImportOptions; platforms: string[] }
export type BatchOutcome = { projectId: string } | { issue: string; status: 'blocked' | 'unknown' | 'failed' }

export type DurableQueueStatus =
  | 'needs_source' | 'missing_source' | 'uploading' | 'ready' | 'importing' | 'processing'
  | 'completed' | 'partial' | 'failed' | 'blocked' | 'unknown' | 'cancelled'

export type DurableQueueItem = {
  id: string
  batch_id: string
  name: string
  status: DurableQueueStatus
  issue: string
  project_id?: string | null
  duration?: number | null
  source_window: 'review' | 'first' | 'full'
  has_managed_source: boolean
  has_source?: boolean
  source_kind?: 'managed' | 'linked' | 'none'
  source_available?: boolean
  has_subtitle: boolean
  subtitle_origin?: 'asr' | 'attached' | 'attached_sibling' | 'platform' | ''
  created_at: string
  updated_at: string
}

export type DurableQueueBatch = {
  id: string
  name: string
  options: ImportOptions
  created_at: string
  items: DurableQueueItem[]
}

export type DurableImportQueue = {
  desired_state: 'running' | 'paused'
  coordinator?: 'running' | 'unavailable'
  last_error: string
  updated_at: string
  batches: DurableQueueBatch[]
  counts: Record<DurableQueueStatus, number>
}

export type DurableQueueItemInput = {
  id: string
  name: string
  extension: string
  size?: number | null
  duration?: number | null
  source_window: 'review' | 'first' | 'full'
}

/** Project IDs are opaque single path segments; malformed replies cannot release the next upload. */
export function isBatchProjectId(value: unknown): value is string {
  return typeof value === 'string' && /^[A-Za-z0-9_-]{1,128}$/.test(value)
}

/** Both APIs are secure random sources; randomUUID alone is absent in some HTTP/WebView contexts. */
export function hasImportOperationRandom(): boolean {
  return typeof globalThis.crypto?.randomUUID === 'function' || typeof globalThis.crypto?.getRandomValues === 'function'
}

export function importOperationId(): string {
  const random = globalThis.crypto
  if (typeof random?.randomUUID === 'function') return random.randomUUID()
  if (typeof random?.getRandomValues !== 'function') throw new Error('secure import identifier unavailable')
  const bytes = random.getRandomValues(new Uint8Array(16))
  bytes[6] = (bytes[6] & 0x0f) | 0x40
  bytes[8] = (bytes[8] & 0x3f) | 0x80
  const hex = Array.from(bytes, byte => byte.toString(16).padStart(2, '0')).join('')
  return `${hex.slice(0,8)}-${hex.slice(8,12)}-${hex.slice(12,16)}-${hex.slice(16,20)}-${hex.slice(20)}`
}

/** Window-only queue. A lost initial POST response is not an idempotent retry contract. */
export class BatchImportQueue {
  items: BatchItem[] = []
  settings: BatchSettings | null = null
  running = false
  private paused = false
  private windowRevisions: Record<string, number> = {}
  private nextId = 0
  private listeners = new Set<() => void>()
  subscribe = (listener: () => void) => { this.listeners.add(listener); return () => { this.listeners.delete(listener) } }
  notify = () => { for (const listener of this.listeners) listener() }
  add(files: File[], settings: BatchSettings) {
    if (this.running || this.items.length) return
    this.settings = { options: { ...settings.options, source_window: null }, platforms: [...settings.platforms] }
    this.items = files.map(file => ({ id: ++this.nextId,
      clientId: hasImportOperationRandom() ? importOperationId() : `item-${Date.now()}-${this.nextId}`,
      file, subtitle: null, duration: null, window: 'review',
      status: isVideoFile(file) && file.size > 0 ? 'waiting' : 'invalid', issue: isVideoFile(file) && file.size > 0 ? undefined : 'batchImport.invalid' }))
    this.notify()
  }
  addNative(candidates: NativeImportCandidate[], settings: BatchSettings) {
    if (this.running || this.items.length || !candidates.length) return false
    this.settings = { options: { ...settings.options, source_window: null }, platforms: [...settings.platforms] }
    this.items = candidates.map(candidate => {
      const id = ++this.nextId
      return {
        id,
        clientId: hasImportOperationRandom() ? importOperationId() : `item-${Date.now()}-${id}`,
        file: new File([], candidate.name),
        subtitle: null,
        nativeSelectionId: candidate.selection_id,
        nativeSubtitleName: candidate.subtitle_name || null,
        nativeSize: candidate.size,
        duration: null,
        window: 'review',
        status: 'waiting',
      }
    })
    this.notify()
    return true
  }
  change(id: number, changes: Partial<Pick<BatchItem, 'subtitle' | 'window' | 'duration'>>) {
    if (this.running) return
    const target = this.items.find(item => item.id === id && ['waiting', 'blocked'].includes(item.status))
    if (target && changes.window !== undefined) {
      this.bumpWindowRevision(target.clientId)
    }
    this.items = this.items.map(item => item.id === id && ['waiting', 'blocked'].includes(item.status) ? { ...item, ...changes, status: 'waiting', issue: undefined } : item)
    this.notify()
  }
  windowRevision(clientId: string) {
    return this.windowRevisions[clientId] ?? 0
  }
  bumpWindowRevision(clientId: string) {
    const revision = this.windowRevision(clientId) + 1
    this.windowRevisions[clientId] = revision
    return revision
  }
  syncWindow(clientId: string, window: BatchItem['window'], expectedRevision: number) {
    if (this.windowRevision(clientId) !== expectedRevision) return false
    this.items = this.items.map(item => item.clientId === clientId ? { ...item, window } : item)
    this.notify()
    return true
  }
  cancel(id: number) {
    this.items = this.items.map(item => item.id === id && ['waiting', 'blocked'].includes(item.status) ? { ...item, status: 'cancelled' } : item)
    this.notify()
  }
  block(id: number, issue: string) {
    this.items = this.items.map(item => item.id === id && ['waiting', 'blocked'].includes(item.status)
      ? { ...item, status: 'blocked', issue } : item)
    this.notify()
  }
  revalidate() {
    this.items = this.items.map(item => ['waiting', 'blocked'].includes(item.status)
      ? { ...item, status: 'waiting', issue: undefined } : item)
    this.notify()
  }
  pause = () => { this.paused = true; this.notify() }
  resumeSubmission = () => { this.paused = false; this.notify() }
  maySubmit = () => !this.paused
  clear() {
    if (this.running) return
    this.items = []
    this.settings = null
    this.windowRevisions = {}
    this.notify()
  }
  async start(worker: (item: BatchItem, settings: BatchSettings) => Promise<BatchOutcome>) {
    if (this.running || !this.settings) return
    this.running = true; this.paused = false; this.notify()
    const settings = { options: { ...this.settings.options }, platforms: [...this.settings.platforms] }
    try {
      for (const selected of this.items) {
        if (this.paused) break
        const item = this.items.find(value => value.id === selected.id)!
        if (!['waiting', 'blocked'].includes(item.status)) continue
        // Lock immediately, including the readiness probe; clicks cannot duplicate a POST.
        this.items = this.items.map(value => value.id === item.id ? { ...value, status: 'uploading', issue: undefined } : value)
        this.notify()
        let outcome: BatchOutcome
        try { outcome = await worker({ ...item }, settings) }
        catch { outcome = { status: 'unknown', issue: 'batchImport.unknownHint' } }
        if ('projectId' in outcome && !isBatchProjectId(outcome.projectId)) {
          outcome = { status: 'unknown', issue: 'batchImport.unknownHint' }
        }
        this.items = this.items.map(value => value.id !== item.id ? value : 'projectId' in outcome
          ? { ...value, status: 'submitted', projectId: outcome.projectId, issue: undefined }
          : { ...value, ...outcome })
        this.notify()
        // An unresolved submission stops the queue. Never automatically replay it or spend on more files.
        if (!('projectId' in outcome)) break
      }
    } finally { this.running = false; this.notify() }
  }
}

export function batchImportBody(item: BatchItem, settings: BatchSettings, flowId: string, features: object, template: string | undefined): FormData {
  const body = new FormData(), options = settings.options
  body.append('video', item.file)
  body.append('name', item.file.name.replace(/\.[^.]+$/, '').slice(0, 200))
  if (item.subtitle) body.append('subtitle', item.subtitle)
  body.append('goal', options.goal); body.append('language', options.language); body.append('instruction', options.instruction)
  body.append('auto_start', 'true'); body.append('portrait_style', options.portrait_style || 'auto')
  settings.platforms.forEach(platform => body.append('platforms', platform))
  if (options.aspect) body.append('aspect', options.aspect)
  if (options.duration) body.append('duration', String(options.duration))
  if (options.workflow_mode) body.append('workflow_mode', options.workflow_mode)
  if (options.motion_skin) body.append('motion_skin', options.motion_skin)
  if (template) body.append('html_template', template)
  if (item.window === 'first') { body.append('source_window_start', '0'); body.append('source_window_end', '1800') }
  body.append('features', JSON.stringify(features)); body.append('flow_id', flowId)
  // Independent of analytics IDs; browser-level retransmission reuses this same body.
  body.append('import_operation_id', importOperationId())
  return body
}
