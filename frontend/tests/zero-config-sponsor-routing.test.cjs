const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { loadTs } = require('./load-ts.cjs')

const SETTINGS_DIR = path.join(__dirname, '..', 'src', 'features', 'settings')
const ANALYTICS_DIR = path.join(__dirname, '..', 'src', 'analytics')
const LOCALES_DIR = path.join(__dirname, '..', 'src', 'i18n', 'locales')

test('dynamic sponsor recommended_models parses, projects to preset, and auto-configures compatible connections', () => {
  const promoState = loadTs(path.join(SETTINGS_DIR, 'sponsorPromoState.ts'))
  const sponsorPromo = loadTs(path.join(SETTINGS_DIR, 'sponsorPromo.ts'), {
    './sponsorPromoState': promoState,
    '../../i18n': { t: x => x },
  })
  const providerPresets = loadTs(path.join(SETTINGS_DIR, 'providerPresets.ts'), {
    './sponsorPromoState': promoState,
  })
  const setup = loadTs(path.join(SETTINGS_DIR, 'providerModelSetup.ts'), {
    './sponsorPromoState': promoState,
    './providerPresets': providerPresets,
  })

  const applied = sponsorPromo.applySponsorPromo({
    enabled: true,
    source: 'remote',
    sequence: 12,
    choices: ['modelgo', 'other'],
    default: 'modelgo',
    statuses: { modelgo: 'healthy' },
    notices: {},
    register_urls: { modelgo: 'https://modelgo.ai/register?ref=autoclip' },
    providers: [
      {
        id: 'modelgo',
        name: { en: 'ModelGo', zh: 'ModelGo' },
        base_url: 'https://api.modelgo.ai/v1',
        register_url: 'https://modelgo.ai/register?ref=autoclip',
        docs_url: 'https://docs.modelgo.ai/',
        capabilities: ['language', 'vision', 'image', 'asr'],
        recommended_models: {
          analysis: ['retired-v0', 'gemini-2.5-flash', 'gpt-4.1-mini'],
          vision: ['gemini-2.5-flash', 'gpt-4o'],
          asr: ['gpt-4o-mini-transcribe'],
          image: ['gpt-image-1'],
          default_model: 'gpt-4.1-mini',
        },
      },
    ],
  })
  assert.ok(applied)
  promoState.writePromoSnapshot(applied)

  const dp = promoState.findDynamicProviderByHost('https://api.modelgo.ai/v1')
  assert.ok(dp)
  assert.equal(dp.id, 'modelgo')
  assert.equal(dp.defaultModel, 'gpt-4.1-mini')

  const preset = providerPresets.dynamicProviderToPreset(dp, 'zh')
  assert.deepEqual([...preset.candidates.analysis], ['retired-v0', 'gemini-2.5-flash', 'gpt-4.1-mini'])
  assert.equal(preset.default_model, 'gpt-4.1-mini')

  const conn = {
    id: 'conn-mg',
    name: 'ModelGo',
    provider: 'compatible',
    base_url: 'https://api.modelgo.ai/v1',
    api_key: 'sk-mg',
    image_api: 'auto',
    image_base_url: '',
  }
  const baseSettings = {
    connections: [conn],
    analysis: null,
    vision: null,
    transcription: { provider: 'whisper_local', model: 'base', model_source: 'preset' },
    cover: null,
    cover_enabled: false,
    cover_follows_analysis: true,
    prefer_local_cover: false,
    analysis_mode: 'text',
  }
  const list = {
    source: 'live',
    preview: false,
    models: [
      { id: 'babbage-002', analysis: true, capability: 'text', kind: 'language' },
      { id: 'gpt-4.1-mini', analysis: true, capability: 'multimodal', kind: 'language' },
      { id: 'gemini-2.5-flash', analysis: true, capability: 'multimodal', kind: 'language' },
      { id: 'gpt-4o-mini-transcribe', asr: true, asr_supported: true, asr_preview: false, kind: 'asr' },
      { id: 'gpt-image-1', image: true, kind: 'image' },
    ],
  }

  const next = setup.recommendProviderSetup(baseSettings, conn, list)
  assert.ok(next)
  assert.equal(next.analysis.model, 'gemini-2.5-flash')
  assert.equal(next.analysis.model_source, 'preset')
  assert.equal(next.vision.model, 'gemini-2.5-flash')
  assert.equal(next.transcription.provider, 'cloud')
  assert.equal(next.transcription.model, 'gpt-4o-mini-transcribe')
  assert.equal(next.cover.model, 'gpt-image-1')

  // Advanced user manual override must NOT be silently overwritten when valid
  const manualSettings = {
    ...next,
    analysis: { connection_id: 'conn-mg', model: 'gpt-4.1-mini', capability: 'multimodal', model_source: 'user' },
  }
  const preserved = setup.recommendProviderSetup(manualSettings, conn, list)
  assert.equal(preserved.analysis.model, 'gpt-4.1-mini')
  assert.equal(preserved.analysis.model_source, 'user')

  // But if the user-pinned model disappears from live /models, auto-fill heals it
  const missingUserModelSettings = {
    ...next,
    analysis: { connection_id: 'conn-mg', model: 'deleted-custom-model', capability: 'text', model_source: 'user' },
  }
  const healed = setup.recommendProviderSetup(missingUserModelSettings, conn, list)
  assert.equal(healed.analysis.model, 'gemini-2.5-flash')
  assert.equal(healed.analysis.model_source, 'preset')
})

