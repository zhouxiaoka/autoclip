const { test } = require('node:test')
const assert = require('node:assert/strict')
const { loadTs } = require('./load-ts.cjs')
const providers = {
  PROVIDERS: {
    dashscope: { name: '阿里云百炼' }, openai: { name: 'OpenAI' }, deepseek: { name: 'DeepSeek' },
    compatible: { name: '自定义' }, ollama: { name: 'Ollama', local: { baseUrl: 'http://localhost:11434/v1' } },
  },
}
const i18n = { t: (x, v) => (v && v.name ? x.replace('{{name}}', v.name) : x) }
const defaults = loadTs('modelDefaults.ts')
const access = loadTs('providerAccess.ts', {
  '../../i18n': i18n,
  './providers': providers,
})
const urls = loadTs('providerUrl.ts')
const logic = loadTs('modelSettingsLogic.ts', {
  './providers': providers,
  './modelDefaults': defaults,
  './providerAccess': access,
  './providerUrl': urls,
})

const plain = x => JSON.parse(JSON.stringify(x))
const conn = (id, provider, extra = {}) => ({ id, name: provider, provider, base_url: '', api_key: '', image_api: 'auto', image_base_url: '', ...extra })
const fresh = () => ({
  version: 1, saved: false,
  connections: [conn('legacy-analysis', 'dashscope')],
  analysis: { connection_id: 'legacy-analysis', model: 'qwen-plus', capability: 'auto' },
  vision: null, cover: null, transcription: { provider: 'whisper_local', model: 'base' },
  cover_enabled: false, allow_send_frame: false, analysis_mode: 'auto', allow_visual_screening: true,
  chunk_size: 5000, min_score_threshold: .7, max_clips_per_collection: 5,
})
const models = [
  { id: 'qwen3.8-flash', capability: 'multimodal', analysis: true, image: false },
  { id: 'qwen-plus', capability: 'text', analysis: true, image: false },
  { id: 'wanx2.1-t2i-turbo', analysis: false, image: true },
]

test('Infistar gateway address survives save and validation without switching domains', () => {
  for (const host of ['infistar.ai', 'www.infistar.ai', 'infistar.cc', 'www.infistar.cc']) {
    const url = `https://${host}/v1`
    const value = { ...fresh(), connections: [conn('legacy-analysis', 'infistar', { base_url: url, api_key: 'fixture' })] }
    const validated = logic.applyValidation(value, 'legacy-analysis', { success: true, normalized_base_url: url })
    assert.equal(logic.forSave(validated).connections[0].base_url, url)
    assert.equal(access.normalizeCompatibleUrl(url, 'infistar').warnings.length, 0)
    assert.equal(access.isConsoleHost(host), false)
  }
})

test('first run: nothing is pre-selected; choosing a provider fills the recommendation including an available image model', () => {
  const value = logic.prepareLoaded(fresh())
  assert.equal(logic.needsSetup(value), true)
  assert.deepEqual([value.analysis, value.cover, value.vision], [null, null, null], 'no provider is pre-selected on first run')
  assert.equal(value.analysis_mode, 'auto')
  assert.deepEqual([value.cover_enabled, value.allow_send_frame], [false, false], 'no model selected and no reference frame permission')
  assert.deepEqual(plain(logic.saveIssue(value)), { role: 'analysis', reason: 'provider' })
  const chosen = logic.chooseProvider(value, 'analysis', 'dashscope', {}, true)
  assert.equal(chosen.connection.id, 'legacy-analysis', 'the legacy connection of that provider is reused')
  assert.equal(chosen.settings.analysis.model, '')
  const filled = defaults.applyModelDefaults(chosen.settings, chosen.connection, models, true)
  assert.equal(filled.analysis.model, 'qwen3.8-flash')
  assert.equal(filled.cover_enabled, true)
  assert.ok(filled.cover.model)
})

test('setup is not needed once credentials exist, even before the new document is saved', () => {
  const withKey = { ...fresh(), connections: [conn('legacy-analysis', 'dashscope', { has_key: true })] }
  assert.equal(logic.needsSetup(withKey), false)
  assert.equal(logic.prepareLoaded(withKey).analysis.model, 'qwen-plus')
  const local = { ...fresh(), connections: [conn('legacy-analysis', 'ollama')] }
  assert.equal(logic.needsSetup(local), false)
  const custom = { ...fresh(), connections: [conn('legacy-analysis', 'compatible', { base_url: 'http://gw.local/v1' })] }
  assert.equal(logic.needsSetup(custom), false)
})

