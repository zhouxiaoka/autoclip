const { test } = require('node:test')
const assert = require('node:assert/strict')
const { loadTs } = require('./load-ts.cjs')

const defaults = loadTs('modelDefaults.ts')
const slots = loadTs('defaultModelSlots.ts', { '../../i18n': { t: text => text } })
const logic = loadTs('modelSettingsLogic.ts', { '../../i18n': { t: text => text } })
const plain = value => JSON.parse(JSON.stringify(value))

const conn = (id, provider, extra = {}) => ({
  id, name: provider, provider, base_url: '', api_key: 'k', has_key: true,
  image_api: 'auto', image_base_url: '', validation_status: 'ok', ...extra,
})
const settings = (extra = {}) => ({
  version: 1, saved: true,
  connections: [conn('infi', 'infistar', { enabled_model_ids: ['gpt-4o-mini', 'qwen-plus'] }), conn('ds', 'dashscope'), conn('or', 'openrouter')],
  analysis: { connection_id: 'ds', model: 'qwen-plus', capability: 'text', model_source: 'user' },
  vision: null, cover: null,
  transcription: { provider: 'whisper_local', model: 'base', model_source: 'user' },
  cover_enabled: false, allow_send_frame: false, analysis_mode: 'auto', allow_visual_screening: true,
  chunk_size: 5000, min_score_threshold: .7, max_clips_per_collection: 5,
  ...extra,
})
const lists = {
  infi: { source: 'live', models: [
    { id: 'gpt-4o-mini', capability: 'multimodal', analysis: true, image: false },
    { id: 'qwen-plus', capability: 'text', analysis: true, image: false },
  ] },
  ds: { source: 'live', models: [
    { id: 'qwen-plus', capability: 'text', analysis: true, image: false },
    { id: 'qwen-vl-plus', capability: 'multimodal', analysis: true, image: false },
    { id: 'wanx2.1-t2i-turbo', analysis: false, image: true },
  ] },
  or: { source: 'live', models: [
    { id: 'gpt-4o-mini', capability: 'multimodal', analysis: true, image: false },
  ] },
}

test('four purpose slots and no video purpose', () => {
  assert.deepEqual(plain(slots.PURPOSE_IDS), ['analysis', 'vision', 'transcription', 'cover'])
  assert.equal(slots.PURPOSE_IDS.includes('video'), false)
  assert.deepEqual(plain(slots.COMING_SOON), ['配音 · 语音合成', '配乐 · 音乐'])
})

test('Bailian account models retain their purpose and fixed account through save', () => {
  const { expected } = require('../../backend/tests/fixtures/dashscope_model_settings.json')
  const state = settings({ connections: [conn('ds', 'dashscope', { enabled_model_ids: expected.map(m => m.id) })] })
  const account = { ds: { source: 'live', models: expected } }
  let next = state
  for (const [purpose, model] of Object.entries({ analysis: 'qwen4-max', vision: 'qwen4-max',
    transcription: 'qwen-audio-3.1-asr-flash', cover: 'qwen-image-2.1-pro' })) {
    const groups = slots.collectModelGroups(next, account, purpose)
    assert.ok(groups.some(g => g.modelId === model && g.offers.some(o => o.connectionId === 'ds' && o.selectable)))
    assert.ok(!groups.some(g => g.modelId === 'fixture-max-new'))
    next = slots.applyFixedSelection(next, purpose, model, 'ds')
    assert.equal(next[purpose].model_source, 'user')
  }
  assert.equal(logic.saveIssue(next), null)
  assert.equal(logic.forSave(next).allow_send_frame, false)
})

test('old files without model_source count as user; empty slots are preset', () => {
  assert.equal(slots.resolvedModelSource({ model: 'qwen-plus' }), 'user')
  assert.equal(slots.resolvedModelSource({ model: '' }), 'preset')
  assert.equal(slots.resolvedModelSource({ model: 'qwen-flash', model_source: 'preset' }), 'preset')
  assert.equal(slots.resolvedModelSource({ model: 'mine', model_source: 'user' }), 'user')
})

