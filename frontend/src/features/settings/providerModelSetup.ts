import type { Assignment, Connection, ModelEntry, ModelList, ModelSettings } from './modelSettingsApi'
import { isImageModel } from './modelKind'
import { getProvider } from './providerPresets'
import { strictlyNewerGeneralModels } from './modelVisibility'
import { findDynamicProviderByHost } from './sponsorPromoState'

const NON_CHAT_OR_DEPRECATED_RE = /(?:^|[-_/.])(rerank|reranker|bge|text-embedding|embed|embedding|whisper|tts|moderation|davinci|babbage|curie|ada|gpt-3\.5|deprecated|legacy|audio-only|speech|realtime|transcribe|diarize)(?:$|[-_/.])/i
const PREVIEW_OR_DATED_RE = /(?:^|[-_.])(preview|exp)(?:$|[-_.])|-20\d{2}-\d{2}-\d{2}$|-20\d{6}$/i

const ANALYSIS_QUALITY_TIERS: Array<[number, RegExp]> = [
  [100, /(?:^|\/)gpt-4\.1(?:-mini)?$|^(?:openai\/)?gpt-4o(?:-mini)?$/i],
  [98, /(?:^|\/)gemini-2\.5-(?:flash|pro)$/i],
  [96, /(?:^|\/)claude-(?:sonnet-4|3\.7-sonnet|3-7-sonnet|3\.5-sonnet|3-5-sonnet)/i],
  [94, /(?:^|\/)deepseek-(?:chat|v3)/i],
  [92, /(?:^|\/)qwen(?:3|2\.5)?-(?:plus|max|flash|turbo|72b)/i],
  [90, /(?:^|\/)gpt-5(?:-mini)?$/i],
  [86, /(?:^|\/)gemini-(?:3|2\.0)-flash/i],
  [84, /(?:^|\/)glm-4(?:\.5)?(?:-plus|-air|-flash)?/i],
  [80, /(?:^|\/)(?:gpt-4|claude-|gemini-|deepseek-|qwen|kimi|moonshot|glm-|llama-3\.[123])/i],
]

const VISION_QUALITY_TIERS: Array<[number, RegExp]> = [
  [100, /(?:^|\/)gemini-2\.5-(?:flash|pro)$/i],
  [98, /(?:^|\/)gpt-4\.1(?:-mini)?$|^(?:openai\/)?gpt-4o(?:-mini)?$/i],
  [96, /(?:^|\/)qwen(?:3|2\.5)?-vl-(?:plus|max|flash)/i],
  [94, /(?:^|\/)claude-(?:sonnet-4|3\.7-sonnet|3-7-sonnet|3\.5-sonnet|3-5-sonnet)/i],
  [90, /(?:^|\/)gpt-5(?:-mini)?$/i],
  [86, /(?:^|\/)glm-4v/i],
  [80, /(?:^|\/)(?:gemini-|gpt-4|claude-|qwen.*vl|glm-4v)/i],
]

const IMAGE_QUALITY_TIERS: Array<[number, RegExp]> = [
  [100, /(?:^|\/)gpt-image-1/i],
  [94, /(?:^|\/)imagen-3|imagen-4/i],
  [90, /(?:^|\/)flux/i],
  [86, /(?:^|\/)wanx|qwen-image/i],
  [82, /(?:^|\/)dall-e-3/i],
]

const ASR_QUALITY_TIERS: Array<[number, RegExp]> = [
  [100, /(?:^|\/)gpt-4o-mini-transcribe/i],
  [95, /(?:^|\/)qwen.*asr|paraformer/i],
  [90, /(?:^|\/)whisper-1|whisper-large/i],
]

