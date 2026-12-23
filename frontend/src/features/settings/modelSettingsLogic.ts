import { hasRequestHeaderAuth, requestScopeIdentity } from './requestOptions'
/**
 * Pure state transitions for the AI model settings document.
 * No React, no i18n: the hook and the tests both call these.
 */
import { endpointProviderReady } from './endpointProvider'
export { endpointProviderReady } from './endpointProvider'
import { PROVIDERS, type ProviderKey } from './providers'
import { getProvider } from './providerPresets'
import type { Assignment, Connection, ModelList, ModelSettings } from './modelSettingsApi'
import { applyModelDefaults, coverFollowsAnalysis, defaultModel, syncFollowingCover } from './modelDefaults'
import { normalizeCompatibleUrl, passed, VISION_HINT_KEY, type ValidationResult } from './providerAccess'
import { collapseSpaces, isCrossHostUrlChange, normalizeProviderBaseUrl } from './providerUrl'
import { isRetryableUpstreamError } from '../../analytics/successRateContract'
import { isEligibleAnalysisModel, isImageModel, isNonChatModel } from './modelKind'

export type Role = 'analysis' | 'vision' | 'cover' | 'transcription'
export type SaveIssue = { role: Role; reason: 'provider' | 'model' | 'key' | 'image_model' }

const OPENAI_URL = /^https:\/\/api\.openai\.com(?:\/v1)?\/?$/

/** Which picker entry a saved connection belongs to (an OpenAI connection with a foreign address is "compatible"). */
export const presetKey = (c: Connection): ProviderKey =>
  c.provider === 'openai' && c.base_url && !OPENAI_URL.test(c.base_url) ? 'compatible' : c.provider as ProviderKey

/** The connection can actually serve requests: credentials present, or a service that needs none. */
export const connectionReady = (c: Connection) =>
  endpointProviderReady(c) && (
    !!(c.api_key || c.has_key)
    || (c.provider === 'chatgpt_subscription' && Boolean(c.oauth_status?.connected))
    || !!PROVIDERS[c.provider as ProviderKey]?.local
    || (presetKey(c) === 'compatible' && !!c.base_url)
  )

export const cleanBinding = (connection_id: string): Assignment => ({ connection_id, model: '', capability: 'auto', model_source: 'preset' })
export const mainConnection = (s: ModelSettings) => s.connections.find(c => c.id === s.analysis?.connection_id)
export const connectionOf = (s: ModelSettings, role: Role) => s.connections.find(c => c.id === s[role]?.connection_id)

/** First run: nothing saved yet and the main connection cannot serve requests. */
export const needsSetup = (s: ModelSettings) => {
  const main = mainConnection(s)
  return !s.saved && (!main || !connectionReady(main))
}

/**
 * Loaded document → editable state. On first run nothing is pre-selected: the user picks a provider and
 * the recommendation follows the models available to that key.
 */
export function prepareLoaded(value: ModelSettings): ModelSettings {
  if (value.migration_warnings?.length) return value
  if (!needsSetup(value)) return value
  return { ...value, analysis: null, cover: null, vision: null, cover_enabled: false }
}

export const newConnection = (provider: ProviderKey, id: string = crypto.randomUUID()): Connection => {
  const presetUrl = (getProvider(provider)?.base_url || PROVIDERS[provider]?.cloud?.baseUrl || '').trim()
  return {
    id, name: PROVIDERS[provider].name, provider, base_url: presetUrl, api_key: '', image_api: 'auto', image_base_url: '',
    base_url_source: provider === 'compatible' ? 'user' : (presetUrl ? 'preset' : 'user'), preset_version: 0,
  }
}