test('provider rank is recommended then popular then other', () => {
  assert.ok(slots.providerRank('apimart') < slots.providerRank('dashscope'))
  assert.equal(slots.providerRank('api88'), slots.providerRank('dashscope'))
  assert.ok(slots.providerRank('apimart') < slots.providerRank('infistar'))
  assert.equal(slots.providerRank('infistar'), slots.providerRank('openai'))
  assert.ok(slots.providerRank('dashscope') < slots.providerRank('openrouter'))
})

test('a live list without a suitable model does not invent catalog candidates', () => {
  const groups = slots.collectModelGroups(settings(), lists, 'transcription')
  assert.equal(groups.length, 0)
  const cover = slots.collectModelGroups(settings(), lists, 'cover')
  assert.equal(cover.some(group => group.modelId === 'wanx2.1-t2i-turbo'), true, 'image models that are on a live list stay')
  const emptyCover = slots.collectModelGroups(settings({
    connections: [conn('ds', 'dashscope')],
  }), { ds: { source: 'live', models: [{ id: 'qwen-plus', capability: 'text', analysis: true, image: false }] } }, 'cover')
  assert.equal(emptyCover.length, 0)
})

test('untouched visibility keeps recommended Bailian transcription models, including 3.1', () => {
  const vis = loadTs('modelVisibility.ts', {})
  const ds = conn('ds', 'dashscope')
  const models = [
    { id: 'qwen-plus', analysis: true, image: false },
    { id: 'qwen-audio-3.0-asr-flash', asr: true, asr_supported: true, asr_preview: false },
    { id: 'qwen-audio-3.1-asr-flash', asr: true, asr_supported: true, asr_preview: false },
    { id: 'qwen-audio-preview', asr: true, asr_supported: true, asr_preview: true },
  ]
  const state = settings({ connections: [ds] })
  const rec = plain(vis.recommendedModelIds(state, ds, models))
  assert.ok(rec.includes('qwen-audio-3.1-asr-flash'))
  assert.ok(rec.includes('qwen-audio-3.0-asr-flash'))
  assert.equal(rec.includes('qwen-audio-preview'), false)
  const groups = slots.collectModelGroups(state, { ds: { source: 'live', models } }, 'transcription').map(group => group.modelId)
  assert.ok(groups.includes('qwen-audio-3.1-asr-flash'))
  assert.ok(groups.includes('qwen-audio-3.0-asr-flash'))
  assert.equal(groups.includes('qwen-audio-preview'), false)
})

const whisper = { id: 'whisper-1', asr: true, asr_supported: true, asr_preview: false, analysis: false, image: false }
const live = models => ({ source: 'live', models })

