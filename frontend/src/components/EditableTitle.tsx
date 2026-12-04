import { t } from '../i18n'
import { useTranslation } from 'react-i18next'
import React, { useState, useRef, useEffect } from 'react'
import { message } from 'antd'
import { EditOutlined } from '@ant-design/icons'
import { projectApi } from '../services/api'

interface EditableTitleProps {
  title: string
  clipId: string
  onTitleUpdate?: (newTitle: string) => void
  maxLength?: number
  style?: React.CSSProperties
  className?: string
}

const EditableTitle: React.FC<EditableTitleProps> = ({
  title,
  clipId,
  onTitleUpdate,
  maxLength = 200,
  style,
  className,
}) => {
  useTranslation()
  const [isEditing, setIsEditing] = useState(false)
  const [editValue, setEditValue] = useState(title)
  const [loading, setLoading] = useState(false)
  const inputRef = useRef<HTMLInputElement>(null)

  useEffect(() => {
    if (!isEditing) setEditValue(title)
  }, [title, isEditing])

  useEffect(() => {
    if (isEditing && inputRef.current) {
      inputRef.current.focus()
      inputRef.current.select()
    }
  }, [isEditing])

  const handleStartEdit = (e: React.MouseEvent) => {
    e.stopPropagation()
    setEditValue(title)
    setIsEditing(true)
  }

  const handleCancel = () => {
    setEditValue(title)
    setIsEditing(false)
  }

  const handleSave = async () => {
    if (loading) return
    const trimmedValue = editValue.trim()
    if (!trimmedValue || trimmedValue === title) {
      setEditValue(title)
      setIsEditing(false)
      return
    }
    if (trimmedValue.length > maxLength) {
      message.error(t('标题长度不能超过{{value1}}个字符', { value1: maxLength }))
      return
    }
    setLoading(true)
    try {
      await projectApi.updateClipTitle(clipId, trimmedValue)
      setIsEditing(false)
      onTitleUpdate?.(trimmedValue)
    } catch (error: unknown) {
      const err = error as { userMessage?: string; message?: string }
      message.error(err.userMessage || err.message || t('更新标题失败'))
      setEditValue(title)
      setIsEditing(false)
    } finally {
      setLoading(false)
    }
  }

  if (isEditing) {
    return (
      <input
        ref={inputRef}
        type="text"
        className={`ac-inline-title-input ${className || ''}`}
        value={editValue}
        maxLength={maxLength}
        disabled={loading}
        aria-label={t('编辑标题')}
        onClick={e => e.stopPropagation()}
        onChange={e => setEditValue(e.target.value)}
        onBlur={() => void handleSave()}
        onKeyDown={e => {
          if (e.key === 'Enter') {
            e.preventDefault()
            void handleSave()
          } else if (e.key === 'Escape') {
            e.preventDefault()
            handleCancel()
          }
        }}
        style={{
          width: '100%',
          font: 'inherit',
          color: 'var(--ac-ink)',
          background: 'var(--ac-bg)',
          border: '1px solid var(--ac-accent)',
          borderRadius: 6,
          padding: '2px 6px',
          outline: 'none',
          boxSizing: 'border-box',
          ...style,
        }}
      />
    )
  }

  return (
    <span
      className={className}
      title={t('点击编辑标题')}
      onClick={handleStartEdit}
      style={{
        display: 'inline-flex',
        alignItems: 'center',
        gap: 6,
        cursor: 'text',
        maxWidth: '100%',
        ...style,
      }}
    >
      <span style={{ overflow: 'hidden', textOverflow: 'ellipsis' }}>{title}</span>
      <EditOutlined style={{ fontSize: 12, color: 'var(--ac-muted)', opacity: 0.65, flexShrink: 0 }} />
    </span>
  )
}

export default EditableTitle
