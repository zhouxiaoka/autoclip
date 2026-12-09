import type { Dispatch, MutableRefObject, SetStateAction } from 'react'
import { t } from '../../i18n'
import { applyCustomProvider, emptyOffer, mergeCustomList, type CustomProviderDraft } from './customProvider'
import { applyModelDefaults } from './modelDefaults'
import { modelSettingsApi, type Connection, type FetchListResult, type ModelList, type ModelSettings } from './modelSettingsApi'
import { classifyProbeRequestError, listedRows, orderedIds, probeSignature } from './modelSettingsHelpers'
import * as logic from './modelSettingsLogic'
import type { Role } from './modelSettingsLogic'
import { enabledModelIds } from './modelVisibility'
import { passed, type ValidationResult } from './providerAccess'
import { assignAnalysis, ensureCatalogConnection, selectLocalAsr, type LocalAsrId } from './providerCatalogView'
import { getProvider } from './providerPresets'
import type { ProviderKey } from './providers'

export interface ConnectionActionsContext {
  settings: ModelSettings | null
  lists: Record<string, ModelList>
  alive: MutableRefObject<boolean>
  autoCover: MutableRefObject<boolean>
  versions: MutableRefObject<Record<string, number>>
  tested: MutableRefObject<Map<string, string>>
  setLists: Dispatch<SetStateAction<Record<string, ModelList>>>
  setBusy: Dispatch<SetStateAction<Record<string, boolean>>>
  setListErrors: Dispatch<SetStateAction<Record<string, string>>>
  setTestWarning: Dispatch<SetStateAction<{ id: string; text: string } | null>>
  update: (patch: Partial<ModelSettings>) => void
  replace: (next: ModelSettings) => void
  discover: (connection: Connection, refresh?: boolean, trigger?: 'load' | 'edit' | 'provider_change' | 'manual') => Promise<void>
  save: (
    patch?: Partial<ModelSettings>,
    base?: ModelSettings,
    checked?: { connectionId: string; list: ModelList },
    validateConnections?: boolean,
  ) => Promise<{ ok: boolean; issue?: logic.SaveIssue; validationFailed?: boolean; returned?: boolean }>
}

