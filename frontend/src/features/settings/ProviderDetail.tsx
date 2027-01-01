import { useRef, useState } from 'react'
import type { Connection, ModelEntry } from './modelSettingsApi'
import { t } from '../../i18n'
import { Btn, Icon, Row, StatusDot } from '../../ui'
import { openExternalLink } from '../../utils/externalLinks'
import SpeechRecognitionConfig from '../../components/SpeechRecognitionConfig'
import type { ProviderPreset } from './providerPresets'
import type { ModelSettingsStore } from './useModelSettings'
import ProviderFields from './ProviderFields'
import SubscriptionProviderDetail from './SubscriptionProviderDetail'
import CustomRequestOptions from './CustomRequestOptions'
import { hasRequestHeaderAuth, requestScopeIdentity } from './requestOptions'
import { mainConnection, presetKey } from './modelSettingsLogic'
import SenseVoiceConfig from './SenseVoiceConfig'
import { validationCopy } from './providerAccess'
import TrialRunPanel from './TrialRunPanel'
import {
  catalogDraftConnection, catalogHost, connectKind, displayNameOf, findCatalogConnection, isCatalogConfigured, isCatalogConnected, matchedCatalogPreset,
  type LocalAsrReady,
} from './providerCatalogView'
import { providerIcon } from './providerIcons'
import ProviderQualityMarks from './providerQualityMarks'
import { certifiedBadgeText, isCertifiedProvider } from './certifiedPresets'
import { enabledModelIds } from './modelVisibility'
import { NEUTRAL_PROVIDER_COPY, promotionAllowsUpsell, promotionBadge, promotionRegisterUrl } from './sponsorPromoState'
import { rechargeTarget } from '../studio/failureAction'
import { trackSponsorLinkOpened } from '../../analytics/events'
import { hasTrackingParam } from '../../analytics/trackingUrl'

const CAP_KEY: Record<string, string> = {
  language: 'settings.providers.filter.language',
  asr: 'settings.providers.filter.asr',
  tts: 'settings.providers.filter.tts',
  image: 'settings.providers.filter.image',
  music: 'settings.providers.filter.music',
  video: 'settings.providers.filter.video',
}

type DetailModel = { id: string; analysis?: boolean; image?: boolean; asr?: boolean; capability?: string | null; kind?: string }
type GroupKey = 'language' | 'image' | 'asr' | 'audio' | 'video' | 'other'
// Group by the backend `kind` (derived from the provider's /models type metadata); flags only for older backends.
export function modelGroupOf(m: DetailModel): GroupKey {
  if (m.kind && ['language', 'image', 'asr', 'audio', 'video', 'other'].includes(m.kind)) return m.kind as GroupKey
  if (m.asr) return 'asr'
  if (m.image) return 'image'
  if (m.analysis) return 'language'
  return 'other'
}
// Each model lands in exactly one group, so the header count equals the rows. No per-group limits.
const MODEL_GROUP: Array<{ key: GroupKey; title: string; open: boolean }> = [
  { key: 'language', title: '语言', open: true },
  { key: 'image', title: '图像生成', open: true },
  { key: 'asr', title: '语音识别', open: true },
  { key: 'audio', title: '语音合成 / 音频', open: false },
  { key: 'video', title: '视频', open: false },
  { key: 'other', title: '其它类型', open: false },
]

