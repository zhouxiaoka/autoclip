import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { getLocale, t } from '../../i18n'
import { acToast } from '../../ui'
import { studioApi, exportPoster } from '../studio/api'
import CompletionScreeningModal from '../share/CompletionScreeningModal'
import type { ScreeningClipItem } from '../share/shareApi'
import {
  trackStudioTrialClipCompleted,
  trackStudioTrialClipSetupClicked,
  trackStudioTrialClipStarted,
} from '../../analytics/studio'
import './ZeroKeyTrialBar.css'

export interface ZeroKeyTrialBarProps {
  templateId: string
  templateName: string
  setupNeeded: boolean
  onProjectCreated: () => void
  onSetupApiKey: () => void
}

export default function ZeroKeyTrialBar({
  templateId,
  templateName,
  setupNeeded,
  onProjectCreated,
  onSetupApiKey,
}: ZeroKeyTrialBarProps) {
  useTranslation()
  const [busy, setBusy] = useState(false)
  const [percent, setPercent] = useState(0)
  const [errorMsg, setErrorMsg] = useState<string | null>(null)
  const [screeningOpen, setScreeningOpen] = useState(false)
  const [trialClip, setTrialClip] = useState<ScreeningClipItem | null>(null)
  const [trialTitle, setTrialTitle] = useState('')
  const [trialElapsedSec, setTrialElapsedSec] = useState<number | undefined>(undefined)
  const pollTimerRef = useRef<number | null>(null)
  const mountedRef = useRef(true)

  useEffect(() => {
    mountedRef.current = true
    return () => {
      mountedRef.current = false
      if (pollTimerRef.current !== null) {
        window.clearInterval(pollTimerRef.current)
        pollTimerRef.current = null
      }
    }
  }, [])

  const stopPolling = () => {
    if (pollTimerRef.current !== null) {
      window.clearInterval(pollTimerRef.current)
      pollTimerRef.current = null
    }
  }

  const handleStartTrial = async () => {
    if (busy) return
    setBusy(true)
    setPercent(8)
    setErrorMsg(null)
    const startedAt = Date.now()
    const locale = getLocale()
    const language = locale.toLowerCase().startsWith('en') ? 'en' : 'zh'
    const platform = language === 'zh' ? 'xiaohongshu' : 'youtube_shorts'
    trackStudioTrialClipStarted({
      template_id: templateId,
      setup_needed: setupNeeded,
    })

    try {
      const started = await studioApi.startTrialClip({
        template_id: templateId,
        platform,
        language,
        aspect: 'portrait',
      })
      if (!mountedRef.current) return
      const { project_id: projectId, job_id: jobId, template_id: resolvedTemplate, fallback_used: fallbackUsed } = started
      setTrialTitle(started.title || 'Sam Altman · 15s Demo')
      setPercent(22)

      const finishWithJob = (job: { job_id: string; status: string; percent?: number; error?: string; result?: { duration?: number } } & Parameters<typeof exportPoster>[1]) => {
        stopPolling()
        if (!mountedRef.current) return
        const elapsedMs = Math.max(0, Date.now() - startedAt)
        setBusy(false)
        setPercent(100)
        setTrialElapsedSec(elapsedMs / 1000)
        const durationSec = job.result?.duration || started.duration_sec || 15.67
        setTrialClip({
          id: jobId,
          index: 1,
          title: started.title || 'Sam Altman · 15s Demo',
          startSec: 0,
          endSec: durationSec,
          durationSec,
          videoUrl: studioApi.video(projectId, jobId),
          coverUrl: exportPoster(projectId, job),
          templateId: resolvedTemplate,
          recommended: true,
        })
        setScreeningOpen(true)
        trackStudioTrialClipCompleted({
          outcome: 'completed',
          template_id: resolvedTemplate,
          fallback_used: Boolean(fallbackUsed),
          duration_ms: elapsedMs,
        })
        onProjectCreated()
      }

      const failWith = (message: string, errorCode = 'frame_extract_failed') => {
        stopPolling()
        if (!mountedRef.current) return
        setBusy(false)
        setPercent(0)
        setErrorMsg(message)
        acToast.error(message)
        trackStudioTrialClipCompleted({
          outcome: 'failed',
          template_id: resolvedTemplate,
          fallback_used: Boolean(fallbackUsed),
          duration_ms: Math.max(0, Date.now() - startedAt),
          error_code: errorCode,
        })
      }

      const pollOnce = async () => {
        try {
          const ws = await studioApi.get(projectId)
          if (!mountedRef.current) return
          const job = (ws.jobs || []).find(j => j.job_id === jobId)
          if (!job) return
          if (typeof job.percent === 'number' && job.percent > 0) {
            setPercent(prev => Math.max(prev, Math.min(96, job.percent)))
          }
          if (job.status === 'completed') {
            finishWithJob(job)
          } else if (job.status === 'failed') {
            failWith(job.error || t('trial_clip.failed'), 'frame_extract_failed')
          }
        } catch {
          // Transient poll hiccup: keep polling until timeout cap.
        }
      }

      await pollOnce()
      if (!mountedRef.current || pollTimerRef.current !== null) return
      pollTimerRef.current = window.setInterval(() => {
        if (Date.now() - startedAt > 120_000) {
          failWith(t('trial_clip.timeout'), 'timeout')
          return
        }
        void pollOnce()
      }, 800)
    } catch (err: unknown) {
      if (!mountedRef.current) return
      const errObj = err as { response?: { data?: { detail?: string | { detail?: string; error_code?: string } } }; message?: string }
      const rawDetail = errObj?.response?.data?.detail
      const detailMsg = typeof rawDetail === 'string'
        ? rawDetail
        : typeof rawDetail?.detail === 'string'
          ? rawDetail.detail
          : (errObj?.message || t('trial_clip.failed'))
      const errCode = (typeof rawDetail === 'object' && rawDetail?.error_code) || 'unexpected'
      setBusy(false)
      setPercent(0)
      setErrorMsg(detailMsg)
      acToast.error(detailMsg)
      trackStudioTrialClipCompleted({
        outcome: 'failed',
        template_id: templateId,
        fallback_used: false,
        duration_ms: Math.max(0, Date.now() - startedAt),
        error_code: errCode,
      })
    }
  }

  return (
    <>
      <div className="v4-trial-bar" data-testid="zero-key-trial-bar">
        <div className="v4-trial-bar__left">
          <span className="v4-trial-bar__dot" aria-hidden="true" />
          <span className="v4-trial-bar__prompt">
            {busy
              ? t('trial_clip.rendering_progress', { percent, style: templateName })
              : t('trial_clip.home_prompt')}
          </span>
        </div>

        <div className="v4-trial-bar__right">
          {busy ? (
            <div className="v4-trial-bar__progress" role="progressbar" aria-valuenow={percent} aria-valuemin={0} aria-valuemax={100}>
              <div className="v4-trial-bar__progress-fill" style={{ width: `${percent}%` }} />
            </div>
          ) : (
            <button
              type="button"
              className="v4-trial-bar__cta"
              data-testid="zero-key-trial-btn"
              onClick={() => void handleStartTrial()}
            >
              <span>{t('trial_clip.cta_with_style', { style: templateName })}</span>
            </button>
          )}
        </div>
      </div>

      {errorMsg && !busy ? (
        <div className="v4-trial-bar__error" role="alert">
          {errorMsg}
        </div>
      ) : null}

      {screeningOpen && trialClip ? (
        <CompletionScreeningModal
          open={screeningOpen}
          onClose={() => setScreeningOpen(false)}
          sourceName={trialTitle}
          sourceDurationSec={trialClip.durationSec}
          elapsedSec={trialElapsedSec}
          clips={[trialClip]}
          isTrialClip
          onSetupApiKey={() => {
            trackStudioTrialClipSetupClicked({
              template_id: trialClip.templateId || templateId,
              source: 'screening_modal',
            })
            setScreeningOpen(false)
            onSetupApiKey()
          }}
        />
      ) : null}
    </>
  )
}