/** Merge a field edit; changing the address invalidates a stored key so one service's key never reaches another. */
export function editConnection(s: ModelSettings, id: string, patch: Partial<Connection>): ModelSettings {
  const next = { ...patch }
  if (typeof next.api_key === 'string') next.api_key = next.api_key.trim()
  if (typeof next.base_url === 'string') next.base_url = collapseSpaces(next.base_url)
  if (typeof next.image_base_url === 'string') next.image_base_url = collapseSpaces(next.image_base_url)
  return {
    ...s,
    connections: s.connections.map(c => {
      if (c.id !== id) return c
      const changedBase = next.base_url !== undefined && next.base_url !== c.base_url
      const changedImageBase = next.image_base_url !== undefined && next.image_base_url !== c.image_base_url
      const changedAddress = changedBase || changedImageBase
      const crossHost = (changedBase && isCrossHostUrlChange(c.base_url, next.base_url))
        || (changedImageBase && isCrossHostUrlChange(c.image_base_url, next.image_base_url))
      const changedCreds = changedAddress || (next.api_key !== undefined && next.api_key !== c.api_key)
        || ['http_headers', '_http_headers_text', 'reasoning_effort', 'extra_body', '_extra_body_text'].some(key => key in next)
      const enteredNewKey = typeof next.api_key === 'string' && next.api_key.length > 0
      const clearSavedKeyOnCrossHost = crossHost && next.api_key === undefined
      const clearSavedKeyOnSameHostAddress = !crossHost && changedAddress && c.has_key && !c.api_key && next.api_key === undefined
      const merged = {
        ...c,
        ...next,
        ...(clearSavedKeyOnCrossHost ? { api_key: '', has_key: false, api_key_masked: '', _host_changed_key_cleared: true } : {}),
        ...(clearSavedKeyOnSameHostAddress ? { api_key: '', has_key: false } : {}),
        ...(changedAddress && c.has_http_headers && next.http_headers === undefined && next._http_headers_text === undefined ? { http_headers: {}, _http_headers_text: '{}', has_http_headers: false } : {}),
        ...(crossHost && next.http_headers === undefined && next._http_headers_text === undefined ? { http_headers: {}, _http_headers_text: '{}', has_http_headers: false } : {}),
        ...(typeof next.api_key === 'string' ? { has_key: !!next.api_key } : {}),
        ...(enteredNewKey ? { _host_changed_key_cleared: false } : {}),
        ...(changedCreds ? { validation_status: 'unchecked' as const, validation_error_type: '', failed_model_checks: [] } : {}),
      }
      if (changedBase) {
        merged.base_url_source = c.provider === 'compatible' || merged.base_url ? 'user' : 'preset'
      }
      return merged
    }),
  }
}

/** Explicitly clear the saved API key for one connection without removing its endpoint row. */
export function clearConnectionKey(s: ModelSettings, id: string): ModelSettings {
  return {
    ...s,
    connections: s.connections.map(c => c.id !== id ? c : {
      ...c,
      api_key: '',
      has_key: false,
      api_key_masked: '',
      validation_status: 'unchecked' as const,
      validation_error_type: '',
      failed_model_checks: [],
    }),
  }
}

/** Remove one connection and cleanly detach any role bindings that pointed to it. */
export function removeConnection(s: ModelSettings, id: string): ModelSettings {
  const analysis = s.analysis?.connection_id === id ? null : s.analysis
  const vision = s.vision?.connection_id === id ? null : s.vision
  const coverRemoved = s.cover?.connection_id === id
  const cover = coverRemoved ? null : s.cover
  const transcription = s.transcription?.provider === 'cloud' && s.transcription.connection_id === id
    ? { provider: 'whisper_local' as const, model: 'base', model_source: 'preset' as const }
    : s.transcription
  return {
    ...s,
    connections: s.connections.filter(c => c.id !== id),
    analysis,
    vision,
    cover,
    cover_enabled: coverRemoved ? false : s.cover_enabled,
    cover_follows_analysis: coverRemoved ? false : s.cover_follows_analysis,
    transcription,
  }
}

export function failedCheck(connection: Connection, purpose: Role, model: string) {
  return connection.validation_status === 'failed' || !!connection.failed_model_checks?.some(item => item.model === model && item.purpose === purpose)
}

export function failedSelection(s: ModelSettings) {
  for (const purpose of ['analysis', 'vision', 'transcription', 'cover'] as const) {
    if ((purpose === 'cover' && !s.cover_enabled) || (purpose === 'vision' && s.analysis_mode !== 'visual' && !s.vision)) continue
    const binding = purpose === 'vision' ? s.vision || s.analysis : s[purpose]
    const connection = s.connections.find(c => c.id === binding?.connection_id)
    if (binding && connection && failedCheck(connection, purpose, binding.model)) {
      return { model: binding.model, account: connection.validation_status === 'failed' }
    }
  }
  return null
}

export function hasFailedSelection(s: ModelSettings): boolean {
  return !!failedSelection(s)
}

