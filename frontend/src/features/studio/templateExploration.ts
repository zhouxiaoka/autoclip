/**
 * Deterministic 12.5% cold-start exploration slots for the Styles Library.
 *
 * Guarantees:
 * - Zero intervention when searching, filtering to installed-only, or short lists (< 12).
 * - Anchors at indices 0, 1, 2 are never displaced.
 * - Up to 6 long-tail templates (index >= 24) are interleaved at fixed slots
 *   [3, 11, 19, 27, 35, 43] (1 in 8 = 12.5% across top 48 cards) using a
 *   deterministic per-device + per-day seed so order never jitters within a day
 *   while rotating fairly across days and devices.
 */

export const EXPLORATION_SEED_STORAGE_KEY = 'autoclip_explore_seed'
export const EXPLORATION_SLOTS = [3, 11, 19, 27, 35, 43] as const
export const EXPLORATION_MIN_LIST_LENGTH = 12
export const EXPLORATION_TAIL_START = 24

export interface ExplorationTemplateLike {
  id: string
  collection?: string | null
  ordinary_footage_verified?: boolean | null
}

export interface ExplorationOptions {
  searchQuery?: string
  statusFilter?: 'all' | 'installed' | 'remote'
  category?: string
  seed?: string
  dateKey?: string
  slots?: readonly number[]
  tailStart?: number
}

export interface ExplorationResult<T extends ExplorationTemplateLike> {
  items: T[]
  explorationIds: Set<string>
}

let fallbackSessionSeed = ''

export function todayDateKey(now: Date = new Date()): string {
  const y = now.getFullYear()
  const m = String(now.getMonth() + 1).padStart(2, '0')
  const d = String(now.getDate()).padStart(2, '0')
  return `${y}-${m}-${d}`
}

export function getOrCreateExplorationSeed(
  storage?: Pick<Storage, 'getItem' | 'setItem'> | null,
): string {
  const box = storage !== undefined
    ? storage
    : (typeof localStorage !== 'undefined' ? localStorage : null)
  if (box) {
    try {
      const existing = box.getItem(EXPLORATION_SEED_STORAGE_KEY)
      if (existing && existing.trim().length >= 6) return existing.trim()
      const created = `${Math.random().toString(36).slice(2, 10)}${Date.now().toString(36).slice(-4)}`
      box.setItem(EXPLORATION_SEED_STORAGE_KEY, created)
      return created
    } catch {
      /* private mode / restricted storage */
    }
  }
  if (!fallbackSessionSeed) {
    fallbackSessionSeed = `mem${Math.random().toString(36).slice(2, 10)}`
  }
  return fallbackSessionSeed
}

function hashFnv1a(input: string): number {
  let h = 0x811c9dc5
  for (let i = 0; i < input.length; i += 1) {
    h ^= input.charCodeAt(i)
    h = Math.imul(h, 0x01000193)
  }
  return h >>> 0
}

function mulberry32(seed: number): () => number {
  let state = seed >>> 0
  return () => {
    state = (state + 0x6d2b79f5) >>> 0
    let t = Math.imul(state ^ (state >>> 15), 1 | state)
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
}

function deterministicShuffle<T>(list: readonly T[], rng: () => number): T[] {
  const copy = list.slice()
  for (let i = copy.length - 1; i > 0; i -= 1) {
    const j = Math.floor(rng() * (i + 1))
    const tmp = copy[i]
    copy[i] = copy[j]
    copy[j] = tmp
  }
  return copy
}

export function applyColdStartExplorationSlots<T extends ExplorationTemplateLike>(
  items: readonly T[],
  opts: ExplorationOptions = {},
): ExplorationResult<T> {
  const query = (opts.searchQuery ?? '').trim()
  const tailStart = opts.tailStart ?? EXPLORATION_TAIL_START
  if (
    query.length > 0
    || opts.statusFilter === 'installed'
    || items.length < EXPLORATION_MIN_LIST_LENGTH
    || items.length <= tailStart
  ) {
    return { items: items.slice(), explorationIds: new Set<string>() }
  }

  const category = opts.category || 'all'
  const slots = (opts.slots ?? EXPLORATION_SLOTS).filter(slot => slot >= 3 && slot < items.length)
  if (slots.length === 0) {
    return { items: items.slice(), explorationIds: new Set<string>() }
  }

  const tail = items.slice(tailStart).filter(item => {
    if (category !== 'trending' && item.collection === 'trending') return false
    return true
  })
  if (tail.length === 0) {
    return { items: items.slice(), explorationIds: new Set<string>() }
  }

  const seed = opts.seed || getOrCreateExplorationSeed()
  const dateKey = opts.dateKey || todayDateKey()
  const rng = mulberry32(hashFnv1a(`${seed}:${dateKey}:${category}`))

  const preferred = deterministicShuffle(
    tail.filter(item => item.ordinary_footage_verified !== false),
    rng,
  )
  const fallback = deterministicShuffle(
    tail.filter(item => item.ordinary_footage_verified === false),
    rng,
  )
  const candidates = [...preferred, ...fallback]
  const picked = candidates.slice(0, Math.min(slots.length, candidates.length))
  const explorationIds = new Set(picked.map(item => item.id))

  const slotAssignments = new Map<number, T>()
  for (let i = 0; i < picked.length; i += 1) {
    slotAssignments.set(slots[i], picked[i])
  }

  const remaining = items.filter(item => !explorationIds.has(item.id))
  const output: T[] = []
  let remIdx = 0
  for (let pos = 0; pos < items.length; pos += 1) {
    const explored = slotAssignments.get(pos)
    if (explored) {
      output.push(explored)
    } else if (remIdx < remaining.length) {
      output.push(remaining[remIdx])
      remIdx += 1
    }
  }
  while (remIdx < remaining.length) {
    output.push(remaining[remIdx])
    remIdx += 1
  }

  return { items: output, explorationIds }
}
