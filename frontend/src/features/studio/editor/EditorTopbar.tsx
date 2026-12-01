import { Select } from 'antd'
import { t } from '../../../i18n'
import { Btn, Icon, Segmented } from '../../../ui'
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

export default function EditorTopbar({
  projectName,
  draft,
  drafts,
  showCompactSwitcher,
  saveStatus,
  canUndo,
  canRedo,
  busy,
  exportLabel,
  exportCta,
  canPublish,
  onBackOverview,
  onSwitchDraft,
  onUndo,
  onRedo,
  onSaveNow,
  onDuplicate,
  onExport,
  onPublish,
}: {
  projectName: string
  draft: Draft
  drafts: Draft[]
  showCompactSwitcher: boolean
  saveStatus: SaveStatus
  canUndo: boolean
  canRedo: boolean
  busy: string
  exportLabel: string
  exportCta: boolean
  canPublish: boolean
  onBackOverview: () => void
  onSwitchDraft: (draftId: string) => void
  onUndo: () => void
  onRedo: () => void
  onSaveNow: () => void
  onDuplicate: () => void
  onExport: () => void
  onPublish?: () => void
}) {
  const { theme, toggleTheme } = useTheme()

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
        <Segmented
          size="sm"
          ariaLabel={t('studio.workbench.view_switch')}
          value="studio"
          options={[
            { value: 'overview', label: t('studio.workbench.view_overview') },
            { value: 'studio', label: t('studio.workbench.view_studio') },
          ]}
          onChange={value => { if (value === 'overview') onBackOverview() }}
        />
        {showCompactSwitcher && drafts.length > 1 ? (
          <Select
            size="small"
            aria-label={t('studio.switch_clip')}
            style={{ minWidth: 170, maxWidth: 260 }}
            value={draft.id}
            options={drafts.map((item, idx) => ({
              value: item.id,
              label: `${idx + 1}/${drafts.length} · ${item.title || item.id}`,
            }))}
            onChange={onSwitchDraft}
          />
        ) : (
          <span className="studio-wb-project-title" title={projectName || draft.title}>
            {projectName || draft.title}
          </span>
        )}
      </div>

      <div className="studio-wb-topbar-center">
        <button
          type="button"
          className="studio-wb-back"
          title={saveStatus === 'dirty' || saveStatus === 'error' ? t('保存草稿') : undefined}
          onClick={() => { if (saveStatus === 'dirty' || saveStatus === 'error') onSaveNow() }}
        >
          <span className="studio-wb-save-pill">
            <span className={`studio-wb-dot ${statusDot}`} />
            <span>{statusText}</span>
            <span className="ac-mono">· V{draft.revision}</span>
          </span>
        </button>
        <span className="studio-wb-divider" aria-hidden="true" />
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
      </div>

      <div className="studio-wb-topbar-right">
        <button
          type="button"
          className="studio-wb-icon-btn studio-wb-icon-btn--bordered"
          aria-label={theme === 'dark' ? t('切换到亮色模式') : t('切换到暗色模式')}
          title={theme === 'dark' ? t('切换到亮色模式') : t('切换到暗色模式')}
          onClick={toggleTheme}
        >
          {theme === 'dark' ? <SunIcon /> : <MoonIcon />}
        </button>
        <Btn size="sm" variant="text" disabled={!!busy} onClick={onDuplicate}>
          {t('另存为新版本')}
        </Btn>
        <Btn size="sm" variant={exportCta ? 'cta' : undefined} disabled={!!busy} onClick={onExport}>
          {exportLabel}
        </Btn>
        {canPublish && onPublish && (
          <Btn size="sm" variant="cta" onClick={onPublish}>
            {t('发布')}
          </Btn>
        )}
      </div>
    </header>
  )
}
