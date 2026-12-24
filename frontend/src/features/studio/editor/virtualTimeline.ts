import type { CropPoint, Draft, ExportPreviewSpan, Packaging, Scene, SubtitleCue } from '../types'

/**
 * Unified logical timeline mapping multi-scene drafts (`Scene[]`) onto a continuous `[0, totalDuration]` clip clock.
 *
 * Also defines typed extension slots (`TimelineTrackSlot`, `TimelineOverlayMarker`) so future
 * Auto B-roll, Hook Studio, and motion overlay layers can bind to the exact same `clipTime` coordinate system.
 */

export interface TimelineSegment {
  sceneIndex: number
  scene: Scene
  clipStart: number
  clipEnd: number
  duration: number
}

export interface VirtualTimeline {
  segments: TimelineSegment[]
  totalDuration: number
}

export interface ClipLocation {
  sceneIndex: number
  scene: Scene
  sourceTime: number
  sceneOffset: number
}

/** Future extension contract for Auto B-roll, Hook Studio, and timed motion overlays. */
export interface TimelineOverlayMarker {
  id: string
  track: 'caption' | 'hook' | 'broll' | 'tag'
  clipStart: number
  clipEnd: number
  label: string
}

export interface TimelineTrackSlot {
  id: string
  kind: 'caption' | 'hook' | 'broll'
  markers: TimelineOverlayMarker[]
}

const MIN_SCENE_SEC = 0.1

function roundTenth(v: number): number {
  return Math.round(v * 100) / 100
}

export function buildTimeline(scenes: Scene[]): VirtualTimeline {
  const segments: TimelineSegment[] = []
  let cursor = 0
  for (let i = 0; i < scenes.length; i += 1) {
    const scene = scenes[i]
    const duration = Math.max(MIN_SCENE_SEC, Number.isFinite(scene.end - scene.start) ? scene.end - scene.start : MIN_SCENE_SEC)
    const clipStart = cursor
    const clipEnd = cursor + duration
    segments.push({ sceneIndex: i, scene, clipStart, clipEnd, duration })
    cursor = clipEnd
  }
  return { segments, totalDuration: cursor }
}

export function clipToSource(timeline: VirtualTimeline, clipTime: number): ClipLocation | null {
  if (!timeline.segments.length) return null
  const clamped = Math.max(0, Math.min(clipTime, timeline.totalDuration))
  for (let i = 0; i < timeline.segments.length; i += 1) {
    const seg = timeline.segments[i]
    const isLast = i === timeline.segments.length - 1
    if (clamped < seg.clipEnd || isLast) {
      const sceneOffset = Math.max(0, Math.min(clamped - seg.clipStart, seg.duration))
      return {
        sceneIndex: seg.sceneIndex,
        scene: seg.scene,
        sourceTime: seg.scene.start + sceneOffset,
        sceneOffset,
      }
    }
  }
  return null
}

/** Find the first playable part of a subtitle, even when a cut trims its start. */
export function subtitlePlaybackLocation(timeline: VirtualTimeline, cue: SubtitleCue): ClipLocation | null {
  for (const segment of timeline.segments) {
    const sourceTime = Math.max(cue.start, segment.scene.start)
    if (Math.min(cue.end, segment.scene.end) - sourceTime > 0.05) {
      return {
        sceneIndex: segment.sceneIndex,
        scene: segment.scene,
        sourceTime,
        sceneOffset: sourceTime - segment.scene.start,
      }
    }
  }
  return null
}

export type SubtitlePreviewPosition = { sourceTime: number; clipTime: number }

export function exportedSubtitlePosition(spans: ReadonlyArray<ExportPreviewSpan>, cue: SubtitleCue): SubtitlePreviewPosition | null {
  for (const [start, end, offset] of spans) {
    const sourceTime = Math.max(start, cue.start)
    if (sourceTime < Math.min(end, cue.end)) {
      return { sourceTime, clipTime: offset + (sourceTime - start) }
    }
  }
  return null
}

export function exportedSourceTime(spans: ReadonlyArray<ExportPreviewSpan>, clipTime: number): number | null {
  for (let i = spans.length - 1; i >= 0; i -= 1) {
    const [start, end, offset] = spans[i]
    if (clipTime >= offset) {
      const seek = start + clipTime - offset
      return seek < end ? seek : null
    }
  }
  return null
}

