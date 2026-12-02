/** 自动检查的节流、提醒限频，以及下载进度、更新说明摘要。不依赖 Tauri。 */

export const UPDATE_CHECK_INTERVAL_MS = 24 * 60 * 60 * 1000
export const LAST_CHECK_KEY = 'autoclip.updater.lastCheckAt'
export const LAST_RESULT_KEY = 'autoclip.updater.lastResult'
export const SNOOZE_KEY = 'autoclip.updater.snoozeVersion'
export const REMINDERS_ENABLED_KEY = 'autoclip.updater.remindersEnabled'
export const LAST_REMINDED_VERSION_KEY = 'autoclip.updater.lastRemindedVersion'
export const LAST_REMINDED_AT_KEY = 'autoclip.updater.lastRemindedAt'

export type CheckResult = 'current' | 'available'

type Reader = { getItem(key: string): string | null }
type Writer = { setItem(key: string, value: string): void }

export function areRemindersEnabled(storage: Reader): boolean {
  return storage.getItem(REMINDERS_ENABLED_KEY) !== 'false'
}

export function writeRemindersEnabled(storage: Writer, enabled: boolean): void {
  storage.setItem(REMINDERS_ENABLED_KEY, enabled ? 'true' : 'false')
}

/** 同一个新版本 24 小时内最多提醒一次；不同版本可以当天再提醒。关闭开关后不再提醒。 */
export function shouldRemind(
  storage: Reader,
  version: string,
  now: number,
  interval = UPDATE_CHECK_INTERVAL_MS,
): boolean {
  if (!version || !areRemindersEnabled(storage)) return false
  const lastVersion = storage.getItem(LAST_REMINDED_VERSION_KEY) || ''
  if (lastVersion !== version) return true
  const last = Number(storage.getItem(LAST_REMINDED_AT_KEY) || 0)
  if (!Number.isFinite(last) || last <= 0) return true
  return now - last >= interval
}

export function rememberReminder(storage: Writer, version: string, now: number): void {
  storage.setItem(LAST_REMINDED_VERSION_KEY, version)
  storage.setItem(LAST_REMINDED_AT_KEY, String(now))
}

/** 有项目正在制作/渲染时延后弹出更新提醒与重启安装，避免中途重启后端造成中断。 */
export function shouldDeferUpdatePrompt(activeRuns: number): boolean {
  return activeRuns > 0
}

export function shouldCheckAutomatically(storage: Reader, now: number, interval = UPDATE_CHECK_INTERVAL_MS): boolean {
  if (!areRemindersEnabled(storage)) return false
  if (storage.getItem(LAST_RESULT_KEY) === 'available') return true
  const last = Number(storage.getItem(LAST_CHECK_KEY) || 0)
  if (!Number.isFinite(last) || last <= 0) return true
  return now - last >= interval
}

export function rememberSuccessfulCheck(storage: Writer, now: number, result: CheckResult): void {
  storage.setItem(LAST_CHECK_KEY, String(now))
  storage.setItem(LAST_RESULT_KEY, result)
}

export type ProgressSnap = { received: number; total: number; percent: number | null }

export function applyDownloadEvent(
  snap: ProgressSnap,
  event: { event: string; data?: { contentLength?: number; chunkLength?: number } },
): ProgressSnap {
  if (event.event === 'Started') {
    const total = event.data?.contentLength ?? 0
    return { received: 0, total, percent: total > 0 ? 0 : null }
  }
  if (event.event === 'Progress') {
    const received = snap.received + (event.data?.chunkLength ?? 0)
    const percent = snap.total > 0 ? Math.min(100, Math.round((received / snap.total) * 100)) : null
    return { received, total: snap.total, percent }
  }
  if (event.event === 'Finished') return { ...snap, percent: 100 }
  return snap
}

/** 更新说明只留一两句可读的正文，给右下角提示用。 */
export function previewNotes(body: string | null | undefined, max = 180): string {
  if (!body) return ''
  const text = body
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter((line) => line && !line.startsWith('#') && !line.startsWith('|') && line !== '---')
    .map((line) => line.replace(/^[-*]\s+/, '').replace(/`/g, ''))
    .join(' ')
    .replace(/\s+/g, ' ')
    .trim()
  if (text.length <= max) return text
  return `${text.slice(0, max).trimEnd()}…`
}

const GENERIC_RELEASE_NOTE = /^AutoClip(?:\s+Desktop)?\s+v?\d+\.\d+(?:\.\d+)?(?:[-+.\w]*)?$/i
const TRAILING_ISSUE_REF = /\s*[（(]\s*#\d+(?:\s*[/,，、–—-]\s*#?\d+)*\s*[）)]\.?$/g

function selectLocalizedSection(body: string, locale?: string): string {
  const sections: Array<{ lang: 'zh' | 'en'; lines: string[] }> = []
  let current: { lang: 'zh' | 'en'; lines: string[] } | null = null
  for (const rawLine of body.split(/\r?\n/)) {
    const trimmed = rawLine.trim()
    const heading = trimmed.match(/^#{2,4}\s+(.+)$/)
    if (heading) {
      const title = heading[1].trim().toLowerCase()
      if (title === '中文' || title === '简体中文' || title === 'chinese' || title === 'zh' || title === 'zh-cn') {
        current = { lang: 'zh', lines: [] }
        sections.push(current)
        continue
      }
      if (title === 'english' || title === 'en') {
        current = { lang: 'en', lines: [] }
        sections.push(current)
        continue
      }
      // Another subheading ends any active language block unless it's nested inside prose.
      if (current) {
        current = null
      }
      continue
    }
    if (current) current.lines.push(rawLine)
  }
  if (!sections.length) return body
  const wantZh = (locale || '').toLowerCase().startsWith('zh')
  const preferred = sections.find((item) => item.lang === (wantZh ? 'zh' : 'en'))
    || sections.find((item) => item.lang === 'en')
    || sections[0]
  return preferred.lines.join('\n')
}

function cleanUpdateLine(raw: string): string {
  return raw
    .replace(/^[-*•]\s+/, '')
    .replace(/^\d+[.)、]\s+/, '')
    .replace(/\*\*([^*]+)\*\*/g, '$1')
    .replace(/`/g, '')
    .replace(TRAILING_ISSUE_REF, '')
    .replace(/\s+/g, ' ')
    .trim()
}

/**
 * Parse updater release notes into clean, untruncated bullet items.
 * Picks the matching Chinese/English block when bilingual sections are present.
 */
export function parseUpdateNotes(body: string | null | undefined, locale?: string): string[] {
  if (!body) return []
  const trimmed = body.trim()
  if (!trimmed || GENERIC_RELEASE_NOTE.test(trimmed)) return []
  const scoped = selectLocalizedSection(trimmed, locale)
  const items: string[] = []
  for (const rawLine of scoped.split(/\r?\n/)) {
    const line = rawLine.trim()
    if (!line || line.startsWith('#') || line.startsWith('|') || line === '---') continue
    const cleaned = cleanUpdateLine(line)
    if (!cleaned || GENERIC_RELEASE_NOTE.test(cleaned)) continue
    items.push(cleaned)
  }
  return items
}

export function displayError(err: unknown): string {
  const text = err instanceof Error ? err.message : String(err)
  return text.split('{{').join('{').slice(0, 240)
}
