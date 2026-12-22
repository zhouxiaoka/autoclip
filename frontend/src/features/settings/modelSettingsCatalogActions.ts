import { acToast } from '../../ui/toast'
import type { Dispatch, MutableRefObject, SetStateAction } from 'react'
import { beginExperience, type Placement } from '../../analytics/experience'
import { codeFromRequestError } from '../../analytics/connectionTestCode'
import { t } from '../../i18n'
import { errorText } from '../studio/api'
import { applyCustomProvider, emptyDraft, emptyOffer, mergeCustomList } from './customProvider'
import { CUSTOM_PROVIDER_ID, planPlacement, type GuideEndpoint } from './keyGuide'
import { stagePendingSelect, type KeyGuideRequest } from './keyGuideBus'
import { isImageMarker } from './modelKind'
import { modelSettingsApi, type Connection, type ModelList, type ModelSettings } from './modelSettingsApi'
import {
  connectionTestFailure,
  extractSuggestedFix,
  failureCopy,
  issueText,
  probeVision,
  type SuggestedModelFix,
} from './modelSettingsHelpers'
import * as logic from './modelSettingsLogic'
import type { Role } from './modelSettingsLogic'
import { passed, type ValidationResult } from './providerAccess'
import { assignAnalysis, catalogDraftConnection, catalogPreset, displayNameOf, ensureCatalogConnection } from './providerCatalogView'
import { pickRecommendedTestModel, preserveFixedAssignments, recommendProviderSetup } from './providerModelSetup'
import { syncFollowingCover } from './modelDefaults'
import { getProvider } from './providerPresets'
import { quickConnectPatch } from './quickConnect'
import { hasRequestHeaderAuth } from './requestOptions'

const MODEL_SETTINGS_SAVE_TOAST_KEY = 'model-settings-save'
const MODEL_SETTINGS_TEST_TOAST_KEY = 'model-settings-test'

export interface CatalogActionsContext {
  placement: Placement
  requireCloudTranscription: boolean
  settings: ModelSettings | null
  lists: Record<string, ModelList>
  saving: boolean
  suggestedModelFix: SuggestedModelFix | null
  alive: MutableRefObject<boolean>
  matchingRef: MutableRefObject<boolean>
  settingsRef: MutableRefObject<ModelSettings | null>
  versions: MutableRefObject<Record<string, number>>
  trialAbortRef: MutableRefObject<AbortController | null>
  setSettings: Dispatch<SetStateAction<ModelSettings | null>>
  setLists: Dispatch<SetStateAction<Record<string, ModelList>>>
  setListErrors: Dispatch<SetStateAction<Record<string, string>>>
  setError: Dispatch<SetStateAction<string>>
  setSaving: Dispatch<SetStateAction<boolean>>
  setMatching: Dispatch<SetStateAction<boolean>>
  setTesting: Dispatch<SetStateAction<boolean>>
  setTestingKind: Dispatch<SetStateAction<'quick' | 'trial' | null>>
  setSuggestedModelFix: Dispatch<SetStateAction<SuggestedModelFix | null>>
  setDirty: (value: boolean) => void
  replace: (next: ModelSettings) => void
  discoveryProperties: (connection: Connection, trigger: 'load' | 'edit' | 'provider_change' | 'manual') => Record<string, unknown>
  beginCatalogTest: (connection: Connection) => ReturnType<typeof beginExperience>
  discover: (connection: Connection, refresh?: boolean, trigger?: 'load' | 'edit' | 'provider_change' | 'manual') => Promise<void>
  probe: (
    connection: Connection,
    model: string,
    vision: boolean,
    role: Role,
    probeKind?: 'quick' | 'trial',
    signal?: AbortSignal,
  ) => Promise<ValidationResult>
  emitValidation: (connection: Connection, result: ValidationResult) => void
  acceptWarning: (connectionId: string, result: ValidationResult) => string
  backfillModels: (connection: Connection, listing?: { models?: string[]; recommended?: Record<string, string[]> }) => void
  save: (
    patch?: Partial<ModelSettings>,
    base?: ModelSettings,
    checked?: { connectionId: string; list: ModelList },
    validateConnections?: boolean,
  ) => Promise<{ ok: boolean; issue?: logic.SaveIssue; validationFailed?: boolean; returned?: boolean }>
}

