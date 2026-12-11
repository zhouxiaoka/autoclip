/** Pure helpers for Smart Range Picker: URL timestamp parsing, clock formatting, natural input, chapter spans & savings. */

export interface VideoChapter {
  title: string
  start_sec: number
  end_sec: number
}

export interface TimeRange {
  start: number
  end: number
}

/**
 * Parse a timestamp query/hash parameter from YouTube or Bilibili URLs:
 * e.g. `?t=4215`, `&t=1h10m15s`, `?t=70m`, `&start=120`, `#t=2m30s`.
 */
export function extractUrlTimestampSec(rawUrl: string): number | null {
  const text = (rawUrl || '').trim()
  if (!text) return null
  let parsed: URL
  try {
    parsed = new URL(text)
  } catch {
    return null
  }
  const candidate =
    parsed.searchParams.get('t')
    || parsed.searchParams.get('start')
    || parsed.searchParams.get('time_continue')
    || (parsed.hash ? new URLSearchParams(parsed.hash.replace(/^#/, '')).get('t') : null)
  if (!candidate) return null
  return parseNaturalDuration(candidate)
}

/**
 * Parse natural duration/time strings into seconds:
 * `1:07:12`, `14:20`, `1h10m15s`, `70m`, `4215`, `4215s`.
 */
export function parseNaturalDuration(raw: string): number | null {
  const s = (raw || '').trim().toLowerCase()
  if (!s) return null
  if (/^\d+(?:\.\d+)?s?$/.test(s)) {
    const num = Number(s.replace(/s$/, ''))
    return Number.isFinite(num) && num >= 0 ? Math.round(num) : null
  }
  const hmsMatch = s.match(/^(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s?)?$/)
  if (hmsMatch && (hmsMatch[1] || hmsMatch[2] || hmsMatch[3])) {
    const h = Number(hmsMatch[1] || 0)
    const m = Number(hmsMatch[2] || 0)
    const sec = Number(hmsMatch[3] || 0)
    return h * 3600 + m * 60 + sec
  }
  const colonParts = s.split(':').map(p => p.trim())
  if (colonParts.length >= 2 && colonParts.length <= 3 && colonParts.every(p => /^\d+$/.test(p))) {
    const nums = colonParts.map(Number)
    if (nums.length === 2) {
      const [m, sec] = nums
      return sec < 60 ? m * 60 + sec : null
    }
    const [h, m, sec] = nums
    return m < 60 && sec < 60 ? h * 3600 + m * 60 + sec : null
  }
  return null
}

/** Format seconds cleanly as `MM:SS` (<1h) or `HH:MM:SS` (>=1h). */
export function formatRangeClock(seconds: number): string {
  const total = Math.max(0, Math.round(Number.isFinite(seconds) ? seconds : 0))
  const h = Math.floor(total / 3600)
  const m = Math.floor((total % 3600) / 60)
  const s = total % 60
  const pad = (n: number) => String(n).padStart(2, '0')
  return h > 0 ? `${pad(h)}:${pad(m)}:${pad(s)}` : `${pad(m)}:${pad(s)}`
}

/** Default range suggested from a URL timestamp: 30 minutes forward (clamped to duration). */
export function defaultTimestampRange(timestampSec: number, totalSec: number | null | undefined): TimeRange {
  const start = Math.max(0, Math.round(timestampSec))
  const defaultSpan = 30 * 60
  if (typeof totalSec === 'number' && Number.isFinite(totalSec) && totalSec > 0) {
    const clampedStart = Math.min(start, Math.max(0, Math.round(totalSec) - 60))
    const end = Math.min(Math.round(totalSec), clampedStart + defaultSpan)
    return { start: clampedStart, end: Math.max(clampedStart + 10, end) }
  }
  return { start, end: start + defaultSpan }
}

/** Clamp and validate a user-entered time against `[0, totalSec]`. */
export function parseRangeInput(raw: string, totalSec: number): number | null {
  const parsed = parseNaturalDuration(raw)
  if (parsed === null) return null
  return Math.max(0, Math.min(Math.round(totalSec), parsed))
}

export interface RangeSavingsMeta {
  selectedMin: number
  pct: number
  savedPct: number
  speedup: string
}

export function computeSavingsMeta(startSec: number, endSec: number, totalSec: number): RangeSavingsMeta {
  const safeTotal = Math.max(1, totalSec)
  const span = Math.max(1, Math.min(safeTotal, endSec - startSec))
  const selectedMin = Math.max(1, Math.round(span / 60))
  const pct = Math.max(1, Math.min(100, Math.round((span / safeTotal) * 100)))
  const savedPct = Math.max(0, 100 - pct)
  const rawSpeedup = safeTotal / span
  const speedup = rawSpeedup >= 10 ? rawSpeedup.toFixed(0) : rawSpeedup.toFixed(1)
  return { selectedMin, pct, savedPct, speedup }
}

export interface ChapterSelection {
  firstIdx: number
  lastIdx: number
  range: TimeRange
}

/**
 * Contiguous chapter selection:
 * - No current selection -> select clicked chapter `[idx, idx]`
 * - Click same single selected chapter -> clear (`null`)
 * - Otherwise extend/contract contiguous span `[min(anchor, idx), max(anchor, idx)]`
 */
export function toggleChapterSelection(
  chapters: readonly VideoChapter[],
  current: { firstIdx: number; lastIdx: number } | null,
  clickedIdx: number,
): ChapterSelection | null {
  if (clickedIdx < 0 || clickedIdx >= chapters.length) return null
  if (!current) {
    const ch = chapters[clickedIdx]!
    return { firstIdx: clickedIdx, lastIdx: clickedIdx, range: { start: ch.start_sec, end: ch.end_sec } }
  }
  if (current.firstIdx === clickedIdx && current.lastIdx === clickedIdx) {
    return null
  }
  const firstIdx = Math.min(current.firstIdx, clickedIdx)
  const lastIdx = Math.max(current.lastIdx, clickedIdx)
  // If user clicks inside an already-multi-chapter span, narrow to that single chapter.
  if (clickedIdx > current.firstIdx && clickedIdx < current.lastIdx) {
    const ch = chapters[clickedIdx]!
    return { firstIdx: clickedIdx, lastIdx: clickedIdx, range: { start: ch.start_sec, end: ch.end_sec } }
  }
  return {
    firstIdx,
    lastIdx,
    range: { start: chapters[firstIdx]!.start_sec, end: chapters[lastIdx]!.end_sec },
  }
}

export interface RangePreset {
  id: 'full' | 'first30' | 'middle' | 'last30' | 'second_half'
  labelKey: string
  range: TimeRange | null
}

/** Build sensible quick presets for the given video duration. */
export function buildRangePresets(totalSec: number): RangePreset[] {
  const dur = Math.max(0, Math.round(totalSec))
  const list: RangePreset[] = [{ id: 'full', labelKey: '整条视频', range: null }]
  if (dur > 35 * 60) {
    list.push({ id: 'first30', labelKey: '前 30 分钟', range: { start: 0, end: 30 * 60 } })
    const midSpan = Math.min(Math.round(dur * 0.4), 45 * 60)
    const midStart = Math.round((dur - midSpan) / 2)
    list.push({ id: 'middle', labelKey: '中间精华段', range: { start: midStart, end: midStart + midSpan } })
    list.push({ id: 'last30', labelKey: '最后 30 分钟', range: { start: dur - 30 * 60, end: dur } })
    list.push({ id: 'second_half', labelKey: '后半段', range: { start: Math.round(dur / 2), end: dur } })
  } else if (dur > 6 * 60) {
    const half = Math.round(dur / 2)
    list.push({ id: 'first30', labelKey: '前半段', range: { start: 0, end: half } })
    const q1 = Math.round(dur * 0.25)
    const q3 = Math.round(dur * 0.75)
    list.push({ id: 'middle', labelKey: '中间精华段', range: { start: q1, end: q3 } })
    list.push({ id: 'second_half', labelKey: '后半段', range: { start: half, end: dur } })
  }
  return list
}

export interface BubbleDimensions {
  width: number
  height: number
  orientation: 'portrait' | 'landscape' | 'square'
}

/**
 * Compute hover preview bubble dimensions matching the source video's real aspect ratio
 * so portrait (9:16), square (1:1), and landscape (16:9) frames never distort.
 */
export function computeBubbleDimensions(videoWidth: number, videoHeight: number): BubbleDimensions {
  if (
    !Number.isFinite(videoWidth)
    || !Number.isFinite(videoHeight)
    || videoWidth <= 0
    || videoHeight <= 0
  ) {
    return { width: 148, height: 84, orientation: 'landscape' }
  }
  const ratio = videoWidth / videoHeight
  if (Math.abs(ratio - 1) <= 0.1) {
    return { width: 104, height: 104, orientation: 'square' }
  }
  if (videoHeight > videoWidth) {
    // Portrait (e.g. 9:16 -> 81x144, 3:4 -> 84x112)
    const maxW = 84
    const maxH = 144
    let height = maxH
    let width = Math.round(height * ratio)
    if (width > maxW) {
      width = maxW
      height = Math.round(width / ratio)
    }
    width = Math.max(60, Math.min(maxW, width))
    height = Math.max(96, Math.min(maxH, height))
    return { width, height, orientation: 'portrait' }
  }
  // Landscape (e.g. 16:9 -> 148x83)
  const maxW = 148
  const maxH = 88
  let width = maxW
  let height = Math.round(width / ratio)
  if (height > maxH) {
    height = maxH
    width = Math.round(height * ratio)
  }
  width = Math.max(112, Math.min(maxW, width))
  height = Math.max(64, Math.min(maxH, height))
  return { width, height, orientation: 'landscape' }
}

/** Evenly spaced keyframe timestamps for local filmstrip thumbnail extraction. */
export function computeFilmstripTimestamps(durationSec: number, count = 12): number[] {
  if (!Number.isFinite(durationSec) || durationSec <= 0) return []
  const n = Math.max(1, Math.min(16, Math.round(count)))
  const safeMax = Math.max(0, durationSec - 0.08)
  const out: number[] = []
  for (let i = 0; i < n; i += 1) {
    const t = ((i + 0.5) / n) * durationSec
    out.push(Math.max(0, Math.min(safeMax, Number(t.toFixed(2)))))
  }
  return out
}