test('cloud transcription follows Bailian then OpenAI, and skips 88API and Infistar', () => {
  const chosen = slots.applyCloudTranscription(settings())
  assert.equal(chosen.kind, 'selected')
  assert.equal(chosen.provider, 'dashscope')
  assert.equal(chosen.providerLabel, '阿里云百炼')
  assert.equal(chosen.model, 'qwen-audio-3.1-asr-flash')
  assert.equal(chosen.settings.transcription.provider, 'cloud')
  assert.equal(chosen.settings.transcription.connection_id, 'ds')
  assert.equal(chosen.settings.transcription.model_source, 'preset')
  const onlyOlder = slots.applyCloudTranscription(settings(), {
    ds: live([
      { id: 'qwen-audio-3.1-asr-flash', asr: true, asr_supported: true, asr_preview: true },
      { id: 'qwen-audio-3.0-asr-flash', asr: true, asr_supported: true, asr_preview: false },
    ]),
  })
  assert.equal(onlyOlder.model, 'qwen-audio-3.0-asr-flash')

  const only88 = settings({ connections: [conn('a88', 'api88')] })
  assert.deepEqual(plain(slots.applyCloudTranscription(only88)), { kind: 'add', provider: 'dashscope' })
  assert.deepEqual(plain(slots.applyCloudTranscription(only88, { a88: live([whisper]) })), { kind: 'add', provider: 'dashscope' })
  const onlyOpenAI = settings({ connections: [conn('oa', 'openai')] })
  assert.equal(slots.applyCloudTranscription(onlyOpenAI).kind, 'wait')
  const failedOpenAI = { oa: { source: 'catalog', preview: true, models: [whisper] } }
  assert.deepEqual(plain(slots.applyCloudTranscription(onlyOpenAI, failedOpenAI)), { kind: 'add', provider: 'dashscope' })
  assert.deepEqual(plain(slots.applyCloudTranscription(onlyOpenAI, { oa: { source: 'live', preview: true, models: [whisper] } })), { kind: 'add', provider: 'dashscope' })
  const fellThrough = slots.applyCloudTranscription(settings({
    connections: [conn('a88', 'api88'), conn('oa', 'openai')],
  }), { a88: failedOpenAI.oa, oa: live([whisper]) })
  assert.equal(fellThrough.provider, 'openai')
  assert.equal(fellThrough.model, 'whisper-1')
  assert.deepEqual(plain(slots.applyCloudTranscription(onlyOpenAI, {}, { timedOut: true })), { kind: 'add', provider: 'dashscope' })
  assert.equal(slots.cloudTranscriptionWaitExpired(1_000, 10_999), false)
  assert.equal(slots.cloudTranscriptionWaitExpired(1_000, 11_000), true)
  const targets = slots.cloudTranscriptionDiscoverTargets(settings({
    connections: [
      conn('oa', 'openai'), conn('a88', 'api88'), conn('deep', 'deepseek'),
      conn('infi', 'infistar', { api_key: '', has_key: false }),
    ],
  })).map(connection => connection.provider)
  assert.deepEqual(JSON.parse(JSON.stringify(targets)), ['openai'])
  const openai = slots.applyCloudTranscription(onlyOpenAI, { oa: live([whisper]) })
  assert.equal(openai.provider, 'openai')
  assert.equal(openai.model, 'whisper-1')

  const both = slots.applyCloudTranscription(settings({
    connections: [conn('a88', 'api88'), conn('ds', 'dashscope')],
  }), { a88: live([whisper]), ds: live([{ id: 'qwen-audio-3.1-asr-flash', asr: true, asr_supported: true }]) })
  assert.equal(both.provider, 'dashscope')
  assert.equal(both.model, 'qwen-audio-3.1-asr-flash')

  const skipped = slots.applyCloudTranscription(settings({ connections: [conn('infi', 'infistar')] }), {
    infi: live([{ id: 'gpt-4o-mini', analysis: true, image: false }, { id: 'whisper-1', asr: true, asr_supported: true }]),
  })
  assert.deepEqual(plain(skipped), { kind: 'add', provider: 'dashscope' })

  const deepseek = slots.applyCloudTranscription(settings({ connections: [conn('deep', 'deepseek')] }))
  assert.deepEqual(plain(deepseek), { kind: 'add', provider: 'dashscope' })
  const noKey = slots.applyCloudTranscription(settings({
    connections: [conn('ds', 'dashscope', { api_key: '', has_key: false })],
  }))
  assert.equal(noKey.kind, 'add')
})

test('local Whisper stays until the user asks to switch, then a later Bailian save can apply it', () => {
  const state = settings()
  const before = plain(state.transcription)
  const idle = slots.applyRequestedCloudTranscription('', state)
  assert.equal(idle.kind, 'idle')
  assert.deepEqual(plain(state.transcription), before)
  const pendingNoKey = settings({
    connections: [conn('ds', 'dashscope', { api_key: '', has_key: false })],
  })
  assert.equal(slots.cloudTranscriptionSavePatch(true, pendingNoKey), undefined)
  assert.equal(slots.cloudTranscriptionSavePatch(false, settings()), undefined)
  const ready = slots.cloudTranscriptionSavePatch(true, settings())
  assert.equal(ready.transcription.provider, 'cloud')
  assert.equal(ready.transcription.model, 'qwen-audio-3.1-asr-flash')
  assert.equal(ready.transcription.connection_id, 'ds')
  assert.equal(ready.transcription.model_source, 'preset')
  const older = slots.cloudTranscriptionSavePatch(true, settings(), {
    ds: live([
      { id: 'qwen-audio-3.1-asr-flash', asr: true, asr_supported: true, asr_preview: true },
      { id: 'qwen-audio-3.0-asr-flash', asr: true, asr_supported: true, asr_preview: false },
    ]),
  })
  assert.equal(older.transcription.model, 'qwen-audio-3.0-asr-flash')
})

