import type React from 'react'

export type ToastTone = 'success' | 'error' | 'warning' | 'info' | 'loading'

export interface ToastOptions {
  content: React.ReactNode
  /** Auto-dismiss duration in seconds (AntD message.* compatible). 0 = persistent. */
  duration?: number
  key?: string
  type?: ToastTone
  dismissible?: boolean
  onClose?: () => void
}

export type ToastArg = React.ReactNode | ToastOptions

export interface ToastRecord {
  id: string
  key?: string
  tone: ToastTone
  content: React.ReactNode
  durationMs: number
  state: 'entering' | 'open' | 'exiting'
  dismissible: boolean
  onClose?: () => void
  createdAt: number
}

export type ToastHandle = (() => void) & { id: string }

export const MAX_VISIBLE_TOASTS = 3
export const TOAST_ENTER_MS = 240
export const TOAST_EXIT_MS = 180

const DEFAULT_DURATION_SEC: Record<ToastTone, number> = {
  success: 3,
  info: 3,
  warning: 3.5,
  error: 4.5,
  loading: 0,
}

interface TimerMeta {
  timer?: ReturnType<typeof setTimeout>
  remainingMs: number
  startedAt: number
}

let seq = 0
let items: ToastRecord[] = []
let paused = false
const listeners = new Set<() => void>()
const autoDismissTimers = new Map<string, TimerMeta>()
const lifecycleTimers = new Map<string, ReturnType<typeof setTimeout>>()

function emit() {
  for (const listener of listeners) listener()
}

function clearAutoTimer(id: string) {
  const meta = autoDismissTimers.get(id)
  if (meta?.timer !== undefined) clearTimeout(meta.timer)
  autoDismissTimers.delete(id)
}

function clearLifecycleTimer(id: string) {
  const timer = lifecycleTimers.get(id)
  if (timer !== undefined) clearTimeout(timer)
  lifecycleTimers.delete(id)
}

function scheduleAutoDismiss(id: string, durationMs: number) {
  clearAutoTimer(id)
  if (durationMs <= 0) return
  if (paused) {
    autoDismissTimers.set(id, { remainingMs: durationMs, startedAt: Date.now() })
    return
  }
  const timer = setTimeout(() => {
    autoDismissTimers.delete(id)
    dismissToast(id)
  }, durationMs)
  autoDismissTimers.set(id, { timer, remainingMs: durationMs, startedAt: Date.now() })
}

function isToastOptions(arg: ToastArg): arg is ToastOptions {
  return (
    typeof arg === 'object' &&
    arg !== null &&
    !Array.isArray(arg) &&
    'content' in arg &&
    !('$$typeof' in arg)
  )
}

function normalizeArgs(
  tone: ToastTone,
  arg: ToastArg,
  duration?: number,
  onClose?: () => void,
): { content: React.ReactNode; durationMs: number; key?: string; dismissible: boolean; onClose?: () => void } {
  if (isToastOptions(arg)) {
    const sec = arg.duration !== undefined ? arg.duration : DEFAULT_DURATION_SEC[tone]
    return {
      content: arg.content,
      durationMs: Math.max(0, sec * 1000),
      key: arg.key,
      dismissible: arg.dismissible ?? tone !== 'loading',
      onClose: arg.onClose ?? onClose,
    }
  }
  const sec = duration !== undefined ? duration : DEFAULT_DURATION_SEC[tone]
  return {
    content: arg,
    durationMs: Math.max(0, sec * 1000),
    dismissible: tone !== 'loading',
    onClose,
  }
}

function removeToastNow(id: string) {
  clearAutoTimer(id)
  clearLifecycleTimer(id)
  const target = items.find((item) => item.id === id)
  if (!target) return
  items = items.filter((item) => item.id !== id)
  if (items.length === 0) paused = false
  emit()
  target.onClose?.()
}

export function dismissToast(id: string) {
  clearAutoTimer(id)
  const target = items.find((item) => item.id === id)
  if (!target || target.state === 'exiting') return
  clearLifecycleTimer(id)
  items = items.map((item) => (item.id === id ? { ...item, state: 'exiting' } : item))
  emit()
  const timer = setTimeout(() => {
    lifecycleTimers.delete(id)
    removeToastNow(id)
  }, TOAST_EXIT_MS)
  lifecycleTimers.set(id, timer)
}

