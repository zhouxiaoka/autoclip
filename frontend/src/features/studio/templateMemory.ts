import { isBuiltinTemplate, isValidTemplateChoice, type HtmlTemplateChoice } from './editingStyle'

/** Last chosen editing style template (builtin or user-cloned). Stored only on this device. */
export const TEMPLATE_MEMORY_KEY = 'autoclip.template.v1'

type StorageLike = Pick<Storage, 'getItem' | 'setItem' | 'removeItem'>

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

export function bindTemplateStorage(next: StorageLike) {
  storage = next
}

export function normalizeTemplateId(value: unknown): HtmlTemplateChoice | null {
  if (typeof value !== 'string') return null
  const trimmed = value.trim()
  return isValidTemplateChoice(trimmed) ? trimmed : null
}

export function readRememberedTemplate(box: StorageLike = storage): HtmlTemplateChoice | null {
  try {
    return normalizeTemplateId(box.getItem(TEMPLATE_MEMORY_KEY))
  } catch {
    return null
  }
}

export function writeRememberedTemplate(id: string | undefined | null, box: StorageLike = storage): boolean {
  const normalized = normalizeTemplateId(id)
  if (!normalized) return false
  try {
    box.setItem(TEMPLATE_MEMORY_KEY, normalized)
    return true
  } catch {
    return false
  }
}

export function clearRememberedTemplate(box: StorageLike = storage): void {
  try {
    box.removeItem(TEMPLATE_MEMORY_KEY)
  } catch { /* ignore */ }
}

/**
 * Resolve a remembered template against the currently installed catalog.
 * Builtin templates always remain valid; custom cloned templates stay valid
 * while installed and gracefully fall back to undefined if uninstalled.
 */
export function resolveRememberedTemplate(
  remembered: string | null | undefined,
  installedIds?: readonly string[],
): HtmlTemplateChoice | undefined {
  const normalized = normalizeTemplateId(remembered)
  if (!normalized) return undefined
  if (isBuiltinTemplate(normalized)) return normalized
  if (installedIds && installedIds.length > 0 && !installedIds.includes(normalized)) {
    return undefined
  }
  return normalized
}