export default function ProviderDetail({
  preset, m, asrReady = {}, active = true, chatgptSubscriptionEnabled = true, onBack, onSwitchProvider,
}: {
  preset: ProviderPreset
  m: ModelSettingsStore
  asrReady?: LocalAsrReady
  active?: boolean
  chatgptSubscriptionEnabled?: boolean
  onBack: () => void
  onSwitchProvider?: (providerId: string) => void
}) {
  const { settings, lists, busy, listErrors } = m
  const editingConnectionId = useRef<string | undefined>(undefined)
  const setAsDefaultRef = useRef(true)
  const draftSession = useRef<{ preset: string; id: string } | null>(null)
  if (!settings) return null
  const kind = connectKind(preset)
  // Editing base_url may move the connection out of the catalog preset match,
  // so keep tracking the same connection by id during editing.
  const persisted = editingConnectionId.current
    ? settings.connections.find(row => row.id === editingConnectionId.current)
    : findCatalogConnection(settings, preset)
  const connection = persisted && !persisted.base_url && !editingConnectionId.current && preset.base_url
    ? { ...persisted, base_url: preset.base_url }
    : persisted || catalogDraftConnection(preset)
  const compatible = (row: NonNullable<typeof connection>) => row.provider === 'compatible' || presetKey(row) === 'compatible'
  // A native catalog form may not select a saved compatible account on the same service.
  const savedAdvanced = settings.connections.filter(row => compatible(row) && (
    row.id === persisted?.id || matchedCatalogPreset(row)?.id === preset.id
    // Official compatible accounts remain separate from the native OpenAI credential form.
    || (preset.id === 'openai' && (!row.catalog_provider_id || row.catalog_provider_id === 'openai')
      && catalogHost(row.base_url) === catalogHost(preset.base_url))
  ))
  const advancedConnections = savedAdvanced.length ? savedAdvanced : connection && compatible(connection) ? [connection] : []
  const connected = isCatalogConnected(settings, preset, asrReady, persisted)
  const list = connection ? lists[connection.id] : undefined
  // Only a real (live/cache, non-preview) fetch shows models; catalog/preview reference IDs would mislead.
  const fetched = !!list && list.preview !== true && list.source !== 'catalog'
  const models = fetched ? list!.models : []
  const needsEndpoint = kind === 'needs_endpoint' || (kind === 'guide' && !preset.base_url)
  const canTest = kind === 'legacy' || kind === 'compatible' || kind === 'oauth_subscription' || needsEndpoint
  const packagedRegister = preset.sponsor?.register_url || ''
  const showPromo = promotionAllowsUpsell(preset.id) && (!!preset.sponsor || !!promotionRegisterUrl(preset.id, packagedRegister))
  const customBadge = promotionBadge(preset.id)

  // Visibility only: no revalidation, no list reset. Only enabled IDs reach the default-model pickers.
  const enabledSet = persisted && list ? enabledModelIds(settings, persisted, list.models) : new Set<string>()
  const customized = Array.isArray(persisted?.enabled_model_ids)
  const toggleModels = (ids: string[], on: boolean) => {
    if (!persisted) return
    const next = new Set(enabledSet)
    for (const id of ids) { if (on) next.add(id); else next.delete(id) }
    m.update({ connections: settings.connections.map(c => c.id === persisted.id ? { ...c, enabled_model_ids: [...next] } : c) })
  }
  const resetRecommended = () => {
    if (!persisted) return
    m.update({ connections: settings.connections.map(c => c.id === persisted.id ? { ...c, enabled_model_ids: null } : c) })
  }

  const persistEdit = (patch: Parameters<typeof m.editConnection>[1]) => {
    if (persisted) {
      if (patch.base_url !== undefined) editingConnectionId.current = persisted.id
      m.editConnection(persisted, patch)
    } else {
      editingConnectionId.current = m.ensureCatalogProvider(preset.id, patch)
    }
  }

  const onTest = () => {
    if (!connection) return
    void m.testCatalogProvider(preset.id, connection, 'quick')
  }

  const showModels = kind !== 'local_asr' && kind !== 'guide'
  const showConnectPanel = kind !== 'local_asr'
  const name = t(displayNameOf(preset))
  const icon = providerIcon(preset.id, preset.icon_url)
  const testing = m.testing
  const listing = connection && busy[connection.id]
  const status = connection?.validation_status
  const testDisabled = !connection || connection._request_scope_conflict || testing || (
    kind === 'oauth_subscription'
      ? !connected
      : (
          (preset.auth === 'api_key' && !(connection.api_key || '').trim() && !connection.has_key
            && !(compatible(connection) && hasRequestHeaderAuth(connection)))
          || !connection.base_url.trim()
        )
  )

  return (
    <div className="ac-provider-detail" data-provider-id={preset.id} data-connect-kind={kind} data-layout="v6-stack" data-sponsor={showPromo ? '1' : undefined}>
      <button type="button" className="ac-back" onClick={onBack}>
        <Icon.Back />{t('settings.providers.back')}
      </button>
      <header className="ac-provider-detail-head">
        <h3 className="ac-model-section-title">
          {icon && (
            <span className={`ac-provider-mark has-icon is-${icon.tone} ac-provider-mark--title`} aria-hidden>
              <img src={icon.src} alt="" />
            </span>
          )}
          {name}
          {kind === 'oauth_subscription' && <span className="ac-badge">Beta</span>}
          {isCertifiedProvider(preset.id) && (
            <span className="ac-badge" data-certified-preset="1">{certifiedBadgeText()}</span>
          )}
          {showPromo && (
            customBadge !== undefined
              ? (customBadge ? <span className="ac-badge" data-promo="sponsor">{customBadge}</span> : null)
              : ((!preset.dynamic || Boolean(preset.sponsor?.offer)) && (
                <span className="ac-badge" data-promo="sponsor">
                  {preset.dynamic
                    ? preset.sponsor!.offer
                    : (preset.sponsor?.offer
                      ? t('settings.providers.badge.sponsor_offer', { offer: t(preset.sponsor.offer) })
                      : t('settings.providers.badge.sponsor'))}
                </span>
              ))
          )}
          {connected && <StatusDot tone="ok" label={preset.auth === 'none' ? t('settings.providers.available') : t('settings.providers.connected')} />}
          {!connected && status !== 'failed' && isCatalogConfigured(settings, preset, persisted) && <span className="ac-badge">{t('已配置')}</span>}
        </h3>
        {/* Active promotion hides the long hint for built-in sponsors; dynamic providers keep their concise note. */}
        {(!showPromo || (preset.dynamic && Boolean(preset.hint))) && (
          <p className="ac-note">{preset.dynamic ? preset.hint : t(preset.sponsor ? NEUTRAL_PROVIDER_COPY : preset.hint)}</p>
        )}
        <ProviderQualityMarks preset={preset} />
        {!showPromo && (
          <div className="ac-provider-caps">
            {preset.capabilities.map(capability => CAP_KEY[capability] && (
              <span key={capability} className="ac-provider-cap">{t(CAP_KEY[capability])}</span>
            ))}
          </div>
        )}
      </header>

      <div className="ac-provider-detail-stack">
        {showConnectPanel && (
          <section className="ac-provider-detail-card" data-panel="connect">
            {needsEndpoint && (
              <p className="ac-note">{t('请先填写接口地址，再测试连接。')}</p>
            )}

            {kind === 'oauth_subscription' && connection && (
              <SubscriptionProviderDetail
                connection={connection}
                signInDisabled={!chatgptSubscriptionEnabled}
                onSwitchToApiKey={onBack}
                onSwitchProvider={onSwitchProvider}
                onConnected={({ connectionId, accountLabel, models: fetchedModels, supportsVision }) => {
                  const defaultModel = fetchedModels[0]?.id || preset.default_model || 'gpt-5'
                  const patch: Partial<Connection> = {
                    name: 'ChatGPT',
                    provider: 'chatgpt_subscription',
                    base_url: preset.base_url,
                    has_key: true,
                    api_key_masked: accountLabel,
                    validation_status: 'ok',
                    supports_vision: supportsVision,
                    oauth_status: {
                      supported: true,
                      connected: true,
                      status: 'connected',
                      account_label: accountLabel,
                      needs_reauth: false,
                    },
                    ...(fetchedModels.length ? { enabled_model_ids: fetchedModels.map(item => item.id) } : {}),
                  }
                  const savedId = m.ensureCatalogProvider(preset.id, patch, !settings.analysis) || connectionId
                  editingConnectionId.current = savedId
                  if (!settings.analysis && defaultModel) {
                    m.update({
                      analysis: {
                        connection_id: savedId,
                        model: defaultModel,
                        capability: supportsVision ? 'multimodal' : 'text',
                        model_source: 'preset',
                      },
                    })
                  }
                }}
                onDisconnected={() => {
                  if (persisted) {
                    m.editConnection(persisted, {
                      has_key: false,
                      api_key_masked: '',
                      validation_status: 'unchecked',
                      supports_vision: null,
                      oauth_status: {
                        supported: true,
                        connected: false,
                        status: 'disconnected',
                        account_label: '',
                        needs_reauth: false,
                      },
                    })
                  }
                }}
              />
            )}

            {(kind === 'legacy' || kind === 'compatible') && connection && (
              <ProviderFields
                connection={connection}
                catalogPreset={preset}
                hideProvider
                hideValidationError
                placement="settings_model"
                keyHint={persisted ? m.keyHints[persisted.id] : undefined}
                onChoose={target => {
                  const pastedKey = connection.api_key?.trim()
                  if (pastedKey) m.ensureCatalogProvider(target, { api_key: pastedKey }, false)
                  onSwitchProvider?.(target)
                }}
                onEdit={persistEdit}
              />
            )}

            {needsEndpoint && connection && (
              <ProviderFields
                connection={connection}
                catalogPreset={preset}
                hideProvider
                hideValidationError
                placement="settings_model"
                keyHint={persisted ? m.keyHints[persisted.id] : undefined}
                onChoose={target => {
                  const pastedKey = connection.api_key?.trim()
                  if (pastedKey) m.ensureCatalogProvider(target, { api_key: pastedKey }, false)
                  onSwitchProvider?.(target)
                }}
                onEdit={persistEdit}
              />
            )}

            {kind === 'guide' && !needsEndpoint && (
              <div className="ac-empty">
                <b>{t('settings.providers.protocol_guide')}</b>
                {preset.docs_url && (
                  <Btn variant="text" size="sm" onClick={() => openExternalLink(preset.docs_url)}>
                    {t('settings.providers.docs')}<Icon.External size={12} />
                  </Btn>
                )}
              </div>
            )}

            {canTest && connection && (kind !== 'oauth_subscription' || connected) && (
              <div className="ac-provider-test-row">
                <p className="ac-note">{t('settings.providers.test_cost')}</p>
                {persisted && <p className="ac-note">{t('自动匹配剪辑、画面理解、转写和封面模型。有云端转写时，音频会发送给这家服务商。')}</p>}
                {persisted && mainConnection(settings)?.id && mainConnection(settings)?.id !== persisted.id && (
                  <label className="ac-provider-default-check" data-testid="provider-set-as-default">
                    <input
                      type="checkbox"
                      defaultChecked
                      onChange={event => { setAsDefaultRef.current = event.target.checked }}
                    />
                    <span>{t('settings.providers.set_as_default_provider')}</span>
                  </label>
                )}
                <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, alignItems: 'center' }}>
                  {persisted ? (
                    <Btn
                      variant="cta"
                      size="sm"
                      disabled={testDisabled || m.saving}
                      loading={m.saving}
                      onClick={() => {
                        const hasOtherPrimary = Boolean(mainConnection(settings)?.id && mainConnection(settings)?.id !== persisted.id)
                        void m.configureProvider(persisted, undefined, { makePrimary: hasOtherPrimary ? setAsDefaultRef.current : true })
                      }}
                    >
                      {t('测试并启用')}
                    </Btn>
                  ) : (
                    <Btn variant="cta" size="sm" className="ac-btn--pill" disabled={testDisabled} loading={(testing && m.testingKind === 'quick') || !!listing} onClick={onTest}>
                      {t('快速测试')}
                    </Btn>
                  )}
                  {testing && m.testingKind === 'trial' && (
                    <Btn size="sm" variant="text" onClick={() => m.cancelTrial()}>{t('取消试跑')}</Btn>
                  )}
                </div>
                <details className="ac-provider-advanced" data-testid="provider-advanced-actions">
                  <summary className="ac-note">{t('更多操作')}</summary>
                  <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, alignItems: 'center', marginTop: 8 }}>
                    {persisted && (
                      <Btn size="sm" className="ac-btn--pill" disabled={testDisabled} loading={(testing && m.testingKind === 'quick') || !!listing} onClick={onTest}>
                        {t('快速测试')}
                      </Btn>
                    )}
                    <Btn size="sm" className="ac-btn--pill" disabled={testDisabled} loading={testing && m.testingKind === 'trial'} onClick={() => void m.testCatalogProvider(preset.id, connection, 'trial')}>
                      {t('试跑一段')}
                    </Btn>
                    {persisted && persisted.has_key && m.clearConnectionKey && (
                      <Btn size="sm" variant="text" disabled={m.saving} onClick={() => void m.clearConnectionKey(persisted.id)}>
                        {t('清除已保存密钥')}
                      </Btn>
                    )}
                    {persisted && m.removeConnection && (
                      <Btn size="sm" variant="danger" disabled={m.saving} onClick={() => {
                        void m.removeConnection(persisted.id).then(() => onBack())
                      }}>
                        {t('删除此服务商')}
                      </Btn>
                    )}
                  </div>
                </details>
                {status === 'failed' && (() => {
                  const isQuota = connection.validation_error_type === 'insufficient_quota'
                  const quotaTarget = isQuota ? rechargeTarget(preset.id, connection.base_url) : null
                  const quotaLabel = quotaTarget?.displayName
                    ? t('quota.recharge_provider', { name: quotaTarget.displayName })
                    : t('去充值')
                  return (
                    <div
                      className={isQuota ? 'ac-quota-warn' : undefined}
                      data-testid={isQuota ? 'provider-quota-warning' : undefined}
                      style={isQuota ? undefined : { display: 'flex', flexWrap: 'wrap', gap: 8, alignItems: 'center' }}
                    >
                      <p
                        className={isQuota ? 'ac-note ac-note--warn' : 'ac-note ac-note--error'}
                        role={isQuota ? 'status' : 'alert'}
                        style={{ margin: 0 }}
                      >
                        {isQuota ? t('settings.quota_valid_key_recharge') : validationCopy(connection.validation_error_type)}
                      </p>
                      {quotaTarget && (
                        <Btn
                          size="sm"
                          className="ac-btn--pill"
                          data-testid="provider-quota-recharge"
                          onClick={() => {
                            trackSponsorLinkOpened({
                              sponsor: quotaTarget.provider,
                              target: 'register',
                              placement: 'settings_model',
                              has_tracking_param: hasTrackingParam(quotaTarget.url),
                            })
                            openExternalLink(quotaTarget.url)
                          }}
                        >
                          {quotaLabel} <Icon.External size={12} />
                        </Btn>
                      )}
                      {m.suggestedModelFix?.connectionId === connection.id && (
                        <Btn size="sm" variant="cta" className="ac-btn--pill" data-testid="provider-model-autofix" disabled={m.saving || testing} onClick={() => void m.applySuggestedModelFix?.()}>
                          {t('一键切换为 {{model}} 并重测', { model: m.suggestedModelFix.recommendedModel })}
                        </Btn>
                      )}
                    </div>
                  )
                })()}
                {status !== 'failed' && m.suggestedModelFix?.connectionId === connection.id && (
                  <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, alignItems: 'center' }}>
                    <Btn size="sm" variant="cta" className="ac-btn--pill" data-testid="provider-model-autofix" disabled={m.saving || testing} onClick={() => void m.applySuggestedModelFix?.()}>
                      {t('一键切换为 {{model}} 并重测', { model: m.suggestedModelFix.recommendedModel })}
                    </Btn>
                  </div>
                )}
                {status === 'transient' && (
                  <p className="ac-note" role="status">{validationCopy(connection.validation_error_type)}</p>
                )}
                {status !== 'failed' && status !== 'transient' && m.error && (
                  <p className="ac-note ac-note--error" role="alert" style={{ margin: 0 }}>{m.error}</p>
                )}
                {m.testWarning?.id === connection.id && status !== 'failed' && (
                  <p className="ac-note" role="status">{m.testWarning.text}</p>
                )}
                <TrialRunPanel
                  result={(m.lastTrialByConnection || {})[connection.id]}
                  trialStatus={connection.trial_status}
                />
              </div>
            )}
          </section>
        )}

        {kind === 'local_asr' && (
          <section className="ac-provider-detail-card" data-panel="connect">
            <h4 className="ac-provider-models-title">{t('配置')}</h4>
            {preset.id === 'whisper' && (
              <>
                {settings.transcription?.provider !== 'whisper_local' && (
                  <Row label={t('settings.providers.use_whisper')} hint={t(preset.hint)}>
                    <Btn size="sm" onClick={() => m.selectLocalAsrProvider('whisper')}>{t('settings.providers.use_whisper')}</Btn>
                  </Row>
                )}
                <SpeechRecognitionConfig
                  hideProvider
                  active={active}
                  selectedModel={settings.transcription?.provider === 'whisper_local' ? (settings.transcription.model || 'base') : 'base'}
                  onModelChange={m.setTranscriptionLocal}
                />
              </>
            )}
            {preset.id === 'sensevoice' && (
              <>
                {settings.transcription?.provider !== 'sensevoice_local' && (
                  <Row label={t('settings.providers.use_sensevoice')} hint={t(preset.hint)}>
                    <Btn size="sm" onClick={() => m.selectLocalAsrProvider('sensevoice')}>{t('settings.providers.use_sensevoice')}</Btn>
                  </Row>
                )}
                <SenseVoiceConfig active={active} />
              </>
            )}
          </section>
        )}

        {showModels && (
          <section className="ac-provider-detail-card" data-panel="models">
            <h4 className="ac-provider-models-title">
              {t('可用模型')}
              <span className="count">{fetched ? (persisted ? `${t('在选择器显示')} ${models.filter(x => enabledSet.has(x.id)).length} / ${models.length}` : models.length) : t('测通后获取')}</span>
              {persisted && (persisted.api_key || persisted.has_key || (kind === 'oauth_subscription' && connected)) && (
                <Btn variant="text" size="sm" disabled={!!listing} onClick={() => void m.discover(persisted, true)}>{t('刷新')}</Btn>
              )}
            </h4>
            {connection && busy[connection.id] && <p className="ac-note">{t('正在获取…')}</p>}
            {list?.source === 'cache' && list.warning && <p role="status" className="ac-note">{t(list.warning)}</p>}
            {connection && listErrors[connection.id] && <p className="ac-note">{t('settings.providers.models_empty')}</p>}
            {fetched && models.length > 0 && persisted && (
              <p className="ac-note ac-provider-model-hint" data-visibility={customized ? 'custom' : 'recommended'}>
                {t('勾选要在选择器中显示的型号。隐藏型号后，已选用途仍会使用它。')}
                {customized && <button type="button" className="ac-link-button" onClick={resetRecommended}>{t('恢复推荐')}</button>}
              </p>
            )}
            {fetched && models.length > 0 && <ModelGroups models={models} enabled={enabledSet} onToggle={persisted ? toggleModels : undefined} onDeclare={persisted ? (id, role) => m.declareModel(persisted, id, role) : undefined} />}
            {connection && !busy[connection.id] && !fetched && (
              <p className="ac-note" data-models-hint="pending">
                {t(kind === 'oauth_subscription' ? 'settings.providers.chatgpt_subscription.models_pending' : '填写 API 密钥并测通后，将自动拉取可用模型。')}
              </p>
            )}
            {connection && !busy[connection.id] && fetched && !models.length && (
              <p className="ac-note">{t('settings.providers.models_empty')}</p>
            )}
          </section>
        )}
        {advancedConnections.length > 0 && (
          <details className="ac-disclosure ac-provider-detail-card" data-panel="advanced">
            <summary>{t('高级')}</summary>
            {advancedConnections.map(row => <div key={
              !savedAdvanced.some(item => item === row) || (draftSession.current?.preset === preset.id && draftSession.current.id === row.id)
                ? `new:${preset.id}` : `saved:${row.id}`
            } data-request-connection-id={row.id}>
              {(advancedConnections.length > 1 || row.id !== connection?.id) && <p className="ac-note">{row.name}</p>}
              <CustomRequestOptions key={JSON.stringify([m.loadSession, requestScopeIdentity(row)])} value={row} onEdit={patch => {
                const saved = savedAdvanced.find(item => item === row)
                if (saved) m.editConnection(saved, patch)
                else {
                  const created = m.ensureCatalogProvider(preset.id, patch)
                  if (created) draftSession.current = { preset: preset.id, id: created }
                }
              }} />
            </div>)}
          </details>
        )}
      </div>
    </div>
  )
}

