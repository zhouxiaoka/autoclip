import { flagAssigned } from './flags'
import { captureBusinessEvent } from './posthog'
import { workflow } from './observer'
import { ERROR_CODE, errorCode, safeStudioProperties, telemetryId, type Properties, type StudioSnapshot } from './workflow'

/** Only allowlisted values and randomly generated telemetry correlation tokens leave the app.
 * Internal project/job IDs, URLs, filenames, content and model output stay local. */
export async function observeStudioOperation<T>(
  name: 'studio_import' | 'studio_confirm' | 'studio_export' | 'studio_rescreen' | 'studio_retry' | 'studio_plan_update' | 'studio_draft_create' | 'studio_draft_save' | 'studio_draft_duplicate' | 'studio_rewrite' | 'studio_analysis_preferences' | 'vision_provider_test' | 'vision_provider_save' | 'social_publish' | 'studio_auto_frame' | 'studio_framing_install' | 'studio_platform_append' | 'studio_variant_retry' | 'studio_variant_produce' | 'studio_post_save' | 'studio_cover_redesign',
  action: () => Promise<T>, accepted: (result: T, props: Properties) => void = () => {}, properties: Record<string, unknown> = {},
): Promise<T> {
  const props = safeStudioProperties({ ...properties, operation_id: telemetryId() })
  const started = Date.now(), generation = workflow.generation()
  const enabled = workflow.active(generation)
  if (enabled) captureBusinessEvent(`${name}_requested`, props)
  try {
    const result = await action()
    if (enabled && workflow.active(generation)) {
      captureBusinessEvent(`${name}_accepted`, { ...props, request_duration_ms: Date.now() - started })
      try { accepted(result, props) } catch { /* local watch failures never change the API result */ }
    }
    return result
  } catch (error) {
    if (enabled && workflow.active(generation)) captureBusinessEvent(`${name}_request_failed`, {
      ...props, error_code: errorCode(error), request_duration_ms: Date.now() - started,
    })
    throw error
  }
}

export function trackQuickOutputPlatforms(properties: Record<string, unknown>) {
  captureBusinessEvent('studio_platforms_selected', safeStudioProperties(properties))
}

/** X1: the diagnose panel opened after two failures with the same error_code. */
export function trackDiagnoseOpened(errorCode?: string | null, suggestion?: string | null) {
  const safe = safeStudioProperties({ error_code: errorCode || 'unknown', suggestion: suggestion || 'none' })
  captureBusinessEvent('diagnose_opened', {
    ...safe,
    error_code: typeof safe.error_code === 'string' ? safe.error_code : 'unknown',
    suggestion: typeof safe.suggestion === 'string' ? safe.suggestion : 'none',
  })
}

/** X1: the user took the suggested step, or tried the sample video. */
export function trackDiagnoseAction(action: 'switch_model' | 'install_transcription' | 'change_material' | 'example') {
  const safe = safeStudioProperties({ action })
  if (typeof safe.action === 'string') captureBusinessEvent('diagnose_action', safe)
}

/** Last emitted ASR state. Repeated probes of the same state are not another check. */
let lastAsrReadiness = ''

/** ASR readiness when the allowlisted state changes. Enums and booleans only. */
export function trackAsrReadiness(properties: Record<string, unknown>) {
  const props = safeStudioProperties(properties)
  props.success_rate_schema_version = 1
  const signature = JSON.stringify([props.provider, props.code, props.has_subtitle, props.blocked])
  if (signature === lastAsrReadiness) return
  lastAsrReadiness = signature
  captureBusinessEvent('asr_readiness_checked', props)
}

/** User changed the default HTML template before import. Enums and a random flow id only. */
export function trackTemplateOverride(properties: Record<string, unknown>) {
  captureBusinessEvent('studio_template_overridden', safeStudioProperties({ ...properties, stage: properties.stage || 'pre_import' }))
}

/** Visual or text picker became visible. `recommended` is the style adoption is measured against. */
export function trackTemplatePickerShown(properties: Record<string, unknown>) {
  captureBusinessEvent('studio_template_picker_shown', safeStudioProperties(properties))
}

/** One preview started. Loops do not emit again until the card is entered again. */
export function trackTemplatePreviewPlayed(properties: Record<string, unknown>) {
  captureBusinessEvent('studio_template_preview_played', safeStudioProperties(properties))
}

