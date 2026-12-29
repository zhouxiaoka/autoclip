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

export type PreviewUrls = { webm: string; mp4: string }
export type PreviewErrorKind = 'decode' | 'stalled' | 'unsupported' | 'unknown'

export function previewUrl(node: HTMLVideoElement | null, urls: PreviewUrls): string {
  // Prefer H.264 MP4 (yuv420p tv) over VP9 WebM: universal native decode on both
  // macOS WKWebView and Windows WebView2, avoiding Windows VP9 extension/DXVA failures.
  if (urls.mp4) {
    const canPlayMp4 = typeof node?.canPlayType === 'function'
      ? node.canPlayType('video/mp4; codecs="avc1.42E01E"')
      : 'probably'
    if (canPlayMp4 !== '' || !urls.webm) return urls.mp4
  }
  return urls.webm || urls.mp4 || ''
}

export function fallbackPreviewUrl(currentSrc: string, urls: PreviewUrls): string {
  if (!currentSrc) return ''
  if (currentSrc === urls.mp4 && urls.webm && urls.webm !== currentSrc) return urls.webm
  if (currentSrc === urls.webm && urls.mp4 && urls.mp4 !== currentSrc) return urls.mp4
  return ''
}

export function assignPreview(node: HTMLVideoElement, src: string, fallbackSrc = '') {
  if (!src) return
  const hadError = Boolean(node.error || node.dataset.fallbackTried === '1')
  if (node.getAttribute('data-src') === src && !hadError) {
    if (fallbackSrc && !node.dataset.fallbackSrc) node.dataset.fallbackSrc = fallbackSrc
    return
  }
  node.preload = 'auto'
  node.muted = true
  node.setAttribute('data-src', src)
  node.dataset.fallbackSrc = fallbackSrc
  delete node.dataset.fallbackTried
  node.src = src
  if (hadError && typeof node.load === 'function') node.load()
}

export function tryFallbackPreview(node: HTMLVideoElement): boolean {
  const fallback = node.dataset.fallbackSrc || ''
  if (!fallback || node.dataset.fallbackTried === '1' || fallback === node.getAttribute('data-src')) {
    return false
  }
  node.dataset.fallbackTried = '1'
  node.setAttribute('data-src', fallback)
  node.src = fallback
  if (typeof node.load === 'function') node.load()
  return true
}

export function classifyPreviewError(code: number | undefined): PreviewErrorKind | null {
  if (code === 1) return null // MEDIA_ERR_ABORTED: expected on hover-out / switch
  if (code === 2) return 'stalled' // MEDIA_ERR_NETWORK
  if (code === 4) return 'unsupported' // MEDIA_ERR_SRC_NOT_SUPPORTED
  return 'decode' // MEDIA_ERR_DECODE (3) or playback rejection without error code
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