export function sourceToClip(timeline: VirtualTimeline, sceneIndex: number, sourceTime: number): number {
  const seg = timeline.segments[sceneIndex]
  if (!seg) return 0
  const offset = Math.max(0, Math.min(sourceTime - seg.scene.start, seg.duration))
  return seg.clipStart + offset
}

/**
 * Slice and rebase a scene's `crop_track` when its source window changes from `[origStart, origEnd]`
 * to `[newStart, newEnd]`, keeping the active framing at `newStart` anchored at `start: 0`.
 */
export function rebaseCropTrack(
  track: CropPoint[] | null | undefined,
  origStart: number,
  newStart: number,
  newEnd: number,
  fallbackCrop = 0.5,
): CropPoint[] | null {
  if (!track || !track.length) return null
  const sorted = [...track].sort((a, b) => a.start - b.start)
  const delta = newStart - origStart
  const maxRel = Math.max(0, newEnd - newStart)

  // Determine the framing active at `newStart` (relative offset `delta` in original coordinates).
  let anchor: CropPoint = sorted[0]
  for (const pt of sorted) {
    if (pt.start <= Math.max(0, delta) + 1e-6) anchor = pt
  }

  const out: CropPoint[] = [{
    start: 0,
    ...(anchor.clear_y ? { clear_y: anchor.clear_y } : {}),
    ...(anchor.face_band ? { face_band: anchor.face_band } : {}),
    crop_x: anchor.crop_x ?? fallbackCrop,
    mode: anchor.mode || 'crop',
    ease: 0,
  }]

  for (const pt of sorted) {
    const shifted = roundTenth(pt.start - delta)
    if (shifted > 0.02 && shifted < maxRel - 0.02) {
      out.push({ ...pt, start: shifted })
    }
  }
  return out
}

export function trimSceneEdge(
  scenes: Scene[],
  index: number,
  edge: 'start' | 'end',
  nextTime: number,
  sourceDuration?: number,
): Scene[] {
  const target = scenes[index]
  if (!target || !Number.isFinite(nextTime)) return scenes
  let nextStart = target.start
  let nextEnd = target.end
  const maxEnd = sourceDuration !== undefined && Number.isFinite(sourceDuration) ? sourceDuration : Number.POSITIVE_INFINITY

  if (edge === 'start') {
    nextStart = roundTenth(Math.max(0, Math.min(nextTime, target.end - MIN_SCENE_SEC)))
  } else {
    nextEnd = roundTenth(Math.min(maxEnd, Math.max(nextTime, target.start + MIN_SCENE_SEC)))
  }

  if (Math.abs(nextStart - target.start) < 1e-4 && Math.abs(nextEnd - target.end) < 1e-4) {
    return scenes
  }

  const rebasedTrack = rebaseCropTrack(target.crop_track, target.start, nextStart, nextEnd, target.crop_x ?? 0.5)
  const updated: Scene = {
    ...target,
    start: nextStart,
    end: nextEnd,
    ...(rebasedTrack ? { crop_track: rebasedTrack } : {}),
  }
  return scenes.map((sc, i) => (i === index ? updated : sc))
}

export interface SplitSceneResult {
  scenes: Scene[]
  selectedIndex: number
  didSplit: boolean
}

export function splitSceneAt(scenes: Scene[], clipTime: number, newId: string): SplitSceneResult {
  if (scenes.length >= 30) return { scenes, selectedIndex: 0, didSplit: false }
  const timeline = buildTimeline(scenes)
  const loc = clipToSource(timeline, clipTime)
  if (!loc) return { scenes, selectedIndex: 0, didSplit: false }

  const { scene, sceneIndex, sourceTime } = loc
  const cut = roundTenth(sourceTime)
  if (cut - scene.start < MIN_SCENE_SEC * 2 || scene.end - cut < MIN_SCENE_SEC * 2) {
    return { scenes, selectedIndex: sceneIndex, didSplit: false }
  }

  const leftTrack = rebaseCropTrack(scene.crop_track, scene.start, scene.start, cut, scene.crop_x ?? 0.5)
  const rightTrack = rebaseCropTrack(scene.crop_track, scene.start, cut, scene.end, scene.crop_x ?? 0.5)

  const left: Scene = {
    ...scene,
    end: cut,
    ...(leftTrack ? { crop_track: leftTrack } : {}),
  }
  const right: Scene = {
    ...scene,
    id: newId,
    start: cut,
    ...(rightTrack ? { crop_track: rightTrack } : {}),
  }

  const next = [...scenes.slice(0, sceneIndex), left, right, ...scenes.slice(sceneIndex + 1)]
  return { scenes: next, selectedIndex: sceneIndex + 1, didSplit: true }
}

