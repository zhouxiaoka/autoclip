import React, { useId, useState } from 'react'

export interface DisclosureProps {
  /** Controlled open state. Omit for uncontrolled mode with defaultOpen. */
  open?: boolean
  defaultOpen?: boolean
  onOpenChange?: (open: boolean) => void
  /** Optional interactive trigger label. When omitted, Disclosure acts as a pure animated soft-mist reveal container. */
  trigger?: React.ReactNode
  /** Optional className on the outer wrapper. */
  className?: string
  /** Optional className on the trigger button. */
  triggerClassName?: string
  /** Optional className on the inner content wrapper. */
  contentClassName?: string
  children?: React.ReactNode
}

export const Disclosure: React.FC<DisclosureProps> = ({
  open: controlledOpen,
  defaultOpen = false,
  onOpenChange,
  trigger,
  className = '',
  triggerClassName = '',
  contentClassName = '',
  children,
}) => {
  const [uncontrolledOpen, setUncontrolledOpen] = useState(defaultOpen)
  const panelId = useId()
  const isControlled = controlledOpen !== undefined
  const isOpen = isControlled ? controlledOpen : uncontrolledOpen

  const toggle = () => {
    const next = !isOpen
    if (!isControlled) setUncontrolledOpen(next)
    onOpenChange?.(next)
  }

  return (
    <div className={`ac-expand${className ? ` ${className}` : ''}`} data-open={isOpen ? 'true' : 'false'}>
      {trigger !== undefined && (
        <button
          type="button"
          className={`ac-expand-trigger${triggerClassName ? ` ${triggerClassName}` : ''}`}
          aria-expanded={isOpen}
          aria-controls={panelId}
          onClick={toggle}
        >
          <span className="ac-expand-chevron" aria-hidden="true" />
          <span className="ac-expand-trigger-label">{trigger}</span>
        </button>
      )}
      <div
        id={panelId}
        className="ac-expand-body"
        data-open={isOpen ? 'true' : 'false'}
        aria-hidden={!isOpen || undefined}
        {...(!isOpen ? ({ inert: '' } as React.HTMLAttributes<HTMLDivElement>) : {})}
      >
        <div className={`ac-expand-inner${contentClassName ? ` ${contentClassName}` : ''}`}>
          {children}
        </div>
      </div>
    </div>
  )
}