test('repairing an invalid legacy analysis keeps valid cover and vision assignments', () => {
  const cover = { connection_id: 'image', model: 'image-model', capability: 'auto' }
  const vision = { connection_id: 'vision', model: 'vision-model', capability: 'multimodal' }
  const value = { ...fresh(), analysis: null, cover, vision, cover_enabled: true,
    migration_warnings: ['analysis_configuration_invalid'] }
  assert.deepEqual(plain(logic.prepareLoaded(value)), plain(value))
})

test('vision follow marks a text-only model red without blocking save', () => {
  const lists = { d: { models: [{ id: 'deepseek-flash', capability: 'text', analysis: true }], source: 'live' } }
  const text = {
    ...fresh(),
    connections: [conn('d', 'deepseek', { api_key: 'k' })],
    analysis: { connection_id: 'd', model: 'deepseek-flash', capability: 'auto' },
    analysis_mode: 'auto',
  }
  assert.equal(logic.visionFollowLacksCapability(text, lists), false, 'D7: auto + text does not lack')
  assert.equal(logic.saveIssue(text), null)
  const off = logic.setVisual(text, false)
  assert.equal(logic.visionFollowLacksCapability(off, lists), false)
  assert.equal(logic.visionFollowLacksCapability({ ...text, analysis_mode: 'visual' }, lists), true)
  const visualUnknown = {
    ...fresh(),
    connections: [conn('a', 'compatible', { api_key: 'k', base_url: 'https://gw.example/v1' })],
    analysis: { connection_id: 'a', model: 'alias-x', capability: 'auto' },
    analysis_mode: 'visual',
  }
  assert.equal(logic.visionFollowLacksCapability(visualUnknown, {}), true)
  const multimodal = {
    ...text,
    analysis: { connection_id: 'd', model: 'gpt-4o', capability: 'multimodal' },
  }
  assert.equal(logic.visionFollowLacksCapability(multimodal, lists), false)
  const followVision = {
    ...multimodal,
    vision: { connection_id: 'd', model: 'deepseek-flash', capability: 'text' },
  }
  assert.equal(logic.visionFollowLacksCapability(followVision, lists), false, 'D7: auto + dedicated text vision does not lack')
  assert.equal(logic.visionFollowLacksCapability({ ...followVision, analysis_mode: 'visual' }, lists), true)
  const unresolvedAuto = {
    ...fresh(),
    connections: [conn('o', 'openai', { api_key: 'k' })],
    analysis: { connection_id: 'o', model: 'o3-mini', capability: 'auto' },
    analysis_mode: 'auto',
  }
  assert.equal(logic.visionFollowLacksCapability(unresolvedAuto, {}), false)
})

test('text-only models stay eligible in smart mode; only the explicit visual route needs multimodal', () => {
  assert.deepEqual(defaults.analysisModels(models, 'auto').map(m => m.id), ['qwen3.8-flash', 'qwen-plus'])
  assert.deepEqual(defaults.analysisModels(models, 'subtitle').map(m => m.id), ['qwen3.8-flash', 'qwen-plus'])
  assert.deepEqual(defaults.analysisModels(models, 'visual').map(m => m.id), ['qwen3.8-flash'])
  const deepseek = { ...fresh(), connections: [conn('d', 'deepseek', { api_key: 'k' })], analysis: logic.cleanBinding('d') }
  const filled = defaults.applyModelDefaults(deepseek, deepseek.connections[0], [{ id: 'deepseek-flash', capability: 'text', analysis: true }], false)
  assert.equal(filled.analysis.model, 'deepseek-flash')
  assert.equal(logic.isTextOnly(filled, { d: { models: [{ id: 'deepseek-flash', capability: 'text', analysis: true }] } }), true)
})

test('B2: the frame-analysis switch preserves explicit bindings and follow analysis', () => {
  for (const vision of [null, { connection_id: 'legacy-analysis', model: 'my-vision', capability: 'multimodal', model_source: 'user' }]) {
    const state = { ...fresh(), vision, cover: { connection_id: 'legacy-analysis', model: 'my-cover', capability: 'auto', model_source: 'user' }, cover_enabled: true }
    const off = logic.setVisual(state, false)
    assert.deepEqual([off.analysis_mode, off.allow_visual_screening], ['subtitle', false])
    const on = logic.setVisual(off, true)
    assert.deepEqual([on.analysis_mode, on.allow_visual_screening], ['auto', true])
    for (const value of [off, on, logic.forSave(off), logic.forSave(on)]) {
      assert.deepEqual(plain(value.vision), plain(vision))
      assert.deepEqual(plain(value.cover), plain(state.cover))
    }
  }
})