export function applyValidation(s: ModelSettings, id: string, result: ValidationResult, model?: string, purpose: Role = 'analysis', checkedVision = false): ModelSettings {
  const ok = passed(result)
  return {
    ...s,
    connections: s.connections.map(c => {
      if (c.id !== id) return c
      const url = result.normalized_base_url && presetKey(c) === 'compatible' ? result.normalized_base_url : c.base_url
      const trialFailed = result.probe_kind === 'trial' && result.trial_passed === false
      const trialPassed = result.probe_kind === 'trial' && result.trial_passed === true
      const transient = result.result === 'transient' || isRetryableUpstreamError(result.error_type || '')
      const scoped = !!model && !ok && !transient && !['invalid_key', 'bad_endpoint', 'insufficient_quota', 'console_host'].includes(result.error_type || '')
      const checkedPurpose = result.error_type === 'vision_unsupported' || result.error_code === 'vision_unsupported' ? 'vision' : purpose
      const analysisOkVisionMiss = !ok && purpose === 'analysis' && checkedPurpose === 'vision'
      const failures = (c.failed_model_checks || []).filter(item => item.model !== model || (item.purpose !== checkedPurpose && !(ok && checkedVision && item.purpose === 'vision')))
      if (scoped && model) failures.push({ purpose: checkedPurpose, model })
      return {
        ...c,
        ...(model && (ok || scoped) ? { failed_model_checks: failures } : {}),
        base_url: url,
        validation_status: (ok || analysisOkVisionMiss) ? 'ok' : scoped ? c.validation_status || 'unchecked' : transient ? 'transient' : 'failed',
        validation_error_type: (ok || analysisOkVisionMiss) ? '' : scoped ? c.validation_error_type : result.error_type || 'unknown',
        // 1.5.9 3B/N3: successful test clears the lock; real insufficient_quota stamps it.
        ...(ok
          ? { quota_exhausted_at: null }
          : result.error_type === 'insufficient_quota'
            ? { quota_exhausted_at: new Date().toISOString().replace(/\.\d{3}Z$/, 'Z') }
            : {}),
        ...(result.probe_kind === 'trial' ? {
          trial_status: trialPassed ? 'passed' as const : trialFailed ? 'failed' as const : 'unchecked' as const,
          trial_context_ok: result.trial_context_ok ?? null,
          trial_rate_limited: result.trial_rate_limited ?? null,
          trial_json_ok: result.trial_json_ok ?? null,
          trial_avg_ms: result.trial_avg_ms ?? null,
          trial_estimate_requests: result.trial_estimate_requests ?? null,
          trial_estimate_minutes: result.trial_estimate_minutes ?? null,
        } : {}),
      }
    }),
  }
}

/**
 * Point a role at a provider. Saved credentials for that provider are reused; cover/vision
 * bindings keep their connection regardless of whether their model uses smart selection.
 */
export function chooseProvider(
  s: ModelSettings, role: Role, provider: ProviderKey, lists: Record<string, ModelList>, autoCover: boolean,
  create: (provider: ProviderKey) => Connection = newConnection,
): { settings: ModelSettings; connection: Connection; changed: boolean } {
  const oldMainId = s.analysis?.connection_id
  const existing = s.connections.find(c => endpointProviderReady(c) && presetKey(c) === provider && (role === 'analysis' || role === 'transcription' || c.id !== oldMainId))
  const connection = existing || create(provider)
  if (s[role]?.connection_id === connection.id) return { settings: s, connection, changed: false }
  let next: ModelSettings = {
    ...s,
    connections: existing ? s.connections : [...s.connections, connection],
    [role]: role === 'transcription' ? { provider: 'cloud', model: '', connection_id: connection.id, model_source: 'preset' } : cleanBinding(connection.id),
  }
  if (role === 'analysis') next = syncFollowingCover(s, next)
  if (role === 'cover') next = { ...next, cover_follows_analysis: false }
  const cached = lists[connection.id]
  if (cached && !cached.preview) next = applyModelDefaults(next, connection, cached.models, autoCover)
  return { settings: next, connection, changed: true }
}

