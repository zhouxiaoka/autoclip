import { t } from '../../i18n'
import type { BilibiliJobView } from '../../publish/bilibiliApi'
import type { BlueskyPublishJobView, ZernioPublishJobView } from '../../publish/connectorsApi'
import type { AuthDialogTarget } from '../../publish/PlatformConnectors'
import type { PlatformResult, PublishJobView } from '../../publish/uploadPostApi'

export const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms))

export type Track = { kind: 'upload-post' | 'bilibili' | 'zernio' | 'bluesky'; jobId: string; later: boolean }

export type PublishPhase = 'idle' | 'running' | 'waiting' | 'done' | 'partial' | 'failed' | 'scheduled'

export type SettledOutcome = {
  failed: boolean
  scheduled: boolean
  accepted: boolean
  results: PlatformResult[]
  error?: string
}

export const PUBLISHABLE_CATALOG: readonly AuthDialogTarget[] = [
  'bilibili',
  'youtube',
  'tiktok',
  'instagram',
  'x',
  'linkedin',
  'threads',
  'bluesky',
]

export function isNotFound(error: unknown, detail: string): boolean {
  const response = (error as { response?: { status: number; data?: { detail?: string } } })?.response
  return response?.status === 404 && response.data?.detail === detail
}

export function translatedCoverHint(warning?: string | null, detail?: string | null): string | null {
  if (!warning) return null
  const head = t(String(warning))
  if (!detail) return head
  return `${head}：${t(String(detail))}`
}

export function coverPlatform(platforms: string[]): 'bilibili' | 'douyin' {
  if (platforms.includes('bilibili') && platforms.every((p) => p === 'bilibili')) return 'bilibili'
  if (platforms.some((p) => ['tiktok', 'instagram', 'youtube', 'facebook', 'threads', 'pinterest'].includes(p))) {
    return 'douyin'
  }
  return 'bilibili'
}

export function settleJob(
  job: PublishJobView | BilibiliJobView | ZernioPublishJobView | BlueskyPublishJobView,
  later: boolean,
): {
  pending: boolean
  failed: boolean
  scheduled: boolean
  accepted: boolean
  results: PlatformResult[]
  error?: string
} {
  const warning = 'warning' in job && job.warning ? job.warning : undefined
  if (job.status === 'failed') {
    const accepted = Boolean('accepted_post_id' in job && job.accepted_post_id)
    return { pending: false, failed: true, scheduled: false, accepted, results: [], error: job.error }
  }
  if (job.status === 'queued' || job.status === 'running') {
    return { pending: true, failed: false, scheduled: false, accepted: false, results: [] }
  }
  const direct = 'results' in job && job.results ? job.results : []
  if (job.status === 'scheduled') {
    return { pending: false, failed: false, scheduled: true, accepted: true, results: direct, error: warning }
  }
  if (job.status === 'completed') {
    return {
      pending: false,
      failed: direct.some((item) => !item.success && !item.skipped),
      scheduled: later,
      accepted: direct.some((item) => item.success || item.fallback_to_inbox),
      results: direct,
      error: warning,
    }
  }
  if (job.status === 'submitted') {
    const remote = 'remote' in job ? job.remote : undefined
    const results = remote?.results?.length ? remote.results : direct
    if (later) return { pending: false, failed: false, scheduled: true, accepted: true, results, error: warning }
    if (!remote?.final) return { pending: true, failed: false, scheduled: false, accepted: true, results }
    const remoteStatus = 'status' in remote ? remote.status : undefined
    const remoteOk = 'ok' in remote ? remote.ok : undefined
    const remoteFailed = remoteStatus === 'failed'
      || remoteStatus === 'not_found'
      || remoteOk === false
      || results.some((item) => !item.success && !item.skipped)
    const accepted = results.some((item) => item.success || item.fallback_to_inbox)
      || remoteStatus === 'not_found'
    const remoteError = remoteFailed ? (remote.message || undefined) : undefined
    return {
      pending: false,
      failed: remoteFailed,
      scheduled: false,
      accepted,
      results,
      error: remoteError || warning,
    }
  }
  return { pending: true, failed: false, scheduled: false, accepted: false, results: [] }
}

export function defaultWhen(): string {
  const date = new Date()
  date.setDate(date.getDate() + 1)
  date.setHours(9, 0, 0, 0)
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`
}