function ModelGroups({ models, enabled: on, onToggle, onDeclare }: {
  models: ModelEntry[]
  onDeclare?: (id: string, role: 'analysis' | 'vision' | 'cover' | '') => void
  enabled: Set<string>
  onToggle?: (ids: string[], enabled: boolean) => void
}) {
  const [search, setSearch] = useState('')
  const query = search.trim().toLowerCase()
  return (
    <>
      <input type="search" aria-label={t('搜索模型')} placeholder={t('搜索模型')} value={search} onChange={event => setSearch(event.target.value)} />
      {query && !models.some(model => model.id.toLowerCase().includes(query)) && <p className="ac-note">{t('没有匹配的模型。')}</p>}
      {MODEL_GROUP.map(group => {
        const rows = models.filter(model => modelGroupOf(model) === group.key && model.id.toLowerCase().includes(query)).sort((a, b) => Number(on.has(b.id)) - Number(on.has(a.id)))
        if (!rows.length) return null
        const enabled = rows.filter(model => on.has(model.id)).length
        const renderRow = (model: ModelEntry) => (
          <li key={model.id} className={`ac-mono${!on.has(model.id) && onToggle ? ' is-hidden' : ''}`} data-model-id={model.id}>
            {onToggle
              ? <label className="ac-provider-model-check">
                  <input type="checkbox" checked={on.has(model.id)} aria-label={`${t('在选择器显示')} ${model.id}`} onChange={event => onToggle([model.id], event.target.checked)} />
                  <span>{model.id}</span>
                </label>
              : model.id}
            {!!model.manual_roles?.length && onDeclare && (
              <select aria-label={`${t('指定模型用途')} ${model.id}`}
                value={model.capability_source === 'custom' ? (model.image ? 'cover' : model.capability === 'multimodal' ? 'vision' : 'analysis') : ''}
                onChange={event => onDeclare(model.id, event.target.value as 'analysis' | 'vision' | 'cover' | '')}>
                <option value="">{t('未指定用途')}</option>
                {model.manual_roles.map(role => <option key={role} value={role}>{t(role === 'cover' ? '封面生成' : role === 'vision' ? '画面理解' : '精彩片段分析')}</option>)}
              </select>
            )}
            {group.key === 'language' && model.capability === 'multimodal' && (
              <span className="ac-provider-cap">{t('视觉')}</span>
            )}
          </li>
        )
        return (
          <details key={group.key} className="ac-provider-model-block" data-model-group={group.key} open={!!query || group.open || (!!onToggle && enabled > 0)}>
            <summary className="ac-provider-model-group">
              {t(group.title)}<span className="count">{onToggle ? `${enabled}/${rows.length}` : rows.length}</span>
              {onToggle && (
                <span className="ac-provider-model-bulk">
                  <button type="button" disabled={enabled === rows.length} onClick={event => { event.preventDefault(); onToggle(rows.map(m => m.id), true) }}>{t('全部显示')}</button>
                  <button type="button" disabled={enabled === 0} onClick={event => { event.preventDefault(); onToggle(rows.map(m => m.id), false) }}>{t('全部隐藏')}</button>
                </span>
              )}
            </summary>
            {group.key === 'other' && <p className="ac-note">{t('服务商未标明输入类型，可按模型文档选择。')}</p>}
            {(onToggle ? rows.filter(model => on.has(model.id)) : rows).length > 0 && (
              <ul className="ac-provider-model-list" data-model-rows="enabled">
                {(onToggle ? rows.filter(model => on.has(model.id)) : rows).map(model => renderRow(model))}
              </ul>
            )}
            {onToggle && rows.length > enabled && (
              <details open={query ? true : undefined} className="ac-provider-model-off" data-model-rows="disabled">
                <summary>{t('已隐藏')}<span className="count">({rows.length - enabled})</span></summary>
                <ul className="ac-provider-model-list">
                  {rows.filter(model => !on.has(model.id)).map(model => renderRow(model))}
                </ul>
              </details>
            )}
          </details>
        )
      })}
    </>
  )
}