test('choosing a provider reuses its saved connection and preserves an explicit cover binding', () => {
  const state = { ...fresh(), connections: [conn('a', 'dashscope', { has_key: true }), conn('b', 'openai', { has_key: true })], analysis: { connection_id: 'a', model: 'qwen-plus', capability: 'auto' }, cover: { connection_id: 'a', model: 'wanx', capability: 'auto', model_source: 'user' }, cover_enabled: true, cover_follows_analysis: false }
  const toOpenAI = logic.chooseProvider(state, 'analysis', 'openai', {}, true)
  assert.equal(toOpenAI.changed, true)
  assert.equal(toOpenAI.connection.id, 'b')
  assert.equal(toOpenAI.settings.connections.length, 2)
  assert.deepEqual(plain(toOpenAI.settings.cover), plain(state.cover))
  const separateCover = logic.chooseProvider(toOpenAI.settings, 'cover', 'openai', {}, false, p => conn('new', p))
  assert.equal(separateCover.connection.id, 'new', 'cover must not share the analysis connection')
  const same = logic.chooseProvider(toOpenAI.settings, 'analysis', 'openai', {}, false)
  assert.equal(same.changed, false)
})

test('B2: legacy analysis switching keeps explicit vision and cover even on the old analysis connection', () => {
  for (const bindingId of ['a', 'independent']) {
    for (const cover_enabled of [true, false]) {
      const state = { ...fresh(), connections: [conn('a', 'dashscope', { has_key: true }), conn('b', 'openai', { has_key: true }), conn('independent', 'dashscope', { has_key: true })],
        analysis: { connection_id: 'a', model: 'qwen-plus', capability: 'auto' },
        vision: { connection_id: bindingId, model: 'my-vision', capability: 'multimodal', model_source: 'user' },
        cover: { connection_id: bindingId, model: 'my-cover', capability: 'auto', model_source: 'user' }, cover_enabled, cover_follows_analysis: false }
      const switched = logic.chooseProvider(state, 'analysis', 'openai', {}, false).settings
      assert.equal(switched.analysis.connection_id, 'b')
      for (const value of [switched, logic.forSave(logic.setVisual(logic.setVisual(switched, false), true))]) {
        assert.deepEqual(plain(value.vision), plain(state.vision))
        assert.deepEqual(plain(value.cover), plain(state.cover))
      }
      const followed = logic.chooseProvider({ ...state, vision: null }, 'analysis', 'openai', {}, false).settings
      assert.equal(followed.vision, null)
      assert.equal(logic.followedVisionBinding(followed).connection_id, 'b')
    }
  }
})

test('a cached live list fills the recommendation immediately when switching provider', () => {
  const lists = { b: { models: [{ id: 'gpt-6-luna', capability: 'multimodal', analysis: true }, { id: 'gpt-image-2.5-flare', image: true }], source: 'live', preview: false } }
  const result = logic.chooseProvider({ ...fresh(), connections: [conn('a', 'dashscope'), conn('b', 'openai', { has_key: true })] }, 'analysis', 'openai', lists, true)
  assert.equal(result.settings.analysis.model, 'gpt-6-luna')
  assert.equal(result.settings.cover_enabled, true)
  assert.equal(result.settings.cover.model, 'gpt-image-2.5-flare')
})

