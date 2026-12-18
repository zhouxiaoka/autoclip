import { useEffect, useState } from 'react'
import { t } from '../../i18n'
import { isBuiltinTemplate, type BuiltinTemplateChoice } from './editingStyle'
import { resolveLocalizedCopy, type TemplateCatalogItem } from './templateCatalogClient'

export const COPY: Record<BuiltinTemplateChoice, { name: string; desc: string }> = {
  editorial: { name: 'editing_style.editorial.name', desc: 'editing_style.editorial.desc' },
  street: { name: 'editing_style.street.name', desc: 'editing_style.street.desc' },
  news: { name: 'editing_style.news.name', desc: 'editing_style.news.desc' },
  cinema: { name: 'editing_style.cinema.name', desc: 'editing_style.cinema.desc' },
  classic: { name: 'editing_style.classic.name', desc: 'editing_style.classic.desc' },
}

export const CATEGORY_ORDER = ['gaming', 'interview', 'knowledge', 'general'] as const

export function previewUrl(node: HTMLVideoElement, urls: { webm: string; mp4: string }): string {
  return node.canPlayType('video/webm; codecs="vp9"') !== '' ? urls.webm : urls.mp4
}

export function assignPreview(node: HTMLVideoElement, src: string) {
  if (node.getAttribute('data-src') === src) return
  node.preload = 'auto'
  node.muted = true
  node.setAttribute('data-src', src)
  node.src = src
}

export function useMedia(query: string): boolean {
  const [matches, setMatches] = useState(false)
  useEffect(() => {
    if (typeof window.matchMedia !== 'function') return
    const media = window.matchMedia(query)
    const apply = () => setMatches(media.matches)
    apply()
    media.addEventListener('change', apply)
    return () => media.removeEventListener('change', apply)
  }, [query])
  return matches
}

export function categoryLabel(cat: string): string {
  if (cat === 'all') return t('editing_style.category.all')
  if (cat === 'mine') return t('editing_style.category.mine')
  if (cat === 'gaming') return t('editing_style.category.gaming')
  if (cat === 'interview') return t('editing_style.category.interview')
  if (cat === 'knowledge') return t('editing_style.category.knowledge')
  if (cat === 'general') return t('editing_style.category.general')
  return cat
}

export function itemCategory(item: TemplateCatalogItem): string {
  const raw = (item.category || 'general').trim().toLowerCase()
  if (raw === 'gaming' || raw === 'game' || raw === 'livestream') return 'gaming'
  if (raw === 'interview' || raw === 'podcast' || raw === 'editorial') return 'interview'
  if (raw === 'knowledge' || raw === 'notes' || raw === 'note' || raw === 'xiaohongshu') return 'knowledge'
  return 'general'
}

/**
 * Resolve a localized human-readable display name for any template (builtin,
 * installed, or remote catalog entry), avoiding bare slug IDs whenever catalog
 * metadata is available.
 */
export function resolveTemplateDisplayName(
  item: TemplateCatalogItem | null | undefined,
  locale: string,
  fallbackId = '',
): string {
  if (!item) return fallbackId
  if (isBuiltinTemplate(item.id)) return t(COPY[item.id].name)
  return resolveLocalizedCopy(item.name, locale, item.id || fallbackId)
}