export function trackTemplatePreviewFailed(properties: Record<string, unknown>) {
  captureBusinessEvent('studio_template_preview_failed', safeStudioProperties(properties))
}

export function trackTemplateRestore(properties: Record<string, unknown>) {
  captureBusinessEvent('studio_template_restore_recommended', safeStudioProperties(properties))
}

/** AI Style Cloner lifecycle events: enums and counts only; URLs, filenames and free-text instructions never leave the app. */
export function trackTemplateCloneStarted(properties: Record<string, unknown>) {
  captureBusinessEvent('studio_template_clone_started', safeStudioProperties(properties))
}

export function trackTemplateCloneCompleted(properties: Record<string, unknown>) {
  captureBusinessEvent('studio_template_clone_completed', safeStudioProperties(properties))
}

export function trackTemplateCloneRefined(properties: Record<string, unknown>) {
  captureBusinessEvent('studio_template_clone_refined', safeStudioProperties(properties))
}

export function trackTemplateCloneSaved(properties: Record<string, unknown>) {
  captureBusinessEvent('studio_template_clone_saved', safeStudioProperties(properties))
}

/** New import events stay quiet until the caller confirms a real flag assignment. */
function trackAssigned(name: string, properties: Record<string, unknown>, assigned: boolean) {
  if (!assigned) return
  captureBusinessEvent(name, safeStudioProperties(properties))
}

export function trackOneClickStarted(properties: Record<string, unknown>, assigned: boolean) {
  trackAssigned('studio_one_click_started', properties, assigned)
}

export function trackOneClickUndone(properties: Record<string, unknown>, assigned: boolean) {
  trackAssigned('studio_one_click_undone', properties, assigned)
}

export function trackAutoChoiceOverridden(properties: Record<string, unknown>, assigned: boolean) {
  trackAssigned('studio_auto_choice_overridden', properties, assigned)
}

export function trackLegacyEntry(properties: Record<string, unknown>, assigned: boolean) {
  trackAssigned('studio_legacy_entry_used', properties, assigned)
}

export type RenderVariant = 'automotion_enhanced' | 'packaging_only' | 'raw'

/** Enum/boolean summary of one output variant for delivery events; never titles, captions or names. */
export type VariantProperties = { strategy_id?: string; template?: string; packaging_style?: string; framing?: string; artifact_type?: 'video' | 'publish_kit' | 'combined' | 'cover_3x4'; outro_applied?: boolean; recommended_template?: string; accepted_recommendation?: boolean; matcher_version?: 'v1' | 'v2'; candidate_rank?: number; collection?: string; archetype?: string; exploration_slot?: boolean; render_variant?: RenderVariant; automotion_available?: boolean }

/** Share intent only: which enum target, never the caption, title or link text. */
export function trackOutputShare(projectId: string, properties: { share_target: 'copy_caption' | 'use_case_discussion' | 'copy_and_save' | 'github_star' | 'creator_launcher' } & VariantProperties) {
  captureBusinessEvent('studio_output_shared', safeStudioProperties({ ...workflow.context(projectId), ...properties }))
}

/** Native NLE project export telemetry: format & delivery enums only, never file paths or draft titles. */
export function trackNleExported(
  projectId: string,
  properties: {
    nle_format: 'premiere_xml' | 'fcpxml' | 'edl' | 'jianying' | 'capcut'
    nle_delivery: 'zip' | 'local_draft'
    aspect?: string
    subtitle_enabled?: boolean
    scene_count?: number
  },
) {
  captureBusinessEvent('studio_nle_exported', safeStudioProperties({ ...workflow.context(projectId), ...properties }))
}

/** Hook Studio opening headline & highlight lead-in usage: enums/booleans/counts only, never user text. */
export function trackHookApplied(
  projectId: string,
  properties: {
    hook_angle: 'contrarian' | 'result' | 'question' | 'custom'
    has_lead_in?: boolean
    created_versions?: number
    aspect?: string
  },
) {
  captureBusinessEvent('studio_hook_applied', safeStudioProperties({ ...workflow.context(projectId), ...properties }))
}

/** First play of a rendered output video on a result card; enum properties only. */
export function trackOutputPlayed(projectId: string, properties: VariantProperties = {}, jobId?: string) {
  captureBusinessEvent('studio_output_played', safeStudioProperties({ ...workflow.context(projectId, jobId), ...properties }))
}

