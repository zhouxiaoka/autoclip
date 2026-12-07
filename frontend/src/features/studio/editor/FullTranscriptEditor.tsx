import { Fragment, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { t } from '../../../i18n'
import { fmtDuration } from '../../../ui'
import type { SubtitleCue } from '../types'
import { transcriptRows, type SubtitlePreviewPosition } from './virtualTimeline'

export default function FullTranscriptEditor({ value, cues, getSubtitlePosition, currentTime, invalid, onChange, onCommit, onPlaySubtitle }: {
  value: string
  cues: SubtitleCue[]
  getSubtitlePosition: (cue: SubtitleCue) => SubtitlePreviewPosition | null
  currentTime: number
  invalid: boolean
  onChange: (value: string) => void
  onCommit: () => void
  onPlaySubtitle: (cue: SubtitleCue) => void
}) {
  const input = useRef<HTMLTextAreaElement>(null)
  const gutter = useRef<HTMLDivElement>(null)
  const [textWidth, setTextWidth] = useState(0)
  const rows = useMemo(() => transcriptRows(value, cues), [value, cues])

  useLayoutEffect(() => {
    const textarea = input.current
    if (!textarea) return
    const measure = () => {
      const style = window.getComputedStyle(textarea)
      setTextWidth(Math.max(1, textarea.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight)))
    }
    const observer = new ResizeObserver(measure)
    observer.observe(textarea)
    measure()
    return () => observer.disconnect()
  }, [])

  return <div className="studio-wb-transcript-field" onBlur={event => {
    if (!event.currentTarget.contains(event.relatedTarget)) onCommit()
  }}>
    <textarea
      ref={input}
      className="studio-wb-transcript-full"
      aria-label={t('studio.workbench.transcript_full')}
      aria-invalid={invalid}
      aria-describedby={invalid ? 'studio-transcript-error' : undefined}
      value={value}
      onChange={event => onChange(event.target.value)}
      onScroll={event => { if (gutter.current) gutter.current.scrollTop = event.currentTarget.scrollTop }}
    />
    <div className="studio-wb-transcript-gutter" ref={gutter}
      onScroll={event => { if (input.current) input.current.scrollTop = event.currentTarget.scrollTop }}
    >
      <div className="studio-wb-transcript-grid" style={{ gridTemplateColumns: `100% ${textWidth}px` }}>
        {rows.map(({ text, cue }, index) => {
          const row = index + 1
          const target = cue ? getSubtitlePosition(cue) : null
          const clipTime = target ? fmtDuration(target.clipTime).padStart(5, '0') : ''
          const sourceTime = target ? fmtDuration(target.sourceTime) : ''
          return <Fragment key={index}>
            {/* The invisible text uses the same wrapping as the textarea to size each gutter row. */}
            <span className="studio-wb-transcript-measure" aria-hidden="true" style={{ gridRow: row }}>{text || '\u00a0'}</span>
            {cue && target && <button
              type="button"
              className="studio-wb-transcript-time ac-mono"
              style={{ gridRow: row }}
              title={`${clipTime} （${sourceTime}）`}
              aria-label={t('studio.workbench.transcript_play_at', { time: clipTime })}
              aria-current={currentTime >= cue.start && currentTime < cue.end ? 'true' : undefined}
              onClick={() => onPlaySubtitle(cue)}
            >
              <span className="studio-wb-transcript-clip-time">{clipTime}</span>
              <span className="studio-wb-transcript-source-time">（{sourceTime}）</span>
            </button>}
          </Fragment>
        })}
      </div>
    </div>
  </div>
}