/** Cover either follows the analysis connection or gets its own (same provider, separate key). */
export function setCoverSeparate(
  s: ModelSettings, separate: boolean, lists: Record<string, ModelList>,
  create: (provider: ProviderKey) => Connection = newConnection,
): ModelSettings {
  const main = mainConnection(s)
  if (!main || !endpointProviderReady(main)) return s
  if (!separate) return { ...s, cover_follows_analysis: true, cover: { ...cleanBinding(main.id), model: defaultModel(main.provider, lists[main.id]?.models || [], true) } }
  const connection = create(presetKey(main))
  return { ...s, cover_follows_analysis: false, connections: [...s.connections, connection], cover: cleanBinding(connection.id) }
}

export function setCoverEnabled(s: ModelSettings, enabled: boolean, lists: Record<string, ModelList>): ModelSettings {
  const main = mainConnection(s)
  if (!enabled) return { ...s, cover_enabled: false, prefer_local_cover: true }
  if (main && !endpointProviderReady(main)) return s
  return { ...s, cover_enabled: true, prefer_local_cover: false, ...(!s.cover && main ? { cover_follows_analysis: true, cover: { ...cleanBinding(main.id), model: defaultModel(main.provider, lists[main.id]?.models || [], true) } } : {}) }
}

/** The "画面识别" switch: on = smart selection (multimodal models sample frames), off = subtitles only. */
export function setVisual(s: ModelSettings, enabled: boolean): ModelSettings {
  return { ...s, analysis_mode: enabled ? 'auto' : 'subtitle', allow_visual_screening: enabled }
}

export const isTextOnly = (s: ModelSettings, lists: Record<string, ModelList>) => {
  const binding = s.analysis
  if (!binding?.model) return false
  if (binding.capability !== 'auto') return binding.capability === 'text'
  return lists[binding.connection_id]?.models.find(m => m.id === binding.model)?.capability === 'text'
}

/** The assignment visual understanding follows (explicit vision, else analysis). */
/** Model picked in the cover section: stays following only when it is on the analysis connection. */
export function setCoverModel(s: ModelSettings, connectionId: string, model: string): ModelSettings {
  // E1: an explicit cover model pick is independent; only 「跟随分析」 turns following on.
  return {
    ...s,
    cover_enabled: true,
    prefer_local_cover: false,
    cover_follows_analysis: false,
    cover_design_mode: 'editorial_edit',
    cover: { ...cleanBinding(connectionId), model, model_source: 'user' },
  }
}

export { coverFollowsAnalysis }

export const followedVisionBinding = (s: ModelSettings) => s.vision || s.analysis

export function modelHasVision(binding: Assignment | null | undefined, lists: Record<string, ModelList>): boolean | null {
  if (!binding?.model) return null
  const capability = binding.capability && binding.capability !== 'auto'
    ? binding.capability
    : (lists[binding.connection_id]?.models.find(entry => entry.id === binding.model)?.capability ?? null)
  if (capability === 'multimodal') return true
  if (capability === 'text') return false
  return null
}

/**
 * Same answer as backend `vision_follow_lacks_capability` (D7): only explicit
 * visual mode blocks when the followed model is not confirmed multimodal.
 * Auto + text-only stays open so generation can fall back to subtitles.
 */
export function visionFollowLacksCapability(s: ModelSettings, lists: Record<string, ModelList>): boolean {
  if (s.analysis_mode === 'subtitle') return false
  const binding = followedVisionBinding(s)
  if (!binding?.model) return s.analysis_mode === 'visual'
  const vision = modelHasVision(binding, lists)
  return s.analysis_mode === 'visual' && vision !== true
}

export { VISION_HINT_KEY }

/** Auto-bind a ready/validated connection to the default analysis slot if unbound before save. */
export function autoBindReadyAnalysis(s: ModelSettings, lists: Record<string, ModelList>): ModelSettings {
  const bound = s.connections.find(c => c.id === s.analysis?.connection_id)
  if (bound && s.analysis?.model.trim() && isEligibleAnalysisModel(s.analysis.model)) return s
  const ready = s.connections.filter(c => connectionReady(c))
  const candidate =
    (bound && connectionReady(bound) ? bound : null)
    || ready.find(c => c.validation_status === 'ok')
    || ready[0]
  if (!candidate) return s
  const list = lists[candidate.id]
  const eligibleModels = (list?.models || []).filter(entry => isEligibleAnalysisModel(entry.id, entry))
  const firstEligibleCustom = (candidate.custom_models || [])
    .map(item => (typeof item === 'string' ? item : (item?.id || '')))
    .find(id => isEligibleAnalysisModel(id)) || ''
  const presetDefault = getProvider(presetKey(candidate))?.default_model || ''
  const preferredFromList = eligibleModels.length
    ? defaultModel(candidate.provider, eligibleModels, false)
    : ''
  const fallbackModel =
    (isEligibleAnalysisModel(preferredFromList) ? preferredFromList : '')
    || eligibleModels[0]?.id
    || (isEligibleAnalysisModel(presetDefault) ? presetDefault : '')
    || firstEligibleCustom
    || ''
  if (!fallbackModel) return s
  let next: ModelSettings = {
    ...s,
    analysis: {
      connection_id: candidate.id,
      model: fallbackModel,
      capability: 'auto',
      model_source: 'preset',
    },
  }
  next = syncFollowingCover(s, next)
  if (list && !list.preview && list.models.length) next = applyModelDefaults(next, candidate, list.models, false)
  return next
}

