import { useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { getLocale, t } from '../i18n'
import { acToast, Icon } from '../ui'
import { useFlag } from '../analytics/flags'
import { chosenTemplate } from '../features/studio/editingStyle'
import {
  CATEGORY_ORDER,
  categoryLabel,
  itemCategory,
  resolveTemplateDisplayName,
} from '../features/studio/editingStyleCatalogUtils'
import { loadStylePreview, posterForTemplate } from '../features/studio/editingStyleMedia'
import {
  importTemplateArchive,
  installRemoteTemplate,
  resolveLocalizedCopy,
  uninstallUserTemplate,
  useTemplateCatalog,
  type TemplateCatalogItem,
} from '../features/studio/templateCatalogClient'
import { readRememberedTemplate, writeRememberedTemplate } from '../features/studio/templateMemory'
import ShareStyleStageModal from '../features/studio/ShareStyleStageModal'
import TemplateCloneModal from '../features/studio/TemplateCloneModal'
import './StylesLibraryPage.css'

type StatusFilter = 'all' | 'installed' | 'remote'

const LIBRARY_CATEGORY_ORDER = ['knowledge', 'interview', 'gaming', 'general'] as const

function matchesSearch(item: TemplateCatalogItem, query: string, locale: string): boolean {
  const q = query.trim().toLowerCase()
  if (!q) return true
  const fields = [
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
  return fields.some(value => value.toLowerCase().includes(q))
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
  const [shareItem, setShareItem] = useState<TemplateCatalogItem | null>(null)
  const [cloneOpen, setCloneOpen] = useState(false)

  const videosRef = useRef<Record<string, HTMLVideoElement | null>>({})
  const fileInputRef = useRef<HTMLInputElement | null>(null)
  const selectionSeqRef = useRef(0)

  const reducedMotion = useMemo(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return false
    return window.matchMedia('(prefers-reduced-motion: reduce)').matches
  }, [])

  useEffect(() => {
    if (!hoveredId || reducedMotion) return
    const item = items.find(entry => entry.id === hoveredId)
    if (!item) return
    let cancelled = false
    void loadStylePreview(item.id, item).then(urls => {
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
  }, [hoveredId, items, reducedMotion])

  const selectTemplate = (id: string) => {
    selectionSeqRef.current += 1
    writeRememberedTemplate(id)
    setSelectedId(id)
  }

  const handleExplicitDownload = async (item: TemplateCatalogItem) => {
    if (installingId || item.installed) return
    const ownerSeq = ++selectionSeqRef.current
    setInstallingId(item.id)
    try {
      await installRemoteTemplate(item.id)
      if (selectionSeqRef.current === ownerSeq) {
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

  const filteredItems = useMemo(() => {
    return items.filter(item => {
      if (statusFilter === 'installed' && !item.installed) return false
      if (statusFilter === 'remote' && item.installed) return false
      if (category === 'mine') {
        if (!item.removable) return false
      } else if (category !== 'all') {
        if (itemCategory(item) !== category) return false
      }
      return matchesSearch(item, search, locale)
    })
  }, [items, statusFilter, category, search, locale])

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
          <div className="ac-styles-lib__grid" data-testid="styles-lib-grid">
            {filteredItems.map(item => {
              const name = resolveTemplateDisplayName(item, locale, item.id)
              const poster = posterForTemplate(item.id, item)
              const isSelected = item.installed && item.id === selectedId
              const isInstalling = installingId === item.id
              const isUninstalling = uninstallingId === item.id
              const catLabel = categoryLabel(itemCategory(item))

              return (
                <article
                  key={item.id}
                  className={`ac-styles-card${isSelected ? ' is-selected' : ''}${isInstalling ? ' is-installing' : ''}`}
                  data-testid="styles-lib-card"
                  data-style-id={item.id}
                  data-installed={item.installed ? 'true' : 'false'}
                  data-selected={isSelected ? 'true' : 'false'}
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
                    onClick={item.installed ? () => selectTemplate(item.id) : undefined}
                  >
                    <img
                      className="ac-styles-card__poster"
                      src={poster}
                      alt={name}
                      loading="lazy"
                      draggable={false}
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

                    {isInstalling ? (
                      <div className="ac-styles-card__status-pill" data-testid="styles-lib-installing-badge">
                        {t('editing_style.installing')}
                      </div>
                    ) : (
                      <>
                        {isSelected && (
                          <div className="ac-styles-card__active-pill" data-testid="styles-lib-active-badge">
                            <span className="ac-styles-card__active-dot" aria-hidden="true" />
                            <span>{t('home_wall.active_badge')}</span>
                          </div>
                        )}

                        <div className="ac-styles-card__dock">
                          {item.installed ? (
                            <>
                              <button
                                type="button"
                                className={`ac-styles-card__action-main${isSelected ? ' is-active' : ''}`}
                                data-testid="styles-lib-use-btn"
                                data-style-id={item.id}
                                onClick={event => {
                                  event.stopPropagation()
                                  selectTemplate(item.id)
                                }}
                              >
                                {isSelected ? (
                                  <>
                                    <span className="ac-styles-card__active-dot" aria-hidden="true" />
                                    <span>{t('home_wall.active_badge')}</span>
                                  </>
                                ) : (
                                  t('styles_lib.use_style')
                                )}
                              </button>
                              <button
                                type="button"
                                className="ac-styles-card__icon-btn"
                                aria-label={t('styles_lib.share_style')}
                                title={t('styles_lib.share_style')}
                                data-testid="styles-lib-share-btn"
                                data-style-id={item.id}
                                onClick={event => {
                                  event.stopPropagation()
                                  setShareItem(item)
                                }}
                              >
                                <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                                  <path d="M4 12v8a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-8" />
                                  <polyline points="16 6 12 2 8 6" />
                                  <line x1="12" y1="2" x2="12" y2="15" />
                                </svg>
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
                                  <Icon.Trash size={14} />
                                </button>
                              )}
                            </>
                          ) : (
                            <button
                              type="button"
                              className="ac-styles-card__action-main ac-styles-card__action-main--download"
                              data-testid="styles-lib-download-btn"
                              data-style-id={item.id}
                              disabled={Boolean(installingId)}
                              onClick={event => {
                                event.stopPropagation()
                                void handleExplicitDownload(item)
                              }}
                            >
                              ↓ {t('styles_lib.download_and_use')}
                            </button>
                          )}
                        </div>
                      </>
                    )}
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
      <ShareStyleStageModal
        open={Boolean(shareItem)}
        item={shareItem}
        onClose={() => setShareItem(null)}
      />
    </div>
  )
}
