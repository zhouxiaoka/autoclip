import api from '../services/api'

export interface PublishPlatformResult {
  platform: string
  status: 'completed' | 'failed' | 'scheduled' | 'pending' | 'cancelled' | string
  url?: string | null
  error?: string | null
}

export interface UnifiedPublishRecord {
  record_id: string
  request_id: string
  project_id: string
  project_name: string
  clip_id: string
  output_variant_id?: string | null
  channel: string
  provider: string
  platforms: string[]
  title: string
  visibility: 'private' | 'public' | string
  mode: 'instant' | 'scheduled' | string
  scheduled_at?: string | null
  scheduled_date?: string | null
  status: 'completed' | 'scheduled' | 'submitted' | 'partial' | 'failed' | 'cancelled' | 'interrupted' | string
  created_at: string
  submitted_at: string
  last_synced_at?: string | null
  results: PublishPlatformResult[]
}

export interface ListRecordsParams {
  project_id?: string
  platform?: string
  status?: string
  from?: string
  to?: string
}

export interface BatchScheduleItemInput {
  project_id: string
  clip_id: string
  output_variant_id?: string | null
  channel: string
  platforms: string[]
  visibility: 'private' | 'public'
  scheduled_date?: string | null
  timezone?: string | null
  title?: string | null
  description?: string | null
  preset?: string | null
  user?: string | null
  aspect?: string | null
  tiktok_consent?: boolean
  tid?: number | null
}

export interface BatchScheduleResponse {
  ok: boolean
  batch_id: string
  status: string
  total: number
  completed?: number
  failed?: number
  items?: Array<{
    index: number
    project_id: string
    clip_id: string
    output_variant_id?: string | null
    channel: string
    platforms: string[]
    scheduled_date?: string | null
    status: string
    error?: string | null
  }>
}

export const publishRecordsApi = {
  list: (params?: ListRecordsParams) =>
    api.get('/publish/records', { params }) as Promise<{ records: UnifiedPublishRecord[]; total: number }>,

  sync: (body?: { project_id?: string; record_ids?: string[] }) =>
    api.post('/publish/records/sync', body || {}) as Promise<{
      ok: boolean
      synced_count: number
      records: UnifiedPublishRecord[]
    }>,

  retry: (recordId: string, body?: { platforms?: string[]; project_id?: string }) =>
    api.post(`/publish/records/${encodeURIComponent(recordId)}/retry`, body || {}) as Promise<{
      ok: boolean
      record_id: string
      channel: string
      platforms: string[]
      job_id?: string
      status?: string
    }>,

  cancel: (recordId: string, projectId?: string) =>
    api.delete(`/publish/records/${encodeURIComponent(recordId)}`, {
      params: projectId ? { project_id: projectId } : undefined,
    }) as Promise<{ ok: boolean; record_id?: string; status: string }>,

  batchSchedule: (items: BatchScheduleItemInput[]) =>
    api.post('/publish/batch-schedule', { items }) as Promise<BatchScheduleResponse>,

  batchScheduleStatus: (batchId: string) =>
    api.get(`/publish/batch-schedule/${encodeURIComponent(batchId)}`) as Promise<BatchScheduleResponse>,
}