/**
 * Map source-time cues (from `draft.packaging.cues` or `/subtitles`) onto unified `clipTime` segments
 * for rendering on the compact caption indicator strip.
 */
export function mapCuesToClipMarkers(
  timeline: VirtualTimeline,
  cues: { start: number; end: number; text: string }[],
): TimelineOverlayMarker[] {
  if (!timeline.segments.length || !cues.length) return []
  const markers: TimelineOverlayMarker[] = []
  for (let ci = 0; ci < cues.length; ci += 1) {
    const cue = cues[ci]
    for (const seg of timeline.segments) {
      const ovStart = Math.max(cue.start, seg.scene.start)
      const ovEnd = Math.min(cue.end, seg.scene.end)
      if (ovEnd - ovStart > 0.04) {
        markers.push({
          id: `cue-${ci}-${seg.sceneIndex}`,
          track: 'caption',
          clipStart: seg.clipStart + (ovStart - seg.scene.start),
          clipEnd: seg.clipStart + (ovEnd - seg.scene.start),
          label: cue.text,
        })
      }
    }
  }
  return markers
}

/** Filter source-timed cues to only those overlapping at least one active scene in `scenes`. */
export function cuesInScenes<T extends { start: number; end: number }>(cues: T[], scenes: Scene[]): T[] {
  if (!cues.length || !scenes.length) return []
  return cues.filter(c => scenes.some(sc => Math.min(c.end, sc.end) - Math.max(c.start, sc.start) > 0.05))
}

/** Keep one line per cue, ordered by its first appearance on the edited timeline. */
export function cuesInPlaybackOrder<T extends { start: number; end: number }>(cues: T[], scenes: Scene[]): T[] {
  const pending = new Set([...cues].sort((a, b) => a.start - b.start || a.end - b.end))
  const ordered: T[] = []
  for (const scene of scenes) {
    for (const cue of pending) {
      if (Math.min(cue.end, scene.end) - Math.max(cue.start, scene.start) > 0.05) {
        ordered.push(cue)
        pending.delete(cue)
      }
    }
  }
  return ordered
}

/**
 * Patch a single cue text inside `draft.packaging.cues` for inline typo fixes.
 * Returns `null` if the draft has no editable packaging cues or text is blank.
 */
export function patchPackagingCueText(draft: Draft, cueIndex: number, nextText: string): Packaging | null {
  const pkg = draft.packaging
  if (!pkg || !Array.isArray(pkg.cues) || cueIndex < 0 || cueIndex >= pkg.cues.length) return null
  const cleaned = nextText.slice(0, 600)
  if (!cleaned.trim()) return null
  const nextCues = pkg.cues.map((cue, idx) => (idx === cueIndex ? { ...cue, text: cleaned } : cue))
  return { ...pkg, cues: nextCues }
}

/**
 * Update a cue's text on ANY draft (packaged or standalone). When a standalone draft has no
 * `packaging` yet, keep the edit on the source clock and read untouched captions from the source.
 */
