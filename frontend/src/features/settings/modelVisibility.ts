import type { Connection, ModelEntry, ModelSettings } from './modelSettingsApi'
import type { Role } from './modelSettingsLogic'
import * as recommendations from './aimlapiRecommendations.json'
import { getProvider } from './providerPresets'

// Families tried in order when a provider has no curated candidates (gateways like 88API).
// For each family the newest ID (numeric sort, descending) wins, so a long gateway list
// starts with a handful of sensible picks instead of everything or nothing.
const LANGUAGE_FAMILIES: RegExp[] = [
  /^claude-sonnet/i, /^claude-opus/i, /^gpt-\d(?!.*(codex|image|audio|realtime|mini|nano|healthcare|search))/i,
  /^gemini-[\d.]+-(?:pro|flash|hydrogen|neon|carbon|argon)(?!.*(lite|image|tts|live|audio|transcribe))/i,
  /^deepseek/i, /^qwen/i, /^glm/i, /^kimi/i,
]
const LANGUAGE_LIMIT = 6
const IMAGE_LIMIT = 4

// Specialized, dated, or non-general suffixes excluded from automatic "latest general model" promotion.
const SPECIALIZED_MODEL_RE = /(?:^|[-_.])(healthcare|codex|search|realtime|live|audio|tts|transcribe|diarize|embedding|moderation|robotics|computer-use|customtools|deep-research|antigravity|genie|lyria|aqa|decision|whisper|dall-e|sora|veo|imagen|preview|exp)(?:$|[-_.])|^gemma-|^chat-latest$|-20\d{2}-\d{2}-\d{2}$|-20\d{6}$/i
const SPECIALIZED_IMAGE_RE = /(?:^|[-_.])(preview|exp)(?:$|[-_.])|-20\d{2}-\d{2}-\d{2}$|-20\d{6}$/i

const CLAUDE_VERSION_RE = /(?:^|[-_/])claude-(?:(?:sonnet|opus|haiku)-)?(\d+)(?:[.-](\d{1,2}))?(?=$|[-_.])/i
const FAMILY_VERSION_RE = /(?:^|[-_/])(gpt-image|dall-e|gpt|gemini|qwen|deepseek|glm|kimi|llama|mistral|o)[-_ ]?[vk]?(\d+)(?:\.(\d{1,2}))?/i

const newestFirst = (a: string, b: string) => b.localeCompare(a, undefined, { numeric: true, sensitivity: 'base' })

/** Extract normalized family and semantic generation tuple [major, minor] from a model ID. */
export function modelFamilyAndVersion(id: string): { family: string; version: [number, number] } | null {
  const claude = id.match(CLAUDE_VERSION_RE)
  if (claude) {
    return { family: 'claude', version: [Number(claude[1]), claude[2] ? Number(claude[2]) : 0] }
  }
  const m = id.match(FAMILY_VERSION_RE)
  if (!m) return null
  return { family: m[1].toLowerCase(), version: [Number(m[2]), m[3] ? Number(m[3]) : 0] }
}

/** Extract leading semantic generation tuple [major, minor] from a model ID (e.g. gpt-6.2-sol -> [6, 2]). */
export function modelVersionTuple(id: string): [number, number] | null {
  return modelFamilyAndVersion(id)?.version ?? null
}

export function compareVersionDesc(a: string, b: string): number {
  const va = modelVersionTuple(a)
  const vb = modelVersionTuple(b)
  if (va && vb) {
    if (vb[0] !== va[0]) return vb[0] - va[0]
    if (vb[1] !== va[1]) return vb[1] - va[1]
  } else if (vb) {
    return 1
  } else if (va) {
    return -1
  }
  // Prefer standard/fast tiers over heavy -pro when tied within the same generation.
  const proA = /(?:^|-)pro(?:$|-)/i.test(a) ? 1 : 0
  const proB = /(?:^|-)pro(?:$|-)/i.test(b) ? 1 : 0
  if (proA !== proB) return proA - proB
  return newestFirst(a, b)
}

function isGeneralLatestLanguage(id: string): boolean {
  return modelFamilyAndVersion(id) !== null && !SPECIALIZED_MODEL_RE.test(id)
}

function isGeneralLatestImage(id: string): boolean {
  return modelFamilyAndVersion(id) !== null && !SPECIALIZED_IMAGE_RE.test(id)
}

/**
 * Return live general-purpose models whose numeric generation is strictly newer than the
 * highest curated generation within the same model family, sorted newest-first.
 */
