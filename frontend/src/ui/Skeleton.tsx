import React from 'react'

export type SkeletonVariant = 'block' | 'text' | 'circle' | 'pill'

export interface SkeletonProps {
  width?: number | string
  height?: number | string
  radius?: number | string
  aspectRatio?: string
  variant?: SkeletonVariant
  className?: string
  style?: React.CSSProperties
}

export const Skeleton: React.FC<SkeletonProps> = ({
  width,
  height,
  radius,
  aspectRatio,
  variant = 'block',
  className = '',
  style,
}) => {
  const cls = ['ac-skel']
  if (variant !== 'block') cls.push(`ac-skel--${variant}`)
  if (className) cls.push(className)

  const mergedStyle: React.CSSProperties = {
    ...(width !== undefined ? { width } : null),
    ...(height !== undefined ? { height } : null),
    ...(radius !== undefined ? { borderRadius: radius } : null),
    ...(aspectRatio !== undefined ? { aspectRatio } : null),
    ...style,
  }

  return <span className={cls.join(' ')} style={mergedStyle} aria-hidden="true" />
}

export type SkeletonCardVariant = 'project' | 'row' | 'video9x16'

export const SkeletonCard: React.FC<{
  variant?: SkeletonCardVariant
  className?: string
}> = ({ variant = 'project', className = '' }) => {
  if (variant === 'row') {
    return (
      <div className={`ac-skel-row${className ? ` ${className}` : ''}`} aria-hidden="true">
        <Skeleton variant="circle" width={36} height={36} />
        <div className="ac-skel-row-text">
          <Skeleton variant="text" width="52%" height={14} />
          <Skeleton variant="text" width="76%" height={12} />
        </div>
        <Skeleton variant="pill" width={64} height={24} />
      </div>
    )
  }

  if (variant === 'video9x16') {
    return (
      <div className={`ac-skel-card ac-skel-card--video9x16${className ? ` ${className}` : ''}`} aria-hidden="true">
        <div className="ac-skel-video9x16-frame">
          <Skeleton className="ac-skel-fill" radius={0} />
        </div>
        <div className="ac-skel-card-body">
          <Skeleton variant="text" width="78%" height={14} />
          <Skeleton variant="text" width="46%" height={12} />
        </div>
      </div>
    )
  }

  return (
    <div className={`ac-card ac-skel-card${className ? ` ${className}` : ''}`} aria-hidden="true">
      <div className="ac-card-thumb ac-skel-thumb">
        <Skeleton className="ac-skel-fill" radius={0} />
      </div>
      <div className="ac-card-body">
        <Skeleton variant="text" width="84%" height={15} />
        <Skeleton variant="text" width="60%" height={15} />
        <Skeleton variant="text" width="92%" height={13} style={{ marginTop: 4 }} />
        <div className="ac-card-foot">
          <Skeleton variant="pill" width={72} height={14} />
          <Skeleton variant="pill" width={48} height={20} />
        </div>
      </div>
    </div>
  )
}

export const SkeletonGrid: React.FC<{
  count?: number
  variant?: SkeletonCardVariant
  className?: string
  ariaLabel?: string
}> = ({ count = 3, variant = 'project', className = '', ariaLabel = 'Loading' }) => {
  const isRow = variant === 'row'
  const gridCls = [isRow ? 'ac-skel-list' : 'ac-grid-3', className].filter(Boolean).join(' ')
  return (
    <div className={gridCls} role="status" aria-busy="true" aria-label={ariaLabel}>
      {Array.from({ length: Math.max(0, count) }, (_, i) => (
        <SkeletonCard key={i} variant={variant} />
      ))}
    </div>
  )
}
