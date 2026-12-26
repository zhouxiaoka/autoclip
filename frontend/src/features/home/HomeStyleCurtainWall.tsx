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
import {
  applyPosterFallback,
  fallbackPosterForTemplate,
  loadStylePreview,
  posterForTemplate,
  SHOWCASE_POSTER_POOL,
} from '../studio/editingStyleMedia'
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
  posterSrc?: string
  fallbackPoster?: string
}

const MAX_STREAM_TILES = 30

/** Round-robin across collections so the dual-row curtain showcases all 15 series immediately. */
function interleaveCollections(items: TemplateCatalogItem[], limit: number): TemplateCatalogItem[] {
  if (items.length <= 1 || limit <= 0) return items.slice(0, Math.max(0, limit))
  const buckets = new Map<string, TemplateCatalogItem[]>()
  for (const item of items) {
    const key = item.collection || item.category || 'general'
    const list = buckets.get(key)
    if (list) list.push(item)
    else buckets.set(key, [item])
  }
  const queues = Array.from(buckets.values())
  const out: TemplateCatalogItem[] = []
  let idx = 0
  while (out.length < limit) {
    let progressed = false
    for (const q of queues) {
      if (idx < q.length) {
        out.push(q[idx])
        progressed = true
        if (out.length >= limit) break
      }
    }
    if (!progressed) break
    idx += 1
  }
  return out
}

function fallbackPosterKey(item: TemplateCatalogItem): string {
  if (typeof fallbackPosterForTemplate === 'function') {
    return fallbackPosterForTemplate(item.id, item)
  }
  return posterForTemplate(item.id, item)
}

function staggerAdjacentPosters(
  list: TemplateCatalogItem[],
  lockedIndex = -1,
): TemplateCatalogItem[] {
  if (list.length < 3) return list
  const out = [...list]
  const posterOf = (item: TemplateCatalogItem) => fallbackPosterKey(item)

  const swapNonColliding = (targetIdx: number, forbiddenA: string, forbiddenB: string | null) => {
    let swapIdx = -1
    for (let j = 0; j < out.length; j += 1) {
      if (j === targetIdx || j === lockedIndex) continue
      const candPoster = posterOf(out[j])
      if (candPoster === forbiddenA || candPoster === forbiddenB) continue
      const targetPoster = posterOf(out[targetIdx])
      const jLeft = j > 0 ? posterOf(out[j - 1]) : null
      const jRight = j + 1 < out.length ? posterOf(out[j + 1]) : null
      if (targetPoster !== jLeft && targetPoster !== jRight) {
        swapIdx = j
        break
      }
    }
    if (swapIdx === -1) {
      for (let j = targetIdx + 1; j < out.length; j += 1) {
        if (j === lockedIndex) continue
        const candPoster = posterOf(out[j])
        if (candPoster !== forbiddenA && candPoster !== forbiddenB) {
          swapIdx = j
          break
        }
      }
    }
    if (swapIdx !== -1) {
      const tmp = out[targetIdx]
      out[targetIdx] = out[swapIdx]
      out[swapIdx] = tmp
    }
  }

  for (let i = 1; i < out.length; i += 1) {
    const prevPoster = posterOf(out[i - 1])
    if (posterOf(out[i]) !== prevPoster) continue
    if (i === lockedIndex) {
      const leftOfPrev = i - 2 >= 0 ? posterOf(out[i - 2]) : null
      swapNonColliding(i - 1, posterOf(out[i]), leftOfPrev)
      continue
    }
    const nextPoster = i + 1 < out.length ? posterOf(out[i + 1]) : null
    swapNonColliding(i, prevPoster, nextPoster)
  }

  // Avoid duplicate poster across the seamless marquee loop boundary (last tile -> first tile).
  const lastIdx = out.length - 1
  if (out.length > 2 && lastIdx !== lockedIndex && posterOf(out[lastIdx]) === posterOf(out[0])) {
    swapNonColliding(lastIdx, posterOf(out[0]), posterOf(out[lastIdx - 1]))
  }

  return out
}

