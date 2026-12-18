/**
 * autoclip:// deep-link parser & dispatcher (v1.8.0).
 *
 * Supported protocol routes:
 * - autoclip://style/<template_id>
 * - autoclip://wrapped
 *
 * Supported browser/dev E2E query parameters:
 * - ?deeplink_style=<template_id>
 * - ?deeplink_wrapped=1
 */

export const DEEPLINK_STYLE_EVENT = 'autoclip:deeplink-style-selected'
export const DEEPLINK_WRAPPED_EVENT = 'autoclip:open-creator-wrapped'

const TEMPLATE_SLUG_RE = /^[a-z][a-z0-9_-]{0,63}$/

export type ParsedDeepLink =
  | { kind: 'style'; templateId: string; source: 'protocol' | 'query' }
  | { kind: 'wrapped'; source: 'protocol' | 'query' }

let pendingWrappedOpen = false

export function isValidTemplateSlug(value: string | null | undefined): boolean {
  if (typeof value !== 'string') return false
  return TEMPLATE_SLUG_RE.test(value)
}

export function parseAppDeepLink(rawUrl: string): ParsedDeepLink | null {
  if (typeof rawUrl !== 'string') return null
  const trimmed = rawUrl.trim()
  if (!/^autoclip:\/\//i.test(trimmed)) return null
  try {
    const parsed = new URL(trimmed)
    const host = (parsed.hostname || '').toLowerCase()
    const pathParts = parsed.pathname.split('/').filter(Boolean)

    if (host === 'style') {
      const slug = (pathParts[0] || '').trim().toLowerCase()
      if (!isValidTemplateSlug(slug) || pathParts.length > 1) return null
      return { kind: 'style', templateId: slug, source: 'protocol' }
    }

    if (host === 'wrapped' && pathParts.length === 0) {
      return { kind: 'wrapped', source: 'protocol' }
    }
  } catch {
    return null
  }
  return null
}

export function parseQueryDeepLink(search: string, hash: string): ParsedDeepLink | null {
  const hashQuery = hash.includes('?') ? hash.slice(hash.indexOf('?') + 1) : ''
  const sources = [new URLSearchParams(search), new URLSearchParams(hashQuery)]

  for (const params of sources) {
    const rawStyle = params.get('deeplink_style')
    if (rawStyle !== null) {
      const slug = rawStyle.trim().toLowerCase()
      if (isValidTemplateSlug(slug)) {
        return { kind: 'style', templateId: slug, source: 'query' }
      }
      return null
    }
    const rawWrapped = params.get('deeplink_wrapped')
    if (rawWrapped === '1' || rawWrapped === 'true') {
      return { kind: 'wrapped', source: 'query' }
    }
  }
  return null
}

export function markPendingWrappedOpen(): void {
  pendingWrappedOpen = true
  if (typeof window !== 'undefined') {
    window.dispatchEvent(new CustomEvent(DEEPLINK_WRAPPED_EVENT))
  }
}

export function consumePendingWrappedOpen(): boolean {
  const wasPending = pendingWrappedOpen
  pendingWrappedOpen = false
  return wasPending
}