for (const entry of ['legacy', 'catalog']) {
  for (const cached of [false, true]) {
    for (const follow of [true, false]) {
    test(`X1: ${entry} analysis switch: ${follow ? 'following cover moves' : 'independent cover stays'}, bound vision stays (${cached ? 'cached' : 'delayed'} models)`, () => {
      const view = loadTs('providerCatalogView.ts', { './modelSettingsLogic': logic, './providers': providers, '../../i18n': i18n })
      const connections = [conn('old', 'dashscope', { has_key: true }), conn('new', 'openai', { has_key: true })]
      const oldLists = { old: { models, source: 'live', preview: false } }
      const newModels = [{ id: 'gpt-6-luna', capability: 'multimodal', analysis: true }, { id: 'gpt-image-2.5-flare', image: true }]
      const lists = cached ? { ...oldLists, new: { models: newModels, source: 'live', preview: false } } : oldLists
      for (const source of ['preset', undefined]) {
        for (const enabled of [true, false]) {
          const initial = { ...fresh(), connections, saved: true, analysis: { ...logic.cleanBinding('old'), model: 'qwen-plus' } }
          const state = logic.setCoverEnabled(initial, true, oldLists)
          assert.equal(state.cover_follows_analysis, true, 'turning AI covers on binds a following cover')
          assert.equal(state.cover.model, 'wanx2.1-t2i-turbo')
          state.cover = { ...state.cover, model_source: source }
          state.cover_follows_analysis = follow
          state.vision = { connection_id: 'old', model: 'qwen3.8-flash', capability: 'multimodal', model_source: source }
          state.cover_enabled = enabled
          let switched = entry === 'legacy'
            ? logic.chooseProvider(state, 'analysis', 'openai', lists, false).settings
            : view.assignAnalysis(state, connections[1])
          assert.deepEqual(plain(switched.vision), plain(state.vision))
          if (!cached && follow) assert.equal(switched.cover.connection_id, 'new')
          switched = defaults.applyModelDefaults(switched, connections[1], newModels, false)
          // A late response for the old provider must not move anything back.
          switched = defaults.applyModelDefaults(switched, connections[0], models, false)
          const saved = logic.forSave(logic.setVisual(logic.setVisual(switched, false), true))
          assert.equal(saved.analysis.connection_id, 'new')
          assert.deepEqual(plain(saved.vision), plain(state.vision))
          assert.equal(logic.followedVisionBinding(saved).connection_id, 'old')
          assert.equal(saved.cover_enabled, enabled)
          assert.equal(saved.cover_follows_analysis, follow)
          if (follow) {
            assert.deepEqual(plain(saved.cover), { connection_id: 'new', model: 'gpt-image-2.5-flare', capability: 'auto', model_source: 'preset' })
          } else {
            assert.deepEqual(plain(saved.cover), plain(state.cover))
          }
          assert.equal(state.cover.connection_id, 'old', 'the input settings are unchanged')
        }
      }
    })
    }
  }
}

test('cover follow flag: separate switch, own-provider choice and model pick keep the flag honest', () => {
  const lists = { a: { models, source: 'live' } }
  const base = { ...fresh(), connections: [conn('a', 'dashscope', { has_key: true })], analysis: { ...logic.cleanBinding('a'), model: 'qwen-plus' } }
  const on = logic.setCoverEnabled(base, true, lists)
  assert.equal(on.cover_follows_analysis, true)
  const separate = logic.setCoverSeparate(on, true, lists, p => conn('c', p))
  assert.equal(separate.cover_follows_analysis, false)
  assert.equal(logic.setCoverSeparate(separate, false, lists).cover_follows_analysis, true)
  assert.equal(logic.chooseProvider(on, 'cover', 'openai', {}, false, p => conn('o', p)).settings.cover_follows_analysis, false)
  // E1: an explicit cover model pick is independent even when the cover was following.
  assert.equal(logic.setCoverModel(on, 'a', 'wanx').cover_follows_analysis, false)
  assert.equal(logic.setCoverModel({ ...on, cover_follows_analysis: false }, 'a', 'wanx').cover_follows_analysis, false)
  assert.equal(logic.setCoverModel(separate, 'c', 'wanx').cover_follows_analysis, false)
  // Documents older than the flag: a cover on the analysis connection was the old "follow".
  const legacy = { ...on, cover_follows_analysis: undefined }
  assert.equal(logic.coverFollowsAnalysis(legacy), true)
  assert.equal(logic.coverFollowsAnalysis({ ...legacy, cover: { ...legacy.cover, connection_id: 'c' } }), false)
})

test('cover follows or separates from the main connection without nested toggles', () => {
  const lists = { 'legacy-analysis': { models, source: 'live' } }
  const separate = logic.setCoverSeparate(fresh(), true, lists, p => conn('cover', p))
  assert.equal(separate.cover.connection_id, 'cover')
  assert.equal(separate.connections.at(-1).provider, 'dashscope')
  const back = logic.setCoverSeparate(separate, false, lists)
  assert.deepEqual(plain(back.cover), { connection_id: 'legacy-analysis', model: 'wanx2.1-t2i-turbo', capability: 'auto', model_source: 'preset' })
  const enabled = logic.setCoverEnabled(fresh(), true, lists)
  assert.equal(enabled.cover_enabled, true)
  assert.equal(enabled.cover.model, 'wanx2.1-t2i-turbo')
})

test('edit and save strip surrounding spaces and newlines from the API key', () => {
  const state = { ...fresh(), connections: [conn('a', 'openai', { api_key: '  sk-live  \n' })], analysis: { connection_id: 'a', model: 'gpt-4o-mini', capability: 'auto' } }
  assert.equal(logic.forSave(state).connections[0].api_key, 'sk-live')
  const edited = logic.editConnection(state, 'a', { api_key: '  sk-new  \n' })
  assert.equal(edited.connections[0].api_key, 'sk-new')
  const blank = logic.editConnection(state, 'a', { api_key: '   ' })
  assert.equal(blank.connections[0].api_key, '')
})

