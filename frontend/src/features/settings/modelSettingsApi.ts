import api from '../../services/api'
import { apiTokenHeaders } from '../../services/apiToken'
import { buildApiUrl } from '../../utils/apiConfig'
import type { ValidationResult } from './providerAccess'

import type { CustomModelOffer } from './customProvider'
import { wireRequestOptions, type CustomRequestDraft } from './requestOptions'

export type Capability = 'auto' | 'multimodal' | 'text'
export type Source = 'preset' | 'user'
export type ModelSource = Source
export interface Connection extends CustomRequestDraft {
  id: string
  name: string
  provider: string
  catalog_provider_id?: string
  base_url: string
  api_key?: string | null
  has_key?: boolean
  api_key_masked?: string
  image_api: 'auto' | 'openai' | 'seedream' | 'dashscope' | 'fal'
  image_base_url: string
  validation_status?: 'ok' | 'failed' | 'unchecked' | 'transient'
  validation_error_type?: string
  failed_model_checks?: { purpose: 'analysis' | 'vision' | 'transcription' | 'cover'; model: string }[]
  /** 1.5.9 3B: ISO stamp while retry is locked after insufficient_quota. */
  quota_exhausted_at?: string | null
  /** F2 trial-run card state — F5 import area reads the same fields. */
  trial_status?: 'passed' | 'failed' | 'unchecked'
  trial_context_ok?: boolean | null
  trial_rate_limited?: boolean | null
  trial_json_ok?: boolean | null
  trial_avg_ms?: number | null
  trial_estimate_requests?: number | null
  trial_estimate_minutes?: number | null
  base_url_source?: Source
  preset_version?: number
  custom_models?: CustomModelOffer[]
  enabled_model_ids?: string[] | null
  supports_vision?: boolean | null
  oauth_status?: ChatGPTSubscriptionStatus
}
export interface ChatGPTSubscriptionStatus {
  supported: boolean
  connected: boolean
  status: 'connected' | 'disconnected' | 'needs_reauth' | 'unsupported' | 'keychain_unavailable'
  account_label: string
  needs_reauth: boolean
  saved_at?: string | null
}
export interface ChatGPTSubscriptionStartResult {
  attempt_id: string
  auth_url: string
  expires_in: number
}
export interface ChatGPTSubscriptionPollResult {
  status: 'pending' | 'connected' | 'cancelled' | 'expired' | 'error'
  connection_id?: string
  account_label?: string
  models?: { id: string; display_name: string }[]
  supports_vision?: boolean | null
  reason?: string
  error_code?: string
  message?: string
}
export interface Assignment { connection_id: string; model: string; capability: Capability; model_source?: Source }
export interface RoutingSummary {
  connected: boolean
  primary_connection_id: string | null
  primary_provider: string | null
  primary_provider_name: string
  has_manual_overrides: boolean
  capabilities: {
    analysis: { status: 'ready' | 'unconfigured'; mode: 'cloud' | 'local' | 'unconfigured'; candidate_count: number }
    vision: { status: 'ready' | 'text_only_fallback' | 'unconfigured'; mode: 'multimodal' | 'subtitle_only' | 'unconfigured'; candidate_count: number }
    transcription: { status: 'cloud_ready' | 'local_on_demand'; mode: 'cloud' | 'local'; candidate_count: number }
    cover: { status: 'ai_ready' | 'local_frame'; mode: 'ai' | 'local_frame'; candidate_count: number }
  }
}
export interface ModelSettings {
  revision?: number
  version: 1
  saved?: boolean
  routing_summary?: RoutingSummary
  transcription_needs_repair?: boolean
  migration_warnings?: string[]
  model_substitutions?: { purpose: string; connection_id?: string; saved_model: string; replacement: string }[]
  catalog_version?: number
  preset_update_available?: boolean
  seen_notices?: string[]
  acked_catalog_version?: number
  connections: Connection[]
  analysis: Assignment | null
  vision: Assignment | null
  cover: Assignment | null
  transcription?: { provider: 'whisper_local' | 'sensevoice_local' | 'cloud'; model: string; connection_id?: string; capability?: Capability; model_source?: ModelSource } | null
  prefer_local_cover?: boolean
  cover_enabled: boolean
  /** Explicit "cover follows analysis"; absent only in documents older than the flag. */
  cover_follows_analysis?: boolean | null
  cover_design_mode?: 'crop_grade_text_only' | 'editorial_edit'
  allow_send_frame: boolean
  analysis_mode: 'auto' | 'subtitle' | 'visual'
  allow_visual_screening: boolean
  chunk_size: number
  min_score_threshold: number
  max_clips_per_collection: number
  llm_max_concurrency?: number
  llm_max_concurrency_effective?: number
}
export interface ModelEntry { id: string; capability: 'multimodal' | 'text' | null; capability_source?: string; manual_roles?: ('analysis' | 'vision' | 'cover')[]; analysis: boolean; image: boolean; asr?: boolean; asr_supported?: boolean; asr_preview?: boolean; asr_note?: string | null; kind?: 'language' | 'image' | 'asr' | 'audio' | 'video' | 'other'; /** T3: billions of params when known (Ollama show / name inference). */ params_b?: number | null; /** T3: context window tokens when known. */ context_tokens?: number | null }
export interface ModelList { models: ModelEntry[]; source: 'live' | 'cache' | 'catalog'; preview?: boolean; updated_at: number | null; warning?: string }
export interface FetchListResult {
  ok?: boolean
  success?: boolean
  models: string[]
  recommended?: Record<string, string[]>
  truncated?: boolean
  source?: string
  error_type?: string
  hint_key?: string
  message_key?: string
  base_url_host?: string
}
const editableFields = [
  'connections', 'analysis', 'vision', 'transcription', 'cover', 'cover_enabled', 'cover_follows_analysis',
  'prefer_local_cover', 'allow_send_frame', 'analysis_mode', 'allow_visual_screening', 'chunk_size',
  'min_score_threshold', 'max_clips_per_collection', 'llm_max_concurrency', 'seen_notices',
] as const

