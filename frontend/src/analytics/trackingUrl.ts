/**
 * Pure URL attribution parameter check.
 * Returns a boolean only — URLs themselves must never be sent to telemetry.
 */
const TRACKING_URL_RE = /(?:[?&](?:from|ref|utm_source|code|usercode|invite|aff|affiliate|affiliate_code|s)=|autoclip\.tv\/go\/|[/?&-](?:invite|aff)(?:=|\/)|\/[a-z0-9_-]*autoclip[a-z0-9_-]*(?:\/|$|\?))/i

export function hasTrackingParam(url?: string | null): boolean {
  if (!url || typeof url !== 'string') return false
  const trimmed = url.trim()
  if (!/^https?:\/\//i.test(trimmed)) return false
  return TRACKING_URL_RE.test(trimmed)
}
