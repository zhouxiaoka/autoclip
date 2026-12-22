import { requestOptionsIssue } from './requestOptions'
import { useEffect, useRef, useState } from 'react'
import { acToast } from '../../ui/toast'
import { t } from '../../i18n'
import { errorText } from '../studio/api'
import { beginDebouncedEditDiscovery, beginExperience, claimModelSettingsLoad, connectionSignature, shouldReportModelDiscovery, trackProviderValidation, type Placement } from '../../analytics/experience'
import { codeFromRequestError } from '../../analytics/connectionTestCode'
import { trackProviderConnectionSaved, type ProviderSavePlacement } from '../../analytics/events'
import { telemetryProvider } from '../../analytics/successRateContract'
import { findDynamicProvider, findDynamicProviderByHost, isTrustedSponsorId } from './sponsorPromoState'
import { PROVIDERS, type ProviderKey } from './providers'
import { bindingCapability, modelSettingsApi, type Connection, type ModelList, type ModelSettings } from './modelSettingsApi'
import { applyModelDefaults } from './modelDefaults'
import { slotTelemetry } from './defaultModelSlots'
import * as logic from './modelSettingsLogic'
import { matchedCatalogPreset, unsavedConnectionIds as computeUnsavedConnectionIds } from './providerCatalogView'
import type { Role, SaveIssue } from './modelSettingsLogic'
import { passed, telemetryHost, validationCopy, VISION_HINT_KEY, type ValidationResult } from './providerAccess'
import {
  connectionTestFailure,
  extractSuggestedFix,
  failureCopy,
  issueText,
  probeSignature,
  probeVision,
  roleLabel,
  type SuggestedModelFix,
} from './modelSettingsHelpers'
import { createConnectionActions } from './modelSettingsConnectionActions'
import { createCatalogActions } from './modelSettingsCatalogActions'
import { mergeCustomList } from './customProvider'
import { notifySettingsSaved } from '../studio/settingsReturn'
import { saveToast } from './keyGuide'
import { registerKeyGuideApplier, takePendingRequest } from './keyGuideBus'

export { issueText, roleLabel, type SuggestedModelFix }

const MODEL_SETTINGS_SAVE_TOAST_KEY = 'model-settings-save'
const MODEL_SETTINGS_TEST_TOAST_KEY = 'model-settings-test'

export type ModelSettingsStore = ReturnType<typeof useModelSettings>

/**
 * One editable copy of the AI model document, shared by the settings page and the first-run card.
 * Editing a key or address triggers one debounced discovery; recommendations fill empty slots only.
 */
