import { useEffect, useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import { t } from '../../i18n'
import { Icon } from '../../ui'
import { posterForTemplate } from '../studio/editingStyleMedia'
import { useTemplateCatalog } from '../studio/templateCatalogClient'
import './ReleaseCinemaCurtain.css'

export default function ReleaseCinemaCurtain({
  version,
  onStartCreating,
  onDismiss,
}: {
  version: string
  onStartCreating: () => void
  onDismiss: () => void
}) {
  useTranslation()
  const { items, installed } = useTemplateCatalog()

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onDismiss()
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [onDismiss])

  const posters = useMemo(() => {
    // Showcase newly published remote/curated catalog templates first; fall back to built-ins when offline.
    const curated = items.filter(item => item.source !== 'builtin' && Boolean(item.poster_url))
    const pool = curated.length >= 6 ? curated : [...curated, ...installed]
    const base = pool.map(item => ({
      id: item.id,
      src: posterForTemplate(item.id, item),
    }))
    if (base.length === 0) return []
    const filled: Array<{ key: string; src: string }> = []
    for (let i = 0; i < 12; i += 1) {
      const pick = base[i % base.length]
      filled.push({ key: `${pick.id}-${i}`, src: pick.src })
    }
    return filled
  }, [items, installed])

  const rowA = posters.slice(0, 6)
  const rowB = posters.slice(6, 12)

  return (
    <div
      className="ac-cinema-curtain-backdrop"
      role="dialog"
      aria-modal="true"
      aria-labelledby="ac-cinema-curtain-title"
      data-testid="release-cinema-curtain"
      onMouseDown={event => {
        if (event.target === event.currentTarget) onDismiss()
      }}
    >
      <div className="ac-cinema-curtain">
        <div className="ac-cinema-curtain__stage" aria-hidden="true">
          <div className="ac-cinema-curtain__tilted">
            <div className="ac-cinema-curtain__row ac-cinema-curtain__row--a">
              {[...rowA, ...rowA].map((card, idx) => (
                <div key={`a-${card.key}-${idx}`} className="ac-cinema-curtain__tile">
                  <img src={card.src} alt="" draggable={false} />
                </div>
              ))}
            </div>
            <div className="ac-cinema-curtain__row ac-cinema-curtain__row--b">
              {[...rowB, ...rowB].map((card, idx) => (
                <div key={`b-${card.key}-${idx}`} className="ac-cinema-curtain__tile">
                  <img src={card.src} alt="" draggable={false} />
                </div>
              ))}
            </div>
          </div>
          <div className="ac-cinema-curtain__vignette" />
          <span className="ac-cinema-curtain__version-pill">
            WHAT&apos;S NEW · v{version}
          </span>
        </div>

        <button
          type="button"
          className="ac-cinema-curtain__close"
          aria-label={t('关闭')}
          onClick={onDismiss}
          data-testid="release-cinema-dismiss"
        >
          <Icon.Close size={15} />
        </button>

        <div className="ac-cinema-curtain__body">
          <h2 id="ac-cinema-curtain-title" className="ac-cinema-curtain__heading">
            {t('whats_new.cinema_title')}
          </h2>

          <div className="ac-cinema-curtain__grid">
            <div className="ac-cinema-curtain__feature">
              <strong>{t('whats_new.feature1_title')}</strong>
              <p>{t('whats_new.feature1_desc')}</p>
            </div>
            <div className="ac-cinema-curtain__feature">
              <strong>{t('whats_new.feature2_title')}</strong>
              <p>{t('whats_new.feature2_desc')}</p>
            </div>
            <div className="ac-cinema-curtain__feature">
              <strong>{t('whats_new.feature3_title')}</strong>
              <p>{t('whats_new.feature3_desc')}</p>
            </div>
          </div>

          <div className="ac-cinema-curtain__foot">
            <button
              type="button"
              className="ac-cinema-curtain__cta"
              onClick={onStartCreating}
              data-testid="release-cinema-cta"
            >
              {t('whats_new.start_creating')}
            </button>
          </div>
        </div>
      </div>
    </div>
  )
}
