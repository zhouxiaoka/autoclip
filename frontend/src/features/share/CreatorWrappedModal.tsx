import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { t } from '../../i18n'
import { acToast } from '../../ui'
import { trackShareCardExported } from '../../analytics/studio'
import {
  type CreatorWrappedData,
  type CreatorWrappedStyleDna,
  fetchCreatorWrapped,
} from './shareApi'
import { downloadPngBlob, renderCreatorWrappedPng } from './opticalCanvas'
import './quietLuxuryShare.css'

export interface CreatorWrappedModalProps {
  open: boolean
  onClose: () => void
  fallbackClips: number
  fallbackProjects: number
  fallbackTopStyles?: CreatorWrappedStyleDna[]
  onSelectStyle?: (templateId: string) => void
}

export default function CreatorWrappedModal({
  open,
  onClose,
  fallbackClips,
  fallbackProjects,
  fallbackTopStyles = [],
  onSelectStyle,
}: CreatorWrappedModalProps) {
  useTranslation()
  const [theme, setTheme] = useState<'porcelain' | 'obsidian'>('porcelain')
  const [data, setData] = useState<CreatorWrappedData | null>(null)
  const [busyPng, setBusyPng] = useState(false)

  useEffect(() => {
    if (!open) return
    let live = true
    void fetchCreatorWrapped({
      totalClips: fallbackClips,
      totalProjects: fallbackProjects,
      topStyles: fallbackTopStyles,
    }).then((result) => {
      if (live) setData(result)
    })
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', onKey)
    return () => {
      live = false
      window.removeEventListener('keydown', onKey)
    }
  }, [open, fallbackClips, fallbackProjects, fallbackTopStyles, onClose])

  if (!open || !data) return null

  const shareUrl = data.share_short_url || data.share_fallback_url
  const shortDisplay = shareUrl.replace(/^https?:\/\//, '').slice(0, 32)
  const titleText = t('share.v4.wrapped_title', { year: data.year })

  const handleCopyLink = async () => {
    try {
      await navigator.clipboard.writeText(shareUrl)
      trackShareCardExported({ kind: 'wrapped_link', with_return_qr: false })
      acToast.success(t('share.v4.wrapped_link_copied'))
    } catch {
      acToast.error(t('share.v4.copy_failed'))
    }
  }

  const handleSavePng = async () => {
    setBusyPng(true)
    try {
      const blob = await renderCreatorWrappedPng(data, theme, {
        title: titleText,
        totalClips: t('share.v4.wrapped_total_clips'),
        fromProjects: t('share.v4.wrapped_from_projects', { count: data.total_projects }),
        savedHours: t('share.v4.wrapped_saved_hours'),
        localZeroUpload: t('share.v4.wrapped_local_zero_upload'),
        longestStreak: t('share.v4.wrapped_longest_streak'),
        daysUnit: t('share.v4.days_unit'),
        peakHour: t('share.v4.wrapped_peak_hour'),
        watermarkFree: t('share.v4.wrapped_watermark_free'),
        heatmapTitle: t('share.v4.wrapped_heatmap_title'),
        activeDays: t('share.v4.wrapped_active_days', { count: data.active_days_90d }),
        footerLeft: t('share.v4.wrapped_footer_left'),
      })
      downloadPngBlob(blob, `autoclip-wrapped-${data.year}-${theme}.png`)
      trackShareCardExported({ kind: 'wrapped_png', with_return_qr: false })
      acToast.success(t('share.v4.wrapped_png_saved'))
    } catch {
      acToast.error(t('share.v4.export_failed'))
    } finally {
      setBusyPng(false)
    }
  }

  const cells = data.heatmap_90d.slice(-90)

  return (
    <div
      className="ac-dialog-backdrop"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose()
      }}
    >
      <div
        className={`ac-dialog v4-share-dialog v4-share-dialog--wrapped${theme === 'obsidian' ? ' v4-share-dialog--obsidian' : ''}`}
        role="dialog"
        aria-modal="true"
        aria-label={titleText}
      >
        <div className="v4-share-head">
          <div className="v4-theme-switch" role="group" aria-label={t('share.v4.theme_switch_aria')}>
            <button
              type="button"
              className={`v4-theme-btn${theme === 'porcelain' ? ' v4-theme-btn--active' : ''}`}
              onClick={() => setTheme('porcelain')}
            >
              {t('share.v4.theme_porcelain')}
            </button>
            <button
              type="button"
              className={`v4-theme-btn${theme === 'obsidian' ? ' v4-theme-btn--active' : ''}`}
              onClick={() => setTheme('obsidian')}
            >
              {t('share.v4.theme_obsidian')}
            </button>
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
          <div className="v4-wrapped-head-row">
            <div className="v4-wrapped-identity">
              <div className="v4-wrapped-avatar" aria-hidden="true">A</div>
              <div>
                <h2 className="v4-wrapped-title">{titleText}</h2>
                <div style={{ fontSize: 12, opacity: 0.72, marginTop: 2 }}>
                  <span>{data.creator_handle}</span>
                  <span className="v4-wrapped-badge">{data.milestone_badge}</span>
                </div>
              </div>
            </div>
            <span className="v4-brand-serif" style={{ fontSize: 20 }}>AutoClip</span>
          </div>

          <div className="v4-bento-top">
            <div className="v4-bento-card v4-bento-card--hero">
              <div className="v4-bento-label">{t('share.v4.wrapped_total_clips')}</div>
              <div className="v4-bento-num">{data.total_clips}</div>
              <div className="v4-bento-sub">
                {t('share.v4.wrapped_from_projects', { count: data.total_projects })}
              </div>
            </div>
            <div className="v4-bento-card v4-bento-card--stone">
              <div className="v4-bento-label">{t('share.v4.wrapped_saved_hours')}</div>
              <div className="v4-bento-num">{data.saved_hours}h</div>
              <div className="v4-bento-sub">{t('share.v4.wrapped_local_zero_upload')}</div>
            </div>
          </div>

          <div className="v4-bento-mid">
            <div className="v4-bento-card">
              <div className="v4-bento-label">{t('share.v4.wrapped_longest_streak')}</div>
              <div className="v4-bento-num v4-bento-num--sm">
                {data.longest_streak_days} {t('share.v4.days_unit')}
              </div>
              <div className="v4-bento-sub">{t('share.v4.wrapped_steady_rhythm')}</div>
            </div>
            <div className="v4-bento-card">
              <div className="v4-bento-label">{t('share.v4.wrapped_peak_hour')}</div>
              <div className="v4-bento-num v4-bento-num--sm">{data.peak_hour}</div>
              <div className="v4-bento-sub">
                {data.peak_hour_label || t('share.v4.wrapped_focus_window')}
              </div>
            </div>
            <div className="v4-bento-card">
              <div className="v4-bento-label">{t('share.v4.wrapped_watermark_free')}</div>
              <div className="v4-bento-num v4-bento-num--sm">{data.local_watermark_free_pct}%</div>
              <div className="v4-bento-sub">{t('share.v4.wrapped_open_source')}</div>
            </div>
          </div>

          {/* Style DNA strip with up to 3 real thumbnails */}
          <div className="v4-bento-card v4-dna-strip">
            <div style={{ minWidth: 0 }}>
              <div className="v4-bento-label">{t('share.v4.wrapped_style_dna')}</div>
              <div style={{ fontSize: 16, fontWeight: 700, marginTop: 4 }}>
                {data.dominant_style_title}
              </div>
              <div className="v4-bento-sub" style={{ marginTop: 2 }}>
                {data.dominant_style_subtitle}
              </div>
            </div>
            {data.top_styles.length > 0 && (
              <div className="v4-dna-thumbs">
                {data.top_styles.slice(0, 3).map((st) => (
                  <button
                    key={st.id}
                    type="button"
                    className="v4-dna-thumb"
                    title={st.name}
                    onClick={() => {
                      if (onSelectStyle) {
                        onSelectStyle(st.id)
                        onClose()
                      }
                    }}
                  >
                    {st.poster_url ? <img src={st.poster_url} alt={st.name} /> : null}
                  </button>
                ))}
              </div>
            )}
          </div>

          {/* 90-day Monochrome Graphite Heatmap */}
          <div className="v4-bento-card">
            <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12, opacity: 0.75 }}>
              <span>{t('share.v4.wrapped_heatmap_title')}</span>
              <span>{t('share.v4.wrapped_active_days', { count: data.active_days_90d })}</span>
            </div>
            <div className="v4-heatmap-grid" aria-label={t('share.v4.wrapped_heatmap_title')}>
              {cells.map((cell) => (
                <span
                  key={cell.date}
                  className={`v4-heatmap-cell v4-heatmap-cell--${cell.level}`}
                  title={`${cell.date}: ${cell.count}`}
                />
              ))}
            </div>
          </div>
        </div>

        <div className="v4-wrapped-foot">
          <span style={{ fontSize: 12, opacity: 0.65 }}>{shortDisplay}</span>
          <div className="v4-actions-row" style={{ paddingTop: 0 }}>
            <button
              type="button"
              className="v4-btn-secondary"
              disabled={busyPng}
              onClick={() => void handleSavePng()}
            >
              {busyPng ? t('share.v4.exporting') : t('share.v4.save_wrapped_png')}
            </button>
            <button
              type="button"
              className="v4-btn-primary"
              onClick={() => void handleCopyLink()}
            >
              {t('share.v4.copy_wrapped_link')}
            </button>
          </div>
        </div>
      </div>
    </div>
  )
}