test('cloud transcription only lists models with a supported, non-preview ASR route', () => {
  const asrLists = {
    ds: { source: 'live', models: [
      { id: 'qwen-audio-3.0-asr-flash', asr: true, asr_supported: true, analysis: false, image: false },
      { id: 'paraformer-v2', asr: true, asr_supported: false, analysis: false, image: false },
      { id: 'qwen-audio-preview', asr: true, asr_supported: true, asr_preview: true, analysis: false, image: false },
      { id: 'qwen-plus', capability: 'text', analysis: true, image: false },
    ] },
  }
  const groups = slots.collectModelGroups(settings({ connections: [conn('ds', 'dashscope')] }), asrLists, 'transcription')
  assert.equal(groups.length, 1)
  assert.equal(groups[0].modelId, 'qwen-audio-3.0-asr-flash')
})

test('a key without a passed access check is not shown as connected', () => {
  const state = settings({
    connections: [
      conn('ds', 'dashscope', { validation_status: 'unchecked' }),
      conn('infi', 'infistar', { validation_status: 'failed' }),
    ],
  })
  const groups = slots.collectModelGroups(state, lists, 'analysis')
  const qwen = groups.find(group => group.modelId === 'qwen-plus')
  assert.ok(qwen)
  assert.equal(qwen.offers.every(offer => offer.connected === false), true)
  assert.equal(slots.preferredOffer(qwen.offers), undefined)
})

test('the same model id is listed once and smart pick prefers the sponsor connection', () => {
  const groups = slots.collectModelGroups(settings(), lists, 'analysis')
  const gpt = groups.find(group => group.modelId === 'gpt-4o-mini')
  assert.ok(gpt)
  assert.equal(gpt.offers.length >= 2, true)
  const preferred = slots.preferredOffer(gpt.offers)
  assert.equal(preferred.provider, 'infistar')
  assert.deepEqual(plain(gpt.offers.map(offer => offer.connectionId).sort()), ['infi', 'or'], 'only configured accounts appear')
  const next = slots.applySmartSelection(settings(), 'analysis', 'gpt-4o-mini', preferred.connectionId)
  assert.equal(next.analysis.model, 'gpt-4o-mini')
  assert.equal(next.analysis.connection_id, 'infi')
  assert.equal(next.analysis.model_source, 'preset')
})

test('fixed selection pins the chosen connection and marks user', () => {
  const next = slots.applyFixedSelection(settings(), 'analysis', 'qwen-plus', 'ds')
  assert.equal(next.analysis.model_source, 'user')
  assert.equal(next.analysis.connection_id, 'ds')
  assert.equal(slots.isFixedSelected(next, 'analysis', 'qwen-plus', { modelId: 'qwen-plus', provider: 'dashscope', connectionId: 'ds', connected: true, displayName: '阿里云百炼' }), true)
})

test('vision follow warns only when the followed model is known to lack vision', () => {
  // D7: auto + text does not warn (subtitle fallback); explicit visual does.
  const state = settings()
  assert.equal(slots.visionWarning(state, lists), null, 'auto + text-only analysis does not warn')
  assert.equal(slots.visionWarning({ ...state, analysis_mode: 'visual' }, lists), 'follow')
  const withVision = slots.applySmartSelection(state, 'analysis', 'qwen-vl-plus', 'ds')
  assert.equal(slots.visionWarning({ ...withVision, vision: null }, lists), null)
  const independent = slots.applyFixedSelection(state, 'vision', 'gpt-4o-mini', 'infi')
  assert.equal(slots.visionWarning(independent, lists), null)
  const badPick = slots.applyFixedSelection({ ...state, analysis_mode: 'visual' }, 'vision', 'qwen-plus', 'ds')
  assert.equal(slots.visionWarning(badPick, lists), 'selected')
  assert.equal(slots.visionWarning(settings({ analysis: { connection_id: 'ds', model: 'qwen-plus', capability: 'auto', model_source: 'user' } }), {}), null, 'unknown capability is not a red warning')
  assert.equal(slots.visionWarning(settings({ analysis_mode: 'subtitle' }), lists), null, 'subtitle mode does not need vision')
})

