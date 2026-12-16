/**
 * Session-scoped API token helper for self-hosted / Docker Web UI deployments
 * protected by AUTOCLIP_API_TOKEN (GitHub #1240).
 *
 * - Never reads or writes tokens in URL query strings (prevents log/Referer leaks).
 * - Desktop Tauri runtime runs on loopback without prompting.
 */

const STORAGE_KEY = 'autoclip_api_token'
let memoryToken = ''

function isTauri(): boolean {
  return typeof window !== 'undefined' && Boolean((window as any).__TAURI__ || (window as any).__TAURI_INTERNALS__)
}

function readHashToken(): string {
  if (typeof window === 'undefined' || !window.location?.hash) return ''
  const hash = window.location.hash
  const match = /(?:^#|[&#])autoclip_api_token=([^&#]+)/.exec(hash)
  if (!match) return ''
  try {
    const decoded = decodeURIComponent(match[1]).trim()
    if (decoded) {
      setApiToken(decoded)
      const cleaned = hash.replace(/(?:^#|[&#])autoclip_api_token=[^&#]+/, '').replace(/^&/, '#')
      if (typeof window.history?.replaceState === 'function') {
        window.history.replaceState(null, '', window.location.pathname + window.location.search + (cleaned === '#' ? '' : cleaned))
      }
      return decoded
    }
  } catch {
    // Ignore malformed URI components
  }
  return ''
}

export function getApiToken(): string {
  const fromHash = readHashToken()
  if (fromHash) return fromHash
  if (memoryToken) return memoryToken
  try {
    if (typeof sessionStorage === 'undefined') return ''
    const stored = (sessionStorage.getItem(STORAGE_KEY) || '').trim()
    if (stored) memoryToken = stored
    return stored
  } catch {
    return memoryToken
  }
}

export function setApiToken(token: string): void {
  const cleaned = (token || '').trim()
  memoryToken = cleaned
  try {
    if (typeof sessionStorage === 'undefined') return
    if (cleaned) {
      sessionStorage.setItem(STORAGE_KEY, cleaned)
    } else {
      sessionStorage.removeItem(STORAGE_KEY)
    }
  } catch {
    // Ignore restricted storage contexts; memoryToken remains active for this session
  }
}

export function clearApiToken(): void {
  setApiToken('')
}

export function apiTokenHeaders(): Record<string, string> {
  const token = getApiToken()
  return token ? { 'X-AutoClip-Token': token } : {}
}

let lastPromptAt = 0

export function promptForApiToken(): string | null {
  if (isTauri()) return null
  if (typeof window === 'undefined' || typeof window.prompt !== 'function') return null
  const now = Date.now()
  // Deduplicate burst 401s from parallel initial requests
  if (now - lastPromptAt < 1500) {
    const existing = getApiToken()
    return existing || null
  }
  lastPromptAt = now
  const entered = window.prompt('Enter AUTOCLIP_API_TOKEN to unlock Settings:')
  if (entered == null) return null
  const trimmed = entered.trim()
  if (!trimmed) return null
  setApiToken(trimmed)
  return trimmed
}

export function isApiTokenAuthError(error: any): boolean {
  if (error?.response?.status !== 401) return false
  const wwwAuth = String(error?.response?.headers?.['www-authenticate'] || '').toLowerCase()
  const detail = String(error?.response?.data?.detail || '')
  return wwwAuth.includes('bearer') || detail.includes('AUTOCLIP_API_TOKEN')
}
