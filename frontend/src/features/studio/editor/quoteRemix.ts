import type { Draft, Packaging, Scene, SubtitleCue } from '../types'
import { rebaseCropTrack } from './virtualTimeline'

export interface QuoteRow {
  number: number
  scene: Scene
  included: boolean
  locked: boolean
  fromDraft?: string
  addedCues?: Packaging['cues']
}

// A display page is not a cut point. Reassemble each source SRT row before
// testing scene bounds. Merge intersecting dialogue to avoid replaying audio.
export function quoteRows(scenes: Scene[], cues: SubtitleCue[]): QuoteRow[] {
  const spans: SubtitleCue[] = []
  const pages = new Map<string, SubtitleCue>()
  for (const cue of [...cues].sort((a, b) => a.start - b.start)) {
    if (!Number.isFinite(cue.start) || !Number.isFinite(cue.end) || cue.end <= cue.start) continue
    // source_caption_pages emits "<source hash>:<occurrence>:<page index>".
    const key = cue.source_page_id?.match(/^(.+:\d+):\d+$/)?.[1]
    const previous = key && pages.get(key)
    if (previous) {
      previous.end = Math.max(previous.end, cue.end)
      previous.text += ' ' + cue.text
    } else {
      const span = { ...cue }
      if (key) pages.set(key, span)
      spans.push(span)
    }
  }

  const merged: SubtitleCue[] = []
  for (const span of spans) {
    const prev = merged[merged.length - 1]
    if (prev && span.start < prev.end - 1e-6) {
      prev.end = Math.max(prev.end, span.end)
      prev.text += ' ' + span.text
    } else merged.push(span)
  }

  // Keep the displayed source numbers stable, but never undo the edit order
  // when a previously remixed draft is opened again.
  const groups = scenes.map((): QuoteRow[] => [])
  const ids = scenes.map(s => Number(/^quote-([1-9]\d{0,7})$/.exec(s.id)?.[1]) || 0)
  const occupied = new Set(ids)
  const reused = new Set<number>()
  let fresh = 1
  for (const span of merged) {
    const text = span.text.replace(/\s+/g, ' ').trim()
    if (!text) continue
    const index = scenes.findIndex(s => s.role !== 'hook' && s.start <= span.start + 1e-6 && s.end >= span.end - 1e-6)
    if (index < 0) continue
    const parent = scenes[index]
    const start = Math.max(parent.start, span.start)
    const end = Math.min(parent.end, span.end)
    if (end - start < .1) continue
    while (occupied.has(fresh)) fresh++
    const original = ids[index]
    const number = original && !reused.has(original) ? original : fresh++
    reused.add(number)
    const characters = Array.from(text)
    groups[index].push({
      number, included: true, locked: false,
      scene: {
        ...parent, id: 'quote-' + number, label: characters.slice(0, 120).join(''), evidence: characters.slice(0, 1000).join(''),
        start, end, role: 'main',
        crop_track: rebaseCropTrack(parent.crop_track, parent.start, start, end, parent.crop_x ?? .5),
      },
    })
  }
  return groups.flat()
}

export type QuoteAction = 'open' | 'lock' | 'include' | 'earlier' | 'later'

export function arrangeQuotes(rows: QuoteRow[], index: number, action: QuoteAction): QuoteRow[] {
  const row = rows[index]
  if (!row || (action === 'include' && row.locked)) return rows
  const next = [...rows]
  if (action === 'include') next[index] = { ...row, included: !row.included }
  else if (action === 'lock') next[index] = { ...row, included: true, locked: !row.locked }
  else {
    const destination = action === 'open' ? 0 : index + (action === 'earlier' ? -1 : 1)
    if (destination < 0 || destination >= rows.length) return rows
    next.splice(index, 1)
    next.splice(destination, 0, action === 'open' ? { ...row, included: true, locked: true } : row)
  }
  return next
}

// Studio renders cuts on a 30 Hz grid and the final video frame can
// extend past that grid. Budget conservatively without trimming speech.
export type RemixLimit = 0 | 15 | 30 | 60
const frameBudget = ({ scene }: QuoteRow) => Math.ceil((scene.end - scene.start) * 30 - 1e-8) / 30

