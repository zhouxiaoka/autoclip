import type { AutoMotionBetaState, Draft, OutputVariant, RenderJob } from './types'

/**
 * Templates whose visual layout conflicts with AutoMotion Ink cutaways
 * (3D speaker-occlusion depth templates, meme/GTA full-frame overlays, and split/PiP overlays).
 *
 * Landscape templates (including `editorial_landscape` and the Astra 16:9 templates)
 * support `caption_only` cutaways and MUST NOT be listed here.
 */
export const AUTOMOTION_CONFLICT_TEMPLATES = new Set<string>([
  'depth_billboard',
  'depth_zen',
  'depth_card_peek',
  'depth_chapter_num',
  'depth_neon_glow',
  'gta_wasted',
  'meme_setup',
  'streamer_pip',
  'streamer_split',
])

export function isAutoMotionConflictingTemplate(templateId?: string | null): boolean {
  const normalized = String(templateId || '').trim().toLowerCase()
  if (!normalized || normalized === 'classic' || normalized === 'none') return false
  if (normalized.startsWith('depth_')) return true
  return AUTOMOTION_CONFLICT_TEMPLATES.has(normalized)
}

export function resolveVariantTemplateId(
  variant: Pick<OutputVariant, 'html_template'>,
  draft?: Pick<Draft, 'html_template'>,
  job?: Pick<RenderJob, 'html_template' | 'requested_template' | 'result'>,
): string {
  return String(
    variant.html_template
    || draft?.html_template
    || job?.result?.template_render?.template
    || job?.requested_template
    || job?.html_template
    || '',
  ).trim()
}

/**
 * Determine whether the manual AutoMotion trigger should be offered for a variant.
 * Respects explicit backend capability flags (`variant.automotion_eligible` or
 * `automotion_beta.eligible`) first, falling back to the frontend conflict-template guard.
 */
/** Normalize any aspect token or output dimensions to canonical 'portrait' | 'landscape'. */
export function normalizeAutoMotionAspect(
  aspect?: string | null,
  dimensions?: { width?: number | null; height?: number | null } | null,
  strategyFallback?: 'portrait' | 'landscape',
): 'portrait' | 'landscape' {
  const token = String(aspect || '').trim().toLowerCase()
  if (token === 'portrait' || token === '9:16' || token === 'vertical') return 'portrait'
  if (token === 'landscape' || token === '16:9' || token === 'horizontal') return 'landscape'
  const w = Number(dimensions?.width || 0)
  const h = Number(dimensions?.height || 0)
  if (w > 0 && h > 0) {
    return h > w ? 'portrait' : 'landscape'
  }
  return strategyFallback || 'portrait'
}

export function isAutoMotionTemplateEligible(
  variant: Pick<OutputVariant, 'html_template' | 'automotion_eligible'>,
  draft?: Pick<Draft, 'html_template'>,
  job?: Pick<RenderJob, 'html_template' | 'requested_template' | 'result'>,
  autoMotion?: Pick<AutoMotionBetaState, 'eligible'> | null,
): boolean {
  if (typeof variant.automotion_eligible === 'boolean') {
    return variant.automotion_eligible
  }
  if (typeof autoMotion?.eligible === 'boolean') {
    return autoMotion.eligible
  }
  return !isAutoMotionConflictingTemplate(resolveVariantTemplateId(variant, draft, job))
}
