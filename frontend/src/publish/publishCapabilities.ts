export interface PlatformCapability {
  platform: string
  channel: string
  supports_private: boolean
  supports_schedule: boolean
  min_schedule_lead_sec: number
  max_schedule_window_sec: number | null
  supported_aspects: string[]
  requires_consent: boolean
  title_max_len: number
}

export type CapabilityRegistry = Record<string, Record<string, PlatformCapability>>

const ALL_ASPECTS = ['16:9', '9:16', '1:1']
const VERTICAL_ASPECTS = ['9:16', '1:1']
const LANDSCAPE_ASPECTS = ['16:9']
const ZERNIO_MAX_WINDOW_SEC = 7 * 24 * 3600
const DEFAULT_MIN_LEAD_SEC = 300
const BILIBILI_MIN_LEAD_SEC = 7200

function buildFallbackCapabilities(): CapabilityRegistry {
  const registry: CapabilityRegistry = {
    zernio: {},
    upload_post: {},
    bilibili: {},
    bluesky: {},
    local_launcher: {},
  }

  const overseasSpecs: Array<[string, boolean, string[], number, boolean]> = [
    ['youtube', true, ALL_ASPECTS, 100, false],
    ['tiktok', true, VERTICAL_ASPECTS, 150, true],
    ['instagram', false, VERTICAL_ASPECTS, 2200, false],
    ['x', false, ALL_ASPECTS, 280, false],
    ['linkedin', false, ALL_ASPECTS, 3000, false],
    ['threads', false, VERTICAL_ASPECTS, 500, false],
    ['facebook', false, ALL_ASPECTS, 2200, false],
    ['pinterest', false, VERTICAL_ASPECTS, 100, false],
    ['bluesky', false, ALL_ASPECTS, 300, false],
  ]

  for (const [platform, supports_private, supported_aspects, title_max_len, zernioConsent] of overseasSpecs) {
    registry.zernio[platform] = {
      platform,
      channel: 'zernio',
      supports_private,
      supports_schedule: true,
      min_schedule_lead_sec: DEFAULT_MIN_LEAD_SEC,
      max_schedule_window_sec: ZERNIO_MAX_WINDOW_SEC,
      supported_aspects,
      requires_consent: zernioConsent,
      title_max_len,
    }
    registry.upload_post[platform] = {
      platform,
      channel: 'upload_post',
      supports_private,
      supports_schedule: true,
      min_schedule_lead_sec: DEFAULT_MIN_LEAD_SEC,
      max_schedule_window_sec: null,
      supported_aspects,
      requires_consent: false,
      title_max_len,
    }
  }

  registry.bilibili.bilibili = {
    platform: 'bilibili',
    channel: 'bilibili',
    supports_private: true,
    supports_schedule: true,
    min_schedule_lead_sec: BILIBILI_MIN_LEAD_SEC,
    max_schedule_window_sec: 15 * 24 * 3600,
    supported_aspects: LANDSCAPE_ASPECTS,
    requires_consent: false,
    title_max_len: 80,
  }

  registry.bluesky.bluesky = {
    platform: 'bluesky',
    channel: 'bluesky',
    supports_private: false,
    supports_schedule: false,
    min_schedule_lead_sec: 0,
    max_schedule_window_sec: null,
    supported_aspects: ALL_ASPECTS,
    requires_consent: false,
    title_max_len: 300,
  }

  const domesticSpecs: Array<[string, number]> = [
    ['douyin', 55],
    ['xiaohongshu', 20],
    ['wechat_channels', 1000],
    ['kuaishou', 500],
  ]
  for (const [platform, title_max_len] of domesticSpecs) {
    registry.local_launcher[platform] = {
      platform,
      channel: 'local_launcher',
      supports_private: false,
      supports_schedule: false,
      min_schedule_lead_sec: 0,
      max_schedule_window_sec: null,
      supported_aspects: VERTICAL_ASPECTS,
      requires_consent: false,
      title_max_len,
    }
  }

  return registry
}

export const FALLBACK_CAPABILITIES: CapabilityRegistry = buildFallbackCapabilities()

export function normalizePlatformKey(platform: string): string {
  const key = (platform || '').trim().toLowerCase()
  return key === 'twitter' ? 'x' : key
}

export function resolveChannelForPlatform(
  platform: string,
  opts: { bskyConfigured?: boolean; zernioPlatforms?: string[] } = {},
): string {
  const norm = normalizePlatformKey(platform)
  if (norm === 'bilibili') return 'bilibili'
  if (norm === 'bluesky' && opts.bskyConfigured) return 'bluesky'
  if (opts.zernioPlatforms?.includes(norm)) return 'zernio'
  return 'upload_post'
}

