import { useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { getLocale, t } from '../../i18n'
import { acToast } from '../../ui'
import {
  trackTemplateOverride,
  trackTemplatePickerShown,
  trackTemplatePreviewFailed,
  trackTemplatePreviewPlayed,
} from '../../analytics/studio'
import { telemetryId } from '../../analytics/workflow'
import { chosenTemplate, type HtmlTemplateChoice } from '../studio/editingStyle'
import {
  assignPreview,
  classifyPreviewError,
  fallbackPreviewUrl,
  previewUrl,
  resolveTemplateDisplayName,
  tryFallbackPreview,
} from '../studio/editingStyleCatalogUtils'
import { loadStylePreview, posterForTemplate } from '../studio/editingStyleMedia'
import { readStyle } from '../studio/editingStyleSession'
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

const MAX_STREAM_TILES = 30

/**
 * Split up to MAX_STREAM_TILES representative templates into 2 balanced rows
 * (preserving 60fps even when the catalog scales to 100-500+ styles) while
 * guaranteeing the initial anchor template sits prominently near the center of
 * Row 1 (index 3) and attaching stable occurrence-based keys.
 */
function buildDualRows(
  allItems: TemplateCatalogItem[],
  selectedId: string,
): { row1: RowTileEntry[]; row2: RowTileEntry[] } {
  if (!allItems.length) return { row1: [], row2: [] }
  const selectedItem = allItems.find(item => item.id === selectedId) || allItems[0]
  const rest = allItems
    .filter(item => item.id !== selectedItem.id)
    .slice(0, Math.max(0, MAX_STREAM_TILES - 1))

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
  onOpenAllStyles,
  clonerEnabled = true,
}: {
  selectedId: string | undefined
  onSelect: (id: HtmlTemplateChoice) => void
  onOpenClone: () => void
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
  const shownTrackedRef = useRef(false)
  const flowIdRef = useRef<string>(typeof telemetryId === 'function' ? telemetryId() : '')
  const reportedPlayRef = useRef<Set<string>>(new Set())
  const reportedFailRef = useRef<Set<string>>(new Set())

  const realRecommendation = () => {
    const snap = typeof readStyle === 'function' ? readStyle() : null
    if (!snap || snap.status !== 'ready' || !snap.result) return null
    if (!snap.key || (!snap.key.startsWith('file:') && !snap.key.startsWith('url:'))) return null
    if (snap.result.reason_code === 'timeout') return null
    return snap
  }

  useEffect(() => {
    if (shownTrackedRef.current || items.length === 0) return
    shownTrackedRef.current = true
    const snap = realRecommendation()
    const rec = snap?.result
    const recommendedId = rec?.template || initialAnchorIdRef.current || 'editorial'
    const recItem = items.find(entry => entry.id === recommendedId)
    trackTemplatePickerShown({
      recommended: recommendedId,
      reason_code: rec ? rec.reason_code : 'default',
      ...(rec?.matcher_version ? { matcher_version: rec.matcher_version } : {}),
      ...(recItem?.source ? { template_source: recItem.source } : {}),
      exploration_slot: false,
      flag_variant: 'home_strip',
      source_kind: snap ? (snap.key.startsWith('file:') ? 'file' : 'link') : 'none',
      latency_ms: snap ? snap.latencyMs : 0,
    })
  }, [items])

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

  // Freeze visual row ordering for the session so selecting or finishing a download
  // NEVER yanks the card out from under the user's cursor.
  const { row1, row2 } = useMemo(
    () => buildDualRows(items, initialAnchorIdRef.current),
    [items],
  )

  const rankById = useMemo(() => {
    const map = new Map<string, number>()
    let rank = 1
    for (const entry of [...row1, ...row2]) {
      if (!map.has(entry.item.id)) {
        map.set(entry.item.id, rank)
        rank += 1
      }
    }
    return map
  }, [row1, row2])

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
    const snap = realRecommendation()
    const matcherVersion = snap?.result?.matcher_version
    const rank = rankById.get(item.id)
    const slotIndex = typeof rank === 'number' && rank >= 1 ? rank - 1 : undefined
    const emitFail = (errorKind: string) => {
      if (cancelled || reportedFailRef.current.has(item.id)) return
      reportedFailRef.current.add(item.id)
      trackTemplatePreviewFailed({
        template: item.id,
        error_kind: errorKind,
        template_source: item.source,
        ...(matcherVersion ? { matcher_version: matcherVersion } : {}),
        exploration_slot: false,
        ...(slotIndex !== undefined ? { slot_index: slotIndex } : {}),
      })
    }
    void loadStylePreview(item.id, item).then(urls => {
      if (cancelled) return
      const node = videosRef.current[hoveredKey]
      const src = previewUrl(node, urls)
      if (!node || !src) return
      assignPreview(node, src, fallbackPreviewUrl(src, urls))
      node.muted = true
      const begun = typeof performance !== 'undefined' ? performance.now() : 0
      const emitPlay = () => {
        if (cancelled) return
        node.dataset.playing = '1'
        if (reportedPlayRef.current.has(item.id)) return
        reportedPlayRef.current.add(item.id)
        trackTemplatePreviewPlayed({
          template: item.id,
          trigger: 'hover',
          first_frame_ms: begun ? Math.max(0, Math.round(performance.now() - begun)) : 0,
          ...(rank ? { candidate_rank: rank } : {}),
          ...(slotIndex !== undefined ? { slot_index: slotIndex } : {}),
          template_source: item.source,
          ...(item.collection ? { collection: item.collection } : {}),
          ...(item.archetype ? { archetype: item.archetype } : {}),
          exploration_slot: false,
          ...(matcherVersion ? { matcher_version: matcherVersion } : {}),
          is_recommended: item.id === snap?.result?.template,
        })
      }
      const handlePlayError = (err: unknown) => {
        node.dataset.playing = '0'
        const errName = err instanceof Error ? err.name : (err && typeof err === 'object' && 'name' in err ? String((err as { name?: unknown }).name || '') : '')
        if (cancelled || errName === 'AbortError' || errName === 'NotAllowedError') return
        if (tryFallbackPreview(node)) {
          node.play().then(emitPlay).catch((fallbackErr: unknown) => {
            const fbName = fallbackErr instanceof Error ? fallbackErr.name : ''
            if (cancelled || fbName === 'AbortError' || fbName === 'NotAllowedError') return
            const kind = classifyPreviewError(node.error?.code)
            if (kind) emitFail(kind)
          })
          return
        }
        const kind = classifyPreviewError(node.error?.code)
        if (kind) emitFail(kind)
      }
      node.play().then(emitPlay).catch(handlePlayError)
    }).catch(() => {
      emitFail('unknown')
    })
    return () => {
      cancelled = true
      const node = videosRef.current[hoveredKey]
      if (node) {
        node.dataset.playing = '0'
        node.pause()
      }
    }
  }, [hoveredKey, items, rankById, reducedMotion])

  const displayName = (item: TemplateCatalogItem): string => (
    resolveTemplateDisplayName(item, locale, item.id)
  )

  const emitOverrideIfChanged = (item: TemplateCatalogItem) => {
    if (item.id === selected) return
    const snap = realRecommendation()
    const rank = rankById.get(item.id)
    trackTemplateOverride({
      from_template: selected,
      to_template: item.id,
      template: item.id,
      stage: 'pre_import',
      template_source: item.source,
      ...(rank ? { candidate_rank: rank, slot_index: rank - 1 } : {}),
      ...(item.collection ? { collection: item.collection } : {}),
      ...(item.archetype ? { archetype: item.archetype } : {}),
      exploration_slot: false,
      ...(snap?.result?.matcher_version ? { matcher_version: snap.result.matcher_version } : {}),
      ...(snap?.result?.template ? { recommended: snap.result.template, recommended_template: snap.result.template } : {}),
      ...(flowIdRef.current ? { flow_id: flowIdRef.current } : {}),
    })
  }

  const handleSelectInstalled = (item: TemplateCatalogItem) => {
    if (!item.installed) return
    selectionSeqRef.current += 1
    pendingFocusIdRef.current = item.id
    emitOverrideIfChanged(item)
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
        emitOverrideIfChanged(item)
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
    const isSelected = !isDuplicate && isPrimaryOccurrence && item.id === selected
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
          data-installed={item.installed ? 'true' : 'false'}
          className="ac-glass-tile-wrap is-selected"
          onClick={() => (item.installed ? handleSelectInstalled(item) : void handleExplicitDownload(item))}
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
          <img className="ac-glass-tile__poster" src={poster} alt={name} loading="lazy" decoding="async" draggable={false} />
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
        <img className="ac-glass-tile__poster" src={poster} alt={name} loading="lazy" decoding="async" draggable={false} />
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