/** Clean up dangling secondary role bindings (deleted/missing connection_id) before save validation. */
export function repairDanglingSecondarySlots(s: ModelSettings): ModelSettings {
  const connIds = new Set(s.connections.map(c => c.id))
  let next = s
  if (next.vision && next.vision.connection_id && !connIds.has(next.vision.connection_id)) {
    next = { ...next, vision: null }
  }
  if (next.cover && next.cover.connection_id && !connIds.has(next.cover.connection_id)) {
    if (next.cover_follows_analysis && next.analysis && connIds.has(next.analysis.connection_id)) {
      next = syncFollowingCover(next, next)
    } else {
      next = { ...next, cover: null, cover_enabled: false }
    }
  }
  if (next.transcription?.provider === 'cloud' && next.transcription.connection_id && !connIds.has(next.transcription.connection_id)) {
    next = { ...next, transcription: { provider: 'whisper_local', connection_id: '', model: '' } }
  }
  return next
}

/** First blocking problem before save, in page order. */
export function saveIssue(s: ModelSettings, allowAccountOnly = false): SaveIssue | null {
  for (const role of ['analysis', 'vision', 'transcription', 'cover'] as const) {
    if (role === 'analysis' && allowAccountOnly && !s.analysis?.model.trim()
        && s.connections.some(c => persistableConnection(c, new Set()))) continue
    if (role === 'vision' && !s.vision) continue
    if (role === 'transcription' && s.transcription?.provider !== 'cloud') continue
    if (role === 'cover' && (!s.cover_enabled || !s.cover?.model.trim())) continue
    const binding = s[role]
    const connection = s.connections.find(c => c.id === binding?.connection_id)
    if (!connection) return { role, reason: 'provider' }
    if (!binding?.model) return { role, reason: 'model' }
    if ((role === 'analysis' || role === 'vision') && isImageModel(binding.model)) {
      return { role, reason: 'image_model' }
    }
    if ((role === 'analysis' || role === 'vision') && isNonChatModel(binding.model)) {
      return { role, reason: 'model' }
    }
    if (connection && !connectionReady(connection)) return { role, reason: 'key' }
  }
  return null
}

/** Keep a connection that a role uses, one that already has a key, a keyless local runtime, or a custom URL. */
export function persistableConnection(c: Connection, active: Set<string | undefined>): boolean {
  if (active.has(c.id)) return true
  if (c.api_key || c.has_key) return true
  if (c.provider === 'chatgpt_subscription' && Boolean(c.oauth_status?.connected)) return true
  if (PROVIDERS[c.provider as ProviderKey]?.local) return true
  return presetKey(c) === 'compatible' && !!c.base_url.trim()
}

/** One access check per active connection; shared credentials are checked only once. */
export function validationTargets(s: ModelSettings): { role: Role; connection: Connection; model: string }[] {
  const seen = new Set<string>()
  const targets: { role: Role; connection: Connection; model: string }[] = []
  for (const role of ['analysis', 'vision', 'transcription', 'cover'] as const) {
    if (role === 'transcription' && s.transcription?.provider !== 'cloud') continue
    if (role === 'cover' && !s.cover_enabled) continue
    const binding = s[role]
    const connection = connectionOf(s, role)
    if (!connection || !binding?.model || seen.has(connection.id)) continue
    seen.add(connection.id)
    targets.push({ role, connection, model: binding.model })
  }
  return targets
}