export function createCatalogActions(ctx: CatalogActionsContext) {
  const {
    placement, requireCloudTranscription, settings, lists, saving, suggestedModelFix,
    alive, matchingRef, settingsRef, versions, trialAbortRef,
    setSettings, setLists, setListErrors, setError, setSaving, setMatching,
    setTesting, setTestingKind, setSuggestedModelFix, setDirty, replace,
    discoveryProperties, beginCatalogTest, discover, probe, emitValidation,
    acceptWarning, backfillModels, save,
  } = ctx

  // Discover, check access, then persist the complete document in one save.
  const configureProvider = async (
    connection: Connection,
    base = settings,
    options?: { makePrimary?: boolean },
  ): Promise<{ ok: boolean; error?: string }> => {
    if (!base || matchingRef.current || saving || connection._request_scope_conflict) return { ok: false }
    const makePrimary = Boolean(options?.makePrimary)
    matchingRef.current = true
    setMatching(true)
    setError('')
    try {
      const discovered = beginExperience('model_discovery', discoveryProperties(connection, 'manual'))
      const cached = lists[connection.id]
      const list = (makePrimary && cached && !cached.preview && cached.models.length > 0)
        ? cached
        : await modelSettingsApi.discover({ ...connection, custom_models: [] }, true).catch(e => {
            discovered('failed', {}, e)
            throw e
          })
      discovered('completed', { source: list.source, preview: !!list.preview, has_warning: !!list.warning, result_count: list.models.length })
      if (!alive.current) return { ok: false }
      let next = recommendProviderSetup(base, connection, list, { replaceExisting: makePrimary })
      // Some named providers permit chat but do not expose an account list. Probe one
      // analysis candidate before using it. A catalog preview never enables optional services.
      if (!next && list.preview && !connection.enabled_model_ids && getProvider(connection.provider)?.candidates.analysis.length) {
        const draft = { ...base, analysis: base.analysis?.connection_id === connection.id ? base.analysis : logic.cleanBinding(connection.id) }
        const binding = quickConnectPatch(draft)?.analysis || draft.analysis
        if (binding?.model && !isImageMarker(binding.model)) {
          const previewNext = syncFollowingCover(base, {
            ...base,
            analysis: binding,
            ...(makePrimary ? {
              vision: null,
              cover: null,
              cover_enabled: false,
              cover_follows_analysis: false,
              transcription: { provider: 'whisper_local' as const, model: 'base', model_source: 'preset' as const },
            } : {}),
          })
          next = makePrimary ? previewNext : preserveFixedAssignments(base, previewNext)
        }
      }
      if (!next || (!next.analysis?.model && placement !== 'settings_model')) throw new Error(t('无法自动匹配剪辑模型。请检查密钥，或手动选择模型。'))
      const proposed: ModelSettings = next
      if (requireCloudTranscription && proposed.transcription?.provider !== 'cloud') {
        throw new Error(t('连接支持语音识别的服务商后，即可继续导入。'))
      }
      const target = (['analysis', 'vision', 'transcription', 'cover'] as const).map(role => ({
        role, binding: proposed[role],
      })).find(({ binding }) => binding?.connection_id === connection.id && binding.model)
      if (!target?.binding) {
        // The account can still be saved when every available purpose is manually assigned elsewhere.
        if (placement === 'settings_model' && base.analysis?.model) {
          setLists(old => ({ ...old, [connection.id]: list }))
          return await save(undefined, proposed)
        }
        throw new Error(t('无法自动匹配剪辑模型。请检查密钥，或手动选择模型。'))
      }
      const vision = probeVision(proposed, target.role, { ...lists, [connection.id]: list })
      const value = await probe(connection, target.binding.model, vision, target.role)
      if (!alive.current) return { ok: false }
      emitValidation(connection, value)
      if (!passed(value)) {
        const targetModel = target.binding.model
        setSettings(old => old ? logic.applyValidation(old, connection.id, value, targetModel, target.role, vision) : old)
        setSuggestedModelFix(extractSuggestedFix(connection, target.role, targetModel, value))
        throw new Error(failureCopy(value, targetModel))
      }
      setSuggestedModelFix(current => (current?.connectionId === connection.id ? null : current))
      const effectiveModel = value.validated_model || target.binding.model
      const resolvedNext: ModelSettings = (value.validated_model && (target.role === 'analysis' || target.role === 'vision'))
        ? {
            ...proposed,
            [target.role]: {
              ...target.binding,
              model: effectiveModel,
              model_source: 'preset',
            },
          }
        : proposed
      const verified = logic.applyValidation(resolvedNext, connection.id, value, effectiveModel, target.role, vision)
      setLists(old => ({ ...old, [connection.id]: list }))
      const saved = await save(undefined, verified, { connectionId: connection.id, list })
      if (!saved.ok || saved.validationFailed) return { ok: false, error: saved.issue ? issueText(saved.issue) : t('保存失败，请重试') }
      if (makePrimary) {
        const preset = getProvider(connection.catalog_provider_id || connection.provider)
        const providerLabel = preset ? displayNameOf(preset) : (connection.name || connection.provider)
        acToast.success({ key: MODEL_SETTINGS_SAVE_TOAST_KEY, content: t('settings.overview.switched_provider', { provider: t(providerLabel) }) })
      } else {
        acToast.success({ key: MODEL_SETTINGS_SAVE_TOAST_KEY, content: t('settings.providers.auto_configured_ready') })
      }
      return { ok: true }
    } catch (e) {
      const text = errorText(e)
      setError(text)
      return { ok: false, error: text }
    } finally {
      matchingRef.current = false
      if (alive.current) setMatching(false)
    }
  }

  const validateCatalogConnection = async (connection: Connection, model: string) => {
    if (!settings || !connection.base_url.trim() || !model.trim()) return
    const version = versions.current[connection.id] || 0
    setTesting(true)
    try {
      const result = await probe(connection, model, false, 'analysis')
      if (!alive.current || (versions.current[connection.id] || 0) !== version) return
      emitValidation(connection, result)
      setSettings(old => old && logic.applyValidation(old, connection.id, result, model))
      setDirty(true)
      if (passed(result)) {
        acceptWarning(connection.id, result)
        backfillModels(connection, result)
        void discover(connection, true, 'manual')
      } else acceptWarning(connection.id, result)
    } finally { setTesting(false) }
  }

  const cancelTrial = () => {
    trialAbortRef.current?.abort()
    trialAbortRef.current = null
    setTesting(false)
    setTestingKind(null)
  }

  const testCatalogProvider = async (
    presetId: string,
    draft?: Partial<Connection>,
    probeKind: 'quick' | 'trial' = 'quick',
  ) => {
    if (!settings) return
    const preset = catalogPreset(presetId)
    if (!preset) return
    const existing = draft?.id ? settings.connections.find(row => row.id === draft.id) : undefined
    const ensured = existing
      ? { settings, connection: existing }
      : ensureCatalogConnection(settings, preset)
    let next = existing && !settings.analysis && preset.capabilities.includes('language')
      ? assignAnalysis(settings, existing)
      : ensured.settings
    let connection = ensured.connection
    if (!connection || connection._request_scope_conflict) return
    if (!existing) {
      const patch: Partial<Connection> = { ...(draft || {}) }
      delete patch.id
      if (!(patch.base_url ?? connection.base_url)?.trim() && preset.base_url) {
        patch.base_url = preset.base_url
      }
      if (Object.keys(patch).length) {
        next = logic.editConnection(next, connection.id, patch)
        connection = next.connections.find(row => row.id === connection!.id) || connection
      }
    }
    const effectiveBaseUrl = (existing ? (draft?.base_url ?? connection.base_url) : connection.base_url).trim()
    if (!effectiveBaseUrl && preset.protocol !== 'local') {
      const text = t('请先填写接口地址。')
      setError(text)
      acToast.error({ key: MODEL_SETTINGS_TEST_TOAST_KEY, content: text })
      replace(next)
      return
    }
    if (!(connection.api_key || '').trim() && !connection.has_key && preset.auth === 'api_key'
        && !((connection.provider === 'compatible' || logic.presetKey(connection) === 'compatible') && hasRequestHeaderAuth(connection))) {
      const text = t('请先填写 API 密钥。')
      setError(text)
      acToast.error({ key: MODEL_SETTINGS_TEST_TOAST_KEY, content: text })
      replace(next)
      return
    }
    replace(next)
    const finish = beginCatalogTest(connection)
    trialAbortRef.current?.abort()
    const controller = new AbortController()
    trialAbortRef.current = controller
    setTesting(true)
    setTestingKind(probeKind)
    try {
      const active = next.analysis?.connection_id === connection.id
      let model = active ? next.analysis?.model : ''
      let available = lists
      let discoverError: unknown = null
      if (!model) {
        try {
          const merged = mergeCustomList(connection, await modelSettingsApi.discover(connection, true))
          available = { ...lists, [connection.id]: merged }
          setLists(old => ({ ...old, [connection!.id]: merged }))
          model = pickRecommendedTestModel(connection, merged)
        } catch (e) {
          discoverError = e
          setListErrors(old => ({ ...old, [connection!.id]: errorText(e) }))
        }
        if (connection.provider !== 'lmstudio') {
          model ||= preset.candidates.analysis[0]
        }
      }
      if (!model) {
        if (discoverError) {
          const errorCode = codeFromRequestError(discoverError, { emptyKey: false })
          const text = errorText(discoverError)
          finish('failed', { error_code: errorCode }, discoverError)
          setError(text)
          acToast.error({ key: MODEL_SETTINGS_TEST_TOAST_KEY, content: text })
          return
        }
        const text = t('请先选择模型')
        finish('blocked', { reason: 'model', error_code: 'model_not_found' })
        setError(text)
        acToast.error({ key: MODEL_SETTINGS_TEST_TOAST_KEY, content: text })
        return
      }
      const vision = active && probeVision(next, 'analysis', available)
      const value = await probe(connection, model, vision, 'analysis', probeKind, controller.signal)
      if (controller.signal.aborted) return
      const effectiveModel = (passed(value) && value.validated_model) ? value.validated_model : model
      const testedModel = t('settings.providers.test_model', { model: effectiveModel })
      emitValidation(connection, value)
      const appliedBase = logic.applyValidation(settingsRef.current || next, connection.id, value, effectiveModel, 'analysis', vision)
      const testedEntry = available[connection.id]?.models.find(row => row.id === effectiveModel)
      const shouldBindFallback = passed(value) && (
        !appliedBase.analysis?.model
        || (Boolean(value.validated_model) && appliedBase.analysis.connection_id === connection.id && appliedBase.analysis.model === model)
      )
      const applied: ModelSettings = shouldBindFallback
        ? {
            ...appliedBase,
            analysis: {
              connection_id: connection.id,
              model: effectiveModel,
              capability: testedEntry?.capability === 'multimodal' || testedEntry?.capability === 'text' ? testedEntry.capability : 'auto',
              model_source: 'preset',
            },
          }
        : appliedBase
      replace(applied)
      finish(passed(value) ? 'completed' : 'failed', { config_source: value.config_source, ...(passed(value) ? {} : connectionTestFailure(value)) })
      if (passed(value)) {
        setSuggestedModelFix(current => (current?.connectionId === connection.id ? null : current))
        const normalized = { ...connection, base_url: value.normalized_base_url || connection.base_url }
        backfillModels(normalized, value)
        if (probeKind === 'trial' && value.trial_passed === false) {
          acToast.warning({ key: MODEL_SETTINGS_TEST_TOAST_KEY, content: testedModel + ' · ' + t('未通过试跑') })
        } else {
          acToast.success({ key: MODEL_SETTINGS_TEST_TOAST_KEY, content: testedModel + ' · ' + t('连接正常') })
        }
        acceptWarning(connection.id, value)
        setError('')
      } else {
        setSuggestedModelFix(extractSuggestedFix(connection, 'analysis', model, value))
        acceptWarning(connection.id, value)
        const text = testedModel + ' · ' + failureCopy(value, model)
        setError(text)
        acToast.error({ key: MODEL_SETTINGS_TEST_TOAST_KEY, content: text })
      }
    } catch (e) {
      if ((e as { name?: string })?.name === 'AbortError' || controller.signal.aborted) return
      const errorCode = codeFromRequestError(e, { emptyKey: !connection.api_key && !connection.has_key })
      finish('failed', { error_code: errorCode }, e)
      acToast.error({ key: MODEL_SETTINGS_TEST_TOAST_KEY, content: errorText(e) })
    } finally {
      if (trialAbortRef.current === controller) trialAbortRef.current = null
      setTesting(false)
      setTestingKind(null)
    }
  }

  const applyKeyGuide = async (request: KeyGuideRequest) => {
    const current = settingsRef.current
    if (!current) return { ok: false }
    const custom = request.providerId === CUSTOM_PROVIDER_ID
    const preset = custom ? undefined : getProvider(request.providerId)
    if (!custom && !preset) return { ok: false }
    const endpoints: GuideEndpoint[] = current.connections.map(connection => ({
      id: connection.id,
      providerId: connection.provider,
      baseUrl: connection.base_url || '',
      apiKey: connection.api_key,
      hasKey: !!connection.has_key,
    }))
    const plan = planPlacement({
      endpoints,
      providerId: request.providerId,
      apiKey: request.apiKey,
      baseUrl: request.baseUrl,
      overwrite: request.overwrite,
      officialBaseUrl: preset?.base_url || '',
    })
    if (plan.action === 'blocked') {
      setError(t('settings.key_guide.keep'))
      acToast.error({ key: MODEL_SETTINGS_SAVE_TOAST_KEY, content: t('settings.key_guide.keep') })
      return { ok: false, blocked: true }
    }
    let next = current
    let connectionId = ''
    if (plan.action === 'create' && plan.custom) {
      const draft = {
        ...emptyDraft(),
        name: plan.name,
        base_url: plan.baseUrl,
        api_key: plan.apiKey,
        ...(!current.analysis ? { models: [emptyOffer('gpt-4o-mini')] } : {}),
      }
      next = applyCustomProvider(current, draft)
      connectionId = next.connections[next.connections.length - 1]?.id || ''
    } else if (plan.action === 'create' && preset) {
      const draft = catalogDraftConnection(preset, crypto.randomUUID())
      if (!draft) return { ok: false }
      connectionId = draft.id
      const connection = { ...draft, api_key: plan.apiKey, has_key: true }
      next = { ...current, connections: [...current.connections, connection] }
      if (!next.analysis && preset.capabilities.includes('language')) next = assignAnalysis(next, connection)
    } else if (plan.action === 'unchanged') {
      connectionId = plan.connectionId
    } else if (plan.action === 'update') {
      connectionId = plan.connectionId
      const patch: Partial<Connection> = { api_key: plan.apiKey }
      if (plan.baseUrl) patch.base_url = plan.baseUrl
      next = logic.editConnection(current, plan.connectionId, patch)
    }
    const connection = next.connections.find(item => item.id === connectionId)
    if (connection && preset?.capabilities.includes('language') && (!next.analysis || next.analysis.connection_id === connection.id)
        && !next.analysis?.model) {
      const binding = logic.cleanBinding(connection.id)
      const model = request.model?.trim() || preset.default_model || preset.candidates.analysis[0]
      next = { ...next, analysis: { ...binding, model: model || '', model_source: request.model?.trim() ? 'user' : 'preset' } }
      if (!model) {
        try {
          const list = await modelSettingsApi.discover(connection, true)
          const matched = recommendProviderSetup(next, connection, list)
          if (matched?.analysis) next = { ...next, analysis: matched.analysis }
          setLists(old => ({ ...old, [connection.id]: list }))
        } catch {
          // Keep the draft editable. The normal save guard asks for a manual model ID.
        }
      }
    }
    const bound = logic.validationTargets(next).some(item => item.connection.id === connectionId)
    if (connection && !bound) {
      const model = preset?.default_model || preset?.candidates?.analysis?.[0] || request.model?.trim() || (custom ? 'gpt-4o-mini' : '')
      if (model) {
        const result = await probe(connection, model, false, 'analysis')
        emitValidation(connection, result)
        next = logic.applyValidation(next, connection.id, result, model)
        if (!passed(result)) setError(failureCopy(result, model))
      }
    }
    const selectId = custom ? `custom:${connectionId}` : request.providerId
    if (connectionId && selectId) stagePendingSelect(selectId)
    settingsRef.current = next
    replace(next)
    const outcome = await save(undefined, next, undefined, true)
    return { ok: outcome.ok, blocked: false, connectionId }
  }

  const applySuggestedModelFix = async () => {
    const fix = suggestedModelFix
    const current = settingsRef.current
    if (!fix || !current) return { ok: false }
    const connection = current.connections.find(c => c.id === fix.connectionId)
    if (!connection) return { ok: false }
    setSaving(true)
    setError('')
    let result: ValidationResult
    try {
      result = await probe(connection, fix.recommendedModel, fix.role === 'vision', fix.role)
    } finally {
      setSaving(false)
    }
    if (!alive.current) return { ok: false }
    emitValidation(connection, result)
    if (!passed(result)) {
      const nextFix = extractSuggestedFix(connection, fix.role, fix.recommendedModel, result)
      setSuggestedModelFix(nextFix)
      const text = failureCopy(result, fix.recommendedModel)
      setError(text)
      acToast.error({ key: MODEL_SETTINGS_TEST_TOAST_KEY, content: text })
      return { ok: false, validationFailed: true }
    }
    const effectiveModel = result.validated_model || fix.recommendedModel
    const next: ModelSettings = {
      ...current,
      [fix.role]: {
        connection_id: connection.id,
        model: effectiveModel,
        capability: fix.role === 'vision' ? 'multimodal' : 'auto',
        model_source: 'preset',
      },
    }
    const verified = logic.applyValidation(next, connection.id, result, effectiveModel, fix.role, fix.role === 'vision')
    setSuggestedModelFix(null)
    setError('')
    replace(verified)
    return await save(undefined, verified, undefined, true)
  }

  return {
    configureProvider,
    validateCatalogConnection,
    cancelTrial,
    testCatalogProvider,
    applyKeyGuide,
    applySuggestedModelFix,
  }
}