test('N2: both vision warnings follow the backend mode/capability contract', () => {
  for (const mode of ['auto', 'visual', 'subtitle']) {
    for (const separate of [false, true]) {
      for (const capability of ['text', 'multimodal', 'auto', undefined]) {
        for (const listed of ['text', 'multimodal', null]) {
          const binding = { connection_id: 'ds', model: 'alias', capability }
          const state = settings({ analysis_mode: mode, analysis: binding, vision: separate ? binding : null })
          const metadata = { ds: { models: listed ? [{ id: 'alias', capability: listed }] : [] } }
          const resolved = capability && capability !== 'auto' ? capability : listed
          // D7: only explicit visual mode blocks when model is not confirmed multimodal
          const blocked = mode === 'visual' && resolved !== 'multimodal' 
          assert.equal(logic.visionFollowLacksCapability(state, metadata), blocked)
          assert.equal(slots.visionWarning(state, metadata), blocked ? (separate ? 'selected' : 'follow') : null)
          assert.equal(slots.slotTelemetry(state, metadata).vision_follow_lacks_vision, blocked)
        }
      }
    }
    const empty = settings({ analysis_mode: mode, analysis: null })
    assert.equal(logic.visionFollowLacksCapability(empty, {}), mode === 'visual')
    assert.equal(slots.visionWarning(empty, {}), mode === 'visual' ? 'follow' : null)
  }
})

test('cover off keeps the cover assignment and cover_enabled', () => {
  const on = slots.applySmartSelection(settings(), 'cover', 'wanx2.1-t2i-turbo', 'ds')
  assert.equal(on.cover_enabled, true)
  assert.equal(on.cover.model, 'wanx2.1-t2i-turbo')
  assert.equal(on.cover.model_source, 'preset')
  const off = slots.applyCoverOff(on)
  assert.equal(off.cover_enabled, false)
  assert.equal(off.cover.model, 'wanx2.1-t2i-turbo')
  assert.deepEqual(plain(slots.slotSummary(off, lists, 'cover')), { kind: 'off' })
})

test('vision follow and local transcription summaries', () => {
  assert.deepEqual(plain(slots.slotSummary(settings(), lists, 'vision')), { kind: 'follow', model: 'qwen-plus' })
  assert.deepEqual(plain(slots.slotSummary(settings(), lists, 'transcription')), { kind: 'local', model: 'base', provider: 'whisper_local' })
  const cloud = slots.applySmartSelection(settings(), 'transcription', 'qwen-audio', 'ds')
  assert.equal(cloud.transcription.model_source, 'preset')
  assert.equal(cloud.transcription.provider, 'cloud')
})

test('hidden non-vision count and vision-only groups', () => {
  assert.equal(slots.hiddenNonVisionCount(lists), 1)
  const vision = slots.collectModelGroups(settings(), lists, 'vision')
  assert.equal(vision.some(group => group.modelId === 'qwen-plus'), false)
  assert.equal(vision.some(group => group.modelId === 'qwen-vl-plus'), true)
  assert.equal(vision.some(group => group.modelId === 'gpt-4o-mini'), true)
})

test('slot telemetry is enums and a boolean — never a model id', () => {
  const payload = plain(slots.slotTelemetry(settings(), lists))
  assert.equal(payload.analysis_source, 'user')
  assert.equal(payload.vision_source, 'follow')
  assert.equal(payload.cover_source, 'frame')
  assert.equal(payload.transcription_source, 'whisper_local')
  // D7: auto + text-only does not set the lacks flag
  assert.equal(payload.vision_follow_lacks_vision, false)
  assert.equal(plain(slots.slotTelemetry(settings({ analysis_mode: 'visual' }), lists)).vision_follow_lacks_vision, true)
  assert.equal(JSON.stringify(payload).includes('qwen'), false)
  assert.equal(JSON.stringify(payload).includes('gpt'), false)
})


test('U2 reuses U1 compatible catalog connections without duplicate provider offers', () => {
  const gateway = conn('or', 'compatible', { name: 'OpenRouter', base_url: 'https://openrouter.ai/api/v1' })
  const state = settings({ connections: [gateway], analysis: { connection_id: 'or', model: 'gpt-4o-mini', capability: 'auto', model_source: 'user' } })
  const groups = slots.collectModelGroups(state, { or: lists.or }, 'analysis')
  const group = groups.find(item => item.modelId === 'gpt-4o-mini')
  const offer = group.offers.find(item => item.provider === 'openrouter')
  assert.equal(offer.connected, true)
  assert.equal(offer.connectionId, 'or')
  assert.equal(group.offers.some(item => item.provider === 'compatible'), false)
  assert.equal(slots.slotSummary(state, lists, 'analysis').provider, 'OpenRouter')
  const next = slots.applySmartSelection(state, 'analysis', group.modelId, offer.connectionId)
  assert.equal(next.connections[0].provider, 'compatible', 'routing retains the U1 connection API')
  assert.equal(next.analysis.model_source, 'preset')
})

