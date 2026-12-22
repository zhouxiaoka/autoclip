import { t } from '../../i18n'
import { qualityFor } from './providerQuality'

/**
 * Pure client-side Certified Setup recommendations (v1.7.0 Axe 9).
 * Zero network calls, zero extra backend cost. Active sponsor `apimart`
 * stays in the certified/recommended set and is never demoted.
 */
export const CERTIFIED_PROVIDERS: ReadonlySet<string> = new Set([
  'deepseek',
  'dashscope',
  'apimart',
  'seed',
])

const CERTIFIED_MODELS_BY_PROVIDER: Record<string, readonly string[]> = {
  deepseek: ['deepseek-chat', 'deepseek-reasoner'],
  dashscope: ['qwen-plus', 'qwen-max', 'qwen3-max', 'qwen-vl-max', 'qwen-vl-plus', 'qwen2.5-vl-72b-instruct'],
  apimart: ['qwen3.8-flash', 'gemini-3.8-flash', 'deepseek-chat', 'gpt-4o', 'gpt-4o-mini', 'claude-sonnet-4-5', 'gemini-2.5-pro', 'gemini-2.5-flash'],
  seed: ['doubao-seed-1-6', 'doubao-1-5-pro-32k', 'doubao-1-5-vision-pro-32k'],
  openai: ['gpt-4o', 'gpt-4o-mini', 'gpt-4.1', 'gpt-4.1-mini'],
  gemini: ['gemini-2.5-pro', 'gemini-2.5-flash'],
  kimi: ['moonshot-v1-32k', 'kimi-k2-0711-preview', 'kimi-k2-turbo-preview'],
  glm: ['glm-4-plus', 'glm-4.5', 'glm-4v-plus'],
  ollama: ['qwen2.5:14b', 'qwen2.5:32b', 'qwen3:14b', 'qwen3:32b', 'llama3.1:8b'],
  // LM Studio serves user-loaded GGUF model IDs via /v1/models (not Ollama colon tags).
  lmstudio: [],
}

const TINY_OR_UNSTABLE_MODEL_RE = /(?:^|[-_:/])(0\.5b|1b|1\.5b|2b|3b|4b|tiny|nano|exp|experimental|free)(?:$|[-_:/])/i

function normalizeModelId(modelId?: string | null): string {
  return (modelId || '').trim().toLowerCase()
}

export function isCertifiedProvider(providerId?: string | null): boolean {
  if (!providerId) return false
  return CERTIFIED_PROVIDERS.has(providerId.trim().toLowerCase())
}

export function isCertifiedModel(providerId?: string | null, modelId?: string | null): boolean {
  const normModel = normalizeModelId(modelId)
  if (!normModel) return false
  const prov = (providerId || '').trim().toLowerCase()
  const list = prov ? CERTIFIED_MODELS_BY_PROVIDER[prov] : undefined
  if (!list) return false
  return list.some((prefix) => normModel === prefix || normModel.startsWith(`${prefix}-`) || normModel.startsWith(`${prefix}:`))
}

export function sortModelsCertifiedFirst<T extends { id: string }>(
  providerId: string | undefined,
  models: readonly T[],
): T[] {
  if (!providerId || models.length <= 1) return [...models]
  const certified: T[] = []
  const others: T[] = []
  for (const item of models) {
    if (isCertifiedModel(providerId, item.id)) certified.push(item)
    else others.push(item)
  }
  return certified.length ? [...certified, ...others] : [...models]
}

export function isCautionModel(providerId?: string | null, modelId?: string | null): boolean {
  const normModel = normalizeModelId(modelId)
  if (!normModel) return false
  if (isCertifiedModel(providerId, normModel)) return false
  if (TINY_OR_UNSTABLE_MODEL_RE.test(normModel)) return true
  const provQuality = qualityFor(providerId)
  if (provQuality?.success_tier === 'low') return true
  return false
}

export function certifiedBadgeText(): string {
  return t('settings.certified.badge')
}

export function cautionModelHint(providerId?: string | null, modelId?: string | null): string | null {
  if (!isCautionModel(providerId, modelId)) return null
  return t('settings.certified.weak_model_hint')
}