test('edit collapses URL spaces; save adds or dedupes /v1 without rejecting', () => {
  const state = { ...fresh(), connections: [conn('a', 'compatible', { base_url: 'https://gw.example' })], analysis: { connection_id: 'a', model: 'gpt-4o-mini', capability: 'auto' } }
  assert.equal(logic.forSave(state).connections[0].base_url, 'https://gw.example/v1')
  const spaced = logic.editConnection(state, 'a', { base_url: '  https://gw.example /v1/  ' })
  assert.equal(spaced.connections[0].base_url, 'https://gw.example/v1/')
  assert.equal(logic.forSave(spaced).connections[0].base_url, 'https://gw.example/v1')
  const dashscope = {
    ...fresh(),
    connections: [conn('b', 'dashscope', { base_url: 'https://llm-x.cn-beijing.maas.aliyuncs.com' })],
    analysis: { connection_id: 'b', model: 'qwen-plus', capability: 'auto' },
  }
  assert.equal(logic.forSave(dashscope).connections[0].base_url, 'https://llm-x.cn-beijing.maas.aliyuncs.com')
})

test('changing an address drops the stored key so it cannot leak to another endpoint', () => {
  const state = { ...fresh(), connections: [conn('a', 'compatible', { has_key: true, base_url: 'https://old/v1' })] }
  const edited = logic.editConnection(state, 'a', { base_url: 'https://new/v1' })
  assert.deepEqual([edited.connections[0].has_key, edited.connections[0].api_key], [false, ''])
  const keyOnly = logic.editConnection(state, 'a', { api_key: 'sk' })
  assert.equal(keyOnly.connections[0].has_key, true)
})

test('save strips key spaces, normalizes a compatible URL, and records a failed check', () => {
  const ok = { ...fresh(), connections: [conn('a', 'compatible', { api_key: '  sk-live  ', base_url: 'https://gw.example' })], analysis: { connection_id: 'a', model: 'gpt-4o-mini', capability: 'auto' } }
  const saved = logic.forSave(ok)
  assert.equal(saved.connections[0].api_key, 'sk-live')
  assert.equal(saved.connections[0].base_url, 'https://gw.example/v1')
  const trimmed = logic.editConnection(ok, 'a', { api_key: '  sk-new  \n' })
  assert.equal(trimmed.connections[0].api_key, 'sk-new')
  assert.equal(trimmed.connections[0].validation_status, 'unchecked')
  const failed = logic.applyValidation(ok, 'a', { success: false, error_type: 'insufficient_quota', normalized_base_url: 'https://gw.example/v1' })
  assert.equal(failed.connections[0].validation_status, 'failed')
  assert.equal(failed.connections[0].validation_error_type, 'insufficient_quota')
  // 1.5.9 N3: real insufficient_quota stamps quota_exhausted_at; successful test clears it.
  assert.equal(typeof failed.connections[0].quota_exhausted_at, 'string')
  assert.match(failed.connections[0].quota_exhausted_at, /Z$/)
  const passed = logic.applyValidation(failed, 'a', { success: true, result: 'ok' })
  assert.equal(passed.connections[0].validation_status, 'ok')
  assert.equal(passed.connections[0].validation_error_type, '')
  assert.equal(passed.connections[0].quota_exhausted_at, null)
})


test('saveIssue blocks image model in analysis before key check', () => {
  const seed = {
    ...fresh(),
    connections: [conn('a', 'seed', { api_key: 'sk-x' })],
    analysis: { connection_id: 'a', model: 'doubao-seedream-5-0-flash-260915', capability: 'auto' },
  }
  assert.deepEqual(plain(logic.saveIssue(seed)), { role: 'analysis', reason: 'image_model' })
  const chat = { ...seed, analysis: { connection_id: 'a', model: 'doubao-seed-2-1-lite-260915', capability: 'auto' } }
  assert.equal(logic.saveIssue(chat), null)
})

