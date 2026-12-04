import type { Packaging, SubtitleCue } from '../types'
import { MAX_CUE_TEXT_LENGTH, mapCuesToClipSpans, type ClipCueSpan, type VirtualTimeline } from './virtualTimeline'

export interface TranscriptRow extends ClipCueSpan {
  text: string
}

export function singleLineCaption(text: string): string {
  return text.replace(/(?:[ \t]*(?:\r\n?|\n|\\N)[ \t]*)+/g, ' ')
}

export function buildClipTranscript(timeline: VirtualTimeline, cues: SubtitleCue[]): TranscriptRow[] {
  const rows: TranscriptRow[] = []
  // Spans for the same source cue arrive together, in scene order.
  for (const span of mapCuesToClipSpans(timeline, cues)) {
    const previous = rows[rows.length - 1]
    if (previous?.cueIndex === span.cueIndex &&
        previous.sourceEnd === span.sourceStart &&
        Math.abs(previous.clipEnd - span.clipStart) < 0.000001) {
      // A split through an unchanged cue should still display one transcript line.
      previous.sourceEnd = span.sourceEnd
      previous.clipEnd = span.clipEnd
    } else {
      rows.push({ ...span, text: singleLineCaption(cues[span.cueIndex].text) })
    }
  }
  return rows.sort((a, b) => a.clipStart - b.clipStart || a.cueIndex - b.cueIndex)
}

type TranscriptEditResult =
  | { status: 'ok'; packaging: Packaging; cueIndex?: number }
  | { status: 'count' | 'invalid' | 'conflict' }

export function patchTranscriptLines(packaging: Packaging, rows: TranscriptRow[], lines: string[]): TranscriptEditResult {
  if (lines.length !== rows.length) return { status: 'count' }
  const replacements = new Map<number, string>()
  for (let index = 0; index < rows.length; index += 1) {
    const row = rows[index]
    const text = singleLineCaption(lines[index])
    if (text === row.text) continue
    if (!text.trim() || text.length > MAX_CUE_TEXT_LENGTH) return { status: 'invalid' }
    const existing = replacements.get(row.cueIndex)
    if (existing !== undefined && existing !== text) return { status: 'conflict' }
    replacements.set(row.cueIndex, text)
  }
  if (replacements.size === 0) return { status: 'ok', packaging }
  const cues = packaging.cues.map((cue, index) => {
    const text = replacements.get(index)
    return text === undefined ? cue : { ...cue, text }
  })
  const cueIndex = replacements.size === 1 ? replacements.keys().next().value : undefined
  return { status: 'ok', packaging: { ...packaging, cues }, cueIndex }
}

export function transcriptCursorOffset(text: string, updatedLines: string[], offset: number): number {
  const beforeCursor = text.slice(0, offset).split('\n')
  const row = beforeCursor.length - 1
  if (row >= updatedLines.length) return updatedLines.join('\n').length
  const column = beforeCursor[beforeCursor.length - 1].length
  const start = updatedLines.slice(0, row).reduce((length, line) => length + line.length + 1, 0)
  return start + Math.min(column, updatedLines[row].length)
}
