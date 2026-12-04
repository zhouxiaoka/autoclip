import type { PlatformStrategySummary } from './types'

export interface PlatformRegistryEntry extends PlatformStrategySummary {
  audience_language: 'zh' | 'en'
  region: 'domestic' | 'overseas' | 'other'
  creator_upload_url: string | null
}

/**
 * Single frontend source of truth for all platform strategies, mirroring
 * backend/services/platform_strategy.py. Keep this module pure (no i18n/React
 * imports) so analytics, memory, and unit tests can import it directly.
 */
export const PLATFORM_REGISTRY: readonly PlatformRegistryEntry[] = [
  {
    id: 'douyin',
    label: '抖音',
    aspect: 'portrait',
    duration_policy: 'short',
    min_recommended_duration_sec: 15,
    max_duration_sec: null,
    transport: 'download_only',
    transport_platform: null,
    audience_language: 'zh',
    region: 'domestic',
    creator_upload_url: 'https://creator.douyin.com/creator-micro/content/upload',
  },
  {
    id: 'xiaohongshu',
    label: '小红书',
    aspect: 'portrait',
    duration_policy: 'short',
    min_recommended_duration_sec: 20,
    max_duration_sec: null,
    transport: 'download_only',
    transport_platform: null,
    audience_language: 'zh',
    region: 'domestic',
    creator_upload_url: 'https://creator.xiaohongshu.com/publish/publish',
  },
  {
    id: 'wechat_channels',
    label: '微信视频号',
    aspect: 'portrait',
    duration_policy: 'short',
    min_recommended_duration_sec: 15,
    max_duration_sec: null,
    transport: 'download_only',
    transport_platform: null,
    audience_language: 'zh',
    region: 'domestic',
    creator_upload_url: 'https://channels.weixin.qq.com/platform/post/create',
  },
  {
    id: 'kuaishou',
    label: '快手',
    aspect: 'portrait',
    duration_policy: 'short',
    min_recommended_duration_sec: 15,
    max_duration_sec: null,
    transport: 'download_only',
    transport_platform: null,
    audience_language: 'zh',
    region: 'domestic',
    creator_upload_url: 'https://cp.kuaishou.com/article/publish/video',
  },
  {
    id: 'bilibili',
    label: 'B站',
    aspect: 'landscape',
    duration_policy: 'adaptive',
    min_recommended_duration_sec: 180,
    max_duration_sec: null,
    transport: 'bilibili_direct',
    transport_platform: 'bilibili',
    audience_language: 'zh',
    region: 'domestic',
    creator_upload_url: null,
  },
  {
    id: 'tiktok',
    label: 'TikTok',
    aspect: 'portrait',
    duration_policy: 'short',
    min_recommended_duration_sec: 15,
    max_duration_sec: null,
    transport: 'upload_post',
    transport_platform: 'tiktok',
    audience_language: 'en',
    region: 'overseas',
    creator_upload_url: null,
  },
  {
    id: 'instagram_reels',
    label: 'Instagram Reels',
    aspect: 'portrait',
    duration_policy: 'short',
    min_recommended_duration_sec: 15,
    max_duration_sec: null,
    transport: 'upload_post',
    transport_platform: 'instagram',
    audience_language: 'en',
    region: 'overseas',
    creator_upload_url: null,
  },
  {
    id: 'youtube_shorts',
    label: 'YouTube Shorts',
    aspect: 'portrait',
    duration_policy: 'short',
    min_recommended_duration_sec: 15,
    max_duration_sec: 180,
    transport: 'upload_post',
    transport_platform: 'youtube',
    audience_language: 'en',
    region: 'overseas',
    creator_upload_url: null,
  },
  {
    id: 'youtube_long',
    label: 'YouTube 视频',
    aspect: 'landscape',
    duration_policy: 'long',
    min_recommended_duration_sec: 180,
    max_duration_sec: null,
    transport: 'upload_post',
    transport_platform: 'youtube',
    audience_language: 'en',
    region: 'overseas',
    creator_upload_url: null,
  },
  {
    id: 'x',
    label: 'X',
    aspect: 'landscape',
    duration_policy: 'short',
    min_recommended_duration_sec: 15,
    max_duration_sec: 140,
    transport: 'upload_post',
    transport_platform: 'x',
    audience_language: 'en',
    region: 'overseas',
    creator_upload_url: null,
  },
  {
    id: 'linkedin',
    label: 'LinkedIn',
    aspect: 'landscape',
    duration_policy: 'adaptive',
    min_recommended_duration_sec: 30,
    max_duration_sec: null,
    transport: 'upload_post',
    transport_platform: 'linkedin',
    audience_language: 'en',
    region: 'overseas',
    creator_upload_url: null,
  },
  {
    id: 'threads',
    label: 'Threads',
    aspect: 'portrait',
    duration_policy: 'short',
    min_recommended_duration_sec: 15,
    max_duration_sec: 300,
    transport: 'upload_post',
    transport_platform: 'threads',
    audience_language: 'en',
    region: 'overseas',
    creator_upload_url: null,
  },
  {
    id: 'bluesky',
    label: 'Bluesky',
    aspect: 'portrait',
    duration_policy: 'short',
    min_recommended_duration_sec: 15,
    max_duration_sec: 180,
    transport: 'upload_post',
    transport_platform: 'bluesky',
    audience_language: 'en',
    region: 'overseas',
    creator_upload_url: null,
  },
  {
    id: 'original',
    label: '原画',
    aspect: 'original',
    duration_policy: 'adaptive',
    min_recommended_duration_sec: null,
    max_duration_sec: null,
    transport: 'download_only',
    transport_platform: null,
    audience_language: 'zh',
    region: 'other',
    creator_upload_url: null,
  },
] as const

