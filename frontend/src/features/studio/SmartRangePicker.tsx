import React, { useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { t } from '../../i18n'
import {
  buildRangePresets,
  computeBubbleDimensions,
  computeFilmstripTimestamps,
  computeSavingsMeta,
  formatRangeClock,
  parseRangeInput,
  toggleChapterSelection,
  type TimeRange,
  type VideoChapter,
} from './smartRange'

interface SmartRangePickerProps {
  /** Total duration of the source video in seconds (null if not yet known). */
  durationSec: number | null
  /** Optional chapter metadata from yt-dlp inspect-url. */
  chapters?: VideoChapter[]
  /** Optional poster thumbnail URL for remote video hover bubble. */
  thumbnailUrl?: string | null
  /** Optional local File object for live keyframe canvas preview while scrubbing. */
  localFile?: File | null
  /** Active custom range (`null` = full video). */
  value: TimeRange | null
  /** Whether the active range was auto-seeded from a URL `?t=` timestamp. */
  fromUrlTimestamp?: boolean
  /** Whether the inline drawer is currently expanded. */
  open: boolean
  disabled?: boolean
  onOpenChange: (open: boolean) => void
  onChange: (next: TimeRange | null) => void
}

const MIN_SPAN_SEC = 15
const FILMSTRIP_FRAME_COUNT = 12

export const SmartRangePicker: React.FC<SmartRangePickerProps> = ({
  durationSec,
  chapters = [],
  thumbnailUrl,
  localFile,
  value,
  fromUrlTimestamp = false,
  open,
  disabled = false,
  onOpenChange,
  onChange,
}) => {
  useTranslation()
  const totalSec = typeof durationSec === 'number' && Number.isFinite(durationSec) && durationSec > 0
    ? Math.round(durationSec)
    : (value ? Math.max(Math.round(value.end), 1800) : 0)

  const effectiveStart = value ? Math.max(0, Math.round(value.start)) : 0
  const effectiveEnd = value ? Math.min(totalSec || Math.round(value.end), Math.round(value.end)) : totalSec

  const [startText, setStartText] = useState(() => formatRangeClock(effectiveStart))
  const [endText, setEndText] = useState(() => formatRangeClock(effectiveEnd))
  const [chapterSpan, setChapterSpan] = useState<{ firstIdx: number; lastIdx: number } | null>(null)
  const [scrubHandle, setScrubHandle] = useState<'start' | 'end' | null>(null)
  const [hoverSec, setHoverSec] = useState<number | null>(null)
  const [bubbleThumb, setBubbleThumb] = useState<string | null>(null)
  const [filmstripFrames, setFilmstripFrames] = useState<Array<string | null>>([])
  const [videoDims, setVideoDims] = useState<{ width: number; height: number } | null>(null)
  const [drawerSettled, setDrawerSettled] = useState(false)

  const filmstripRef = useRef<HTMLDivElement | null>(null)
  const videoRef = useRef<HTMLVideoElement | null>(null)
  const objectUrlRef = useRef<string | null>(null)

  useEffect(() => {
    setStartText(formatRangeClock(effectiveStart))
    setEndText(formatRangeClock(effectiveEnd))
  }, [effectiveStart, effectiveEnd])

  // Allow overflow: visible once the expand transition settles so the floating preview bubble is never clipped
  useEffect(() => {
    if (!open) {
      setDrawerSettled(false)
      return
    }
    const timer = window.setTimeout(() => setDrawerSettled(true), 400)
    return () => window.clearTimeout(timer)
  }, [open])

  // Reset aspect-ratio dims when source changes
  useEffect(() => {
    setVideoDims(null)
  }, [localFile, thumbnailUrl])

  // Prepare hidden local <video> for instant keyframe canvas preview while scrubbing
  useEffect(() => {
    if (!localFile || !open || chapters.length > 0) {
      if (objectUrlRef.current) {
        URL.revokeObjectURL(objectUrlRef.current)
        objectUrlRef.current = null
      }
      videoRef.current = null
      setBubbleThumb(null)
      return
    }
    const objUrl = URL.createObjectURL(localFile)
    objectUrlRef.current = objUrl
    const video = document.createElement('video')
    video.src = objUrl
    video.muted = true
    video.preload = 'metadata'
    video.playsInline = true
    const onMeta = () => {
      if (video.videoWidth > 0 && video.videoHeight > 0) {
        setVideoDims({ width: video.videoWidth, height: video.videoHeight })
      }
    }
    video.addEventListener('loadedmetadata', onMeta)
    videoRef.current = video
    return () => {
      video.removeEventListener('loadedmetadata', onMeta)
      video.src = ''
      try { video.load() } catch { /* ignore */ }
      URL.revokeObjectURL(objUrl)
      objectUrlRef.current = null
      videoRef.current = null
    }
  }, [localFile, open, chapters.length])

  // Asynchronously extract 12 real keyframes for the Apple Preview / QuickTime style filmstrip
  useEffect(() => {
    if (!localFile || !open || chapters.length > 0) {
      setFilmstripFrames([])
      return
    }
    let cancelled = false
    const objUrl = URL.createObjectURL(localFile)
    const video = document.createElement('video')
    video.src = objUrl
    video.muted = true
    video.preload = 'auto'
    video.playsInline = true
    setFilmstripFrames(Array<string | null>(FILMSTRIP_FRAME_COUNT).fill(null))

    const seekTo = (sec: number) => new Promise<boolean>((resolve) => {
      if (cancelled) { resolve(false); return }
      const onSeeked = () => {
        cleanup()
        resolve(!cancelled)
      }
      const onErr = () => {
        cleanup()
        resolve(false)
      }
      const timer = window.setTimeout(() => {
        cleanup()
        resolve(false)
      }, 2500)
      const cleanup = () => {
        window.clearTimeout(timer)
        video.removeEventListener('seeked', onSeeked)
        video.removeEventListener('error', onErr)
      }
      video.addEventListener('seeked', onSeeked, { once: true })
      video.addEventListener('error', onErr, { once: true })
      try {
        video.currentTime = sec
      } catch {
        cleanup()
        resolve(false)
      }
    })

    const extractAll = async () => {
      if (cancelled) return
      const dur = video.duration
      if (!Number.isFinite(dur) || dur <= 0) return
      const vw = video.videoWidth || 16
      const vh = video.videoHeight || 9
      if (video.videoWidth > 0 && video.videoHeight > 0) {
        setVideoDims({ width: video.videoWidth, height: video.videoHeight })
      }
      const timestamps = computeFilmstripTimestamps(dur, FILMSTRIP_FRAME_COUNT)
      const thumbScale = Math.min(180 / vw, 88 / vh)
      const thumbW = Math.max(1, Math.round(vw * thumbScale))
      const thumbH = Math.max(1, Math.round(vh * thumbScale))
      const canvas = document.createElement('canvas')
      canvas.width = thumbW
      canvas.height = thumbH
      const ctx = canvas.getContext('2d')
      if (!ctx) {
        if (!cancelled) setFilmstripFrames([])
        return
      }

      let capturedCount = 0
      for (let i = 0; i < timestamps.length; i += 1) {
        if (cancelled) break
        const ok = await seekTo(timestamps[i]!)
        if (!ok || cancelled) continue
        try {
          ctx.drawImage(video, 0, 0, canvas.width, canvas.height)
          const dataUrl = canvas.toDataURL('image/jpeg', 0.62)
          capturedCount += 1
          setFilmstripFrames(prev => {
            if (prev.length !== timestamps.length) return prev
            const next = prev.slice()
            next[i] = dataUrl
            return next
          })
        } catch {
          // Ignore codec/frame capture errors on individual frames
        }
      }
      // Release decoder memory once filmstrip extraction completes; clear shimmer if all seeks failed
      if (!cancelled) {
        if (capturedCount === 0) setFilmstripFrames([])
        video.src = ''
        try { video.load() } catch { /* ignore */ }
      }
    }

    const onLoadedMetadata = () => { void extractAll() }
    video.addEventListener('loadedmetadata', onLoadedMetadata, { once: true })

    return () => {
      cancelled = true
      video.removeEventListener('loadedmetadata', onLoadedMetadata)
      video.src = ''
      try { video.load() } catch { /* ignore */ }
      URL.revokeObjectURL(objUrl)
    }
  }, [localFile, open, chapters.length])

  // Capture local video keyframe on scrub time change using real aspect ratio (never stretched)
  useEffect(() => {
    const targetSec = scrubHandle === 'start' ? effectiveStart : scrubHandle === 'end' ? effectiveEnd : hoverSec
    const video = videoRef.current
    if (targetSec === null || !video || !Number.isFinite(video.duration) || video.duration <= 0) return
    let cancelled = false
    const onSeeked = () => {
      if (cancelled) return
      try {
        const vw = video.videoWidth || videoDims?.width || 0
        const vh = video.videoHeight || videoDims?.height || 0
        if (vw > 0 && vh > 0 && (!videoDims || videoDims.width !== vw || videoDims.height !== vh)) {
          setVideoDims({ width: vw, height: vh })
        }
        const dims = computeBubbleDimensions(vw, vh)
        const canvas = document.createElement('canvas')
        canvas.width = dims.width * 2
        canvas.height = dims.height * 2
        const ctx = canvas.getContext('2d')
        if (ctx) {
          ctx.drawImage(video, 0, 0, canvas.width, canvas.height)
          setBubbleThumb(canvas.toDataURL('image/jpeg', 0.76))
        }
      } catch {
        // Ignore cross-origin / codec errors
      }
    }
    video.addEventListener('seeked', onSeeked, { once: true })
    try {
      video.currentTime = Math.max(0, Math.min(video.duration - 0.1, targetSec))
    } catch {
      // Ignore seek before metadata ready
    }
    return () => {
      cancelled = true
      video.removeEventListener('seeked', onSeeked)
    }
  }, [scrubHandle, effectiveStart, effectiveEnd, hoverSec, videoDims])

  const savings = useMemo(
    () => (totalSec > 0 ? computeSavingsMeta(effectiveStart, effectiveEnd, totalSec) : null),
    [effectiveStart, effectiveEnd, totalSec],
  )
  const presets = useMemo(() => (totalSec > 0 ? buildRangePresets(totalSec) : []), [totalSec])

  const commitStartText = () => {
    if (totalSec <= 0) return
    const parsed = parseRangeInput(startText, totalSec)
    if (parsed === null) {
      setStartText(formatRangeClock(effectiveStart))
      return
    }
    const clampedStart = Math.min(parsed, Math.max(0, effectiveEnd - MIN_SPAN_SEC))
    setChapterSpan(null)
    if (clampedStart <= 0 && effectiveEnd >= totalSec) onChange(null)
    else onChange({ start: clampedStart, end: effectiveEnd })
  }

  const commitEndText = () => {
    if (totalSec <= 0) return
    const parsed = parseRangeInput(endText, totalSec)
    if (parsed === null) {
      setEndText(formatRangeClock(effectiveEnd))
      return
    }
    const clampedEnd = Math.max(parsed, Math.min(totalSec, effectiveStart + MIN_SPAN_SEC))
    setChapterSpan(null)
    if (effectiveStart <= 0 && clampedEnd >= totalSec) onChange(null)
    else onChange({ start: effectiveStart, end: clampedEnd })
  }

  const secFromClientX = (clientX: number): number => {
    const el = filmstripRef.current
    if (!el || totalSec <= 0) return 0
    const rect = el.getBoundingClientRect()
    const ratio = Math.max(0, Math.min(1, (clientX - rect.left) / Math.max(1, rect.width)))
    return Math.round(ratio * totalSec)
  }

  useEffect(() => {
    if (!scrubHandle) return
    const onMove = (event: PointerEvent) => {
      const sec = secFromClientX(event.clientX)
      if (scrubHandle === 'start') {
        const nextStart = Math.min(sec, Math.max(0, effectiveEnd - MIN_SPAN_SEC))
        onChange(nextStart <= 0 && effectiveEnd >= totalSec ? null : { start: nextStart, end: effectiveEnd })
      } else {
        const nextEnd = Math.max(sec, Math.min(totalSec, effectiveStart + MIN_SPAN_SEC))
        onChange(effectiveStart <= 0 && nextEnd >= totalSec ? null : { start: effectiveStart, end: nextEnd })
      }
    }
    const onUp = () => setScrubHandle(null)
    window.addEventListener('pointermove', onMove)
    window.addEventListener('pointerup', onUp)
    return () => {
      window.removeEventListener('pointermove', onMove)
      window.removeEventListener('pointerup', onUp)
    }
  }, [scrubHandle, effectiveStart, effectiveEnd, totalSec, onChange])

  // State 1: URL timestamp magic bar (shown collapsed when URL has ?t=)
  const showMagicBar = fromUrlTimestamp && !!value && !open

  const activePresetId = (() => {
    if (!value) return 'full'
    const match = presets.find(
      p => p.range && Math.abs(p.range.start - effectiveStart) <= 2 && Math.abs(p.range.end - effectiveEnd) <= 2,
    )
    return match?.id ?? null
  })()

  const startPct = totalSec > 0 ? (effectiveStart / totalSec) * 100 : 0
  const endPct = totalSec > 0 ? (effectiveEnd / totalSec) * 100 : 100
  const bubbleSec = scrubHandle === 'start' ? effectiveStart : scrubHandle === 'end' ? effectiveEnd : hoverSec
  const bubblePct = bubbleSec !== null && totalSec > 0 ? Math.max(8, Math.min(92, (bubbleSec / totalSec) * 100)) : null
  const bubbleDims = useMemo(
    () => computeBubbleDimensions(videoDims?.width ?? 0, videoDims?.height ?? 0),
    [videoDims],
  )
  const nearestFilmstripFrame = useMemo(() => {
    if (bubbleSec === null || totalSec <= 0 || filmstripFrames.length === 0) return null
    const idx = Math.max(0, Math.min(filmstripFrames.length - 1, Math.floor((bubbleSec / totalSec) * filmstripFrames.length)))
    return filmstripFrames[idx] ?? null
  }, [bubbleSec, totalSec, filmstripFrames])
  const resolvedBubbleSrc = bubbleThumb || nearestFilmstripFrame || thumbnailUrl || null
  const hasLocalFilmstrip = filmstripFrames.length > 0

  return (
    <>
      {showMagicBar && (
        <div className="ac-range-magic" role="status" data-testid="smart-range-magic-bar">
          <span className="ac-range-magic-text">
            <span className="ac-range-magic-dot" aria-hidden="true" />
            <span>{t('已按链接时间戳定位：')}</span>
            <span className="ac-range-magic-time ac-mono">
              {formatRangeClock(effectiveStart)} – {formatRangeClock(effectiveEnd)}
            </span>
            {savings && savings.savedPct > 0 && (
              <span className="ac-range-magic-savings">
                · {t('约省 {{pct}}% 耗时与费用', { pct: savings.savedPct })}
              </span>
            )}
          </span>
          <span className="ac-range-magic-actions">
            <button
              type="button"
              className="ac-range-link ac-range-link--primary"
              disabled={disabled}
              data-testid="smart-range-adjust-btn"
              onClick={() => onOpenChange(true)}
            >
              {t('调整区间')}
            </button>
            <button
              type="button"
              className="ac-range-link"
              disabled={disabled}
              data-testid="smart-range-full-btn"
              onClick={() => onChange(null)}
            >
              {t('改为剪全片')}
            </button>
          </span>
        </div>
      )}

      <div
        className={`ac-range-drawer${open ? ' is-open' : ''}${open && drawerSettled ? ' is-settled' : ''}`}
        aria-hidden={!open}
        onTransitionEnd={e => {
          if (open && e.target === e.currentTarget && e.propertyName === 'grid-template-rows') {
            setDrawerSettled(true)
          }
        }}
      >
        <div className="ac-range-drawer-clip">
          {open && totalSec > 0 && (
            <div className="ac-range-panel" data-testid="smart-range-panel">
              <div className="ac-range-head">
                <div className="ac-range-head-left">
                  <span className="ac-range-title">
                    {chapters.length > 0 ? t('选择处理章节') : t('选择处理区间')}
                  </span>
                  <span className="ac-range-sub">
                    {chapters.length > 0
                      ? t('已识别 {{count}} 个章节 · 点选连续片段', { count: chapters.length })
                      : t('拖动滑块可实时预览画面')}
                  </span>
                </div>
                <div className="ac-range-head-right">
                  <input
                    type="text"
                    className="ac-range-time-input ac-mono"
                    aria-label={t('开始时间')}
                    value={startText}
                    disabled={disabled}
                    onChange={e => setStartText(e.target.value)}
                    onBlur={commitStartText}
                    onKeyDown={e => { if (e.key === 'Enter') commitStartText() }}
                  />
                  <span className="ac-range-time-sep">—</span>
                  <input
                    type="text"
                    className="ac-range-time-input ac-mono"
                    aria-label={t('结束时间')}
                    value={endText}
                    disabled={disabled}
                    onChange={e => setEndText(e.target.value)}
                    onBlur={commitEndText}
                    onKeyDown={e => { if (e.key === 'Enter') commitEndText() }}
                  />
                  <button
                    type="button"
                    className="ac-range-collapse"
                    onClick={() => onOpenChange(false)}
                  >
                    {t('收起')} ▴
                  </button>
                </div>
              </div>

              {chapters.length > 0 ? (
                <>
                  <div className="ac-range-chapter-bar" role="presentation">
                    {chapters.map((ch, idx) => {
                      const weight = Math.max(1, ch.end_sec - ch.start_sec)
                      const selected = value !== null && ch.start_sec >= effectiveStart - 1 && ch.end_sec <= effectiveEnd + 1
                      return (
                        <button
                          key={`${ch.start_sec}-${idx}`}
                          type="button"
                          className={`ac-range-chapter-seg${selected ? ' is-selected' : ''}`}
                          style={{ flexGrow: weight }}
                          title={`${formatRangeClock(ch.start_sec)} ${ch.title}`}
                          aria-label={ch.title}
                          onClick={() => {
                            const next = toggleChapterSelection(chapters, chapterSpan, idx)
                            setChapterSpan(next ? { firstIdx: next.firstIdx, lastIdx: next.lastIdx } : null)
                            onChange(next ? next.range : null)
                          }}
                        />
                      )
                    })}
                  </div>
                  <div className="ac-range-chapter-pills" data-testid="smart-range-chapters">
                    {chapters.map((ch, idx) => {
                      const selected = value !== null && ch.start_sec >= effectiveStart - 1 && ch.end_sec <= effectiveEnd + 1
                      return (
                        <button
                          key={`${ch.start_sec}-${idx}`}
                          type="button"
                          className={`ac-range-pill${selected ? ' is-selected' : ''}`}
                          aria-pressed={selected}
                          disabled={disabled}
                          onClick={() => {
                            const next = toggleChapterSelection(chapters, chapterSpan, idx)
                            setChapterSpan(next ? { firstIdx: next.firstIdx, lastIdx: next.lastIdx } : null)
                            onChange(next ? next.range : null)
                          }}
                        >
                          {selected && <span className="ac-range-pill-dot" aria-hidden="true" />}
                          <span className="ac-range-pill-clock ac-mono">{formatRangeClock(ch.start_sec)}</span>
                          <span>{ch.title}</span>
                        </button>
                      )
                    })}
                  </div>
                </>
              ) : (
                <>
                  <div className="ac-range-filmstrip-wrap">
                    {bubblePct !== null && bubbleSec !== null && (
                      <div
                        className="ac-range-bubble"
                        data-orientation={bubbleDims.orientation}
                        style={{ left: `${bubblePct}%`, width: `${bubbleDims.width}px` }}
                        aria-hidden="true"
                      >
                        {resolvedBubbleSrc ? (
                          <img
                            className="ac-range-bubble-frame"
                            src={resolvedBubbleSrc}
                            style={{ width: `${bubbleDims.width}px`, height: `${bubbleDims.height}px` }}
                            alt=""
                            onLoad={e => {
                              if (!localFile && e.currentTarget.naturalWidth > 0 && e.currentTarget.naturalHeight > 0) {
                                setVideoDims({ width: e.currentTarget.naturalWidth, height: e.currentTarget.naturalHeight })
                              }
                            }}
                          />
                        ) : (
                          <div
                            className="ac-range-bubble-frame"
                            style={{ width: `${bubbleDims.width}px`, height: `${bubbleDims.height}px` }}
                          />
                        )}
                        <span className="ac-range-bubble-time ac-mono">{formatRangeClock(bubbleSec)}</span>
                      </div>
                    )}
                    <div
                      ref={filmstripRef}
                      className={`ac-range-filmstrip${hasLocalFilmstrip ? ' has-thumbs' : ''}`}
                      data-testid="smart-range-filmstrip"
                      onPointerMove={e => { if (!scrubHandle) setHoverSec(secFromClientX(e.clientX)) }}
                      onPointerLeave={() => { if (!scrubHandle) setHoverSec(null) }}
                      onClick={e => {
                        if (disabled) return
                        const clicked = secFromClientX(e.clientX)
                        const distStart = Math.abs(clicked - effectiveStart)
                        const distEnd = Math.abs(clicked - effectiveEnd)
                        if (distStart <= distEnd) {
                          const nextStart = Math.min(clicked, Math.max(0, effectiveEnd - MIN_SPAN_SEC))
                          onChange(nextStart <= 0 && effectiveEnd >= totalSec ? null : { start: nextStart, end: effectiveEnd })
                        } else {
                          const nextEnd = Math.max(clicked, Math.min(totalSec, effectiveStart + MIN_SPAN_SEC))
                          onChange(effectiveStart <= 0 && nextEnd >= totalSec ? null : { start: effectiveStart, end: nextEnd })
                        }
                      }}
                    >
                      {hasLocalFilmstrip && (
                        <div className="ac-range-filmstrip-frames" data-testid="smart-range-filmstrip-frames" aria-hidden="true">
                          {filmstripFrames.map((src, idx) => (
                            <div key={idx} className={`ac-range-filmstrip-cell${src ? '' : ' is-loading'}`}>
                              {src && <img src={src} alt="" className="ac-range-filmstrip-img" />}
                            </div>
                          ))}
                        </div>
                      )}
                      {hasLocalFilmstrip && startPct > 0 && (
                        <div
                          className="ac-range-filmstrip-mask ac-range-filmstrip-mask--left"
                          style={{ width: `${startPct}%` }}
                          aria-hidden="true"
                        />
                      )}
                      {hasLocalFilmstrip && endPct < 100 && (
                        <div
                          className="ac-range-filmstrip-mask ac-range-filmstrip-mask--right"
                          style={{ left: `${endPct}%` }}
                          aria-hidden="true"
                        />
                      )}
                      <div
                        className="ac-range-filmstrip-active"
                        style={{ left: `${startPct}%`, width: `${Math.max(2, endPct - startPct)}%` }}
                      />
                      <button
                        type="button"
                        className="ac-range-handle"
                        style={{ left: `${startPct}%` }}
                        aria-label={t('开始时间')}
                        disabled={disabled}
                        onPointerDown={e => { e.stopPropagation(); setScrubHandle('start') }}
                      />
                      <button
                        type="button"
                        className="ac-range-handle"
                        style={{ left: `${endPct}%` }}
                        aria-label={t('结束时间')}
                        disabled={disabled}
                        onPointerDown={e => { e.stopPropagation(); setScrubHandle('end') }}
                      />
                    </div>
                  </div>
                  <div className="ac-range-presets">
                    {presets.map(preset => (
                      <button
                        key={preset.id}
                        type="button"
                        className={`ac-range-pill${activePresetId === preset.id ? ' is-selected' : ''}`}
                        aria-pressed={activePresetId === preset.id}
                        disabled={disabled}
                        onClick={() => onChange(preset.range)}
                      >
                        {t(preset.labelKey)}
                      </button>
                    ))}
                  </div>
                </>
              )}

              <div className="ac-range-foot">
                <span>
                  {chapters.length > 0
                    ? t('未选部分不消耗转写与模型费用 · 点击右上角时间可直接手填')
                    : t('支持自然输入：可直接粘贴 1:07:12 或 67m')}
                </span>
                {savings && value && (
                  <span className="ac-range-foot-summary ac-mono">
                    {chapters.length > 0
                      ? t('已选 {{minutes}} 分钟 · 提速约 {{speedup}}×', { minutes: savings.selectedMin, speedup: savings.speedup })
                      : t('已选 {{minutes}} 分钟 ({{pct}}%) · 预计提速约 {{speedup}}×', { minutes: savings.selectedMin, pct: savings.pct, speedup: savings.speedup })}
                  </span>
                )}
              </div>
            </div>
          )}
        </div>
      </div>
    </>
  )
}

export default SmartRangePicker
