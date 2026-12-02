import { useTranslation } from 'react-i18next'
import { t } from '../i18n'
import React, { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react'
import { Btn, Dialog, ProgressLine } from '../ui'
import { isDesktopMode } from '../utils/desktopMode'
import { useProjectStore } from '../store/useProjectStore'
import { getKeepAwakeController } from '../features/studio/keepAwake'
import { runningCount } from '../features/studio/quitGuard'
import {
  type AppUpdate,
  checkForUpdate,
  emptyProgress,
  getAppVersion,
  maybeCheckForUpdate,
} from './updater'
import {
  applyDownloadEvent,
  areRemindersEnabled,
  displayError,
  parseUpdateNotes,
  previewNotes,
  rememberReminder,
  shouldDeferUpdatePrompt,
  SNOOZE_KEY,
  writeRemindersEnabled,
} from './updateSchedule'

export type UpdatePhase = 'idle' | 'checking' | 'downloading' | 'ready' | 'failed' | 'restarting'

export type AppUpdateController = {
  phase: UpdatePhase
  desktop: boolean
  preview: boolean
  version: string
  currentVersion: string
  notes: string
  rawNotes: string
  percent: number | null
  error: string
  toastVisible: boolean
  reminderVisible: boolean
  remindersEnabled: boolean
  checkNow: () => Promise<'current' | 'available'>
  snooze: () => void
  showToast: () => void
  openUpdate: () => void
  restart: () => Promise<void>
  retry: () => Promise<void>
  setRemindersEnabled: (enabled: boolean) => void
  dismissReminder: () => void
  acceptReminder: () => Promise<void>
  disableReminders: () => void
}

const UpdateContext = createContext<AppUpdateController | null>(null)

type PreviewKind = 'downloading' | 'ready' | 'failed' | 'available'

function readPreview(): PreviewKind | null {
  if (!import.meta.env.DEV || typeof window === 'undefined') return null
  const query = window.location.hash.split('?')[1] || ''
  const value = new URLSearchParams(query).get('previewUpdate')
  if (value === 'downloading' || value === 'ready' || value === 'failed' || value === 'available') return value
  return null
}

function localStore(): Storage | null {
  try { return localStorage } catch { return null }
}

function readRemindersEnabled(): boolean {
  const storage = localStore()
  return storage ? areRemindersEnabled(storage) : true
}

function readSnooze(): string {
  try { return sessionStorage.getItem(SNOOZE_KEY) || '' } catch { return '' }
}

function writeSnooze(version: string) {
  try {
    if (version) sessionStorage.setItem(SNOOZE_KEY, version)
  } catch { /* 隐私模式 */ }
}

function clearSnooze() {
  try { sessionStorage.removeItem(SNOOZE_KEY) } catch { /* 隐私模式 */ }
}

export const UpdateProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const previewKind = useMemo(readPreview, [])
  const [phase, setPhase] = useState<UpdatePhase>(
    previewKind === 'downloading' ? 'downloading' : previewKind === 'ready' ? 'ready' : previewKind === 'failed' ? 'failed' : 'idle',
  )
  const [desktop, setDesktop] = useState(Boolean(previewKind))
  const [version, setVersion] = useState(previewKind ? '1.4.0' : '')
  const [currentVersion, setCurrentVersion] = useState(previewKind ? '1.3.1' : '')
  const [rawNotes, setRawNotes] = useState(
    previewKind === 'downloading' || previewKind === 'ready' || previewKind === 'available'
      ? '#### 中文\n- 提升剪辑稳定性与导出成功率\n- 优化模型连接与本地转写体验\n\n#### English\n- Improved clipping reliability and export success rate\n- Smoother model setup and local transcription'
      : '',
  )
  const notes = useMemo(() => previewNotes(rawNotes), [rawNotes])
  const [percent, setPercent] = useState<number | null>(previewKind === 'downloading' ? 42 : previewKind === 'ready' ? 100 : null)
  const [error, setError] = useState(previewKind === 'failed' ? 'offline' : '')
  const [toastVisible, setToastVisible] = useState(previewKind === 'ready' || previewKind === 'failed')
  const [reminderVisible, setReminderVisible] = useState(previewKind === 'available')
  const [deferredToast, setDeferredToast] = useState(false)
  const [deferredReminder, setDeferredReminder] = useState(false)
  const [remindersEnabled, setRemindersEnabledState] = useState(readRemindersEnabled)
  const projects = useProjectStore(state => state.projects)
  const activeRuns = runningCount(projects, getKeepAwakeController().getSources())
  const activeRunsRef = useRef(activeRuns)
  activeRunsRef.current = activeRuns
  const live = useRef<AppUpdate | null>(null)
  const generation = useRef(0)
  const phaseRef = useRef(phase)
  phaseRef.current = phase

  const beginDownload = useCallback(async (found: AppUpdate) => {
    const token = ++generation.current
    const previous = live.current
    live.current = found
    if (previous && previous !== found) void previous.close().catch(() => undefined)
    setVersion(found.version)
    setRawNotes(found.body || '')
    setError('')
    setPercent(null)
    setPhase('downloading')
    setToastVisible(false)
    const snap = emptyProgress()
    let latest = snap
    let lastPaint = 0
    try {
      await found.download((event) => {
        if (token !== generation.current) return
        latest = applyDownloadEvent(latest, event)
        const now = Date.now()
        if (event.event === 'Finished' || now - lastPaint > 150) {
          lastPaint = now
          setPercent(latest.percent)
        }
      })
      if (token !== generation.current) return
      setPercent(100)
      setPhase('ready')
      if (readSnooze() !== found.version) {
        if (shouldDeferUpdatePrompt(activeRunsRef.current)) {
          setDeferredToast(true)
        } else {
          setToastVisible(true)
        }
      }
    } catch (err) {
      if (token !== generation.current) return
      setError(displayError(err))
      setPhase('failed')
      setToastVisible(true)
    }
  }, [])

  const checkNow = useCallback(async (): Promise<'current' | 'available'> => {
    if (previewKind) {
      setToastVisible(true)
      return phase === 'idle' ? 'current' : 'available'
    }
    if (!(await isDesktopMode())) throw new Error('desktop-only')
    setPhase('checking')
    setError('')
    try {
      const found = await checkForUpdate()
      const current = await getAppVersion()
      setCurrentVersion(current)
      setDesktop(true)
      if (!found) {
        setPhase('idle')
        setVersion('')
        setRawNotes('')
        setToastVisible(false)
        setReminderVisible(false)
        const previous = live.current
        live.current = null
        if (previous) void previous.close().catch(() => undefined)
        return 'current'
      }
      clearSnooze()
      setReminderVisible(false)
      await beginDownload(found)
      return 'available'
    } catch (err) {
      setPhase('idle')
      throw err
    }
  }, [beginDownload, phase, previewKind])

  const restart = useCallback(async () => {
    if (previewKind) {
      setPhase('restarting')
      setToastVisible(true)
      return
    }
    const found = live.current
    if (!found) return
    const liveRuns = runningCount(useProjectStore.getState().projects, getKeepAwakeController().getSources())
    if (shouldDeferUpdatePrompt(liveRuns)) {
      setDeferredToast(true)
      return
    }
    setPhase('restarting')
    setToastVisible(true)
    try {
      await found.installAndRelaunch()
    } catch (err) {
      setError(displayError(err))
      setPhase('ready')
      setToastVisible(true)
    }
  }, [previewKind])

  const retry = useCallback(async () => {
    clearSnooze()
    await checkNow()
  }, [checkNow])

  const snooze = useCallback(() => {
    writeSnooze(version)
    setToastVisible(false)
  }, [version])

  const showToast = useCallback(() => setToastVisible(true), [])

  const openUpdate = useCallback(() => {
    clearSnooze()
    setToastVisible(true)
    if (phase === 'failed') void checkNow()
  }, [phase, checkNow])

  const persistReminders = useCallback((enabled: boolean) => {
    setRemindersEnabledState(enabled)
    const storage = localStore()
    if (storage) writeRemindersEnabled(storage, enabled)
  }, [])

  const releaseIdleUpdate = useCallback(() => {
    const current = phaseRef.current
    if (current === 'downloading' || current === 'ready' || current === 'restarting') return
    const previous = live.current
    live.current = null
    if (previous) void previous.close().catch(() => undefined)
  }, [])

  const offerReminder = useCallback((found: AppUpdate) => {
    const previous = live.current
    live.current = found
    if (previous && previous !== found) void previous.close().catch(() => undefined)
    setVersion(found.version)
    setRawNotes(found.body || '')
    setError('')
    if (shouldDeferUpdatePrompt(activeRunsRef.current)) {
      setDeferredReminder(true)
    } else {
      setReminderVisible(true)
      const storage = localStore()
      if (storage) rememberReminder(storage, found.version, Date.now())
    }
  }, [])

  useEffect(() => {
    if (shouldDeferUpdatePrompt(activeRuns)) return
    if (deferredToast && phase === 'ready') {
      setDeferredToast(false)
      if (readSnooze() !== version) setToastVisible(true)
    }
    if (deferredReminder && live.current) {
      setDeferredReminder(false)
      setReminderVisible(true)
      const storage = localStore()
      if (storage) rememberReminder(storage, live.current.version, Date.now())
    }
  }, [activeRuns, deferredToast, deferredReminder, phase, version])

  const dismissReminder = useCallback(() => {
    setReminderVisible(false)
    releaseIdleUpdate()
  }, [releaseIdleUpdate])

  const acceptReminder = useCallback(async () => {
    setReminderVisible(false)
    if (previewKind === 'available') {
      setPhase('downloading')
      setToastVisible(false)
      return
    }
    const found = live.current
    if (!found) return
    await beginDownload(found)
  }, [beginDownload, previewKind])

  const setRemindersEnabled = useCallback((enabled: boolean) => {
    persistReminders(enabled)
    if (enabled) return
    setReminderVisible(false)
    setToastVisible(false)
    releaseIdleUpdate()
  }, [persistReminders, releaseIdleUpdate])

  const disableReminders = useCallback(() => {
    setRemindersEnabled(false)
  }, [setRemindersEnabled])

  useEffect(() => {
    if (previewKind) return
    let cancelled = false
    void (async () => {
      const isDesktop = await isDesktopMode()
      if (cancelled) return
      setDesktop(isDesktop)
      const current = await getAppVersion()
      if (cancelled) return
      setCurrentVersion(current)
      if (!isDesktop) return
      const found = await maybeCheckForUpdate()
      if (cancelled || !found) return
      offerReminder(found)
    })()
    return () => { cancelled = true }
  }, [offerReminder, previewKind])

  const value = useMemo<AppUpdateController>(() => ({
    phase, desktop, preview: Boolean(previewKind), version, currentVersion, notes, rawNotes, percent, error, toastVisible,
    reminderVisible, remindersEnabled,
    checkNow, snooze, showToast, openUpdate, restart, retry,
    setRemindersEnabled, dismissReminder, acceptReminder, disableReminders,
  }), [phase, desktop, previewKind, version, currentVersion, notes, rawNotes, percent, error, toastVisible, reminderVisible, remindersEnabled, checkNow, snooze, showToast, openUpdate, restart, retry, setRemindersEnabled, dismissReminder, acceptReminder, disableReminders])

  return (
    <UpdateContext.Provider value={value}>
      {children}
      <UpdateReminder />
    </UpdateContext.Provider>
  )
}

