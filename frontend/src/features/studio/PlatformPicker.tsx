import { useEffect, useState } from 'react'
import { t } from '../../i18n'
import { studioApi } from './api'
import { platformLabel } from './platformLabel'
import { PLATFORM_STRATEGIES_FALLBACK } from './platformRegistry'
import type { PlatformStrategySummary } from './types'

const fallback: PlatformStrategySummary[] = PLATFORM_STRATEGIES_FALLBACK

function summary(strategy: PlatformStrategySummary): string {
  if (strategy.id === 'original') return t('保留原画幅')
  if (strategy.duration_policy === 'long') return t('完整横版内容')
  if (strategy.duration_policy === 'short') return t('短视频')
  return t('自适应成片')
}

export default function PlatformPicker({ value, onChange, disabled = false, includeOriginal = false, existing = [], legend, hint }: {
  value: string[]
  onChange: (next: string[]) => void
  disabled?: boolean
  includeOriginal?: boolean
  existing?: string[]
  legend?: string
  hint?: string
}) {
  const [strategies, setStrategies] = useState<PlatformStrategySummary[]>(fallback)
  useEffect(() => {
    let active = true
    void studioApi.platformStrategies().then(data => { if (active && data.strategies.length) setStrategies(data.strategies) }).catch(() => undefined)
    return () => { active = false }
  }, [])
  const toggle = (id: string) => {
    if (disabled) return
    const selected = value.includes(id)
    const next = selected ? value.filter(item => item !== id) : [...value, id]
    onChange(next.length ? next : [id])
  }
  const existingSet = new Set(existing)
  return <fieldset className="studio-platform-picker" disabled={disabled}>
    <legend>{legend || t('准备发布到哪里？')}</legend>
    <p className="studio-muted">{hint || t('默认选一个平台；多选时会复用同一次内容分析。')}</p>
    <div className="studio-platform-options">
      {strategies.filter(strategy => includeOriginal || strategy.id !== 'original').map(strategy => {
        const selected = value.includes(strategy.id)
        const generated = existingSet.has(strategy.id)
        return <button type="button" key={strategy.id} className={`studio-platform-option${selected ? ' is-selected' : ''}`} aria-pressed={selected} onClick={() => toggle(strategy.id)}>
          <b>{platformLabel(strategy.id)}</b><span>{generated ? `${summary(strategy)} · ${t('已生成')}` : summary(strategy)}</span>
        </button>
      })}
    </div>
  </fieldset>
}