/** Session-level playback summary emitted at most once per played output (on end or unmount). */
export function trackOutputPlayEnded(
  projectId: string,
  properties: VariantProperties & {
    clip_duration_ms?: number
    watch_duration_ms: number
    watch_ratio?: number
    completed_playback: boolean
  },
  jobId?: string,
) {
  captureBusinessEvent('studio_output_play_ended', safeStudioProperties({ ...workflow.context(projectId, jobId), ...properties }))
}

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

/** User clicked the opt-in AutoMotion Beta button on a completed output variant card. */
export function trackAutoMotionRequested(
  projectId: string,
  properties: { aspect?: string | null; template_id?: string; source_surface?: 'output_variant_card' } = {},
) {
  captureBusinessEvent('automotion_beta_requested', safeStudioProperties({
    ...workflow.context(projectId),
    source_surface: 'output_variant_card',
    ...properties,
    aspect: normalizeAutoMotionAspect(properties.aspect),
  }))
}

/** User toggled between Original and AutoMotion Enhanced versions on an output variant card. */
export function trackAutoMotionVersionSwitched(projectId: string, version: 'original' | 'enhanced') {
  captureBusinessEvent('automotion_beta_version_switched', safeStudioProperties({
    ...workflow.context(projectId),
    version,
  }))
}

export const OUTPUT_ISSUE_TAGS = ['text_overlap', 'cover_text', 'bad_crop', 'bad_selection', 'audio_sync'] as const
export type OutputIssueTag = (typeof OUTPUT_ISSUE_TAGS)[number]

/** Anonymous rating and optional allowlisted bad-case tags; free text never enters PostHog. */
export function trackOutputRating(
  projectId: string,
  properties: {
    output_rating: 'ready' | 'needs_edit' | 'unusable'
    rating_trigger?: 'card_dislike' | 'post_download'
    issue_tags?: readonly OutputIssueTag[]
  } & VariantProperties,
) {
  captureBusinessEvent('studio_output_rated', safeStudioProperties({ ...workflow.context(projectId), ...properties }))
}

/** Navigation intent only; no claim about successful disk writes. */
export function studioDownloadRequested(projectId?: string, jobId?: string, variant: VariantProperties = {}) {
  captureBusinessEvent('studio_download_requested', safeStudioProperties({ ...workflow.context(projectId, jobId), artifact_type: 'video', ...variant, download_mode: 'browser' }))
}

export async function observeStudioDownload<T>(action: () => Promise<T>, projectId?: string, jobId?: string, variant: VariantProperties = {}): Promise<T> {
  const generation = workflow.generation(), started = Date.now()
  const enabled = workflow.active(generation)
  const props = safeStudioProperties({ ...workflow.context(projectId, jobId), artifact_type: 'video', ...variant, operation_id: telemetryId(), download_mode: 'native' })
  const emit = (name: string, result: Properties = {}) => {
    if (enabled && workflow.active(generation)) captureBusinessEvent(name, { ...props, ...result })
  }
  emit('studio_download_requested')
  try {
    const result = await action()
    emit('studio_download_saved', { duration_ms: Date.now() - started })
    return result
  } catch (error) {
    emit('studio_download_failed', { duration_ms: Date.now() - started, error_code: errorCode(error) })
    throw error
  }
}

