/**
 * 前端崩溃上报。未配置 VITE_PUBLIC_SENTRY_DSN 或用户关闭时全程 no-op。
 * 不含视频内容、字幕、API key；sendDefaultPii: false。
 */
import * as Sentry from '@sentry/react'

const DSN = import.meta.env.VITE_PUBLIC_SENTRY_DSN
const OPT_OUT_KEY = 'autoclip.crashReports.optOut'
const DAILY_KEY = 'autoclip.sentry.daily'
// Provider answers (401/429/503 and the same closed set the backend drops) stay in PostHog.
const EXPECTED_HTTP = new Set([401, 402, 403, 404, 408, 409, 429, 502, 503, 504])
const EXPECTED_UPSTREAM = new Set([
  'invalid_key', 'insufficient_quota', 'permission_denied', 'model_not_found',
  'bad_endpoint', 'rate_limited', 'upstream_unavailable', 'output_truncated',
])
// Per device, per UTC day: 4 at full fidelity, then 1 in 10, hard stop at 8.
// Plus at most 2 events per exception fingerprint per hour so UI loops cannot drain quota.
const DAILY_FULL = 4
const DAILY_CAP = 8
const DAILY_SAMPLE_EVERY = 10
const EVENTS_PER_FINGERPRINT_PER_HOUR = 2
const FINGERPRINT_WINDOW_MS = 3600 * 1000
const MAX_FINGERPRINT_KEYS = 128

const fingerprintTimestamps = new Map<string, number[]>()

let initialized = false
let preferenceOverride: boolean | undefined
let memoryDay = ''
let memorySent = 0
const ANONYMOUS_ID = /^(?:[A-Fa-f0-9]{32}|[A-Fa-f0-9]{8}(?:-[A-Fa-f0-9]{4}){3}-[A-Fa-f0-9]{12})$/
let pendingUserId: string | null = null

function applyAnonymousUser(): void {
  if (!initialized) return
  try {
    if (pendingUserId && isCrashReportsEnabled()) Sentry.setUser({ id: pendingUserId })
    else Sentry.setUser(null)
  } catch { /* identity cannot break crash reporting */ }
}

/** Align Sentry user.id with the PostHog anonymous distinct_id. Id only. */
export function setAnonymousUser(id?: string | null): void {
  pendingUserId = typeof id === 'string' && ANONYMOUS_ID.test(id) ? id : null
  applyAnonymousUser()
}

export function isCrashReportsEnabled(): boolean {
  if (preferenceOverride !== undefined) return preferenceOverride
  try {
    return localStorage.getItem(OPT_OUT_KEY) !== 'true'
  } catch {
    return true
  }
}

/** only the packaged desktop production build reports (not `vite dev`, not a browser tab).*/
function isPackagedDesktop(): boolean {
  return Boolean(import.meta.env.PROD) && Boolean(import.meta.env.VITE_APP_VERSION) &&
    typeof window !== 'undefined' && ('__TAURI_INTERNALS__' in window || '__TAURI__' in window)
}

function providerExpected(tags: { http_status?: unknown, upstream_error_type?: unknown } | undefined): boolean {
  if (!tags) return false
  const status = typeof tags.http_status === 'boolean' ? NaN : Number(tags.http_status)
  if (EXPECTED_HTTP.has(status)) return true
  return EXPECTED_UPSTREAM.has(String(tags.upstream_error_type || ''))
}

function sampledIn(eventId: string | undefined): boolean {
  const hex = String(eventId || '').replace(/-/g, '')
  if (!/^[0-9a-fA-F]+$/.test(hex)) return false
  try {
    return Number(BigInt(`0x${hex}`) % BigInt(DAILY_SAMPLE_EVERY)) === 0
  } catch {
    return false
  }
}

function fingerprintKey(event: Sentry.ErrorEvent): string {
  const parts: string[] = []
  for (const val of event.exception?.values || []) {
    parts.push(String(val.type || 'Error'))
    const frames = val.stacktrace?.frames || []
    const top = frames[frames.length - 1]
    if (top) {
      parts.push(`${String(top.filename || '').split(/[?#]/)[0]}:${String(top.function || '')}`)
    }
  }
  return parts.join('|') || String(event.type || 'event')
}

