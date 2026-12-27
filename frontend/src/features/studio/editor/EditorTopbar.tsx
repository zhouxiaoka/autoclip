import { useEffect, useRef, useState } from 'react'
import { t } from '../../../i18n'
import { Icon } from '../../../ui'
import { useTheme } from '../../../context/ThemeContext'
import type { Draft } from '../types'
import type { SaveStatus } from './editorReducer'

const UndoIcon = () => (
  <svg width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true">
    <path d="M4.5 6.5H10a3 3 0 1 1 0 6H7.5M4.5 6.5L7 4M4.5 6.5L7 9" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
  </svg>
)

const RedoIcon = () => (
  <svg width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true">
    <path d="M11.5 6.5H6a3 3 0 1 0 0 6h2.5M11.5 6.5L9 4M11.5 6.5L9 9" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
  </svg>
)

const SunIcon = () => (
  <svg width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true">
    <circle cx="8" cy="8" r="3" stroke="currentColor" strokeWidth="1.4" />
    <path d="M8 1.5v1.6M8 12.9v1.6M1.5 8h1.6M12.9 8h1.6M3.4 3.4l1.1 1.1M11.5 11.5l1.1 1.1M12.6 3.4l-1.1 1.1M4.5 11.5l-1.1 1.1" stroke="currentColor" strokeWidth="1.3" strokeLinecap="round" />
  </svg>
)

const MoonIcon = () => (
  <svg width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true">
    <path d="M12.8 9.8A5 5 0 0 1 6.2 3.2a5.5 5.5 0 1 0 6.6 6.6Z" stroke="currentColor" strokeWidth="1.4" strokeLinejoin="round" />
  </svg>
)

const CaretIcon = () => (
  <svg width="11" height="11" viewBox="0 0 12 12" fill="none" aria-hidden="true">
    <path d="M3 4.5L6 7.5L9 4.5" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
  </svg>
)

