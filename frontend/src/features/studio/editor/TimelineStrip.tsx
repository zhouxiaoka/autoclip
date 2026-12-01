import { useRef, useState } from 'react'
import { t } from '../../../i18n'
import { Btn, fmtDuration } from '../../../ui'
import type { Scene } from '../types'
import {
  findHighlightLeadIn,
  mapCuesToClipMarkers,
  trimSceneEdge,
  type TimelineTrackSlot,
  type VirtualTimeline,
} from './virtualTimeline'
import type { SilenceTrimState } from '../DraftSettingsPanel'

const PlaySvg = () => (
  <svg width="11" height="11" viewBox="0 0 16 16" fill="currentColor" aria-hidden="true">
    <path d="M4 2.5v11l9-5.5z" />
  </svg>
)

const PauseSvg = () => (
  <svg width="11" height="11" viewBox="0 0 16 16" fill="currentColor" aria-hidden="true">
    <path d="M3.5 2.5h3v11h-3zM9.5 2.5h3v11h-3z" />
  </svg>
)

const SoundSvg = ({ muted }: { muted: boolean }) => (
  <svg width="14" height="14" viewBox="0 0 16 16" fill="currentColor" aria-hidden="true">
    <path d={muted
      ? 'M2 6h3l4-3.5v11L5 10H2zM10.6 6.1l1 1 1.4-1.4 1 1L12.6 8l1.4 1.4-1 1-1.4-1.4-1.4 1.4-1-1L10.6 8 9.2 6.6l1-1z'
      : 'M2 6h3l4-3.5v11L5 10H2zM11 5.2a3.6 3.6 0 0 1 0 5.6v-1.4a2.2 2.2 0 0 0 0-2.8z'} />
  </svg>
)

const SplitSvg = () => (
  <svg width="13" height="13" viewBox="0 0 16 16" fill="none" aria-hidden="true">
    <circle cx="4.5" cy="4.5" r="1.7" stroke="currentColor" strokeWidth="1.3" />
    <circle cx="4.5" cy="11.5" r="1.7" stroke="currentColor" strokeWidth="1.3" />
    <path d="M6 5.6L13 11.5M6 10.4L13 4.5" stroke="currentColor" strokeWidth="1.3" strokeLinecap="round" />
  </svg>
)

const BoltSvg = () => (
  <svg width="13" height="13" viewBox="0 0 16 16" fill="none" aria-hidden="true">
    <path d="M9 2L4 9h4l-1 5 5-7H8l1-5Z" stroke="currentColor" strokeWidth="1.3" strokeLinejoin="round" />
  </svg>
)

