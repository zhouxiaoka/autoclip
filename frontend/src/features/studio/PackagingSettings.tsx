import { Switch } from 'antd'
import { t } from '../../i18n'
import { Row, Segmented } from '../../ui'
import { packagingLabel, packagingFallbackHint } from './packagingLabel'
import type { Draft, Packaging } from './types'
import { effectiveSubtitles } from './subtitleState'

const TITLE_MAX: Partial<Record<Packaging['audience_language'], number>> = {
  zh: 12, 'zh-Hant': 12, en: 36, ja: 16, fa: 36, ko: 20, th: 28, hi: 32,
}
const STYLES: Record<Packaging['template'], { value: NonNullable<Packaging['style']>; label: string }[]> = {
  interview_zh: [{ value: 'classic', label: '经典' }, { value: 'boxed', label: '字幕条' }, { value: 'spotlight', label: '聚焦' }],
  podcast_en: [{ value: 'pop', label: '跳字' }, { value: 'boxed', label: '字幕条' }, { value: 'cinematic', label: '电影感' }],
}

/**
 * Editing for automatic template packaging. This release only allows the two title lines and
 * the editor tags switch; captions, nameplates and tags themselves come from the template.
 */
export default function PackagingSettings({ draft, patch }: { draft: Draft; patch: (changes: Partial<Draft>) => void }) {
  const packaging = draft.packaging
  if (!packaging) return null
  const fallbackHint = packagingFallbackHint(packaging, [], effectiveSubtitles(draft))
  const max = TITLE_MAX[packaging.audience_language] ?? 36
  const lines = [packaging.title_lines[0] ?? '', packaging.title_lines[1] ?? '']
  const update = (changes: Partial<Packaging>) => {
    if (changes.captions_enabled !== undefined) {
      patch({
        subtitles: changes.captions_enabled,
        packaging: {
          ...packaging,
          ...changes,
          ...(changes.captions_enabled === true ? { burned_captions: false } : {}),
        },
      })
      return
    }
    patch({ packaging: { ...packaging, ...changes } })
  }
  const setLine = (index: number, value: string) => {
    const next = [...lines]
    next[index] = value.slice(0, max)
    // Lines stay in place while typing (saving drops empty ones); only an empty second line is dropped.
    update({ title_lines: next[1].trim() ? next : [next[0]] })
  }
  const styleOptions = STYLES[packaging.template as keyof typeof STYLES]
  return <>
    <Row stack label={t('模板')} hint={t('字幕、名牌和版式由模板按发布平台自动生成。')}>
      <span className="studio-muted">{packagingLabel(packaging)}{fallbackHint ? ` · ${fallbackHint}` : ''}</span>
    </Row>
    {styleOptions && styleOptions.length > 0 && <Row stack label={t('样式')} hint={t('改变字幕与动效的风格，版式和配色保持一致。')}>
      <Segmented size="sm" ariaLabel={t('样式')} value={packaging.style ?? styleOptions[0].value}
        options={styleOptions.map(option => ({ value: option.value, label: t(option.label) }))}
        onChange={value => update({ style: value as Packaging['style'] })} />
    </Row>}
    <Row stack label={t('标题')} hint={packaging.template === 'interview_zh' ? t('整条视频顶部显示，第二行为强调色。') : t('开头约 3 秒显示。')}>
      {lines.map((line, index) => <input key={index} className="ac-input" aria-label={t('标题第 {{n}} 行', { n: index + 1 })} maxLength={max}
        value={line} placeholder={index === 0 ? t('第一行') : t('第二行（可选）')} onChange={e => setLine(index, e.target.value)} />)}
    </Row>
    <Row label={t('字幕')} hint={t('关闭后成片不压字幕，标题和名牌保留。')}>
      <Switch size="small" checked={packaging.captions_enabled !== false} onChange={checked => update({ captions_enabled: checked })} aria-label={t('字幕')} />
    </Row>
    <Row label={t('画面标题/片头')} hint={t('关闭后隐藏画面中的片头标题卡与顶部大标题。')}>
      <Switch size="small" checked={packaging.title_enabled !== false} onChange={checked => update({ title_enabled: checked })} aria-label={t('画面标题/片头')} />
    </Row>
    {(Boolean(packaging.issue) || packaging.issue_enabled === false || (packaging.template as string) === 'editorial') && <Row label={t('原频道/出处')} hint={t('关闭后隐藏画面中的原频道名与出处标注。')}>
      <Switch size="small" checked={packaging.issue_enabled !== false} onChange={checked => update({ issue_enabled: checked })} aria-label={t('原频道/出处')} />
    </Row>}
    {packaging.template === 'interview_zh' && <Row label={t('评论标签')} hint={t('在关键句出现的编辑点评。')}>
      <Switch size="small" checked={packaging.tags_enabled} disabled={!packaging.tags.length} onChange={checked => update({ tags_enabled: checked })} aria-label={t('评论标签')} />
    </Row>}
  </>
}