test('compatible catalog offers require validation for live and enriched models', () => {
  const infi = { ...lists.infi, models: [{ id: 'deepseek-flash', capability: 'text', analysis: true, image: false }] }
  for (const validation_status of [undefined, 'unchecked', 'failed', 'ok']) {
    const gateway = conn('ds', 'compatible', {
      name: 'DeepSeek', base_url: 'https://api.deepseek.com', validation_status,
    })
    const state = settings({ connections: [conn('infi', 'infistar'), gateway] })
    for (const gatewayList of [undefined, { source: 'live', models: infi.models }]) {
      const groups = slots.collectModelGroups(state, { infi, ...(gatewayList ? { ds: gatewayList } : {}) }, 'analysis')
      const group = groups.find(item => item.modelId === 'deepseek-flash')
      const offers = group.offers.filter(item => item.provider === 'deepseek')
      assert.equal(offers.length, 1)
      assert.equal(group.offers.some(item => item.provider === 'compatible'), false)
      assert.equal(offers[0].connectionId, 'ds')
      assert.equal(offers[0].connected, validation_status === 'ok' && !!gatewayList)
      assert.equal(!!slots.preferredOffer(offers), validation_status === 'ok' && !!gatewayList)
    }
  }
})

test('catalog enrichment respects authoritative lists on compatible connections', () => {
  const gateway = conn('ds', 'compatible', { name: 'DeepSeek', base_url: 'https://api.deepseek.com' })
  const state = settings({ connections: [conn('infi', 'infistar'), gateway] })
  const infi = { ...lists.infi, models: [{ id: 'deepseek-flash', capability: 'text', analysis: true, image: false }] }
  for (const source of ['live', 'cache']) {
    for (const models of [[], [{ id: 'deepseek-flash', capability: 'text', analysis: false, image: true }]]) {
      const groups = slots.collectModelGroups(state, { infi, ds: { source, models } }, 'analysis')
      const group = groups.find(item => item.modelId === 'deepseek-flash')
      assert.ok(group)
      assert.equal(group.offers.some(offer => offer.provider === 'deepseek'), false)
      assert.equal(group.offers.some(offer => offer.provider === 'compatible'), false)
    }
  }
})

test('missing account lists never certify a model or enable smart selection', () => {
  const gateway = conn('ds', 'compatible', { name: 'DeepSeek', base_url: 'https://api.deepseek.com' })
  const state = settings({ connections: [conn('infi', 'infistar'), gateway] })
  assert.ok(slots.collectModelGroups(state, {}, 'analysis').every(group => !slots.preferredOffer(group.offers)))
  const infi = { ...lists.infi, models: [{ id: 'deepseek-flash', capability: 'text', analysis: true, image: false }] }
  const groups = slots.collectModelGroups(state, { infi }, 'analysis')
  const group = groups.find(item => item.modelId === 'deepseek-flash')
  const offer = group.offers.find(item => item.provider === 'deepseek')
  assert.ok(offer)
  assert.equal(offer.connectionId, 'ds')
  assert.equal(offer.connected, false)
  assert.equal(slots.preferredOffer([offer]), undefined)
})

test('catalog and preview lists never qualify a validated connection for smart routing', () => {
  for (const flags of [
    { source: 'catalog' }, { source: 'catalog', preview: false },
    { source: 'live', preview: true }, { source: 'cache', preview: true },
  ]) {
    const groups = slots.collectModelGroups(settings(), {
      ...lists, infi: { ...lists.infi, ...flags },
    }, 'analysis')
    const gpt = groups.find(group => group.modelId === 'gpt-4o-mini')
    assert.equal(gpt.offers.some(offer => offer.connectionId === 'infi'), false, 'a public preview cannot add an unlisted model')
    assert.equal(slots.preferredOffer(gpt.offers).connectionId, 'or')
  }
  const cached = slots.collectModelGroups(settings(), {
    infi: { ...lists.infi, source: 'cache', preview: false },
  }, 'analysis')
  assert.equal(slots.preferredOffer(cached.find(group => group.modelId === 'gpt-4o-mini').offers).connectionId, 'infi')
})