export const PLATFORM_BY_ID: Readonly<Record<string, PlatformRegistryEntry>> = Object.fromEntries(
  PLATFORM_REGISTRY.map(entry => [entry.id, entry]),
)

export const ALL_STRATEGY_IDS: readonly string[] = PLATFORM_REGISTRY.map(entry => entry.id)

export const SELECTABLE_PLATFORM_IDS: readonly string[] = PLATFORM_REGISTRY
  .filter(entry => entry.id !== 'original')
  .map(entry => entry.id)

export const PORTRAIT_STRATEGY_IDS: ReadonlySet<string> = new Set(
  PLATFORM_REGISTRY.filter(entry => entry.aspect === 'portrait').map(entry => entry.id),
)

export const LANDSCAPE_STRATEGY_IDS: ReadonlySet<string> = new Set(
  PLATFORM_REGISTRY.filter(entry => entry.aspect === 'landscape').map(entry => entry.id),
)

export const ENGLISH_STRATEGY_IDS: ReadonlySet<string> = new Set(
  PLATFORM_REGISTRY.filter(entry => entry.audience_language === 'en').map(entry => entry.id),
)

export const PLATFORM_STRATEGIES_FALLBACK: PlatformStrategySummary[] = PLATFORM_REGISTRY.map(
  ({
    id, label, aspect, duration_policy, min_recommended_duration_sec, max_duration_sec,
    transport, transport_platform, creator_upload_url,
  }) => ({
    id, label, aspect, duration_policy, min_recommended_duration_sec, max_duration_sec,
    transport, transport_platform, creator_upload_url,
  }),
)

export function creatorUploadUrl(strategyId: string): string | null {
  return PLATFORM_BY_ID[strategyId]?.creator_upload_url ?? null
}

/** First-screen 2x3 high-frequency platform sets by UI language. */
export const PRIMARY_ZH_PLATFORM_IDS: readonly string[] = [
  'douyin',
  'xiaohongshu',
  'wechat_channels',
  'kuaishou',
  'bilibili',
  'youtube_shorts',
]

export const PRIMARY_EN_PLATFORM_IDS: readonly string[] = [
  'tiktok',
  'youtube_shorts',
  'instagram_reels',
  'youtube_long',
  'x',
  'linkedin',
]

export function isZhLocale(language?: string | null): boolean {
  const raw = String(language || '').toLowerCase()
  return !raw || raw.startsWith('zh')
}

export function splitPlatformsForPicker<T extends { id: string }>(
  strategies: readonly T[],
  zh: boolean,
  includeOriginal = false,
): { primary: T[]; more: T[] } {
  const visible = strategies.filter(item => includeOriginal || item.id !== 'original')
  const byId = new Map(visible.map(item => [item.id, item]))
  const primaryIds = zh ? PRIMARY_ZH_PLATFORM_IDS : PRIMARY_EN_PLATFORM_IDS
  const primary: T[] = []
  const used = new Set<string>()
  for (const id of primaryIds) {
    const found = byId.get(id)
    if (found) {
      primary.push(found)
      used.add(id)
    }
  }
  const more = visible.filter(item => !used.has(item.id))
  return { primary, more }
}
