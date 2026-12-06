import type { Connection, ModelEntry, ModelSettings } from './modelSettingsApi'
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
const SPECIALIZED_MODEL_RE = /(?:^|[-_.])(healthcare|codex|search|realtime|live|audio|tts|transcribe|diarize|embedding|moderation|robotics|computer-use|customtools|deep-research|antigravity|genie|lyria|aqa|decision|whisper|dall-e|sora|veo|imagen|preview|exp)(?:$|[-_.])|^gemma-|^chat-latest$|-20\d{2}-\d{2}-\d{2}$/i
const SPECIALIZED_IMAGE_RE = /(?:^|[-_.])(preview|exp)(?:$|[-_.])|-20\d{2}-\d{2}-\d{2}$/i

const newestFirst = (a: string, b: string) => b.localeCompare(a, undefined, { numeric: true, sensitivity: 'base' })

/** Extract leading semantic generation tuple [major, minor] from a model ID (e.g. gpt-6.2-sol -> [6, 2]). */
export function modelVersionTuple(id: string): [number, number] | null {
  const m = id.match(/(?:^|[-_/])(?:gpt-image|gpt|gemini|claude|qwen|deepseek|glm|kimi|llama|mistral|o)[-_ ]?v?(\d+)(?:\.(\d+))?/i)
  if (!m) return null
  return [Number(m[1]), m[2] ? Number(m[2]) : 0]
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
  return modelVersionTuple(id) !== null && !SPECIALIZED_MODEL_RE.test(id)
}

function isGeneralLatestImage(id: string): boolean {
  return modelVersionTuple(id) !== null && !SPECIALIZED_IMAGE_RE.test(id)
}

/**
 * Return live general-purpose models whose numeric generation is strictly newer than the
 * highest generation present in `curated`, sorted newest-first.
 */
export function strictlyNewerGeneralModels(liveIds: string[], curated: string[], kind: 'language' | 'image' = 'language'): string[] {
  let maxMajor = -1
  let maxMinor = -1
  for (const id of curated) {
    const v = modelVersionTuple(id)
    if (v && (v[0] > maxMajor || (v[0] === maxMajor && v[1] > maxMinor))) {
      maxMajor = v[0]
      maxMinor = v[1]
    }
  }
  if (maxMajor < 0) return []
  const check = kind === 'image' ? isGeneralLatestImage : isGeneralLatestLanguage
  return liveIds
    .filter(id => {
      if (!check(id)) return false
      const v = modelVersionTuple(id)
      return !!v && (v[0] > maxMajor || (v[0] === maxMajor && v[1] > maxMinor))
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
  const pickedLanguage = [...fromCatalog(candidates?.analysis), ...fromCatalog(candidates?.vision)]
  const newerLanguage = strictlyNewerGeneralModels(language, pickedLanguage, 'language').slice(0, LANGUAGE_LIMIT)
  const mergedLanguage = [...new Set([...newerLanguage, ...pickedLanguage])].slice(0, Math.max(LANGUAGE_LIMIT, pickedLanguage.length))
  const pickedImage = fromCatalog(candidates?.image)
  const newerImage = strictlyNewerGeneralModels(image, pickedImage, 'image').slice(0, IMAGE_LIMIT)
  const mergedImage = [...new Set([...newerImage, ...pickedImage])].slice(0, Math.max(IMAGE_LIMIT, pickedImage.length))
  const pickedAsr = fromCatalog(candidates?.asr).filter(id => selectableAsr.includes(id))
  const result = [
    ...assignedModels(settings, connection.id).filter(id => ids.has(id)),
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
