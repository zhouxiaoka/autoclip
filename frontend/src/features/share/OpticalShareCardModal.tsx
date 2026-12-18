import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { getLocale, t } from '../../i18n'
import { acToast } from '../../ui'
import { trackShareCardExported } from '../../analytics/studio'
import {
  buildCommentToolNote,
  fetchShareQrDataUrl,
  formatTimecode,
  type ScreeningClipItem,
} from './shareApi'
import {
  copyPngBlobToClipboard,
  downloadPngBlob,
  renderOpticalShareCardPng,
} from './opticalCanvas'
import './quietLuxuryShare.css'

export interface OpticalShareCardModalProps {
  open: boolean
  onClose: () => void
  clip: ScreeningClipItem
  sourceName: string
  sourceDurationSec: number
}

export default function OpticalShareCardModal({
  open,
  onClose,
  clip,
  sourceName,
  sourceDurationSec,
}: OpticalShareCardModalProps) {
  useTranslation()
  const [showQr, setShowQr] = useState(true)
  const [qrDataUrl, setQrDataUrl] = useState<string>('')
  const [busy, setBusy] = useState<'png' | 'copy' | null>(null)
  const videoRef = useRef<HTMLVideoElement | null>(null)
  const imgRef = useRef<HTMLImageElement | null>(null)

  useEffect(() => {
    if (!open) return
    let live = true
    void fetchShareQrDataUrl(clip.templateId, 'clip_card').then((url) => {
      if (live) setQrDataUrl(url)
    })
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', onKey)
    return () => {
      live = false
      window.removeEventListener('keydown', onKey)
    }
  }, [open, clip.templateId, onClose])

  if (!open) return null

  const sourceMins = Math.max(1, Math.round((sourceDurationSec || clip.durationSec || 60) / 60))
  const subtitle = t('share.v4.card_subtitle', { minutes: sourceMins })

  const renderCardBlob = async () => {
    const frameSource =
      videoRef.current && videoRef.current.videoWidth > 0
        ? videoRef.current
        : imgRef.current && imgRef.current.naturalWidth > 0
          ? imgRef.current
          : null
    return renderOpticalShareCardPng({
      cutIndex: clip.index,
      startSec: clip.startSec,
      endSec: clip.endSec,
      durationSec: clip.durationSec,
      title: clip.title || sourceName,
      subtitle,
      frameSource,
      showQr,
      qrDataUrl: showQr ? qrDataUrl : null,
      qrHint: t('share.v4.qr_hint'),
    })
  }

  const handleSavePng = async () => {
    setBusy('png')
    try {
      const blob = await renderCardBlob()
      downloadPngBlob(blob, `autoclip-cut-${String(clip.index).padStart(2, '0')}.png`)
      trackShareCardExported({ kind: 'clip_card_png', with_return_qr: showQr, template_id: clip.templateId })
      acToast.success(t('share.v4.card_saved'))
    } catch {
      acToast.error(t('share.v4.export_failed'))
    } finally {
      setBusy(null)
    }
  }

  const handleCopyImage = async () => {
    setBusy('copy')
    try {
      const blob = await renderCardBlob()
      const copied = await copyPngBlobToClipboard(blob)
      trackShareCardExported({ kind: 'clip_card_png', with_return_qr: showQr, template_id: clip.templateId })
      if (copied) {
        acToast.success(t('share.v4.image_copied'))
      } else {
        downloadPngBlob(blob, `autoclip-cut-${String(clip.index).padStart(2, '0')}.png`)
        acToast.info(t('share.v4.clipboard_fallback_saved'))
      }
    } catch {
      acToast.error(t('share.v4.copy_failed'))
    } finally {
      setBusy(null)
    }
  }

  const handleCopyNote = async () => {
    try {
      await navigator.clipboard.writeText(buildCommentToolNote(getLocale()))
      trackShareCardExported({ kind: 'comment_copy', with_return_qr: false, template_id: clip.templateId })
      acToast.success(t('share.v4.tool_note_copied'))
    } catch {
      acToast.error(t('share.v4.copy_failed'))
    }
  }

  return (
    <div
      className="ac-dialog-backdrop"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose()
      }}
    >
      <div
        className="ac-dialog v4-share-dialog v4-share-dialog--compact"
        role="dialog"
        aria-modal="true"
        aria-label={t('share.v4.card_modal_title')}
      >
        <div className="v4-share-head">
          <div className="v4-share-head__left">
            <span className="v4-brand-serif">AutoClip</span>
            <span className="v4-share-divider" aria-hidden="true" />
            <span className="v4-share-source-name">{t('share.v4.card_modal_title')}</span>
          </div>
          <button
            type="button"
            className="v4-icon-close"
            aria-label={t('share.v4.close')}
            onClick={onClose}
          >
            ×
          </button>
        </div>

        <div className="v4-share-body">
          <div className="v4-card-stage">
            {/* 1:1 V4 Optical Mounted Single Card */}
            <div className="v4-optical-card">
              <div className="v4-optical-card__top">
                <span>
                  CUT {String(clip.index).padStart(2, '0')} · {formatTimecode(clip.startSec)} — {formatTimecode(clip.endSec)}
                </span>
                <span>{formatTimecode(clip.durationSec)}</span>
              </div>
              <div className="v4-optical-card__media">
                {clip.videoUrl ? (
                  <video
                    ref={videoRef}
                    src={clip.videoUrl}
                    poster={clip.coverUrl}
                    muted
                    playsInline
                    preload="auto"
                    crossOrigin="anonymous"
                  />
                ) : clip.coverUrl ? (
                  <img ref={imgRef} src={clip.coverUrl} alt={clip.title} crossOrigin="anonymous" />
                ) : null}
              </div>
              <div className="v4-optical-card__foot">
                <div style={{ minWidth: 0 }}>
                  <div className="v4-optical-card__title">{clip.title || sourceName}</div>
                  <div className="v4-optical-card__sub">{subtitle}</div>
                </div>
                <div className="v4-optical-card__sig">
                  <span className="v4-brand-serif" style={{ fontSize: 15 }}>AutoClip</span>
                  {showQr && qrDataUrl && (
                    <img
                      className="v4-micro-qr"
                      src={qrDataUrl}
                      alt={t('share.v4.qr_alt')}
                    />
                  )}
                </div>
              </div>
            </div>

            {/* Optional 8mm graphite micro-QR toggle (ON by default, 1-click hide) */}
            <label className="v4-toggle-row">
              <span>{t('share.v4.toggle_qr_label')}</span>
              <input
                type="checkbox"
                checked={showQr}
                onChange={(e) => setShowQr(e.target.checked)}
              />
            </label>

            <div className="v4-actions-row" style={{ justifyContent: 'center' }}>
              <button
                type="button"
                className="v4-btn-primary"
                disabled={busy !== null}
                onClick={() => void handleSavePng()}
              >
                {busy === 'png' ? t('share.v4.exporting') : t('share.v4.save_hd_png')}
              </button>
              <button
                type="button"
                className="v4-btn-secondary"
                disabled={busy !== null}
                onClick={() => void handleCopyImage()}
              >
                {busy === 'copy' ? t('share.v4.exporting') : t('share.v4.copy_image')}
              </button>
              <button
                type="button"
                className="v4-btn-ghost"
                onClick={() => void handleCopyNote()}
              >
                {t('share.v4.copy_tool_note')}
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}
