import { t } from '../i18n'
import type { ConnectorsOverview, PlatformConnectorCard } from './connectorsApi'
import { defaultPlatforms, platformLabel, publishDestinations } from './uploadPost'
import type { UploadPostProfile } from './uploadPostApi'

export const ZERNIO_URL = 'https://zernio.com'
export const ZERNIO_KEYS_URL = 'https://zernio.com/dashboard/api-keys'
export const UPLOAD_POST_KEY_URL = 'https://app.upload-post.com/api-keys'
export const UPLOAD_POST_USERS_URL = 'https://app.upload-post.com/manage-users'
export const BLUESKY_APP_PASSWORD_URL = 'https://bsky.app/settings/app-passwords'

export type AuthDialogTarget =
  | 'bilibili'
  | 'bluesky'
  | 'youtube'
  | 'tiktok'
  | 'instagram'
  | 'x'
  | 'linkedin'
  | 'threads'
  | 'overseas'

export const FALLBACK_CARDS: PlatformConnectorCard[] = [
  { platform: 'bilibili', strategy_ids: ['bilibili'], mode: 'direct', connected: false, gateway: null, account_label: '', needs_reconnect: false, creator_upload_url: null },
  { platform: 'bluesky', strategy_ids: ['bluesky'], mode: 'direct', connected: false, gateway: null, account_label: '', needs_reconnect: false, creator_upload_url: null },
  { platform: 'youtube', strategy_ids: ['youtube_shorts', 'youtube_long'], mode: 'overseas_gateway', connected: false, gateway: null, account_label: '', needs_reconnect: false, creator_upload_url: null },
  { platform: 'tiktok', strategy_ids: ['tiktok'], mode: 'overseas_gateway', connected: false, gateway: null, account_label: '', needs_reconnect: false, creator_upload_url: null },
  { platform: 'instagram', strategy_ids: ['instagram_reels'], mode: 'overseas_gateway', connected: false, gateway: null, account_label: '', needs_reconnect: false, creator_upload_url: null },
  { platform: 'x', strategy_ids: ['x'], mode: 'overseas_gateway', connected: false, gateway: null, account_label: '', needs_reconnect: false, creator_upload_url: null },
  { platform: 'linkedin', strategy_ids: ['linkedin'], mode: 'overseas_gateway', connected: false, gateway: null, account_label: '', needs_reconnect: false, creator_upload_url: null },
  { platform: 'threads', strategy_ids: ['threads'], mode: 'overseas_gateway', connected: false, gateway: null, account_label: '', needs_reconnect: false, creator_upload_url: null },
  { platform: 'douyin', strategy_ids: ['douyin'], mode: 'local_launcher', connected: true, gateway: 'local_launcher', account_label: '', needs_reconnect: false, creator_upload_url: 'https://creator.douyin.com/creator-micro/content/upload' },
  { platform: 'xiaohongshu', strategy_ids: ['xiaohongshu'], mode: 'local_launcher', connected: true, gateway: 'local_launcher', account_label: '', needs_reconnect: false, creator_upload_url: 'https://creator.xiaohongshu.com/publish/publish' },
  { platform: 'wechat_channels', strategy_ids: ['wechat_channels'], mode: 'local_launcher', connected: true, gateway: 'local_launcher', account_label: '', needs_reconnect: false, creator_upload_url: 'https://channels.weixin.qq.com/platform/post/create' },
  { platform: 'kuaishou', strategy_ids: ['kuaishou'], mode: 'local_launcher', connected: true, gateway: 'local_launcher', account_label: '', needs_reconnect: false, creator_upload_url: 'https://cp.kuaishou.com/article/publish/video' },
]

export function connectorName(platform: string): string {
  if (platform === 'douyin') return t('抖音')
  if (platform === 'xiaohongshu') return t('小红书')
  if (platform === 'wechat_channels') return t('微信视频号')
  if (platform === 'kuaishou') return t('快手')
  if (platform === 'bilibili') return t('B站')
  return platformLabel(platform)
}

export function connectorSubtitle(card: PlatformConnectorCard): string {
  if (card.platform === 'bilibili') return t('publish.connectors.bili_sub')
  if (card.platform === 'bluesky') return t('publish.connectors.bsky_sub')
  if (card.platform === 'youtube') return t('publish.connectors.youtube_sub')
  if (card.mode === 'overseas_gateway') return t('publish.connectors.overseas_card_sub')
  return t('publish.connectors.local_card_sub')
}

export function gatewayBadge(gw: PlatformConnectorCard['gateway']): string {
  if (gw === 'zernio') return 'Zernio'
  if (gw === 'upload_post') return 'Upload-Post'
  if (gw === 'bluesky') return 'ATProto'
  if (gw === 'bilibili') return t('publish.connectors.mode_direct')
  return ''
}

export interface ResolvedOverviewChannels {
  upConfigured: boolean
  biliConfigured: boolean
  bskyConfigured: boolean
  zernioConfigured: boolean
  zernioPlatforms: string[]
  zernioReconnect: string[]
  profiles: UploadPostProfile[]
  nextUser: string
  upConnected: string[]
  combinedOverseas: string[]
  available: string[]
}

export function resolveOverviewChannels(
  data: ConnectorsOverview,
  options: { currentUser?: string; includeBluesky?: boolean } = {},
): ResolvedOverviewChannels {
  const upCh = data?.channels?.upload_post
  const biliCh = data?.channels?.bilibili
  const bskyCh = data?.channels?.bluesky
  const zCh = data?.channels?.zernio
  const profiles = upCh?.profiles || []
  const current = options.currentUser || ''
  const nextUser = (current && profiles.some((p) => p.username === current))
    ? current
    : (profiles.some((p) => p.username === upCh?.user) ? (upCh?.user || '') : (profiles[0]?.username || upCh?.user || ''))
  const upConnected = profiles.find((p) => p.username === nextUser)?.connected_platforms || []
  const zernioPlatforms = zCh?.connected_platforms || []
  const combinedOverseas = Array.from(new Set([...zernioPlatforms, ...upConnected]))
  const available = Array.from(new Set([
    ...publishDestinations(combinedOverseas, Boolean(biliCh?.configured)),
    ...(options.includeBluesky && bskyCh?.configured ? ['bluesky'] : []),
  ]))
  return {
    upConfigured: Boolean(upCh?.configured),
    biliConfigured: Boolean(biliCh?.configured),
    bskyConfigured: Boolean(bskyCh?.configured),
    zernioConfigured: Boolean(zCh?.configured),
    zernioPlatforms,
    zernioReconnect: zCh?.reconnect_platforms || [],
    profiles,
    nextUser,
    upConnected,
    combinedOverseas,
    available,
  }
}

export function nextSelectedPlatforms(
  current: string[],
  available: string[],
  combinedOverseas: string[],
  autoSelectPlatform?: string,
): string[] {
  const stillValid = current.filter((p) => available.includes(p))
  if (autoSelectPlatform && available.includes(autoSelectPlatform)) {
    return Array.from(new Set([...stillValid, autoSelectPlatform]))
  }
  if (autoSelectPlatform && combinedOverseas.length) {
    const freshlyLit = combinedOverseas.filter((p) => available.includes(p))
    if (freshlyLit.length) return Array.from(new Set([...stillValid, ...freshlyLit]))
  }
  return stillValid.length ? stillValid : defaultPlatforms(available)
}