/** Document to send: drop unused blank drafts; keep compatible rows that already have a URL. */
export function forSave(s: ModelSettings): ModelSettings {
  const cover = s.cover?.model.trim() ? s.cover : null
  const active = new Set([s.analysis?.connection_id, s.vision?.connection_id, cover?.connection_id, s.transcription?.connection_id])
  return {
    ...s,
    cover,
    analysis: s.analysis?.model.trim() ? s.analysis : null,
    cover_enabled: !!cover && s.cover_enabled,
    cover_follows_analysis: cover ? s.cover_follows_analysis : false,
    connections: s.connections
      .filter(c => persistableConnection(c, active))
      .map(c => ({
        ...c,
        api_key: typeof c.api_key === 'string' ? c.api_key.trim() : c.api_key,
        base_url: normalizeProviderBaseUrl(
          presetKey(c) === 'compatible' && c.base_url ? normalizeCompatibleUrl(c.base_url).url : c.base_url,
          c.provider,
        ),
        image_base_url: normalizeProviderBaseUrl(c.image_base_url, 'image'),
      })),
  }
}

/** Keep edits made after a save started, but use the returned server state for unchanged fields. */
function retainPendingFields<T extends object>(sent: T, pending: T, saved: T): T {
  const merged = { ...saved }
  for (const name of new Set([...Object.keys(sent), ...Object.keys(pending)])) {
    const key = name as keyof T
    if (JSON.stringify(sent[key]) !== JSON.stringify(pending[key])) merged[key] = pending[key]
  }
  return merged
}

export function mergeSavedSettings(sent: ModelSettings, pending: ModelSettings, saved: ModelSettings): ModelSettings {
  const merged = retainPendingFields(sent, pending, saved)
  const sentRows = new Map(sent.connections.map(row => [row.id, row]))
  const savedRows = new Map(saved.connections.map(row => [row.id, row]))
  merged.connections = pending.connections.flatMap(row => {
    const before = sentRows.get(row.id), returned = savedRows.get(row.id)
    if (before && !returned && JSON.stringify(before) === JSON.stringify(row)) return []
    const merged = before && returned ? retainPendingFields(before, row, returned) : row
    const requestFields: Array<keyof Connection> = ['provider', 'catalog_provider_id', 'base_url', 'image_base_url', 'image_api',
      'api_key', 'http_headers', '_http_headers_text', 'reasoning_effort', 'extra_body', '_extra_body_text']
    const changedRequest = before && requestFields.some(key => JSON.stringify(before[key]) !== JSON.stringify(row[key]))
    if (!changedRequest) return [merged]
    const expectedKey = before.api_key == null ? !!before.has_key : !!before.api_key
    const authMoved = returned && ((typeof returned.has_key === 'boolean' && returned.has_key !== expectedKey)
      || (typeof returned.has_http_headers === 'boolean' && returned.has_http_headers !== hasRequestHeaderAuth(before))
      || (before.api_key == null && typeof before.api_key_masked === 'string' && typeof returned.api_key_masked === 'string'
        && before.api_key_masked !== returned.api_key_masked))
    const scopeMoved = returned && (authMoved || requestScopeIdentity(before) !== requestScopeIdentity(returned))
    // Keep credentials and request defaults bound to their local endpoint, never a different returned scope.
    const boundFields: Array<keyof Connection> = [...requestFields, 'has_key', 'api_key_masked', 'has_http_headers', 'base_url_source', 'preset_version']
    const bound = Object.fromEntries(boundFields.map(key => [key, row[key]]))
    // A normal same-scope save should clear unchanged typed keys to the returned opaque view.
    if (returned && !scopeMoved && JSON.stringify(before.api_key) === JSON.stringify(row.api_key)) {
      bound.api_key = returned.api_key; bound.has_key = returned.has_key; bound.api_key_masked = returned.api_key_masked
    }
    // Validation and per-model failures belong to the request inputs that were actually tested.
    return [{ ...merged, ...bound, ...(scopeMoved ? { _request_scope_conflict: true } : {}),
      validation_status: 'unchecked' as const, validation_error_type: '', failed_model_checks: [] }]
  })
  // A server-side account added to an unedited field is not a local deletion.
  for (const row of saved.connections) {
    if (!sentRows.has(row.id) && !pending.connections.some(item => item.id === row.id)) merged.connections.push(row)
  }
  return { ...merged, revision: saved.revision, saved: saved.saved }
}
