/**
 * Image-model id markers — must stay identical to backend.core.model_catalog._IMAGE_MARKERS.
 * Used when ModelEntry.image / analysis flags are missing (backfill / custom input).
 */

export const IMAGE_MARKERS = [
  'gpt-image',
  'dall-e',
  'seedream',
  'wanx',
  'flux',
  'imagen',
  't2i',
  'midjourney',
  'ideogram',
  'recraft',
  'stable-diffusion',
  'sdxl',
  'sd3',
  'kolors',
  'cogview',
  'hunyuan-image',
  'qwen-image',
] as const

/** Substring match on the lowercased model id (same rule as backend is_image_model). */
export function isImageMarker(id: string | null | undefined): boolean {
  const name = (id || '').toLowerCase()
  if (!name) return false
  return IMAGE_MARKERS.some(marker => name.includes(marker))
}

export const NON_CHAT_MARKERS = [
  'whisper',
  'sensevoice',
  'paraformer',
  'fun-asr',
  'qwen-audio',
  'qwen3-asr',
  'transcribe',
  'embed',
  'rerank',
  'bge-',
  'tts-',
  '-tts',
] as const

/**
 * Prefer ModelEntry flags when present; fall back to id markers.
 * Priority: entry.image && !entry.analysis → image; else marker match.
 */
export function isImageModel(
  id: string | null | undefined,
  entry?: { image?: boolean; analysis?: boolean } | null,
): boolean {
  if (entry && entry.image === true && entry.analysis !== true) return true
  return isImageMarker(id)
}

/** True for image-generation, ASR, TTS, or embedding/rerank models that cannot serve chat/vision. */
export function isNonChatModel(
  id: string | null | undefined,
  entry?: { image?: boolean; analysis?: boolean; asr?: boolean } | null,
): boolean {
  if (isImageModel(id, entry)) return true
  if (entry && entry.asr === true && entry.analysis !== true) return true
  const name = (id || '').trim().toLowerCase()
  if (!name) return false
  return NON_CHAT_MARKERS.some(marker => name.includes(marker))
}

/** True when a model entry/id is eligible for the analysis (chat) slot. */
export function isEligibleAnalysisModel(
  id: string | null | undefined,
  entry?: { image?: boolean; analysis?: boolean; asr?: boolean } | null,
): boolean {
  if (!id || !id.trim()) return false
  if (entry && entry.analysis === false) return false
  return !isNonChatModel(id, entry)
}
