import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Btn, Dialog } from '../../ui'
import ImportPreferences from './ImportPreferences'
import PlatformPicker from './PlatformPicker'
import { errorText, studioApi } from './api'
import { useOutputLanguages } from './outputLanguages'
import { defaultImportOptions, type ImportPlan, type ImportOptions } from './types'

const LANDSCAPE_REMAKE_PLATFORMS = new Set(['bilibili', 'youtube_long', 'x', 'linkedin', 'original'])

function readSavedLandscapeTemplate(): string | undefined {
  try {
    if (typeof localStorage === 'undefined') return undefined
    const raw = (localStorage.getItem('autoclip.template.landscape.v1') || '').trim()
    return raw && (raw === 'classic' || /^[a-z][a-z0-9_-]{1,63}$/.test(raw)) ? raw : undefined
  } catch {
    return undefined
  }
}

interface Props {
  projectId: string
  plan?: ImportPlan
  remake?: boolean
  initialPlatforms?: string[]
  existingPlatforms?: string[]
  onClose: () => void
  onSubmitted: () => void
}

export default function PlanEditDialog({ projectId, plan, remake, initialPlatforms, existingPlatforms, onClose, onSubmitted }: Props) {
  const { t, i18n } = useTranslation()
  const uiLocale = i18n?.language
  const outputLanguages = useOutputLanguages(uiLocale)
  const [platforms, setPlatforms] = useState<string[]>(() => {
    if (initialPlatforms?.length) return initialPlatforms
    if (existingPlatforms?.length) return existingPlatforms
    if (plan?.overrides?.platforms?.length) return plan.overrides.platforms
    return ['douyin']
  })
  const [value, setValue] = useState<ImportOptions>(() => {
    const previous = plan?.confirmed_preferences
    const firstGoal = plan?.selected_goals?.[0]
    return {
      ...defaultImportOptions,
      ...(remake && plan?.preferences),
      ...plan?.overrides,
      ...(remake && previous),
      ...(remake && firstGoal && plan?.goal_preferences?.[firstGoal]),
    }
  })
  const [initiallyBilingual] = useState(() => value.subtitle_mode === 'bilingual')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function submit() {
    if (busy) return
    setBusy(true)
    setError('')
    try {
      if (remake) {
        const hasLandscapePlatform = platforms.some(p => LANDSCAPE_REMAKE_PLATFORMS.has(p))
        const landscapeTemplate = value.landscape_template || (hasLandscapePlatform ? readSavedLandscapeTemplate() : undefined)
        await studioApi.correctPlan(projectId, {
          ...value,
          ...(landscapeTemplate ? { landscape_template: landscapeTemplate } : {}),
          ...(value.ui_locale || uiLocale ? { ui_locale: value.ui_locale || uiLocale } : {}),
          goal: 'auto',
          aspect: null,
          platforms,
          auto_start: true,
        })
      } else {
        await studioApi.correctPlan(projectId, { ...value, ...(value.ui_locale || uiLocale ? { ui_locale: value.ui_locale || uiLocale } : {}), auto_start: false })
      }
      onSubmitted()
    } catch (err) {
      setError(errorText(err))
      setBusy(false)
    }
  }

  return <Dialog open title={remake ? t('重做') : t('调整制作方案')}
    description={remake ? t('用当前素材生成新版本，已有成片会保留。') : t('新方案由你确认后开始制作。已有草稿和导出会保留。')}
    onClose={() => { if (!busy) onClose() }}
    footer={<><Btn disabled={busy} onClick={onClose}>{t('取消')}</Btn><Btn variant="cta" loading={busy} onClick={submit}>{remake ? t('开始重做') : t('生成新方案')}</Btn></>}>
    {remake ? <>
      <PlatformPicker value={platforms} onChange={setPlatforms} disabled={busy} includeOriginal existing={existingPlatforms}
        legend={t('选择目标平台')} hint={t('可重新生成已有平台，或增选其他平台与原画幅。')} />
      <details className="studio-details">
        <summary>{t('更多选项（可选）')}</summary>
        <label className="studio-field">{t('文字语言')}
          <select aria-label={t('文字语言')} disabled={busy} value={value.language}
            onChange={e => {
              const nextLang = e.target.value as ImportOptions['language']
              setValue({ ...value, language: nextLang, ...(nextLang === 'source' && !initiallyBilingual ? { subtitle_mode: 'single' } : {}) })
            }}>
            <option value="source">{t('沿用素材语言（推荐）')}</option>
            {outputLanguages.map(l => <option key={l.code} value={l.code}>{l.native_name}</option>)}
          </select>
        </label>
        {(value.language !== 'source' || initiallyBilingual || value.subtitle_mode === 'bilingual') && (
          <label className="studio-field" style={{ flexDirection: 'row', alignItems: 'center', gap: 8 }}>
            <input
              type="checkbox"
              disabled={busy}
              checked={value.subtitle_mode === 'bilingual'}
              onChange={e => setValue({ ...value, subtitle_mode: e.target.checked ? 'bilingual' : 'single' })}
            />
            <span>{t('studio.subtitle_mode.keep_original')}</span>
          </label>
        )}
        <label className="studio-field">{t('补充要求')}
          <input value={value.instruction} maxLength={1000} onChange={e => setValue({ ...value, instruction: e.target.value })} />
        </label>
      </details>
    </> : <>
      <ImportPreferences value={value} onChange={setValue} />
      <label className="studio-field">{t('补充要求')}
        <input value={value.instruction} maxLength={1000} onChange={e => setValue({ ...value, instruction: e.target.value })} />
      </label>
    </>}
    {error && <p role="alert" className="studio-error">{t(error)}</p>}
  </Dialog>
}
