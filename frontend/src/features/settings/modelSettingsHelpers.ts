import { codeFromRequestError, codeFromResult, safeHttpStatus } from '../../analytics/connectionTestCode'
import { hintKeyForUpstreamError, isRetryableUpstreamError } from '../../analytics/successRateContract'
import { t } from '../../i18n'
import { analysisImageMisconfigCopy } from './defaultModelSlots'
import { bindingCapability, type Connection, type ModelList, type ModelSettings } from './modelSettingsApi'
import type { Role, SaveIssue } from './modelSettingsLogic'
import { IMAGE_MODEL_IN_ANALYSIS, passed, validationCopy, type ValidationResult } from './providerAccess'
import { getProvider } from './providerPresets'

/** 1.5.7: every failed connection test carries a closed-set code (+ integer HTTP status). */
export function connectionTestFailure(value: ValidationResult): Record<string, unknown> {
  const status = safeHttpStatus(value.http_status)
  return { error_code: codeFromResult(value), ...(status ? { http_status: status } : {}) }
}

export const roleLabel = (role: Role) =>
  ({ analysis: t('模型'), vision: t('画面理解模型'), cover: t('生图模型'), transcription: t('转写模型') })[role]

export const issueText = (issue: SaveIssue) =>
  issue.reason === 'provider'
    ? (issue.role === 'analysis' ? t('请先选择一家 AI 服务') : `${roleLabel(issue.role)}：${t('请先选择一家 AI 服务')}`)
    : issue.reason === 'image_model' ? t('该模型是生图模型，只能用于封面，不能做分析。')
    : `${roleLabel(issue.role)}：${issue.reason === 'model' ? t('请先选择模型') : t('请填写 API Key')}`

export interface SuggestedModelFix {
  connectionId: string
  role: 'analysis' | 'vision'
  failedModel: string
  recommendedModel: string
}

/** Prefer analysisImageMisconfigCopy when the probe returned the image-slot miss + recommend. */
export function failureCopy(result: ValidationResult, model?: string) {
  const imageMiss = result.error_code === IMAGE_MODEL_IN_ANALYSIS
    || result.error_type === IMAGE_MODEL_IN_ANALYSIS
  if (imageMiss && model) {
    const recommend = result.recommended?.analysis?.[0] || ''
    return analysisImageMisconfigCopy(model, recommend)
  }
  return validationCopy(result.error_code === 'json_incompatible' ? 'json_incompatible' : result.error_type, result.hint_key)
}

export function extractSuggestedFix(
  connection: Connection,
  role: Role,
  failedModel: string,
  result: ValidationResult,
): SuggestedModelFix | null {
  if (passed(result)) return null
  if (role !== 'analysis' && role !== 'vision') return null
  const isVisionMiss = result.error_code === 'vision_unsupported' || result.error_type === 'vision_unsupported'
  const fixable = (
    result.error_code === 'json_incompatible'
    || result.error_code === IMAGE_MODEL_IN_ANALYSIS
    || result.error_type === IMAGE_MODEL_IN_ANALYSIS
    || isVisionMiss
    || result.error_type === 'model_not_found'
    || result.http_status === 400
  )
  if (!fixable) return null
  const targetRole: 'analysis' | 'vision' = isVisionMiss ? 'vision' : (role === 'vision' ? 'vision' : 'analysis')
  const fromResult = (result.recommended?.[targetRole] || result.recommended?.analysis || [])
    .find(id => Boolean(id) && id !== failedModel)
  const fromPreset = (getProvider(connection.catalog_provider_id || connection.provider)?.candidates?.[targetRole] || [])
    .find(id => Boolean(id) && id !== failedModel)
  const recommendedModel = fromResult || fromPreset || ''
  if (!recommendedModel) return null
  return { connectionId: connection.id, role: targetRole, failedModel, recommendedModel }
}

export function probeVision(settings: ModelSettings, role: Role, lists: Record<string, ModelList>) {
  return role === 'vision' || (role === 'analysis' && (settings.analysis_mode === 'visual'
    || (settings.analysis_mode === 'auto' && bindingCapability(settings.analysis, lists) === 'multimodal')))
}

/** Compare validation inputs only in memory. Never send this signature to analytics or persistence. */
export function probeSignature(connection: Connection, model: string, vision: boolean, role: Role) {
  return JSON.stringify([connection.id, connection.provider, connection.catalog_provider_id, connection.base_url,
    connection.image_base_url, connection.image_api, connection.api_key, !!connection.has_key,
    connection.http_headers, connection._http_headers_text, connection.reasoning_effort, connection.extra_body, connection._extra_body_text, model, vision, role])
}

export function orderedIds(listing?: { models?: string[]; recommended?: Record<string, string[]> }) {
  const analysis = listing?.recommended?.analysis || []
  const live = listing?.models || []
  return analysis.length ? [...analysis, ...live.filter(id => !analysis.includes(id))] : live
}

/** ID-only responses do not establish what a model supports. Retain evidence from discovery. */
export function listedRows(ids: string[], previous?: ModelList) {
  const known = new Map(previous?.models.map(row => [row.id, row]))
  return ids.map(id => known.get(id) ?? { id, kind: 'other' as const, capability: null, analysis: false, image: false })
}

export function classifyProbeRequestError(e: unknown, connection: Connection): ValidationResult {
  const error = e as { code?: string; response?: { status?: number } } | null
  const status = error?.response?.status
  const errorType = status === 429 ? 'rate_limited'
    : status && status >= 500 && status <= 599 ? 'upstream_unavailable'
    : status === 401 ? 'invalid_key'
    : !status ? (error?.code === 'ECONNABORTED' || error?.code === 'ETIMEDOUT' ? 'timeout' : 'connection') : 'unknown'
  const desktop = typeof window !== 'undefined' && ('__TAURI_INTERNALS__' in window || '__TAURI__' in window)
  const emptyKey = !(connection.api_key || '').trim() && !connection.has_key
  return {
    success: false,
    ok: false,
    result: isRetryableUpstreamError(errorType) ? 'transient' : 'failed',
    error_type: errorType,
    hint_key: hintKeyForUpstreamError(errorType),
    error_code: codeFromRequestError(e, { emptyKey, desktop }),
    http_status: typeof status === 'number' ? status : null,
  }
}