export function strictlyNewerGeneralModels(liveIds: string[], curated: string[], kind: 'language' | 'image' = 'language'): string[] {
  const maxByFamily = new Map<string, [number, number]>()
  for (const id of curated) {
    const parsed = modelFamilyAndVersion(id)
    if (!parsed) continue
    const prev = maxByFamily.get(parsed.family)
    if (!prev || parsed.version[0] > prev[0] || (parsed.version[0] === prev[0] && parsed.version[1] > prev[1])) {
      maxByFamily.set(parsed.family, parsed.version)
    }
  }
  if (!maxByFamily.size) return []
  const check = kind === 'image' ? isGeneralLatestImage : isGeneralLatestLanguage
  return liveIds
    .filter(id => {
      if (!check(id)) return false
      const parsed = modelFamilyAndVersion(id)
      if (!parsed) return false
      const baseline = maxByFamily.get(parsed.family)
      return !!baseline && (
        parsed.version[0] > baseline[0]
        || (parsed.version[0] === baseline[0] && parsed.version[1] > baseline[1])
      )
    })
    .sort(compareVersionDesc)
}

function pickFamilies(ids: string[], families: RegExp[], limit: number): string[] {
  const out: string[] = []
  for (const family of families) {
    if (out.length >= limit) break
    const match = ids.filter(id => family.test(id)).sort(compareVersionDesc)[0]
    if (match && !out.includes(match)) out.push(match)
  }
  return out
}

function assignedModels(settings: ModelSettings, connectionId: string): string[] {
  const bindings = [settings.analysis, settings.vision, settings.cover, settings.transcription] as Array<{ connection_id?: string; model?: string } | null | undefined>
  return bindings.filter(b => b?.connection_id === connectionId && b.model).map(b => b!.model!)
}

export function isAimlapi(connection?: Connection | null): boolean {
  if (!connection?.base_url) return false
  try {
    return new URL(connection.base_url).hostname === 'api.aimlapi.com'
  } catch {
    return false
  }
}

/** Rank only eligible entries. Never inject missing IDs or change a binding. */
export function rankAimlapiModels<T extends { id: string }>(connection: Connection | null | undefined, role: Role, models: T[]) {
  if (role === 'transcription' || !isAimlapi(connection)) return models
  const ids = recommendations[role === 'cover' ? 'image' : role]
  const order = new Map(ids.map((id, index) => [id, index]))
  return [...models].sort((a, b) => (order.get(a.id) ?? ids.length) - (order.get(b.id) ?? ids.length))
}

/** Default enabled set for a connection whose user never edited visibility. */
export function recommendedModelIds(settings: ModelSettings, connection: Connection, models: ModelEntry[]): string[] {
  const preset = getProvider(connection.catalog_provider_id || connection.provider)
  const candidates = preset?.candidates
  const ids = new Set(models.map(m => m.id))
  const language = models.filter(m => m.analysis).map(m => m.id)
  if (connection.provider === 'chatgpt_subscription' && language.length) {
    return [...new Set([...assignedModels(settings, connection.id).filter(id => ids.has(id)), ...language])]
  }
  const image = models.filter(m => m.image).map(m => m.id)
  const selectableAsr = models.filter(m => m.asr && m.asr_supported && !m.asr_preview).map(m => m.id)
  const fromCatalog = (list?: string[]) => (list || []).filter(id => ids.has(id))
  const allCuratedLanguage = [...(candidates?.analysis || []), ...(candidates?.vision || [])]
  const pickedLanguage = [...fromCatalog(candidates?.analysis), ...fromCatalog(candidates?.vision)]
  const newerLanguage = strictlyNewerGeneralModels(language, allCuratedLanguage, 'language').slice(0, LANGUAGE_LIMIT)
  const mergedLanguage = [...new Set([...newerLanguage, ...pickedLanguage])]
  const allCuratedImage = candidates?.image || []
  const pickedImage = fromCatalog(candidates?.image)
  const newerImage = strictlyNewerGeneralModels(image, allCuratedImage, 'image').slice(0, IMAGE_LIMIT)
  const mergedImage = [...new Set([...newerImage, ...pickedImage])]
  const pickedAsr = fromCatalog(candidates?.asr).filter(id => selectableAsr.includes(id))
  const preferred = isAimlapi(connection) ? [
    ...recommendations.analysis.filter(id => language.includes(id)),
    ...recommendations.vision.filter(id => models.some(m => m.id === id && m.analysis && m.capability === 'multimodal')),
    ...recommendations.image.filter(id => image.includes(id)),
  ] : []
  const result = [
    ...assignedModels(settings, connection.id).filter(id => ids.has(id)),
    ...preferred,
    ...(mergedLanguage.length ? mergedLanguage : pickFamilies(language, LANGUAGE_FAMILIES, LANGUAGE_LIMIT)),
    ...(mergedImage.length ? mergedImage : image.slice(0, IMAGE_LIMIT)),
    ...(pickedAsr.length ? pickedAsr : selectableAsr.slice(0, 1)),
  ]
  if (!result.length && language.length) result.push(language[0])
  return [...new Set(result)]
}

/** Effective enabled IDs: the user's explicit list, else the recommendation. */
export function enabledModelIds(settings: ModelSettings, connection: Connection, models: ModelEntry[]): Set<string> {
  return new Set(Array.isArray(connection.enabled_model_ids) ? connection.enabled_model_ids : recommendedModelIds(settings, connection, models))
}
