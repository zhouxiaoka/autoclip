import { useRef, useState, type CSSProperties } from 'react'
import { t } from '../../../i18n'
import type { Scene } from '../types'
import {
  trimSceneEdge,
  type VirtualTimeline,
} from './virtualTimeline'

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
  <svg width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true">
    <circle cx="4.5" cy="4.5" r="1.7" stroke="currentColor" strokeWidth="1.35" />
    <circle cx="4.5" cy="11.5" r="1.7" stroke="currentColor" strokeWidth="1.35" />
    <path d="M6 5.6L13 11.5M6 10.4L13 4.5" stroke="currentColor" strokeWidth="1.35" strokeLinecap="round" />
  </svg>
)

const TrashSvg = () => (
  <svg width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true">
    <path d="M3 4.5h10M6 4.5V3.3c0-.44.36-.8.8-.8h2.4c.44 0 .8.36.8.8v1.2M4.3 4.5l.6 8.2c.04.45.42.8.88.8h4.44c.46 0 .84-.35.88-.8l.6-8.2M6.7 7.2v3.8M9.3 7.2v3.8" stroke="currentColor" strokeWidth="1.3" strokeLinecap="round" strokeLinejoin="round" />
  </svg>
)

function fmtTenths(sec: number): string {
  const clamped = Math.max(0, Number.isFinite(sec) ? sec : 0)
  const mins = Math.floor(clamped / 60)
  const rem = clamped - mins * 60
  const whole = Math.floor(rem)
  const tenths = Math.floor((rem - whole) * 10)
  return `${mins}:${String(whole).padStart(2, '0')}.${tenths}`
}

type PlaybackControls = {
  time: number
  duration: number
  playing: boolean
  muted: boolean
  onTogglePlay: () => void
  onToggleMute: () => void
  onSeek: (time: number) => void
}

function TimelineTransport({ time, duration, playing, muted, onTogglePlay, onToggleMute, onSeek }: PlaybackControls) {
  const nudgeTime = (delta: number) => onSeek(Math.max(0, Math.min(duration, time + delta)))
  return (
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
          {fmtTenths(time)} <span>/ {fmtTenths(duration)}</span>
        </span>
        <button
          type="button"
          className="studio-wb-nudge-btn ac-mono"
          title="← (-0.1s)"
          onClick={() => nudgeTime(-0.1)}
        >
          ‹ 0.1s
        </button>
        <button
          type="button"
          className="studio-wb-nudge-btn ac-mono"
          title="→ (+0.1s)"
          onClick={() => nudgeTime(0.1)}
        >
          0.1s ›
        </button>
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
  )
}

export function ExportTimelineStrip(props: PlaybackControls) {
  const duration = Math.max(0, props.duration)
  const value = Math.max(0, Math.min(props.time, duration))
  const percent = duration > 0 ? value / duration * 100 : 0

  return (
    <div className="studio-wb-trim-dock" role="region" aria-label={t('studio.workbench.timeline')}>
      <div className="studio-wb-transport">
        <TimelineTransport {...props} time={value} duration={duration} />
      </div>
      <input
        type="range"
        className="studio-wb-export-track"
        aria-label={t('播放进度')}
        aria-valuetext={fmtTenths(value)}
        min={0}
        max={duration}
        step="any"
        value={value}
        disabled={!duration}
        style={{ '--studio-export-progress': `${percent}%` } as CSSProperties}
        onChange={event => props.onSeek(event.currentTarget.valueAsNumber)}
      />
    </div>
  )
}

