import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { t } from '../../i18n'
import { Btn, Icon, Row, Section, SkeletonGrid, StatusDot } from '../../ui'
import api, { speechApi } from '../../services/api'
import { useModelSettings, type ModelSettingsStore } from './useModelSettings'
import { connectionReady, mainConnection, failedSelection, visionFollowLacksCapability, VISION_HINT_KEY, type SaveIssue } from './modelSettingsLogic'
import TrialRunPanel from './TrialRunPanel'
import type { Connection, ModelSettings, RoutingSummary } from './modelSettingsApi'
import ProviderFields from './ProviderFields'
import CustomRequestOptions from './CustomRequestOptions'
import ModelPicker from './ModelPicker'
import { isImageModel } from './modelKind'
import ProviderCatalog from './ProviderCatalog'
import ProviderDetail from './ProviderDetail'
import {
  catalogPreset, customConnectionId, sensevoiceAsrReady, whisperAsrReady,
  type CapabilityFilter, type LocalAsrReady,
} from './providerCatalogView'
import ModelSettingsLeaveGuard from './ModelSettingsLeaveGuard'
import DefaultModels from './DefaultModels'
import {
  analysisImageMisconfig, analysisImageMisconfigCopy, applyAnalysisImageFix,
  applyRequestedCloudTranscription, cloudTranscriptionDiscoverTargets, cloudTranscriptionSavePatch,
  cloudTranscriptionWaitExpired, CLOUD_TRANSCRIPTION_WAIT_MS,
} from './defaultModelSlots'
import { toConnection } from './customProvider'
import AddCustomProviderDialog from './AddCustomProviderDialog'
import { requestClipboardScan, takePendingSelect } from './keyGuideBus'
import { registerAutoClipboardFocusWatch } from './keyGuideWatch'
import { PROVIDERS } from './providers'
import { enabledUsageNotices } from './sponsorPromo'
import { useSponsorPromo } from './sponsorPromoWatch'
import type { UsageSlot } from './sponsorPromo'
import { useFlag } from '../../analytics/flags'

export function resolveConnectedProviderName(
  summary?: Pick<RoutingSummary, 'primary_provider' | 'primary_provider_name'> | null,
  primaryConn?: Pick<Connection, 'provider' | 'name'> | null,
): string {
  const pid = String(summary?.primary_provider || primaryConn?.provider || '').trim()
  const builtinEntry = pid && pid !== 'compatible' ? PROVIDERS[pid as keyof typeof PROVIDERS] : undefined
  if (builtinEntry?.short) return builtinEntry.short

  const rawSummaryName = String(summary?.primary_provider_name || '').trim()
  if (rawSummaryName) {
    const slugEntry = rawSummaryName.toLowerCase() !== 'compatible'
      ? PROVIDERS[rawSummaryName.toLowerCase() as keyof typeof PROVIDERS]
      : undefined
    if (slugEntry?.short) return slugEntry.short
    return rawSummaryName
  }

  if (primaryConn) {
    const connName = String(primaryConn.name || '').trim()
    if (connName) return connName
    return primaryConn.provider
  }
  return ''
}

export function useLocalAsrReady(settings: ModelSettings | null, active = true): LocalAsrReady {
  const [ready, setReady] = useState<LocalAsrReady>({})
  const hasSettings = Boolean(settings)
  const transcriptionProvider = settings?.transcription?.provider
  const transcriptionModel = settings?.transcription?.model
  useEffect(() => {
    if (!hasSettings || !active) return
    let alive = true
    const load = async () => {
      try {
        const [runtime, models] = await Promise.all([speechApi.getRuntimeStatus(), speechApi.getModels()])
        let sense: { status?: string } | null = null
        try { sense = await api.get('/sensevoice/status') } catch { sense = null }
        if (!alive) return
        const selected = transcriptionProvider === 'whisper_local' ? (transcriptionModel || 'base') : 'base'
        setReady({
          whisper: whisperAsrReady(runtime, models, selected),
          sensevoice: sensevoiceAsrReady(sense),
          whisperModels: Array.isArray(models) ? models : undefined,
        })
      } catch { /* keep last known readiness */ }
    }
    void load()
    const timer = window.setInterval(() => void load(), 15000)
    return () => { alive = false; window.clearInterval(timer) }
  }, [active, hasSettings, transcriptionProvider, transcriptionModel])
  return ready
}