function qualityScore(modelId: string, slot: 'analysis' | 'vision' | 'cover' | 'transcription'): number {
  const low = (modelId || '').trim().toLowerCase()
  const tiers = slot === 'vision'
    ? VISION_QUALITY_TIERS
    : slot === 'cover'
      ? IMAGE_QUALITY_TIERS
      : slot === 'transcription'
        ? ASR_QUALITY_TIERS
        : ANALYSIS_QUALITY_TIERS
  let score = 50
  for (const [points, re] of tiers) {
    if (re.test(low)) {
      score = points
      break
    }
  }
  if ((slot === 'analysis' || slot === 'vision') && NON_CHAT_OR_DEPRECATED_RE.test(low)) score -= 40
  if (PREVIEW_OR_DATED_RE.test(low)) score -= 15
  if (low.includes('-nano') || low.includes(':0.5b') || low.includes(':1.5b') || low.includes('-0.5b') || low.includes('-1.5b')) score -= 20
  if (low.includes('-opus') || low.includes('-pro-max') || low.includes('o1-pro')) score -= 8
  return score
}

function rankByQuality(eligible: ModelEntry[], slot: 'analysis' | 'vision' | 'cover' | 'transcription'): ModelEntry[] {
  return [...eligible].sort((a, b) => {
    const diff = qualityScore(b.id, slot) - qualityScore(a.id, slot)
    return diff !== 0 ? diff : a.id.localeCompare(b.id)
  })
}

function curatedCandidatesFor(connection: Pick<Connection, 'provider' | 'catalog_provider_id' | 'base_url'>) {
  const directPreset = getProvider(connection.catalog_provider_id || connection.provider)
  const direct = directPreset?.candidates
  if (direct && (direct.analysis?.length || direct.vision?.length || direct.asr?.length || direct.image?.length)) {
    return { candidates: direct, isDynamic: Boolean(directPreset?.dynamic) }
  }
  const dynamic = findDynamicProviderByHost(connection.base_url)
  if (!dynamic) return { candidates: direct, isDynamic: false }
  const pickRole = (role: 'analysis' | 'vision' | 'asr' | 'image') => {
    const out: string[] = []
    for (const src of [dynamic.recommendedModels?.[role], dynamic.candidates?.[role]]) {
      if (Array.isArray(src)) {
        for (const id of src) {
          if (id && !out.includes(id)) out.push(id)
        }
      }
    }
    const def = dynamic.recommendedModels?.default_model || dynamic.defaultModel
    if (role === 'analysis' && def && !out.includes(def)) out.push(def)
    return out
  }
  return {
    candidates: {
      analysis: pickRole('analysis'),
      vision: pickRole('vision'),
      asr: pickRole('asr'),
      image: pickRole('image'),
    },
    isDynamic: true,
  }
}

function preferredWithLatest(eligible: ModelEntry[], curated: string[] = [], kind: 'language' | 'image' = 'language', isDynamic = false): string[] {
  if (isDynamic) return [...new Set(curated)]
  const liveIds = eligible.map(m => m.id)
  const newer = strictlyNewerGeneralModels(liveIds, curated, kind)
  return [...new Set([...newer, ...curated])]
}

/** Prefer newest live general models and curated preset candidates over arbitrary raw `/models` ordering when probing. */
export function pickRecommendedTestModel(connection: Pick<Connection, 'provider' | 'catalog_provider_id' | 'base_url' | 'enabled_model_ids' | 'failed_model_checks'>, list?: ModelList | null): string {
  const { candidates: catalog, isDynamic } = curatedCandidatesFor(connection)
  const curated = catalog?.analysis || []
  const allowed = connection.enabled_model_ids ? new Set(connection.enabled_model_ids) : null
  const eligible = (list?.models || []).filter(m =>
    (!allowed || allowed.has(m.id))
    && m.analysis
    && !isImageModel(m.id)
    && !m.asr
    && (!m.kind || m.kind === 'language')
    && !connection.failed_model_checks?.some(f => f.purpose === 'analysis' && f.model === m.id),
  )
  const preferred = preferredWithLatest(eligible, curated, 'language', isDynamic)
  for (const id of preferred) {
    const hit = eligible.find(m => m.id === id)
    if (hit) return hit.id
  }
  const ranked = rankByQuality(eligible, 'analysis')
  return ranked[0]?.id || curated[0] || ''
}

