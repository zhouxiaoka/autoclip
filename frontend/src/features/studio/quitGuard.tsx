/** Intercept window close / tray Quit while Studio projects are running. */

import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { captureBusinessEvent } from '../../analytics/posthog'
import { safeStudioProperties } from '../../analytics/workflow'
import { isDesktopMode } from '../../utils/desktopMode'
import { useProjectStore } from '../../store/useProjectStore'
import { Btn, Dialog } from '../../ui'
import { t } from '../../i18n'
import { getKeepAwakeController, projectIsProducing, type KeepAwakeProjectLike } from './keepAwake'

export type GuardAction = 'quit' | 'stop_backend' | 'restart_backend'
type ClosePayload = { from?: 'window' | 'tray' | string; action?: GuardAction | string }
type GuardProjectLike = KeepAwakeProjectLike & { id?: string }
type BatchItemLike = { status?: string }
export interface RunningCountOptions {
  extraSources?: Map<string, boolean>
  batchItems?: readonly BatchItemLike[]
  hasBeforeUnloadGuard?: boolean
}

const ACTIVE_BATCH_STATUSES = new Set(['waiting', 'blocked', 'uploading', 'unknown'])
const quitGuardSources = new Map<string, boolean>()
const quitGuardFlushers = new Map<string, () => void>()

/** Register/clear local work that Tauri QuitGuard must protect (e.g. dirty Studio drafts, active batch uploads). */
export function setQuitGuardSource(id: string, active: boolean, onBeforeQuit?: () => void): void {
  if (!id) return
  if (active) {
    quitGuardSources.set(id, true)
    if (onBeforeQuit) quitGuardFlushers.set(id, onBeforeQuit)
    else quitGuardFlushers.delete(id)
  } else {
    quitGuardSources.delete(id)
    quitGuardFlushers.delete(id)
  }
}

export function getQuitGuardSources(): Map<string, boolean> {
  return new Map(quitGuardSources)
}

/** Synchronously flush pending local backups registered by active QuitGuard sources before exiting. */
export function flushQuitGuardSources(): void {
  for (const flush of quitGuardFlushers.values()) {
    try {
      flush()
    } catch (error) {
      console.warn('quitGuard before-quit flush failed', error)
    }
  }
}

export function __resetQuitGuardSourcesForTests(): void {
  quitGuardSources.clear()
  quitGuardFlushers.clear()
}

/** Detect active browser `beforeunload` guards (such as in-memory `batchSession` uploads) bypassed by Tauri `exit(0)`. */
export function probeBeforeUnloadGuard(): boolean {
  if (typeof window === 'undefined' || typeof Event !== 'function') return false
  try {
    const probe = new Event('beforeunload', { cancelable: true })
    window.dispatchEvent(probe)
    return Boolean(probe.defaultPrevented)
  } catch {
    return false
  }
}

export function resolveGuardAction(payload?: ClosePayload): GuardAction {
  if (payload?.action === 'stop_backend' || payload?.action === 'restart_backend') {
    return payload.action
  }
  return 'quit'
}

export function commandForGuardAction(action: GuardAction): string {
  if (action === 'stop_backend') return 'stop_backend_service'
  if (action === 'restart_backend') return 'restart_backend_service'
  return 'confirm_quit'
}

