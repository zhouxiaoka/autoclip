import { useEffect, useId, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import i18n, { t } from '../../i18n'
import { PlatformConnectorsDialog } from '../../publish/PlatformConnectors'
import { PlatformLogo } from '../../publish/PlatformLogo'
import { connectorsApi, onConnectorsChanged } from '../../publish/connectorsApi'
import { studioApi } from './api'
import { platformLabel } from './platformLabel'
import {
  PLATFORM_STRATEGIES_FALLBACK,
  isZhLocale,
  splitPlatformsForPicker,
} from './platformRegistry'
import type { PlatformStrategySummary } from './types'

const fallback: PlatformStrategySummary[] = PLATFORM_STRATEGIES_FALLBACK

function summary(strategy: PlatformStrategySummary): string {
  if (strategy.id === 'original') return t('保留原画幅')
  if (strategy.duration_policy === 'long') return t('完整横版内容')
  if (strategy.duration_policy === 'short') return t('短视频')
  return t('自适应成片')
}

export default function PlatformPicker({
  value,
  onChange,
  disabled = false,
  includeOriginal = false,
  existing = [],
  legend,
  hint,
  showConnectors = true,
  hideLegend = false,
}: {
  value: string[]
  onChange: (next: string[]) => void
  disabled?: boolean
  includeOriginal?: boolean
  existing?: string[]
  legend?: string
  hint?: string
  showConnectors?: boolean
  hideLegend?: boolean
}) {
  useTranslation()
  const legendId = useId()
  const [strategies, setStrategies] = useState<PlatformStrategySummary[]>(fallback)
  const [connectorsOpen, setConnectorsOpen] = useState(false)
  const [connectedCount, setConnectedCount] = useState(0)
  const [connectedStrategies, setConnectedStrategies] = useState<Set<string>>(() => new Set())

  useEffect(() => {
    let active = true
    void studioApi.platformStrategies().then(data => {
      if (active && data.strategies.length) setStrategies(data.strategies)
    }).catch(() => undefined)
    return () => { active = false }
  }, [])

  useEffect(() => {
    if (!showConnectors) return
    let active = true
    const loadConnectors = () => {
      void connectorsApi.getOverview(true).then(data => {
        if (!active) return
        setConnectedCount(data.connected_count || 0)
        setConnectedStrategies(new Set(data.connected_strategy_ids || []))
      }).catch(() => undefined)
    }
    loadConnectors()
    const off = onConnectorsChanged(loadConnectors)
    return () => { active = false; off() }
  }, [showConnectors])

  const zh = isZhLocale(i18n?.language)
  const { primary, more } = useMemo(
    () => splitPlatformsForPicker(strategies, zh, includeOriginal),
    [strategies, zh, includeOriginal],
  )
  const moreIdSet = useMemo(() => new Set(more.map(item => item.id)), [more])
  const hasFoldedSelection = value.some(id => moreIdSet.has(id))
  const [expanded, setExpanded] = useState(() => hasFoldedSelection)

  useEffect(() => {
    if (hasFoldedSelection) setExpanded(true)
  }, [hasFoldedSelection])

  const visibleStrategies = expanded ? [...primary, ...more] : primary

  const toggle = (id: string) => {
    if (disabled) return
    const selected = value.includes(id)
    const next = selected ? value.filter(item => item !== id) : [...value, id]
    onChange(next.length ? next : [id])
  }
  const existingSet = new Set(existing)

  return (
    <>
      <fieldset className="studio-platform-picker" aria-labelledby={legendId}>
        <div className={`studio-platform-head${hideLegend ? ' is-no-legend' : ''}`}>
          <span id={legendId} className={hideLegend ? 'studio-sr' : 'studio-platform-legend'}>{legend || t('准备发布到哪里？')}</span>
          {hideLegend && <p className="studio-muted" style={{ margin: 0 }}>{hint || t('默认选一个平台；多选时会复用同一次内容分析。')}</p>}
          {showConnectors && (
            <button
              type="button"
              className={`studio-connectors-trigger${connectedCount > 0 ? ' has-connected' : ''}`}
              onClick={() => setConnectorsOpen(true)}
            >
              <i className={`ac-dot ${connectedCount > 0 ? 'ac-dot--ok' : 'ac-dot--muted'}`} aria-hidden />
              <span>
                {connectedCount > 0
                  ? t('publish.connectors.trigger_connected', { count: connectedCount })
                  : t('publish.connectors.trigger')}
              </span>
            </button>
          )}
        </div>
        {!hideLegend && <p className="studio-muted">{hint || t('默认选一个平台；多选时会复用同一次内容分析。')}</p>}
        <div className="studio-platform-groups">
          {(['landscape', 'portrait', 'original'] as const).map(groupAspect => {
            const groupItems = visibleStrategies.filter(s =>
              groupAspect === 'original' ? s.id === 'original' : (s.id !== 'original' && s.aspect === groupAspect),
            )
            if (!groupItems.length) return null
            const groupLabel = groupAspect === 'landscape'
              ? t('studio.platforms.group_landscape')
              : groupAspect === 'portrait'
                ? t('studio.platforms.group_portrait')
                : t('保留原画幅')
            return (
              <div key={groupAspect} className="studio-platform-group" data-testid={`platform-group-${groupAspect}`}>
                <div className="studio-platform-group-title">{groupLabel}</div>
                <div className="studio-platform-options">
                  {groupItems.map(strategy => {
                    const selected = value.includes(strategy.id)
                    const generated = existingSet.has(strategy.id)
                    const authorized = connectedStrategies.has(strategy.id)
                    return (
                      <button
                        type="button"
                        key={strategy.id}
                        disabled={disabled}
                        className={`studio-platform-option${selected ? ' is-selected' : ''}`}
                        aria-pressed={selected}
                        onClick={() => toggle(strategy.id)}
                      >
                        {authorized && (
                          <i
                            className="studio-platform-conn-dot"
                            title={t('publish.connectors.authorized_dot')}
                            aria-label={t('publish.connectors.authorized_dot')}
                          />
                        )}
                        <div className="studio-platform-option-head">
                          {strategy.id !== 'original' && <PlatformLogo platform={strategy.id} size={18} />}
                          <b>{platformLabel(strategy.id)}</b>
                        </div>
                        <span>{generated ? `${summary(strategy)} · ${t('已生成')}` : summary(strategy)}</span>
                      </button>
                    )
                  })}
                </div>
              </div>
            )
          })}
        </div>
        {more.length > 0 && (
          <div className="studio-platform-more-row">
            <button
              type="button"
              className="studio-platform-more-btn"
              aria-expanded={expanded}
              onClick={() => setExpanded(cur => !cur)}
            >
              {expanded
                ? t('publish.picker.collapse_more')
                : t('publish.picker.expand_more', { count: more.length })}
            </button>
          </div>
        )}
      </fieldset>
      {showConnectors && (
        <PlatformConnectorsDialog
          open={connectorsOpen}
          onClose={() => setConnectorsOpen(false)}
          onAuthorized={(_platform, next) => {
            if (next) {
              setConnectedCount(next.connected_count || 0)
              setConnectedStrategies(new Set(next.connected_strategy_ids || []))
            }
          }}
        />
      )}
    </>
  )
}