export function studioImportProperties(body: FormData): Record<string, unknown> {
  const obsCaptureId = body.get?.('obs_capture_id')
  let source_type = obsCaptureId ? 'obs' : body.get?.('twitch_video_id') ? 'twitch' : 'file'
  const url = body.get?.('url')
  if (typeof url === 'string' && url) {
    source_type = 'other_url'
    try {
      const host = new URL(url).hostname.toLowerCase()
      if (host === 'youtu.be' || host === 'youtube.com' || host.endsWith('.youtube.com')) source_type = 'youtube'
      else if (host === 'b23.tv' || host === 'bilibili.com' || host.endsWith('.bilibili.com')) source_type = 'bilibili'
    } catch { /* invalid input remains an enum; URL is never captured */ }
  }
  const replayRaw = body.get?.('replay_source')
  const replay_source = typeof replayRaw === 'string' && replayRaw ? replayRaw : undefined
  const material_origin = obsCaptureId ? 'obs' : 'user'
  const supplied = body.get?.('flow_id')
  const flow_id = typeof supplied === 'string' && /^t-[a-z0-9-]{10,100}$/.test(supplied) ? supplied : telemetryId()
  const TEMPLATE_SLUG_RE = /^[a-z][a-z0-9_-]{1,63}$/
  const chosen = body.get?.('html_template')
  const template = typeof chosen === 'string' && (chosen === 'classic' || TEMPLATE_SLUG_RE.test(chosen)) ? chosen : undefined
  const recommendedRaw = body.get?.('recommended_template')
  const recommended_template = typeof recommendedRaw === 'string' && (recommendedRaw === 'classic' || TEMPLATE_SLUG_RE.test(recommendedRaw)) ? recommendedRaw : undefined
  const matcherRaw = body.get?.('matcher_version')
  const matcher_version = matcherRaw === 'v1' || matcherRaw === 'v2' ? matcherRaw : undefined
  const sourceRaw = body.get?.('template_source')
  const template_source = sourceRaw === 'builtin' || sourceRaw === 'installed' || sourceRaw === 'remote' ? sourceRaw : undefined
  const explorationRaw = body.get?.('exploration_slot')
  const exploration_slot = explorationRaw === 'true' ? true : explorationRaw === 'false' ? false : undefined
  const slotRaw = body.get?.('slot_index')
  const slotNum = typeof slotRaw === 'string' && slotRaw !== '' ? Number(slotRaw) : Number.NaN
  const slot_index = Number.isInteger(slotNum) && slotNum >= 0 ? slotNum : undefined
  return { material_origin, flow_id, source_type, replay_source, has_subtitle: !!body.get?.('subtitle'), goal: body.get?.('goal'), aspect: body.get?.('aspect') || 'auto', portrait_style: body.get?.('portrait_style') || 'auto', template, recommended_template, matcher_version, template_source, exploration_slot, slot_index, accepted_recommendation: template && recommended_template ? template === recommended_template : undefined, platform_count: Array.from(body.entries?.() || []).filter(([key]) => key === 'platforms').length,
    // Omitted means the backend's saved preference: do not claim it is enabled.
    brand_outro_enabled: body.get?.('brand_outro_enabled') === 'true' ? true : body.get?.('brand_outro_enabled') === 'false' ? false : undefined }
}

export function studioGoals(goals: string[]): Properties {
  return { goal_content: goals.includes('content'), goal_highlight: goals.includes('highlight'), goal_promo: goals.includes('promo') }
}

/** Called only for a submission enrolled in this mounted publish page. */
export function socialPublishObserved(generation: number, properties: Record<string, unknown>) {
  if (workflow.active(generation)) captureBusinessEvent('social_publish_finished', safeStudioProperties(properties))
}

export function socialPublishOutcome(status: string, scheduled: boolean, results: {success: boolean; skipped?: boolean; fallback_to_inbox?: boolean}[]): string {
  if (status === 'failed') return 'error'
  const failed = results.some(r => !r.success && !r.skipped)
  const success = results.some(r => r.success && !r.skipped)
  if (failed) return success ? 'partial' : 'error'
  if (scheduled) return 'scheduled'
  if (results.some(r => r.fallback_to_inbox)) return 'inbox'
  // A completed gateway with no platform evidence is not proof of publishing.
  return success ? 'success' : 'unknown'
}

type PublishJobLike = {
  status?: string
  error?: string
  error_code?: string
  http_status?: number
  platforms?: string[]
  remote?: { status?: string; message?: string; results?: { platform?: string; success?: boolean; skipped?: boolean; error?: string | null; message?: string | null }[] }
  results?: { platform?: string; success?: boolean; skipped?: boolean; error?: string | null; message?: string | null }[]
}

type PublishSettledLike = {
  failed?: boolean
  error?: string
  results?: { platform?: string; success?: boolean; skipped?: boolean; error?: string | null; message?: string | null }[]
}