test('save validation reports the first blocking field in page order and prunes blank custom connections', () => {
  assert.deepEqual(plain(logic.saveIssue(fresh())), { role: 'analysis', reason: 'key' })
  const noModel = { ...fresh(), connections: [conn('a', 'dashscope', { api_key: 'k' })], analysis: logic.cleanBinding('a') }
  assert.deepEqual(plain(logic.saveIssue(noModel)), { role: 'analysis', reason: 'model' })
  const ok = { ...noModel, analysis: { connection_id: 'a', model: 'qwen3.8-flash', capability: 'auto' } }
  assert.equal(logic.saveIssue(ok), null)
  const cover = { ...ok, cover_enabled: true, cover: logic.cleanBinding('a') }
  assert.equal(logic.saveIssue(cover), null)
  assert.equal(logic.forSave(cover).cover_enabled, false)
  const cloud = { ...ok, transcription: { provider: 'cloud', connection_id: 'a', model: '' } }
  assert.deepEqual(plain(logic.saveIssue(cloud)), { role: 'transcription', reason: 'model' })
  const doc = logic.forSave({ ...ok, connections: [...ok.connections, conn('blank', 'compatible')], cover: { connection_id: 'a', model: '', capability: 'auto' } })
  assert.deepEqual(doc.connections.map(c => c.id), ['a'])
  assert.equal(doc.cover, null)
  const browsed = logic.forSave({
    ...ok,
    connections: [
      ...ok.connections,
      conn('sf', 'compatible', { base_url: 'https://api.siliconflow.cn/v1' }),
      conn('ds', 'deepseek'),
    ],
  })
  assert.equal(browsed.connections.map(c => c.id).join(','), 'a,sf')
  const extraKey = logic.forSave({
    ...ok,
    connections: [...ok.connections, conn('ds', 'deepseek', { has_key: true })],
  })
  assert.equal(extraKey.connections.map(c => c.id).includes('ds'), true)
  const local = logic.forSave({
    ...ok,
    connections: [...ok.connections, conn('ollama', 'ollama')],
  })
  assert.equal(local.connections.map(c => c.id).includes('ollama'), true)
})

test('saving an unassigned cover never requires discovery or records a local-frame preference', () => {
  const state = { ...fresh(), cover_enabled: true, cover: null, connections: [conn('legacy-analysis', 'deepseek', { api_key: 'k' })] }
  const doc = logic.forSave(state)
  assert.deepEqual([doc.cover_enabled, doc.cover, doc.cover_follows_analysis], [false, null, false])
  assert.equal(!!doc.prefer_local_cover, false)
  assert.equal(logic.saveIssue(state), null)
  const filled = defaults.applyModelDefaults(state, state.connections[0], models, false)
  assert.equal(filled.cover.model, 'wanx2.1-t2i-turbo', 'cover switched on before the list arrived is filled without the first-run flag')
})

test('new connections are preset; editing the URL marks user; defaults only fill empty slots as preset', () => {
  assert.equal(logic.newConnection('dashscope').base_url_source, 'preset')
  assert.equal(logic.newConnection('compatible').base_url_source, 'user')
  assert.equal(logic.cleanBinding('a').model_source, 'preset')
  const state = { ...fresh(), connections: [conn('a', 'dashscope', { api_key: 'k', base_url_source: 'preset' })], analysis: logic.cleanBinding('a') }
  const filled = defaults.applyModelDefaults(state, state.connections[0], models, false)
  assert.equal(filled.analysis.model, 'qwen3.8-flash')
  assert.equal(filled.analysis.model_source, 'preset')
  filled.analysis = { ...filled.analysis, model: 'my-pick', model_source: 'user' }
  const again = defaults.applyModelDefaults(filled, filled.connections[0], models, false)
  assert.equal(again.analysis.model, 'my-pick')
  assert.equal(again.analysis.model_source, 'user')
  const edited = logic.editConnection(state, 'a', { base_url: 'https://proxy.example/v1' })
  assert.equal(edited.connections[0].base_url_source, 'user')
  const restored = logic.editConnection(edited, 'a', { base_url: '' })
  assert.equal(restored.connections[0].base_url_source, 'preset')
})

test('separate vision requires a provider, model and credentials before save', () => {
  const state={...fresh(),connections:[conn('a','openai',{api_key:'k'}),conn('v','openai')],analysis:{connection_id:'a',model:'gpt-4o',capability:'auto'}}
  assert.equal(logic.saveIssue(state),null,'follow analysis needs no separate check')
  assert.deepEqual(plain(logic.saveIssue({...state,vision:{connection_id:'missing',model:'gpt-4o'}})),{role:'vision',reason:'provider'})
  assert.deepEqual(plain(logic.saveIssue({...state,vision:{connection_id:'v',model:''}})),{role:'vision',reason:'model'})
  assert.deepEqual(plain(logic.saveIssue({...state,vision:{connection_id:'v',model:'gpt-4o'}})),{role:'vision',reason:'key'})
})