export default function EditorTopbar({
  draft,
  saveStatus,
  canUndo,
  canRedo,
  busy,
  exportBusy,
  exportOutdated = false,
  nleEnabled,
  sourcePreviewMode: _sourcePreviewMode = false,
  onBackOverview,
  onRenameTitle,
  onUndo,
  onRedo,
  onSaveNow,
  onExportMp4,
  onExportCleanSource,
  onExportNle,
  onOpenPublish,
}: {
  draft: Draft
  saveStatus: SaveStatus
  canUndo: boolean
  canRedo: boolean
  busy: string
  exportBusy: boolean
  exportOutdated?: boolean
  nleEnabled: boolean
  sourcePreviewMode?: boolean
  onBackOverview: () => void
  onRenameTitle: (nextTitle: string) => void
  onUndo: () => void
  onRedo: () => void
  onSaveNow: () => void
  onExportMp4: () => void
  onExportCleanSource?: () => void
  onExportNle: () => void
  onOpenPublish?: () => void
}) {
  const { theme, toggleTheme } = useTheme()
  const [editingTitle, setEditingTitle] = useState(false)
  const [titleDraft, setTitleDraft] = useState(draft.title)
  const [menuOpen, setMenuOpen] = useState(false)
  const menuRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!editingTitle) setTitleDraft(draft.title)
  }, [draft.title, editingTitle])

  useEffect(() => {
    if (!menuOpen) return
    const onOutside = (e: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(e.target as Node)) setMenuOpen(false)
    }
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setMenuOpen(false)
    }
    window.addEventListener('mousedown', onOutside)
    window.addEventListener('keydown', onKey)
    return () => {
      window.removeEventListener('mousedown', onOutside)
      window.removeEventListener('keydown', onKey)
    }
  }, [menuOpen])

  const commitTitle = () => {
    setEditingTitle(false)
    const trimmed = titleDraft.trim()
    if (trimmed && trimmed !== draft.title) onRenameTitle(trimmed)
    else setTitleDraft(draft.title)
  }

  const statusDot =
    saveStatus === 'saving' ? 'studio-wb-dot--accent'
      : saveStatus === 'error' ? 'studio-wb-dot--error'
        : saveStatus === 'dirty' ? 'studio-wb-dot--warn'
          : 'studio-wb-dot--ok'

  const statusText =
    saveStatus === 'saving' ? t('studio.workbench.saving')
      : saveStatus === 'error' ? t('studio.workbench.save_failed')
        : saveStatus === 'dirty' ? t('studio.workbench.unsaved')
          : t('studio.workbench.autosaved')

  return (
    <header className="studio-wb-topbar">
      <div className="studio-wb-topbar-left">
        <button type="button" className="studio-wb-back" onClick={onBackOverview}>
          <Icon.Back size={14} />
          <span>{t('项目')}</span>
        </button>
        <span className="studio-wb-divider" aria-hidden="true" />
        {editingTitle ? (
          <input
            className="studio-wb-title-input"
            aria-label={t('成片名称')}
            maxLength={200}
            autoFocus
            value={titleDraft}
            onChange={e => setTitleDraft(e.target.value)}
            onBlur={commitTitle}
            onKeyDown={e => {
              if (e.key === 'Enter') commitTitle()
              if (e.key === 'Escape') { setTitleDraft(draft.title); setEditingTitle(false) }
            }}
          />
        ) : (
          <button
            type="button"
            className="studio-wb-title-btn"
            title={t('成片名称')}
            onClick={() => setEditingTitle(true)}
          >
            <span className="studio-wb-project-title">{draft.title}</span>
            <Icon.Edit size={12} />
          </button>
        )}
        <button
          type="button"
          className="studio-wb-save-btn"
          title={saveStatus === 'dirty' || saveStatus === 'error' ? t('保存草稿') : undefined}
          onClick={() => { if (saveStatus === 'dirty' || saveStatus === 'error') onSaveNow() }}
        >
          <span className="studio-wb-save-pill">
            <span className={`studio-wb-dot ${statusDot}`} />
            <span>{statusText}</span>
          </span>
        </button>
      </div>

      <div className="studio-wb-topbar-right">
        <button
          type="button"
          className="studio-wb-icon-btn"
          aria-label={t('studio.workbench.undo')}
          title={`${t('studio.workbench.undo')} (⌘Z)`}
          disabled={!canUndo || !!busy}
          onClick={onUndo}
        >
          <UndoIcon />
        </button>
        <button
          type="button"
          className="studio-wb-icon-btn"
          aria-label={t('studio.workbench.redo')}
          title={`${t('studio.workbench.redo')} (⇧⌘Z)`}
          disabled={!canRedo || !!busy}
          onClick={onRedo}
        >
          <RedoIcon />
        </button>
        <button
          type="button"
          className="studio-wb-icon-btn"
          aria-label={theme === 'dark' ? t('切换为浅色外观') : t('切换为深色外观')}
          title={theme === 'dark' ? t('浅色') : t('深色')}
          onClick={toggleTheme}
        >
          {theme === 'dark' ? <SunIcon /> : <MoonIcon />}
        </button>

        {onOpenPublish && (
          <button
            type="button"
            className="ac-btn ac-btn--sm"
            disabled={!!busy || exportBusy}
            onClick={onOpenPublish}
          >
            {t('发布')}
          </button>
        )}

        <div className="studio-wb-export-split" ref={menuRef}>
          <button
            type="button"
            className={`ac-btn ac-btn--sm ac-btn--cta studio-wb-export-main${(nleEnabled || onExportCleanSource) ? ' has-caret' : ''}`}
            data-testid="editor-export-mp4-btn"
            data-export-outdated={exportOutdated ? 'true' : 'false'}
            disabled={!!busy || exportBusy}
            onClick={() => {
              setMenuOpen(false)
              onExportMp4()
            }}
          >
            {exportBusy ? t('正在导出…') : exportOutdated ? t('studio.workbench.apply_and_export_mp4') : t('导出 MP4')}
          </button>
          {(nleEnabled || onExportCleanSource) && (
            <button
              type="button"
              className="ac-btn ac-btn--sm ac-btn--cta studio-wb-export-caret"
              aria-label={t('更多导出方式')}
              aria-expanded={menuOpen}
              disabled={!!busy || exportBusy}
              onClick={() => setMenuOpen(v => !v)}
            >
              <CaretIcon />
            </button>
          )}
          {menuOpen && (nleEnabled || onExportCleanSource) && (
            <div className="studio-wb-export-menu" role="menu">
              <button
                type="button"
                role="menuitem"
                className="studio-wb-export-item"
                onClick={() => { setMenuOpen(false); onExportMp4() }}
              >
                <b>{t('导出并保存 MP4')}</b>
                <span>{t('渲染最新修改并直接保存到本地')}</span>
              </button>
              {onExportCleanSource && (
                <>
                  <div className="studio-wb-export-sep" />
                  <button
                    type="button"
                    role="menuitem"
                    className="studio-wb-export-item"
                    onClick={() => { setMenuOpen(false); onExportCleanSource() }}
                  >
                    <b>{t('studio.clean_export.editor_cta')}</b>
                    <span>{t('studio.clean_export.menu_desc')}</span>
                  </button>
                </>
              )}
              {nleEnabled && (
                <>
                  <div className="studio-wb-export-sep" />
                  <button
                    type="button"
                    role="menuitem"
                    className="studio-wb-export-item"
                    onClick={() => { setMenuOpen(false); onExportNle() }}
                  >
                    <b>{t('studio.nle.modeNle')}</b>
                    <span>{t('剪映 / CapCut / Final Cut / Premiere / DaVinci')}</span>
                  </button>
                </>
              )}
            </div>
          )}
        </div>
      </div>
    </header>
  )
}
