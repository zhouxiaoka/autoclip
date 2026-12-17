/**
 * Post-upgrade lightweight "What's New" state machine.
 *
 * Strictly non-blocking:
 * - Fresh installs (no stored version yet) silently record `currentVersion` and return `show: false`.
 * - Same version returns `show: false`.
 * - Version upgrade (`last_seen_version !== current_version`) returns `show: true`.
 * - Dismissing or clicking the CTA permanently records `currentVersion` so the card never returns for that version.
 */

export const LAST_SEEN_VERSION_KEY = 'autoclip.last_seen_version.v1'

export type StorageLike = Pick<Storage, 'getItem' | 'setItem' | 'removeItem'>

export type WhatsNewState = {
  show: boolean
  currentVersion: string
  previousVersion: string | null
}

function memory(): StorageLike {
  const data = new Map<string, string>()
  return {
    getItem: key => data.get(key) ?? null,
    setItem: (key, value) => { data.set(key, value) },
    removeItem: key => { data.delete(key) },
  }
}

function browserStorage(): StorageLike {
  try {
    if (typeof localStorage !== 'undefined') return localStorage
  } catch { /* private mode */ }
  return memory()
}

let storage: StorageLike = browserStorage()

export function bindWhatsNewStorage(next: StorageLike) {
  storage = next
}

export function normalizeAppVersion(raw: string | null | undefined): string {
  const cleaned = String(raw || '').trim().replace(/^v/i, '')
  if (!cleaned || cleaned.toLowerCase() === 'unknown' || cleaned === '0.0.0') return ''
  return cleaned
}

export function evaluateWhatsNew(
  rawCurrentVersion: string | null | undefined,
  box: StorageLike = storage,
): WhatsNewState {
  const currentVersion = normalizeAppVersion(rawCurrentVersion)
  if (!currentVersion) {
    return { show: false, currentVersion: '', previousVersion: null }
  }
  let lastSeen = ''
  try {
    lastSeen = normalizeAppVersion(box.getItem(LAST_SEEN_VERSION_KEY))
  } catch {
    return { show: false, currentVersion, previousVersion: null }
  }
  // Fresh install: seed silently without showing an upgrade card.
  if (!lastSeen) {
    try { box.setItem(LAST_SEEN_VERSION_KEY, currentVersion) } catch { /* optional */ }
    return { show: false, currentVersion, previousVersion: null }
  }
  if (lastSeen === currentVersion) {
    return { show: false, currentVersion, previousVersion: lastSeen }
  }
  return { show: true, currentVersion, previousVersion: lastSeen }
}

export function acknowledgeWhatsNew(
  rawCurrentVersion: string | null | undefined,
  box: StorageLike = storage,
): boolean {
  const currentVersion = normalizeAppVersion(rawCurrentVersion)
  if (!currentVersion) return false
  try {
    box.setItem(LAST_SEEN_VERSION_KEY, currentVersion)
    return true
  } catch {
    return false
  }
}