export function useModelSettings(placement: Placement = 'settings_model', requireCloudTranscription = false) {
  const [settings, setSettings] = useState<ModelSettings | null>(null)
  const [lists, setLists] = useState<Record<string, ModelList>>({})
  const [busy, setBusy] = useState<Record<string, boolean>>({})
  const [listErrors, setListErrors] = useState<Record<string, string>>({})
  const [dirty, setDirtyState] = useState(false)
  // A save can navigate before React commits its next render.
  const dirtyRef = useRef(false)
  const editVersion = useRef(0)
  const setDirty = (value: boolean) => { if (value) editVersion.current++; dirtyRef.current = value; setDirtyState(value) }
  const [conflicted, setConflicted] = useState(false)
  const [saving, setSaving] = useState(false)
  const [matching, setMatching] = useState(false)
  const matchingRef = useRef(false)
  const [testing, setTesting] = useState(false)
  const [testingKind, setTestingKind] = useState<'quick' | 'trial' | null>(null)
  const [lastTrialByConnection, setLastTrialByConnection] = useState<Record<string, ValidationResult>>({})
  const trialAbortRef = useRef<AbortController | null>(null)
  const [error, setError] = useState('')
  const [suggestedModelFix, setSuggestedModelFix] = useState<SuggestedModelFix | null>(null)
  const [testWarning, setTestWarning] = useState<{ id: string; text: string } | null>(null)
  const [keyHints, setKeyHints] = useState<Record<string, string>>({})
  const versions = useRef<Record<string, number>>({})
  const alive = useRef(true)
  // First-run discovery may suggest a cover. Reopening a saved document preserves an unassigned slot.
  const autoCover = useRef(false)
  const settingsRef = useRef(settings)
  const listsRef = useRef(lists)
  listsRef.current = lists
  settingsRef.current = settings
  const tested = useRef(new Map<string, string>())
  const savedRef = useRef<ModelSettings | null>(null)
  const loadSession = useRef(0)
  // Signature of the last loaded or saved document. The post-load rediscovery is not an edit.
  const loadedSignature = useRef<string | null>(null)

  const summary = (value: ModelSettings) => ({
    placement, provider: telemetryProvider(logic.mainConnection(value)?.provider),
    changed_connections: JSON.stringify(savedRef.current?.connections) !== JSON.stringify(value.connections), mode: value.saved ? 'update' : 'initial', analysis_mode: value.analysis_mode,
    analysis_configured: !!value.analysis?.model, vision_configured: !!value.vision?.model,
    cover_configured: !!value.cover?.model, transcription_configured: !!value.transcription?.model,
    transcription_mode: value.transcription?.provider || 'unknown', cover_mode: value.cover_enabled && value.cover?.model ? 'ai' : 'frame',
    cover_separate: !!value.cover && value.cover.connection_id !== value.analysis?.connection_id,
    ...slotTelemetry(value, lists),
    ...Object.fromEntries(['analysis', 'vision', 'cover', 'transcription'].map(role => [
      `changed_${role}`, JSON.stringify(savedRef.current?.[role as Role]) !== JSON.stringify(value[role as Role]),
    ])),
  })

  const update = (patch: Partial<ModelSettings>) => {
    setSettings(old => old ? { ...old, ...patch } : old)
    if (!conflicted) setError('')
    setDirty(true)
  }
  const replace = (next: ModelSettings) => { setSettings(next); setDirty(true); setError('') }

  const discoveryProperties = (connection: Connection, trigger: 'load' | 'edit' | 'provider_change' | 'manual') =>
    ({ placement, provider: telemetryProvider(connection.provider), trigger })

  const discover = async (connection: Connection, refresh = false, trigger: 'load' | 'edit' | 'provider_change' | 'manual' = 'manual') => {
    if (connection._request_scope_conflict || (connection.provider === 'compatible' && !connection.base_url)) return
    if (trigger === 'edit' && connection._host_changed_key_cleared) return
    const reported = discoveryProperties(connection, trigger)
    const finish: (outcome: 'completed' | 'failed' | 'blocked', extra?: Record<string, unknown>, error?: unknown) => void =
      shouldReportModelDiscovery(trigger, connectionSignature(settingsRef.current), loadedSignature.current)
        ? (trigger === 'edit' ? beginDebouncedEditDiscovery(reported) : beginExperience('model_discovery', reported))
        : () => {}
    const version = (versions.current[connection.id] || 0) + 1
    versions.current[connection.id] = version
    setBusy(old => ({ ...old, [connection.id]: true }))
    try {
      const result = await modelSettingsApi.discover(connection, refresh)
      if (!alive.current || versions.current[connection.id] !== version) return
      const merged = mergeCustomList(connection, result)
      const before = settingsRef.current
      const after = before && !merged.preview ? applyModelDefaults(before, connection, merged.models, autoCover.current) : before
      finish('completed', { source: merged.source, preview: !!merged.preview, has_warning: !!merged.warning, result_count: merged.models.length, defaults_applied: JSON.stringify(before) !== JSON.stringify(after) })
      setLists(old => ({ ...old, [connection.id]: merged }))
      setListErrors(old => { const next = { ...old }; delete next[connection.id]; return next })
      setSettings(old => old && !merged.preview ? applyModelDefaults(old, connection, merged.models, autoCover.current) : old)
    } catch (e) {
      if (alive.current && versions.current[connection.id] === version) { finish('failed', {}, e); setListErrors(old => ({ ...old, [connection.id]: errorText(e) })) }
    } finally {
      if (alive.current && versions.current[connection.id] === version) setBusy(old => ({ ...old, [connection.id]: false }))
    }
  }

  const load = async () => {
    setError('')
    try {
      const value = logic.prepareLoaded(await modelSettingsApi.get())
      if (!alive.current) return
      if (claimModelSettingsLoad(placement, value)) beginExperience('model_settings_load', { placement })('completed')
      loadedSignature.current = connectionSignature(value)
      loadSession.current++
      tested.current.clear()
      savedRef.current = value
      setDirty(false); setConflicted(false)
      autoCover.current = !value.saved && !value.prefer_local_cover && !value.cover
      setSettings(value)
      setLists(old => {
        const next = { ...old }
        value.connections.forEach(connection => {
          if (connection.custom_models?.length) next[connection.id] = mergeCustomList(connection, next[connection.id])
        })
        return next
      })
      value.connections.forEach(c => { void discover(c, false, 'load') })
    } catch (e) { if (alive.current) { beginExperience('model_settings_load', { placement })('failed', {}, e); setError(errorText(e)) } }
  }
  useEffect(() => { alive.current = true; void load(); return () => { alive.current = false } }, [])

  const signature = connectionSignature(settings)
  useEffect(() => {
    if (!settings) return
    settings.connections.forEach(c => {
      if (c._host_changed_key_cleared) versions.current[c.id] = (versions.current[c.id] || 0) + 1
    })
    const timer = window.setTimeout(() => settingsRef.current?.connections.forEach(c => {
      if (c._host_changed_key_cleared) return
      void discover(c, false, 'edit')
    }), 650)
    return () => window.clearTimeout(timer)
  }, [signature])

  useEffect(() => {
    if (!dirty) return
    const warn = (e: BeforeUnloadEvent) => { e.preventDefault(); e.returnValue = '' }
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [dirty])

  const emitValidation = (connection: Connection, result: ValidationResult) => {
    const provider = telemetryProvider(connection.provider)
    trackProviderValidation({
      provider,
      base_url_host: result.base_url_host || telemetryHost(connection.base_url),
      result: passed(result) ? 'success' : 'failed',
      probe_kind: result.probe_kind || 'quick',
      ...(typeof result.trial_context_ok === 'boolean' ? { trial_context_ok: result.trial_context_ok } : {}),
      ...(typeof result.trial_rate_limited === 'boolean' ? { trial_rate_limited: result.trial_rate_limited } : {}),
      ...(typeof result.trial_json_ok === 'boolean' ? { trial_json_ok: result.trial_json_ok } : {}),
      ...(typeof result.trial_avg_ms === 'number' ? { trial_avg_ms: result.trial_avg_ms } : {}),
      ...(passed(result) ? {} : { upstream_error_type: result.error_type || 'unknown' }),
    })
    if (result.key_hint) setKeyHints(old => ({ ...old, [connection.id]: result.key_hint as string }))
    if (result.probe_kind === 'trial') {
      setLastTrialByConnection(old => ({ ...old, [connection.id]: result }))
    }
  }

  /** Validate, persist, and report the first blocking problem so the caller can scroll to it.
   * `patch` is merged first so a click can persist a choice made in the same turn as this save.
   * `base` is an already-built document (key guide) so save does not close over a stale render. */
  const save = async (patch?: Partial<ModelSettings>, base?: ModelSettings, checked?: { connectionId: string; list: ModelList }, validateConnections = placement !== 'settings_model'): Promise<{ ok: boolean; issue?: SaveIssue; validationFailed?: boolean; returned?: boolean }> => {
    const source = base ?? settings
    if (!source) return { ok: false }
    const merged = logic.repairDanglingSecondarySlots(patch ? { ...source, ...patch } : source)
    const savedEditVersion = editVersion.current
    if (merged.connections.some(row => row._request_scope_conflict)) {
      setError(t('设置已在另一处修改，请重新载入后再保存。'))
      return { ok: false }
    }
    const currentLists = checked ? { ...lists, [checked.connectionId]: checked.list } : lists
    const allowAccountOnly = placement === 'settings_model' && (!validateConnections || !merged.analysis)
    const preIssue = logic.saveIssue(merged, allowAccountOnly)
    const current = (preIssue?.role === 'analysis' && (preIssue.reason === 'provider' || preIssue.reason === 'model'))
      ? logic.autoBindReadyAnalysis(merged, currentLists)
      : merged
    if (!checked && (patch || base || current !== merged)) setSettings(current)
    const finish = beginExperience('provider_configuration_save', summary(current))
    if (current.connections.some(c => requestOptionsIssue(c))) {
      const text = t('自定义请求设置无效，请检查 JSON 和保留字段。')
      finish('blocked', { error_code: 'validation' }); setError(text); acToast.error({ key: MODEL_SETTINGS_SAVE_TOAST_KEY, content: text })
      return { ok: false }
    }
    const rawIssue = logic.saveIssue(current, allowAccountOnly)
    const issue: SaveIssue | null =
      rawIssue?.role === 'analysis' && rawIssue.reason === 'provider' && current.connections.length > 0
        ? { role: 'analysis', reason: current.connections.some(c => logic.connectionReady(c)) ? 'model' : 'key' }
        : rawIssue
    if (issue) { finish('blocked', { reason: issue.reason, role: issue.role, error_code: 'validation' }); const text = issueText(issue); setError(text); acToast.error({ key: MODEL_SETTINGS_SAVE_TOAST_KEY, content: text }); return { ok: false, issue } }
    setSaving(true); setError('')
    try {
      let next = current
      let warned = ''
      const noticed: Array<{ id: string; status?: string; errorType?: string }> = []
      const targets = validateConnections ? logic.validationTargets(next) : []
      for (const { role, connection, model } of targets) {
        const vision = probeVision(next, role, currentLists)
        const sig = probeSignature(connection, model, vision, role)
        const previous = savedRef.current
        const oldConnection = previous && logic.connectionOf(previous, role)
        const savedSignature = previous && oldConnection?.validation_status === 'ok'
          ? probeSignature(oldConnection, previous[role]?.model || '', probeVision(previous, role, currentLists), role)
          : undefined
        if (connection.validation_status === 'ok' && sig === (tested.current.get(connection.id) ?? savedSignature)) continue
        const result = await connectionActions.probe(connection, model, vision, role)
        emitValidation(connection, result)
        const effectiveModel = (passed(result) && result.validated_model && (role === 'analysis' || role === 'vision'))
          ? result.validated_model
          : model
        if (effectiveModel !== model && (role === 'analysis' || role === 'vision') && next[role]) {
          next = {
            ...next,
            [role]: {
              ...next[role]!,
              model: effectiveModel,
              model_source: 'preset',
            },
          }
        }
        next = logic.applyValidation(next, connection.id, result, effectiveModel, role, vision)
        const row = next.connections.find(item => item.id === connection.id)
        if (row) noticed.push({ id: row.id, status: row.validation_status, errorType: row.validation_error_type })
        if (passed(result)) {
          setSuggestedModelFix(cur => (cur?.connectionId === connection.id ? null : cur))
          const text = connectionActions.acceptWarning(connection.id, result)
          if (text) warned = text
          const normalized = { ...connection, base_url: result.normalized_base_url || connection.base_url }
          if (role === 'analysis' || role === 'vision') connectionActions.backfillModels(normalized, result)
          else void discover(normalized, true, 'manual')
        } else {
          const autoVisionMiss = role === 'analysis' && next.analysis_mode !== 'visual'
            && (result.error_type === 'vision_unsupported' || result.error_code === 'vision_unsupported')
          connectionActions.acceptWarning(connection.id, result)
          if (!autoVisionMiss) {
            setSuggestedModelFix(extractSuggestedFix(connection, role, model, result))
            setError(failureCopy(result, model))
            if (checked) { finish('failed', connectionTestFailure(result)); return { ok: false, validationFailed: true } }
          }
        }
        if (!checked && editVersion.current === savedEditVersion) setSettings(next)
      }
      for (const connection of next.connections) {
        if (noticed.some(item => item.id === connection.id)) continue
        const previous = savedRef.current?.connections.find(item => item.id === connection.id)
        const keyChanged = (connection.api_key || '') !== (previous?.api_key || '')
        if (!keyChanged) continue
        if (connection.validation_status === 'failed' || connection.validation_status === 'transient') {
          noticed.push({ id: connection.id, status: connection.validation_status, errorType: connection.validation_error_type })
        }
      }
      const toast = saveToast(noticed)
      const previousConnections = savedRef.current?.connections || []
      const baselineForSave = savedRef.current ? logic.forSave(savedRef.current) : undefined
      const value = await modelSettingsApi.save(logic.forSave(next), baselineForSave).catch(async (saveErr) => {
        const isConflict = (saveErr as { response?: { status?: number } })?.response?.status === 409
        if (!isConflict) throw saveErr
        // Single bounded 409 recovery: reload latest server revision, rebase user edits, retry once.
        const fresh = await modelSettingsApi.get()
        const rebased = logic.mergeSavedSettings(savedRef.current || next, next, fresh)
        return modelSettingsApi.save(logic.forSave(rebased), logic.forSave(fresh))
      })
      const savePlacement: ProviderSavePlacement =
        placement === 'home_setup' ? 'home_setup' : placement === 'import_card' ? 'import_card' : 'settings'
      for (const connection of next.connections) {
        const prev = previousConnections.find(item => item.id === connection.id)
        const changed = !prev
          || (connection.api_key || '') !== (prev.api_key || '')
          || connection.provider !== prev.provider
          || (connection.base_url || '') !== (prev.base_url || '')
        if (!changed) continue
        const rawProvider = (connection.provider || '').trim().toLowerCase()
        const catalogId = (connection.catalog_provider_id || '').trim().toLowerCase()
        const preset = rawProvider in PROVIDERS ? PROVIDERS[rawProvider as ProviderKey] : undefined
        const host = telemetryHost(connection.base_url)
        const dynamicMatch = findDynamicProvider(catalogId || rawProvider) || findDynamicProviderByHost(connection.base_url)
        const matchedPreset = !dynamicMatch ? matchedCatalogPreset(connection) : undefined
        const hostBuiltinSponsor = matchedPreset && (matchedPreset.sponsor || isTrustedSponsorId(matchedPreset.id))
          ? matchedPreset.id
          : undefined
        const sponsorId = dynamicMatch?.id
          || (isTrustedSponsorId(catalogId) ? catalogId : undefined)
          || (isTrustedSponsorId(rawProvider) || preset?.sponsor ? rawProvider : undefined)
          || hostBuiltinSponsor
        const isSponsor = Boolean(sponsorId)
        trackProviderConnectionSaved({
          provider: connection.provider,
          is_sponsor: isSponsor,
          ...(sponsorId ? { sponsor_id: sponsorId } : {}),
          placement: savePlacement,
          base_url_host: host,
        })
      }
      const pendingEdits = editVersion.current !== savedEditVersion
      setSettings(latest => pendingEdits && latest ? logic.mergeSavedSettings(next, latest, value) : value)
      setDirty(pendingEdits); setConflicted(false); autoCover.current = false
      loadedSignature.current = connectionSignature(value)
      finish('completed')
      tested.current.clear()
      savedRef.current = value
      if (toast.kind === 'invalid') acToast.error({ key: MODEL_SETTINGS_SAVE_TOAST_KEY, content: `${t('settings.key_guide.invalid_saved')} ${validationCopy(toast.errorType)}`.trim() })
      else if (toast.kind === 'failed') acToast.error({ key: MODEL_SETTINGS_SAVE_TOAST_KEY, content: validationCopy(toast.errorType) || t('settings.key_guide.invalid_saved') })
      else if (toast.kind === 'unverified') acToast.warning({ key: MODEL_SETTINGS_SAVE_TOAST_KEY, content: t('settings.key_guide.unverified') })
      else if (!checked) acToast.success({ key: MODEL_SETTINGS_SAVE_TOAST_KEY, content: t('已保存') })
      const failed = logic.hasFailedSelection(value)
      const visionFailed = logic.visionFollowLacksCapability(next, currentLists) || logic.visionFollowLacksCapability(value, currentLists)
      if (visionFailed && !failed) setError(t(VISION_HINT_KEY))
      const returned = !pendingEdits && Boolean(value.analysis?.model) && !failed && !visionFailed
      if (warned && (placement !== 'settings_model' || returned)) {
        acToast.warning({ key: 'model-settings-save-warn', content: warned })
      }
      if (returned) notifySettingsSaved()
      return { ok: true, validationFailed: failed || visionFailed, returned }
    } catch (e) {
      finish('failed', {}, e)
      const conflict = (e as { response?: { status?: number } })?.response?.status === 409
      setConflicted(conflict)
      setError(conflict ? t('设置已在另一处修改，请重新载入后再保存。') : errorText(e))
      return { ok: false }
    } finally { setSaving(false) }
  }

  const connectionActions = createConnectionActions({
    settings, lists, alive, autoCover, versions, tested,
    setLists, setBusy, setListErrors, setTestWarning,
    update, replace, discover, save,
  })

  const beginCatalogTest = (connection: Connection) =>
    beginExperience('provider_connection_test', {
      placement,
      provider: telemetryProvider(connection.provider),
      base_url_host: telemetryHost(connection.base_url),
      capability: 'auto',
    })

  const catalogActions = createCatalogActions({
    placement, requireCloudTranscription, settings, lists, saving, suggestedModelFix,
    alive, matchingRef, settingsRef, versions, trialAbortRef,
    setSettings, setLists, setListErrors, setError, setSaving, setMatching,
    setTesting, setTestingKind, setSuggestedModelFix, setDirty, replace,
    discoveryProperties, beginCatalogTest, discover,
    probe: connectionActions.probe,
    emitValidation,
    acceptWarning: connectionActions.acceptWarning,
    backfillModels: connectionActions.backfillModels,
    save,
  })

  const test = async (role: Role = 'analysis', probeKind: 'quick' | 'trial' = 'quick') => {
    const connection = settings && logic.connectionOf(settings, role)
    const binding = settings?.[role]
    if (!settings || !binding?.model || !connection || (role === 'transcription' && settings.transcription?.provider !== 'cloud')) return
    const capability = role === 'analysis' || role === 'vision' ? bindingCapability(settings[role], lists) : 'auto'
    const finish = beginExperience('provider_connection_test', {
      placement,
      provider: telemetryProvider(connection.provider),
      base_url_host: telemetryHost(connection.base_url),
      capability,
    })
    trialAbortRef.current?.abort()
    const controller = new AbortController()
    trialAbortRef.current = controller
    setTesting(true)
    setTestingKind(probeKind)
    try {
      const vision = probeVision(settings, role, lists)
      const value = await connectionActions.probe(connection, binding.model, vision, role, role === 'analysis' ? probeKind : 'quick', controller.signal)
      emitValidation(connection, value)
      replace(logic.applyValidation(settings, connection.id, value, binding.model, role, vision))
      finish(passed(value) ? 'completed' : 'failed', { config_source: value.config_source, ...(passed(value) ? {} : connectionTestFailure(value)) })
      if (passed(value)) {
        const normalized = { ...connection, base_url: value.normalized_base_url || connection.base_url }
        if (role === 'analysis' || role === 'vision') connectionActions.backfillModels(normalized, value)
        else void discover(normalized, true, 'manual')
        acToast.success({ key: MODEL_SETTINGS_TEST_TOAST_KEY, content: t('连接正常') })
        connectionActions.acceptWarning(connection.id, value)
        setError('')
      } else {
        connectionActions.acceptWarning(connection.id, value)
        const text = failureCopy(value, binding.model)
        setError(text)
        acToast.error({ key: MODEL_SETTINGS_TEST_TOAST_KEY, content: text })
      }
    } catch (e) {
      if ((e as { name?: string })?.name === 'CanceledError' || (e as { code?: string })?.code === 'ERR_CANCELED') {
        finish('failed', { reason: 'cancelled' })
      } else {
        const errorCode = codeFromRequestError(e, { emptyKey: !connection.api_key && !connection.has_key })
        finish('failed', { error_code: errorCode }, e); acToast.error({ key: MODEL_SETTINGS_TEST_TOAST_KEY, content: errorText(e) })
      }
    } finally {
      if (trialAbortRef.current === controller) trialAbortRef.current = null
      setTesting(false)
      setTestingKind(null)
    }
  }

  const applyRef = useRef(catalogActions.applyKeyGuide)
  applyRef.current = catalogActions.applyKeyGuide
  useEffect(() => registerKeyGuideApplier(request => applyRef.current(request)), [])
  useEffect(() => {
    if (!settings) return
    const request = takePendingRequest()
    if (request) void applyRef.current(request)
  }, [settings])

  const main = settings ? logic.mainConnection(settings) : undefined
  const unsavedConnectionIds = computeUnsavedConnectionIds(settings, savedRef.current)
  const scopeHeld = !!settings?.connections.some(row => row._request_scope_conflict)
  return {
    settings, lists, busy, listErrors, loadSession: loadSession.current, dirty, dirtyRef, conflicted: conflicted || scopeHeld, saving: saving || matching, testing, error: scopeHeld ? t('设置已在另一处修改，请重新载入后再保存。') : error,
    configureProvider: catalogActions.configureProvider,
    switchPrimaryProvider: (connection: Connection) => catalogActions.configureProvider(connection, settingsRef.current, { makePrimary: true }),
    testWarning, setError, suggestedModelFix,
    applySuggestedModelFix: catalogActions.applySuggestedModelFix,
    main, keyHints, unsavedConnectionIds,
    load, discover,
    fetchModels: connectionActions.fetchModels,
    update,
    editConnection: connectionActions.editConnection,
    declareModel: connectionActions.declareModel,
    chooseProvider: connectionActions.chooseProvider,
    addCustomProvider: connectionActions.addCustomProvider,
    ensureCatalogProvider: connectionActions.ensureCatalogProvider,
    assignAnalysisConnection: connectionActions.assignAnalysisConnection,
    validateCatalogConnection: catalogActions.validateCatalogConnection,
    testCatalogProvider: catalogActions.testCatalogProvider,
    selectLocalAsrProvider: connectionActions.selectLocalAsrProvider,
    setTranscriptionLocal: connectionActions.setTranscriptionLocal,
    setCoverSeparate: connectionActions.setCoverSeparate,
    setCoverEnabled: connectionActions.setCoverEnabled,
    setCoverModel: connectionActions.setCoverModel,
    setVisual: connectionActions.setVisual,
    clearConnectionKey: connectionActions.clearConnectionKey,
    removeConnection: connectionActions.removeConnection,
    save, test,
    cancelTrial: catalogActions.cancelTrial,
    testingKind, lastTrialByConnection,
  }
}
