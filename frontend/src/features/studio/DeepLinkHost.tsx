import { useEffect, useRef } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { getLocale, t } from '../../i18n'
import { acToast } from '../../ui'
import { isDesktopMode } from '../../utils/desktopMode'
import { trackDeeplinkStyleActivated } from '../../analytics/studio'
import {
  DEEPLINK_STYLE_EVENT,
  markPendingWrappedOpen,
  parseAppDeepLink,
  parseQueryDeepLink,
  type ParsedDeepLink,
} from './deepLinkRouter'
import { ensureTemplateInstalled, resolveLocalizedCopy } from './templateCatalogClient'
import { readRememberedTemplate, writeRememberedTemplate } from './templateMemory'

/**
 * Global listener for `autoclip://style/<id>`, `autoclip://wrapped`, and
 * dev/E2E query params (`?deeplink_style=...`, `?deeplink_wrapped=1`).
 */
const handledColdStartUrls = new Set<string>()

export function claimColdStartDeepLinkUrl(url: string): boolean {
  const key = (url || '').trim().toLowerCase()
  if (!key || handledColdStartUrls.has(key)) return false
  handledColdStartUrls.add(key)
  return true
}

export function resetColdStartDeepLinkCacheForTests(): void {
  handledColdStartUrls.clear()
}

export default function DeepLinkHost() {
  const navigate = useNavigate()
  const location = useLocation()
  const handledQueryRef = useRef(false)
  const inflightStyleRef = useRef<string | null>(null)
  const requestSeqRef = useRef(0)
  const locationRef = useRef(location.pathname)
  locationRef.current = location.pathname

  useEffect(() => {
    let active = true
    let unlisten: (() => void) | null = null

    const executeLink = async (link: ParsedDeepLink) => {
      if (!active) return
      if (link.kind === 'wrapped') {
        markPendingWrappedOpen()
        return
      }
      if (inflightStyleRef.current === link.templateId) return
      inflightStyleRef.current = link.templateId
      const seq = ++requestSeqRef.current
      const rememberedBefore = readRememberedTemplate()
      try {
        const res = await ensureTemplateInstalled(link.templateId)
        if (!active || seq !== requestSeqRef.current) return
        if (readRememberedTemplate() !== rememberedBefore) return
        writeRememberedTemplate(res.id)
        const displayName = resolveLocalizedCopy(res.name, getLocale(), res.id)
        window.dispatchEvent(new CustomEvent(DEEPLINK_STYLE_EVENT, {
          detail: { templateId: res.id, name: displayName, autoInstalled: res.auto_installed },
        }))
        if (locationRef.current !== '/') {
          navigate('/')
        }
        acToast.success(
          res.auto_installed
            ? t('deeplink.style_installed', { name: displayName })
            : t('deeplink.style_applied', { name: displayName }),
        )
        trackDeeplinkStyleActivated({
          template_id: res.id,
          auto_installed: res.auto_installed,
          source: link.source,
        })
      } catch {
        if (active) acToast.error(t('deeplink.style_failed'))
      } finally {
        if (inflightStyleRef.current === link.templateId) {
          inflightStyleRef.current = null
        }
      }
    }

    if (!handledQueryRef.current && typeof window !== 'undefined') {
      const fromQuery = parseQueryDeepLink(window.location.search || '', window.location.hash || '')
      if (fromQuery) {
        handledQueryRef.current = true
        void executeLink(fromQuery)
      }
    }

    const startDesktopListener = async () => {
      if (!(await isDesktopMode())) return
      try {
        const { getCurrent, onOpenUrl } = await import('@tauri-apps/plugin-deep-link')
        const handleUrls = (urls: string[], dedupeColdStart = false) => {
          for (const url of urls) {
            if (dedupeColdStart && !claimColdStartDeepLinkUrl(url)) continue
            const parsed = parseAppDeepLink(url)
            if (parsed) void executeLink(parsed)
          }
        }
        // Register live listener FIRST so no URL arriving during getCurrent/drain is ever missed.
        unlisten = await onOpenUrl(urls => handleUrls(urls, false))
        if (!active) {
          unlisten?.()
          unlisten = null
          return
        }
        // Drain any early OS open-url events buffered in Rust before WebView mounted.
        try {
          const { invoke } = await import('@tauri-apps/api/core')
          const buffered = await invoke<string[]>('take_pending_deep_links')
          if (active && Array.isArray(buffered) && buffered.length) {
            handleUrls(buffered, true)
          }
        } catch {
          /* Older shells or web environments without take_pending_deep_links safely skip. */
        }
        const current = await getCurrent()
        if (active && current?.length) handleUrls(current, true)
      } catch {
        /* Web builds or desktop environments without deep-link plugin safely no-op. */
      }
    }

    void startDesktopListener()

    return () => {
      active = false
      unlisten?.()
      unlisten = null
    }
  }, [navigate])

  return null
}