/** Extract bounded HTTP status code (400-599) from a failed/partial publish job. */
export function socialPublishHttpStatus(job: PublishJobLike, settled?: PublishSettledLike): number | undefined {
  if (typeof job?.http_status === 'number' && Number.isInteger(job.http_status) && job.http_status >= 400 && job.http_status <= 599) {
    return job.http_status
  }
  const results = settled?.results?.length ? settled.results : (job?.remote?.results?.length ? job.remote.results : job?.results || [])
  const snippets = [
    job?.error,
    settled?.error,
    job?.remote?.message,
    ...results.filter(r => !r.success && !r.skipped).flatMap(r => [r.error, r.message]),
  ].filter((s): s is string => typeof s === 'string' && s.trim().length > 0)
  const match = snippets.join(' | ').match(/\b(?:http[_\s]*)?([45][0-9]{2})\b/i)
  if (!match) return undefined
  const parsed = Number(match[1])
  return Number.isInteger(parsed) && parsed >= 400 && parsed <= 599 ? parsed : undefined
}

/** Resolve normalized single platform name or 'multi' for a social_publish_finished event. */
export function socialPublishPlatform(job: PublishJobLike, settled?: PublishSettledLike, gateway?: string): string | undefined {
  const results = settled?.results?.length ? settled.results : (job?.remote?.results?.length ? job.remote.results : job?.results || [])
  const rawList = [
    ...results.map(r => r.platform),
    ...(Array.isArray(job?.platforms) ? job.platforms : []),
  ]
    .map(p => (typeof p === 'string' ? p.trim().toLowerCase() : ''))
    .filter(Boolean)
  const unique = Array.from(new Set(rawList))
  if (unique.length === 1) return unique[0]
  if (unique.length > 1) return 'multi'
  if (gateway === 'bilibili' || gateway === 'bluesky') return gateway
  return undefined
}

/** Map a failed/partial social publish job to an allowlisted error_code without leaking raw text. */
export function socialPublishErrorCode(job: PublishJobLike, settled?: PublishSettledLike): string {
  const direct = typeof job?.error_code === 'string' ? job.error_code.trim() : ''
  if (direct && ERROR_CODE.test(direct)) return direct

  const results = settled?.results?.length ? settled.results : (job?.remote?.results?.length ? job.remote.results : job?.results || [])
  const snippets = [
    job?.error,
    settled?.error,
    job?.remote?.message,
    ...results.filter(r => !r.success && !r.skipped).flatMap(r => [r.error, r.message]),
  ].filter((s): s is string => typeof s === 'string' && s.trim().length > 0)
  const text = snippets.join(' | ').toLowerCase()

  if (job?.remote?.status === 'not_found') return 'missing_resource'
  if (/\b(?:401|403)\b|unauthoriz|forbidden|cookie|token|expired|re-?connect|auth(?:entication)?|login|not\s+configured|未登录|过期|授权|重新连接/.test(text)) {
    return 'authentication'
  }
  if (/\b429\b|rate\s*limit|too\s*many\s*requests|quota|频次|限流|额度/.test(text)) {
    return 'rate_limited'
  }
  if (/timed?\s*out|timeout|econnaborted|etimedout|超时/.test(text)) {
    return 'timeout'
  }
  const httpMatch = text.match(/\b(?:http[_\s]*)?([45][0-9]{2})\b/)
  if (httpMatch && ERROR_CODE.test(`http_${httpMatch[1]}`)) {
    return `http_${httpMatch[1]}`
  }
  if (/econnrefused|enotfound|err_network|network|socket|connection|dns|fetch\s*failed|网络/.test(text)) {
    return 'network'
  }
  if (/not\s*found|missing|no\s+such\s+file|不存在|找不到/.test(text)) {
    return 'missing_resource'
  }
  if (/invalid|validation|too\s*long|too\s*large|aspect|format|duration|unsupported|参数|格式|时长|过大/.test(text)) {
    return 'validation'
  }
  if (/refused|rejected|banned|blocked|policy|violation|审核|拒绝|违规/.test(text)) {
    return 'refused'
  }
  if (/upstream|gateway|service\s+unavailable|bad\s+gateway|provider|服务器错误/.test(text)) {
    return 'provider_error'
  }
  return 'unknown'
}

/** Reuse the snapshot already shown by the UI; quick confirmations must not
 * overwrite screening results before the background observer's next poll. */
