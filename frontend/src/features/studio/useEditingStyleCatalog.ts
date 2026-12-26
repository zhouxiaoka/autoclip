import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { getLocale, t } from '../../i18n'
import { isBuiltinTemplate, type EditingStyle } from './editingStyle'
import { CATEGORY_ORDER, COPY, itemCategory } from './editingStyleCatalogUtils'
import {
  importTemplateArchive,
  installRemoteTemplate,
  resolveLocalizedCopy,
  syncTemplateCatalog,
  templateSupportsAspect,
  uninstallUserTemplate,
  useTemplateCatalog,
  type TemplateAspect,
  type TemplateCatalogItem,
} from './templateCatalogClient'

export function useEditingStyleCatalog({
  disabled,
  sourceKey,
  selected,
  onChoose,
  aspect,
}: {
  disabled?: boolean
  sourceKey: string | null
  selected: EditingStyle
  onChoose: (next: EditingStyle, input: 'mouse' | 'keyboard') => void
  aspect?: TemplateAspect
}) {
  const rawCatalog = useTemplateCatalog()
  const catalogItems = useMemo(
    () => (aspect ? rawCatalog.items.filter(item => templateSupportsAspect(item, aspect)) : rawCatalog.items),
    [rawCatalog.items, aspect],
  )
  const installed = useMemo(
    () => (aspect ? rawCatalog.installed.filter(item => templateSupportsAspect(item, aspect)) : rawCatalog.installed),
    [rawCatalog.installed, aspect],
  )
  const remote = useMemo(
    () => (aspect ? rawCatalog.remote.filter(item => templateSupportsAspect(item, aspect)) : rawCatalog.remote),
    [rawCatalog.remote, aspect],
  )
  const [syncing, setSyncing] = useState(false)
  const [importing, setImporting] = useState(false)
  const [installingId, setInstallingId] = useState<string | null>(null)
  const [catalogError, setCatalogError] = useState<string | null>(null)
  const [activeCategory, setActiveCategory] = useState<string>('all')
  const [galleryOpen, setGalleryOpen] = useState(false)
  const [cloneOpen, setCloneOpen] = useState(false)
  const [cloneSeen, setCloneSeen] = useState<boolean>(() => {
    try { return window.localStorage?.getItem('autoclip.clone_style.seen.v1') === '1' } catch { return false }
  })
  const [brandKit, setBrandKit] = useState<{ accent_color: string; font_scale: string } | null>(() => {
    try {
      const raw = window.localStorage?.getItem('autoclip_brand_kit_v1')
      if (!raw) return null
      const parsed = JSON.parse(raw) as { accent_color?: unknown; font_scale?: unknown }
      if (typeof parsed.accent_color === 'string' && typeof parsed.font_scale === 'string') {
        return { accent_color: parsed.accent_color.toUpperCase(), font_scale: parsed.font_scale }
      }
    } catch { /* ignore storage errors */ }
    return null
  })
  const [canPrev, setCanPrev] = useState(false)
  const [canNext, setCanNext] = useState(false)
  const rowRef = useRef<HTMLDivElement | null>(null)
  const locale = getLocale()
  const itemById = useMemo(
    () => new Map<string, TemplateCatalogItem>(catalogItems.map(item => [item.id, item])),
    [catalogItems],
  )
  const hasMine = useMemo(() => installed.some(item => item.source === 'installed'), [installed])
  const categories = useMemo(() => {
    const present = new Set<string>()
    for (const item of [...installed, ...remote]) present.add(itemCategory(item))
    const ordered = [
      ...CATEGORY_ORDER.filter(cat => present.has(cat)),
      ...Array.from(present).filter(cat => !(CATEGORY_ORDER as readonly string[]).includes(cat)).sort(),
    ]
    return ordered.length > 1 ? ['all', ...(hasMine ? ['mine'] : []), ...ordered] : []
  }, [installed, remote, hasMine])

  useEffect(() => {
    if (activeCategory !== 'all' && !categories.includes(activeCategory)) {
      setActiveCategory('all')
    }
  }, [activeCategory, categories])

  const visibleAll = useMemo(
    () => activeCategory === 'all'
      ? catalogItems
      : activeCategory === 'mine'
        ? catalogItems.filter(item => item.source === 'installed')
        : catalogItems.filter(item => itemCategory(item) === activeCategory),
    [catalogItems, activeCategory],
  )

  const openCloneModal = () => {
    if (!cloneSeen) {
      setCloneSeen(true)
      try { window.localStorage?.setItem('autoclip.clone_style.seen.v1', '1') } catch { /* ignore */ }
    }
    setCloneOpen(true)
  }

  const saveBrandKit = (accentColor: string, fontScale: string) => {
    const next = { accent_color: accentColor.toUpperCase(), font_scale: fontScale }
    setBrandKit(next)
    try { window.localStorage?.setItem('autoclip_brand_kit_v1', JSON.stringify(next)) } catch { /* ignore */ }
  }

  const updateScrollArrows = useCallback(() => {
    const el = rowRef.current
    if (!el) { setCanPrev(false); setCanNext(false); return }
    setCanPrev(el.scrollLeft > 4)
    setCanNext(el.scrollLeft + el.clientWidth < el.scrollWidth - 4)
  }, [])

  useEffect(() => {
    updateScrollArrows()
    const el = rowRef.current
    if (!el) return
    const onResize = () => updateScrollArrows()
    window.addEventListener('resize', onResize)
    return () => window.removeEventListener('resize', onResize)
  }, [updateScrollArrows, visibleAll.length, sourceKey])

  const scrollRow = (dir: -1 | 1) => {
    const el = rowRef.current
    if (!el) return
    const step = Math.max(240, Math.round(el.clientWidth * 0.8))
    el.scrollBy({ left: dir * step, behavior: 'smooth' })
  }

  const styleName = (id: EditingStyle): string => (
    isBuiltinTemplate(id) ? t(COPY[id].name) : resolveLocalizedCopy(itemById.get(id)?.name, locale, id)
  )
  const styleDesc = (id: EditingStyle): string => (
    isBuiltinTemplate(id) ? t(COPY[id].desc) : resolveLocalizedCopy(itemById.get(id)?.desc, locale, '')
  )

  const onSyncCatalog = async () => {
    if (syncing || disabled) return
    setSyncing(true)
    setCatalogError(null)
    try {
      await syncTemplateCatalog()
    } catch {
      setCatalogError(t('editing_style.install_failed'))
    } finally {
      setSyncing(false)
    }
  }

  const onInstallRemote = async (id: string) => {
    if (installingId || disabled) return
    setInstallingId(id)
    setCatalogError(null)
    try {
      await installRemoteTemplate(id)
      onChoose(id, 'mouse')
    } catch {
      setCatalogError(t('editing_style.install_failed'))
    } finally {
      setInstallingId(null)
    }
  }

  const onUninstall = async (id: string) => {
    if (installingId || disabled) return
    setCatalogError(null)
    try {
      await uninstallUserTemplate(id)
      if (selected === id) onChoose('editorial', 'mouse')
    } catch {
      setCatalogError(t('editing_style.install_failed'))
    }
  }

  const onImportPack = async (file: File) => {
    if (importing || disabled) return
    setImporting(true)
    setCatalogError(null)
    try {
      const result = await importTemplateArchive(file)
      if (result.installed) onChoose(result.installed, 'mouse')
    } catch (err) {
      setCatalogError(err instanceof Error && err.message ? err.message : t('editing_style.install_failed'))
    } finally {
      setImporting(false)
    }
  }

  return {
    installed,
    remote,
    syncing,
    importing,
    installingId,
    catalogError,
    activeCategory,
    setActiveCategory,
    galleryOpen,
    setGalleryOpen,
    cloneOpen,
    setCloneOpen,
    cloneSeen,
    openCloneModal,
    brandKit,
    saveBrandKit,
    canPrev,
    canNext,
    rowRef,
    locale,
    itemById,
    categories,
    visibleAll,
    totalCount: catalogItems.length,
    installedIds: installed.map(item => item.id),
    updateScrollArrows,
    scrollRow,
    styleName,
    styleDesc,
    onSyncCatalog,
    onInstallRemote,
    onUninstall,
    onImportPack,
  }
}
