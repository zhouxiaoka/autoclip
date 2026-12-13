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
}
