import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { t } from '../../i18n'
import { acToast, Btn } from '../../ui'
import { studioApi } from './api'
import type { Draft, OutputVariant, RenderJob } from './types'

export interface DowngradedRuntimeItem {
  variant: OutputVariant
  draft?: Draft
  job?: RenderJob
}

function dismissKey(projectId: string) {
  return `ac_chromium_banner_dismissed:${projectId}`
}

function readDismissed(projectId: string): boolean {
  try {
    return window.sessionStorage?.getItem(dismissKey(projectId)) === '1'
  } catch {
    return false
  }
}

function writeDismissed(projectId: string) {
  try {
    window.sessionStorage?.setItem(dismissKey(projectId), '1')
  } catch { /* ignore storage restrictions */ }
}

function rememberRepairedJob(projectId: string, variantId: string, jobId: string) {
  try {
    window.sessionStorage?.setItem(`ac_repaired_job:${projectId}:${variantId}`, jobId)
  } catch { /* ignore storage restrictions */ }
}

export function isChromiumMissingDowngrade(job?: RenderJob): boolean {
  const tr = job?.result?.template_render
  return Boolean(
    job?.status === 'completed'
    && tr?.downgraded
    && (tr.downgrade_reason === 'missing_runtime' || tr.downgrade_reason === 'chromium_missing'),
  )
}