/**
 * Split up to MAX_STREAM_TILES representative templates into 2 balanced rows
 * (preserving 60fps even when the catalog scales to 100-500+ styles) while
 * guaranteeing the initial anchor template sits prominently near the center of
 * Row 1 (index 3) and attaching stable occurrence-based keys.
 */
export function buildDualRows(
  allItems: TemplateCatalogItem[],
  selectedId: string,
): { row1: RowTileEntry[]; row2: RowTileEntry[] } {
  if (!allItems.length) return { row1: [], row2: [] }
  const selectedItem = allItems.find(item => item.id === selectedId) || allItems[0]
  const rest = interleaveCollections(
    allItems.filter(item => item.id !== selectedItem.id),
    Math.max(0, MAX_STREAM_TILES - 1),
  )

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
  const posterOf = (item: TemplateCatalogItem) => fallbackPosterKey(item)
  const padRow = (src: TemplateCatalogItem[], minCount: number) => {
    if (!src.length) return []
    const out = [...src]
    let cursor = 0
    while (out.length < minCount) {
      const prevPoster = posterOf(out[out.length - 1])
      const firstPoster = posterOf(out[0])
      const isFinalSlot = out.length === minCount - 1
      let picked: TemplateCatalogItem | null = null
      for (let offset = 0; offset < allItems.length; offset += 1) {
        const cand = allItems[(cursor + offset) % allItems.length]
        const candPoster = posterOf(cand)
        if (candPoster !== prevPoster && (!isFinalSlot || candPoster !== firstPoster)) {
          picked = cand
          cursor = (cursor + offset + 1) % allItems.length
          break
        }
      }
      if (!picked) {
        picked = allItems[cursor % allItems.length]
        cursor = (cursor + 1) % allItems.length
      }
      out.push(picked)
    }
    return out
  }

  const row1Padded = staggerAdjacentPosters(padRow(row1Raw, 10), insertAt)
  const row2Padded = staggerAdjacentPosters(padRow(row2Raw.length ? row2Raw : rest, 10))

  // Assign distinct showcase fallback posters across all visible tiles so offline / weak-network
  // renders 20+ unique art-directed covers across both rows with zero repeated faces.
  const pool = Array.isArray(SHOWCASE_POSTER_POOL) ? SHOWCASE_POSTER_POOL : []
  const usedPrimary = new Set<string>()
  const usedFallback = new Set<string>()
  const selectedPrimary = posterForTemplate(selectedItem.id, selectedItem)
  const selectedFallback = fallbackPosterKey(selectedItem)
  if (selectedPrimary) usedPrimary.add(selectedPrimary)
  if (selectedFallback) usedFallback.add(selectedFallback)

  let poolCursor = 0
  const claimFromPool = (used: Set<string>): string | undefined => {
    if (!pool.length) return undefined
    for (let offset = 0; offset < pool.length; offset += 1) {
      const cand = pool[(poolCursor + offset) % pool.length]
      if (cand && !used.has(cand)) {
        poolCursor = (poolCursor + offset + 1) % pool.length
        used.add(cand)
        return cand
      }
    }
    const cand = pool[poolCursor % pool.length]
    poolCursor = (poolCursor + 1) % pool.length
    return cand
  }

  const seen = new Map<string, number>()
  const tagEntries = (list: TemplateCatalogItem[]): RowTileEntry[] => list.map(item => {
    const occ = seen.get(item.id) ?? 0
    seen.set(item.id, occ + 1)
    const isPrimaryOccurrence = occ === 0
    if (isPrimaryOccurrence && item.id === selectedItem.id) {
      return {
        item,
        stableKey: `${item.id}::occ-${occ}`,
        isPrimaryOccurrence,
        posterSrc: selectedPrimary,
        fallbackPoster: selectedFallback,
      }
    }

    const naturalPrimary = posterForTemplate(item.id, item)
    const naturalFallback = fallbackPosterKey(item)
    const hasDistinctRemote = isPrimaryOccurrence && Boolean(item.poster_url) && naturalPrimary !== naturalFallback

    let fallbackPoster = naturalFallback
    if (!fallbackPoster || usedFallback.has(fallbackPoster)) {
      fallbackPoster = claimFromPool(usedFallback) || naturalFallback
    } else {
      usedFallback.add(fallbackPoster)
    }

    let posterSrc = naturalPrimary
    if (hasDistinctRemote) {
      usedPrimary.add(posterSrc)
    } else if (!posterSrc || usedPrimary.has(posterSrc)) {
      // Offline or padded occurrence: prefer a unique unused poster from the 24-poster showcase pool.
      if (fallbackPoster && !usedPrimary.has(fallbackPoster)) {
        posterSrc = fallbackPoster
        usedPrimary.add(posterSrc)
      } else {
        posterSrc = claimFromPool(usedPrimary) || fallbackPoster || naturalPrimary
      }
    } else {
      usedPrimary.add(posterSrc)
    }

    return {
      item,
      stableKey: `${item.id}::occ-${occ}`,
      isPrimaryOccurrence,
      posterSrc,
      fallbackPoster,
    }
  })

  return {
    row1: tagEntries(row1Padded),
    row2: tagEntries(row2Padded),
  }
}

