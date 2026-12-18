import { useCallback, useEffect, useRef, useState, type MouseEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { getLocale, t } from '../../i18n'
import { Icon, acToast } from '../../ui'
import { isBuiltinTemplate } from './editingStyle'
import { COPY } from './editingStyleCatalogUtils'
import { posterForTemplate } from './editingStyleMedia'
import { exportStylePackUrl, resolveLocalizedCopy, type TemplateCatalogItem } from './templateCatalogClient'
import './ShareStyleStageModal.css'

export type ShareBackdropTheme = 'darkroom' | 'warm-paper' | 'aurora'

function resolveAccentPalette(item: TemplateCatalogItem): [string, string, string] {
  const accent = String(
    item.user_vars?.accent_color
      || item.variables?.find(v => v.key === 'accent_color')?.default
      || '#FFE548',
  ).toUpperCase()
  return [accent, '#3F3F46', '#F4F4F5']
}

export default function ShareStyleStageModal({
  open,
  item,
  onClose,
}: {
  open: boolean
  item: TemplateCatalogItem | null
  onClose: () => void
}) {
  useTranslation()
  const locale = getLocale()
  const [backdrop, setBackdrop] = useState<ShareBackdropTheme>('darkroom')
  const [tilt, setTilt] = useState<{ rx: number; ry: number }>({ rx: 0, ry: 0 })
  const [copied, setCopied] = useState(false)
  const [savingPoster, setSavingPoster] = useState(false)
  const copiedTimer = useRef<number | null>(null)

  useEffect(() => {
    if (!open) return
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [open, onClose])

  useEffect(() => () => {
    if (copiedTimer.current) window.clearTimeout(copiedTimer.current)
  }, [])

  const handleCardMove = useCallback((event: MouseEvent<HTMLDivElement>) => {
    const rect = event.currentTarget.getBoundingClientRect()
    if (!rect.width || !rect.height) return
    const nx = (event.clientX - rect.left) / rect.width - 0.5
    const ny = (event.clientY - rect.top) / rect.height - 0.5
    setTilt({ rx: Number((-ny * 10).toFixed(2)), ry: Number((nx * 12).toFixed(2)) })
  }, [])

  const resetTilt = useCallback(() => setTilt({ rx: 0, ry: 0 }), [])

  if (!open || !item) return null

  const styleName = isBuiltinTemplate(item.id)
    ? t(COPY[item.id].name)
    : resolveLocalizedCopy(item.name, locale, item.id)
  const posterUrl = posterForTemplate(item.id, item)
  const palette = resolveAccentPalette(item)
  const packUrl = exportStylePackUrl(item.id)

  const handleCopyCode = async () => {
    const shareCode = `AutoClip Style · ${styleName} · #${item.id}`
    try {
      await navigator.clipboard.writeText(shareCode)
      setCopied(true)
      acToast.success(t('style_share.copied_toast'))
      if (copiedTimer.current) window.clearTimeout(copiedTimer.current)
      copiedTimer.current = window.setTimeout(() => setCopied(false), 1800)
    } catch {
      acToast.error(t('style_share.copy_failed'))
    }
  }

  const handleSavePoster = async () => {
    if (savingPoster) return
    setSavingPoster(true)
    try {
      const img = new Image()
      img.crossOrigin = 'anonymous'
      await new Promise<void>((resolve, reject) => {
        img.onload = () => resolve()
        img.onerror = () => reject(new Error('poster load failed'))
        img.src = posterUrl
      })
      const canvas = document.createElement('canvas')
      canvas.width = 900
      canvas.height = 1380
      const ctx = canvas.getContext('2d')
      if (!ctx) throw new Error('canvas unavailable')

      ctx.fillStyle = '#141418'
      ctx.fillRect(0, 0, canvas.width, canvas.height)

      // Draw video poster inside top bezel frame
      const pad = 28
      const frameW = canvas.width - pad * 2
      const frameH = 1140
      ctx.save()
      ctx.beginPath()
      ctx.roundRect(pad, pad, frameW, frameH, 28)
      ctx.clip()
      const scale = Math.max(frameW / img.naturalWidth, frameH / img.naturalHeight)
      const dw = img.naturalWidth * scale
      const dh = img.naturalHeight * scale
      ctx.drawImage(img, pad + (frameW - dw) / 2, pad + (frameH - dh) / 2, dw, dh)
      ctx.restore()

      // Bottom bezel text & badge (zero corner occlusion)
      ctx.fillStyle = '#FFFFFF'
      ctx.font = '600 38px -apple-system, BlinkMacSystemFont, "PingFang SC", sans-serif'
      ctx.fillText(styleName.slice(0, 22), pad + 8, frameH + pad + 72)

      ctx.fillStyle = 'rgba(244, 244, 245, 0.56)'
      ctx.font = '500 24px -apple-system, BlinkMacSystemFont, sans-serif'
      ctx.fillText('AutoClip Style', pad + 8, frameH + pad + 116)

      // Palette dots
      palette.forEach((hex, idx) => {
        ctx.beginPath()
        ctx.arc(pad + 196 + idx * 24, frameH + pad + 108, 7, 0, Math.PI * 2)
        ctx.fillStyle = hex
        ctx.fill()
      })

      // .autoclip-style pill on bottom-right bezel
      const pillW = 228
      const pillH = 48
      const pillX = canvas.width - pad - pillW
      const pillY = frameH + pad + 56
      ctx.fillStyle = 'rgba(255, 255, 255, 0.08)'
      ctx.strokeStyle = 'rgba(255, 255, 255, 0.2)'
      ctx.lineWidth = 2
      ctx.beginPath()
      ctx.roundRect(pillX, pillY, pillW, pillH, 12)
      ctx.fill()
      ctx.stroke()
      ctx.fillStyle = 'rgba(244, 244, 245, 0.82)'
      ctx.font = '500 22px ui-monospace, SFMono-Regular, Menlo, monospace'
      ctx.fillText('.autoclip-style', pillX + 20, pillY + 31)

      const dataUrl = canvas.toDataURL('image/png')
      const link = document.createElement('a')
      link.href = dataUrl
      link.download = `${item.id}-style.png`
      link.click()
      acToast.success(t('style_share.poster_saved'))
    } catch {
      const link = document.createElement('a')
      link.href = posterUrl
      link.download = `${item.id}-poster.webp`
      link.click()
    } finally {
      setSavingPoster(false)
    }
  }

  return (
    <div
      className="ac-share-stage-backdrop"
      role="dialog"
      aria-modal="true"
      aria-labelledby="ac-share-stage-title"
      data-testid="share-style-stage-modal"
      onMouseDown={event => {
        if (event.target === event.currentTarget) onClose()
      }}
    >
      <div className={`ac-share-stage ac-share-stage--${backdrop}`} data-backdrop={backdrop}>
        <header className="ac-share-stage__topbar">
          <h2 id="ac-share-stage-title" className="ac-share-stage__title">
            {t('style_share.title')}
          </h2>

          <div className="ac-share-stage__backdrop-switch" role="group" aria-label={t('style_share.backdrop')}>
            <span className="ac-share-stage__backdrop-label">{t('style_share.backdrop')}</span>
            {([
              { id: 'darkroom', label: t('style_share.backdrop_darkroom') },
              { id: 'warm-paper', label: t('style_share.backdrop_warm_paper') },
              { id: 'aurora', label: t('style_share.backdrop_aurora') },
            ] as const).map(opt => (
              <button
                key={opt.id}
                type="button"
                aria-label={opt.label}
                aria-pressed={backdrop === opt.id}
                title={opt.label}
                className={`ac-share-stage__swatch ac-share-stage__swatch--${opt.id}${backdrop === opt.id ? ' is-active' : ''}`}
                onClick={() => setBackdrop(opt.id)}
              />
            ))}
          </div>

          <button
            type="button"
            className="ac-share-stage__close"
            aria-label={t('关闭')}
            onClick={onClose}
            data-testid="share-style-stage-close"
          >
            <Icon.Close size={15} />
          </button>
        </header>

        <div className="ac-share-stage__center">
          <div
            className="ac-share-stage__card-shell"
            onMouseMove={handleCardMove}
            onMouseLeave={resetTilt}
            style={{
              transform: `perspective(1100px) rotateX(${tilt.rx}deg) rotateY(${tilt.ry}deg)`,
            }}
          >
            <div className="ac-share-stage__card">
              <div className="ac-share-stage__frame">
                <img src={posterUrl} alt={styleName} draggable={false} />
              </div>
              <div className="ac-share-stage__bezel">
                <div className="ac-share-stage__meta">
                  <strong className="ac-share-stage__name">{styleName}</strong>
                  <div className="ac-share-stage__sub">
                    <span>AutoClip Style</span>
                    <span aria-hidden="true">·</span>
                    <span className="ac-share-stage__dots" aria-hidden="true">
                      {palette.map((hex, idx) => (
                        <i key={`${hex}-${idx}`} style={{ background: hex }} />
                      ))}
                    </span>
                  </div>
                </div>
                <span className="ac-share-stage__ext-badge">.autoclip-style</span>
              </div>
            </div>
          </div>
        </div>

        <footer className="ac-share-stage__dock-wrap">
          <div className="ac-share-stage__dock">
            <a
              className="ac-share-stage__btn ac-share-stage__btn--primary"
              href={packUrl}
              download={`${item.id}.autoclip-style.zip`}
              data-testid="share-style-export-btn"
            >
              {t('style_share.export_pack')}
            </a>
            <button
              type="button"
              className="ac-share-stage__btn"
              disabled={savingPoster}
              onClick={() => void handleSavePoster()}
              data-testid="share-style-poster-btn"
            >
              {t('style_share.save_poster')}
            </button>
            <button
              type="button"
              className="ac-share-stage__btn"
              onClick={() => void handleCopyCode()}
              data-testid="share-style-copy-btn"
            >
              {copied ? t('style_share.copied') : t('style_share.copy_code')}
            </button>
          </div>
        </footer>
      </div>
    </div>
  )
}
