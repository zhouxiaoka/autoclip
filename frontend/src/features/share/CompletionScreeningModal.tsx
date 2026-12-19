import { useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { getLocale, t } from '../../i18n'
import { acToast } from '../../ui'
import { trackShareCardExported } from '../../analytics/studio'
import {
  buildCommentToolNote,
  buildMonochromeWaveformBars,
  formatTimecode,
  type ScreeningClipItem,
} from './shareApi'
import OpticalShareCardModal from './OpticalShareCardModal'
import './quietLuxuryShare.css'

export interface CompletionScreeningModalProps {
  open: boolean
  onClose: () => void
  sourceName: string
  sourceDurationSec: number
  elapsedSec?: number
  clips: ScreeningClipItem[]
  localPreview?: { subtitleMode: 'provided' | 'local_asr' | 'none' }
  onSetupApiKey?: () => void
  onPublishOrExport?: (clip: ScreeningClipItem) => void
  onOpenFolder?: (clip: ScreeningClipItem) => void
}

export default function CompletionScreeningModal({
  open,
  onClose,
  sourceName,
  sourceDurationSec,
  elapsedSec,
  clips,
  localPreview,
  onSetupApiKey,
  onPublishOrExport,
  onOpenFolder,
}: CompletionScreeningModalProps) {
  useTranslation()
  const [activeId, setActiveId] = useState<string>(() => clips[0]?.id || '')
  const [playing, setPlaying] = useState(false)
  const [isLandscape, setIsLandscape] = useState(false)
  const [shareCardOpen, setShareCardOpen] = useState(false)
  const videoRef = useRef<HTMLVideoElement | null>(null)

  useEffect(() => {
    if (!open) return
    if (!clips.some(c => c.id === activeId)) {
      setActiveId(clips[0]?.id || '')
    }
    setPlaying(false)
    setIsLandscape(false)
  }, [open, clips, activeId])

  useEffect(() => {
    if (!open || shareCardOpen) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open, shareCardOpen, onClose])

  const activeClip = useMemo(
    () => clips.find(c => c.id === activeId) || clips[0] || null,
    [clips, activeId],
  )
  const waveformBars = useMemo(
    () => buildMonochromeWaveformBars(`${sourceName}:${sourceDurationSec}`, 56),
    [sourceName, sourceDurationSec],
  )

  if (!open || !activeClip) return null

  const totalDur = Math.max(sourceDurationSec || 0, activeClip.endSec || activeClip.durationSec || 1)
  const startRatio = Math.max(0, Math.min(1, activeClip.startSec / totalDur))
  const endRatio = Math.max(startRatio + 0.04, Math.min(1, activeClip.endSec / totalDur))
  const sourceMins = Math.max(1, Math.round(totalDur / 60))

  const togglePlay = () => {
    const vid = videoRef.current
    if (!vid) return
    if (vid.paused) {
      void vid.play().then(() => setPlaying(true)).catch(() => setPlaying(false))
    } else {
      vid.pause()
      setPlaying(false)
    }
  }

  const handleCopyToolNote = async () => {
    const note = buildCommentToolNote(getLocale())
    try {
      await navigator.clipboard.writeText(note)
      trackShareCardExported({ kind: 'comment_copy', with_return_qr: false, template_id: activeClip?.templateId })
      acToast.success(t('share.v4.tool_note_copied'))
    } catch {
      acToast.error(t('share.v4.copy_failed'))
    }
  }

  const elapsedLabel =
    typeof elapsedSec === 'number' && elapsedSec > 0
      ? t('share.v4.meta_with_elapsed', {
          mins: Math.floor(elapsedSec / 60),
          secs: Math.round(elapsedSec % 60),
        })
      : t('share.v4.meta_local_clean')

  return (
    <>
      <div
        className="ac-dialog-backdrop"
        onClick={(e) => {
          if (e.target === e.currentTarget) onClose()
        }}
      >
        <div
          className="ac-dialog v4-share-dialog"
          role="dialog"
          aria-modal="true"
          aria-label={t('share.v4.screening_aria')}
        >
          <div className="v4-share-head">
            <div className="v4-share-head__left">
              <span className="v4-brand-serif">AutoClip</span>
              <span className="v4-share-divider" aria-hidden="true" />
              <span className="v4-share-source-name" title={sourceName}>{sourceName}</span>
            </div>
            <div className="v4-share-head__right">
              <span className="v4-share-meta-caption">{elapsedLabel}</span>
              <button
                type="button"
                className="v4-icon-close"
                aria-label={t('share.v4.close')}
                onClick={onClose}
              >
                ×
              </button>
            </div>
          </div>

          <div className="v4-share-body">
            <div className="v4-screening-grid">
              <div className="v4-optical-stage">
                <div className="v4-optical-frame">
                  <div className="v4-optical-frame__viewport">
                    <video
                      key={activeClip.id}
                      ref={videoRef}
                      className={`v4-optical-frame__video${isLandscape ? ' v4-optical-frame__video--landscape' : ''}`}
                      src={activeClip.videoUrl}
                      poster={activeClip.coverUrl}
                      playsInline
                      preload="metadata"
                      crossOrigin="anonymous"
                      onLoadedMetadata={(e) => setIsLandscape(e.currentTarget.videoWidth > e.currentTarget.videoHeight)}
                      onPlay={() => setPlaying(true)}
                      onPause={() => setPlaying(false)}
                      onEnded={() => setPlaying(false)}
                    />
                    <span className="v4-duration-pill">
                      {formatTimecode(activeClip.durationSec)}
                    </span>
                    <button
                      type="button"
                      className="v4-play-overlay"
                      aria-label={playing ? t('share.v4.pause') : t('share.v4.play')}
                      onClick={togglePlay}
                    >
                      {!playing && (
                        <span className="v4-play-circle" aria-hidden="true">
                          ▶
                        </span>
                      )}
                    </button>
                  </div>
                </div>
              </div>

              <div className="v4-screening-info">
                <div>
                  <div className="v4-status-eyebrow">
                    <span className="v4-status-dot" aria-hidden="true" />
                    <span>{t('share.v4.ready_badge')}</span>
                  </div>
                  <h2 className="v4-headline" style={{ marginTop: 8 }}>
                    {localPreview
                      ? t('local_preview.screening_headline', { seconds: Math.max(1, Math.round(totalDur)) })
                      : t('share.v4.screening_headline', {
                          minutes: sourceMins,
                          count: clips.length,
                        })}
                  </h2>
                  <p className="v4-subtitle" style={{ marginTop: 8 }}>
                    {t('share.v4.screening_subtitle')}
                  </p>
                </div>

                {/* Pure monochrome graphite waveform locator */}
                <div className="v4-waveform-card">
                  <div className="v4-waveform-head">
                    <span>
                      {t('share.v4.waveform_locator', {
                        index: String(activeClip.index).padStart(2, '0'),
                        range: `${formatTimecode(activeClip.startSec)} — ${formatTimecode(activeClip.endSec)}`,
                      })}
                    </span>
                    <span className="v4-waveform-mono">
                      00:00 — {formatTimecode(totalDur)}
                    </span>
                  </div>
                  <div className="v4-waveform-bars" aria-hidden="true">
                    {waveformBars.map((heightRatio, idx) => {
                      const pos = idx / waveformBars.length
                      const active = pos >= startRatio && pos <= endRatio
                      return (
                        <span
                          key={idx}
                          className={`v4-waveform-bar${active ? ' v4-waveform-bar--active' : ''}`}
                          style={{ height: `${Math.round(heightRatio * 100)}%` }}
                        />
                      )
                    })}
                  </div>
                </div>

                {localPreview?.subtitleMode === 'none' ? (
                  <p className="v4-local-preview-sub-note" data-testid="local-preview-no-subtitle-note">
                    {t('local_preview.no_subtitle_note')}
                  </p>
                ) : null}

                {/* Adaptive Clip Catalog: hidden when N === 1 so single-clip layout stays poised */}
                {clips.length >= 2 && (
                  <div className="v4-clip-list-wrap">
                    <div className="v4-clip-list-label">
                      {t('share.v4.clip_list_title', { count: clips.length })}
                    </div>
                    <div className="v4-clip-list" role="listbox" aria-label={t('share.v4.clip_list_aria')}>
                      {clips.map((clip) => {
                        const isActive = clip.id === activeClip.id
                        return (
                          <button
                            key={clip.id}
                            type="button"
                            role="option"
                            aria-selected={isActive}
                            className={`v4-clip-row${isActive ? ' v4-clip-row--active' : ''}`}
                            onClick={() => {
                              setPlaying(false)
                              setActiveId(clip.id)
                            }}
                          >
                            <div className="v4-clip-row__left">
                              {clip.coverUrl ? (
                                <img className="v4-clip-thumb" src={clip.coverUrl} alt="" />
                              ) : (
                                <div className="v4-clip-thumb" aria-hidden="true" />
                              )}
                              <div className="v4-clip-row__text">
                                <span className="v4-clip-row__title">
                                  {String(clip.index).padStart(2, '0')} · {clip.title}
                                </span>
                                <span className="v4-clip-row__meta">
                                  {formatTimecode(clip.startSec)} — {formatTimecode(clip.endSec)} · {formatTimecode(clip.durationSec)}
                                  {clip.recommended ? ` · ${t('share.v4.recommended_pick')}` : ''}
                                </span>
                              </div>
                            </div>
                            <span className="v4-clip-row__pill">
                              {isActive ? t('share.v4.previewing') : t('share.v4.switch_preview')}
                            </span>
                          </button>
                        )
                      })}
                    </div>
                  </div>
                )}

                <div className="v4-actions-row">
                  {onPublishOrExport && (
                    <button
                      type="button"
                      className="v4-btn-primary"
                      onClick={() => onPublishOrExport(activeClip)}
                    >
                      {t('share.v4.publish_or_export')}
                    </button>
                  )}
                  <button
                    type="button"
                    className="v4-btn-secondary"
                    onClick={() => setShareCardOpen(true)}
                  >
                    {t('share.v4.generate_share_card')}
                  </button>
                  <button
                    type="button"
                    className="v4-btn-ghost"
                    onClick={() => void handleCopyToolNote()}
                  >
                    {t('share.v4.copy_tool_note')}
                  </button>
                  {onOpenFolder && (
                    <button
                      type="button"
                      className="v4-btn-ghost"
                      onClick={() => onOpenFolder(activeClip)}
                    >
                      {t('share.v4.open_folder')}
                    </button>
                  )}
                </div>

                {localPreview && onSetupApiKey ? (
                  <div className="v4-trial-convert-bar" data-testid="local-preview-convert-bar">
                    <span className="v4-trial-convert-bar__text">
                      {t('local_preview.screening_convert_prompt')}
                    </span>
                    <button
                      type="button"
                      className="v4-btn-primary v4-trial-convert-bar__cta"
                      data-testid="local-preview-setup-btn"
                      onClick={onSetupApiKey}
                    >
                      {t('local_preview.screening_convert_cta')}
                    </button>
                  </div>
                ) : null}
              </div>
            </div>
          </div>
        </div>
      </div>

      <OpticalShareCardModal
        open={shareCardOpen}
        onClose={() => setShareCardOpen(false)}
        clip={activeClip}
        sourceName={sourceName}
        sourceDurationSec={totalDur}
      />
    </>
  )
}