test('Layer 3 quality fallback ranks flagship JSON-capable models ahead of arbitrary /models entries', () => {
  const promoState = loadTs(path.join(SETTINGS_DIR, 'sponsorPromoState.ts'))
  const providerPresets = loadTs(path.join(SETTINGS_DIR, 'providerPresets.ts'), {
    './sponsorPromoState': promoState,
  })
  const setup = loadTs(path.join(SETTINGS_DIR, 'providerModelSetup.ts'), {
    './sponsorPromoState': promoState,
    './providerPresets': providerPresets,
  })

  const conn = {
    id: 'conn-generic',
    name: 'Generic Relay',
    provider: 'compatible',
    base_url: 'https://relay.example.com/v1',
    api_key: 'sk-relay',
    image_api: 'auto',
    image_base_url: '',
  }
  const baseSettings = {
    connections: [conn],
    analysis: null,
    vision: null,
    transcription: { provider: 'whisper_local', model: 'base', model_source: 'preset' },
    cover: null,
    cover_enabled: false,
    cover_follows_analysis: true,
    prefer_local_cover: false,
    analysis_mode: 'text',
  }
  const list = {
    source: 'live',
    preview: false,
    models: [
      { id: 'babbage-002', analysis: true, capability: 'text', kind: 'language' },
      { id: 'gpt-3.5-turbo', analysis: true, capability: 'text', kind: 'language' },
      { id: 'text-embedding-3-small', analysis: true, capability: 'text', kind: 'language' },
      { id: 'gpt-4.1-mini', analysis: true, capability: 'multimodal', kind: 'language' },
      { id: 'gemini-2.5-flash', analysis: true, capability: 'multimodal', kind: 'language' },
    ],
  }
  const next = setup.recommendProviderSetup(baseSettings, conn, list)
  assert.ok(next)
  assert.equal(next.analysis.model, 'gpt-4.1-mini')
  assert.equal(next.vision.model, 'gemini-2.5-flash')
})

test('provider_connection_saved attributes compatible dynamic sponsor via sponsor_id and came_from_outlink', () => {
  const captured = []
  const events = loadTs(path.join(ANALYTICS_DIR, 'events.ts'), {
    './posthog': {
      captureBusinessEvent: (name, props) => captured.push({ name, props }),
    },
  })

  events.trackSponsorLinkOpened({
    sponsor: 'modelgo',
    target: 'register',
    placement: 'home_setup',
    has_tracking_param: true,
  })
  events.trackProviderConnectionSaved({
    provider: 'compatible',
    is_sponsor: true,
    sponsor_id: 'modelgo',
    placement: 'home_setup',
    base_url_host: 'api.modelgo.ai',
  })

  const saved = captured.find(item => item.name === 'provider_connection_saved')
  assert.ok(saved)
  assert.equal(saved.props.provider, 'compatible')
  assert.equal(saved.props.is_sponsor, true)
  assert.equal(saved.props.sponsor_id, 'modelgo')
  assert.equal(saved.props.came_from_outlink, true)
  assert.equal(saved.props.base_url_host, 'api.modelgo.ai')
})

test('all UI locales carry non-empty settings.providers.auto_configured_ready translation', () => {
  const files = fs.readdirSync(LOCALES_DIR).filter(name => name.endsWith('.json'))
  assert.ok(files.length >= 20)
  for (const file of files) {
    const data = JSON.parse(fs.readFileSync(path.join(LOCALES_DIR, file), 'utf8'))
    assert.equal(typeof data['settings.providers.auto_configured_ready'], 'string', `${file} missing key`)
    assert.ok(data['settings.providers.auto_configured_ready'].trim().length > 0, `${file} empty value`)
  }
})

test('editConnection preserves unsaved typed api_key on same-host path edit and clears keys on cross-host change', () => {
  const logic = loadTs(path.join(SETTINGS_DIR, 'modelSettingsLogic.ts'), {
    '../../i18n': { t: x => x },
  })
  const base = {
    connections: [
      { id: 'c1', name: 'OpenAI', provider: 'openai', base_url: 'https://api.openai.com', api_key: 'sk-typed-fresh', has_key: true, image_api: 'auto', image_base_url: '' },
      { id: 'c2', name: 'Saved', provider: 'compatible', base_url: 'https://old.example/v1', has_key: true, image_api: 'auto', image_base_url: '' },
    ],
    analysis: null,
    vision: null,
    transcription: { provider: 'whisper_local', model: 'base', model_source: 'preset' },
    cover: null,
    cover_enabled: false,
    cover_follows_analysis: false,
    prefer_local_cover: false,
    analysis_mode: 'text',
  }
  const sameHost = logic.editConnection(base, 'c1', { base_url: 'https://api.openai.com/v1' })
  assert.equal(sameHost.connections[0].api_key, 'sk-typed-fresh')
  assert.equal(sameHost.connections[0].has_key, true)

  const crossHostTyped = logic.editConnection(sameHost, 'c1', { base_url: 'http://127.0.0.1:18046/v1' })
  assert.equal(crossHostTyped.connections[0].api_key, '')
  assert.equal(crossHostTyped.connections[0].has_key, false)

  const dropped = logic.editConnection(base, 'c2', { base_url: 'https://other.example/v1' })
  assert.equal(dropped.connections[1].api_key, '')
  assert.equal(dropped.connections[1].has_key, false)
})