export function pauseToasts() {
  if (paused) return
  paused = true
  const now = Date.now()
  for (const [id, meta] of autoDismissTimers.entries()) {
    if (meta.timer !== undefined) {
      clearTimeout(meta.timer)
      const elapsed = now - meta.startedAt
      meta.remainingMs = Math.max(50, meta.remainingMs - elapsed)
      meta.timer = undefined
    }
    autoDismissTimers.set(id, meta)
  }
}

export function resumeToasts() {
  if (!paused) return
  paused = false
  const pending = Array.from(autoDismissTimers.entries())
  for (const [id, meta] of pending) {
    if (meta.remainingMs > 0) {
      scheduleAutoDismiss(id, meta.remainingMs)
    }
  }
}

function pushToast(
  tone: ToastTone,
  arg: ToastArg,
  duration?: number,
  onClose?: () => void,
): ToastHandle {
  const normalized = normalizeArgs(tone, arg, duration, onClose)

  // Keyed upsert: update matching active toast in place (e.g. loading -> success).
  if (normalized.key !== undefined) {
    const existing = items.find((item) => item.key === normalized.key && item.state !== 'exiting')
    if (existing) {
      items = items.map((item) =>
        item.id === existing.id
          ? {
              ...item,
              tone,
              content: normalized.content,
              durationMs: normalized.durationMs,
              dismissible: normalized.dismissible,
              onClose: normalized.onClose,
            }
          : item,
      )
      emit()
      scheduleAutoDismiss(existing.id, normalized.durationMs)
      const handle = (() => dismissToast(existing.id)) as ToastHandle
      handle.id = existing.id
      return handle
    }
  }

  const id = `ac-toast-${++seq}`
  const record: ToastRecord = {
    id,
    key: normalized.key,
    tone,
    content: normalized.content,
    durationMs: normalized.durationMs,
    state: 'entering',
    dismissible: normalized.dismissible,
    onClose: normalized.onClose,
    createdAt: Date.now(),
  }

  // Enforce max stacked active toasts by retiring the oldest active ones.
  const active = items.filter((item) => item.state !== 'exiting')
  const overflow = active.length + 1 - MAX_VISIBLE_TOASTS
  if (overflow > 0) {
    for (let i = 0; i < overflow; i += 1) {
      const oldest = active[i]
      if (oldest) dismissToast(oldest.id)
    }
  }

  items = [...items, record]
  emit()

  const enterTimer = setTimeout(() => {
    lifecycleTimers.delete(id)
    items = items.map((item) => (item.id === id && item.state === 'entering' ? { ...item, state: 'open' } : item))
    emit()
  }, TOAST_ENTER_MS)
  lifecycleTimers.set(id, enterTimer)

  scheduleAutoDismiss(id, normalized.durationMs)

  const handle = (() => dismissToast(id)) as ToastHandle
  handle.id = id
  return handle
}

export function subscribeToasts(listener: () => void): () => void {
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
  }
}

export function getToastsSnapshot(): ToastRecord[] {
  return items
}

export function destroyToasts(key?: string) {
  if (key !== undefined) {
    const matched = items.filter((item) => item.key === key || item.id === key)
    for (const item of matched) removeToastNow(item.id)
    return
  }
  const all = [...items]
  for (const item of all) {
    clearAutoTimer(item.id)
    clearLifecycleTimer(item.id)
  }
  items = []
  paused = false
  emit()
}

export const acToast = {
  success: (arg: ToastArg, duration?: number, onClose?: () => void) => pushToast('success', arg, duration, onClose),
  error: (arg: ToastArg, duration?: number, onClose?: () => void) => pushToast('error', arg, duration, onClose),
  warning: (arg: ToastArg, duration?: number, onClose?: () => void) => pushToast('warning', arg, duration, onClose),
  warn: (arg: ToastArg, duration?: number, onClose?: () => void) => pushToast('warning', arg, duration, onClose),
  info: (arg: ToastArg, duration?: number, onClose?: () => void) => pushToast('info', arg, duration, onClose),
  loading: (arg: ToastArg, duration?: number, onClose?: () => void) => pushToast('loading', arg, duration, onClose),
  open: (options: ToastOptions) => pushToast(options.type ?? 'info', options),
  destroy: destroyToasts,
}
