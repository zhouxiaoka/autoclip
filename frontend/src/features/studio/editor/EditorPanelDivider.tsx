import { useLayoutEffect, useRef, useState } from 'react'
import { t } from '../../../i18n'

const MIN_INSPECTOR_WIDTH = 290
const MAX_INSPECTOR_WIDTH = 760
const VIDEO_MIN_AND_DIVIDER = 321

export default function EditorPanelDivider({ width, onResize }: {
  width: number
  onResize: (width: number) => void
}) {
  const divider = useRef<HTMLDivElement>(null)
  const drag = useRef<{ id: number; x: number; width: number; direction: number } | null>(null)
  const [maxWidth, setMaxWidth] = useState(MAX_INSPECTOR_WIDTH)

  useLayoutEffect(() => {
    const grid = divider.current?.parentElement
    if (!grid) return
    const measure = () => setMaxWidth(Math.max(MIN_INSPECTOR_WIDTH, Math.min(MAX_INSPECTOR_WIDTH, grid.clientWidth - VIDEO_MIN_AND_DIVIDER)))
    const observer = new ResizeObserver(measure)
    observer.observe(grid)
    measure()
    return () => observer.disconnect()
  }, [])

  const shownWidth = Math.min(width, maxWidth)
  const resize = (next: number) => onResize(Math.max(MIN_INSPECTOR_WIDTH, Math.min(maxWidth, Math.round(next))))

  return <div
    ref={divider}
    className="studio-wb-panel-divider"
    role="separator"
    tabIndex={0}
    aria-controls="studio-workbench-inspector"
    aria-orientation="vertical"
    aria-label={t('studio.workbench.resize_panels')}
    aria-valuemin={MIN_INSPECTOR_WIDTH}
    aria-valuemax={maxWidth}
    aria-valuenow={shownWidth}
    onPointerDown={event => {
      if (event.button !== 0 || !event.isPrimary) return
      const handle = event.currentTarget
      const direction = getComputedStyle(handle).direction === 'rtl' ? 1 : -1
      event.preventDefault()
      handle.focus()
      handle.setPointerCapture(event.pointerId)
      drag.current = { id: event.pointerId, x: event.clientX, width: shownWidth, direction }
      handle.dataset.dragging = 'true'
    }}
    onPointerMove={event => {
      const start = drag.current
      if (start?.id === event.pointerId) resize(start.width + (event.clientX - start.x) * start.direction)
    }}
    onPointerUp={event => {
      const start = drag.current
      if (start?.id === event.pointerId) resize(start.width + (event.clientX - start.x) * start.direction)
    }}
    onLostPointerCapture={event => {
      if (drag.current?.id !== event.pointerId) return
      drag.current = null
      delete event.currentTarget.dataset.dragging
    }}
    onKeyDown={event => {
      const direction = getComputedStyle(event.currentTarget).direction === 'rtl' ? 1 : -1
      const step = event.shiftKey ? 48 : 16
      if (event.key === 'ArrowLeft') resize(shownWidth - step * direction)
      else if (event.key === 'ArrowRight') resize(shownWidth + step * direction)
      else if (event.key === 'Home') resize(MIN_INSPECTOR_WIDTH)
      else if (event.key === 'End') resize(maxWidth)
      else return
      event.preventDefault()
    }}
  >
    <span className="studio-wb-panel-divider-grip" aria-hidden="true" />
  </div>
}
