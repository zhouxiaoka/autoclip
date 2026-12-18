/**
 * Calm Premium app primitives — see DESIGN.md → App Layer.
 * Small building blocks used by the redone screens.
 */
import React, { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { ConfigProvider } from 'antd'
import './ac.css'

/* ---------- Segmented ---------- */
export interface SegmentedOption<T extends string> { value: T; label: React.ReactNode; disabled?: boolean }

export function Segmented<T extends string>({
  value, onChange, options, size, ariaLabel, className, disabled,
}: { value: T; onChange: (v: T) => void; options: SegmentedOption<T>[]; size?: 'sm'; ariaLabel?: string; className?: string; disabled?: boolean }) {
  const groupRef = useRef<HTMLDivElement>(null)
  const btnRefs = useRef<Record<string, HTMLButtonElement | null>>({})
  const [thumb, setThumb] = useState<{ left: number; top: number; width: number; height: number; animate: boolean } | null>(null)
  const hasMeasuredRef = useRef(false)

  const measure = useCallback(() => {
    const btn = btnRefs.current[value]
    if (!btn || btn.offsetWidth <= 0 || btn.offsetHeight <= 0) {
      setThumb(null)
      return
    }
    const next = {
      left: btn.offsetLeft,
      top: btn.offsetTop,
      width: btn.offsetWidth,
      height: btn.offsetHeight,
      animate: hasMeasuredRef.current,
    }
    hasMeasuredRef.current = true
    setThumb((prev) =>
      prev && prev.left === next.left && prev.top === next.top && prev.width === next.width && prev.height === next.height && prev.animate === next.animate
        ? prev
        : next,
    )
  }, [value])

  useLayoutEffect(() => {
    measure()
  }, [measure, options, size])

  useEffect(() => {
    const el = groupRef.current
    if (!el || typeof window === 'undefined') return
    const onResize = () => measure()
    window.addEventListener('resize', onResize)
    let ro: ResizeObserver | undefined
    if (typeof ResizeObserver !== 'undefined') {
      ro = new ResizeObserver(onResize)
      ro.observe(el)
    }
    return () => {
      window.removeEventListener('resize', onResize)
      ro?.disconnect()
    }
  }, [measure])

  const cls = ['ac-seg']
  if (size === 'sm') cls.push('ac-seg--sm')
  if (thumb) cls.push('ac-seg--measured')
  if (className) cls.push(className)

  return (
    <div ref={groupRef} className={cls.join(' ')} role="group" aria-label={ariaLabel}>
      {thumb && (
        <span
          className={`ac-seg-thumb${thumb.animate ? ' ac-seg-thumb--animated' : ''}`}
          aria-hidden="true"
          style={{
            width: thumb.width,
            height: thumb.height,
            transform: `translate3d(${thumb.left}px, ${thumb.top}px, 0)`,
          }}
        />
      )}
      {options.map((o) => (
        <button
          key={o.value}
          ref={(node) => { btnRefs.current[o.value] = node }}
          type="button"
          disabled={disabled || o.disabled}
          aria-pressed={o.value === value}
          onClick={() => onChange(o.value)}
        >
          {o.label}
        </button>
      ))}
    </div>
  )
}

/* ---------- Button ---------- */
type BtnVariant = 'default' | 'cta' | 'text' | 'danger'
export const Btn: React.FC<
  React.ButtonHTMLAttributes<HTMLButtonElement> & { variant?: BtnVariant; size?: 'sm'; loading?: boolean }
> = ({ variant = 'default', size, loading, className = '', children, disabled, ...rest }) => {
  const cls = ['ac-btn']
  if (variant === 'cta') cls.push('ac-btn--cta')
  if (variant === 'text') cls.push('ac-btn--text')
  if (variant === 'danger') cls.push('ac-btn--text', 'ac-btn--danger')
  if (size === 'sm') cls.push('ac-btn--sm')
  if (loading) cls.push('ac-btn--loading')
  if (className) cls.push(className)
  return (
    <button type="button" className={cls.join(' ')} disabled={disabled || loading} aria-busy={loading || undefined} {...rest}>
      <span className="ac-btn-label">{children}</span>
      {loading && (
        <span className="ac-btn-spinner" aria-hidden="true">
          <span className="spin" />
        </span>
      )}
    </button>
  )
}

/* ---------- Section ---------- */
export const Section: React.FC<{
  title: React.ReactNode
  count?: number | string
  description?: React.ReactNode
  right?: React.ReactNode
  id?: string
  children?: React.ReactNode
}> = ({ title, count, description, right, id, children }) => (
  <section className="ac-section" id={id}>
    <div className="ac-section-head">
      <div>
        <h2 className="ac-h2">
          {title}
          {count !== undefined && <span className="count">{count}</span>}
        </h2>
        {description && <p className="ac-sub">{description}</p>}
      </div>
      {right && <div style={{ display: 'flex', alignItems: 'center', gap: 10, flex: '0 0 auto' }}>{right}</div>}
    </div>
    {children}
  </section>
)

/* ---------- Setting row ---------- */
export const Row: React.FC<{
  label: React.ReactNode
  hint?: React.ReactNode
  control?: React.ReactNode
  wide?: boolean
  stack?: boolean
  top?: boolean
  children?: React.ReactNode
}> = ({ label, hint, control, wide, stack, top, children }) => (
  <div className={`ac-row${stack ? ' ac-row--stack' : ''}${top ? ' ac-row--top' : ''}`}>
    <div className="ac-row-label">
      <b>{label}</b>
      {hint && <small>{hint}</small>}
    </div>
    {(control || children) && (
      <div className={`ac-row-control${wide ? ' ac-row-control--wide' : ''}`}>{control ?? children}</div>
    )}
  </div>
)

/* ---------- Status ---------- */
export const StatusDot: React.FC<{ tone: 'ok' | 'error' | 'accent' | 'muted'; label?: React.ReactNode }> = ({ tone, label }) => (
  <span className={`ac-status${tone === 'error' ? ' ac-status--error' : ''}`}>
    <i className={`ac-dot ac-dot--${tone}`} />
    {label}
  </span>
)

export const ProgressLine: React.FC<{ percent?: number; busy?: boolean }> = ({ percent = 0, busy }) => (
  <div className={`ac-line${busy ? ' ac-line--busy' : ''}`}><i style={busy ? undefined : { width: `${Math.max(0, Math.min(100, percent))}%` }} /></div>
)

/* ---------- Dialog ---------- */
export const DIALOG_ENTER_MS = 240
export const DIALOG_EXIT_MS = 160
type DialogPhase = 'closed' | 'entering' | 'open' | 'exiting'

export const Dialog: React.FC<{
  open: boolean
  onClose: () => void
  title: React.ReactNode
  description?: React.ReactNode
  footer?: React.ReactNode
  children?: React.ReactNode
  className?: string
  closable?: boolean
  closeLabel?: string
}> = ({ open, onClose, title, description, footer, children, className = '', closable = false, closeLabel = 'Close' }) => {
  const dialogRef = React.useRef<HTMLDivElement>(null)
  const titleId = React.useId()
  const closeRef = React.useRef(onClose)
  closeRef.current = onClose

  // Support both full React runtime (enter -> open -> exiting lifecycle) and
  // lightweight unit-test hook stubs that only provide useId/useRef/useEffect.
  const hasStateHook = typeof React.useState === 'function'
  const [phase, setPhase]: [DialogPhase, React.Dispatch<React.SetStateAction<DialogPhase>>] = hasStateHook
    // eslint-disable-next-line react-hooks/rules-of-hooks
    ? React.useState<DialogPhase>(() => (open ? 'entering' : 'closed'))
    : [open ? 'open' : 'closed', () => {}]

  React.useEffect(() => {
    if (!hasStateHook) return
    if (open) {
      setPhase((prev) => (prev === 'open' ? 'open' : 'entering'))
      const timer = setTimeout(() => {
        setPhase((prev) => (prev === 'entering' ? 'open' : prev))
      }, DIALOG_ENTER_MS)
      return () => clearTimeout(timer)
    }
    setPhase((prev) => (prev === 'closed' ? 'closed' : 'exiting'))
    const timer = setTimeout(() => {
      setPhase((prev) => (prev === 'exiting' ? 'closed' : prev))
    }, DIALOG_EXIT_MS)
    return () => clearTimeout(timer)
  }, [open, hasStateHook])

  React.useEffect(() => {
    if (!open) return
    const previousFocus = document.activeElement as HTMLElement | null
    const focusable = () => Array.from(dialogRef.current?.querySelectorAll<HTMLElement>(
      'button:not([disabled]), a[href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'
    ) || []).filter(element => !(typeof element.closest === 'function' && element.closest('[inert]')) && element.getClientRects().length > 0)
    ;(focusable()[0] || dialogRef.current)?.focus()
    const onKey = (e: KeyboardEvent) => {
      // A nested settings dialog owns Escape/Tab; its parent must stay open.
      const dialogs = document.querySelectorAll('.ac-dialog[aria-modal="true"]')
      if (dialogs[dialogs.length - 1] !== dialogRef.current) return
      const dropdownOpen = !!document.querySelector('.ant-select-dropdown:not(.ant-select-dropdown-hidden)')
      if (e.key === 'Escape' && !dropdownOpen) {
        e.stopImmediatePropagation?.()
        e.stopPropagation?.()
        closeRef.current()
      }
      if (e.key !== 'Tab' || dropdownOpen) return
      const controls = focusable()
      const first = controls[0]
      const last = controls[controls.length - 1]
      if (!first) { e.preventDefault(); dialogRef.current?.focus(); return }
      if (e.shiftKey && (document.activeElement === first || !dialogRef.current?.contains(document.activeElement))) {
        e.preventDefault(); last.focus()
      } else if (!e.shiftKey && (document.activeElement === last || !dialogRef.current?.contains(document.activeElement))) {
        e.preventDefault(); first.focus()
      }
    }
    window.addEventListener('keydown', onKey)
    return () => {
      window.removeEventListener('keydown', onKey)
      if (previousFocus?.isConnected) previousFocus.focus()
    }
  }, [open])

  const effectivePhase: DialogPhase = open
    ? (phase === 'closed' || phase === 'exiting' ? 'entering' : phase)
    : (phase === 'closed' ? 'closed' : 'exiting')

  if (effectivePhase === 'closed' || typeof document === 'undefined') return null
  const isExiting = effectivePhase === 'exiting'
  // Portal to <body>: callers often live inside transformed / hover-lifted cards,
  // which would otherwise trap the fixed backdrop in their stacking context.
  // AntD popups also portal to body; keep this dialog's menus above its 1200 backdrop.
  return createPortal(
    <ConfigProvider theme={{ token: { zIndexPopupBase: 1300 } }}>
      <div
        className="ac-dialog-backdrop"
        data-state={effectivePhase}
        aria-hidden={isExiting || undefined}
        onMouseDown={(e) => { if (!isExiting && e.target === e.currentTarget) onClose() }}
      >
        <div
          ref={dialogRef}
          className={`ac-dialog${className ? ` ${className}` : ''}`}
          data-state={effectivePhase}
          role="dialog"
          aria-modal={isExiting ? undefined : 'true'}
          aria-labelledby={titleId}
          tabIndex={-1}
          {...(isExiting ? ({ inert: '' } as React.HTMLAttributes<HTMLDivElement>) : {})}
        >
          <div className="ac-dialog-header">
            {closable ? (
              <div className="ac-dialog-head">
                <h3 id={titleId}>{title}</h3>
                <button type="button" className="ac-dialog-close" aria-label={closeLabel} onClick={onClose}>
                  <Icon.Close size={15} />
                </button>
              </div>
            ) : (
              <h3 id={titleId}>{title}</h3>
            )}
            {description && <p>{description}</p>}
          </div>
          <div className="ac-dialog-body">{children}</div>
          {footer && <div className="ac-dialog-foot">{footer}</div>}
        </div>
      </div>
    </ConfigProvider>,
    document.body
  )
}

/* ---------- Icons (inline, 1.5px stroke — no icon font) ---------- */
const I: React.FC<{ d: string; size?: number; stroke?: number }> = ({ d, size = 14, stroke = 1.6 }) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={stroke} strokeLinecap="round" strokeLinejoin="round" aria-hidden>
    <path d={d} />
  </svg>
)
export const Icon = {
  Back: (p?: { size?: number }) => <I size={p?.size} d="M15 18l-6-6 6-6" />,
  Edit: (p?: { size?: number }) => <I size={p?.size} d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4L16.5 3.5z" />,
  ThumbsDown: (p?: { size?: number }) => <I size={p?.size} d="M17 14V2M9 18.12 10 14H4.17a2 2 0 0 1-1.92-2.56l2.33-8A2 2 0 0 1 6.5 2H20a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2h-2.76a2 2 0 0 0-1.79 1.11L12 22a3.13 3.13 0 0 1-3-3.88Z" />,
  Play: (p?: { size?: number }) => <I size={p?.size} d="M7 5v14l11-7z" />,
  Plus: (p?: { size?: number }) => <I size={p?.size} d="M12 5v14M5 12h14" />,
  Down: (p?: { size?: number }) => <I size={p?.size} d="M12 4v12m0 0l-5-5m5 5l5-5M4 20h16" />,
  Up: (p?: { size?: number }) => <I size={p?.size} stroke={2} d="M12 19V5m0 0l-6 6m6-6l6 6" />,
  Trash: (p?: { size?: number }) => <I size={p?.size} d="M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3" />,
  Refresh: (p?: { size?: number }) => <I size={p?.size} d="M20 12a8 8 0 1 1-2.3-5.7M20 4v5h-5" />,
  Chat: (p?: { size?: number }) => <I size={p?.size} d="M21 12a8 8 0 0 1-8 8H6l-3 3V12a8 8 0 0 1 8-8h2a8 8 0 0 1 8 8z" />,
  Check: (p?: { size?: number }) => <I size={p?.size} d="M5 12l5 5L20 7" />,
  Close: (p?: { size?: number }) => <I size={p?.size} d="M6 6l12 12M18 6L6 18" />,
  External: (p?: { size?: number }) => <I size={p?.size} d="M14 4h6v6M20 4l-9 9M19 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1h5" />,
  Help: (p?: { size?: number }) => <I size={p?.size} d="M9.1 9a3 3 0 1 1 4.4 2.6c-.8.5-1.5 1.1-1.5 2.4M12 17h.01M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18z" />,
  ChevronDown: (p?: { size?: number }) => <I size={p?.size} stroke={1.8} d="M6 9l6 6 6-6" />,
  Settings: (p?: { size?: number }) => (
    <svg width={p?.size ?? 14} height={p?.size ?? 14} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.7} strokeLinecap="round" strokeLinejoin="round" aria-hidden>
      <path d="M12.22 2h-.44a2 2 0 0 0-2 2v.18a2 2 0 0 1-1 1.73l-.43.25a2 2 0 0 1-2 0l-.15-.08a2 2 0 0 0-2.73.73l-.22.38a2 2 0 0 0 .73 2.73l.15.1a2 2 0 0 1 1 1.72v.51a2 2 0 0 1-1 1.74l-.15.09a2 2 0 0 0-.73 2.73l.22.38a2 2 0 0 0 2.73.73l.15-.08a2 2 0 0 1 2 0l.43.25a2 2 0 0 1 1 1.73V20a2 2 0 0 0 2 2h.44a2 2 0 0 0 2-2v-.18a2 2 0 0 1 1-1.73l.43-.25a2 2 0 0 1 2 0l.15.08a2 2 0 0 0 2.73-.73l.22-.39a2 2 0 0 0-.73-2.73l-.15-.08a2 2 0 0 1-1-1.74v-.5a2 2 0 0 1 1-1.74l.15-.09a2 2 0 0 0 .73-2.73l-.22-.38a2 2 0 0 0-2.73-.73l-.15.08a2 2 0 0 1-2 0l-.43-.25a2 2 0 0 1-1-1.73V4a2 2 0 0 0-2-2z" />
      <circle cx="12" cy="12" r="3" />
    </svg>
  ),
}