function wallItemSupportsAspect(item: TemplateCatalogItem, aspect: 'portrait' | 'landscape'): boolean {
  if (Array.isArray(item.aspects) && item.aspects.length > 0) {
    return item.aspects.includes(aspect)
  }
  if (item.id === 'classic') return true
  const isLandscapeSlug = /_16x9$|_landscape$|^landscape_/.test(item.id)
  return aspect === 'landscape' ? isLandscapeSlug : !isLandscapeSlug
}

export default function HomeStyleCurtainWall({
  aspectMode = 'portrait',
  selectedId,
  selectedLandscapeId,
  onSelect,
  onSelectLandscape,
  onOpenClone,
  onOpenAllStyles,
  onOpenStylesForAspect,
  clonerEnabled = true,
}: {
  aspectMode?: 'portrait' | 'landscape' | 'dual'
  selectedId: string | undefined
  selectedLandscapeId?: string | undefined
  onSelect: (id: HtmlTemplateChoice) => void
  onSelectLandscape?: (id: HtmlTemplateChoice) => void
  onOpenClone: () => void
  onOpenAllStyles?: () => void
  onOpenStylesForAspect?: (aspect: 'featured' | 'landscape' | 'portrait') => void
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
    const poster = entry.posterSrc || posterForTemplate(item.id, item)
    const fallbackPoster = entry.fallbackPoster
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
            <img
              className="ac-glass-tile__poster"
              src={poster}
              alt={name}
              loading="eager"
              draggable={false}
              onError={event => applyPosterFallback?.(event.currentTarget, item.id, item, fallbackPoster)}
            />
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
          <img
            className="ac-glass-tile__poster"
            src={poster}
            alt={name}
            loading="lazy"
            decoding="async"
            draggable={false}
            onError={event => applyPosterFallback?.(event.currentTarget, item.id, item, fallbackPoster)}
          />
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
        <img
          className="ac-glass-tile__poster"
          src={poster}
          alt={name}
          loading="lazy"
          decoding="async"
          draggable={false}
          onError={event => applyPosterFallback?.(event.currentTarget, item.id, item, fallbackPoster)}
        />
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

  const landscapeItems = useMemo(() => items.filter(it => wallItemSupportsAspect(it, 'landscape')), [items])
  const portraitItems = useMemo(() => {
    const list = items.filter(it => wallItemSupportsAspect(it, 'portrait'))
    return list.length ? list : items
  }, [items])
  const activeLandscapeId = selectedLandscapeId
    || landscapeItems.find(it => it.id === 'editorial_landscape')?.id
    || landscapeItems.find(it => it.installed)?.id
    || 'classic'

  const handleSelectLandscapeInstalled = (item: TemplateCatalogItem) => {
    if (!item.installed) return
    onSelectLandscape?.(item.id)
  }

  const handleDownloadLandscape = async (item: TemplateCatalogItem) => {
    if (installingId || item.installed) return
    setInstallingId(item.id)
    try {
      await installRemoteTemplate(item.id)
      onSelectLandscape?.(item.id)
      acToast.success(t('styles_lib.installed_toast', { name: resolveTemplateDisplayName(item, locale, item.id) }))
    } catch {
      acToast.error(t('editing_style.install_failed'))
    } finally {
      setInstallingId(null)
    }
  }

  const landscapeMarqueeEntries = useMemo(() => {
    if (!landscapeItems.length) return []
    const minTiles = 8
    const out: { item: TemplateCatalogItem; stableKey: string; isPrimaryOccurrence: boolean }[] = []
    const seen = new Map<string, number>()
    const count = Math.max(landscapeItems.length, minTiles)
    for (let i = 0; i < count; i += 1) {
      const item = landscapeItems[i % landscapeItems.length]
      const occ = seen.get(item.id) ?? 0
      seen.set(item.id, occ + 1)
      out.push({ item, stableKey: `ls-${item.id}::occ-${occ}`, isPrimaryOccurrence: occ === 0 })
    }
    return out
  }, [landscapeItems])

  const renderLandscapeTile = (
    entry: { item: TemplateCatalogItem; stableKey: string; isPrimaryOccurrence: boolean },
    isDuplicate: boolean,
  ) => {
    const { item, stableKey, isPrimaryOccurrence } = entry
    const key = isDuplicate ? `${stableKey}-dup` : stableKey
    const name = resolveTemplateDisplayName(item, locale, item.id)
    const isSelected = !isDuplicate && isPrimaryOccurrence && item.installed && item.id === activeLandscapeId
    const isInstalling = installingId === item.id
    const poster = posterForTemplate(item.id, item, 'landscape')
    if (!item.installed) {
      return (
        <div
          key={key}
          role="option"
          aria-selected="false"
          aria-hidden={isDuplicate || undefined}
          tabIndex={isDuplicate ? -1 : 0}
          data-testid={!isDuplicate && isPrimaryOccurrence ? 'home-wall-landscape-card' : undefined}
          data-style-id={item.id}
          data-selected="false"
          data-installed="false"
          className={`ac-glass-tile ac-glass-tile--landscape ac-glass-tile--remote${isInstalling ? ' is-installing' : ''}`}
        >
          <img
            className="ac-glass-tile__poster"
            src={poster}
            alt={name}
            loading="lazy"
            decoding="async"
            draggable={false}
            onError={event => applyPosterFallback?.(event.currentTarget, item.id, item)}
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
                  void handleDownloadLandscape(item)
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
        type="button"
        role="option"
        aria-selected={isSelected}
        aria-hidden={isDuplicate || undefined}
        tabIndex={isDuplicate ? -1 : 0}
        data-testid={!isDuplicate && isPrimaryOccurrence ? 'home-wall-landscape-card' : undefined}
        data-style-id={item.id}
        data-selected={isSelected ? 'true' : 'false'}
        data-installed="true"
        className={`ac-glass-tile ac-glass-tile--landscape${isSelected ? ' is-selected' : ''}`}
        onClick={() => handleSelectLandscapeInstalled(item)}
      >
        <img
          className="ac-glass-tile__poster"
          src={poster}
          alt={name}
          loading="lazy"
          decoding="async"
          draggable={false}
          onError={event => applyPosterFallback?.(event.currentTarget, item.id, item)}
        />
        {!isSelected && (
          <span className="ac-glass-top-action">
            <span className="ac-glass-chip">{t('styles_lib.action_use_landscape')}</span>
          </span>
        )}
        <span className={`ac-glass-scrim${isSelected ? ' ac-glass-scrim--always' : ''}`} data-testid={isSelected ? 'style-wall-active-badge' : undefined}>
          <span className="ac-glass-scrim__name" title={name}>{name}</span>
          {isSelected && (
            <span className="ac-glass-chip ac-glass-chip--active">
              <span className="ac-glass-pill__dot" aria-hidden="true" />
              {t('home_wall.active_badge')}
            </span>
          )}
        </span>
      </button>
    )
  }

  const wallTotalCount = aspectMode === 'landscape'
    ? landscapeItems.length
    : aspectMode === 'portrait'
      ? portraitItems.length
      : items.length
  const targetLibraryAspect: 'featured' | 'landscape' | 'portrait' = aspectMode === 'dual' ? 'featured' : aspectMode

  return (
    <section
      className="ac-glass-stream"
      aria-label={t('styles_lib.title')}
      data-testid="home-style-curtain-wall"
      data-aspect-mode={aspectMode}
    >
      <div className="ac-glass-stream__bar">
        <div className="ac-glass-stream__label">
          <strong>{t('styles_lib.title')}</strong>
          {aspectMode === 'landscape' && (
            <span className="ac-glass-stream__aspect-tag">{t('styles_lib.aspect_landscape_kicker')}</span>
          )}
          {aspectMode === 'dual' && (
            <span className="ac-glass-stream__aspect-tag">{t('styles_lib.dual_aspect_kicker')}</span>
          )}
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
          {(onOpenStylesForAspect || onOpenAllStyles) && (
            <button
              type="button"
              className="ac-glass-stream__link ac-glass-stream__link--strong"
              onClick={() => (onOpenStylesForAspect ? onOpenStylesForAspect(targetLibraryAspect) : onOpenAllStyles?.())}
              data-testid="home-wall-all-btn"
            >
              {t('home_wall.view_all_stream', { count: wallTotalCount })}
            </button>
          )}
        </div>
      </div>

      {aspectMode === 'landscape' ? (
        <div className="ac-glass-stream__stage" role="listbox" aria-label={t('styles_lib.aspect_landscape_kicker')}>
          <div className="ac-glass-stream__lane" data-testid="home-wall-landscape-grid">
            <div className="ac-glass-stream__row ac-glass-stream__row--r1 ac-glass-stream__row--landscape">
              {landscapeMarqueeEntries.map(entry => renderLandscapeTile(entry, false))}
              {landscapeMarqueeEntries.map(entry => renderLandscapeTile(entry, true))}
            </div>
          </div>
        </div>
      ) : aspectMode === 'dual' ? (
        <div className="ac-glass-dual-wrap" data-testid="home-wall-dual-wrap">
          {landscapeMarqueeEntries.length > 0 && (
            <div className="ac-glass-dual-block">
              <div className="ac-glass-dual-subhead">{t('styles_lib.section_featured_landscape')}</div>
              <div className="ac-glass-stream__stage" role="listbox" aria-label={t('styles_lib.aspect_landscape_kicker')}>
                <div className="ac-glass-stream__lane" data-testid="home-wall-landscape-grid">
                  <div className="ac-glass-stream__row ac-glass-stream__row--r1 ac-glass-stream__row--landscape">
                    {landscapeMarqueeEntries.map(entry => renderLandscapeTile(entry, false))}
                    {landscapeMarqueeEntries.map(entry => renderLandscapeTile(entry, true))}
                  </div>
                </div>
              </div>
            </div>
          )}
          <div className="ac-glass-dual-block">
            <div className="ac-glass-dual-subhead">{t('styles_lib.section_featured_portrait')}</div>
            <div className="ac-glass-stream__stage" role="listbox" aria-label={t('styles_lib.aspect_portrait_kicker')}>
              <div className="ac-glass-stream__lane">
                <div className="ac-glass-stream__row ac-glass-stream__row--r2">
                  {row1.map(entry => renderTile(entry, false))}
                  {row1.map(entry => renderTile(entry, true))}
                </div>
              </div>
            </div>
          </div>
        </div>
      ) : (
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
      )}
    </section>
  )
}
