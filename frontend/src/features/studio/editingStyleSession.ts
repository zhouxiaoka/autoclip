import { normalizeRecommendation, recommendationFailed, recommendationTimedOut, type StyleRecommendation } from './editingStyle'

export type StyleSnapshot = {
  key: string
  status: 'idle' | 'loading' | 'ready'
  result: StyleRecommendation | null
  latencyMs: number
}

export type StyleAspectSlot = 'portrait' | 'landscape'

const idle: StyleSnapshot = { key: '', status: 'idle', result: null, latencyMs: 0 }
type SlotState = { snapshot: StyleSnapshot; token: number; controller?: AbortController }
const slots: Record<StyleAspectSlot, SlotState> = {
  portrait: { snapshot: idle, token: 0 },
  landscape: { snapshot: idle, token: 0 },
}
const listeners = new Set<() => void>()

function resolveSlot(aspect?: StyleAspectSlot, key?: string): StyleAspectSlot {
  if (aspect === 'landscape' || aspect === 'portrait') return aspect
  if (key && key.startsWith('landscape:')) return 'landscape'
  return 'portrait'
}

function publish(slot: StyleAspectSlot, next: StyleSnapshot) {
  slots[slot].snapshot = next
  for (const listener of listeners) {
    try { listener() } catch { /* one subscriber cannot block the rest */ }
  }
}

export function readStyle(aspect: StyleAspectSlot = 'portrait'): StyleSnapshot {
  return slots[aspect].snapshot
}

export function subscribeStyle(listener: () => void): () => void {
  listeners.add(listener)
  return () => { listeners.delete(listener) }
}

/** Start one recommendation per aspect slot. A newer key in the same slot cancels only that slot's previous response. */
export function beginStyleRecommendation(
  key: string,
  load: (signal: AbortSignal) => Promise<unknown>,
  aspect?: StyleAspectSlot,
) {
  if (!key) return
  const slot = resolveSlot(aspect, key)
  const state = slots[slot]
  if (state.snapshot.key === key && (state.snapshot.status === 'loading' || state.snapshot.status === 'ready')) return
  state.controller?.abort()
  const mine = ++state.token
  const ac = new AbortController()
  state.controller = ac
  publish(slot, { key, status: 'loading', result: null, latencyMs: 0 })
  const started = Date.now()
  const killer = setTimeout(() => ac.abort(), 2000)
  load(ac.signal).then(raw => {
    if (mine !== state.token) return
    const result = normalizeRecommendation(raw) || recommendationFailed()
    publish(slot, { key, status: 'ready', result, latencyMs: Math.max(0, Date.now() - started) })
  }).catch(() => {
    if (mine !== state.token) return
    const result = ac.signal.aborted ? recommendationTimedOut() : recommendationFailed()
    publish(slot, { key, status: 'ready', result, latencyMs: Math.max(0, Date.now() - started) })
  }).finally(() => clearTimeout(killer))
}
