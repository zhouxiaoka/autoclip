import { useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { getLocale, t } from '../../i18n'
import { acToast } from '../../ui'
import { chosenTemplate, type HtmlTemplateChoice } from '../studio/editingStyle'
import { resolveTemplateDisplayName } from '../studio/editingStyleCatalogUtils'
import { loadStylePreview, posterForTemplate } from '../studio/editingStyleMedia'
import {
  installRemoteTemplate,
  useTemplateCatalog,
  type TemplateCatalogItem,
} from '../studio/templateCatalogClient'
import './HomeStyleCurtainWall.css'

type RowTileEntry = {
  item: TemplateCatalogItem
  stableKey: string
  isPrimaryOccurrence: boolean
}

/**
 * Split the catalog into 2 balanced rows while guaranteeing the currently
 * selected template sits prominently near the center of Row 1 (index 3),
 * and attach stable occurrence-based keys so keyboard focus is preserved.
 */
function buildDualRows(
  allItems: TemplateCatalogItem[],
  selectedId: string,
): { row1: RowTileEntry[]; row2: RowTileEntry[] } {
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

  const seen = new Map<string, number>()
  const tagEntries = (list: TemplateCatalogItem[]): RowTileEntry[] => list.map(item => {
    const occ = seen.get(item.id) ?? 0
    seen.set(item.id, occ + 1)
    return {
      item,
      stableKey: `${item.id}::occ-${occ}`,
      isPrimaryOccurrence: occ === 0,
    }
  })

  return {
    row1: tagEntries(padRow(row1Raw, 10)),
    row2: tagEntries(padRow(row2Raw.length ? row2Raw : rest, 10)),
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
  const tileNodesRef = useRef<Record<string, HTMLElement | null>>({})
  const selectionSeqRef = useRef(0)
  const pendingFocusIdRef = useRef<string | null>(null)
  const selected = chosenTemplate(selectedId)
  const initialAnchorIdRef = useRef(selected)
  const lastSelectedRef = useRef(selected)

  useEffect(() => {
    if (lastSelectedRef.current !== selected) {
      lastSelectedRef.current = selected
      selectionSeqRef.current += 1
    }
    if (pendingFocusIdRef.current === selected) {
      pendingFocusIdRef.current = null
      const target = tileNodesRef.current[selected]
      if (target && typeof target.focus === 'function') {
        target.focus({ preventScroll: true })
      }
    }
  }, [selected])

  const selectedItem = useMemo(
    () => items.find(entry => entry.id === selected) || items[0] || null,
    [items, selected],
  )

  // Freeze visual row ordering for the session so selecting or finishing a download
  // NEVER yanks the card out from under the user's cursor.
  const { row1, row2 } = useMemo(
    () => buildDualRows(items, initialAnchorIdRef.current),
    [items],
  )

  const reducedMotion = useMemo(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return false
    return window.matchMedia('(prefers-reduced-motion: reduce)').matches
  }, [])

  useEffect(() => {
    if (!hoveredKey || reducedMotion) return
    const itemId = hoveredKey.split('::')[0]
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
    resolveTemplateDisplayName(item, locale, item.id)
  )

  const handleSelectInstalled = (item: TemplateCatalogItem) => {
    if (!item.installed) return
    selectionSeqRef.current += 1
    pendingFocusIdRef.current = item.id
    onSelect(item.id)
  }

  const handleExplicitDownload = async (item: TemplateCatalogItem) => {
    if (installingId || item.installed) return
    const ownerSeq = ++selectionSeqRef.current
    setInstallingId(item.id)
    try {
      await installRemoteTemplate(item.id)
      // Only claim selection if no newer selection happened while downloading.
      if (selectionSeqRef.current === ownerSeq) {
        pendingFocusIdRef.current = item.id
        onSelect(item.id)
      }
    } catch {
      acToast.error(t('editing_style.install_failed'))
    } finally {
      setInstallingId(null)
    }
  }

  const renderTile = (entry: RowTileEntry, isDuplicate: boolean) => {
    const { item, stableKey, isPrimaryOccurrence } = entry
    const key = isDuplicate ? `${stableKey}::dup` : stableKey
    const isSelected = !isDuplicate && isPrimaryOccurrence && item.installed && item.id === selected
    const isInstalling = installingId === item.id
    const poster = posterForTemplate(item.id, item)
    const name = displayName(item)

    if (isSelected) {
      return (
        <button
          key={key}
          ref={node => { if (isPrimaryOccurrence && !isDuplicate) tileNodesRef.current[item.id] = node }}
          type="button"
          role="option"
          aria-selected="true"
          data-style-id={item.id}
          data-selected="true"
          data-installed="true"
          className="ac-glass-tile-wrap is-selected"
          onClick={() => handleSelectInstalled(item)}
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
            <span className="ac-glass-scrim ac-glass-scrim--always" data-testid="style-wall-active-badge">
              <span className="ac-glass-scrim__name" title={name}>{name}</span>
              <span className="ac-glass-chip ac-glass-chip--active">
                <span className="ac-glass-pill__dot" aria-hidden="true" />
                {t('home_wall.active_badge')}
              </span>
            </span>
          </span>
        </button>
      )
    }

    if (!item.installed) {
      return (
        <div
          key={key}
          ref={node => { if (isPrimaryOccurrence && !isDuplicate) tileNodesRef.current[item.id] = node }}
          role="option"
          aria-selected="false"
          aria-hidden={isDuplicate || undefined}
          tabIndex={isDuplicate ? -1 : 0}
          data-style-id={item.id}
          data-selected="false"
          data-installed="false"
          className={`ac-glass-tile ac-glass-tile--remote${isInstalling ? ' is-installing' : ''}`}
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
          <div className={`ac-glass-top-action${isInstalling ? ' is-always' : ''}`}>
            {isInstalling ? (
              <span className="ac-glass-chip ac-glass-chip--busy" data-testid="style-wall-installing-badge">
                <span className="ac-glass-spinner" aria-hidden="true" />
              </span>
            ) : (
              <button
                type="button"
                className="ac-glass-chip"
                data-testid="style-wall-download-btn"
                data-style-id={item.id}
                tabIndex={isDuplicate ? -1 : 0}
                disabled={Boolean(installingId)}
                onClick={event => {
                  event.stopPropagation()
                  void handleExplicitDownload(item)
                }}
              >
                ↓ {t('styles_lib.action_get')}
              </button>
            )}
          </div>
          <div className={`ac-glass-scrim${isInstalling ? ' ac-glass-scrim--always' : ''}`}>
            <span className="ac-glass-scrim__name" title={name}>{name}</span>
          </div>
        </div>
      )
    }

    return (
      <button
        key={key}
        ref={node => { if (isPrimaryOccurrence && !isDuplicate) tileNodesRef.current[item.id] = node }}
        type="button"
        role="option"
        aria-selected={item.id === selected}
        aria-hidden={isDuplicate || undefined}
        tabIndex={isDuplicate ? -1 : 0}
        data-style-id={item.id}
        data-selected={item.id === selected ? 'true' : 'false'}
        data-installed="true"
        className="ac-glass-tile"
        onClick={() => handleSelectInstalled(item)}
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
        <span className="ac-glass-top-action">
          <span className="ac-glass-chip">{t('styles_lib.action_use')}</span>
        </span>
        <span className="ac-glass-scrim">
          <span className="ac-glass-scrim__name" title={name}>{name}</span>
        </span>
      </button>
    )
  }

  return (
    <section
      className="ac-glass-stream"
      aria-label={t('styles_lib.title')}
      data-testid="home-style-curtain-wall"
    >
      <div className="ac-glass-stream__bar">
        <div className="ac-glass-stream__label">
          <strong>{t('styles_lib.title')}</strong>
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

      <div className="ac-glass-stream__stage" role="listbox" aria-label={t('styles_lib.title')}>
        <div className="ac-glass-stream__lane">
          <div className="ac-glass-stream__row ac-glass-stream__row--r1">
            {row1.map(entry => renderTile(entry, false))}
            {row1.map(entry => renderTile(entry, true))}
          </div>
        </div>
        <div className="ac-glass-stream__lane">
          <div className="ac-glass-stream__row ac-glass-stream__row--r2">
            {row2.map(entry => renderTile(entry, false))}
            {row2.map(entry => renderTile(entry, true))}
          </div>
        </div>
      </div>
    </section>
  )
}
