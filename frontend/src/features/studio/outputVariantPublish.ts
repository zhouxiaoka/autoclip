import type { VariantProperties } from '../../analytics/studio'
import type { Draft, OutputVariant, RenderJob } from './types'

const VARIANT_ID = /^[a-zA-Z0-9_-]{1,100}$/

export function studioPublishPreviewPath(projectId: string, draftId: string, jobId: string, variantId?: string) {
  const query = new URLSearchParams({ publish: jobId })
  if (variantId) query.set('variant', variantId)
  return `/project/${projectId}/studio/${draftId}?${query}`
}

export function outputVariantPublishQuery(variant: OutputVariant) {
  return new URLSearchParams({ variant: variant.id, strategy: variant.strategy_id }).toString()
}

/** Which completed variant the publish page was opened for; only a bilibili variant goes straight to B站. */
export function outputVariantPublishTarget(search: string) {
  const params = new URLSearchParams(search)
  const id = params.get('variant') || ''
  if (!VARIANT_ID.test(id)) return { uploadPost: undefined, bilibili: undefined }
  return { uploadPost: id, bilibili: params.get('strategy') === 'bilibili' ? id : undefined }
}

const TEMPLATE_SLUG = /^[a-z][a-z0-9_-]{1,31}$/

function validTemplate(value?: string | null): string | undefined {
  if (!value) return undefined
  return value === 'classic' || TEMPLATE_SLUG.test(value) ? value : undefined
}

export function outputAnalytics(
  variant: OutputVariant,
  draft?: Draft,
  job?: RenderJob,
  recommendation?: Pick<VariantProperties, 'recommended_template' | 'accepted_recommendation'>,
  autoMotionOverride?: OutputVariant['automotion_beta'] | null,
): VariantProperties {
  const packaging = draft?.packaging
  const rendered = job?.result?.template_render?.template
  const template = validTemplate(rendered) || validTemplate(packaging?.template) || validTemplate(draft?.html_template)
  const autoMotion = autoMotionOverride !== undefined ? autoMotionOverride : variant.automotion_beta
  const automotionAvailable = Boolean(autoMotion?.status === 'enhanced' && autoMotion.enhanced_job_id)
  const showingEnhanced = Boolean(automotionAvailable && autoMotion?.active_version === 'enhanced')
  const renderVariant = showingEnhanced
    ? 'automotion_enhanced'
    : (packaging || rendered ? 'packaging_only' : 'raw')
  return {
    strategy_id: variant.strategy_id,
    framing: variant.framing,
    template,
    packaging_style: packaging ? packaging.style || (packaging.template === 'podcast_en' ? 'pop' : 'classic') : undefined,
    outro_applied: job?.result?.outro_applied,
    recommended_template: recommendation?.recommended_template,
    accepted_recommendation: recommendation?.accepted_recommendation,
    render_variant: renderVariant,
    automotion_available: automotionAvailable,
  }
}
