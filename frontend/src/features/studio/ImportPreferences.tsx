import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Select, Switch } from 'antd'
import i18n, { t } from '../../i18n'
import { acToast, Row, Segmented } from '../../ui'
import { useFlag } from '../../analytics/flags'
import { settingsApi } from '../../services/api'
import { AutoMotionMode, ImportOptions, goalLabels } from './types'
import { useOutputLanguages } from './outputLanguages'

function normalizeAutoMotionMode(raw: unknown): AutoMotionMode {
  return raw === 'top1' || raw === 'all' || raw === 'off' ? raw : 'top1'
}

/** Optional production preferences as setting rows; every field defaults to "let AI match". */
export default function ImportPreferences({value, onChange, hideGoal=false, bilingualSrtDetected=false}: {value: ImportOptions; onChange: (value: ImportOptions) => void; hideGoal?:boolean; bilingualSrtDetected?: boolean}) {
  useTranslation()
  const outputLanguages = useOutputLanguages(i18n.language)
  const autoMotionFlagOn = useFlag('studio_automotion_beta_v1') !== false
  const [autoMotionMode, setAutoMotionMode] = useState<AutoMotionMode>(() => normalizeAutoMotionMode(value.auto_motion_mode))
  const [savingAutoMotion, setSavingAutoMotion] = useState(false)
  const patch = (changes: Partial<ImportOptions>) => onChange({...value, ui_locale: value.ui_locale || i18n.language, ...changes})

  useEffect(() => {
    if (value.auto_motion_mode) {
      setAutoMotionMode(normalizeAutoMotionMode(value.auto_motion_mode))
    }
  }, [value.auto_motion_mode])

  useEffect(() => {
    if (typeof settingsApi?.getAutoMotion !== 'function') return
    let alive = true
    void settingsApi.getAutoMotion()
      .then(res => {
        if (!alive) return
        const mode = normalizeAutoMotionMode(res?.auto_motion_mode)
        setAutoMotionMode(mode)
      })
      .catch(() => {
        // Older backends without /settings/automotion gracefully keep default 'top1'.
      })
    return () => { alive = false }
  }, [])

  const handleAutoMotionChange = async (next: AutoMotionMode) => {
    setAutoMotionMode(next)
    patch({ auto_motion_mode: next })
    if (typeof settingsApi?.setAutoMotion !== 'function') return
    setSavingAutoMotion(true)
    try {
      const saved = await settingsApi.setAutoMotion(next)
      const confirmed = normalizeAutoMotionMode(saved?.auto_motion_mode ?? next)
      setAutoMotionMode(confirmed)
      if (typeof acToast?.success === 'function') {
        acToast.success(t('automotion.mode.saved'))
      }
    } catch {
      // Gracefully keep local selection if backend endpoint is unavailable (e.g. older backend).
    } finally {
      setSavingAutoMotion(false)
    }
  }

  // Older plans can carry an exact target (e.g. 18s) between the preset durations.
  const durations = [...new Set([15, 30, 60, 90, 120, ...(value.duration ? [value.duration] : [])])].sort((a, b) => a - b)
  const languageOptions = [
    { value: 'source', label: t("沿用素材语言（推荐）") },
    ...outputLanguages.map(l => ({ value: l.code, label: l.native_name })),
  ]
  const showBilingual = value.language !== 'source' || bilingualSrtDetected || value.subtitle_mode === 'bilingual'
  const autoMotionHint = autoMotionMode === 'all'
    ? t('automotion.mode.hint_all')
    : autoMotionMode === 'off'
      ? t('automotion.mode.hint_off')
      : t('automotion.mode.hint_top1')
  return <div className="ac-rows studio-preferences">
    {!hideGoal&&<Row label={t("制作方式")}>
      <Select aria-label={t("制作方式")} size="small" style={{width:180}} value={value.goal} options={Object.entries(goalLabels).map(([key,label])=>({value:key,label:t(label)}))} onChange={goal=>patch({goal:goal as ImportOptions['goal']})} />
    </Row>}
    <Row label={t("文字语言")}>
      <Select
        aria-label={t("文字语言")}
        size="small"
        style={{width:180}}
        showSearch
        optionFilterProp="label"
        value={value.language}
        options={languageOptions}
        onChange={language => {
          const nextLang = language as ImportOptions['language']
          patch({
            language: nextLang,
            ...(nextLang === 'source' && !bilingualSrtDetected ? { subtitle_mode: 'single' } : {}),
          })
        }}
      />
    </Row>
    {showBilingual && (
      <Row label={t('studio.subtitle_mode.keep_original')}>
        <Switch
          size="small"
          aria-label={t('studio.subtitle_mode.keep_original')}
          checked={value.subtitle_mode === 'bilingual'}
          onChange={checked => patch({ subtitle_mode: checked ? 'bilingual' : 'single' })}
        />
      </Row>
    )}
    <Row label={t("每条期望时长")} hint={value.goal==='content'?t("内容切片按完整语义选段，具体起止可在编辑器调整。"):undefined}>
      <Select aria-label={t("每条期望时长")} size="small" style={{width:180}} value={value.duration ?? ''} options={[{value:'',label:t("AI 根据内容匹配")},...durations.map(n=>({value:n,label:t('约 {{seconds}} 秒', { seconds: n })}))]} onChange={duration=>patch({duration:duration===''?null:Number(duration)})} />
    </Row>
    <Row label={t("画幅")}>
      <Select aria-label={t("画幅")} size="small" style={{width:180}} value={value.aspect ?? ''} options={[{value:'',label:t("AI 根据内容匹配")},{value:'original',label:t("保持原画幅")},{value:'portrait',label:t("9:16 竖屏")},{value:'landscape',label:t("16:9 横屏")}]} onChange={aspect=>patch({aspect:(aspect || null) as ImportOptions['aspect']})} />
    </Row>
    {autoMotionFlagOn && (
      <Row
        label={<span style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>{t('automotion.mode.title')}<span className="studio-automotion-pill">{t('automotion.beta.badge')}</span></span>}
        hint={autoMotionHint}
      >
        <div data-testid="automotion-mode-segmented">
          <Segmented
            size="sm"
            ariaLabel={t('automotion.mode.title')}
            value={autoMotionMode}
            disabled={savingAutoMotion}
            onChange={next => void handleAutoMotionChange(next)}
            options={[
              { value: 'top1', label: t('automotion.mode.top1') },
              { value: 'all', label: t('automotion.mode.all') },
              { value: 'off', label: t('automotion.mode.off') },
            ]}
          />
        </div>
      </Row>
    )}
  </div>
}