export function createConnectionActions(ctx: ConnectionActionsContext) {
  const {
    settings, lists, alive, autoCover, versions, tested,
    setLists, setBusy, setListErrors, setTestWarning,
    update, replace, discover, save,
  } = ctx

  const editConnection = (connection: Connection, patch: Partial<Connection>) => {
    if (!settings) return
    versions.current[connection.id] = (versions.current[connection.id] || 0) + 1
    setTestWarning(current => (current?.id === connection.id ? null : current))
    update(logic.editConnection(settings, connection.id, patch))
    setLists(old => { const next = { ...old }; delete next[connection.id]; return next })
  }

  const declareModel = (connection: Connection, id: string, role: 'analysis' | 'vision' | 'cover' | '') => {
    if (!settings) return
    const current = lists[connection.id]
    const entry = current?.models.find(row => row.id === id)
    if (!entry?.manual_roles || (role && !entry.manual_roles.includes(role))) return
    const offers = (connection.custom_models || []).filter(offer => offer.id !== id)
    if (role) offers.push({
      ...emptyOffer(id), types: role === 'cover' ? ['image'] : ['language'], vision: role === 'vision',
      scenarios: role === 'vision' ? ['analysis', 'vision'] : [role],
    })
    const enabled = new Set(enabledModelIds(settings, connection, current.models))
    if (role) enabled.add(id)
    const next = { ...connection, custom_models: offers, enabled_model_ids: [...enabled] }
    const models = current.models.map(row => row.id !== id ? row : {
      ...row, kind: 'other' as const, capability: null, capability_source: undefined, analysis: false, image: false,
    })
    versions.current[connection.id] = (versions.current[connection.id] || 0) + 1
    setBusy(old => ({ ...old, [connection.id]: false }))
    setLists(old => ({ ...old, [connection.id]: mergeCustomList(next, { ...current, models }) }))
    update({ connections: settings.connections.map(c => c.id === next.id ? next : c) })
  }

  const chooseProvider = (role: Role, provider: ProviderKey) => {
    if (!settings) return
    const result = logic.chooseProvider(settings, role, provider, lists, autoCover.current)
    if (!result.changed) return
    replace(result.settings)
    void discover(result.connection, false, 'provider_change')
  }

  const ensureCatalogProvider = (id: string, patch?: Partial<Connection>, useForAnalysis = false) => {
    if (!settings) return
    const preset = getProvider(id)
    if (!preset) return
    const result = ensureCatalogConnection(settings, preset)
    let next = result.settings
    let connection = result.connection
    if (connection && patch) {
      next = logic.editConnection(next, connection.id, patch)
      connection = next.connections.find(row => row.id === connection!.id)
    }
    if (connection && useForAnalysis) next = assignAnalysis(next, connection)
    if (result.changed || patch || useForAnalysis) {
      if (connection) {
        const cached = lists[connection.id]
        if (cached && !cached.preview) next = applyModelDefaults(next, connection, cached.models, autoCover.current)
      }
      replace(next)
    }
    if (connection) void discover(connection, false, 'provider_change')
    return connection?.id
  }

  const assignAnalysisConnection = (connection: Connection) => {
    if (!settings) return
    let next = assignAnalysis(settings, connection)
    const cached = lists[connection.id]
    if (cached && !cached.preview) next = applyModelDefaults(next, connection, cached.models, autoCover.current)
    replace(next)
  }

  const selectLocalAsrProvider = (id: LocalAsrId) => {
    if (!settings) return
    replace(selectLocalAsr(settings, id))
  }

  const setTranscriptionLocal = (model: string) => update({ transcription: { provider: 'whisper_local', model, model_source: 'user' } })
  const setCoverSeparate = (separate: boolean) => { if (settings) replace(logic.setCoverSeparate(settings, separate, lists)) }
  const setCoverEnabled = (enabled: boolean) => { autoCover.current = false; if (settings) replace(logic.setCoverEnabled(settings, enabled, lists)) }
  const setCoverModel = (connectionId: string, model: string) => { if (!settings) return; autoCover.current = false; replace(logic.setCoverModel(settings, connectionId, model)) }
  const setVisual = (enabled: boolean) => { if (settings) replace(logic.setVisual(settings, enabled)) }

  const clearConnectionKey = async (id: string) => {
    if (!settings) return
    const cleared = logic.clearConnectionKey(settings, id)
    const next = logic.saveIssue(cleared, true)
      ? {
          ...cleared,
          analysis: cleared.analysis?.connection_id === id ? null : cleared.analysis,
          vision: cleared.vision?.connection_id === id ? null : cleared.vision,
          cover: cleared.cover?.connection_id === id ? null : cleared.cover,
          cover_enabled: cleared.cover?.connection_id === id ? false : cleared.cover_enabled,
          cover_follows_analysis: cleared.cover?.connection_id === id ? false : cleared.cover_follows_analysis,
        }
      : cleared
    replace(next)
    await save(undefined, next, undefined, false)
  }

  const removeConnection = async (id: string) => {
    if (!settings) return
    const next = logic.removeConnection(settings, id)
    replace(next)
    await save(undefined, next, undefined, false)
  }

  const addCustomProvider = (draft: CustomProviderDraft) => {
    if (!settings) return
    const next = applyCustomProvider(settings, draft)
    const connection = next.connections[next.connections.length - 1]
    replace(next)
    if (connection) setLists(old => ({ ...old, [connection.id]: mergeCustomList(connection) }))
  }

  /** Keep a non-blocking list warning on screen. Returns the copy when the test itself passed. */
  const acceptWarning = (connectionId: string, result: ValidationResult) => {
    if (passed(result) && result.warning) {
      const text = t(result.warning)
      setTestWarning({ id: connectionId, text })
      return text
    }
    setTestWarning(current => (current?.id === connectionId ? null : current))
    return ''
  }

  const backfillModels = (connection: Connection, listing?: { models?: string[]; recommended?: Record<string, string[]> }) => {
    const ids = orderedIds(listing)
    if (ids.length) {
      setLists(old => {
        const models = listedRows(ids, old[connection.id])
        return { ...old, [connection.id]: mergeCustomList(connection, {
          models, source: 'live', preview: false, updated_at: Date.now(),
        }) }
      })
    }
    void discover(connection, true, 'manual')
  }

  const fetchModels = async (connection: Connection): Promise<FetchListResult> => {
    const version = (versions.current[connection.id] || 0) + 1
    versions.current[connection.id] = version
    setBusy(old => ({ ...old, [connection.id]: true }))
    try {
      const listing = await modelSettingsApi.fetchList(connection)
      if (!alive.current || versions.current[connection.id] !== version) return listing
      if (listing.ok || listing.success) {
        setLists(old => ({
          ...old,
          [connection.id]: mergeCustomList(connection, {
            models: listedRows(orderedIds(listing), old[connection.id]),
            source: listing.source === 'cache' || listing.source === 'catalog' ? listing.source : 'live',
            preview: false,
            updated_at: Date.now(),
          }),
        }))
        setListErrors(old => { const next = { ...old }; delete next[connection.id]; return next })
      } else {
        setListErrors(old => ({
          ...old,
          [connection.id]: t(listing.message_key || listing.hint_key || 'settings.providers.fetch_list_failed'),
        }))
      }
      return listing
    } catch (e) {
      if (alive.current && versions.current[connection.id] === version) {
        setListErrors(old => ({
          ...old,
          [connection.id]: t('settings.providers.fetch_list_failed'),
        }))
      }
      throw e
    } finally {
      if (alive.current && versions.current[connection.id] === version) setBusy(old => ({ ...old, [connection.id]: false }))
    }
  }

  const probe = async (
    connection: Connection,
    model: string,
    vision: boolean,
    role: Role,
    probeKind: 'quick' | 'trial' = 'quick',
    signal?: AbortSignal,
  ): Promise<ValidationResult> => {
    const payload = { ...connection, api_key: connection.api_key?.trim() ?? connection.api_key }
    tested.current.delete(connection.id)
    if (connection._request_scope_conflict) throw new Error('Request scope changed; reload before testing')
    try {
      const result = await modelSettingsApi.test(payload, model, vision, role, probeKind, { signal })
      if (passed(result) && !signal?.aborted) {
        const base_url = logic.presetKey(connection) === 'compatible' && result.normalized_base_url
          ? result.normalized_base_url : connection.base_url
        tested.current.set(connection.id, probeSignature({ ...connection, base_url }, result.validated_model || model, vision, role))
      }
      return result
    } catch (e) {
      return classifyProbeRequestError(e, connection)
    }
  }

  return {
    editConnection,
    declareModel,
    chooseProvider,
    ensureCatalogProvider,
    assignAnalysisConnection,
    selectLocalAsrProvider,
    setTranscriptionLocal,
    setCoverSeparate,
    setCoverEnabled,
    setCoverModel,
    setVisual,
    clearConnectionKey,
    removeConnection,
    addCustomProvider,
    acceptWarning,
    backfillModels,
    fetchModels,
    probe,
  }
}