export function upsertEditableCueText(
  draft: Draft,
  visibleCues: SubtitleCue[],
  targetCue: SubtitleCue,
  nextText: string,
  sourceLineLimit?: number,
  allSourceCues?: ReadonlyArray<SubtitleCue>,
): Packaging | null {
  const edited = nextText.slice(0, 600)
  if (!edited.trim()) return null
  const cleaned = withHiddenPunctuation(targetCue.text, edited, draft.strip_caption_punctuation)

  if (draft.packaging?.source_cue_line_limit || (!draft.packaging?.cues.length && sourceLineLimit)) {
    const result = applySourceCaptionEdits(draft, visibleCues, new Map([[targetCue, cleaned]]), sourceLineLimit, allSourceCues)
    return result.status === 'updated' ? result.packaging : null
  }

  const matchCue = (c: { start: number; end: number }) =>
    Math.abs(c.start - targetCue.start) < 0.02 && Math.abs(c.end - targetCue.end) < 0.02

  if (draft.packaging?.cues?.length) {
    const selected = draft.packaging.cues.findIndex(c => c === targetCue)
    const exact = selected >= 0 ? selected : draft.packaging.cues.findIndex(c => c.start === targetCue.start && c.end === targetCue.end)
    const idx = exact >= 0 ? exact : draft.packaging.cues.findIndex(matchCue)
    if (idx >= 0) {
      return {
        ...draft.packaging,
        cues: draft.packaging.cues.map((c, i) => (i === idx ? { ...c, text: cleaned } : c)),
      }
    }
    return {
      ...draft.packaging,
      cues: [
        ...draft.packaging.cues,
        { start: targetCue.start, end: Math.max(targetCue.end, targetCue.start + 0.05), text: cleaned, original: targetCue.text },
      ].sort((a, b) => a.start - b.start),
    }
  }

  const seedPool = selectSeedCues(allSourceCues, visibleCues, 600)
  let matched = false
  const targetKey = captionKey(targetCue)
  const baseCues = seedPool.map(c => {
    const isTarget = !matched && (
      c === targetCue
      || (targetCue.source_page_id ? c.source_page_id === targetCue.source_page_id : captionKey(c) === targetKey && c.text === targetCue.text)
      || matchCue(c)
    )
    if (isTarget) matched = true
    return {
      start: c.start,
      end: c.end,
      text: isTarget ? cleaned : c.text.slice(0, 600),
      original: c.text.slice(0, 900),
    }
  })
  return baseCues.length ? packagingWithCues(draft, baseCues, visibleCues) : null
}

const detectCueSourceLanguage = (rows: ReadonlyArray<{ text: string }>): Packaging['source_language'] => {
  const joined = rows.map(r => r.text).join('')
  const cjk = (joined.match(/[\u3400-\u9fff]/g) || []).length
  const kana = (joined.match(/[\u3040-\u30ff]/g) || []).length
  const latin = (joined.match(/[A-Za-z]/g) || []).length
  const arabic = (joined.match(/[\u0600-\u06ff\u0750-\u077f\ufb50-\ufdff\ufe70-\ufeff]/g) || []).length
  const persian = (joined.match(/[\u067e\u0686\u0698\u06af\u06a9\u06cc\u06c0\u06f0-\u06f9]/g) || []).length
  if (kana >= Math.max(5, cjk * 0.1)) return 'ja'
  if (cjk >= Math.max(10, latin * 0.5)) return 'zh'
  if ((arabic >= Math.max(8, latin * 0.5) && persian >= 1) || (persian >= 2 && arabic >= latin)) return 'fa'
  if (latin >= 20 && cjk < latin * 0.05 && arabic < latin * 0.05) return 'en'
  return 'other'
}

function packagingWithCues(
  draft: Draft, baseCues: Packaging['cues'], sourceCues: ReadonlyArray<{ text: string }>,
): Packaging {
  if (draft.packaging) return { ...draft.packaging, cues: baseCues }

  const detectedSourceLang = detectCueSourceLanguage(sourceCues)
  const audienceLang: Packaging['audience_language'] =
    draft.language === 'zh'
      ? 'zh'
      : draft.language === 'ja'
        ? 'ja'
        : draft.language === 'fa'
          ? 'fa'
          : draft.language === 'source' && detectedSourceLang !== 'other'
            ? detectedSourceLang
            : 'en'

  const hookLine = (draft.hook || '').trim().slice(0, 40)
  return {
    version: 1,
    template: audienceLang === 'zh' ? 'interview_zh' : 'podcast_en',
    audience_language: audienceLang,
    source_language: draft.language === 'source' ? audienceLang : detectedSourceLang,
    title_lines: hookLine ? [hookLine] : [],
    title_accent_line: 1,
    title_enabled: Boolean(hookLine),
    captions_enabled: draft.subtitles,
    cues: baseCues,
    speakers: [],
    tags: [],
    tags_enabled: true,
    highlights: [],
    burned_captions: false,
    fallback: false,
  }
}