function fingerprintAllows(event: Sentry.ErrorEvent): boolean {
  const key = fingerprintKey(event)
  const now = Date.now()
  const recent = (fingerprintTimestamps.get(key) || []).filter(ts => now - ts < FINGERPRINT_WINDOW_MS)
  if (recent.length >= EVENTS_PER_FINGERPRINT_PER_HOUR) {
    fingerprintTimestamps.set(key, recent)
    return false
  }
  recent.push(now)
  fingerprintTimestamps.delete(key)
  fingerprintTimestamps.set(key, recent)
  if (fingerprintTimestamps.size > MAX_FINGERPRINT_KEYS) {
    const oldest = fingerprintTimestamps.keys().next().value
    if (oldest !== undefined) fingerprintTimestamps.delete(oldest)
  }
  return true
}

function readDailySent(day: string): number {
  let stored = 0
  let readable = false
  try {
    const parsed = JSON.parse(localStorage.getItem(DAILY_KEY) || 'null')
    readable = true
    if (parsed && parsed.day === day && Number.isFinite(parsed.sent) && parsed.sent >= 0) {
      stored = Math.floor(parsed.sent)
    }
  } catch { /* blocked storage keeps the in-memory count */ }
  return memoryDay === day ? Math.max(stored, memorySent) : (readable ? stored : 0)
}

function dailyWouldAllow(eventId: string | undefined): boolean {
  const day = new Date().toISOString().slice(0, 10)
  const sent = readDailySent(day)
  if (sent >= DAILY_CAP) return false
  if (sent >= DAILY_FULL && !sampledIn(eventId)) return false
  return true
}

function recordDailySent(): void {
  const day = new Date().toISOString().slice(0, 10)
  const sent = readDailySent(day)
  memoryDay = day
  memorySent = sent + 1
  try { localStorage.setItem(DAILY_KEY, JSON.stringify({ day, sent: memorySent })) } catch { /* memory only */ }
}

