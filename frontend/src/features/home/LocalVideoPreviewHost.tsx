import { useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { getLocale, t } from '../../i18n'
import { acToast } from '../../ui'
import { studioApi, exportPoster } from '../studio/api'
import { isZhLocale } from '../studio/platformRegistry'
import CompletionScreeningModal from '../share/CompletionScreeningModal'
import type { ScreeningClipItem } from '../share/shareApi'
import {
  trackStudioLocalPreviewCompleted,
  trackStudioLocalPreviewSetupClicked,
  trackStudioLocalPreviewStarted,
} from '../../analytics/studio'
import './LocalVideoPreview.css'

export type LocalPreviewTriggerSource = 'setup_modal' | 'import_blocked_card' | 'welcome_drop'

/**
 * Derive default target platform and output language for zero-key local preview.
 * Only zh / zh-TW locales route to domestic platforms (`xiaohongshu`); all other
 * locales (en, ru, fr, es, pt, de, ja, ko, id, vi, th, ar, hi, tr, ...) route to
 * international `youtube_shorts` and default output language to `'source'` (follow video).
 */
export function resolveLocalPreviewDefaults(locale?: string | null): {
  platform: 'xiaohongshu' | 'youtube_shorts'
  language: 'source'
} {
  return {
    platform: isZhLocale(locale) ? 'xiaohongshu' : 'youtube_shorts',
    language: 'source',
  }
}

export interface LocalVideoPreviewController {
  busy: boolean
  percent: number
  error: string | null
  activeFile: File | null
  pickAndRun: (source?: LocalPreviewTriggerSource) => void
  runWithFile: (file: File, source?: LocalPreviewTriggerSource, subtitleFile?: File | null) => void
  renderHost: () => JSX.Element
}

export function useLocalVideoPreview(opts: {
  templateId: string
  templateName: string
  onProjectCreated: () => void
  onSetupApiKey: () => void
}): LocalVideoPreviewController {
  useTranslation()
  const { templateId, templateName, onProjectCreated, onSetupApiKey } = opts
  const [busy, setBusy] = useState(false)
  const [percent, setPercent] = useState(0)
  const [error, setError] = useState<string | null>(null)
  const [activeFile, setActiveFile] = useState<File | null>(null)
  const [screeningOpen, setScreeningOpen] = useState(false)
  const [previewClip, setPreviewClip] = useState<ScreeningClipItem | null>(null)
  const [previewTitle, setPreviewTitle] = useState('')
  const [previewElapsedSec, setPreviewElapsedSec] = useState<number | undefined>(undefined)
  const [subtitleMode, setSubtitleMode] = useState<'provided' | 'local_asr' | 'none'>('none')
  const fileInputRef = useRef<HTMLInputElement | null>(null)
  const pendingSourceRef = useRef<LocalPreviewTriggerSource>('setup_modal')
  const pollTimerRef = useRef<number | null>(null)
  const mountedRef = useRef(true)

  const stopPolling = useCallback(() => {
    if (pollTimerRef.current !== null) {
      window.clearInterval(pollTimerRef.current)
      pollTimerRef.current = null
    }
  }, [])

  useEffect(() => {
    mountedRef.current = true
    return () => {
      mountedRef.current = false
      stopPolling()
    }
  }, [stopPolling])

  const runWithFile = useCallback(async (
    file: File,
    source: LocalPreviewTriggerSource = 'import_blocked_card',
    subtitleFile?: File | null,
  ) => {
    if (busy) return
    setActiveFile(file)
    setBusy(true)
    setPercent(8)
    setError(null)
    const startedAt = Date.now()
    const { platform, language } = resolveLocalPreviewDefaults(getLocale())

    trackStudioLocalPreviewStarted({
      template_id: templateId,
      source,
      has_subtitle_file: Boolean(subtitleFile),
    })

    try {
      const started = await studioApi.startLocalPreview({
        file,
        subtitleFile,
        template_id: templateId,
        platform,
        aspect: 'auto',
        language,
        max_duration_sec: 30,
      })
      if (!mountedRef.current) return
      const {
        project_id: projectId,
        job_id: jobId,
        template_id: resolvedTemplate,
        fallback_used: fallbackUsed,
        subtitle_mode: subMode,
        duration_sec: durationSec,
        title,
      } = started
      setPreviewTitle(title || file.name)
      setSubtitleMode(subMode)
      setPercent(24)

      const finishWithJob = (job: Parameters<typeof exportPoster>[1] & { result?: { duration?: number } }) => {
        stopPolling()
        if (!mountedRef.current) return
        const elapsedMs = Math.max(0, Date.now() - startedAt)
        const finalDur = job.result?.duration || durationSec || 30
        setBusy(false)
        setPercent(100)
        setPreviewElapsedSec(elapsedMs / 1000)
        setPreviewClip({
          id: jobId,
          index: 1,
          title: title || file.name,
          startSec: 0,
          endSec: finalDur,
          durationSec: finalDur,
          videoUrl: studioApi.video(projectId, jobId),
          coverUrl: exportPoster(projectId, job),
          templateId: resolvedTemplate,
          recommended: true,
        })
        setScreeningOpen(true)
        trackStudioLocalPreviewCompleted({
          outcome: 'completed',
          template_id: resolvedTemplate,
          subtitle_mode: subMode,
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
        setError(message)
        acToast.error(message)
        trackStudioLocalPreviewCompleted({
          outcome: 'failed',
          template_id: resolvedTemplate,
          subtitle_mode: subMode,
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
            failWith(job.error || t('local_preview.failed'), 'frame_extract_failed')
          }
        } catch {
          // Keep polling on transient network hiccup until timeout cap.
        }
      }

      await pollOnce()
      if (!mountedRef.current || pollTimerRef.current !== null) return
      pollTimerRef.current = window.setInterval(() => {
        if (Date.now() - startedAt > 180_000) {
          failWith(t('local_preview.timeout'), 'timeout')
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
          : (errObj?.message || t('local_preview.failed'))
      const errCode = (typeof rawDetail === 'object' && rawDetail?.error_code) || 'unexpected'
      setBusy(false)
      setPercent(0)
      setError(detailMsg)
      acToast.error(detailMsg)
      trackStudioLocalPreviewCompleted({
        outcome: 'failed',
        template_id: templateId,
        subtitle_mode: 'none',
        fallback_used: false,
        duration_ms: Math.max(0, Date.now() - startedAt),
        error_code: errCode,
      })
    }
  }, [busy, onProjectCreated, stopPolling, templateId])

  const pickAndRun = useCallback((source: LocalPreviewTriggerSource = 'setup_modal') => {
    pendingSourceRef.current = source
    fileInputRef.current?.click()
  }, [])

  const renderHost = () => (
    <>
      <input
        ref={fileInputRef}
        type="file"
        accept="video/mp4,video/quicktime,video/x-matroska,video/webm,.mp4,.mov,.mkv,.webm,.m4v"
        style={{ display: 'none' }}
        data-testid="local-preview-file-input"
        onChange={e => {
          const picked = e.target.files?.[0]
          e.target.value = ''
          if (picked) void runWithFile(picked, pendingSourceRef.current)
        }}
      />

      {busy ? (
        <div className="v4-local-preview-card" role="status" data-testid="local-preview-progress-card">
          <div className="v4-local-preview-card__head">
            <span className="v4-local-preview-card__title">
              <span className="v4-local-preview-card__dot" aria-hidden="true" />
              {t('local_preview.rendering_progress', { style: templateName, percent })}
            </span>
            {activeFile ? (
              <span className="v4-local-preview-card__file" title={activeFile.name}>
                {activeFile.name}
              </span>
            ) : null}
          </div>
          <div className="v4-local-preview-progress" role="progressbar" aria-valuenow={percent} aria-valuemin={0} aria-valuemax={100}>
            <div className="v4-local-preview-progress__track">
              <div className="v4-local-preview-progress__fill" style={{ width: `${percent}%` }} />
            </div>
            <span className="v4-local-preview-progress__pct">{percent}%</span>
          </div>
        </div>
      ) : null}

      {error && !busy ? (
        <div className="v4-local-preview-card" role="alert" data-testid="local-preview-error-card">
          <div className="v4-local-preview-error">{error}</div>
          <div className="v4-local-preview-card__actions">
            <button
              type="button"
              className="v4-local-preview-cta"
              onClick={() => pickAndRun('import_blocked_card')}
            >
              {t('local_preview.retry_pick_video')}
            </button>
            <button
              type="button"
              className="v4-local-preview-secondary"
              onClick={onSetupApiKey}
            >
              {t('local_preview.setup_key_secondary')}
            </button>
          </div>
        </div>
      ) : null}

      {screeningOpen && previewClip ? (
        <CompletionScreeningModal
          open={screeningOpen}
          onClose={() => setScreeningOpen(false)}
          sourceName={previewTitle}
          sourceDurationSec={previewClip.durationSec}
          elapsedSec={previewElapsedSec}
          clips={[previewClip]}
          localPreview={{ subtitleMode }}
          onSetupApiKey={() => {
            trackStudioLocalPreviewSetupClicked({
              template_id: previewClip.templateId || templateId,
              source: 'screening_modal',
            })
            setScreeningOpen(false)
            onSetupApiKey()
          }}
        />
      ) : null}
    </>
  )

  return {
    busy,
    percent,
    error,
    activeFile,
    pickAndRun,
    runWithFile,
    renderHost,
  }
}