export const modelSettingsApi = {
  get: () => api.get<unknown, ModelSettings>('/settings/ai-models'),
  save: (value: ModelSettings, baseline?: ModelSettings) => api.put<unknown, ModelSettings>('/settings/ai-models', {
    ...value, connections: value.connections.map(wireRequestOptions),
    edited_fields: baseline && editableFields.filter(key => JSON.stringify(value[key]) !== JSON.stringify(baseline[key])),
  }),
  discover: (connection: Connection, refresh = false) => api.post<unknown, ModelList>('/settings/ai-models/discover', { connection: wireRequestOptions(connection), refresh }),
  test: (connection: Connection, model: string, vision = false, purpose: 'analysis' | 'vision' | 'cover' | 'transcription' = 'analysis', probeKind: 'quick' | 'trial' = 'quick', opts?: { signal?: AbortSignal; language?: 'zh' | 'en' }) =>
    api.post<unknown, ValidationResult>('/settings/ai-models/test', { connection: wireRequestOptions(connection), model, vision, purpose, probe_kind: probeKind, language: opts?.language || 'zh' }, opts?.signal ? { signal: opts.signal } : undefined),
  fetchList: (connection: Connection) => api.post<unknown, FetchListResult>('/settings/ai-models/fetch-list', { connection: wireRequestOptions(connection) }),
  /** T3: stream Ollama pull progress. Caller reads the Response body as SSE. */
  ollamaDetect: (signal?: AbortSignal) =>
    api.get<unknown, { available: boolean; base_url: string; models: string[]; recommended_model: string | null }>('/settings/ollama/detect', { signal, timeout: 2500 }),
  ollamaPull: (model: string, baseUrl: string, signal?: AbortSignal) =>
    fetch(buildApiUrl('/settings/ollama/pull'), {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...apiTokenHeaders() },
      body: JSON.stringify({ model, base_url: baseUrl }),
      signal,
    }),
  chatgptSubscriptionStatus: (connectionId = 'chatgpt_subscription') =>
    api.get<unknown, ChatGPTSubscriptionStatus>('/settings/subscriptions/chatgpt/status', { params: { connection_id: connectionId } }),
  chatgptSubscriptionStart: (connectionId = 'chatgpt_subscription', surface: 'home_setup' | 'settings' = 'settings') =>
    api.post<unknown, ChatGPTSubscriptionStartResult>('/settings/subscriptions/chatgpt/start', { connection_id: connectionId, surface }),
  chatgptSubscriptionPoll: (attemptId: string) =>
    api.get<unknown, ChatGPTSubscriptionPollResult>(`/settings/subscriptions/chatgpt/status/${encodeURIComponent(attemptId)}`),
  chatgptSubscriptionCancel: (attemptId: string) =>
    api.post<unknown, { cancelled: boolean }>(`/settings/subscriptions/chatgpt/cancel/${encodeURIComponent(attemptId)}`),
  chatgptSubscriptionDisconnect: (connectionId = 'chatgpt_subscription') =>
    api.post<unknown, { disconnected: boolean }>('/settings/subscriptions/chatgpt/disconnect', { connection_id: connectionId }),
}

export function bindingCapability(binding: Assignment | null, lists: Record<string, ModelList>): Capability {
  if (!binding) return 'auto'
  return binding.capability !== 'auto' ? binding.capability : lists[binding.connection_id]?.models.find(m => m.id === binding.model)?.capability || 'auto'
}
