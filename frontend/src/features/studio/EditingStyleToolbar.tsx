import { useRef } from 'react'
import { t } from '../../i18n'
import { categoryLabel } from './editingStyleCatalogUtils'

interface EditingStyleToolbarProps {
  sourceKey: string | null
  disabled?: boolean
  clonerEnabled: boolean
  cloneSeen: boolean
  totalCount: number
  syncing: boolean
  importing?: boolean
  remoteCount: number
  categories: string[]
  activeCategory: string
  onSelectCategory: (cat: string) => void
  onOpenClone: () => void
  onImportPack?: (file: File) => void
  onOpenGallery: () => void
  onSyncCatalog: () => void
}

export default function EditingStyleToolbar({
  sourceKey,
  disabled,
  clonerEnabled,
  cloneSeen,
  totalCount,
  syncing,
  importing = false,
  remoteCount,
  categories,
  activeCategory,
  onSelectCategory,
  onOpenClone,
  onImportPack,
  onOpenGallery,
  onSyncCatalog,
}: EditingStyleToolbarProps) {
  const packInputRef = useRef<HTMLInputElement | null>(null)
  return (
    <>
      <div className="studio-style-toolbar">
        <p className="studio-muted" style={{ margin: 0 }}>{sourceKey ? t('editing_style.lead_ready') : ''}</p>
        <div className="studio-style-toolbar-actions">
          {clonerEnabled ? (
            <button type="button" className="studio-style-all-btn ac-clone-btn-wrap" disabled={disabled} onClick={onOpenClone}>
              {t('editing_style.clone.btn')}
              <span className="ac-beta-pill">Beta</span>
              {!cloneSeen ? <span className="ac-clone-new-badge" aria-hidden="true">NEW</span> : null}
            </button>
          ) : null}
          {onImportPack ? (
            <>
              <input
                ref={packInputRef}
                type="file"
                hidden
                accept=".zip,.autoclip-style.zip,.autoclip-style"
                onChange={event => {
                  const picked = event.currentTarget.files?.[0]
                  event.currentTarget.value = ''
                  if (picked) onImportPack(picked)
                }}
              />
              <button
                type="button"
                className="studio-style-all-btn"
                disabled={disabled || importing}
                onClick={() => packInputRef.current?.click()}
                data-testid="style-import-pack-btn"
              >
                {importing ? t('editing_style.importing_pack') : t('editing_style.import_pack')}
              </button>
            </>
          ) : null}
          {totalCount > 5 ? (
            <button type="button" className="studio-style-all-btn" disabled={disabled} onClick={onOpenGallery}>
              {t('editing_style.view_all', { count: totalCount })}
            </button>
          ) : null}
          <button
            type="button"
            className={`studio-style-refresh-btn${syncing ? ' is-syncing' : ''}`}
            disabled={disabled || syncing}
            title={remoteCount > 0 ? t('editing_style.new_count', { count: remoteCount }) : t('editing_style.sync_catalog')}
            aria-label={remoteCount > 0 ? t('editing_style.new_count', { count: remoteCount }) : t('editing_style.sync_catalog')}
            onClick={onSyncCatalog}
          >
            <svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <path d="M13.5 8a5.5 5.5 0 1 1-1.35-3.6" />
              <path d="M13.5 2.5v2.9h-2.9" />
            </svg>
            {remoteCount > 0 ? <span className="studio-style-refresh-dot" aria-hidden="true" /> : null}
          </button>
        </div>
      </div>
      {categories.length > 0 ? (
        <div className="studio-style-cats" role="tablist" aria-label={t('editing_style.title')}>
          {categories.map(cat => (
            <button
              key={cat}
              type="button"
              role="tab"
              aria-selected={activeCategory === cat}
              className={`studio-style-cat-pill${activeCategory === cat ? ' is-active' : ''}`}
              disabled={disabled}
              onClick={() => onSelectCategory(cat)}
            >
              {categoryLabel(cat)}
            </button>
          ))}
        </div>
      ) : null}
    </>
  )
}