export default function TimelineStrip({
  timeline,
  scenes,
  selectedScene,
  clipTime,
  playing,
  muted,
  sourceDuration,
  onTogglePlay,
  onPauseForDrag,
  onToggleMute,
  onSeekClipTime,
  onSeekSourceTime,
  onSelectScene,
  onTrimScenes,
  onSplitAtPlayhead,
  onDeleteScene,
}: {
  timeline: VirtualTimeline
  scenes: Scene[]
  selectedScene: number
  clipTime: number
  playing: boolean
  muted: boolean
  sourceDuration?: number
  onTogglePlay: () => void
  onPauseForDrag?: () => void
  onToggleMute: () => void
  onSeekClipTime: (clipSec: number) => void
  onSeekSourceTime: (sourceSec: number) => void
  onSelectScene: (index: number) => void
  onTrimScenes: (nextScenes: Scene[], coalesceKey?: string) => void
  onSplitAtPlayhead: () => void
  onDeleteScene: (index: number) => void
}) {
  const activeTrackRef = useRef<HTMLDivElement>(null)
  const rafRef = useRef<number | null>(null)
  const [trimDrag, setTrimDrag] = useState<{
    index: number
    edge: 'start' | 'end'
    insetLeftPct: number
    insetRightPct: number
    tipText: string
    previewDuration: number
  } | null>(null)

  const displayTotal = Math.max(trimDrag ? trimDrag.previewDuration : timeline.totalDuration, 0.1)
  const clampedTime = Math.max(0, Math.min(clipTime, displayTotal))
  const playheadPct = Math.min(99.8, Math.max(0.2, (clampedTime / displayTotal) * 100))

  const firstScene = scenes[0]
  const lastScene = scenes[scenes.length - 1]
  const canExtendLeft = Boolean(firstScene && firstScene.start > 0.05)
  const canExtendRight = Boolean(lastScene && sourceDuration && lastScene.end < sourceDuration - 0.05)

  const scheduleSeekFromClientX = (clientX: number) => {
    const rect = activeTrackRef.current?.getBoundingClientRect()
    if (!rect || rect.width <= 0) return
    const ratio = Math.max(0, Math.min(1, (clientX - rect.left) / rect.width))
    const target = ratio * Math.max(timeline.totalDuration, 0.1)
    if (rafRef.current !== null) cancelAnimationFrame(rafRef.current)
    rafRef.current = requestAnimationFrame(() => {
      rafRef.current = null
      onSeekClipTime(target)
    })
  }

  const startScrub = (e: React.PointerEvent) => {
    e.preventDefault()
    e.stopPropagation()
    onPauseForDrag?.()
    const targetEl = e.currentTarget as HTMLElement
    try { targetEl.setPointerCapture(e.pointerId) } catch { /* ignore */ }
    scheduleSeekFromClientX(e.clientX)

    const onMove = (ev: PointerEvent) => scheduleSeekFromClientX(ev.clientX)
    const onUp = (ev: PointerEvent) => {
      try { targetEl.releasePointerCapture(ev.pointerId) } catch { /* ignore */ }
      window.removeEventListener('pointermove', onMove)
      window.removeEventListener('pointerup', onUp)
      window.removeEventListener('pointercancel', onUp)
    }
    window.addEventListener('pointermove', onMove)
    window.addEventListener('pointerup', onUp)
    window.addEventListener('pointercancel', onUp)
  }

  const startHandleDrag = (index: number, edge: 'start' | 'end', e: React.PointerEvent) => {
    e.preventDefault()
    e.stopPropagation()
    onPauseForDrag?.()
    const target = scenes[index]
    const rect = activeTrackRef.current?.getBoundingClientRect()
    if (!target || !rect || rect.width <= 0) return
    const handleEl = e.currentTarget as HTMLElement
    try { handleEl.setPointerCapture(e.pointerId) } catch { /* ignore */ }

    const startX = e.clientX
    const origScenes = scenes
    const origEdge = edge === 'start' ? target.start : target.end
    const origSegDur = Math.max(target.end - target.start, 0.1)
    const origTotal = Math.max(timeline.totalDuration, 0.5)
    const coalesceKey = `trim:${target.id}:${edge}:${Date.now()}`
    let latestScenes: Scene[] | null = null
    let latestEdge = origEdge

    const onMove = (ev: PointerEvent) => {
      const dxSec = ((ev.clientX - startX) / rect.width) * origTotal
      const desired = origEdge + dxSec
      const next = trimSceneEdge(origScenes, index, edge, desired, sourceDuration)
      const updated = next[index]
      const actualEdge = edge === 'start' ? updated.start : updated.end
      const delta = edge === 'start' ? origEdge - actualEdge : actualEdge - origEdge
      const sign = delta >= 0 ? '+' : ''
      const insetLeftPct = edge === 'start' && actualEdge > origEdge
        ? Math.min(88, ((actualEdge - origEdge) / origSegDur) * 100)
        : 0
      const insetRightPct = edge === 'end' && actualEdge < origEdge
        ? Math.min(88, ((origEdge - actualEdge) / origSegDur) * 100)
        : 0
      const previewDuration = next.reduce((sum, sc) => sum + Math.max(0.1, sc.end - sc.start), 0)

      latestScenes = next !== origScenes ? next : null
      latestEdge = actualEdge

      setTrimDrag({
        index,
        edge,
        insetLeftPct,
        insetRightPct,
        tipText: `${sign}${delta.toFixed(1)}s`,
        previewDuration,
      })

      if (rafRef.current !== null) cancelAnimationFrame(rafRef.current)
      rafRef.current = requestAnimationFrame(() => {
        rafRef.current = null
        onSeekSourceTime(actualEdge)
      })
    }

    const onUp = (ev: PointerEvent) => {
      if (rafRef.current !== null) {
        cancelAnimationFrame(rafRef.current)
        rafRef.current = null
      }
      setTrimDrag(null)
      if (latestScenes) {
        onTrimScenes(latestScenes, coalesceKey)
        const updated = latestScenes[index]
        const clampedEdge = Math.max(updated.start, Math.min(latestEdge, updated.end))
        onSeekSourceTime(clampedEdge)
      }
      try { handleEl.releasePointerCapture(ev.pointerId) } catch { /* ignore */ }
      window.removeEventListener('pointermove', onMove)
      window.removeEventListener('pointerup', onUp)
      window.removeEventListener('pointercancel', onUp)
    }
    window.addEventListener('pointermove', onMove)
    window.addEventListener('pointerup', onUp)
    window.addEventListener('pointercancel', onUp)
  }

  const nudgeEdge = (side: 'start' | 'end', deltaSec: number) => {
    if (!scenes.length) return
    const idx = side === 'start' ? 0 : scenes.length - 1
    const target = scenes[idx]
    const desired = (side === 'start' ? target.start : target.end) + deltaSec
    const next = trimSceneEdge(scenes, idx, side, desired, sourceDuration)
    if (next !== scenes) {
      onTrimScenes(next, `nudge:${side}:${Date.now()}`)
      onSeekSourceTime(side === 'start' ? next[idx].start : next[idx].end)
    }
  }

  return (
    <div className="studio-wb-trim-dock" role="region" aria-label={t('studio.workbench.timeline')}>
      <div className="studio-wb-transport">
        <TimelineTransport
          time={clampedTime}
          duration={displayTotal}
          playing={playing}
          muted={muted}
          onTogglePlay={onTogglePlay}
          onToggleMute={onToggleMute}
          onSeek={onSeekClipTime}
        />

        <div className="studio-wb-transport-group">
          {scenes.length > 1 && (
            <button
              type="button"
              className="studio-wb-icon-btn studio-wb-icon-btn--danger"
              aria-label={t('删除选中段')}
              title={t('删除选中段')}
              onClick={() => onDeleteScene(selectedScene)}
            >
              <TrashSvg />
            </button>
          )}
          <button
            type="button"
            className="studio-wb-icon-btn"
            disabled={scenes.length >= 30}
            aria-label={t('studio.workbench.split_scene')}
            title={`${t('studio.workbench.split_scene')} (S)`}
            onClick={onSplitAtPlayhead}
          >
            <SplitSvg />
          </button>
        </div>
      </div>

      <div className="studio-wb-trim-bar">
        {canExtendLeft && (
          <button
            type="button"
            className="studio-wb-source-buf studio-wb-source-buf--left"
            title={t('点击往前多放 2 秒原片，或拖动金色手柄自由延展')}
            onClick={() => nudgeEdge('start', -2)}
          >
            ← +2s
          </button>
        )}

        <div
          ref={activeTrackRef}
          className="studio-wb-scene-track"
          onPointerDown={startScrub}
        >
          {timeline.segments.map((seg, idx) => {
            const pct = (seg.duration / Math.max(timeline.totalDuration, 0.1)) * 100
            const isSel = seg.sceneIndex === selectedScene
            const isOuterLeft = idx === 0
            const isOuterRight = idx === timeline.segments.length - 1
            const activeTrim = trimDrag && trimDrag.index === seg.sceneIndex ? trimDrag : null
            return (
              <div
                key={seg.scene.id}
                className={`studio-wb-scene-block${isSel ? ' is-selected' : ''}${activeTrim ? ' is-trimming' : ''}`}
                style={{ flex: `${pct} 0 0` }}
                onClick={e => {
                  onSelectScene(seg.sceneIndex)
                  e.stopPropagation()
                }}
              >
                {activeTrim && activeTrim.insetLeftPct > 0 && (
                  <div className="studio-wb-trim-mask studio-wb-trim-mask--left" style={{ width: `${activeTrim.insetLeftPct}%` }} />
                )}
                {activeTrim && activeTrim.insetRightPct > 0 && (
                  <div className="studio-wb-trim-mask studio-wb-trim-mask--right" style={{ width: `${activeTrim.insetRightPct}%` }} />
                )}
                <span
                  className={`studio-wb-trim-handle studio-wb-trim-handle--left${isOuterLeft ? ' is-outer' : ''}`}
                  style={activeTrim?.edge === 'start' && activeTrim.insetLeftPct > 0 ? { left: `${activeTrim.insetLeftPct}%` } : undefined}
                  title={t('studio.workbench.trim_start_hint')}
                  onPointerDown={e => startHandleDrag(seg.sceneIndex, 'start', e)}
                />
                <div className="studio-wb-scene-label ac-mono">
                  {fmtTenths(seg.clipStart)} – {fmtTenths(seg.clipEnd)}
                </div>
                <span
                  className={`studio-wb-trim-handle studio-wb-trim-handle--right${isOuterRight ? ' is-outer' : ''}`}
                  style={activeTrim?.edge === 'end' && activeTrim.insetRightPct > 0 ? { right: `${activeTrim.insetRightPct}%` } : undefined}
                  title={t('studio.workbench.trim_end_hint')}
                  onPointerDown={e => startHandleDrag(seg.sceneIndex, 'end', e)}
                />
              </div>
            )
          })}

          {trimDrag && (
            <div
              className={`studio-wb-trim-tip studio-wb-trim-tip--${trimDrag.edge} ac-mono`}
              style={
                trimDrag.edge === 'start' && trimDrag.insetLeftPct > 0
                  ? { left: `${trimDrag.insetLeftPct}%` }
                  : trimDrag.edge === 'end' && trimDrag.insetRightPct > 0
                    ? { right: `${trimDrag.insetRightPct}%` }
                    : undefined
              }
            >
              {trimDrag.tipText}
            </div>
          )}

          {!trimDrag && (
            <div
              className="studio-wb-playhead"
              style={{ left: `${playheadPct}%` }}
              role="slider"
              aria-label={t('播放进度')}
              aria-valuemin={0}
              aria-valuemax={Number(displayTotal.toFixed(1))}
              aria-valuenow={Number(clampedTime.toFixed(1))}
              tabIndex={0}
              onPointerDown={startScrub}
            />
          )}
        </div>

        {canExtendRight && (
          <button
            type="button"
            className="studio-wb-source-buf studio-wb-source-buf--right"
            title={t('点击往后多放 2 秒原片，或拖动金色手柄自由延展')}
            onClick={() => nudgeEdge('end', 2)}
          >
            +2s →
          </button>
        )}
      </div>
    </div>
  )
}