/** Find an active highlight lead-in scene (`role === 'hook'`) at the front of the timeline. */
export function findHighlightLeadIn(scenes: Scene[]): Scene | undefined {
  return scenes.find(sc => sc.role === 'hook')
}

const CJK_CHAR_END = /[\u3000-\u303f\u3040-\u30ff\u3400-\u9fff\uff00-\uffef]$/
const CJK_CHAR_START = /^[\u3000-\u303f\u3040-\u30ff\u3400-\u9fff\uff00-\uffef]/

/** Join stored `packaging.title_lines` into a single-line input string without losing word spaces. */
export function formatOpeningHeadlineInput(lines: readonly string[] | null | undefined): string {
  const nonEmpty = (lines || []).map(l => l.trim()).filter(Boolean)
  if (!nonEmpty.length) return ''
  return nonEmpty.reduce((acc, line) => {
    if (!acc) return line
    return CJK_CHAR_END.test(acc) && CJK_CHAR_START.test(line) ? `${acc}${line}` : `${acc} ${line}`
  }, '')
}

/** Split an opening headline cleanly into 1–2 balanced lines for `packaging.title_lines` (<= 40 chars/line). */
export function splitOpeningHeadline(text: string): string[] {
  const clean = text.replace(/\r/g, '').trim()
  if (!clean) return []
  if (clean.includes('\n')) {
    return clean.split('\n').map(l => l.trim().slice(0, 40)).filter(Boolean).slice(0, 2)
  }
  if (clean.length <= 12) return [clean]
  // Prefer natural punctuation break near the midpoint.
  const mid = Math.floor(clean.length / 2)
  const breakMarks = /[，,。！？!?\s]/
  let best = -1
  let bestDist = Infinity
  for (let i = 4; i < clean.length - 3; i += 1) {
    if (breakMarks.test(clean[i])) {
      const dist = Math.abs(i - mid)
      if (dist < bestDist) {
        bestDist = dist
        best = i
      }
    }
  }
  if (best > 0) {
    const first = clean.slice(0, best + (clean[best] === ' ' ? 0 : 1)).trim().slice(0, 40)
    const second = clean.slice(best + 1).trim().slice(0, 40)
    if (first && second) return [first, second]
  }
  return [clean.slice(0, mid).trim().slice(0, 40), clean.slice(mid).trim().slice(0, 40)].filter(Boolean)
}

/** Build a Draft patch applying an opening headline (works on both packaging & standalone drafts). */
export function buildOpeningHeadlinePatch(
  draft: Draft,
  text: string,
  recommendedStyle?: Draft['title_style'],
): Partial<Draft> {
  const cleaned = text.slice(0, 120)
  const patch: Partial<Draft> = { hook: cleaned }
  if (draft.packaging) {
    const lines = splitOpeningHeadline(cleaned)
    patch.packaging = {
      ...draft.packaging,
      title_lines: lines.length ? lines : draft.packaging.title_lines,
      title_enabled: lines.length > 0,
    }
  } else if (recommendedStyle) {
    const isArt = !['plain', 'impact', 'card'].includes(recommendedStyle)
    patch.title_style = recommendedStyle
    patch.title_template_version = isArt ? 6 : 1
    patch.title_accent = null
  }
  return patch
}

/**
 * Prepend or replace the `role === 'hook'` highlight lead-in scene at index 0,
 * inheriting exact crop framing (`crop_x` / rebased `crop_track`) from its source scene.
 */
