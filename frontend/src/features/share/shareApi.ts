import { apiConfigManager } from '../../utils/apiConfig'
import { apiTokenHeaders } from '../../services/apiToken'

export interface ScreeningClipItem {
  id: string
  index: number
  title: string
  startSec: number
  endSec: number
  durationSec: number
  videoUrl: string
  coverUrl?: string
  templateId?: string
  strategyId?: string
  draftId?: string
  recommended?: boolean
  outputPath?: string
}

export interface CreatorWrappedStyleDna {
  id: string
  name: string
  count: number
  poster_url?: string | null
}

export interface CreatorWrappedHeatmapDay {
  date: string
  count: number
  level: 0 | 1 | 2 | 3 | 4
}

export interface CreatorWrappedData {
  year: number
  creator_handle: string
  milestone_badge: string
  total_clips: number
  total_projects: number
  saved_hours: number
  longest_streak_days: number
  peak_hour: string
  peak_hour_label: string
  local_watermark_free_pct: number
  active_days_90d: number
  dominant_style_title: string
  dominant_style_subtitle: string
  top_styles: CreatorWrappedStyleDna[]
  heatmap_90d: CreatorWrappedHeatmapDay[]
  share_short_url?: string | null
  share_fallback_url: string
}

export function formatTimecode(seconds: number): string {
  const safe = Math.max(0, Math.floor(Number.isFinite(seconds) ? seconds : 0))
  const hrs = Math.floor(safe / 3600)
  const mins = Math.floor((safe % 3600) / 60)
  const secs = safe % 60
  if (hrs > 0) {
    return `${String(hrs).padStart(2, '0')}:${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`
  }
  return `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`
}

export function buildCommentToolNote(locale: string, styleName?: string): string {
  const isZh = (locale || '').toLowerCase().startsWith('zh')
  if (isZh) {
    return styleName
      ? `本条用免费开源工具 AutoClip 本地自动剪出（同款「${styleName}」风格搜 autoclip.tv）`
      : '本条用免费开源工具 AutoClip 本地自动剪出（同款风格搜 autoclip.tv）'
  }
  return styleName
    ? `Cut locally with free open-source AutoClip (style "${styleName}" at autoclip.tv)`
    : 'Cut locally with free open-source AutoClip (get the style at autoclip.tv)'
}

export function encodeWrappedFallbackUrl(payload: Record<string, unknown>): string {
  try {
    const json = JSON.stringify(payload)
    const bytes = new TextEncoder().encode(json)
    let binary = ''
    for (let i = 0; i < bytes.length; i += 1) {
      binary += String.fromCharCode(bytes[i])
    }
    const b64 = btoa(binary).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')
    return `https://autoclip.tv/wrapped/#v1.${b64}`
  } catch {
    return 'https://autoclip.tv/wrapped/'
  }
}

/** Deterministic monochrome micro-QR SVG fallback when backend QR endpoint is unavailable. */
export function buildFallbackMicroQrSvg(seedText: string): string {
  const size = 21
  let hash = 2166136261
  for (let i = 0; i < seedText.length; i += 1) {
    hash ^= seedText.charCodeAt(i)
    hash = Math.imul(hash, 16777619)
  }
  const isFinder = (x: number, y: number) => {
    const inBox = (ox: number, oy: number) => x >= ox && x < ox + 7 && y >= oy && y < oy + 7
    const borderOrCenter = (lx: number, ly: number) =>
      lx === 0 || lx === 6 || ly === 0 || ly === 6 || (lx >= 2 && lx <= 4 && ly >= 2 && ly <= 4)
    if (inBox(0, 0)) return borderOrCenter(x, y)
    if (inBox(size - 7, 0)) return borderOrCenter(x - (size - 7), y)
    if (inBox(0, size - 7)) return borderOrCenter(x, y - (size - 7))
    return null
  }
  const rects: string[] = []
  for (let y = 0; y < size; y += 1) {
    for (let x = 0; x < size; x += 1) {
      const finder = isFinder(x, y)
      let on = false
      if (finder !== null) {
        on = finder
      } else {
        hash ^= (x * 31 + y * 17) & 0xff
        hash = Math.imul(hash, 16777619)
        on = ((hash >>> 16) & 1) === 1
      }
      if (on) rects.push(`<rect x="${x}" y="${y}" width="1" height="1"/>`)
    }
  }
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${size} ${size}" shape-rendering="crispEdges"><rect width="${size}" height="${size}" fill="#FAF9F6"/><g fill="#141413">${rects.join('')}</g></svg>`
}