export default function TimelineStrip({
  timeline,
  scenes,
  selectedScene,
  clipTime,
  playing,
  muted,
  showRendered,
  renderedDuration,
  sourceDuration,
  cues,
  originalAudio,
  silenceTrim,
  extraTracks,
  onTogglePlay,
  onToggleMute,
  onSeekClipTime,
  onSelectScene,
  onTrimScenes,
  onSplitAtPlayhead,
  onTrimSilences,
  onUndoSilenceTrim,
  onAppendScene,
  onReplaceScene,
  onMoveScene,
  onDeleteScene,
  onOpenHook,
}: {
  timeline: VirtualTimeline
  scenes: Scene[]
  selectedScene: number
  clipTime: number
  playing: boolean
  muted: boolean
  showRendered: boolean
  renderedDuration: number
  sourceDuration?: number
  cues: { start: number; end: number; text: string }[]
  originalAudio: boolean
  silenceTrim?: SilenceTrimState
  /** Future slot for Auto B-roll / Hook Studio lightweight tracks. */
  extraTracks?: TimelineTrackSlot[]
  onTogglePlay: () => void
  onToggleMute: () => void
  onSeekClipTime: (clipSec: number) => void
  onSelectScene: (index: number) => void
  onTrimScenes: (nextScenes: Scene[], coalesceKey?: string) => void
  onSplitAtPlayhead: () => void
  onTrimSilences?: () => void
  onUndoSilenceTrim?: () => void
  onAppendScene: () => void
  onReplaceScene: (index: number) => void
  onMoveScene: (index: number, delta: number) => void
  onDeleteScene: (index: number) => void
  onOpenHook?: () => void
}) {
  const trackRef = useRef<HTMLDivElement>(null)
  const [fineOpen, setFineOpen] = useState(false)
  const displayTotal = showRendered && renderedDuration > 0 ? renderedDuration : Math.max(timeline.totalDuration, 0.1)
  const clampedTime = Math.max(0, Math.min(clipTime, displayTotal))
  const playheadPct = Math.min(99.7, Math.max(0.1, (clampedTime / displayTotal) * 100))
  const cueMarkers = mapCuesToClipMarkers(timeline, cues)
  const activeScene = scenes[selectedScene] || scenes[0]
  const hookLeadIn = findHighlightLeadIn(scenes)

  const seekFromClientX = (clientX: number) => {
    const rect = trackRef.current?.getBoundingClientRect()
    if (!rect || rect.width <= 0) return
    const ratio = Math.max(0, Math.min(1, (clientX - rect.left) / rect.width))
    onSeekClipTime(ratio * displayTotal)
  }

  const startHandleDrag = (index: number, edge: 'start' | 'end', e: React.PointerEvent) => {
    e.stopPropagation()
    const target = scenes[index]
    const rect = trackRef.current?.getBoundingClientRect()
    if (!target || !rect || rect.width <= 0) return
    const startX = e.clientX
    const origEdge = edge === 'start' ? target.start : target.end
    const total = Math.max(timeline.totalDuration, 1)
    const coalesceKey = `trim:${target.id}:${edge}:${Date.now()}`

    const onMove = (ev: PointerEvent) => {
      const dxSec = ((ev.clientX - startX) / rect.width) * total
      const next = trimSceneEdge(scenes, index, edge, origEdge + dxSec, sourceDuration)
      if (next !== scenes) onTrimScenes(next, coalesceKey)
    }
    const onUp = () => {
      window.removeEventListener('pointermove', onMove)
      window.removeEventListener('pointerup', onUp)
    }
    window.addEventListener('pointermove', onMove)
    window.addEventListener('pointerup', onUp)
  }

  const rulerTicks = 5

  return (
    <div className="studio-wb-timeline" role="region" aria-label={t('studio.workbench.timeline')}>
      <div className="studio-wb-transport">
        <div className="studio-wb-transport-group">
          <button
            type="button"
            className="studio-wb-play-btn"
            aria-label={playing ? t('暂停') : t('播放')}
            title={`${playing ? t('暂停') : t('播放')} (Space)`}
            onClick={onTogglePlay}
          >
            {playing ? <PauseSvg /> : <PlaySvg />}
          </button>
          <span className="ac-mono studio-wb-timecode">
            {fmtDuration(clampedTime)} <span>/ {fmtDuration(displayTotal)}</span>
          </span>
          <button
            type="button"
            className="studio-wb-icon-btn"
            aria-label={muted ? t('取消静音') : t('静音')}
            aria-pressed={muted}
            onClick={onToggleMute}
          >
            <SoundSvg muted={muted} />
          </button>
        </div>

        <div className="studio-wb-transport-group">
          {!showRendered && (
            <>
              {onOpenHook && (
                <button
                  type="button"
                  className={`studio-wb-hook-chip${hookLeadIn ? ' is-set' : ''}`}
                  onClick={onOpenHook}
                >
                  {hookLeadIn
                    ? t('studio.hook.timelineChipActive', { duration: (hookLeadIn.end - hookLeadIn.start).toFixed(1) })
                    : t('studio.hook.timelineChipEmpty')}
                </button>
              )}
              <Btn
                size="sm"
                disabled={scenes.length >= 30}
                title={`${t('studio.workbench.split_scene')} (S)`}
                onClick={onSplitAtPlayhead}
              >
                <SplitSvg />
                <span>{t('studio.workbench.split_scene')}</span>
              </Btn>
              {originalAudio && onTrimSilences && (
                silenceTrim?.canUndo && onUndoSilenceTrim ? (
                  <Btn size="sm" variant="text" disabled={silenceTrim.busy} onClick={onUndoSilenceTrim}>
                    {t('还原停顿')}
                  </Btn>
                ) : (
                  <Btn size="sm" loading={silenceTrim?.busy} disabled={silenceTrim?.busy} onClick={onTrimSilences}>
                    <BoltSvg />
                    <span>{t('一键去停顿')}</span>
                  </Btn>
                )
              )}
              <Btn size="sm" variant="text" disabled={scenes.length >= 30} onClick={onAppendScene}>
                + {t('studio.workbench.add_scene')}
              </Btn>
              <Btn size="sm" variant="text" onClick={() => setFineOpen(v => !v)}>
                {fineOpen ? t('studio.workbench.hide_fine_tune') : t('studio.workbench.fine_tune')}
              </Btn>
            </>
          )}
        </div>
      </div>

      <div className="studio-wb-tracks">
        <div className="studio-wb-ruler ac-mono" aria-hidden="true">
          {Array.from({ length: rulerTicks + 1 }, (_, i) => (
            <span key={i}>{fmtDuration((displayTotal * i) / rulerTicks)}</span>
          ))}
        </div>

        <div
          ref={trackRef}
          className="studio-wb-scene-track"
          onClick={e => seekFromClientX(e.clientX)}
        >
          {timeline.segments.map(seg => {
            const pct = (seg.duration / Math.max(timeline.totalDuration, 0.1)) * 100
            const isSel = seg.sceneIndex === selectedScene
            const isHook = seg.scene.role === 'hook'
            return (
              <div
                key={seg.scene.id}
                className={`studio-wb-scene-block${isSel ? ' is-selected' : ''}${isHook ? ' is-hook' : ''}`}
                style={{ flex: `${pct} 0 0` }}
                onClick={e => {
                  onSelectScene(seg.sceneIndex)
                  seekFromClientX(e.clientX)
                  e.stopPropagation()
                }}
              >
                {!showRendered && (
                  <span
                    className="studio-wb-trim-handle studio-wb-trim-handle--left"
                    title={t('studio.workbench.trim_start_hint')}
                    onPointerDown={e => startHandleDrag(seg.sceneIndex, 'start', e)}
                  />
                )}
                <div className="studio-wb-scene-label">
                  {isHook && <span className="studio-wb-hook-badge">{t('studio.hook.tabLabel')}</span>}
                  <span>{isHook ? seg.scene.label : `${seg.sceneIndex + 1}. ${seg.scene.label}`}</span>
                </div>
                <div className="studio-wb-scene-meta ac-mono">
                  {seg.duration.toFixed(1)}s
                </div>
                {!showRendered && (
                  <span
                    className="studio-wb-trim-handle studio-wb-trim-handle--right"
                    title={t('studio.workbench.trim_end_hint')}
                    onPointerDown={e => startHandleDrag(seg.sceneIndex, 'end', e)}
                  />
                )}
              </div>
            )
          })}
        </div>

        <div
          className="studio-wb-cue-strip"
          title={t('studio.workbench.cue_strip_hint')}
          onClick={e => seekFromClientX(e.clientX)}
        >
          {cueMarkers.map(m => {
            const left = Math.min(99, (m.clipStart / Math.max(timeline.totalDuration, 0.1)) * 100)
            const width = Math.max(1.2, ((m.clipEnd - m.clipStart) / Math.max(timeline.totalDuration, 0.1)) * 100)
            const isActive = clampedTime >= m.clipStart && clampedTime <= m.clipEnd
            return (
              <button
                type="button"
                key={m.id}
                className={`studio-wb-cue-pill${isActive ? ' is-active' : ''}`}
                style={{ left: `${left}%`, width: `${width}%` }}
                title={m.label}
                aria-label={m.label}
                onClick={e => {
                  e.stopPropagation()
                  onSeekClipTime(m.clipStart + 0.05)
                }}
              />
            )
          })}
        </div>

        {extraTracks?.map(slot => (
          <div key={slot.id} className="studio-wb-cue-strip" data-track-kind={slot.kind}>
            {slot.markers.map(m => {
              const left = Math.min(99, (m.clipStart / Math.max(timeline.totalDuration, 0.1)) * 100)
              const width = Math.max(1.5, ((m.clipEnd - m.clipStart) / Math.max(timeline.totalDuration, 0.1)) * 100)
              return (
                <button
                  type="button"
                  key={m.id}
                  className="studio-wb-cue-pill"
                  style={{ left: `${left}%`, width: `${width}%` }}
                  title={m.label}
                  onClick={() => onSeekClipTime(m.clipStart)}
                />
              )
            })}
          </div>
        ))}

        <div className="studio-wb-playhead" style={{ left: `${playheadPct}%` }} aria-hidden="true" />
      </div>

      {fineOpen && activeScene && !showRendered && (
        <div className="studio-wb-scene-fine">
          <div className="studio-wb-transport-group">
            <span className="ac-mono" style={{ color: 'var(--ac-ink)', fontWeight: 500 }}>
              #{selectedScene + 1} {activeScene.label}
            </span>
            <label>
              <span>{t('起点（秒）')}</span>
              <input
                type="number"
                min={0}
                step={0.1}
                value={activeScene.start}
                onChange={e => onTrimScenes(trimSceneEdge(scenes, selectedScene, 'start', Number(e.target.value), sourceDuration))}
              />
            </label>
            <label>
              <span>{t('终点（秒）')}</span>
              <input
                type="number"
                min={0.1}
                step={0.1}
                value={activeScene.end}
                onChange={e => onTrimScenes(trimSceneEdge(scenes, selectedScene, 'end', Number(e.target.value), sourceDuration))}
              />
            </label>
          </div>
          <div className="studio-wb-transport-group">
            <Btn size="sm" onClick={() => onReplaceScene(selectedScene)}>{t('替换')}</Btn>
            <Btn size="sm" disabled={selectedScene === 0} onClick={() => onMoveScene(selectedScene, -1)}>{t('上移')}</Btn>
            <Btn size="sm" disabled={selectedScene === scenes.length - 1} onClick={() => onMoveScene(selectedScene, 1)}>{t('下移')}</Btn>
            <Btn size="sm" variant="danger" disabled={scenes.length <= 1} onClick={() => onDeleteScene(selectedScene)}>{t('移除')}</Btn>
          </div>
        </div>
      )}
    </div>
  )
}