/* ---------- helpers ---------- */
export const parseTimecode = (t?: string): number => {
  if (!t) return 0
  const parts = t.replace(',', '.').split(':')
  if (parts.length !== 3) return 0
  return (parseInt(parts[0]) || 0) * 3600 + (parseInt(parts[1]) || 0) * 60 + (parseFloat(parts[2]) || 0)
}
export const fmtDuration = (sec: number): string => {
  if (!sec || sec <= 0) return '0:00'
  const m = Math.floor(sec / 60)
  const s = Math.floor(sec % 60)
  return `${m}:${String(s).padStart(2, '0')}`
}
export const fmtClock = (t?: string): string => (t ? t.replace(',', '.').substring(0, 8).replace(/^00:/, '') : '')

export { Skeleton, SkeletonCard, SkeletonGrid } from './Skeleton'
export type { SkeletonProps, SkeletonVariant, SkeletonCardVariant } from './Skeleton'
export { Disclosure } from './Disclosure'
export type { DisclosureProps } from './Disclosure'
export { acToast, dismissToast, destroyToasts, pauseToasts, resumeToasts, MAX_VISIBLE_TOASTS } from './toast'
export type { ToastTone, ToastOptions, ToastArg, ToastRecord, ToastHandle } from './toast'
export { ToastHost } from './ToastHost'