export function useAppUpdate(): AppUpdateController {
  const value = useContext(UpdateContext)
  if (!value) throw new Error('useAppUpdate must be used within UpdateProvider')
  return value
}

function UpdateNotesDisclosure({ rawNotes, fallbackNotes }: { rawNotes?: string; fallbackNotes?: string }) {
  const { i18n } = useTranslation()
  const items = useMemo(
    () => parseUpdateNotes(rawNotes || fallbackNotes, i18n.language),
    [rawNotes, fallbackNotes, i18n.language],
  )
  if (!items.length) return null
  return (
    <details className="ac-update-details" data-testid="update-notes-disclosure">
      <summary className="ac-update-summary">{t('查看更新内容')}</summary>
      <ul className="ac-update-list">
        {items.map((item, idx) => <li key={idx}>{item}</li>)}
      </ul>
    </details>
  )
}

export const UpdateReminder: React.FC = () => {
  useTranslation()
  const update = useAppUpdate()
  if (!update.reminderVisible) return null
  const description = update.currentVersion
    ? t('发现 {{version}}，当前是 {{current}}。下载安装后会自动重启。', { version: update.version, current: update.currentVersion })
    : t('发现 {{version}}。下载安装后会自动重启。', { version: update.version })
  return (
    <Dialog
      open
      onClose={update.dismissReminder}
      title={t('有新版本')}
      description={description}
      footer={(
        <>
          <Btn size="sm" variant="text" onClick={update.disableReminders}>{t('不再提醒')}</Btn>
          <div className="right">
            <Btn size="sm" onClick={update.dismissReminder}>{t('稍后')}</Btn>
            <Btn size="sm" variant="cta" onClick={() => void update.acceptReminder()}>{t('下载并安装')}</Btn>
          </div>
        </>
      )}
    >
      <UpdateNotesDisclosure rawNotes={update.rawNotes} fallbackNotes={update.notes} />
    </Dialog>
  )
}

