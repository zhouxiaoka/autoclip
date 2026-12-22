const test = require('node:test')
const assert = require('node:assert/strict')
const { loadTs } = require('./load-ts.cjs')

const i18n = { t: (x) => x }
const providers = {
  PROVIDERS: {
    gemini: { name: 'Gemini' },
    ollama: { name: 'Ollama', local: { baseUrl: 'http://localhost:11434/v1' } },
    lmstudio: { name: 'LM Studio', local: { baseUrl: 'http://127.0.0.1:1234/v1' } },
  },
}
const access = loadTs('providerAccess.ts', { '../../i18n': i18n, './providers': providers })
const logic = loadTs('modelSettingsLogic.ts', { '../../i18n': i18n, './providers': providers, './providerAccess': access })
const certified = loadTs('certifiedPresets.ts', { '../../i18n': i18n })
const codes = loadTs('../../analytics/connectionTestCode.ts')

function makeConn(overrides = {}) {
  return {
    id: 'conn-1',
    provider: 'gemini',
    name: 'Gemini',
    api_key: 'AIzaSyValidKey123456',
    has_key: true,
    base_url: '',
    ...overrides,
  }
}

function makeSettings(overrides = {}) {
  return {
    version: 2,
    revision: 1,
    connections: [makeConn()],
    analysis: { connection_id: 'conn-1', model: 'gemini-2.5-flash', capability: 'auto', model_source: 'preset' },
    vision: null,
    transcription: { provider: 'whisper_local', connection_id: '', model: '' },
    cover: null,
    cover_enabled: false,
    cover_follows_analysis: true,
    prefer_local_cover: false,
    allow_send_frame: true,
    analysis_mode: 'auto',
    allow_visual_screening: true,
    chunk_size: 5000,
    min_score_threshold: 0.7,
    max_clips_per_collection: 5,
    llm_max_concurrency: 4,
    seen_notices: [],
    ...overrides,
  }
}

test('repairDanglingSecondarySlots cleans up deleted secondary connections so save is not blocked by reason=provider', () => {
  const dirty = makeSettings({
    vision: { connection_id: 'deleted-conn', model: 'gpt-4o', capability: 'multimodal', model_source: 'user' },
    cover_enabled: true,
    cover_follows_analysis: false,
    cover: { connection_id: 'deleted-conn', model: 'dall-e-3', capability: 'auto', model_source: 'user' },
    transcription: { provider: 'cloud', connection_id: 'deleted-conn', model: 'whisper-1' },
  })
  const repaired = logic.repairDanglingSecondarySlots(dirty)
  assert.equal(repaired.vision, null)
  assert.equal(repaired.cover_enabled, false)
  assert.equal(repaired.cover, null)
  assert.equal(repaired.transcription.provider, 'whisper_local')
  assert.equal(logic.saveIssue(repaired), null)
})

test('saveIssue preserves provider reason when unbound and clears once secondary slots are repaired', () => {
  const trulyEmpty = makeSettings({ connections: [], analysis: null })
  assert.deepEqual({ ...logic.saveIssue(trulyEmpty) }, { role: 'analysis', reason: 'provider' })
})

test('lmstudio does not certify Ollama colon-tag models', () => {
  assert.equal(certified.isCertifiedModel('lmstudio', 'qwen2.5:14b'), false)
  assert.equal(certified.isCertifiedModel('ollama', 'qwen2.5:14b'), true)
})

test('codeFromRequestError always emits a non-empty closed-set connection_test_error_code', () => {
  const samples = [
    codes.codeFromRequestError({ code: 'ERR_NETWORK' }, { desktop: true }),
    codes.codeFromRequestError({ code: 'ECONNABORTED' }),
    codes.codeFromRequestError({ response: { status: 502 } }),
    codes.codeFromRequestError(new Error('unexpected')),
  ]
  for (const c of samples) {
    assert.ok(c)
    assert.equal(codes.isConnectionTestErrorCode(c), true, `invalid error_code: ${c}`)
  }
})
