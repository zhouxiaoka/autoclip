import { useCallback, useEffect, useMemo, useState } from 'react'
import { studioApi } from '../api'
import { Draft, SubtitleCue } from '../types'
import { cuesInPlaybackOrder, cuesInScenes, editableCaptionCues, trimSceneEdge } from './virtualTimeline'

interface UseEditorSubtitlesOptions {
  projectId: string
  draft: Draft | null
  sourceSize: { width: number; height: number }
  sourceDuration?: number
  patch: (changes: Partial<Draft>, coalesceKey?: string) => void
  seekSourceTime: (sourceSec: number, sceneIndex?: number, autoPlay?: boolean) => void
}

export function useEditorSubtitles({
  projectId,
  draft,
  sourceSize,
  sourceDuration,
  patch,
  seekSourceTime,
}: UseEditorSubtitlesOptions) {
  const [captionPages, setCaptionPages] = useState<{ cues: SubtitleCue[]; line_limit?: number }>({ cues: [] })
  const [sourceCues, setSourceCues] = useState<SubtitleCue[]>([])

  const packaging = draft?.packaging
  const effectiveCues = useMemo(() => editableCaptionCues({ packaging }, captionPages.cues), [packaging, captionPages.cues])
  const previewCues = useMemo(() => cuesInScenes(effectiveCues, draft?.scenes ?? []), [effectiveCues, draft?.scenes])
  const sourceLineLimit = packaging?.source_cue_line_limit
  const aspect = draft?.aspect
  const width = aspect === 'original' ? sourceSize.width : aspect === 'portrait' ? 1080 : 1920
  const height = aspect === 'original' ? sourceSize.height : aspect === 'portrait' ? 1920 : 1080

  useEffect(() => {
    if (!aspect) return
    const controller = new AbortController()
    studioApi.subtitles(projectId, undefined, width, height, draft?.subtitle_style, controller.signal, sourceLineLimit)
      .then(v => { if (!controller.signal.aborted) setCaptionPages(v) })
      .catch(() => { if (!controller.signal.aborted) setCaptionPages({ cues: [] }) })
    return () => controller.abort()
  }, [projectId, aspect, width, height, draft?.subtitle_style, sourceLineLimit])

  // Load full-source SRT cues once so user can extend/trim start & end by neighboring sentences.
  useEffect(() => {
    const controller = new AbortController()
    studioApi.subtitles(projectId, undefined, 1080, 1920, 'clean', controller.signal)
      .then(v => { if (!controller.signal.aborted) setSourceCues(v.cues) })
      .catch(() => { if (!controller.signal.aborted) setSourceCues([]) })
    return () => controller.abort()
  }, [projectId])

  // Sentence-level start/end extension & trimming against full source SRT.
  const extendStartToCue = useCallback((cue: SubtitleCue) => {
    if (!draft || !draft.scenes.length) return
    const clampedStart = Math.min(Math.max(0, Number(cue.start.toFixed(2))), draft.scenes[0].end - 0.5)
    const nextScenes = trimSceneEdge(draft.scenes, 0, 'start', clampedStart, sourceDuration)
    const nextPkg = draft.packaging?.cues && !draft.packaging.source_cue_line_limit
      ? {
          ...draft.packaging,
          cues: [
            { start: cue.start, end: cue.end, text: cue.text, original: cue.text },
            ...draft.packaging.cues.filter(c => Math.abs(c.start - cue.start) >= 0.02 || Math.abs(c.end - cue.end) >= 0.02),
          ].sort((a, b) => a.start - b.start),
        }
      : draft.packaging
    patch({ scenes: nextScenes, ...(nextPkg ? { packaging: nextPkg } : {}) })
    seekSourceTime(nextScenes[0]?.start ?? clampedStart)
  }, [draft, sourceDuration, patch, seekSourceTime])

  const extendEndToCue = useCallback((cue: SubtitleCue) => {
    if (!draft || !draft.scenes.length) return
    const maxEnd = sourceDuration ?? cue.end
    const lastIdx = draft.scenes.length - 1
    const clampedEnd = Math.max(Math.min(maxEnd, Number(cue.end.toFixed(2))), draft.scenes[lastIdx].start + 0.5)
    const nextScenes = trimSceneEdge(draft.scenes, lastIdx, 'end', clampedEnd, sourceDuration)
    const nextPkg = draft.packaging?.cues && !draft.packaging.source_cue_line_limit
      ? {
          ...draft.packaging,
          cues: [
            ...draft.packaging.cues.filter(c => Math.abs(c.start - cue.start) >= 0.02 || Math.abs(c.end - cue.end) >= 0.02),
            { start: cue.start, end: cue.end, text: cue.text, original: cue.text },
          ].sort((a, b) => a.start - b.start),
        }
      : draft.packaging
    patch({ scenes: nextScenes, ...(nextPkg ? { packaging: nextPkg } : {}) })
    seekSourceTime(cue.start)
  }, [draft, sourceDuration, patch, seekSourceTime])

  const trimFirstCue = useCallback(() => {
    if (!draft || !draft.scenes.length) return
    const first = draft.scenes[0]
    const visible = cuesInPlaybackOrder(effectiveCues, [first])
    if (visible.length < 2) return
    const nextStart = Number(Math.max(first.start + 0.05, visible[1].start).toFixed(2))
    if (nextStart >= first.end - 0.5) return
    const nextScenes = trimSceneEdge(draft.scenes, 0, 'start', nextStart, sourceDuration)
    const nextPkg = draft.packaging?.cues?.length && !draft.packaging.source_cue_line_limit
      ? { ...draft.packaging, cues: draft.packaging.cues.filter(c => c.end > nextStart + 0.05 || c.end <= first.start || cuesInScenes([c], nextScenes).length > 0) }
      : draft.packaging
    patch({ scenes: nextScenes, ...(nextPkg ? { packaging: nextPkg } : {}) })
    seekSourceTime(nextScenes[0]?.start ?? nextStart)
  }, [draft, effectiveCues, sourceDuration, patch, seekSourceTime])

  const trimLastCue = useCallback(() => {
    if (!draft || !draft.scenes.length) return
    const lastIdx = draft.scenes.length - 1
    const last = draft.scenes[lastIdx]
    const visible = cuesInPlaybackOrder(effectiveCues, [last])
    if (visible.length < 2) return
    const nextEnd = Number(Math.min(last.end - 0.05, visible[visible.length - 2].end).toFixed(2))
    if (nextEnd <= last.start + 0.5) return
    const nextScenes = trimSceneEdge(draft.scenes, lastIdx, 'end', nextEnd, sourceDuration)
    const nextPkg = draft.packaging?.cues?.length && !draft.packaging.source_cue_line_limit
      ? { ...draft.packaging, cues: draft.packaging.cues.filter(c => c.start < nextEnd - 0.05 || c.start >= last.end || cuesInScenes([c], nextScenes).length > 0) }
      : draft.packaging
    patch({ scenes: nextScenes, ...(nextPkg ? { packaging: nextPkg } : {}) })
    seekSourceTime(Math.max(last.start, (nextScenes[lastIdx]?.end ?? nextEnd) - 1.5))
  }, [draft, effectiveCues, sourceDuration, patch, seekSourceTime])

  return {
    captionPages,
    sourceCues,
    effectiveCues,
    previewCues,
    extendStartToCue,
    extendEndToCue,
    trimFirstCue,
    trimLastCue,
  }
}