test('D1: first cover fixed/smart pick stays independent; analysis switch does not migrate it', () => {
  const base = settings({ cover: null, cover_enabled: false, cover_follows_analysis: undefined })
  const fixed = slots.applyFixedSelection(base, 'cover', 'wanx2.1-t2i-turbo', 'ds')
  assert.equal(fixed.cover_follows_analysis, false, 'first fixed cover pick must not invent follow')
  assert.equal(fixed.cover.connection_id, 'ds')
  assert.equal(fixed.cover.model_source, 'user')
  const smart = slots.applySmartSelection(base, 'cover', 'wanx2.1-t2i-turbo', 'ds')
  assert.equal(smart.cover_follows_analysis, false, 'first smart cover pick must not invent follow')
  // Save-reopen analogue: independent cover on analysis connection, then switch analysis
  const independent = { ...fixed, cover_follows_analysis: false }
  const switched = defaults.syncFollowingCover(independent, {
    ...independent,
    analysis: { connection_id: 'infi', model: 'gpt-4o-mini', capability: 'auto', model_source: 'user' },
  })
  assert.equal(switched.cover.connection_id, 'ds', 'independent cover stays on A after analysis moves to B')
  assert.equal(switched.cover_follows_analysis, false)
})

test('E1: an already-following cover re-picked as fixed/smart becomes independent and survives an analysis switch', () => {
  for (const pick of ['applyFixedSelection', 'applySmartSelection']) {
    const following = settings({
      cover: { connection_id: 'ds', model: 'wanx2.0', capability: 'auto', model_source: 'preset' },
      cover_enabled: true, cover_follows_analysis: true,
    })
    const picked = slots[pick](following, 'cover', 'wanx2.1-t2i-turbo', 'ds')
    assert.equal(picked.cover_follows_analysis, false, `${pick} on a following cover must clear follow`)
    // save → reopen → analysis moves to another provider
    const reopened = logic.prepareLoaded(plain(logic.forSave(picked)))
    const switched = slots.applyFixedSelection(reopened, 'analysis', 'gpt-4o-mini', 'infi')
    assert.equal(switched.analysis.connection_id, 'infi')
    assert.equal(switched.cover.connection_id, 'ds', `${pick}: cover must stay on its own provider`)
    assert.equal(switched.cover.model, 'wanx2.1-t2i-turbo', `${pick}: picked cover model must not be replaced`)
  }
})

test('E1: cover-section model pick (setCoverModel) on a following cover is independent', () => {
  const following = settings({
    cover: { connection_id: 'ds', model: 'wanx2.0', capability: 'auto', model_source: 'preset' },
    cover_enabled: true, cover_follows_analysis: true,
  })
  const picked = logic.setCoverModel(following, 'ds', 'wanx2.1-t2i-turbo')
  assert.equal(picked.cover_follows_analysis, false)
  const switched = slots.applyFixedSelection(picked, 'analysis', 'gpt-4o-mini', 'infi')
  assert.equal(switched.cover.connection_id, 'ds')
  assert.equal(switched.cover.model, 'wanx2.1-t2i-turbo')
})

test('visibility: untouched gateway lists enable a recommendation; explicit lists are strict', () => {
  const vis = loadTs('modelVisibility.ts', {})
  const gw = conn('gw', 'api88')
  const models = ['claude-sonnet-5', 'claude-sonnet-4-6', 'claude-opus-5', 'gpt-6-sol', 'codex-auto-review', 'gemini-3-pro', 'grok-4.5', 'mimo-v2.5']
    .map(id => ({ id, analysis: true, image: false }))
    .concat([{ id: 'gpt-image-2', analysis: false, image: true }, { id: 'veo-3.1', analysis: false, image: false, kind: 'video' }])
  const base = settings({ connections: [gw] })
  const rec = plain(vis.recommendedModelIds(base, gw, models))
  assert.ok(rec.includes('claude-sonnet-5') && rec.includes('claude-opus-5') && rec.includes('gpt-image-2'))
  assert.equal(rec.includes('claude-sonnet-4-6') || rec.includes('codex-auto-review') || rec.includes('veo-3.1'), false)
  assert.ok(rec.length < models.length)
  const groups = slots.collectModelGroups(base, { gw: { source: 'live', models } }, 'analysis').map(g => g.modelId)
  assert.ok(groups.includes('claude-sonnet-5') && !groups.includes('codex-auto-review'))
  const strict = settings({ connections: [{ ...gw, enabled_model_ids: ['grok-4.5'] }] })
  assert.deepEqual(plain(slots.collectModelGroups(strict, { gw: { source: 'live', models } }, 'analysis').map(g => g.modelId)), ['grok-4.5'])
})