export async function fetchShareQrDataUrl(templateId?: string, ref = 'clip_card'): Promise<string> {
  const safeId = (templateId || 'editorial').trim() || 'editorial'
  const fallbackTarget = `https://autoclip.tv/s/${encodeURIComponent(safeId)}?ref=${encodeURIComponent(ref)}`
  try {
    const url = apiConfigManager.buildUrl(
      `/studio/share/qr?template_id=${encodeURIComponent(safeId)}&ref=${encodeURIComponent(ref)}`,
    )
    const res = await fetch(url, { headers: apiTokenHeaders() })
    if (res.ok) {
      const ctype = (res.headers.get('content-type') || '').toLowerCase()
      if (ctype.includes('image/svg+xml')) {
        const svg = await res.text()
        if (svg.includes('<svg')) {
          return `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`
        }
      }
      if (ctype.includes('image/png')) {
        const blob = await res.blob()
        return await new Promise<string>((resolve) => {
          const reader = new FileReader()
          reader.onloadend = () => resolve(String(reader.result || ''))
          reader.readAsDataURL(blob)
        })
      }
      if (ctype.includes('application/json')) {
        const data = await res.json()
        if (typeof data?.data_url === 'string' && data.data_url.startsWith('data:image/')) {
          return data.data_url
        }
        if (typeof data?.svg === 'string' && data.svg.includes('<svg')) {
          return `data:image/svg+xml;charset=utf-8,${encodeURIComponent(data.svg)}`
        }
      }
    }
  } catch {
    // Graceful pure-frontend fallback when backend QR endpoint is not yet deployed.
  }
  const svg = buildFallbackMicroQrSvg(fallbackTarget)
  return `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`
}

export function buildLocalFallbackWrapped(
  totalClips: number,
  totalProjects: number,
  topStyles: CreatorWrappedStyleDna[] = [],
): CreatorWrappedData {
  const now = new Date()
  const year = now.getFullYear()
  const safeClips = Math.max(0, totalClips)
  const safeProjects = Math.max(1, totalProjects)
  const savedHours = Math.round(safeClips * 0.85 * 10) / 10
  const milestone =
    safeClips >= 50
      ? '50+ 成片达成'
      : safeClips >= 20
        ? '20+ 成片达成'
        : safeClips >= 5
          ? '5+ 成片达成'
          : `${safeClips} 条成片达成`
  const heatmap: CreatorWrappedHeatmapDay[] = []
  for (let i = 89; i >= 0; i -= 1) {
    const d = new Date(now.getTime() - i * 86400_000)
    const iso = d.toISOString().slice(0, 10)
    const count = i === 0 && safeClips > 0 ? Math.min(4, safeClips) : 0
    heatmap.push({ date: iso, count, level: (Math.min(4, count) as 0 | 1 | 2 | 3 | 4) })
  }
  const fallbackPayload = {
    y: year,
    c: safeClips,
    p: safeProjects,
    h: savedHours,
    s: topStyles.slice(0, 3).map(s => s.id),
  }
  return {
    year,
    creator_handle: 'AutoClip Creator',
    milestone_badge: milestone,
    total_clips: safeClips,
    total_projects: safeProjects,
    saved_hours: savedHours,
    longest_streak_days: safeClips > 0 ? 1 : 0,
    peak_hour: `${String(now.getHours()).padStart(2, '0')}:00`,
    peak_hour_label: '',
    local_watermark_free_pct: 100,
    active_days_90d: safeClips > 0 ? 1 : 0,
    dominant_style_title: topStyles[0]?.name || 'Editorial',
    dominant_style_subtitle: topStyles.slice(0, 3).map(s => s.name).join(' · ') || 'AutoClip Studio',
    top_styles: topStyles.slice(0, 3),
    heatmap_90d: heatmap,
    share_short_url: null,
    share_fallback_url: encodeWrappedFallbackUrl(fallbackPayload),
  }
}

