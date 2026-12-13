import api from '../services/api'
import type { BilibiliPartition } from './bilibiliApi'
import type { CapabilityRegistry } from './publishCapabilities'
import type { PlatformResult, UploadPostProfile } from './uploadPostApi'

export type ConnectorMode = 'direct' | 'overseas_gateway' | 'local_launcher'
export type GatewayId = 'bilibili' | 'bluesky' | 'zernio' | 'upload_post' | 'local_launcher'

export interface PlatformConnectorCard {
  platform: string
  strategy_ids: string[]
  mode: ConnectorMode
  connected: boolean
  gateway: GatewayId | null
  account_label: string
  needs_reconnect: boolean
  creator_upload_url: string | null
}

export interface ZernioAccount {
  account_id: string
  platform: string
  username: string
  display_name: string
  active: boolean
  needs_reconnect: boolean
}

export interface ConnectorsOverview {
  connected_count: number
  connected_strategy_ids: string[]
  overseas_preferred: 'zernio' | 'upload_post'
  platforms: PlatformConnectorCard[]
  capabilities?: CapabilityRegistry
  channels: {
    bilibili: {
      configured: boolean
      source: string
      nickname?: string
      uid?: string
      partitions?: BilibiliPartition[]
      lines?: string[]
    }
    bluesky: {
      configured: boolean
      source: string
      handle: string
      did: string
      pds_url: string
    }
    zernio: {
      configured: boolean
      source: string
      api_key_masked: string
      base_url?: string
      accounts: ZernioAccount[]
      connected_platforms: string[]
      reconnect_platforms: string[]
      error?: string | null
    }
    upload_post: {
      configured: boolean
      source: string
      api_key_masked: string
      user: string
      profiles: UploadPostProfile[]
      connected_platforms: string[]
      reconnect_platforms: string[]
      error?: string | null
    }
  }
}

export interface ZernioPublishJobView {
  job_id: string
  provider?: string
  status: 'queued' | 'running' | 'submitted' | 'scheduled' | 'completed' | 'failed'
  stage?: string
  request_id?: string
  post_id?: string
  accepted_post_id?: string
  warning?: string
  error?: string
  results?: PlatformResult[]
  remote?: {
    ok: boolean
    request_id?: string
    status: string
    final: boolean
    results: PlatformResult[]
    message?: string | null
  }
}

export interface BlueskyPublishJobView {
  job_id: string
  provider?: string
  status: 'queued' | 'running' | 'completed' | 'failed'
  stage?: string
  request_id?: string
  url?: string
  warning?: string
  error?: string
  results?: PlatformResult[]
}

const listeners = new Set<() => void>()

export function onConnectorsChanged(listener: () => void): () => void {
  listeners.add(listener)
  return () => { listeners.delete(listener) }
}

export function notifyConnectorsChanged(): void {
  listeners.forEach((fn) => {
    try { fn() } catch { /* listener failure must not break callers */ }
  })
}

export const connectorsApi = {
  getOverview: (refresh = true): Promise<ConnectorsOverview> =>
    api.get('/publish/connectors', { params: { refresh } }) as unknown as Promise<ConnectorsOverview>,

  saveZernioConfig: (api_key: string): Promise<{
    ok: boolean
    configured: boolean
    source: string
    api_key_masked: string
    accounts: ZernioAccount[]
    connected_platforms: string[]
    reconnect_platforms: string[]
    note?: string | null
  }> => api.put('/publish/zernio/config', { api_key }) as unknown as Promise<{
    ok: boolean
    configured: boolean
    source: string
    api_key_masked: string
    accounts: ZernioAccount[]
    connected_platforms: string[]
    reconnect_platforms: string[]
    note?: string | null
  }>,

  clearZernioConfig: (): Promise<{ ok: boolean; configured: boolean }> =>
    api.delete('/publish/zernio/config') as unknown as Promise<{ ok: boolean; configured: boolean }>,

  startZernio: (
    projectId: string,
    clipId: string,
    body: {
      platforms: string[]
      preset?: string
      output_variant_id?: string
      title?: string
      description?: string
      subtitles?: boolean
      title_card?: boolean
      scheduled_date?: string
      timezone?: string
      visibility?: 'private' | 'public'
      tiktok_consent?: boolean
    },
  ): Promise<{ ok: boolean; job_id: string; status: string }> =>
    api.post(`/publish/zernio/${encodeURIComponent(projectId)}/clips/${encodeURIComponent(clipId)}`, body) as unknown as Promise<{ ok: boolean; job_id: string; status: string }>,

  zernioJob: (jobId: string): Promise<ZernioPublishJobView> =>
    api.get(`/publish/zernio/jobs/${encodeURIComponent(jobId)}`) as unknown as Promise<ZernioPublishJobView>,

  saveBlueskyConfig: (body: { handle: string; app_password: string; pds_url?: string }): Promise<{
    ok: boolean
    configured: boolean
    source: string
    handle: string
    did: string
    pds_url: string
    note?: string | null
  }> => api.put('/publish/bluesky/config', body) as unknown as Promise<{
    ok: boolean
    configured: boolean
    source: string
    handle: string
    did: string
    pds_url: string
    note?: string | null
  }>,

  clearBlueskyConfig: (): Promise<{ ok: boolean; configured: boolean }> =>
    api.delete('/publish/bluesky/config') as unknown as Promise<{ ok: boolean; configured: boolean }>,

  startBluesky: (
    projectId: string,
    clipId: string,
    body: {
      preset?: string
      output_variant_id?: string
      title?: string
      description?: string
      subtitles?: boolean
      title_card?: boolean
      visibility?: 'private' | 'public'
    },
  ): Promise<{ ok: boolean; job_id: string; status: string }> =>
    api.post(`/publish/bluesky/${encodeURIComponent(projectId)}/clips/${encodeURIComponent(clipId)}`, body) as unknown as Promise<{ ok: boolean; job_id: string; status: string }>,

  blueskyJob: (jobId: string): Promise<BlueskyPublishJobView> =>
    api.get(`/publish/bluesky/jobs/${encodeURIComponent(jobId)}`) as unknown as Promise<BlueskyPublishJobView>,
}