export function applyHighlightLeadIn(
  draft: Draft,
  highlight: { start: number; end: number; scene_id?: string; quote?: string },
  newId: string,
  label: string,
): Scene[] {
  const baseScenes = draft.scenes.filter(s => s.role !== 'hook')
  const start = roundTenth(Math.max(0, highlight.start))
  const end = roundTenth(Math.max(start + 0.5, highlight.end))
  const donor =
    baseScenes.find(s => highlight.scene_id && s.id === highlight.scene_id) ||
    baseScenes.find(s => start >= s.start - 0.1 && end <= s.end + 0.1) ||
    baseScenes[0]

  const inheritedCropX = donor?.crop_x ?? draft.crop_x ?? 0.5
  const inheritedTrack = donor?.crop_track?.length
    ? rebaseCropTrack(donor.crop_track, donor.start, start, end, inheritedCropX)
    : undefined

  const hookScene: Scene = {
    id: newId,
    role: 'hook',
    label: label.slice(0, 120),
    start,
    end,
    evidence: (highlight.quote || '').slice(0, 1000),
    crop_x: inheritedCropX,
    ...(inheritedTrack ? { crop_track: inheritedTrack } : {}),
  }
  return [hookScene, ...baseScenes].slice(0, 30)
}

/** Remove any `role === 'hook'` highlight lead-in scene without ever emptying the timeline. */
export function removeHighlightLeadIn(scenes: Scene[]): Scene[] {
  const remaining = scenes.filter(s => s.role !== 'hook')
  return remaining.length ? remaining : scenes
}

function transcriptLine(text?: string | null): string {
  return (text ?? '').replace(/[\r\n]+/g, ' ').trim()
}

/** Separate visible subtitle cues with a blank line for reading and copying. */
export function formatTranscriptText(cues: ReadonlyArray<{ text?: string | null }>, strip?: boolean): string {
  return cues.map(cue => transcriptLine(strip ? withoutEndingPunctuation(cue.text ?? '') : cue.text)).filter(Boolean).join('\n\n')
}

/** Pair text lines with their original cue. Blank lines are visual separators. */
export function transcriptRows(text: string, cues: ReadonlyArray<SubtitleCue>) {
  const lines = text.split(/\r\n|\r|\n/)
  const visibleCues = cues.filter(cue => transcriptLine(cue.text))
  const matched = lines.filter(line => line.trim()).length === visibleCues.length
  let cueIndex = 0
  return lines.map(line => ({
    text: line,
    cue: matched && line.trim() ? visibleCues[cueIndex++] : undefined,
  }))
}

type TranscriptReplacement =
  | { status: 'updated'; packaging: Packaging }
  | { status: 'unchanged' }
  | { status: 'line_count'; expected: number; actual: number }
  | { status: 'line_length'; line: number }
  | { status: 'too_many_cues' }

/** Apply a complete transcript to its existing cues, in playback order, without retiming. */
export function replaceTranscriptText(
  draft: Draft,
  orderedCues: ReadonlyArray<SubtitleCue>,
  text: string,
  sourceLineLimit?: number,
  allSourceCues?: ReadonlyArray<SubtitleCue>,
): TranscriptReplacement {
  const cues = orderedCues.filter(cue => transcriptLine(cue.text))
  const lines = text.split(/\r\n|\r|\n/).map(line => line.trim()).filter(Boolean)
  if (lines.length !== cues.length) {
    return { status: 'line_count', expected: cues.length, actual: lines.length }
  }
  const tooLong = lines.findIndex(line => line.length > 600 && Array.from(line).length > 600)
  if (tooLong >= 0) return { status: 'line_length', line: tooLong + 1 }

  const strip = draft.strip_caption_punctuation
  const edits = new Map(cues.flatMap((cue, index) => {
    const shown = strip ? withoutEndingPunctuation(cue.text) : cue.text
    return transcriptLine(shown) === lines[index] ? [] : [[cue, withHiddenPunctuation(cue.text, lines[index], strip)] as const]
  }))
  if (draft.packaging?.source_cue_line_limit || (!draft.packaging?.cues.length && sourceLineLimit)) {
    return applySourceCaptionEdits(draft, cues, edits, sourceLineLimit, allSourceCues)
  }
  return applyTranscriptEdits(draft, cues, edits, allSourceCues)
}

