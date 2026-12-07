import type { CropPoint, Draft, Packaging, Scene } from '../types'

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
 * `packaging` yet, scaffolds a backend-valid `Packaging` seeded from the visible cues so inline
 * subtitle edits save and render cleanly.
 */
export function upsertEditableCueText(
  draft: Draft,
  visibleCues: { start: number; end: number; text: string }[],
  targetCue: { start: number; end: number; text: string },
  nextText: string,
): Packaging | null {
  const cleaned = nextText.slice(0, 600)
  if (!cleaned.trim()) return null

  const matchCue = (c: { start: number; end: number }) =>
    Math.abs(c.start - targetCue.start) < 0.02 && Math.abs(c.end - targetCue.end) < 0.02

  if (draft.packaging?.cues?.length) {
    const idx = draft.packaging.cues.findIndex(matchCue)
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

  const detectCueSourceLanguage = (rows: { text: string }[]): Packaging['source_language'] => {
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

  const detectedSourceLang = detectCueSourceLanguage(visibleCues)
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
  const baseCues = visibleCues
    .filter(c => c.end > c.start && c.text.trim())
    .slice(0, 600)
    .map(c => ({
      start: c.start,
      end: c.end,
      text: matchCue(c) ? cleaned : c.text.slice(0, 600),
      original: c.text.slice(0, 900),
    }))
  if (!baseCues.length) return null

  if (draft.packaging) {
    return { ...draft.packaging, cues: baseCues }
  }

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

/** Join visible subtitle cues into plain multi-line transcript text for one-click copy. */
export function formatTranscriptText(cues: ReadonlyArray<{ text?: string | null }>): string {
  return cues
    .map(cue => (cue.text ?? '').trim())
    .filter(Boolean)
    .join('\n')
}