test('D1: setCoverModel on null cover is independent even on analysis connection', () => {
  const state = {
    ...fresh(),
    connections: [conn('a', 'dashscope', { has_key: true }), conn('b', 'openai', { has_key: true })],
    analysis: { connection_id: 'a', model: 'qwen-plus', capability: 'auto' },
    cover: null,
    cover_enabled: false,
    cover_follows_analysis: undefined,
  }
  const picked = logic.setCoverModel(state, 'a', 'wanx')
  assert.equal(picked.cover_follows_analysis, false, 'first cover model pick must not invent follow')
  assert.equal(picked.cover.connection_id, 'a')
  // After save-reopen style: keep independent, switch analysis
  const reopened = { ...picked, cover_follows_analysis: false }
  const switched = defaults.syncFollowingCover(reopened, {
    ...reopened,
    analysis: { connection_id: 'b', model: 'gpt-4o', capability: 'auto' },
  })
  assert.equal(switched.cover.connection_id, 'a')
  assert.equal(switched.cover_follows_analysis, false)
})

test('a failed test belongs to its account, exact model and purpose', () => {
  const initial = { connections: [{ id: 'a', validation_status: 'ok' }, { id: 'b', validation_status: 'ok' }] }
  const failed = logic.applyValidation(initial, 'a', { result: 'failed', error_type: 'model_not_found' }, 'A', 'analysis')
  const [account, other] = failed.connections
  assert.equal(account.validation_status, 'ok')
  assert.equal(logic.failedCheck(account, 'analysis', 'A'), true)
  assert.equal(logic.failedCheck(account, 'analysis', 'B'), false)
  assert.equal(logic.failedCheck(account, 'vision', 'A'), false)
  assert.equal(logic.failedCheck(other, 'analysis', 'A'), false)
  const recovered = logic.applyValidation(failed, 'a', { ok: true }, 'A', 'analysis')
  assert.equal(logic.failedCheck(recovered.connections[0], 'analysis', 'A'), false)
  const invalid = logic.applyValidation(initial, 'a', { result: 'failed', error_type: 'invalid_key' }, 'A')
  assert.equal(logic.failedCheck(invalid.connections[0], 'analysis', 'B'), true)
})

test('pending-save merge preserves local changes, opaque returned credentials and remote account changes', () => {
  const sent = { ...fresh(), revision: 1, connections: [conn('a', 'compatible', { base_url: 'https://fixture.invalid/v1', api_key: 'fixture-submitted', has_key: true }), conn('removed', 'compatible')] }
  const pending = { ...sent, connections: [{ ...sent.connections[0], _http_headers_text: '{"X-Workspace":"fixture-late"}' }, sent.connections[1]], allow_send_frame: true }
  const returned = { ...sent, revision: 2, saved: true, chunk_size: 8000, connections: [conn('a', 'compatible', { base_url: 'https://fixture.invalid/v1', api_key: null, has_key: true }), conn('remote-added', 'compatible')] }
  const merged = logic.mergeSavedSettings(sent, pending, returned)
  assert.equal(merged.revision, 2)
  assert.equal(merged.saved, true)
  assert.equal(merged.chunk_size, 8000)
  assert.equal(merged.allow_send_frame, true)
  assert.equal(merged.connections[0]._http_headers_text, '{"X-Workspace":"fixture-late"}')
  assert.equal(merged.connections[0].api_key, null)
  assert.equal(merged.connections[0].has_key, true)
  assert.deepEqual(plain(merged.connections.map(c => c.id)), ['a', 'remote-added'])
  assert.equal(sent.connections[0].api_key, 'fixture-submitted')
})

test('pending request-input changes invalidate old returned validation as one coupled state', () => {
  for (const validation_status of ['failed', 'ok']) {
    const row = conn('a', 'compatible', { base_url: 'https://fixture.invalid/v1', validation_status: 'unchecked', validation_error_type: '', failed_model_checks: [] })
    const sent = { ...fresh(), connections: [row] }
    const returned = { ...sent, connections: [{ ...row, validation_status, validation_error_type: 'invalid_key', failed_model_checks: [{ purpose: 'analysis', model: 'old-model' }] }] }
    for (const patch of [
      { _http_headers_text: '{"X-Workspace":"fixture-new"}' }, { http_headers: { 'X-Workspace': 'fixture-new' } },
      { api_key: 'fixture-new' }, { base_url: 'https://different-fixture.invalid/v1' },
      { reasoning_effort: 'low' }, { extra_body: { fixture: true } }, { _extra_body_text: '{"fixture":true}' },
    ]) {
      const pending = { ...sent, connections: [{ ...row, ...patch }] }
      const merged = logic.mergeSavedSettings(sent, pending, returned).connections[0]
      assert.equal(merged.validation_status, 'unchecked', JSON.stringify(patch))
      assert.equal(merged.validation_error_type, '')
      assert.deepEqual(plain(merged.failed_model_checks), [])
    }
    assert.equal(logic.mergeSavedSettings(sent, sent, returned).connections[0].validation_status, validation_status)
  }
})