export function initSentry(): void {
  if (initialized) return
  if (!DSN) {
    if (import.meta.env.DEV) {
      console.info('[sentry] 未配置 VITE_PUBLIC_SENTRY_DSN，崩溃上报已禁用')
    }
    return
  }
  if (!isPackagedDesktop()) return
  if (!isCrashReportsEnabled()) {
    if (import.meta.env.DEV) {
      console.info('[sentry] 用户已关闭崩溃报告')
    }
    return
  }

  const release = import.meta.env.VITE_APP_VERSION
    ? `autoclip-frontend@${import.meta.env.VITE_APP_VERSION}`
    : undefined

  Sentry.init({
    dsn: DSN,
    release,
    environment: import.meta.env.PROD ? 'production' : 'development',
    sendDefaultPii: false,
    tracesSampleRate: 0,
    integrations: defaults => defaults.filter(integration => integration.name !== "BrowserSession"),
    maxBreadcrumbs: 0,
    beforeSend(event) {
      if (!isCrashReportsEnabled()) return null
      if (providerExpected(event.tags)) return null
      if (!dailyWouldAllow(event.event_id)) return null
      if (!fingerprintAllows(event)) return null
      recordDailySent()
      // An allowlist avoids leaking request bodies, console text or exception
      // messages containing subtitles/paths. Preserve debug IDs for source maps.
      const userId = event.user && typeof event.user.id === 'string' ? event.user.id : undefined
      return {
        type: event.type, event_id: event.event_id, timestamp: event.timestamp, platform: event.platform,
        level: event.level, release: event.release, environment: event.environment,
        sdk: event.sdk, debug_meta: event.debug_meta,
        ...(userId && ANONYMOUS_ID.test(userId) ? { user: { id: userId } } : {}),
        tags: {
          ...(event.tags?.area === 'studio' && (event.tags?.phase === 'native_download' || event.tags?.phase === 'template_picker')
            ? {
                area: 'studio',
                phase: event.tags.phase,
                ...(typeof event.tags?.error_code === 'string' && ALLOWED_STUDIO_ERROR_CODES.has(event.tags.error_code)
                  ? { error_code: event.tags.error_code }
                  : {}),
              }
            : {}),
          app_locale: typeof document !== "undefined" ? document.documentElement.lang : "unknown",
        },
        exception: { values: event.exception?.values?.map(value => ({
          type: value.type, value: '[message omitted for privacy]',
          stacktrace: { frames: value.stacktrace?.frames?.map(frame => ({
            filename: frame.filename?.split(/[?#]/)[0], function: frame.function,
            lineno: frame.lineno, colno: frame.colno, in_app: frame.in_app,
          })) },
        })) },
      }
    },
  })
  initialized = true
  applyAnonymousUser()
}

export function setCrashReportsEnabled(enabled: boolean): void {
  preferenceOverride = enabled
  try {
    localStorage.setItem(OPT_OUT_KEY, enabled ? 'false' : 'true')
  } catch {
    /* ignore */
  }
  // beforeSend gates immediately; avoid close()/re-init races on rapid toggles.
  applyAnonymousUser()
  if (!enabled) return
  if (!initialized) initSentry()
}

export function captureException(error: unknown): void {
  if (!initialized || !isCrashReportsEnabled()) return
  Sentry.captureException(error)
}

export const NATIVE_DOWNLOAD_ERROR_CODES = [
  'desktop_required',
  'backend_not_ready',
  'backend_not_running',
  'export_dir_unavailable',
  'http_404',
  'http_5xx',
  'http_error',
  'empty_media',
  'permission_denied',
  'disk_full',
  'io_error',
  'network_error',
  'unknown',
] as const

export type NativeDownloadErrorCode = (typeof NATIVE_DOWNLOAD_ERROR_CODES)[number]

const ALLOWED_STUDIO_ERROR_CODES = new Set<string>(NATIVE_DOWNLOAD_ERROR_CODES)

/** Map raw native_download rejections into a fixed non-PII error_code allowlist. */
export function classifyNativeDownloadError(error: unknown): NativeDownloadErrorCode {
  const raw = typeof error === 'string'
    ? error
    : error instanceof Error
      ? error.message
      : typeof error === 'object' && error !== null && typeof (error as { message?: unknown }).message === 'string'
        ? (error as { message: string }).message
        : ''
  const text = raw.toLowerCase()
  if (!text) return 'unknown'
  if (text.includes('desktop runtime required')) return 'desktop_required'
  if (text.includes('backend not ready')) return 'backend_not_ready'
  if (text.includes('后端服务未运行') || text.includes('backend not running')) return 'backend_not_running'
  if (text.includes('export_directory_unavailable') || text.includes('export directory')) return 'export_dir_unavailable'
  if (text.includes('download failed: 404')) return 'http_404'
  if (/download failed:\s*5\d\d/.test(text)) return 'http_5xx'
  if (text.includes('download failed:')) return 'http_error'
  if (text.includes('empty media') || text.includes('empty response')) return 'empty_media'
  if (text.includes('permission denied') || text.includes('access is denied') || text.includes('eacces') || text.includes('eperm')) return 'permission_denied'
  if (text.includes('no space left') || text.includes('disk full') || text.includes('enospc') || text.includes('not enough space')) return 'disk_full'
  if (text.includes('error sending request') || text.includes('connection refused') || text.includes('connection reset') || text.includes('timed out') || text.includes('dns')) return 'network_error'
  if (text.includes('os error') || text.includes('io error') || text.includes('read-only') || text.includes('is a directory') || text.includes('no such file')) return 'io_error'
  return 'unknown'
}

/** Native disk failures have no backend exception; report them once here. */
export function captureStudioException(
  error: unknown,
  phase: 'native_download' | 'template_picker',
  errorCode?: string,
): void {
  if (!initialized || !isCrashReportsEnabled()) return
  try {
    const resolvedCode = errorCode ?? (phase === 'native_download' ? classifyNativeDownloadError(error) : undefined)
    // Tauri invoke() rejects with plain strings, which yield stacktrace: null in Sentry.
    const normalized = error instanceof Error ? error : new Error(`studio_${phase}_failed`)
    Sentry.withScope(scope => {
      scope.setTag('area', 'studio')
      scope.setTag('phase', phase)
      if (resolvedCode && ALLOWED_STUDIO_ERROR_CODES.has(resolvedCode)) {
        scope.setTag('error_code', resolvedCode)
      }
      Sentry.captureException(normalized)
    })
  } catch { /* monitoring must not break the download recovery UI */ }
}