export default function ChromiumMissingBanner({
  projectId,
  items,
  onRepaired,
  onRefresh,
}: {
  projectId: string
  items: DowngradedRuntimeItem[]
  onRepaired?: (repaired: Array<{ variantId: string; job: RenderJob }>) => void
  onRefresh?: () => void
}) {
  const [dismissed, setDismissed] = useState<boolean>(() => readDismissed(projectId))
  const [phase, setPhase] = useState<'idle' | 'installing' | 'rerendering' | 'done' | 'error'>('idle')
  const [percent, setPercent] = useState<number>(0)
  const [errorMsg, setErrorMsg] = useState<string>('')
  const [repairedIds, setRepairedIds] = useState<string[]>([])
  const pollRef = useRef<number | null>(null)
  const runRef = useRef(0)
  const mountedRef = useRef(true)

  useEffect(() => {
    setDismissed(readDismissed(projectId))
    setRepairedIds([])
    setPhase('idle')
    setErrorMsg('')
  }, [projectId])

  useEffect(() => {
    mountedRef.current = true
    return () => {
      mountedRef.current = false
      runRef.current += 1
      if (pollRef.current !== null) {
        window.clearInterval(pollRef.current)
        pollRef.current = null
      }
    }
  }, [])

  const pendingItems = items.filter(item => !repairedIds.includes(item.variant.id))
  if (!pendingItems.length || dismissed || phase === 'done') return null

  const clearPoll = () => {
    if (pollRef.current !== null) {
      window.clearInterval(pollRef.current)
      pollRef.current = null
    }
  }

  const triggerRerenders = async (runId: number) => {
    if (!mountedRef.current || runRef.current !== runId) return
    setPhase('rerendering')
    const repaired: Array<{ variantId: string; job: RenderJob }> = []
    let failedCount = 0
    for (const item of pendingItems) {
      if (!mountedRef.current || runRef.current !== runId) return
      const targetDraftId = item.draft?.id || item.variant.draft_id || item.job?.draft_id
      if (!targetDraftId || typeof studioApi.export !== 'function') continue
      try {
        const newJob = await studioApi.export(projectId, targetDraftId, item.draft?.revision ?? 0, item.draft, item.variant.id)
        if (!mountedRef.current || runRef.current !== runId) return
        if (newJob?.job_id) {
          rememberRepairedJob(projectId, item.variant.id, newJob.job_id)
          repaired.push({ variantId: item.variant.id, job: newJob })
        }
      } catch {
        failedCount += 1
      }
    }
    if (!mountedRef.current || runRef.current !== runId) return
    if (repaired.length > 0) {
      setRepairedIds(prev => [...prev, ...repaired.map(r => r.variantId)])
      onRepaired?.(repaired)
      onRefresh?.()
    }
    if (failedCount > 0) {
      const msg = t('studio.packaging_runtime.rerender_failed')
      setErrorMsg(msg)
      setPhase('error')
      if (typeof acToast?.warning === 'function') acToast.warning(msg)
      return
    }
    if (repaired.length === 0) onRefresh?.()
    setPhase('done')
  }

  const handleInstallAndRerender = async () => {
    if (phase === 'installing' || phase === 'rerendering') return
    const runId = ++runRef.current
    clearPoll()
    setErrorMsg('')
    setPercent(0)
    setPhase('installing')

    if (typeof studioApi.packagingInstall !== 'function' || typeof studioApi.packagingStatus !== 'function') {
      setErrorMsg(t('automotion.beta.install_failed'))
      setPhase('error')
      return
    }

    try {
      const initial = await studioApi.packagingInstall()
      if (!mountedRef.current || runRef.current !== runId) return
      if (initial?.status === 'installed') {
        await triggerRerenders(runId)
        return
      }
      if (initial?.status === 'error') {
        setErrorMsg(t('automotion.beta.install_failed'))
        setPhase('error')
        return
      }
      setPercent(typeof initial?.progress === 'number' ? Math.round(initial.progress) : 0)
      let consecutiveErrors = 0
      pollRef.current = window.setInterval(() => {
        if (!mountedRef.current || runRef.current !== runId) return
        void studioApi.packagingStatus()
          .then(next => {
            if (!mountedRef.current || runRef.current !== runId) return
            consecutiveErrors = 0
            if (next?.status === 'installed') {
              const exportRunId = ++runRef.current
              clearPoll()
              void triggerRerenders(exportRunId)
            } else if (next?.status === 'error') {
              runRef.current += 1
              clearPoll()
              setErrorMsg(t('automotion.beta.install_failed'))
              setPhase('error')
            } else if (typeof next?.progress === 'number') {
              setPercent(Math.round(next.progress))
            }
          })
          .catch(() => {
            if (!mountedRef.current || runRef.current !== runId) return
            consecutiveErrors += 1
            if (consecutiveErrors >= 10) {
              runRef.current += 1
              clearPoll()
              setErrorMsg(t('automotion.beta.install_failed'))
              setPhase('error')
            }
          })
      }, 1500)
    } catch {
      if (!mountedRef.current || runRef.current !== runId) return
      setErrorMsg(t('automotion.beta.install_failed'))
      setPhase('error')
    }
  }

  const busy = phase === 'installing' || phase === 'rerendering'

  return (
    <div
      className="ac-inline-warn studio-chromium-banner"
      role="status"
      data-testid="project-chromium-missing-banner"
      style={{ marginBottom: 14, padding: '12px 14px', borderRadius: 10, display: 'flex', flexDirection: 'column', gap: 8 }}
    >
      <div>
        <strong>{t('studio.packaging_runtime.project_banner_title', { count: pendingItems.length })}</strong>
        <p className="studio-muted" style={{ margin: '4px 0 0' }}>
          {t('studio.packaging_runtime.project_banner_desc')}
        </p>
        {errorMsg && (
          <p className="studio-error" role="alert" style={{ margin: '4px 0 0' }}>
            {errorMsg}
          </p>
        )}
      </div>
      <div className="studio-actions" style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 10 }}>
        <Btn
          size="sm"
          variant="cta"
          disabled={busy}
          loading={busy}
          data-testid="project-chromium-install-btn"
          onClick={() => void handleInstallAndRerender()}
        >
          {phase === 'installing'
            ? t('automotion.beta.installing_runtime', { percent })
            : phase === 'rerendering'
              ? t('studio.packaging_runtime.project_banner_rerendering')
              : phase === 'error'
                ? t('automotion.beta.install_retry')
                : t('studio.packaging_runtime.project_banner_cta')}
        </Btn>
        <Link className="ac-link" to="/settings?section=app">
          {t('automotion.beta.install_runtime')}
        </Link>
        <Btn
          size="sm"
          variant="text"
          disabled={busy}
          data-testid="project-chromium-dismiss-btn"
          onClick={() => {
            writeDismissed(projectId)
            setDismissed(true)
          }}
        >
          {t('稍后再说')}
        </Btn>
      </div>
    </div>
  )
}
