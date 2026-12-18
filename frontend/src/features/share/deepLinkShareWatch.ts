/**
 * Deep-link watcher for v1.8.0 viral return loop:
 * - `autoclip://style/<template_id>` and `?deeplink_style=<template_id>`
 *   -> ensures template is installed, persists selection, notifies Composer + shows toast.
 * - `autoclip://wrapped` and `?deeplink_wrapped=1`
 *   -> opens CreatorWrappedModal.
 */
import { writeRememberedTemplate } from '../studio/templateMemory'
import { ensureStyleTemplate } from './shareApi'
import { acToast } from '../../ui'
import { t } from '../../i18n'

// Aligned with PR #1279 DeepLinkHost / deepLinkRouter event contracts so both
// branches compose cleanly with zero duplicate listeners or double toasts.
export const DEEPLINK_STYLE_EVENT = 'autoclip:deeplink-style-selected'
export const DEEPLINK_WRAPPED_EVENT = 'autoclip:open-creator-wrapped'

const DEEPLINK_DEDUPE_KEY = '__AUTOCLIP_DEEPLINK_WATCHER_ACTIVE__'
const DEEPLINK_LAST_KEY = '__AUTOCLIP_DEEPLINK_LAST_HANDLED__'

const SAFE_TEMPLATE_ID = /^[a-z][a-z0-9_-]{1,63}$/i

export type ParsedShareDeepLink =
  | { kind: 'style'; templateId: string }
  | { kind: 'wrapped' }
  | null

export function parseShareDeepLink(rawUrl: string): ParsedShareDeepLink {
  const trimmed = (rawUrl || '').trim()
  if (!trimmed) return null
  if (/^autoclip:\/\//i.test(trimmed)) {
    const rest = trimmed.replace(/^autoclip:\/\//i, '').split(/[?#]/, 1)[0].replace(/^\/+|\/+$/g, '')
    const parts = rest.split('/').filter(Boolean)
    if (parts[0]?.toLowerCase() === 'style' && parts[1] && SAFE_TEMPLATE_ID.test(parts[1])) {
      return { kind: 'style', templateId: parts[1].toLowerCase() }
    }
    if (parts[0]?.toLowerCase() === 'wrapped') {
      return { kind: 'wrapped' }
    }
    return null
  }
  try {
    const parsed = new URL(trimmed, 'https://autoclip.local')
    const hashQuery = parsed.hash.includes('?') ? parsed.hash.slice(parsed.hash.indexOf('?') + 1) : ''
    const hashParams = new URLSearchParams(hashQuery)
    const styleParam = (
      parsed.searchParams.get('deeplink_style') ||
      hashParams.get('deeplink_style') ||
      ''
    ).trim()
    if (styleParam && SAFE_TEMPLATE_ID.test(styleParam)) {
      return { kind: 'style', templateId: styleParam.toLowerCase() }
    }
    if (
      parsed.searchParams.get('deeplink_wrapped') === '1' ||
      hashParams.get('deeplink_wrapped') === '1'
    ) {
      return { kind: 'wrapped' }
    }
  } catch {
    return null
  }
  return null
}

export async function handleShareDeepLinkUrl(rawUrl: string): Promise<boolean> {
  const parsed = parseShareDeepLink(rawUrl)
  if (!parsed) return false
  // Deduplicate rapid/dual dispatches (e.g. if DeepLinkHost from #1279 also receives the event)
  if (typeof window !== 'undefined') {
    const win = window as unknown as Record<string, { sig: string; at: number } | undefined>
    const sig = parsed.kind === 'style' ? `style:${parsed.templateId}` : 'wrapped'
    const prev = win[DEEPLINK_LAST_KEY]
    const now = Date.now()
    if (prev && prev.sig === sig && now - prev.at < 2000) return true
    win[DEEPLINK_LAST_KEY] = { sig, at: now }
  }
  if (parsed.kind === 'wrapped') {
    window.dispatchEvent(new CustomEvent(DEEPLINK_WRAPPED_EVENT))
    return true
  }
  const { templateId } = parsed
  const ensured = await ensureStyleTemplate(templateId)
  writeRememberedTemplate(templateId)
  window.dispatchEvent(
    new CustomEvent(DEEPLINK_STYLE_EVENT, {
      detail: { templateId, name: ensured.name || templateId, autoInstalled: Boolean(ensured.autoInstalled) },
    }),
  )
  acToast.success(t('share.v4.deeplink_style_ready', { name: ensured.name || templateId }))
  return true
}

export function startShareDeepLinkWatch(): () => void {
  if (typeof window !== 'undefined') {
    const win = window as unknown as Record<string, boolean | undefined>
    if (win[DEEPLINK_DEDUPE_KEY]) return () => {}
    win[DEEPLINK_DEDUPE_KEY] = true
  }
  let stopped = false
  let unlisten: (() => void) | null = null

  // 1. Check web/hash query params (?deeplink_style=<id> or ?deeplink_wrapped=1)
  if (typeof window !== 'undefined') {
    const candidates = [window.location.href]
    if (window.location.hash.includes('?')) {
      candidates.push(`https://autoclip.local/${window.location.hash.slice(1)}`)
    }
    for (const candidate of candidates) {
      if (parseShareDeepLink(candidate)) {
        void handleShareDeepLinkUrl(candidate)
        break
      }
    }
  }

  // 2. Listen for Tauri OS-level autoclip:// deep-links
  void (async () => {
    const inTauri = typeof window !== 'undefined' && ('__TAURI_INTERNALS__' in window || '__TAURI__' in window)
    if (!inTauri || stopped) return
    try {
      const { getCurrent, onOpenUrl } = await import('@tauri-apps/plugin-deep-link')
      if (stopped) return
      const deliver = (urls: string[]) => {
        for (const u of urls) {
          void handleShareDeepLinkUrl(u)
        }
      }
      const current = await getCurrent()
      if (current?.length && !stopped) deliver(current)
      unlisten = await onOpenUrl(deliver)
    } catch {
      /* Web or desktop builds without deep-link plugin still support query params. */
    }
  })()

  return () => {
    stopped = true
    unlisten?.()
    unlisten = null
    if (typeof window !== 'undefined') {
      const win = window as unknown as Record<string, boolean | undefined>
      win[DEEPLINK_DEDUPE_KEY] = false
    }
  }
}
