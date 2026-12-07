/**
 * Shared connect-and-save used by the first-run overlay and the import setup card.
 * A save in one instance reloads the other; dismissing the overlay does not.
 */
import { useEffect, useRef, useState } from 'react'
import type { Placement } from '../../analytics/experience'
import { useFlag } from '../../analytics/flags'
import { isDesktopMode } from '../../utils/desktopMode'
import { SETTINGS_SAVED_EVENT } from '../studio/settingsReturn'
import { mainConnection } from './modelSettingsLogic'
import { modelSettingsApi, type Connection, type ModelSettings } from './modelSettingsApi'
import { PROVIDERS, type ProviderKey } from './providers'
import { useModelSettings } from './useModelSettings'

export interface LocalOllamaInfo {
  available: boolean
  base_url: string
  models: string[]
  recommended_model: string | null
}

export function useQuickConnect(placement: Placement = 'home_setup') {
  const model = useModelSettings(placement)
  const chatgptFlag = useFlag('chatgpt_subscription_v1') === true
  const [desktop, setDesktop] = useState(false)
  const [localOllama, setLocalOllama] = useState<LocalOllamaInfo | null>(null)
  const ownSave = useRef(false)
  const loadRef = useRef(model.load)
  loadRef.current = model.load
  useEffect(() => {
    const onSaved = () => { if (!ownSave.current) void loadRef.current() }
    window.addEventListener(SETTINGS_SAVED_EVENT, onSaved)
    return () => window.removeEventListener(SETTINGS_SAVED_EVENT, onSaved)
  }, [])
  useEffect(() => {
    let alive = true
    const controller = new AbortController()
    isDesktopMode().then(ok => { if (alive) setDesktop(ok) }).catch(() => undefined)
    modelSettingsApi.ollamaDetect(controller.signal)
      .then(info => { if (alive && info?.available) setLocalOllama(info) })
      .catch(() => undefined)
    return () => { alive = false; controller.abort() }
  }, [])
  const save: typeof model.save = async (patch, base) => {
    ownSave.current = true
    try { return await model.save(patch, base) }
    finally { ownSave.current = false }
  }
  const selectProvider = (provider: string) => {
    if (provider in PROVIDERS) model.chooseProvider('analysis', provider as ProviderKey)
    else model.ensureCatalogProvider(provider, undefined, true)
  }
  const setKey = (value: string) => {
    const settings = model.settings
    const main = settings && mainConnection(settings)
    if (!settings || !main) return
    model.editConnection(main, { api_key: value })
  }
  const connect = async () => {
    const settings = model.settings
    if (!settings) return { ok: false as const }
    const connection = mainConnection(settings)
    if (!connection) return { ok: false as const }
    ownSave.current = true
    try {
      const result = await model.configureProvider(connection)
      return { ok: result.ok, validationFailed: !result.ok }
    } finally { ownSave.current = false }
  }
  const connectLocalOllama = async (modelId: string, baseUrl = 'http://127.0.0.1:11434/v1') => {
    const current = model.settings
    if (!current || !modelId) return { ok: false as const }
    const existing = current.connections.find(c => c.provider === 'ollama')
    const connId = existing?.id || 'ollama'
    const conn: Connection = existing
      ? { ...existing, base_url: baseUrl || existing.base_url }
      : { id: connId, name: 'Ollama', provider: 'ollama', base_url: baseUrl, api_key: 'ollama', image_api: 'auto', image_base_url: '' }
    const connections = existing
      ? current.connections.map(c => c.id === connId ? conn : c)
      : [...current.connections, conn]
    const next: ModelSettings = {
      ...current,
      connections,
      analysis: { connection_id: connId, model: modelId, capability: 'auto', model_source: 'user' },
    }
    const saved = await save(next, current)
    return { ok: Boolean(saved?.ok && !saved?.validationFailed), validationFailed: Boolean(saved?.validationFailed) }
  }
  return {
    ...model,
    save,
    selectProvider,
    setKey,
    connect,
    connectLocalOllama,
    localOllama,
    chatgptSubscriptionAvailable: desktop && chatgptFlag,
  }
}