export async function observeStudioWorkspace<T extends StudioSnapshot>(projectId: string, action: () => Promise<T>): Promise<T> {
  const generation = workflow.generation(), enabled = workflow.active(generation)
  const watches = enabled ? workflow.list().filter(watch => watch.kind.startsWith('studio-') && (watch.projectId || watch.id) === projectId) : []
  const snapshot = await action()
  if (enabled && workflow.active(generation)) workflow.rememberProject(projectId, snapshot as Record<string, unknown>)
  if (enabled && workflow.active(generation)) {
    try {
      for (const watch of watches) {
        workflow.noteFirstClip(watch, snapshot, flagAssigned('render_top_first'))
        workflow.observeStudio(watch, snapshot)
      }
    } catch { /* telemetry cannot prevent the editor from opening */ }
  }
  return snapshot
}

/** F4: URL preview card shown after inspect-url. */
export function trackImportPreviewShown(properties: {
  route: 'platform_subtitle' | 'local_transcription' | 'visual'
  duration_bucket: 'short' | 'medium' | 'long' | 'unknown'
  has_platform_subtitle: boolean
}) {
  captureBusinessEvent('import_preview_shown', safeStudioProperties(properties))
}

/** v1.8.0 K-Factor: user exported a share card, wrapped link, or comment copy. */
export function trackShareCardExported(properties: {
  kind: 'clip_card_png' | 'clip_card_mp4' | 'wrapped_link' | 'wrapped_png' | 'comment_copy'
  with_return_qr: boolean
  template_id?: string | null
}) {
  const payload: Properties = {
    kind: properties.kind,
    with_return_qr: Boolean(properties.with_return_qr),
  }
  if (typeof properties.template_id === 'string' && /^[a-z][a-z0-9_-]{0,63}$/.test(properties.template_id)) {
    payload.template_id = properties.template_id
  }
  captureBusinessEvent('share_card_exported', payload)
}

/** v1.8.0 K-Factor: user activated a template via autoclip://style/<id> or query deep link. */
export function trackDeeplinkStyleActivated(properties: {
  template_id: string
  auto_installed: boolean
  source: 'protocol' | 'query'
}) {
  if (!/^[a-z][a-z0-9_-]{0,63}$/.test(properties.template_id)) return
  captureBusinessEvent('deeplink_style_activated', {
    template_id: properties.template_id,
    auto_installed: Boolean(properties.auto_installed),
    source: properties.source,
  })
}

/** v1.8.0 Scheme A: user started zero-key <=30s local preview of their own video. */
export function trackStudioLocalPreviewStarted(properties: {
  template_id: string
  source: 'setup_modal' | 'import_blocked_card' | 'welcome_drop'
  has_subtitle_file: boolean
}) {
  const payload: Properties = {
    source: properties.source,
    has_subtitle_file: Boolean(properties.has_subtitle_file),
  }
  if (/^[a-z][a-z0-9_-]{0,63}$/.test(properties.template_id)) {
    payload.template_id = properties.template_id
  }
  captureBusinessEvent('studio_local_preview_started', payload)
}

/** v1.8.0 Scheme A: zero-key local preview finished or failed. */
export function trackStudioLocalPreviewCompleted(properties: {
  outcome: 'completed' | 'failed'
  template_id: string
  subtitle_mode: 'provided' | 'local_asr' | 'none'
  fallback_used: boolean
  duration_ms?: number
  error_code?: string
}) {
  const payload: Properties = {
    outcome: properties.outcome,
    subtitle_mode: properties.subtitle_mode,
    fallback_used: Boolean(properties.fallback_used),
  }
  if (/^[a-z][a-z0-9_-]{0,63}$/.test(properties.template_id)) {
    payload.template_id = properties.template_id
  }
  if (typeof properties.duration_ms === 'number' && Number.isFinite(properties.duration_ms) && properties.duration_ms >= 0) {
    payload.duration_ms = Math.round(properties.duration_ms)
  }
  if (properties.error_code && /^[a-z0-9_]{1,40}$/.test(properties.error_code)) {
    payload.error_code = properties.error_code
  }
  captureBusinessEvent('studio_local_preview_completed', payload)
}

/** v1.8.0 Scheme A: user clicked Configure API Key CTA after viewing their own video preview. */
export function trackStudioLocalPreviewSetupClicked(properties: {
  template_id?: string | null
  source: 'screening_modal' | 'import_blocked_card'
}) {
  const payload: Properties = {
    source: properties.source,
  }
  if (typeof properties.template_id === 'string' && /^[a-z][a-z0-9_-]{0,63}$/.test(properties.template_id)) {
    payload.template_id = properties.template_id
  }
  captureBusinessEvent('studio_local_preview_setup_clicked', payload)
}
