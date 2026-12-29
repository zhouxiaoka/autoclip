import { useEffect, useRef } from 'react'
import { getLocale, t } from '../../i18n'
import { trackTemplateOverride, trackTemplatePickerShown } from '../../analytics/studio'
import { telemetryId } from '../../analytics/workflow'
import EditingStylePicker from './EditingStylePicker'
import { HTML_TEMPLATE_CHOICES, chosenTemplate, isBuiltinTemplate, templateImportFields, type BuiltinTemplateChoice, type HtmlTemplateChoice } from './editingStyle'
import { resolveLocalizedCopy, templateSupportsAspect, useTemplateCatalog, type TemplateAspect } from './templateCatalogClient'

export { HTML_TEMPLATE_CHOICES, chosenTemplate, templateImportFields }
export type { HtmlTemplateChoice }

const COPY: Record<BuiltinTemplateChoice, { name: string; hint: string }> = {
  editorial: { name: 'editing_style.editorial.name', hint: 'editing_style.editorial.desc' },
  street: { name: 'editing_style.street.name', hint: 'editing_style.street.desc' },
  news: { name: 'editing_style.news.name', hint: 'editing_style.news.desc' },
  cinema: { name: 'editing_style.cinema.name', hint: 'editing_style.cinema.desc' },
  classic: { name: 'editing_style.classic.name', hint: 'editing_style.classic.desc' },
}

export default function TemplatePicker({
  value, disabled, onChange, visual = false, sourceKey = null, url, file, sourceKind = 'none', hideLegend = false, aspect,
}: {
  value: string | undefined
  disabled?: boolean
  onChange: (next: HtmlTemplateChoice) => void
  visual?: boolean
  sourceKey?: string | null
  url?: string
  file?: File | null
  sourceKind?: 'link' | 'file' | 'none'
  hideLegend?: boolean
  aspect?: TemplateAspect
}) {
  const shown = useRef(false)
  const { installed: rawInstalled } = useTemplateCatalog()
  const installed = aspect ? rawInstalled.filter(item => templateSupportsAspect(item, aspect)) : rawInstalled
  useEffect(() => {
    if (visual || shown.current) return
    shown.current = true
    trackTemplatePickerShown({ recommended: 'editorial', reason_code: 'default', flag_variant: 'text', source_kind: sourceKind, latency_ms: 0 })
  }, [visual, sourceKind])
  if (visual) {
    return <EditingStylePicker value={value} disabled={disabled} onChange={onChange} sourceKey={sourceKey} url={url} file={file} hideLegend={hideLegend} aspect={aspect} />
  }
  const current = chosenTemplate(value)
  const locale = getLocale()
  const choose = (next: HtmlTemplateChoice) => {
    if (disabled || next === current) return
    trackTemplateOverride({ from_template: current, to_template: next, stage: 'pre_import', input: 'mouse', flow_id: telemetryId() })
    onChange(next)
  }
  return <fieldset className="studio-template-picker">
    <legend className={hideLegend ? 'studio-sr' : undefined}>{t('editing_style.title')}</legend>
    <p className="studio-muted">{t('editing_style.text_hint')}</p>
    <div className="studio-template-options">
      {installed.map(item => {
        const id = item.id
        const label = isBuiltinTemplate(id) ? t(COPY[id].name) : resolveLocalizedCopy(item.name, locale, id)
        const hint = isBuiltinTemplate(id) ? t(COPY[id].hint) : resolveLocalizedCopy(item.desc, locale, '')
        return <button type="button" key={id} className={id === current ? 'studio-template-option is-selected' : 'studio-template-option'} aria-pressed={id === current} disabled={disabled} onClick={() => choose(id)}>
          <b>{label}</b>
          <span>{hint}</span>
        </button>
      })}
    </div>
  </fieldset>
}