export function lookupCapability(
  capabilities: CapabilityRegistry | undefined,
  channel: string,
  platform: string,
): PlatformCapability | null {
  const normPlat = normalizePlatformKey(platform)
  const normChannel = (channel || '').trim().toLowerCase()
  return (
    capabilities?.[normChannel]?.[normPlat]
    ?? FALLBACK_CAPABILITIES[normChannel]?.[normPlat]
    ?? null
  )
}

export interface PublishDraftValidationInput {
  platforms: string[]
  visibility: 'private' | 'public'
  when: 'now' | 'later'
  scheduledAt?: string | null
  title?: string
  aspect?: string | null
  tiktokConsent?: boolean
  bskyConfigured?: boolean
  zernioPlatforms?: string[]
  capabilities?: CapabilityRegistry
  nowMs?: number
}

export interface PublishPreflightResult {
  ok: boolean
  privacyBlockedPlatforms: string[]
  scheduleUnsupportedPlatforms: string[]
  scheduleTooSoonPlatforms: Array<{ platform: string; minLeadSec: number }>
  scheduleTooFarPlatforms: Array<{ platform: string; maxWindowSec: number }>
  needsTiktokConsent: boolean
  missingTiktokConsent: boolean
  titleTooLongPlatforms: Array<{ platform: string; maxLen: number }>
  aspectMismatchPlatforms: Array<{ platform: string; supported: string[] }>
}

export function validatePublishDraft(input: PublishDraftValidationInput): PublishPreflightResult {
  const privacyBlockedPlatforms: string[] = []
  const scheduleUnsupportedPlatforms: string[] = []
  const scheduleTooSoonPlatforms: Array<{ platform: string; minLeadSec: number }> = []
  const scheduleTooFarPlatforms: Array<{ platform: string; maxWindowSec: number }> = []
  const titleTooLongPlatforms: Array<{ platform: string; maxLen: number }> = []
  const aspectMismatchPlatforms: Array<{ platform: string; supported: string[] }> = []

  let needsTiktokConsent = false
  const nowMs = input.nowMs ?? Date.now()
  const scheduledMs = input.when === 'later' && input.scheduledAt ? Date.parse(input.scheduledAt) : NaN
  const hasValidSchedule = Number.isFinite(scheduledMs)
  const deltaSec = hasValidSchedule ? (scheduledMs - nowMs) / 1000 : NaN
  const trimmedTitle = (input.title || '').trim()
  const normAspect = (input.aspect || '').trim()

  for (const rawPlat of input.platforms) {
    const plat = normalizePlatformKey(rawPlat)
    const channel = resolveChannelForPlatform(plat, {
      bskyConfigured: input.bskyConfigured,
      zernioPlatforms: input.zernioPlatforms,
    })
    const cap = lookupCapability(input.capabilities, channel, plat)

    if (input.visibility === 'private') {
      // Preserve direct Bluesky public-only note semantics; strictly block all overseas gateway
      // platforms whose contract declares supports_private === false (Fail-Closed).
      if (channel !== 'bluesky' && (!cap || !cap.supports_private)) {
        privacyBlockedPlatforms.push(plat)
      }
    }

    if (input.when === 'later' && cap) {
      if (!cap.supports_schedule) {
        scheduleUnsupportedPlatforms.push(plat)
      } else if (hasValidSchedule) {
        if (cap.min_schedule_lead_sec > 0 && deltaSec < cap.min_schedule_lead_sec - 30) {
          scheduleTooSoonPlatforms.push({ platform: plat, minLeadSec: cap.min_schedule_lead_sec })
        }
        if (cap.max_schedule_window_sec !== null && deltaSec > cap.max_schedule_window_sec) {
          scheduleTooFarPlatforms.push({ platform: plat, maxWindowSec: cap.max_schedule_window_sec })
        }
      }
    }

    if (cap?.requires_consent) {
      needsTiktokConsent = true
    }

    if (cap && trimmedTitle.length > cap.title_max_len) {
      titleTooLongPlatforms.push({ platform: plat, maxLen: cap.title_max_len })
    }

    if (cap && normAspect && cap.supported_aspects.length > 0 && !cap.supported_aspects.includes(normAspect)) {
      aspectMismatchPlatforms.push({ platform: plat, supported: cap.supported_aspects })
    }
  }

  const missingTiktokConsent = needsTiktokConsent && !input.tiktokConsent
  const ok =
    privacyBlockedPlatforms.length === 0
    && scheduleUnsupportedPlatforms.length === 0
    && scheduleTooSoonPlatforms.length === 0
    && scheduleTooFarPlatforms.length === 0
    && !missingTiktokConsent

  return {
    ok,
    privacyBlockedPlatforms,
    scheduleUnsupportedPlatforms,
    scheduleTooSoonPlatforms,
    scheduleTooFarPlatforms,
    needsTiktokConsent,
    missingTiktokConsent,
    titleTooLongPlatforms,
    aspectMismatchPlatforms,
  }
}
