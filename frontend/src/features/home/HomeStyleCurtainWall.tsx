import { useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { getLocale, t } from '../../i18n'
import { acToast } from '../../ui'
import { chosenTemplate, isBuiltinTemplate, type HtmlTemplateChoice } from '../studio/editingStyle'
import { COPY } from '../studio/editingStyleCatalogUtils'
import { loadStylePreview, posterForTemplate } from '../studio/editingStyleMedia'
import {
  installRemoteTemplate,
  resolveLocalizedCopy,
  useTemplateCatalog,
  type TemplateCatalogItem,
} from '../studio/templateCatalogClient'
import './HomeStyleCurtainWall.css'

/**
 * Split the catalog into 2 balanced rows while guaranteeing the currently
 * selected template sits prominently near the center of Row 1 (index 3).
 */
function buildDualRows(
  allItems: TemplateCatalogItem[],
  selectedId: string,
): { row1: TemplateCatalogItem[]; row2: TemplateCatalogItem[] } {
  if (!allItems.length) return { row1: [], row2: [] }
  const selectedItem = allItems.find(item => item.id === selectedId) || allItems[0]
  const rest = allItems.filter(item => item.id !== selectedItem.id)

  const row1Raw: TemplateCatalogItem[] = []
  const row2Raw: TemplateCatalogItem[] = []
  rest.forEach((item, idx) => {
    if (idx % 2 === 0) row1Raw.push(item)
    else row2Raw.push(item)
  })

  // Place selected card prominently around slot 3 of Row 1 so it lands right in the initial hero focal zone.
  const insertAt = Math.min(3, row1Raw.length)
  row1Raw.splice(insertAt, 0, selectedItem)

  // Ensure each row has enough tiles for a rich continuous dual-row stream (even when offline with 5 built-ins).
  const padRow = (src: TemplateCatalogItem[], minCount: number) => {
    if (!src.length) return []
    const out = [...src]
    let cursor = 0
    while (out.length < minCount) {
      out.push(allItems[cursor % allItems.length])
      cursor += 1
    }
    return out
  }

  return {
    row1: padRow(row1Raw, 10),
    row2: padRow(row2Raw.length ? row2Raw : rest, 10),
  }
}

export default function HomeStyleCurtainWall({
  selectedId,
  onSelect,
  onOpenClone,
  onShareCurrent,
  onOpenAllStyles,
  clonerEnabled = true,
}: {
  selectedId: string | undefined
  onSelect: (id: HtmlTemplateChoice) => void
  onOpenClone: () => void
  onShareCurrent?: (item: TemplateCatalogItem) => void
  onOpenAllStyles?: () => void
  clonerEnabled?: boolean
}) {
  useTranslation()
  const locale = getLocale()
  const { items } = useTemplateCatalog()
  const [hoveredKey, setHoveredKey] = useState<string | null>(null)
  const [installingId, setInstallingId] = useState<string | null>(null)
  const videosRef = useRef<Record<string, HTMLVideoElement | null>>({})
  const selected = chosenTemplate(selectedId)

  const selectedItem = useMemo(
    () => items.find(entry => entry.id === selected) || items[0] || null,
    [items, selected],
  )

  const { row1, row2 } = useMemo(() => buildDualRows(items, selected), [items, selected])

  const reducedMotion = useMemo(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return false
    return window.matchMedia('(prefers-reduced-motion: reduce)').matches
  }, [])

  useEffect(() => {
    if (!hoveredKey || reducedMotion) return
    const itemId = hoveredKey.split('::')[1]
    const item = items.find(entry => entry.id === itemId)
    if (!item) return
    let cancelled = false
    void loadStylePreview(item.id, item).then(urls => {
      if (cancelled) return
      const node = videosRef.current[hoveredKey]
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
      const node = videosRef.current[hoveredKey]
      if (node) {
        node.dataset.playing = '0'
        node.pause()
      }
    }
  }, [hoveredKey, items, reducedMotion])

  const displayName = (item: TemplateCatalogItem): string => (
    isBuiltinTemplate(item.id)
      ? t(COPY[item.id].name)
      : resolveLocalizedCopy(item.name, locale, item.id)
  )

  const handleTileClick = async (item: TemplateCatalogItem) => {
    if (installingId) return
    if (item.installed) {
      onSelect(item.id)
      return
    }
    setInstallingId(item.id)
    try {
      await installRemoteTemplate(item.id)
      onSelect(item.id)
    } catch {
      acToast.error(t('editing_style.install_failed'))
    } finally {
      setInstallingId(null)
    }
  }

  const renderTile = (item: TemplateCatalogItem, rowTag: 'r1' | 'r2', idx: number, isDuplicate: boolean) => {
    const key = `${rowTag}::${item.id}::${idx}${isDuplicate ? '::dup' : ''}`
    const isSelected = !isDuplicate && rowTag === 'r1' && item.id === selected
    const isInstalling = installingId === item.id
    const poster = posterForTemplate(item.id, item)
    const name = displayName(item)

    if (isSelected) {
      return (
        <button
          key={key}
          type="button"
          role="option"
          aria-selected="true"
          data-style-id={item.id}
          data-selected="true"
          className="ac-glass-tile-wrap is-selected"
          onClick={() => void handleTileClick(item)}
          onMouseEnter={() => setHoveredKey(key)}
          onMouseLeave={() => setHoveredKey(prev => prev === key ? null : prev)}
          onFocus={() => setHoveredKey(key)}
          onBlur={() => setHoveredKey(prev => prev === key ? null : prev)}
        >
          <span className="ac-glass-tile-inner">
            <img className="ac-glass-tile__poster" src={poster} alt={name} loading="eager" draggable={false} />
            <video
              ref={node => { videosRef.current[key] = node }}
              className="ac-glass-tile__video"
              muted
              loop
              playsInline
              preload="none"
              aria-hidden="true"
            />
            <span className="ac-glass-pill" data-testid="style-wall-active-badge">
              <span className="ac-glass-pill__name" title={name}>{name}</span>
              <span className="ac-glass-pill__state">
                <span className="ac-glass-pill__dot" aria-hidden="true" />
                {t('home_wall.active_badge')}
              </span>
            </span>
          </span>
        </button>
      )
    }

    return (
      <button
        key={key}
        type="button"
        role="option"
        aria-selected={item.id === selected}
        aria-hidden={isDuplicate || undefined}
        tabIndex={isDuplicate ? -1 : 0}
        data-style-id={item.id}
        data-selected={item.id === selected ? 'true' : 'false'}
        data-installed={item.installed ? 'true' : 'false'}
        className={`ac-glass-tile${isInstalling ? ' is-installing' : ''}`}
        onClick={() => void handleTileClick(item)}
        onMouseEnter={() => setHoveredKey(key)}
        onMouseLeave={() => setHoveredKey(prev => prev === key ? null : prev)}
        onFocus={() => setHoveredKey(key)}
        onBlur={() => setHoveredKey(prev => prev === key ? null : prev)}
      >
        <img className="ac-glass-tile__poster" src={poster} alt={name} loading="lazy" draggable={false} />
        <video
          ref={node => { videosRef.current[key] = node }}
          className="ac-glass-tile__video"
          muted
          loop
          playsInline
          preload="none"
          aria-hidden="true"
        />
        {isInstalling ? (
          <span className="ac-glass-pill ac-glass-pill--installing" data-testid="style-wall-installing-badge">
            <span className="ac-glass-pill__name">{t('editing_style.installing')}</span>
          </span>
        ) : (
          <span className="ac-glass-tile__hover-pill">
            <span className="ac-glass-pill__name" title={name}>{name}</span>
          </span>
        )}
      </button>
    )
  }

  return (
    <section
      className="ac-glass-stream"
      aria-label={t('home_wall.title')}
      data-testid="home-style-curtain-wall"
    >
      <div className="ac-glass-stream__bar">
        <div className="ac-glass-stream__label">
          <strong>{t('home_wall.stream_count', { count: items.length })}</strong>
          <span>{t('home_wall.stream_hint')}</span>
        </div>
        <div className="ac-glass-stream__links">
          {selectedItem && onShareCurrent && (
            <button
              type="button"
              className="ac-glass-stream__link"
              onClick={() => onShareCurrent(selectedItem)}
              data-testid="home-wall-share-btn"
            >
              {t('home_wall.share_current')}
            </button>
          )}
          {clonerEnabled && (
            <button
              type="button"
              className="ac-glass-stream__link ac-glass-stream__link--accent"
              onClick={onOpenClone}
              data-testid="home-wall-clone-btn"
            >
              + {t('home_wall.clone_short')}
            </button>
          )}
          {onOpenAllStyles && (
            <button
              type="button"
              className="ac-glass-stream__link ac-glass-stream__link--strong"
              onClick={onOpenAllStyles}
              data-testid="home-wall-all-btn"
            >
              {t('home_wall.view_all_stream', { count: items.length })}
            </button>
          )}
        </div>
      </div>

      <div className="ac-glass-stream__stage" role="listbox" aria-label={t('home_wall.title')}>
        <div className="ac-glass-stream__lane">
          <div className="ac-glass-stream__row ac-glass-stream__row--r1">
            {row1.map((item, idx) => renderTile(item, 'r1', idx, false))}
            {row1.map((item, idx) => renderTile(item, 'r1', idx, true))}
          </div>
        </div>
        <div className="ac-glass-stream__lane">
          <div className="ac-glass-stream__row ac-glass-stream__row--r2">
            {row2.map((item, idx) => renderTile(item, 'r2', idx, false))}
            {row2.map((item, idx) => renderTile(item, 'r2', idx, true))}
          </div>
        </div>
      </div>
    </section>
  )
}