export const UpdateToast: React.FC = () => {
  useTranslation()
  const update = useAppUpdate()
  const projects = useProjectStore(state => state.projects)
  const { toastVisible, phase, snooze } = update
  const activeRuns = runningCount(projects, getKeepAwakeController().getSources())
  useEffect(() => {
    if (!toastVisible) return
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && phase !== 'restarting') snooze()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [toastVisible, phase, snooze])

  if (!update.toastVisible) return null
  const title = update.phase === 'ready' || update.phase === 'restarting'
    ? t('更新已就绪')
    : update.phase === 'failed'
      ? t('更新没有下载完')
      : t('正在准备更新')
  const description = update.phase === 'failed'
    ? update.error
    : update.phase === 'downloading'
      ? t('正在下载 {{version}}', { version: update.version })
      : t('重启以完成 AutoClip {{version}} 的安装。正在做的项目会保留。', { version: update.version })

  return (
    <div className="ac-update-toast" role="status" aria-live="polite" data-phase={update.phase}>
      <h3>{title}</h3>
      <p>{description}</p>
      {update.phase === 'ready' && activeRuns > 0 && (
        <p className="ac-note ac-note--error" data-testid="update-active-runs-warning">
          {t('当前有项目正在制作，建议完成后再重启更新。')}
        </p>
      )}
      {update.phase !== 'failed' && <UpdateNotesDisclosure rawNotes={update.rawNotes} fallbackNotes={update.notes} />}
      {update.phase === 'downloading' && (
        <div className="ac-update-progress">
          <ProgressLine percent={update.percent ?? 0} />
          {update.percent != null && <span className="ac-update-percent">{update.percent}%</span>}
        </div>
      )}
      <div className="ac-update-actions">
        {update.phase !== 'restarting' && (
          <Btn size="sm" variant="text" onClick={update.disableReminders}>{t('不再提醒')}</Btn>
        )}
        {update.phase !== 'restarting' && (
          <Btn size="sm" variant={update.phase === 'ready' && activeRuns > 0 ? 'cta' : undefined} onClick={update.snooze}>{t('暂不')}</Btn>
        )}
        {update.phase === 'ready' && (
          <Btn size="sm" variant={activeRuns > 0 ? undefined : 'cta'} disabled={activeRuns > 0} onClick={() => void update.restart()}>{t('更新并重启')}</Btn>
        )}
        {update.phase === 'failed' && (
          <Btn size="sm" variant="cta" onClick={() => void update.retry()}>{t('重试')}</Btn>
        )}
        {update.phase === 'restarting' && (
          <Btn size="sm" variant="cta" loading>{t('正在重启')}</Btn>
        )}
      </div>
    </div>
  )
}