export function planRemix(rows: QuoteRow[], limit: number) {
  const reserved = rows.reduce((sum, row) => row.locked ? sum + frameBudget(row) : sum, 0)
  const available = limit ? limit - 1 / 24 : Infinity
  const over = reserved > available + 1e-6 ? reserved - available : 0
  let remaining = available - reserved
  let skipped = 0
  const picked: QuoteRow[] = []
  for (const row of rows) {
    if (!row.locked) {
      if (!row.included) continue
      if (frameBudget(row) > remaining + 1e-6) { skipped++; continue }
      remaining -= frameBudget(row)
    }
    picked.push(row)
  }
  return { picked, scenes: picked.map(r => r.scene), over, skipped }
}

const overlaps = (a: { start: number; end: number }, b: { start: number; end: number }) =>
  a.start < b.end - 1e-6 && b.start < a.end - 1e-6

// PackagingCue limits count Unicode code points, not UTF-16 code units.
function fitsCaption(cue: Packaging['cues'][number]) {
  return Array.from(cue.text).length <= 600
    && Array.from(cue.original ?? '').length <= 900
    && Array.from(cue.source_text ?? '').length <= 900
}

// Sibling drafts share the same source clock. Prefer the current transcript,
// including edits, and only fill gaps with compatible timed package cues.
export function addProjectQuotes(
  rows: QuoteRow[], base: Draft, donor: Draft, transcript: SubtitleCue[], sourcePages: SubtitleCue[] = [],
) {
  let skippedLongCaptions = false
  if (base.id === donor.id || base.language !== donor.language) return { rows, skippedLongCaptions }
  const pack = base.packaging
  const incoming = donor.packaging
  const candidates = quoteRows(donor.scenes, transcript)
  if (pack?.cues.length && !pack.source_cue_line_limit) {
    let cues: Packaging['cues'] = []
    if (incoming?.cues.length && !incoming.source_cue_line_limit) {
      if (incoming.audience_language === pack.audience_language) cues = incoming.cues
    } else if (base.language === 'source') {
      // A draft with a fully packaged transcript doesn't automatically render
      // SRT outside its own range. Carry only the selected source pages across.
      cues = sourcePages.map(c => ({ ...c, original: c.original ?? c.text }))
    }
    for (const borrowed of quoteRows(donor.scenes, cues)) {
      if (pack.cues.some(c => overlaps(c, borrowed.scene))) continue
      const addedCues = cues.filter(c => overlaps(c, borrowed.scene))
      candidates.push({ ...borrowed, addedCues })
    }
  }
  const result = [...rows]
  let next = rows.reduce((max, row) => Math.max(max, row.number), 0)
  for (const row of candidates) {
    if (result.some(existing => overlaps(existing.scene, row.scene))) continue
    if (row.addedCues && !row.addedCues.every(fitsCaption)) {
      skippedLongCaptions = true
      continue
    }
    const number = ++next
    result.push({
      ...row, number, fromDraft: donor.title,
      scene: { ...row.scene, id: 'quote-' + number },
    })
  }
  return { rows: result, skippedLongCaptions }
}

export function remixDraft(base: Draft, picked: QuoteRow[], limit: RemixLimit): Draft {
  const extra = picked.flatMap(r => r.addedCues ?? [])
  const pack = base.packaging
  return {
    ...base, scenes: picked.map(r => r.scene), remix_limit_seconds: limit || null,
    packaging: pack && extra.length
      ? { ...pack, cues: [...pack.cues, ...extra].sort((a, b) => a.start - b.start) }
      : pack,
  }
}

export function quoteRequest(rows: QuoteRow[], limit: RemixLimit, topic: string) {
  return {
    topic: topic.trim(), limit,
    quotes: rows.filter(r => r.included).map(r => ({
      number: r.number, text: r.scene.evidence, duration: frameBudget(r), locked: r.locked,
    })),
  }
}

// A suggestion may only reference enabled rows. Never accept text, times
// or framing from the model, and never silently shorten an invalid proposal.
export function suggestedRows(rows: QuoteRow[], order: number[], limit: RemixLimit): QuoteRow[] | null {
  if (!Array.isArray(order) || !order.length || order.length > 30) return null
  const eligible = new Map(rows.filter(r => r.included).map(r => [r.number, r]))
  const selected: QuoteRow[] = []
  for (const id of order) {
    const row = eligible.get(id)
    if (!row) return null
    eligible.delete(id)
    if (row === rows[0] && row.locked) selected.unshift(row)
    else selected.push(row)
  }
  const rest = rows.filter(r => !selected.includes(r))
  if (rest.some(r => r.locked)) return null
  const plan = planRemix(selected, limit)
  if (plan.over || plan.skipped) return null
  return [...selected, ...rest.map(r => ({ ...r, included: false }))]
}
