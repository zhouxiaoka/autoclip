import { useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { getLocale, t } from '../i18n'
import { acToast, Icon } from '../ui'
import { useFlag } from '../analytics/flags'
import {
  trackTemplateOverride,
  trackTemplatePickerShown,
  trackTemplatePreviewFailed,
  trackTemplatePreviewPlayed,
} from '../analytics/studio'
import { chosenTemplate } from '../features/studio/editingStyle'
import {
  assignPreview,
  CATEGORY_ORDER,
  categoryLabel,
  classifyPreviewError,
  fallbackPreviewUrl,
  itemCategory,
  previewUrl,
  resolveTemplateDisplayName,
  tryFallbackPreview,
} from '../features/studio/editingStyleCatalogUtils'
import { applyPosterFallback, loadStylePreview, posterForTemplate } from '../features/studio/editingStyleMedia'
import { readStyle } from '../features/studio/editingStyleSession'
import {
  importTemplateArchive,
  installRemoteTemplate,
  resolveLocalizedCopy,
  uninstallUserTemplate,
  useTemplateCatalog,
  type TemplateCatalogItem,
} from '../features/studio/templateCatalogClient'
import { readRememberedTemplate, writeRememberedTemplate } from '../features/studio/templateMemory'
import {
  nextProgressiveCount,
  sliceProgressiveItems,
  STYLES_LIBRARY_BATCH_SIZE,
} from '../features/studio/stylesLibraryPagination'
import { applyColdStartExplorationSlots } from '../features/studio/templateExploration'
import TemplateCloneModal from '../features/studio/TemplateCloneModal'
import './StylesLibraryPage.css'

type StatusFilter = 'all' | 'installed' | 'remote'

const LIBRARY_CATEGORY_ORDER = ['knowledge', 'interview', 'gaming', 'general'] as const

function buildSearchBlob(item: TemplateCatalogItem, locale: string): string {
  return [
    item.id,
    resolveTemplateDisplayName(item, locale, item.id),
    item.name?.zh || '',
    item.name?.en || '',
    resolveLocalizedCopy(item.desc, locale, ''),
    item.desc?.zh || '',
    item.desc?.en || '',
    ...(Array.isArray(item.tags) ? item.tags : []),
    item.category || '',
  ]
    .join('\n')
    .toLowerCase()
}

export default function StylesLibraryPage() {
  useTranslation()
  const locale = getLocale()
  const clonerEnabled = useFlag('studio_template_cloner_v1') === true
  const { items, installed, remote } = useTemplateCatalog()

  const [selectedId, setSelectedId] = useState<string>(() => chosenTemplate(readRememberedTemplate() ?? undefined))
  const [search, setSearch] = useState('')
  const [category, setCategory] = useState<string>('all')
  const [statusFilter, setStatusFilter] = useState<StatusFilter>('all')
  const [hoveredId, setHoveredId] = useState<string | null>(null)
  const [installingId, setInstallingId] = useState<string | null>(null)
  const [uninstallingId, setUninstallingId] = useState<string | null>(null)
  const [importing, setImporting] = useState(false)
  const [cloneOpen, setCloneOpen] = useState(false)
  const [visibleCount, setVisibleCount] = useState<number>(STYLES_LIBRARY_BATCH_SIZE)

  const videosRef = useRef<Record<string, HTMLVideoElement | null>>({})
  const fileInputRef = useRef<HTMLInputElement | null>(null)
  const loadMoreSentinelRef = useRef<HTMLDivElement | null>(null)
  const selectionSeqRef = useRef(0)
  const shownTrackedRef = useRef(false)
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
    const recommendedId = rec?.template || selectedId || 'editorial'
    const recItem = items.find(entry => entry.id === recommendedId)
    trackTemplatePickerShown({
      recommended: recommendedId,
      reason_code: rec ? rec.reason_code : 'default',
      ...(rec?.matcher_version ? { matcher_version: rec.matcher_version } : {}),
      ...(recItem?.source ? { template_source: recItem.source } : {}),
      exploration_slot: explorationIdsRef.current.has(recommendedId),
      flag_variant: 'styles_tab',
      source_kind: snap ? (snap.key.startsWith('file:') ? 'file' : 'link') : 'none',
      latency_ms: snap ? snap.latencyMs : 0,
    })
  }, [items, selectedId])

  const reducedMotion = useMemo(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return false
    return window.matchMedia('(prefers-reduced-motion: reduce)').matches
  }, [])

  useEffect(() => {
    if (!hoveredId || reducedMotion) return
    const item = items.find(entry => entry.id === hoveredId)
    if (!item) return
    let cancelled = false
    const snap = realRecommendation()
    const matcherVersion = snap?.result?.matcher_version
    const emitFail = (errorKind: string) => {
      if (cancelled || reportedFailRef.current.has(item.id)) return
      reportedFailRef.current.add(item.id)
      const rankIdx = orderedItemsRef.current.findIndex(entry => entry.id === item.id)
      trackTemplatePreviewFailed({
        template: item.id,
        error_kind: errorKind,
        template_source: item.source,
        ...(matcherVersion ? { matcher_version: matcherVersion } : {}),
        exploration_slot: explorationIdsRef.current.has(item.id),
        ...(rankIdx >= 0 ? { slot_index: rankIdx } : {}),
      })
    }
    void loadStylePreview(item.id, item).then(urls => {
      if (cancelled) return
      const node = videosRef.current[hoveredId]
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
        const rankIdx = orderedItemsRef.current.findIndex(entry => entry.id === item.id)
        trackTemplatePreviewPlayed({
          template: item.id,
          trigger: 'hover',
          first_frame_ms: begun ? Math.max(0, Math.round(performance.now() - begun)) : 0,
          ...(rankIdx >= 0 ? { candidate_rank: rankIdx + 1, slot_index: rankIdx } : {}),
          template_source: item.source,
          ...(item.collection ? { collection: item.collection } : {}),
          ...(item.archetype ? { archetype: item.archetype } : {}),
          exploration_slot: explorationIdsRef.current.has(item.id),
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
      const node = videosRef.current[hoveredId]
      if (node) {
        node.dataset.playing = '0'
        node.pause()
      }
    }
  }, [hoveredId, items, reducedMotion])

  const selectTemplate = (id: string, rank?: number, isExploration?: boolean, item?: TemplateCatalogItem) => {
    selectionSeqRef.current += 1
    if (id !== selectedId) {
      const snap = realRecommendation()
      trackTemplateOverride({
        from_template: selectedId,
        to_template: id,
        template: id,
        stage: 'pre_import',
        ...(item?.source ? { template_source: item.source } : {}),
        ...(typeof rank === 'number' && rank >= 1 ? { candidate_rank: rank, slot_index: rank - 1 } : {}),
        ...(item?.collection ? { collection: item.collection } : {}),
        ...(item?.archetype ? { archetype: item.archetype } : {}),
        ...(typeof isExploration === 'boolean' ? { exploration_slot: isExploration } : {}),
        ...(snap?.result?.matcher_version ? { matcher_version: snap.result.matcher_version } : {}),
        ...(snap?.result?.template ? { recommended: snap.result.template, recommended_template: snap.result.template } : {}),
      })
    }
    writeRememberedTemplate(id)
    setSelectedId(id)
  }

  const handleExplicitDownload = async (item: TemplateCatalogItem, rank?: number, isExploration?: boolean) => {
    if (installingId || item.installed) return
    const ownerSeq = ++selectionSeqRef.current
    setInstallingId(item.id)
    try {
      await installRemoteTemplate(item.id)
      if (selectionSeqRef.current === ownerSeq) {
        if (item.id !== selectedId) {
          const snap = realRecommendation()
          trackTemplateOverride({
            from_template: selectedId,
            to_template: item.id,
            template: item.id,
            stage: 'pre_import',
            template_source: item.source,
            ...(typeof rank === 'number' && rank >= 1 ? { candidate_rank: rank, slot_index: rank - 1 } : {}),
            ...(item.collection ? { collection: item.collection } : {}),
            ...(item.archetype ? { archetype: item.archetype } : {}),
            ...(typeof isExploration === 'boolean' ? { exploration_slot: isExploration } : {}),
            ...(snap?.result?.matcher_version ? { matcher_version: snap.result.matcher_version } : {}),
            ...(snap?.result?.template ? { recommended: snap.result.template, recommended_template: snap.result.template } : {}),
          })
        }
        writeRememberedTemplate(item.id)
        setSelectedId(item.id)
      }
      acToast.success(t('styles_lib.installed_toast', { name: resolveTemplateDisplayName(item, locale, item.id) }))
    } catch {
      acToast.error(t('editing_style.install_failed'))
    } finally {
      setInstallingId(null)
    }
  }

  const handleUninstall = async (item: TemplateCatalogItem) => {
    if (!item.removable || uninstallingId) return
    setUninstallingId(item.id)
    try {
      await uninstallUserTemplate(item.id)
      if (selectedId === item.id) {
        selectTemplate('editorial')
      }
      acToast.success(t('styles_lib.uninstalled_toast', { name: resolveTemplateDisplayName(item, locale, item.id) }))
    } catch {
      acToast.error(t('styles_lib.uninstall_failed'))
    } finally {
      setUninstallingId(null)
    }
  }

  const handleImportFile = async (file: File | null | undefined) => {
    if (!file || importing) return
    setImporting(true)
    try {
      const res = await importTemplateArchive(file)
      if (res.installed) selectTemplate(res.installed)
      acToast.success(t('style_share.imported_toast', { id: res.installed }))
    } catch (err) {
      acToast.error(err instanceof Error && err.message ? err.message : t('editing_style.install_failed'))
    } finally {
      setImporting(false)
    }
  }

  const handleDrop = async (event: React.DragEvent<HTMLDivElement>) => {
    const files = Array.from(event.dataTransfer?.files || [])
    const pack = files.find(f => /\.(autoclip-style(\.zip)?|zip)$/i.test(f.name))
    if (!pack) return
    event.preventDefault()
    event.stopPropagation()
    await handleImportFile(pack)
  }

  const mineCount = useMemo(() => items.filter(it => it.removable).length, [items])

  const categoryCounts = useMemo(() => {
    const counts: Record<string, number> = { all: items.length, mine: mineCount }
    for (const cat of CATEGORY_ORDER) counts[cat] = 0
    for (const it of items) {
      const cat = itemCategory(it)
      counts[cat] = (counts[cat] || 0) + 1
    }
    return counts
  }, [items, mineCount])

  const visibleCategories = useMemo(() => {
    const list: string[] = ['all']
    for (const cat of LIBRARY_CATEGORY_ORDER) {
      if ((categoryCounts[cat] || 0) > 0) list.push(cat)
    }
    if (mineCount > 0) list.push('mine')
    return list
  }, [categoryCounts, mineCount])

  const searchIndex = useMemo(() => {
    const map = new Map<string, string>()
    for (const item of items) {
      map.set(item.id, buildSearchBlob(item, locale))
    }
    return map
  }, [items, locale])

  const filteredItems = useMemo(() => {
    const q = search.trim().toLowerCase()
    return items.filter(item => {
      if (statusFilter === 'installed' && !item.installed) return false
      if (statusFilter === 'remote' && item.installed) return false
      if (category === 'mine') {
        if (!item.removable) return false
      } else if (category !== 'all') {
        if (itemCategory(item) !== category) return false
      }
      if (!q) return true
      return (searchIndex.get(item.id) || '').includes(q)
    })
  }, [items, statusFilter, category, search, searchIndex])

  const { items: orderedItems, explorationIds } = useMemo(
    () => applyColdStartExplorationSlots(filteredItems, {
      searchQuery: search,
      statusFilter,
      category,
    }),
    [filteredItems, search, statusFilter, category],
  )
  const orderedItemsRef = useRef(orderedItems)
  orderedItemsRef.current = orderedItems
  const explorationIdsRef = useRef(explorationIds)
  explorationIdsRef.current = explorationIds

  useEffect(() => {
    setVisibleCount(STYLES_LIBRARY_BATCH_SIZE)
  }, [search, category, statusFilter])

  const { visibleItems, remainingCount, hasMore } = useMemo(
    () => sliceProgressiveItems(orderedItems, visibleCount),
    [orderedItems, visibleCount],
  )

  useEffect(() => {
    if (!hasMore) return
    const sentinel = loadMoreSentinelRef.current
    if (!sentinel || typeof IntersectionObserver === 'undefined') return
    const observer = new IntersectionObserver(
      entries => {
        if (entries.some(entry => entry.isIntersecting)) {
          setVisibleCount(prev => nextProgressiveCount(prev, orderedItems.length))
        }
      },
      { rootMargin: '400px 0px' },
    )
    observer.observe(sentinel)
    return () => observer.disconnect()
  }, [hasMore, orderedItems.length])

  return (
    <div
      className="ac-styles-lib"
      data-testid="styles-library-page"
      onDragOver={event => {
        if (Array.from(event.dataTransfer?.items || []).some(i => i.kind === 'file')) {
          event.preventDefault()
        }
      }}
      onDrop={event => void handleDrop(event)}
    >
      <div className="ac-styles-lib__inner">
        <header className="ac-styles-lib__head">
          <div className="ac-styles-lib__title-block">
            <h1 className="ac-styles-lib__title">{t('styles_lib.title')}</h1>
            <p className="ac-styles-lib__subtitle">{t('styles_lib.subtitle')}</p>
          </div>
          <div className="ac-styles-lib__actions">
            <label className="ac-styles-lib__search">
              <span className="studio-sr">{t('styles_lib.search_placeholder')}</span>
              <input
                type="search"
                value={search}
                onChange={event => setSearch(event.target.value)}
                placeholder={t('styles_lib.search_placeholder')}
                data-testid="styles-lib-search"
              />
            </label>
            <input
              ref={fileInputRef}
              type="file"
              accept=".zip,.autoclip-style,.autoclip-style.zip"
              hidden
              onChange={event => {
                const picked = event.currentTarget.files?.[0]
                event.currentTarget.value = ''
                void handleImportFile(picked)
              }}
            />
            <button
              type="button"
              className="ac-styles-lib__btn"
              disabled={importing}
              onClick={() => fileInputRef.current?.click()}
              data-testid="styles-lib-import-btn"
            >
              {importing ? t('editing_style.installing') : t('styles_lib.import_pack')}
            </button>
            {clonerEnabled && (
              <button
                type="button"
                className="ac-styles-lib__btn ac-styles-lib__btn--cta"
                onClick={() => setCloneOpen(true)}
                data-testid="styles-lib-clone-btn"
              >
                + {t('styles_lib.clone_cta')}
              </button>
            )}
          </div>
        </header>

        <div className="ac-styles-lib__filters">
          <div className="ac-styles-lib__cats" role="tablist" aria-label={t('styles_lib.category_filter')}>
            {visibleCategories.map(cat => {
              const active = category === cat
              return (
                <button
                  key={cat}
                  type="button"
                  role="tab"
                  aria-selected={active}
                  data-testid={`styles-lib-cat-${cat}`}
                  className={`ac-styles-lib__cat-pill${active ? ' is-active' : ''}`}
                  onClick={() => setCategory(cat)}
                >
                  <span>{categoryLabel(cat)}</span>
                  <span className="ac-styles-lib__cat-count">{categoryCounts[cat] ?? 0}</span>
                </button>
              )
            })}
          </div>

          <div className="ac-styles-lib__status-seg" role="group" aria-label={t('styles_lib.status_filter')}>
            <button
              type="button"
              className={`ac-styles-lib__seg-btn${statusFilter === 'all' ? ' is-active' : ''}`}
              aria-pressed={statusFilter === 'all'}
              data-testid="styles-lib-status-all"
              onClick={() => setStatusFilter('all')}
            >
              {t('styles_lib.status_all')}
            </button>
            <button
              type="button"
              className={`ac-styles-lib__seg-btn${statusFilter === 'installed' ? ' is-active' : ''}`}
              aria-pressed={statusFilter === 'installed'}
              data-testid="styles-lib-status-installed"
              onClick={() => setStatusFilter('installed')}
            >
              {t('styles_lib.status_installed', { count: installed.length })}
            </button>
            <button
              type="button"
              className={`ac-styles-lib__seg-btn${statusFilter === 'remote' ? ' is-active' : ''}`}
              aria-pressed={statusFilter === 'remote'}
              data-testid="styles-lib-status-remote"
              onClick={() => setStatusFilter('remote')}
            >
              {t('styles_lib.status_remote', { count: remote.length })}
            </button>
          </div>
        </div>

        {filteredItems.length === 0 ? (
          <div className="ac-styles-lib__empty" data-testid="styles-lib-empty">
            <strong>{t('styles_lib.empty_title')}</strong>
            <span>{t('styles_lib.empty_hint')}</span>
            <button
              type="button"
              className="ac-styles-lib__btn"
              onClick={() => {
                setSearch('')
                setCategory('all')
                setStatusFilter('all')
              }}
            >
              {t('styles_lib.reset_filters')}
            </button>
          </div>
        ) : (
          <>
            <div className="ac-styles-lib__grid" data-testid="styles-lib-grid">
              {visibleItems.map((item, idx) => {
              const name = resolveTemplateDisplayName(item, locale, item.id)
              const poster = posterForTemplate(item.id, item)
              const isSelected = item.installed && item.id === selectedId
              const isInstalling = installingId === item.id
              const isUninstalling = uninstallingId === item.id
              const catLabel = categoryLabel(itemCategory(item))
              const rank = idx + 1
              const isExploration = explorationIds.has(item.id)

              return (
                <article
                  key={item.id}
                  className={`ac-styles-card${isSelected ? ' is-selected' : ''}${isInstalling ? ' is-installing' : ''}`}
                  data-testid="styles-lib-card"
                  data-style-id={item.id}
                  data-installed={item.installed ? 'true' : 'false'}
                  data-selected={isSelected ? 'true' : 'false'}
                  data-exploration-slot={isExploration ? 'true' : undefined}
                  onMouseEnter={() => setHoveredId(item.id)}
                  onMouseLeave={() => setHoveredId(prev => prev === item.id ? null : prev)}
                  onFocus={() => setHoveredId(item.id)}
                  onBlur={event => {
                    if (!event.currentTarget.contains(event.relatedTarget as Node | null)) {
                      setHoveredId(prev => prev === item.id ? null : prev)
                    }
                  }}
                >
                  <div
                    className={`ac-styles-card__frame${isSelected ? ' is-selected' : ''}${item.installed ? ' is-clickable' : ''}`}
                    onClick={item.installed ? () => selectTemplate(item.id, rank, isExploration, item) : undefined}
                  >
                    <img
                      className="ac-styles-card__poster"
                      src={poster}
                      alt={name}
                      loading="lazy"
                      decoding="async"
                      draggable={false}
                      onError={event => applyPosterFallback?.(event.currentTarget, item.id, item)}
                    />
                    <video
                      ref={node => { videosRef.current[item.id] = node }}
                      className="ac-styles-card__video"
                      muted
                      loop
                      playsInline
                      preload="none"
                      aria-hidden="true"
                    />

                    <div className={`ac-styles-card__scrim${isSelected || isInstalling ? ' is-always' : ''}`}>
                      <div className="ac-styles-card__scrim-actions">
                        {isInstalling ? (
                          <span className="ac-styles-card__chip ac-styles-card__chip--busy" data-testid="styles-lib-installing-badge">
                            <span className="ac-styles-card__spinner" aria-hidden="true" />
                          </span>
                        ) : item.installed ? (
                          <>
                            <button
                              type="button"
                              className={`ac-styles-card__chip${isSelected ? ' is-active' : ''}`}
                              data-testid={isSelected ? 'styles-lib-active-badge' : 'styles-lib-use-btn'}
                              data-style-id={item.id}
                              onClick={event => {
                                event.stopPropagation()
                                selectTemplate(item.id, rank, isExploration, item)
                              }}
                            >
                              {isSelected ? (
                                <>
                                  <span className="ac-styles-card__active-dot" aria-hidden="true" />
                                  <span>{t('home_wall.active_badge')}</span>
                                </>
                              ) : (
                                t('styles_lib.action_use')
                              )}
                            </button>
                            {item.removable && (
                              <button
                                type="button"
                                className="ac-styles-card__icon-btn ac-styles-card__icon-btn--danger"
                                aria-label={t('styles_lib.uninstall_style')}
                                title={t('styles_lib.uninstall_style')}
                                disabled={isUninstalling}
                                data-testid="styles-lib-uninstall-btn"
                                data-style-id={item.id}
                                onClick={event => {
                                  event.stopPropagation()
                                  void handleUninstall(item)
                                }}
                              >
                                <Icon.Trash size={13} />
                              </button>
                            )}
                          </>
                        ) : (
                          <button
                            type="button"
                            className="ac-styles-card__chip"
                            data-testid="styles-lib-download-btn"
                            data-style-id={item.id}
                            disabled={Boolean(installingId)}
                            onClick={event => {
                              event.stopPropagation()
                              void handleExplicitDownload(item, rank, isExploration)
                            }}
                          >
                            ↓ {t('styles_lib.action_get')}
                          </button>
                        )}
                      </div>
                    </div>
                  </div>

                  <div className="ac-styles-card__meta">
                    <span className="ac-styles-card__name" title={name}>{name}</span>
                    <span className="ac-styles-card__meta-right">
                      <span>{catLabel}</span>
                      <span aria-hidden="true">·</span>
                      <span
                        className={`ac-styles-card__state${item.installed ? ' is-installed' : ' is-remote'}`}
                        data-testid="styles-lib-card-state"
                      >
                        {item.installed ? t('styles_lib.badge_installed') : t('styles_lib.badge_cloud')}
                      </span>
                    </span>
                  </div>
                </article>
              )
            })}
            </div>
            {hasMore && (
              <div
                ref={loadMoreSentinelRef}
                className="ac-styles-lib__load-more"
                data-testid="styles-lib-load-more-wrap"
              >
                <button
                  type="button"
                  className="ac-styles-lib__btn"
                  data-testid="styles-lib-load-more-btn"
                  onClick={() => setVisibleCount(prev => nextProgressiveCount(prev, filteredItems.length))}
                >
                  {t('styles_lib.load_more', { remaining: remainingCount })}
                </button>
              </div>
            )}
          </>
        )}
      </div>

      <TemplateCloneModal
        open={cloneOpen}
        onClose={() => setCloneOpen(false)}
        onSaved={id => {
          setCloneOpen(false)
          selectTemplate(id)
        }}
      />
    </div>
  )
}