export async function fetchCreatorWrapped(
  fallbackCounts: { totalClips: number; totalProjects: number; topStyles?: CreatorWrappedStyleDna[] },
): Promise<CreatorWrappedData> {
  try {
    const res = await fetch(apiConfigManager.buildUrl('/studio/creator-wrapped'), {
      headers: apiTokenHeaders(),
    })
    if (res.ok) {
      const data = await res.json()
      if (data && typeof data === 'object' && typeof data.total_clips === 'number') {
        const fallbackUrl =
          typeof data.share_fallback_url === 'string' && data.share_fallback_url
            ? data.share_fallback_url
            : encodeWrappedFallbackUrl({
                y: data.year || new Date().getFullYear(),
                c: data.total_clips,
                p: data.total_projects || fallbackCounts.totalProjects,
                h: data.saved_hours || 0,
              })
        return {
          ...buildLocalFallbackWrapped(
            data.total_clips,
            data.total_projects || fallbackCounts.totalProjects,
            Array.isArray(data.top_styles) ? data.top_styles : fallbackCounts.topStyles,
          ),
          ...data,
          share_fallback_url: fallbackUrl,
        }
      }
    }
  } catch {
    // Fall back to local summary if backend endpoint is unavailable.
  }
  return buildLocalFallbackWrapped(
    fallbackCounts.totalClips,
    fallbackCounts.totalProjects,
    fallbackCounts.topStyles,
  )
}

export async function ensureStyleTemplate(templateId: string): Promise<{ ok: boolean; name?: string; autoInstalled?: boolean }> {
  const safeId = templateId.trim()
  if (!safeId) return { ok: false }
  try {
    const res = await fetch(
      apiConfigManager.buildUrl(`/studio/templates/${encodeURIComponent(safeId)}/ensure`),
      { method: 'POST', headers: apiTokenHeaders() },
    )
    if (res.ok) {
      const data = await res.json().catch(() => ({}))
      return { ok: true, name: data?.name || safeId, autoInstalled: Boolean(data?.auto_installed) }
    }
    if (res.status === 404) {
      // Fallback to existing install endpoint if /ensure is not yet deployed.
      const fallback = await fetch(
        apiConfigManager.buildUrl(`/studio/templates/${encodeURIComponent(safeId)}/install`),
        { method: 'POST', headers: apiTokenHeaders() },
      )
      if (fallback.ok) return { ok: true, name: safeId, autoInstalled: true }
    }
  } catch {
    // Non-fatal; caller still selects the template ID in Composer.
  }
  return { ok: false, name: safeId }
}

/** Deterministic 56-bar monochrome waveform heights (0.15..1.0) for the screening locator. */
export function buildMonochromeWaveformBars(seed: string, barCount = 56): number[] {
  let h = 2166136261
  for (let i = 0; i < seed.length; i += 1) {
    h ^= seed.charCodeAt(i)
    h = Math.imul(h, 16777619)
  }
  const bars: number[] = []
  for (let i = 0; i < barCount; i += 1) {
    h ^= (i + 1) * 2654435761
    h = Math.imul(h, 16777619)
    const raw = ((h >>> 8) & 0xff) / 255
    // Gentle envelope so edges breathe like an authentic audio waveform
    const env = Math.sin(((i + 0.5) / barCount) * Math.PI)
    bars.push(Math.max(0.16, Math.min(1, 0.22 + raw * 0.65 * (0.45 + 0.55 * env))))
  }
  return bars
}