/** Only the selected account's discovered models may supply new assignments. */
export function recommendProviderSetup(
  settings: ModelSettings,
  connection: Connection,
  list: ModelList,
  options?: { replaceExisting?: boolean },
): ModelSettings | null {
  if (list.preview || !['live', 'cache'].includes(list.source)) return null
  const allowed = connection.enabled_model_ids ? new Set(connection.enabled_model_ids) : null
  const models = list.models.filter(model => !allowed || allowed.has(model.id))
  const { candidates: catalog, isDynamic } = curatedCandidatesFor(connection)
  const pick = (slot: 'analysis' | 'vision' | 'cover' | 'transcription', eligible: ModelEntry[], preferred: string[] = []) => {
    eligible = eligible.filter(m => !connection.failed_model_checks?.some(f => f.purpose === slot && f.model === m.id))
    const ranked = (slot === 'analysis' || slot === 'vision' || slot === 'cover')
      ? preferredWithLatest(eligible, preferred, slot === 'cover' ? 'image' : 'language', isDynamic)
      : preferred
    const current = settings[slot]
    const ids = [current?.connection_id === connection.id ? current.model : '', ...ranked]
    const curatedHit = ids.map(id => eligible.find(model => model.id === id)).find(Boolean)
    if (curatedHit) return curatedHit
    return rankByQuality(eligible, slot)[0]
  }
  const language = models.filter(m => m.analysis && !isImageModel(m.id) && !m.asr && (!m.kind || m.kind === 'language'))
  const visual = language.filter(m => m.capability === 'multimodal')
  const analysis = pick('analysis', settings.analysis_mode === 'visual' ? visual : language, catalog?.analysis)
  const vision = pick('vision', visual, catalog?.vision)
  const speech = pick('transcription', models.filter(m => m.asr && m.asr_supported && !m.asr_preview), catalog?.asr)
  const cover = pick('cover', models.filter(m => m.image), catalog?.image)
  if (!analysis && !vision && !speech && !cover) return null
  const replaceExisting = Boolean(options?.replaceExisting)
  const bind = (entry: ModelEntry): Assignment => ({
    connection_id: connection.id, model: entry.id, capability: entry.capability || 'auto', model_source: 'preset',
  })
  const next = { ...settings }
  if (analysis) next.analysis = bind(analysis)
  if (vision) next.vision = bind(vision)
  else if (replaceExisting || next.vision?.connection_id === connection.id) next.vision = null
  if (speech) next.transcription = { provider: 'cloud', model: speech.id, connection_id: connection.id, model_source: 'preset' }
  else if (replaceExisting || next.transcription?.connection_id === connection.id) next.transcription = { provider: 'whisper_local', model: 'base', model_source: 'preset' }
  if (cover) {
    next.cover_enabled = !settings.prefer_local_cover
    next.cover = bind(cover)
    next.cover_follows_analysis = !!analysis
  } else if (replaceExisting || next.cover?.connection_id === connection.id || (analysis && settings.cover_follows_analysis)) {
    next.cover = null
    next.cover_enabled = false
    next.cover_follows_analysis = false
  }
  return replaceExisting ? next : preserveFixedAssignments(settings, next, connection.id, new Set(models.map(m => m.id)))
}

export function preserveFixedAssignments(
  settings: ModelSettings,
  proposed: ModelSettings,
  activeConnectionId?: string,
  liveModelIds?: Set<string>,
): ModelSettings {
  const next = { ...proposed }
  const isMissingOnActive = (binding?: { connection_id?: string | null; model?: string } | null) =>
    Boolean(activeConnectionId && liveModelIds && binding?.connection_id === activeConnectionId && binding.model && !liveModelIds.has(binding.model))
  for (const role of ['analysis', 'vision', 'cover'] as const) {
    const binding = settings[role]
    if (binding?.model && binding.model_source !== 'preset' && !isMissingOnActive(binding)) next[role] = binding
  }
  const speech = settings.transcription
  if (speech?.model && speech.model_source !== 'preset' && !isMissingOnActive(speech)) next.transcription = speech
  if (settings.cover?.model && settings.cover.model_source !== 'preset' && !isMissingOnActive(settings.cover)) {
    next.cover_enabled = settings.cover_enabled
    next.cover_follows_analysis = settings.cover_follows_analysis
  }
  if (next.cover && next.cover.connection_id !== next.analysis?.connection_id) next.cover_follows_analysis = false
  return next
}