const ANCHORS: Record<string, string> = {
  model: 'ai-defaults', analysis: 'ai-defaults-analysis', vision: 'ai-defaults-vision',
  speech: 'ai-defaults-transcription', cover: 'ai-defaults-cover',
}
const issueAnchor = (issue: SaveIssue) => (
  `ai-defaults-${issue.role}`
)

function CustomGatewayRepair({ connection, m, onBack }: { connection: Connection; m: ModelSettingsStore; onBack: () => void }) {
  const { settings, lists, busy, listErrors } = m
  if (!settings) return null
  const main = mainConnection(settings)
  const isAnalysis = main?.id === connection.id
  const list = lists[connection.id]
  return (
    <div className="ac-provider-detail" data-provider-id="compatible" data-connect-kind="compatible">
      <button type="button" className="ac-back" onClick={onBack}>
        <Icon.Back />{t('settings.providers.back')}
      </button>
      <h3 className="ac-model-section-title">{connection.name || t('自定义 OpenAI 兼容接口')}</h3>
      <p className="ac-note">{t('settings.providers.repair_custom_hint')}</p>
      <ProviderFields
        connection={connection}
        placement="settings_model"
        keyHint={m.keyHints[connection.id]}
        onChoose={p => m.chooseProvider('analysis', p)}
        onEdit={patch => m.editConnection(connection, patch)}
      />
      <CustomRequestOptions value={connection} onEdit={patch => m.editConnection(connection, patch)} />
      <p className="ac-note">{t('自动匹配剪辑、画面理解、转写和封面模型。有云端转写时，音频会发送给这家服务商。')}</p>
      <Btn variant="cta" size="sm" onClick={() => void m.configureProvider(connection)}>{t('一键配置模型')}</Btn>
      {isAnalysis && settings.analysis
        ? <Row wide label={t('settings.providers.using_for_analysis')} hint={t('已为你选好推荐模型，可随时更换。')}>
            <ModelPicker
              role="analysis"
              model={settings.analysis.model || ''}
              capability={settings.analysis.capability}
              connection={connection}
              list={list}
              busy={!!busy[connection.id]}
              listError={listErrors[connection.id]}
              mode={settings.analysis_mode}
              invalid={isImageModel(settings.analysis.model)}
              onChange={value => m.update({ analysis: { connection_id: connection.id, model: value, capability: 'auto', model_source: 'user' } })}
              onCapability={capability => settings.analysis && m.update({ analysis: { ...settings.analysis, capability } })}
              onRefresh={() => void m.discover(connection, true)}
              actions={(
                <span style={{ display: 'inline-flex', gap: 6, alignItems: 'center' }}>
                  <Btn variant="text" size="sm" disabled={!settings.analysis.model} loading={m.testing && m.testingKind === 'quick'} onClick={() => void m.test('analysis', 'quick')}>{t('快速测试')}</Btn>
                  <Btn variant="text" size="sm" disabled={!settings.analysis.model} loading={m.testing && m.testingKind === 'trial'} onClick={() => void m.test('analysis', 'trial')}>{t('试跑一段')}</Btn>
                  {m.testing && m.testingKind === 'trial' && (
                    <Btn variant="text" size="sm" onClick={() => m.cancelTrial()}>{t('取消试跑')}</Btn>
                  )}
                </span>
              )}
            />
            <p className="ac-note">{t('settings.providers.test_cost')}</p>
            {(() => {
              const fix = analysisImageMisconfig(settings)
              if (!fix) return null
              return (
                <div className="ac-note ac-note--error" role="alert" data-testid="analysis-image-misconfig">
                  <p>{analysisImageMisconfigCopy(fix.model, fix.recommend)}</p>
                  {fix.recommend && (
                    <Btn variant="text" size="sm" data-testid="analysis-image-fix" onClick={() => m.update(applyAnalysisImageFix(settings, fix))}>
                      {t('改用 {{recommend}}', { recommend: fix.recommend })}
                    </Btn>
                  )}
                </div>
              )
            })()}
            {m.testWarning?.id === connection.id && (
              <p className="ac-note" role="status">{m.testWarning.text}</p>
            )}
            <TrialRunPanel result={m.lastTrialByConnection[connection.id]} trialStatus={connection.trial_status} />
          </Row>
        : <Row label={t('settings.providers.use_for_analysis')} hint={t('settings.providers.use_for_analysis_hint')}>
            <Btn size="sm" onClick={() => m.assignAnalysisConnection(connection)}>{t('settings.providers.use_for_analysis')}</Btn>
          </Row>}
    </div>
  )
}

