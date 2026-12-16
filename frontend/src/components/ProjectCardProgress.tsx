import React, { useEffect, useRef, useState } from 'react'
import { acToast } from '../ui/toast'
import { useTranslation } from 'react-i18next'
import { t } from '../i18n'
import { studioApi } from '../features/studio/api'
import { displayedProgress, studioRunProgress, type StudioProgressView } from '../features/studio/studioProgress'
import type { Workspace } from '../features/studio/types'

export interface CardProgressMeta {
  kind: 'eta' | 'overrun' | 'elapsed' | 'preparing'
  minutes?: number
}

/** Pure helper for the secondary ETA / elapsed line on Home project cards. */
export function formatCardProgressMeta(view: StudioProgressView | null): CardProgressMeta {
  if (!view) return { kind: 'preparing' }
  if (typeof view.etaMin === 'number' && Number.isFinite(view.etaMin) && view.etaMin > 0 && view.etaMin <= 180) {
    return { kind: 'eta', minutes: Math.round(view.etaMin) }
  }
  if (view.etaOverrun) return { kind: 'overrun' }
  if (typeof view.elapsedMinutes === 'number' && Number.isFinite(view.elapsedMinutes) && view.elapsedMinutes > 0) {
    return { kind: 'elapsed', minutes: Math.round(view.elapsedMinutes) }
  }
  return { kind: 'preparing' }
}

interface ProjectCardProgressProps {
  projectId: string
  active: boolean
  compact?: boolean
  createdAtLabel?: string
  onProgressView?: (view: StudioProgressView | null) => void
  onStopped?: () => void
}

const POLL_INTERVAL_MS = 3000

export const ProjectCardProgress: React.FC<ProjectCardProgressProps> = ({
  projectId,
  active,
  compact = false,
  createdAtLabel,
  onProgressView,
  onStopped,
}) => {
  useTranslation()
  const [workspace, setWorkspace] = useState<Workspace | null>(null)
  const [nowMs, setNowMs] = useState(() => Date.now())
  const [stopping, setStopping] = useState(false)
  const floorRef = useRef(0)
  const runKeyRef = useRef('')

  useEffect(() => {
    floorRef.current = 0
    runKeyRef.current = ''
    setWorkspace(null)
  }, [projectId])

  useEffect(() => {
    if (!active) return
    let cancelled = false
    const controller = new AbortController()
    const pull = async () => {
      try {
        const ws = await studioApi.get(projectId, controller.signal)
        if (!cancelled) setWorkspace(ws)
      } catch {
        // Transient network hiccup or abort; keep last known progress until next tick.
      }
    }
    void pull()
    const pollTimer = window.setInterval(() => { void pull() }, POLL_INTERVAL_MS)
    const tickTimer = window.setInterval(() => setNowMs(Date.now()), 1000)
    return () => {
      cancelled = true
      controller.abort()
      window.clearInterval(pollTimer)
      window.clearInterval(tickTimer)
    }
  }, [projectId, active])

  const runKey = `${projectId}:${workspace?.analysis?.run_id || ''}:${workspace?.analysis?.status || ''}`
  if (runKeyRef.current !== runKey) {
    runKeyRef.current = runKey
    floorRef.current = 0
  }

  const sourceDuration = workspace?.plan?.source_duration ?? workspace?.analysis?.coverage?.duration
  const rawView = workspace
    ? studioRunProgress({
      analysis: workspace.analysis,
      generation: workspace.generation,
      jobs: workspace.jobs,
      source_duration_sec: typeof sourceDuration === 'number' ? sourceDuration : null,
      concurrency: 1,
    }, nowMs)
    : null

  const shown = rawView ? displayedProgress(rawView, floorRef.current) : null
  if (shown) floorRef.current = shown.floor
  const view = shown?.view ?? null

  useEffect(() => {
    onProgressView?.(view)
  }, [view?.label, view?.percent, view?.indeterminate, onProgressView])

  const meta = formatCardProgressMeta(view)
  const labelText = view?.label ? t(view.label) : t('素材准备')
  const percentValue = view && !view.indeterminate ? Math.max(0, Math.min(99, Math.round(view.percent))) : null
  const isIndeterminate = !view || Boolean(view.indeterminate)

  const handleStop = async (event: React.MouseEvent) => {
    event.stopPropagation()
    if (stopping) return
    setStopping(true)
    try {
      await studioApi.cancel(projectId)
      acToast.info(t('已请求停止制作'))
      onStopped?.()
    } catch {
      // Allow user to retry stop if transient
    } finally {
      setStopping(false)
    }
  }

  const etaLabel =
    meta.kind === 'eta' ? t('约还需 {{minutes}} 分钟', { minutes: meta.minutes })
      : meta.kind === 'overrun' ? t('正在收尾中…')
        : meta.kind === 'elapsed' ? t('已运行 {{minutes}} 分钟', { minutes: meta.minutes })
          : t('准备中…')

  if (compact) {
    return (
      <div className="ac-project-meta-row ac-project-meta-row--running" role="status" aria-live="polite">
        <div className="ac-project-meta-left">
          <span className="ac-card-progress-dot" aria-hidden="true" />
          <span className="ac-card-progress-eta">{etaLabel}</span>
          {createdAtLabel && (
            <>
              <span className="ac-project-meta-sep" aria-hidden="true">·</span>
              <span className="ac-project-meta-time">{createdAtLabel}</span>
            </>
          )}
        </div>
        <span
          className="visually-hidden"
          role="progressbar"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={percentValue ?? undefined}
          aria-label={labelText}
        />
        <button
          type="button"
          className="ac-card-progress-cancel"
          disabled={stopping}
          onClick={handleStop}
        >
          {t('取消')}
        </button>
      </div>
    )
  }

  return (
    <div className="ac-card-progress" role="status" aria-live="polite">
      <div className="ac-card-progress-head">
        <span className="ac-card-progress-stage">
          <span className="ac-card-progress-dot" aria-hidden="true" />
          <span className="ac-card-progress-label">{labelText}</span>
        </span>
        <span className="ac-card-progress-pct ac-mono">
          {percentValue !== null ? `${percentValue}%` : '…'}
        </span>
      </div>
      <div
        className={`ac-card-progress-track${isIndeterminate ? ' is-indeterminate' : ''}`}
        role="progressbar"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={percentValue ?? undefined}
        aria-label={labelText}
      >
        <div
          className="ac-card-progress-fill"
          style={percentValue !== null ? { width: `${Math.max(4, percentValue)}%` } : undefined}
        />
      </div>
      <div className="ac-card-progress-meta">
        <span className="ac-card-progress-eta">{etaLabel}</span>
        <button
          type="button"
          className="ac-card-progress-stop"
          disabled={stopping}
          onClick={handleStop}
        >
          {t('停止')}
        </button>
      </div>
    </div>
  )
}

export default ProjectCardProgress