test('server endpoint drift cannot combine its new scope with a pending old-scope Header', () => {
  const wire = loadTs('requestOptions.ts')
  const row = conn('a', 'compatible', { base_url: 'https://original-fixture.invalid/v1', validation_status: 'unchecked' })
  const sent = { ...fresh(), connections: [row] }
  const pending = { ...sent, connections: [{ ...row, _http_headers_text: '{"X-Workspace":"fixture-original-only"}' }] }
  for (const patch of [{ base_url: 'https://different-fixture.invalid/v1' }, { provider: 'openai' }, { image_base_url: 'https://different-fixture.invalid/images' }]) {
    const returned = { ...sent, revision: 4, chunk_size: 9000, connections: [{ ...row, ...patch }] }
    const merged = logic.mergeSavedSettings(sent, pending, returned)
    assert.equal(merged.connections[0].base_url, row.base_url)
    assert.equal(merged.connections[0].provider, row.provider)
    assert.equal(merged.connections[0].image_base_url, row.image_base_url)
    assert.equal(merged.connections[0]._request_scope_conflict, true)
    assert.equal(merged.connections[0]._http_headers_text, pending.connections[0]._http_headers_text)
    assert.equal(merged.revision, 4)
    assert.equal(merged.chunk_size, 9000)
    assert.throws(() => wire.wireRequestOptions(merged.connections[0]))
  }
})

test('observable authentication drift also holds a pending old-account Header', () => {
  for (const patch of [{ has_key: false }, { api_key_masked: 'def…456' }, { has_http_headers: true }]) {
    const row = conn('a', 'compatible', { base_url: 'https://fixture.invalid/v1', api_key: null, has_key: true, api_key_masked: 'abc…123', has_http_headers: false })
    const sent = { ...fresh(), connections: [row] }
    const pending = { ...sent, connections: [{ ...row, _http_headers_text: '{"X-Workspace":"fixture-original-only"}' }] }
    const returned = { ...sent, connections: [{ ...row, ...patch }] }
    const merged = logic.mergeSavedSettings(sent, pending, returned)
    assert.equal(merged.connections[0]._request_scope_conflict, true)
    assert.equal(merged.connections[0].api_key_masked, row.api_key_masked)
    assert.equal(merged.connections[0]._http_headers_text, pending.connections[0]._http_headers_text)
  }
})

test('a real catalog draft accepts empty/default metadata on first save without locking pending Headers', () => {
  const catalog = loadTs('providerCatalogView.ts', { '../../i18n': i18n })
  const row = catalog.catalogDraftConnection(catalog.catalogPreset('siliconflow'), 'first-catalog-save')
  assert.equal(row.catalog_provider_id, undefined)
  const sent = { ...fresh(), connections: [row] }
  const pending = { ...sent, connections: [{ ...row, _http_headers_text: '{"X-Workspace":"fixture-first-save"}' }] }
  const returned = { ...sent, revision: 3, connections: [{ ...row, catalog_provider_id: '', has_key: false, has_http_headers: false, api_key_masked: '' }] }
  const merged = logic.mergeSavedSettings(sent, pending, returned)
  assert.equal(merged.connections[0]._request_scope_conflict, undefined)
  assert.equal(merged.connections[0]._http_headers_text, pending.connections[0]._http_headers_text)
  assert.equal(merged.revision, 3)
  const options = loadTs('requestOptions.ts')
  assert.deepEqual(plain(options.wireRequestOptions(merged.connections[0]).http_headers), { 'X-Workspace': 'fixture-first-save' })
  assert.equal(options.requestScopeIdentity(row), options.requestScopeIdentity(returned.connections[0]))
})

test('connected chatgpt_subscription connection is ready and persistable even before has_key reload', () => {
  const siwc = conn('chatgpt_subscription', 'chatgpt_subscription', {
    api_key: '',
    has_key: false,
    oauth_status: {
      supported: true,
      connected: true,
      status: 'connected',
      account_label: 'user@example.com',
      needs_reauth: false,
    },
  })
  assert.equal(logic.connectionReady(siwc), true)
  assert.equal(logic.persistableConnection(siwc, new Set()), true)
  const doc = { ...fresh(), analysis: null, connections: [siwc] }
  assert.equal(logic.saveIssue(doc, true), null)
})
