import { t } from '../../i18n'
import { exportStylePackUrl, updateTemplateVars, type TemplateCatalogItem } from './templateCatalogClient'

interface EditingStyleVarsBarProps {
  item: TemplateCatalogItem | undefined
  brandKit: { accent_color: string; font_scale: string } | null
  onSaveBrandKit: (accentColor: string, fontScale: string) => void
  onUninstall: (id: string) => Promise<void>
  onOpenShare?: (item: TemplateCatalogItem) => void
}

export default function EditingStyleVarsBar({
  item,
  brandKit,
  onSaveBrandKit,
  onUninstall,
  onOpenShare,
}: EditingStyleVarsBarProps) {
  const vars = item?.variables || []
  if (!item) return null
  const cur = item.user_vars || {}
  const accent = String(cur.accent_color || vars.find(v => v.key === 'accent_color')?.default || '#FFE548').toUpperCase()
  const fontScale = String(cur.font_scale || vars.find(v => v.key === 'font_scale')?.default || 'M')
  const depthVal = Boolean(cur.depth_enabled ?? vars.find(v => v.key === 'depth_enabled')?.default ?? false)

  return (
    <div className="ac-clone-var-cell" style={{ marginTop: 10, padding: '8px 14px', flexWrap: 'wrap', gap: 14 }}>
      {vars.some(v => v.key === 'accent_color') ? (
        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          <span>{t('editing_style.clone.accent')}</span>
          <div className="ac-clone-swatches">
            {(['#FFE548', '#34D399', '#2D6BFF', '#FF4D4F'] as const).map(hex => (
              <button
                key={hex}
                type="button"
                className={`ac-clone-sw${accent === hex ? ' is-on' : ''}`}
                style={{ background: hex }}
                onClick={() => void updateTemplateVars(item.id, { ...cur, accent_color: hex })}
              />
            ))}
          </div>
        </div>
      ) : null}
      {vars.some(v => v.key === 'font_scale') ? (
        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          <span>{t('editing_style.clone.font_size')}</span>
          <div className="ac-clone-seg">
            {(['S', 'M', 'L'] as const).map(sz => (
              <button
                key={sz}
                type="button"
                className={fontScale === sz ? 'is-on' : ''}
                onClick={() => void updateTemplateVars(item.id, { ...cur, font_scale: sz })}
              >
                {sz}
              </button>
            ))}
          </div>
        </div>
      ) : null}
      {vars.some(v => v.key === 'depth_enabled') ? (
        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          <span>{t('editing_style.clone.depth')}</span>
          <button
            type="button"
            className={`ac-clone-toggle${depthVal ? ' is-on' : ''}`}
            onClick={() => void updateTemplateVars(item.id, { ...cur, depth_enabled: !depthVal })}
          />
        </div>
      ) : null}
      {vars.some(v => v.key === 'accent_color') ? (
        <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
          {brandKit && (brandKit.accent_color !== accent || brandKit.font_scale !== fontScale) ? (
            <button
              type="button"
              className="ac-clone-pill"
              style={{ height: 26, fontSize: 11.5 }}
              onClick={() => void updateTemplateVars(item.id, { ...cur, accent_color: brandKit.accent_color, font_scale: brandKit.font_scale })}
            >
              {t('editing_style.brand_kit_apply')}
            </button>
          ) : null}
          <button
            type="button"
            className="ac-clone-pill"
            style={{ height: 26, fontSize: 11.5 }}
            onClick={() => onSaveBrandKit(accent, fontScale)}
          >
            {t('editing_style.brand_kit_save')}
          </button>
        </div>
      ) : null}
      <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginLeft: 'auto' }}>
        {onOpenShare ? (
          <button
            type="button"
            className="ac-clone-pill"
            style={{ height: 26, fontSize: 11.5 }}
            onClick={() => onOpenShare(item)}
            data-testid="style-open-share-btn"
          >
            {t('style_share.open_btn')}
          </button>
        ) : null}
        <a className="ac-clone-pill" style={{ height: 26, fontSize: 11.5, textDecoration: 'none' }} href={exportStylePackUrl(item.id)} download={`${item.id}.autoclip-style.zip`}>
          {t('editing_style.export_pack')}
        </a>
        {item.source === 'installed' && item.removable ? (
          <button
            type="button"
            className="ac-clone-pill"
            style={{ height: 26, fontSize: 11.5 }}
            onClick={() => void onUninstall(item.id)}
          >
            {t('editing_style.uninstall')}
          </button>
        ) : null}
      </div>
    </div>
  )
}
