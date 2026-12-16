/**
 * 关键业务事件（见 ROADMAP.md Phase 0：导入 / 出片 / 失败 / 设置 key）。
 *
 * 统一在这里定义事件名与载荷类型，避免裸字符串散落各处。
 * 所有 capture 都通过 trackEvent，未初始化 / 已关闭时自动 no-op。
 */
import { captureBusinessEvent } from './posthog'
import { telemetryProvider } from './successRateContract'
import { hasTrackingParam } from './trackingUrl'

export { hasTrackingParam }

export const AnalyticsEvent = {
  /** 导入素材（上传/选择视频开始一个项目） */
  VideoImported: 'video_imported',
  /** Legacy: one downloadVideo call received a file and triggered browser download. */
  ClipsExported: 'clips_exported',
  /** 关键流程失败（导入/转写/切片/导出任一环节） */
  ProcessingFailed: 'processing_failed',
  /** 设置/更新 LLM API key */
  ApiKeyConfigured: 'api_key_configured',
  /** 打开赞助商的注册 / 接入说明链接（只记录是哪家、哪个入口、是否带归因参数） */
  SponsorLinkOpened: 'sponsor_link_opened',
  /** 用户新增或保存供应商连接（仅上报白名单枚举/布尔，绝不含 Key / BaseURL） */
  ProviderConnectionSaved: 'provider_connection_saved',
  /** 历史兼容事件；当前有真实素材的示例改用 example_project_open_* 与 example_project_viewed */
  ExampleProjectOpened: 'example_project_opened',
} as const

export type AnalyticsEventName =
  (typeof AnalyticsEvent)[keyof typeof AnalyticsEvent]

export type ProviderSavePlacement = 'home_setup' | 'import_card' | 'settings'

const openedSponsorOutlinks = new Set<string>()

function normProviderId(id: string | null | undefined): string {
  return typeof id === 'string' ? id.trim().toLowerCase() : ''
}

export function hasOpenedSponsorOutlink(provider: string | null | undefined): boolean {
  const key = normProviderId(provider)
  return Boolean(key && openedSponsorOutlinks.has(key))
}

export function resetOpenedSponsorOutlinksForTests(): void {
  openedSponsorOutlinks.clear()
}

/** 通用埋点入口。posthog 未初始化或已 opt-out 时为 no-op（内部已处理）。 */
const LEGACY_EVENTS = new Set<AnalyticsEventName>([
  AnalyticsEvent.VideoImported,
  AnalyticsEvent.ClipsExported,
  AnalyticsEvent.ProcessingFailed,
  AnalyticsEvent.ApiKeyConfigured,
  AnalyticsEvent.ExampleProjectOpened,
])

function trackEvent(
  name: AnalyticsEventName,
  properties?: Record<string, string | number | boolean | undefined>,
): void {
  captureBusinessEvent(name, LEGACY_EVENTS.has(name) ? { ...properties, legacy: true } : properties)
}

export function trackVideoImported(props?: {
  source?: 'upload' | 'url' | 'local'
  fileType?: string
  durationSec?: number
  sizeBytes?: number
}): void {
  trackEvent(AnalyticsEvent.VideoImported, props)
}

export function trackClipsExported(props?: {
  clipCount?: number
  durationSec?: number
  withSubtitles?: boolean
  exportType?: 'clip' | 'collection' | 'project'
}): void {
  trackEvent(AnalyticsEvent.ClipsExported, props)
}

export function trackProcessingFailed(props: {
  stage: 'import' | 'transcribe' | 'analyze' | 'clip' | 'export' | 'other'
  message?: string
  code?: string | number
}): void {
  // Never send arbitrary exception text (may contain tokens, URLs or local paths).
  trackEvent(AnalyticsEvent.ProcessingFailed, { stage: props.stage, code: props.code })
}

export function trackSponsorLinkOpened(props: {
  sponsor: string
  target: 'register' | 'guide' | 'referral'
  placement: 'settings_model' | 'home_setup' | 'import_card'
  has_tracking_param?: boolean
}): void {
  const sponsor = normProviderId(props.sponsor)
  if (sponsor) openedSponsorOutlinks.add(sponsor)
  const payload: Record<string, string | boolean> = {
    sponsor: props.sponsor,
    target: props.target,
    placement: props.placement,
  }
  if (typeof props.has_tracking_param === 'boolean') {
    payload.has_tracking_param = props.has_tracking_param
  }
  trackEvent(AnalyticsEvent.SponsorLinkOpened, payload)
}

const SAFE_HOST_RE = /^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*)$/

function safeBaseUrlHost(host: string | null | undefined): string | undefined {
  if (typeof host !== 'string') return undefined
  const norm = host.trim().toLowerCase()
  if (!norm) return undefined
  return norm === 'local' || SAFE_HOST_RE.test(norm) ? norm : undefined
}

const SAFE_SPONSOR_ID_RE = /^[a-z][a-z0-9_-]{1,31}$/

export function trackProviderConnectionSaved(props: {
  provider: string
  is_sponsor: boolean
  sponsor_id?: string
  came_from_outlink?: boolean
  placement: ProviderSavePlacement
  base_url_host?: string
}): void {
  const raw = normProviderId(props.provider)
  if (!raw) return
  const provider = telemetryProvider(raw)
  const rawSponsorId = normProviderId(props.sponsor_id)
  const sponsorId = SAFE_SPONSOR_ID_RE.test(rawSponsorId) ? rawSponsorId : undefined
  const placement: ProviderSavePlacement =
    props.placement === 'home_setup' || props.placement === 'import_card' ? props.placement : 'settings'
  const cameFromOutlink = typeof props.came_from_outlink === 'boolean'
    ? props.came_from_outlink
    : (
        (sponsorId ? hasOpenedSponsorOutlink(sponsorId) : false)
        || hasOpenedSponsorOutlink(raw)
        || hasOpenedSponsorOutlink(provider)
      )
  const host = safeBaseUrlHost(props.base_url_host)
  const payload: Record<string, string | boolean> = {
    provider,
    is_sponsor: Boolean(props.is_sponsor),
    came_from_outlink: cameFromOutlink,
    placement,
  }
  if (sponsorId) payload.sponsor_id = sponsorId
  if (host) payload.base_url_host = host
  trackEvent(AnalyticsEvent.ProviderConnectionSaved, payload)
}