/** Same producing signal as keep-awake — includes projects, detail-page workspace/statusbar sources, dirty Studio drafts, and active batch uploads. */
export function runningCount(
  projects: GuardProjectLike[],
  activeSources?: Map<string, boolean>,
  options?: RunningCountOptions,
): number {
  const activeIds = new Set<string>()
  let anonymous = 0
  let localUnsavedCount = 0
  for (const project of projects) {
    if (!projectIsProducing(project)) continue
    if (project.id) activeIds.add(String(project.id))
    else anonymous += 1
  }
  if (activeSources) {
    for (const [key, producing] of activeSources.entries()) {
      if (!producing || key === 'projects') continue
      const sep = key.indexOf(':')
      const id = sep >= 0 ? key.slice(sep + 1) : key
      if (id) activeIds.add(id)
      else anonymous += 1
    }
  }
  if (options?.extraSources) {
    for (const [key, active] of options.extraSources.entries()) {
      if (!active) continue
      if (!activeIds.has(key)) {
        activeIds.add(key)
        localUnsavedCount += 1
      }
    }
  }
  if (options?.batchItems) {
    for (const item of options.batchItems) {
      if (item?.status && ACTIVE_BATCH_STATUSES.has(item.status)) {
        anonymous += 1
        localUnsavedCount += 1
      }
    }
  }
  if (options?.hasBeforeUnloadGuard && localUnsavedCount === 0) {
    anonymous += 1
  }
  return activeIds.size + anonymous
}

async function invokeGuardChoice(choice: 'background' | 'quit', action: GuardAction = 'quit') {
  try {
    if (choice === 'quit') {
      flushQuitGuardSources()
    }
    const { invoke } = await import('@tauri-apps/api/core')
    if (choice === 'background') {
      if (action === 'quit') await invoke('hide_to_tray')
      return
    }
    await invoke(commandForGuardAction(action))
  } catch (error) {
    console.warn(`quitGuard ${action}/${choice} failed`, error)
  }
}

export function emitQuitPrompt(choice: 'background' | 'quit', count: number) {
  captureBusinessEvent('quit_prompt', safeStudioProperties({ choice, running_count: Math.max(0, count) }))
}

/** Single listener + dialog. Mount once under App. */
export default function QuitGuard() {
  useTranslation()
  const [open, setOpen] = useState(false)
  const [count, setCount] = useState(0)
  const [pendingAction, setPendingAction] = useState<GuardAction>('quit')

  useEffect(() => {
    let unlisten: (() => void) | undefined
    let cancelled = false
    void (async () => {
      if (!(await isDesktopMode())) return
      const { listen } = await import('@tauri-apps/api/event')
      unlisten = await listen<ClosePayload>('close-requested', (event) => {
        if (cancelled) return
        const action = resolveGuardAction(event?.payload)
        const nextCount = runningCount(
          useProjectStore.getState().projects,
          getKeepAwakeController().getSources(),
          {
            extraSources: getQuitGuardSources(),
            hasBeforeUnloadGuard: probeBeforeUnloadGuard(),
          },
        )
        if (nextCount <= 0) {
          if (action === 'quit') emitQuitPrompt('quit', 0)
          void invokeGuardChoice('quit', action)
          return
        }
        setPendingAction(action)
        setCount(nextCount)
        setOpen(true)
      })
      // P2 #10: tell Rust the close-requested listener is live so prevent_close is safe.
      if (!cancelled) {
        try {
          const { invoke } = await import('@tauri-apps/api/core')
          await invoke('quit_guard_ready')
        } catch (error) {
          console.warn('quit_guard_ready failed', error)
        }
      }
    })()
    return () => {
      cancelled = true
      unlisten?.()
    }
  }, [])

  const choose = (choice: 'background' | 'quit') => {
    const action = pendingAction
    setOpen(false)
    if (action === 'quit') emitQuitPrompt(choice, count)
    void invokeGuardChoice(choice, action)
  }

  const confirmLabel =
    pendingAction === 'restart_backend'
      ? t('立即重启')
      : pendingAction === 'stop_backend'
        ? t('停止制作')
        : t('仍然退出')

  return (
    <Dialog
      open={open}
      onClose={() => setOpen(false)}
      title={t('正在制作 {{count}} 个项目', { count })}
      description={t('退出会中断正在进行的制作。可以选择后台继续，完成后会通知你。')}
      footer={
        <div className="studio-actions">
          <Btn variant="cta" onClick={() => choose('background')}>{t('后台继续')}</Btn>
          <Btn onClick={() => choose('quit')}>{confirmLabel}</Btn>
        </div>
      }
    />
  )
}
