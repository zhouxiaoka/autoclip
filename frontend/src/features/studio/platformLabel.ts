import { t } from '../../i18n'

/** Localized display name for a platform strategy id; the single source for Studio UI labels. */
export function platformLabel(id: string): string {
  switch (id) {
    case 'douyin': return t('抖音')
    case 'xiaohongshu': return t('小红书')
    case 'wechat_channels': return t('微信视频号')
    case 'kuaishou': return t('快手')
    case 'bilibili':
    case 'bilibili_landscape': return t('B站')
    case 'tiktok': return 'TikTok'
    case 'instagram':
    case 'instagram_reels': return 'Instagram Reels'
    case 'youtube':
    case 'youtube_shorts': return 'YouTube Shorts'
    case 'youtube_long': return t('YouTube 视频')
    case 'x':
    case 'twitter': return 'X'
    case 'linkedin': return 'LinkedIn'
    case 'threads': return 'Threads'
    case 'bluesky': return 'Bluesky'
    case 'original': return t('原画')
    default: return t('所选平台')
  }
}
