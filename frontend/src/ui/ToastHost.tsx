import React, { useSyncExternalStore } from 'react'
import { createPortal } from 'react-dom'
import {
  dismissToast,
  getToastsSnapshot,
  pauseToasts,
  resumeToasts,
  subscribeToasts,
  type ToastTone,
} from './toast'

const ToastGlyph: React.FC<{ tone: ToastTone }> = ({ tone }) => {
  if (tone === 'loading') {
    return <span className="ac-toast-spin" aria-hidden="true" />
  }
  if (tone === 'success') {
    return (
      <svg className="ac-toast-icon ac-toast-icon--success" width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.1" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M20 6L9 17l-5-5" />
      </svg>
    )
  }
  if (tone === 'error') {
    return (
      <svg className="ac-toast-icon ac-toast-icon--error" width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <circle cx="12" cy="12" r="9" />
        <path d="M15 9l-6 6M9 9l6 6" />
      </svg>
    )
  }
  if (tone === 'warning') {
    return (
      <svg className="ac-toast-icon ac-toast-icon--warning" width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M12 3L2.5 19.5h19L12 3z" />
        <path d="M12 9v4.5M12 16.5h.01" />
      </svg>
    )
  }
  return (
    <svg className="ac-toast-icon ac-toast-icon--info" width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <circle cx="12" cy="12" r="9" />
      <path d="M12 11v5M12 8h.01" />
    </svg>
  )
}

export const ToastHost: React.FC = () => {
  const toasts = useSyncExternalStore(subscribeToasts, getToastsSnapshot, getToastsSnapshot)

  if (toasts.length === 0 || typeof document === 'undefined') return null

  return createPortal(
    <div
      className="ac-toast-host"
      role="region"
      aria-label="Notifications"
      onMouseEnter={pauseToasts}
      onMouseLeave={resumeToasts}
    >
      {toasts.map((toast) => (
        <div
          key={toast.id}
          className={`ac-toast ac-toast--${toast.tone}`}
          data-state={toast.state}
          role={toast.tone === 'error' ? 'alert' : 'status'}
          aria-live={toast.tone === 'error' ? 'assertive' : 'polite'}
        >
          <span className="ac-toast-glyph">
            <ToastGlyph tone={toast.tone} />
          </span>
          <span className="ac-toast-content">{toast.content}</span>
          {toast.dismissible && (
            <button
              type="button"
              className="ac-toast-close"
              aria-label="Dismiss"
              onClick={() => dismissToast(toast.id)}
            >
              <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true">
                <path d="M6 6l12 12M18 6L6 18" />
              </svg>
            </button>
          )}
        </div>
      ))}
    </div>,
    document.body,
  )
}
