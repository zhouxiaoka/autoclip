import { useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { getLocale, t } from '../../i18n'
import { chosenTemplate, isBuiltinTemplate, type HtmlTemplateChoice } from '../studio/editingStyle'
import { CATEGORY_ORDER, COPY, categoryLabel, itemCategory } from '../studio/editingStyleCatalogUtils'
import { loadStylePreview, posterForTemplate } from '../studio/editingStyleMedia'
import { resolveLocalizedCopy, useTemplateCatalog, type TemplateCatalogItem } from '../studio/templateCatalogClient'
import './HomeStyleCurtainWall.css'

function badgeTag(item: TemplateCatalogItem): string {
  if (item.source === 'installed') return 'CLONE'
  if (item.badge) return item.badge.toUpperCase().slice(0, 6)
  const cat = itemCategory(item)
  if (cat === 'cinema') return '9:16'
  if (cat === 'editorial') return 'EDIT'
  if (cat === 'news') return 'NEWS'
  if (cat === 'street') return 'HOOK'
  return '9:16'
}

export default function HomeStyleCurtainWall({
  selectedId,
  onSelect,
  onOpenClone,
  clonerEnabled = true,
}: {
  selectedId: string | undefined
  onSelect: (id: HtmlTemplateChoice) => void
  onOpenClone: () => void
  clonerEnabled?: boolean
}) {
  useTranslation()
  const locale = getLocale()
  const { installed } = useTemplateCatalog()
  const [activeCategory, setActiveCategory] = useState<string>('all')
  const [hoveredId, setHoveredId] = useState<string | null>(null)
  const videosRef = useRef<Record<string, HTMLVideoElement | null>>({})
  const selected = chosenTemplate(selectedId)

  const hasMine = useMemo(() => installed.some(item => item.source === 'installed'), [installed])

  const categories = useMemo(() => {
    const present = new Set<string>()
    for (const item of installed) present.add(itemCategory(item))
    const ordered = [
      ...CATEGORY_ORDER.filter(cat => present.has(cat)),
      ...Array.from(present).filter(cat => !(CATEGORY_ORDER as readonly string[]).includes(cat)).sort(),
    ]
    return ['all', ...(hasMine ? ['mine'] : []), ...ordered]
  }, [installed, hasMine])

  const visible = useMemo(() => {
    if (activeCategory === 'all') return installed
    if (activeCategory === 'mine') return installed.filter(item => item.source === 'installed')
    return installed.filter(item => itemCategory(item) === activeCategory)
  }, [installed, activeCategory])

  const reducedMotion = useMemo(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return false
    return window.matchMedia('(prefers-reduced-motion: reduce)').matches
  }, [])

  useEffect(() => {
    if (!hoveredId || reducedMotion) return
    const item = installed.find(entry => entry.id === hoveredId)
    let cancelled = false
    void loadStylePreview(hoveredId, item).then(urls => {
      if (cancelled) return
      const node = videosRef.current[hoveredId]
      const src = urls.mp4 || urls.webm
      if (!node || !src) return
      if (node.dataset.src !== src) {
        node.dataset.src = src
        node.src = src
      }
      node.muted = true
      node.play().then(() => {
        if (!cancelled) node.dataset.playing = '1'
      }).catch(() => undefined)
    })
    return () => {
      cancelled = true
      const node = videosRef.current[hoveredId]
      if (node) {
        node.dataset.playing = '0'
        node.pause()
      }
    }
  }, [hoveredId, installed, reducedMotion])

  const displayName = (item: TemplateCatalogItem): string => (
    isBuiltinTemplate(item.id)
      ? t(COPY[item.id].name)
      : resolveLocalizedCopy(item.name, locale, item.id)
  )

  return (
    <section
      className="ac-style-wall"
      aria-label={t('home_wall.title')}
      data-testid="home-style-curtain-wall"
    >
      <div className="ac-style-wall__head">
        <div className="ac-style-wall__titles">
          <h2 className="ac-style-wall__title">{t('home_wall.title')}</h2>
          <span className="ac-style-wall__subtitle">{t('home_wall.subtitle')}</span>
        </div>
        <div className="ac-style-wall__controls">
          <div className="ac-style-wall__cats" role="tablist" aria-label={t('home_wall.title')}>
            {categories.map(cat => (
              <button
                key={cat}
                type="button"
                role="tab"
                aria-selected={activeCategory === cat}
                className={`ac-style-wall__cat${activeCategory === cat ? ' is-active' : ''}`}
                onClick={() => setActiveCategory(cat)}
              >
                {cat === 'all' ? `${categoryLabel('all')} ${installed.length}` : categoryLabel(cat)}
              </button>
            ))}
          </div>
          {clonerEnabled && (
            <button
              type="button"
              className="ac-style-wall__clone-btn"
              onClick={onOpenClone}
              data-testid="home-wall-clone-btn"
            >
              + {t('home_wall.clone_cta')}
            </button>
          )}
        </div>
      </div>

      <div className={`ac-style-wall__stage${visible.length <= 6 ? ' is-compact' : ''}`}>
        <div className={`ac-style-wall__track${visible.length <= 6 ? ' is-compact' : ''}`} role="listbox" aria-label={t('home_wall.title')}>
          {visible.map(item => {
            const isSelected = item.id === selected
            const poster = posterForTemplate(item.id, item)
            const name = displayName(item)
            return (
              <button
                key={item.id}
                type="button"
                role="option"
                aria-selected={isSelected}
                data-style-id={item.id}
                data-selected={isSelected ? 'true' : 'false'}
                className={`ac-style-wall__card${isSelected ? ' is-selected' : ''}`}
                onClick={() => onSelect(item.id)}
                onMouseEnter={() => setHoveredId(item.id)}
                onMouseLeave={() => setHoveredId(prev => prev === item.id ? null : prev)}
                onFocus={() => setHoveredId(item.id)}
                onBlur={() => setHoveredId(prev => prev === item.id ? null : prev)}
              >
                <span className="ac-style-wall__frame">
                  <img
                    className="ac-style-wall__poster"
                    src={poster}
                    alt={name}
                    loading="lazy"
                    draggable={false}
                  />
                  <video
                    ref={node => { videosRef.current[item.id] = node }}
                    className="ac-style-wall__video"
                    muted
                    loop
                    playsInline
                    preload="none"
                    aria-hidden="true"
                  />
                </span>
                <span className="ac-style-wall__bezel">
                  <span className="ac-style-wall__name" title={name}>{name}</span>
                  {isSelected ? (
                    <span className="ac-style-wall__active-pill" data-testid="style-wall-active-badge">
                      {t('home_wall.active_badge')}
                    </span>
                  ) : (
                    <span className="ac-style-wall__tag">{badgeTag(item)}</span>
                  )}
                </span>
              </button>
            )
          })}
        </div>
      </div>
    </section>
  )
}