test('configured Bailian and DeepSeek analysis models can be chosen before an account list or successful probe', () => {
  const bailian = conn('aliyun', 'dashscope', { validation_status: 'unchecked', api_key: undefined })
  const deepseek = conn('deep', 'compatible', { name: 'DeepSeek', base_url: 'https://api.deepseek.com', validation_status: undefined, api_key: undefined })
  const state = settings({ connections: [bailian, deepseek], analysis: { connection_id: 'aliyun', model: 'qwen-plus', model_source: 'user' } })
  const groups = slots.collectModelGroups(state, {}, 'analysis')
  const bailianOffer = groups.find(g => g.modelId === 'qwen-plus')?.offers.find(o => o.connectionId === 'aliyun')
  const deepOffer = groups.flatMap(g => g.offers).find(o => o.connectionId === 'deep' && o.modelId.startsWith('deepseek'))
  for (const offer of [bailianOffer, deepOffer]) {
    assert.ok(offer?.selectable, 'configured accounts have a fixed choice even before verification')
    assert.equal(offer.connected, false, 'discovery fallback does not certify credentials')
  }
  const next = slots.applyFixedSelection(state, 'analysis', deepOffer.modelId, deepOffer.connectionId)
  assert.equal(logic.forSave(next).analysis.connection_id, 'deep')
  assert.equal(logic.validationTargets(next)[0].model, deepOffer.modelId)
  assert.equal(slots.collectModelGroups(state, { deep: { source: 'live', models: [] } }, 'analysis')
    .some(g => g.offers.some(o => o.connectionId === 'deep' && o.selectable)), false)
  for (const c of [{ ...deepseek, has_key: false }, { ...deepseek, enabled_model_ids: [] }, { ...deepseek, validation_status: 'failed' }]) {
    assert.equal(slots.collectModelGroups(settings({ connections: [c] }), {}, 'analysis')
      .some(g => g.offers.some(o => o.selectable)), false)
  }
})

test('hiding a model keeps its active assignment but excludes it from pickers and cloud-ASR shortcuts', () => {
  const state = settings({ connections: [conn('ds', 'dashscope', { enabled_model_ids: [] })] })
  assert.equal(slots.collectModelGroups(state, lists, 'analysis').length, 0)
  assert.equal(slots.slotSummary(state, lists, 'analysis').model, 'qwen-plus')
  const asr = { id: 'qwen-audio-3.1-asr-flash', asr: true, asr_supported: true }
  const live = { ds: { source: 'live', models: [asr] } }
  assert.equal(slots.applyCloudTranscription(state, live).kind, 'add')
  assert.equal(slots.cloudTranscriptionSavePatch(true, state, live), undefined)
  assert.notEqual(slots.applyCloudTranscription(state).kind, 'selected')
})

test('default slots rank eligible AIMLAPI cover and vision options without changing other hosts', () => {
  for (const [purpose, first, second] of [
    ['cover', 'openai/gpt-image-2.6-flare', 'openai/gpt-image-2'],
    ['vision', 'google/gemini-3.8-flash', 'google/gemini-3.1-flash-lite'],
  ]) {
    const ids = [second, first]
    const list = { source: 'live', models: ids.map(id => ({
      id, image: purpose === 'cover', analysis: purpose === 'vision', capability: 'multimodal',
    })) }
    const options = (host, enabled = ids) => {
      const connection = conn('ac', 'compatible', { base_url: 'https://' + host + '/v1', enabled_model_ids: enabled })
      return plain(slots.collectModelGroups(settings({ connections: [connection] }), { ac: list }, purpose).map(g => g.modelId))
    }
    assert.deepEqual(options('api.aimlapi.com'), [first, second])
    assert.deepEqual(options('api.aimlapi.com.example.org'), ids)
    assert.deepEqual(options('api.aimlapi.com', [second]), [second])
  }
})