const SENTENCE_END_PUNCTUATION = /[,.!?;:，。！？；：、．…‥｡､﹐﹑﹒﹔﹕﹖﹗،؛؟۔।॥‼⁇⁈⁉]+(?=[\p{Pe}\p{Pf}"']*\s*$)/u

export function withoutEndingPunctuation(text: string): string {
  const cleaned = text.replace(SENTENCE_END_PUNCTUATION, '')
  return /[^\p{P}\s]/u.test(cleaned) ? cleaned : text
}

function withHiddenPunctuation(original: string, edited: string, strip?: boolean) {
  if (!strip || SENTENCE_END_PUNCTUATION.test(edited)) return edited
  const hidden = original.match(SENTENCE_END_PUNCTUATION)?.[0]
  if (!hidden || withoutEndingPunctuation(original) === original || Array.from(edited).length + hidden.length > 600) {
    return edited
  }
  return edited.replace(/[\p{Pe}\p{Pf}"']*\s*$/u, closing => hidden + closing)
}

const captionTimeKey = ({ start, end }: SubtitleCue) => `${start}:${end}`
export const captionKey = (cue: SubtitleCue) => cue.source_page_id ?? captionTimeKey(cue)

function indexSourceCuesByTime(sourceCues: ReadonlyArray<SubtitleCue>): Map<string, SubtitleCue[]> {
  const sourceByTime = new Map<string, SubtitleCue[]>()
  for (const cue of sourceCues) {
    const key = captionTimeKey(cue)
    const sameTime = sourceByTime.get(key)
    if (sameTime) sameTime.push(cue)
    else sourceByTime.set(key, [cue])
  }
  return sourceByTime
}

type PackagingCue = Packaging['cues'][number]

function matchLegacySourceCue(
  cue: PackagingCue,
  sourceByTime: Map<string, SubtitleCue[]>,
  claimed: Set<string>,
): SubtitleCue | undefined {
  const candidates = (sourceByTime.get(captionTimeKey(cue)) ?? []).filter(source => !claimed.has(captionKey(source)))
  return candidates.find(source => source.text.slice(0, 900) === cue.original) ?? candidates[0]
}

function selectSeedCues(
  allSourceCues: ReadonlyArray<SubtitleCue> | undefined,
  visibleCues: ReadonlyArray<SubtitleCue>,
  maxCount: number,
): SubtitleCue[] {
  const validVisible = visibleCues.filter(cue => cue.end > cue.start && cue.text.trim())
  if (!allSourceCues?.length) {
    return validVisible.slice(0, maxCount).sort((a, b) => a.start - b.start || a.end - b.end)
  }
  const validAll = allSourceCues.filter(cue => cue.end > cue.start && cue.text.trim())
  if (validAll.length <= maxCount) {
    return [...validAll].sort((a, b) => a.start - b.start || a.end - b.end)
  }
  const visibleSet = new Set(validVisible)
  const visibleKeys = new Set(validVisible.map(c => `${captionKey(c)}:${c.text}`))
  const chosen: SubtitleCue[] = [...validVisible]
  const minStart = validVisible.reduce((acc, c) => Math.min(acc, c.start), Infinity)
  const maxEnd = validVisible.reduce((acc, c) => Math.max(acc, c.end), -Infinity)
  const center = Number.isFinite(minStart) && Number.isFinite(maxEnd) ? (minStart + maxEnd) / 2 : 0
  const extras = validAll
    .filter(c => !visibleSet.has(c) && !visibleKeys.has(`${captionKey(c)}:${c.text}`))
    .sort((a, b) => Math.abs((a.start + a.end) / 2 - center) - Math.abs((b.start + b.end) / 2 - center))
  for (const extra of extras) {
    if (chosen.length >= maxCount) break
    chosen.push(extra)
  }
  return chosen.sort((a, b) => a.start - b.start || a.end - b.end)
}

export function editableCaptionCues(draft: Pick<Draft, 'packaging'> | null, sourceCues: SubtitleCue[]): SubtitleCue[] {
  const pack = draft?.packaging
  if (!pack?.cues.length) return sourceCues
  if (!pack.source_cue_line_limit) return pack.cues
  const cues = new Map(sourceCues.map(cue => [captionKey(cue), cue]))
  const edited = new Set(pack.cues.filter(cue => cue.source_page_id).map(captionKey))
  const sourceByTime = edited.size < pack.cues.length ? indexSourceCuesByTime(sourceCues) : new Map<string, SubtitleCue[]>()
  for (const cue of pack.cues) {
    if (cue.source_page_id) {
      cues.set(captionKey(cue), cue)
      continue
    }
    const matching = matchLegacySourceCue(cue, sourceByTime, edited)
    const key = captionKey(matching ?? cue)
    edited.add(key)
    cues.set(key, { ...cue, source_page_id: matching?.source_page_id })
  }
  return Array.from(cues.values()).sort((a, b) => a.start - b.start || a.end - b.end)
}

function applySourceCaptionEdits(
  draft: Draft,
  cues: ReadonlyArray<SubtitleCue>,
  edits: ReadonlyMap<SubtitleCue, string>,
  sourceLineLimit?: number,
  allSourceCues?: ReadonlyArray<SubtitleCue>,
): TranscriptReplacement {
  if (!edits.size) return { status: 'unchanged' }
  const existingCues = draft.packaging?.cues ?? []
  const current = new Map<string, PackagingCue>()
  const claimed = new Set<string>()
  for (const cue of existingCues) {
    if (cue.source_page_id) {
      const key = captionKey(cue)
      claimed.add(key)
      current.set(key, cue)
    }
  }
  const hasLegacy = existingCues.some(cue => !cue.source_page_id)
  if (hasLegacy) {
    const sourcePool = allSourceCues?.length ? allSourceCues : cues
    const sourceByTime = indexSourceCuesByTime(sourcePool)
    existingCues.forEach((cue, index) => {
      if (cue.source_page_id) return
      const matching = matchLegacySourceCue(cue, sourceByTime, claimed)
      if (matching?.source_page_id) {
        const ownerKey = captionKey(matching)
        claimed.add(ownerKey)
        current.set(ownerKey, { ...cue, source_page_id: matching.source_page_id })
      } else {
        // Keep unmatched legacy records under a unique key so sibling edits can never delete them.
        const fallbackKey = current.has(captionTimeKey(cue)) ? `${captionTimeKey(cue)}#legacy:${index}` : captionTimeKey(cue)
        current.set(fallbackKey, cue)
      }
    })
  }
  for (const [cue, text] of edits) {
    const key = captionKey(cue)
    const existing = current.get(key)
    const cueOriginal = 'original' in cue && typeof cue.original === 'string' ? cue.original : undefined
    current.set(key, {
      ...existing, start: cue.start, end: cue.end, source_page_id: cue.source_page_id,
      text, original: existing?.original ?? cueOriginal ?? cue.text.slice(0, 900),
    })
  }
  if (current.size > 600) return { status: 'too_many_cues' }
  return { status: 'updated', packaging: {
    ...packagingWithCues(draft, Array.from(current.values()), cues),
    source_cue_line_limit: draft.packaging?.source_cue_line_limit ?? sourceLineLimit,
  } }
}

function applyTranscriptEdits(
  draft: Draft,
  cues: ReadonlyArray<SubtitleCue>,
  edits: ReadonlyMap<SubtitleCue, string>,
  allSourceCues?: ReadonlyArray<SubtitleCue>,
): TranscriptReplacement {
  if (!edits.size) return { status: 'unchanged' }

  const current = draft.packaging?.cues
  if (current?.length) {
    const next = current.map(cue => {
      const replacement = edits.get(cue)
      return replacement === undefined ? cue : { ...cue, text: replacement }
    })
    return { status: 'updated', packaging: packagingWithCues(draft, next, cues) }
  }
  if (cues.length > 600) return { status: 'too_many_cues' }
  const editsByKey = new Map<string, string>()
  for (const [editedCue, replacement] of edits) {
    editsByKey.set(`${captionKey(editedCue)}:${editedCue.text}`, replacement)
  }
  const seedPool = selectSeedCues(allSourceCues, cues, 600)
  const seeded = seedPool.map(cue => {
    const replacement = edits.get(cue) ?? editsByKey.get(`${captionKey(cue)}:${cue.text}`)
    return {
      start: cue.start, end: cue.end, text: replacement ?? cue.text.slice(0, 600), original: cue.text.slice(0, 900),
    }
  }).sort((a, b) => a.start - b.start || a.end - b.end)
  return { status: 'updated', packaging: packagingWithCues(draft, seeded, cues) }
}