export default function AIModelSettings({ requestedSection, requestedProvider = '', returnToImport = false, active = true }: { requestedSection: string; requestedProvider?: string; returnToImport?: boolean; active?: boolean }) {
  const translation = useTranslation() as { i18n?: { language?: string } }
  const promo = useSponsorPromo()
  const chatgptSubscriptionEnabled = useFlag('chatgpt_subscription_v1') === true
  const language = (translation?.i18n?.language || 'zh').toLowerCase().split('-')[0]
  const m = useModelSettings('settings_model', returnToImport && requestedProvider === 'cloud')
  const { settings } = m
  const asrReady = useLocalAsrReady(settings, active)
  useEffect(() => {
    if (!active) return
    return registerAutoClipboardFocusWatch()
  }, [active])
  const [query, setQuery] = useState('')
  const [filter, setFilter] = useState<CapabilityFilter>('all')
  const [moreOpen, setMoreOpen] = useState(false)
  const [switchMenuOpen, setSwitchMenuOpen] = useState(false)
  const switchMenuRef = useRef<HTMLDivElement | null>(null)
  const [selectedId, setSelectedId] = useState<string | null>(() => catalogPreset(requestedProvider)?.id || null)

  useEffect(() => {
    if (!switchMenuOpen) return
    const onPointer = (event: MouseEvent) => {
      if (switchMenuRef.current && !switchMenuRef.current.contains(event.target as Node)) setSwitchMenuOpen(false)
    }
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setSwitchMenuOpen(false)
    }
    document.addEventListener('mousedown', onPointer)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', onPointer)
      document.removeEventListener('keydown', onKey)
    }
  }, [switchMenuOpen])
  const selected = catalogPreset(selectedId)
  const customSelected = settings?.connections.find(connection => connection.id === customConnectionId(selectedId))

  useEffect(() => {
    const preset = catalogPreset(requestedProvider)
    if (preset) setSelectedId(preset.id)
  }, [requestedProvider])
  useEffect(() => {
    const pending = takePendingSelect()
    if (pending) setSelectedId(pending)
  }, [settings])

  const cloudChoice = useRef(false)
  const cloudPending = useRef(false)
  const cloudDiscover = useRef(false)
  const cloudWaitStarted = useRef<number | null>(null)
  const [cloudTimedOut, setCloudTimedOut] = useState(false)
  const [cloudChecking, setCloudChecking] = useState(false)
  const [cloudNote, setCloudNote] = useState<{ provider: string; model: string } | null>(null)
  const lists = m.lists
  useEffect(() => {
    if (requestedProvider !== 'cloud' || !settings || cloudDiscover.current) return
    cloudDiscover.current = true
    for (const connection of cloudTranscriptionDiscoverTargets(settings)) {
      if (!lists[connection.id]) void m.discover(connection, false, 'manual')
    }
  }, [requestedProvider, settings, lists])
  useEffect(() => {
    if (!settings || cloudChoice.current) return
    const result = applyRequestedCloudTranscription(requestedProvider, settings, lists, { timedOut: cloudTimedOut })
    if (result.kind === 'idle') { setCloudChecking(false); return }
    if (result.kind === 'wait') {
      setCloudChecking(true)
      if (cloudWaitStarted.current == null) cloudWaitStarted.current = Date.now()
      const started = cloudWaitStarted.current
      if (cloudTranscriptionWaitExpired(started, Date.now())) { setCloudTimedOut(true); return }
      const timer = window.setTimeout(() => setCloudTimedOut(true), CLOUD_TRANSCRIPTION_WAIT_MS - (Date.now() - started))
      return () => window.clearTimeout(timer)
    }
    cloudChoice.current = true
    setCloudChecking(false)
    if (result.kind === 'selected') {
      const transcription = result.settings.transcription
      const note = { provider: result.providerLabel, model: result.model }
      m.update({ transcription })
      void m.save({ transcription }).then(saved => {
        if (saved.ok && !saved.validationFailed) setCloudNote(note)
      })
    } else {
      cloudPending.current = true
      setSelectedId('dashscope')
    }
  }, [requestedProvider, settings, lists, cloudTimedOut])

  const [customOpen, setCustomOpen] = useState(false)
  const revealAndScroll = (id: string, behavior?: ScrollBehavior) => {
    const el = document.getElementById(id)
    if (!el) return
    const disclosure = el.closest('details')
    if (disclosure && !disclosure.hasAttribute('open')) disclosure.setAttribute('open', '')
    el.scrollIntoView({ block: 'start', ...(behavior ? { behavior } : {}) })
  }
  useEffect(() => {
    const anchor = ANCHORS[requestedSection]
    if (!active || !settings || !anchor || selectedId) return
    const timer = window.setTimeout(() => revealAndScroll(anchor), 0)
    return () => window.clearTimeout(timer)
  }, [active, requestedSection, !!settings, selectedId])

  const openProvider = (id: string) => {
    m.setError('')
    setSelectedId(id)
    if (typeof window !== 'undefined' && typeof window.scrollTo === 'function') {
      window.scrollTo({ top: 0 })
    }
  }
  const closeProvider = () => setSelectedId(null)
  useEffect(() => {
    if (!selectedId) return
    m.setError('')
    if (typeof window !== 'undefined' && typeof window.scrollTo === 'function') {
      window.scrollTo({ top: 0 })
    }
  }, [selectedId])

  if (!settings) {
    return (
      <Section title={t('settings.providers.title')}>
        {m.error ? (
          <>
            <p className="ac-note">{m.error}</p>
            <Btn onClick={() => void m.load()}>{t('重试')}</Btn>
          </>
        ) : (
          <SkeletonGrid count={4} variant="row" ariaLabel={t('加载中…')} />
        )}
      </Section>
    )
  }
  const save = async () => {
    const patch = cloudTranscriptionSavePatch(cloudPending.current, settings, m.lists)
    if (returnToImport && requestedProvider === 'cloud' && !patch?.transcription && settings.transcription?.provider !== 'cloud') return false
    const result = await m.save(patch)
    if (result.ok && !result.validationFailed && patch?.transcription?.provider === 'cloud' && patch.transcription.model) {
      cloudPending.current = false
      const chosen = applyRequestedCloudTranscription('cloud', { ...settings, ...patch }, m.lists)
      if (chosen.kind === 'selected') setCloudNote({ provider: chosen.providerLabel, model: chosen.model })
    }
    if (result.issue) {
      revealAndScroll(issueAnchor(result.issue), 'smooth')
    }
    else if (result.validationFailed) revealAndScroll('ai-defaults', 'smooth')
    else if (returnToImport && result.ok && !result.returned) {
      m.setError(t('请先测试并启用一家 AI 服务商，或选择默认分析模型后再继续导入。'))
      document.getElementById('ai-provider-search')?.scrollIntoView({ block: 'center', behavior: 'smooth' })
    }
    return result.ok
  }
  const needsCloudModel = returnToImport && requestedProvider === 'cloud' && settings.transcription?.provider !== 'cloud'
    && !cloudTranscriptionSavePatch(cloudPending.current, settings, m.lists)?.transcription
  const providerOf = (id?: string) => settings.connections.find(item => item.id === id)?.provider
  const usageSlots: UsageSlot[] = [
    { provider: providerOf(settings.analysis?.connection_id), label: 'analysis' },
    { provider: providerOf(settings.vision?.connection_id), label: 'vision' },
    { provider: settings.cover_enabled ? providerOf(settings.cover?.connection_id) : undefined, label: 'cover' },
    { provider: settings.transcription?.provider === 'cloud' ? providerOf(settings.transcription.connection_id) : undefined, label: 'transcription' },
  ]
  const usageNotices = enabledUsageNotices(usageSlots, promo, language)
  const hasConfiguredProvider = Boolean(settings.analysis?.model) || settings.connections.some(
    connection => Boolean(connection.has_key || connection.api_key?.trim() || connection.oauth_status?.connected || connection.provider === 'ollama' || connection.provider === 'lmstudio'),
  )
  const prioritizeCatalog = !hasConfiguredProvider
  const defaultModelsBlock = (
    <DefaultModels
      settings={settings}
      lists={m.lists}
      whisperModels={asrReady.whisperModels}
      sensevoiceInstalled={asrReady.sensevoice}
      onChange={next => m.update(next)}
      transcriptionNote={<>
        {cloudChecking && <p className="ac-note" role="status">{t('正在检查可用的云端转写…')}</p>}
        {cloudNote && <p className="ac-note" role="status">{t('已改用 {{provider}} 的 {{model}} 做云端转写。音频会上传到云端。', cloudNote)}</p>}
      </>}
    />
  )
  const primaryConn = mainConnection(settings)
  const readyConnections = settings.connections.filter(c => connectionReady(c))
  const focusProviderSearch = () => {
    setSwitchMenuOpen(false)
    const input = document.getElementById('ai-provider-search')
    input?.scrollIntoView({ block: 'center', behavior: 'smooth' })
    input?.focus()
  }
  const providerCatalogBlock = (
    <ProviderCatalog
      settings={settings}
      query={query}
      filter={filter}
      moreOpen={moreOpen}
      selectedId={selectedId}
      primaryConnectionId={primaryConn?.id}
      asrReady={asrReady}
      unsavedConnectionIds={m.unsavedConnectionIds}
      chatgptSubscriptionEnabled={chatgptSubscriptionEnabled}
      onQuery={setQuery}
      onFilter={setFilter}
      onToggleMore={() => setMoreOpen(open => !open)}
      onOpen={openProvider}
      onSwitchPrimary={connection => void m.switchPrimaryProvider(connection)}
      onAdd={() => setCustomOpen(true)}
    />
  )
  const visionFailed = visionFollowLacksCapability(settings, m.lists)
  const invalid = failedSelection(settings)
  const failed = !!invalid || visionFailed
  const failureHint = invalid?.account ? t('模型连接未通过校验。请到「设置 → 服务商与模型」按提示改密钥或地址后再生成。')
    : invalid ? t('型号 {{model}} 未通过校验，请更换型号或重新测试。', { model: invalid.model }) : t(VISION_HINT_KEY)
  const summary = m.dirty ? undefined : settings.routing_summary
  const connectedProviderName = resolveConnectedProviderName(summary, primaryConn)
  const visionReady = summary
    ? summary.capabilities.vision.status === 'ready'
    : Boolean(!visionFailed && (settings.vision?.model || (settings.analysis?.model && settings.analysis.capability === 'multimodal')))
  const cloudAsrReady = summary
    ? summary.capabilities.transcription.status === 'cloud_ready'
    : settings.transcription?.provider === 'cloud'
  const aiCoverReady = summary
    ? summary.capabilities.cover.status === 'ai_ready'
    : Boolean(settings.cover_enabled && settings.cover?.model)
  const hasManualMultiProvider = Boolean(summary?.has_manual_overrides)
  const overviewCardBlock = (
    <section className="ac-overview-card ac-model-section" data-section="connected-overview">
      <div className="ac-overview-head">
        <span className="ac-overview-title">
          <span className="ac-overview-mark ac-overview-mark--ok" aria-hidden="true">✓</span>
          {t('settings.overview.connected_provider', { provider: connectedProviderName || t('自定义兼容接口') })}
        </span>
        <div className="ac-provider-switcher" ref={switchMenuRef}>
          <button
            type="button"
            className="ac-link-button ac-provider-switcher-trigger"
            data-testid="overview-switch-provider-trigger"
            aria-haspopup="menu"
            aria-expanded={switchMenuOpen}
            onClick={() => setSwitchMenuOpen(open => !open)}
          >
            {t('settings.overview.switch_provider')}
            <span className="ac-provider-switcher-caret" aria-hidden="true">▾</span>
          </button>
          {switchMenuOpen && (
            <div className="ac-provider-switcher-menu" role="menu" data-testid="overview-switch-provider-menu">
              {readyConnections.map(conn => {
                const isCurrent = primaryConn?.id === conn.id
                const label = resolveConnectedProviderName(null, conn)
                return (
                  <button
                    key={conn.id}
                    type="button"
                    role="menuitemradio"
                    aria-checked={isCurrent}
                    className={`ac-provider-switcher-item${isCurrent ? ' is-current' : ''}`}
                    data-provider-switch-id={conn.id}
                    disabled={m.saving || m.testing}
                    onClick={() => {
                      setSwitchMenuOpen(false)
                      if (!isCurrent) void m.switchPrimaryProvider(conn)
                    }}
                  >
                    <span className="ac-provider-switcher-check" aria-hidden="true">{isCurrent ? '✓' : ''}</span>
                    <span className="ac-provider-switcher-name">{label}</span>
                    {isCurrent && <span className="ac-provider-switcher-tag">{t('settings.overview.current_provider_badge')}</span>}
                  </button>
                )
              })}
              {readyConnections.length > 0 && <div className="ac-provider-switcher-sep" role="separator" />}
              <button
                type="button"
                role="menuitem"
                className="ac-provider-switcher-item ac-provider-switcher-item--add"
                data-testid="overview-connect-new-provider"
                onClick={focusProviderSearch}
              >
                {t('settings.overview.connect_new_provider')}
              </button>
            </div>
          )}
        </div>
      </div>
      <ul className="ac-overview-rows">
        <li className="ac-overview-row">
          <span className="ac-overview-mark ac-overview-mark--ok" aria-hidden="true">✓</span>
          <span>{t('settings.overview.analysis_ready')}</span>
        </li>
        <li className={visionReady ? 'ac-overview-row' : 'ac-overview-row ac-overview-row--muted'}>
          <span className={visionReady ? 'ac-overview-mark ac-overview-mark--ok' : 'ac-overview-mark ac-overview-mark--muted'} aria-hidden="true">
            {visionReady ? '✓' : '○'}
          </span>
          <span>{visionReady ? t('settings.overview.vision_ready') : t('settings.overview.vision_subtitle_only')}</span>
        </li>
        <li className={cloudAsrReady ? 'ac-overview-row' : 'ac-overview-row ac-overview-row--muted'}>
          <span className={cloudAsrReady ? 'ac-overview-mark ac-overview-mark--ok' : 'ac-overview-mark ac-overview-mark--muted'} aria-hidden="true">
            {cloudAsrReady ? '✓' : '○'}
          </span>
          <span>{cloudAsrReady ? t('settings.overview.transcription_cloud') : t('settings.overview.transcription_local')}</span>
        </li>
        <li className="ac-overview-row">
          <span className="ac-overview-mark ac-overview-mark--ok" aria-hidden="true">✓</span>
          <span>{aiCoverReady ? t('settings.overview.cover_ai') : t('settings.overview.cover_local_frame')}</span>
        </li>
      </ul>
    </section>
  )
  const inLocalAsrDetail = Boolean(selected && (selected.id === 'whisper' || selected.id === 'sensevoice'))
  const inProviderDetail = Boolean(selected || customSelected)
  const noReadyAnalysisProvider = !inProviderDetail && !settings.analysis?.model && !settings.connections.some(c => connectionReady(c))
  const showSaveBar = (!inProviderDetail || inLocalAsrDetail) && !noReadyAnalysisProvider
  return <div className="ac-ai-settings" data-layout="v6">
    <ModelSettingsLeaveGuard dirty={m.dirtyRef} saving={m.saving} onSave={save} />
    {usageNotices.map(notice => {
      const usageKey = notice.label === 'vision' ? '画面理解' : notice.label === 'cover' ? '封面' : notice.label === 'transcription' ? '转写' : '分析'
      const who = PROVIDERS[notice.provider as keyof typeof PROVIDERS]?.short || notice.provider
      const body = notice.text || t(notice.status === 'out_of_service' ? '该服务商当前暂停服务。已保存的接口和密钥保持不变。' : '该服务商当前不稳定。已保存的接口和密钥保持不变。')
      return <p key={`${notice.provider}:${notice.label}`} className="ac-note" role="status" data-provider-service-notice={notice.status} data-usage-label={notice.label}>{t(usageKey)} · {who}：{body}</p>
    })}
    {settings.migration_warnings?.includes('cover_configuration_invalid') && <p role="alert" className="ac-note">{t('旧版封面配置无效，请在封面设置中重新选择服务。原配置文件已保留。')}</p>}
    {settings.migration_warnings?.includes('purpose_reset_to_recommended') && <p role="alert" className="ac-note">{t('部分用途无法按原样迁移。API Key 已保留，相关模型已改为推荐默认。此提示只出现一次。')}</p>}
    {settings.migration_warnings?.includes('preset_catalog_updated') && <p role="alert" className="ac-note">{t('服务商推荐列表已更新。已保存的连接不会改动，新连接会使用新的推荐。')}</p>}
    {settings.migration_warnings?.some(code => ['settings_configuration_invalid', 'analysis_configuration_invalid', 'vision_configuration_invalid', 'transcription_configuration_invalid'].includes(code)) && <p role="alert" className="ac-note">{t('部分 AI 配置无法读取，请重新选择服务并填写密钥。原配置已保留，保存修正时会备份损坏的文件。')}</p>}
    <fieldset className="ac-model-fields" disabled={m.saving || m.testing}>
      {customSelected ? (
        <div key={`custom-${customSelected.id}`} className="ac-shared-axis--detail">
          <CustomGatewayRepair connection={customSelected} m={m} onBack={closeProvider} />
        </div>
      ) : selected ? (
        <div key={`detail-${selected.id}`} className="ac-shared-axis--detail">
          <ProviderDetail key={selected.id} preset={selected} m={m} asrReady={asrReady} active={active} chatgptSubscriptionEnabled={chatgptSubscriptionEnabled} onBack={closeProvider} onSwitchProvider={setSelectedId} />
        </div>
      ) : (
        <div key="provider-grid" className="ac-shared-axis--grid">
        <header className="ac-settings-ai-head">
          <p className="ac-note">{t('settings.providers.subtitle')}</p>
          <Btn variant="text" size="sm" onClick={() => requestClipboardScan()}>{t('settings.key_guide.detect')}</Btn>
        </header>
        {prioritizeCatalog ? <>
          {providerCatalogBlock}
          <details className="ac-disclosure ac-model-section" data-section="default-models"><summary>{t('默认模型')}</summary>
            {defaultModelsBlock}
          </details>
        </> : <>
          {overviewCardBlock}
          <details className="ac-disclosure ac-model-section" data-section="default-models" open={hasManualMultiProvider ? true : undefined}>
            <summary>{t('settings.overview.advanced_custom_models')}</summary>
            {defaultModelsBlock}
          </details>
          {providerCatalogBlock}
        </>}
        <details className="ac-disclosure ac-model-section"><summary>{t('高级')}</summary>
          <Row label={t('settings.providers.llm_max_concurrency')} hint={t('settings.providers.llm_max_concurrency_hint')}>
            <input
              aria-label={t('settings.providers.llm_max_concurrency')}
              className="ac-input"
              type="number"
              min={1}
              max={8}
              step={1}
              value={settings.llm_max_concurrency ?? 4}
              onChange={e => m.update({ llm_max_concurrency: Number(e.target.value) })}
            />
          </Row>
          <p className="ac-note">{t('settings.providers.llm_max_concurrency_safe')}</p>
          <p className="ac-note">
            {t('settings.providers.llm_max_concurrency_effective', {
              effective: settings.llm_max_concurrency_effective ?? settings.llm_max_concurrency ?? 4,
              limit: settings.llm_max_concurrency ?? 4,
            })}
          </p>
          {(!Number.isInteger(settings.llm_max_concurrency ?? 4)
            || (settings.llm_max_concurrency ?? 4) < 1
            || (settings.llm_max_concurrency ?? 4) > 8) && (
            <p className="ac-note" role="alert">{t('settings.providers.llm_max_concurrency_range')}</p>
          )}
          <Row label={t('文本分块大小')}><input aria-label={t('文本分块大小')} className="ac-input" type="number" min={1000} max={10000} step={500} value={settings.chunk_size} onChange={e => m.update({ chunk_size: Number(e.target.value) })} /></Row>
          <Row label={t('最低评分阈值')}><input aria-label={t('最低评分阈值')} className="ac-input" type="number" min={.1} max={1} step={.05} value={settings.min_score_threshold} onChange={e => m.update({ min_score_threshold: Number(e.target.value) })} /></Row>
          <Row label={t('每个合集最多切片')}><input aria-label={t('每个合集最多切片')} className="ac-input" type="number" min={1} max={20} value={settings.max_clips_per_collection} onChange={e => m.update({ max_clips_per_collection: Number(e.target.value) })} /></Row>
        </details>
        </div>
      )}
    </fieldset>
    {settings.model_substitutions?.map(item => {
      const role = item.purpose === 'vision' ? 'vision' : 'analysis'
      const binding = role === 'vision' ? settings.vision || settings.analysis : settings.analysis
      if (binding?.model_source !== 'preset' || binding.model !== item.saved_model || (item.connection_id && binding.connection_id !== item.connection_id)) return null
      return <p className="ac-note" role="status" key={role}>
        {t(role === 'vision' ? '视觉模型 {{saved}} 当前不可用，这次已改用 {{replacement}}。' : '分析模型 {{saved}} 当前不可用，这次已改用 {{replacement}}。', { saved: item.saved_model, replacement: item.replacement })}
        {' '}
        <Btn variant="text" size="sm" disabled={m.saving} onClick={() => void m.save({ [role]: { ...binding, model: item.replacement, model_source: 'user' } })}>{t('保存这个模型')}</Btn>
      </p>
    })}
    {needsCloudModel && <p className="ac-note">{t('连接支持语音识别的服务商后，即可继续导入。')}</p>}
    {noReadyAnalysisProvider && !m.error && (
      <p className="ac-note" role="status" data-savebar-hint="no-analysis-provider">
        {t('settings.savebar.no_analysis_provider')}{' '}
        <button type="button" className="ac-link-button" onClick={() => document.getElementById('ai-provider-search')?.focus()}>
          {t('先连接服务商')}
        </button>
      </p>
    )}
    {!m.error && failed && <p role="alert" className="studio-error">{failureHint}</p>}
    {m.error && !selected && <p className="studio-error" role="alert">{m.error}</p>}
    {m.conflicted && <Btn size="sm" onClick={() => void m.load()}>{t('放弃本页更改并重新载入')}</Btn>}
    {showSaveBar && (
      <div className="ac-savebar">
        <StatusDot tone={m.dirty ? 'muted' : failed ? 'error' : 'ok'} label={m.dirty ? t('有未保存的更改') : settings.saved ? t('设置已保存') : t('首次使用，保存后生效')} />
        <Btn variant="cta" size="sm" className="ac-btn--pill" disabled={m.testing || needsCloudModel} loading={m.saving} onClick={() => void save()}>{returnToImport ? t('保存并继续导入') : t('保存设置')}</Btn>
      </div>
    )}
    <AddCustomProviderDialog open={customOpen} onClose={() => setCustomOpen(false)}
      onAuto={async draft => {
        const connection = toConnection(draft)
        const result = await m.configureProvider(connection, { ...settings, connections: [...settings.connections, connection] })
        if (result.ok) setCustomOpen(false)
        return result
      }}
      onSubmit={draft => { m.addCustomProvider(draft); setCustomOpen(false) }} />
  </div>
}
