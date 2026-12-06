const { test } = require('node:test')
const assert = require('node:assert/strict')
const { loadTs } = require('./load-ts.cjs')

const vis = loadTs('modelVisibility.ts', {})
const setup = loadTs('providerModelSetup.ts', {})

const baseSettings = {
  version: 1, saved: true, connections: [],
  analysis: null, vision: null, cover: null,
  transcription: { provider: 'whisper_local', model: 'base' },
  cover_enabled: false, allow_send_frame: true, analysis_mode: 'auto', allow_visual_screening: true,
  chunk_size: 5000, min_score_threshold: 0.7, max_clips_per_collection: 5,
}

test('OpenAI live catalog surfaces newest GPT-6.2/6/5.4 models instead of hiding them behind gpt-4o-mini', () => {
  const conn = { id: 'oai', name: 'OpenAI', provider: 'openai', catalog_provider_id: 'openai', base_url: '', has_key: true }
  const models = [
    { id: 'gpt-4o-mini', analysis: true, capability: 'multimodal', kind: 'language' },
    { id: 'gpt-5-mini', analysis: true, capability: 'multimodal', kind: 'language' },
    { id: 'gpt-5.4-mini', analysis: true, capability: 'multimodal', kind: 'language' },
    { id: 'gpt-5.4-2026-03-05', analysis: true, capability: 'multimodal', kind: 'language' },
    { id: 'gpt-6-luna', analysis: true, capability: 'multimodal', kind: 'language' },
    { id: 'gpt-6-astra-healthcare', analysis: true, capability: 'multimodal', kind: 'language' },
    { id: 'gpt-6.2-astra', analysis: true, capability: 'multimodal', kind: 'language' },
    { id: 'gpt-6.2-sol', analysis: true, capability: 'multimodal', kind: 'language' },
    { id: 'gpt-image-2.5-flare', image: true, kind: 'image' },
    { id: 'gpt-image-2.6-flare', image: true, kind: 'image' },
  ]
  const visible = vis.recommendedModelIds({ ...baseSettings, connections: [conn] }, conn, models)
  assert.equal(visible[0], 'gpt-6.2-sol')
  assert.ok(visible.includes('gpt-6.2-astra'))
  assert.ok(visible.includes('gpt-6-luna'))
  assert.equal(visible.includes('gpt-6-astra-healthcare'), false)
  assert.equal(visible.includes('gpt-5.4-2026-03-05'), false)
  assert.ok(visible.includes('gpt-image-2.6-flare'))

  assert.equal(setup.pickRecommendedTestModel(conn, { source: 'live', models }), 'gpt-6.2-sol')
  const configured = setup.recommendProviderSetup({ ...baseSettings, connections: [conn] }, conn, { source: 'live', models })
  assert.equal(configured.analysis.model, 'gpt-6.2-sol')
  assert.equal(configured.vision.model, 'gpt-6.2-sol')
  assert.equal(configured.cover.model, 'gpt-image-2.6-flare')
})

test('Gemini live catalog surfaces Gemini 4 and 3.8-flash ahead of retired 2.5-flash', () => {
  const conn = { id: 'gem', name: 'Google Gemini', provider: 'gemini', catalog_provider_id: 'gemini', base_url: '', has_key: true }
  const models = [
    { id: 'gemini-2.5-flash', analysis: true, capability: 'multimodal', kind: 'language' },
    { id: 'gemini-3.8-flash', analysis: true, capability: 'multimodal', kind: 'language' },
    { id: 'gemini-3.8-flash-tts', analysis: false, kind: 'audio' },
    { id: 'gemini-4-carbon', analysis: true, capability: 'multimodal', kind: 'language' },
    { id: 'gemini-4-hydrogen', analysis: true, capability: 'multimodal', kind: 'language' },
    { id: 'gemini-4-neon', analysis: true, capability: 'multimodal', kind: 'language' },
    { id: 'gemma-4-31b-it', analysis: true, capability: 'text', kind: 'language' },
  ]
  const visible = vis.recommendedModelIds({ ...baseSettings, connections: [conn] }, conn, models)
  assert.ok(visible[0].startsWith('gemini-4-'))
  assert.ok(visible.includes('gemini-4-hydrogen'))
  assert.ok(visible.includes('gemini-3.8-flash'))
  assert.equal(visible.includes('gemma-4-31b-it'), false)

  const picked = setup.pickRecommendedTestModel(conn, { source: 'live', models })
  assert.ok(picked.startsWith('gemini-4-'))
  const configured = setup.recommendProviderSetup({ ...baseSettings, connections: [conn] }, conn, { source: 'live', models })
  assert.ok(configured.analysis.model.startsWith('gemini-4-'))
})

test('Claude tier-first releases promote newer versions while compact YYYYMMDD snapshots stay excluded', () => {
  assert.deepEqual(Array.from(vis.modelVersionTuple('claude-sonnet-4-6')), [4, 6])
  assert.deepEqual(Array.from(vis.modelVersionTuple('claude-opus-4-8')), [4, 8])
  const newerClaude = Array.from(vis.strictlyNewerGeneralModels(
    ['claude-sonnet-4-5', 'claude-sonnet-4-6', 'claude-opus-4-8', 'claude-opus-4-8-20261201'],
    ['claude-sonnet-4-5'],
    'language',
  ))
  assert.deepEqual(newerClaude, ['claude-opus-4-8', 'claude-sonnet-4-6'])
  const newerGpt = Array.from(vis.strictlyNewerGeneralModels(
    ['gpt-5-mini', 'gpt-6', 'gpt-6-20261201'],
    ['gpt-5-mini'],
    'language',
  ))
  assert.deepEqual(newerGpt, ['gpt-6'])
})

test('Missing curated max model does not lower threshold and curated image picks stay enabled', () => {
  const gemConn = { id: 'gem', name: 'Google Gemini', provider: 'gemini', catalog_provider_id: 'gemini', base_url: '', has_key: true }
  const gemModels = [
    { id: 'gemini-2.5-flash', analysis: true, capability: 'multimodal', kind: 'language' },
    { id: 'gemini-3.7-flash', analysis: true, capability: 'multimodal', kind: 'language' },
  ]
  const gemVisible = vis.recommendedModelIds({ ...baseSettings, connections: [gemConn] }, gemConn, gemModels)
  assert.equal(gemVisible[0], 'gemini-2.5-flash')
  assert.equal(gemVisible.includes('gemini-3.7-flash'), false)

  const oaiConn = { id: 'oai', name: 'OpenAI', provider: 'openai', catalog_provider_id: 'openai', base_url: '', has_key: true }
  const oaiModels = [
    { id: 'gpt-5-mini', analysis: true, capability: 'multimodal', kind: 'language' },
    { id: 'gpt-image-2.5', image: true, kind: 'image' },
    { id: 'gpt-image-2.5-mini', image: true, kind: 'image' },
    { id: 'gpt-image-1', image: true, kind: 'image' },
    { id: 'dall-e-3', image: true, kind: 'image' },
    { id: 'gpt-image-2.6-flare', image: true, kind: 'image' },
  ]
  const oaiVisible = vis.recommendedModelIds({ ...baseSettings, connections: [oaiConn] }, oaiConn, oaiModels)
  assert.ok(oaiVisible.includes('gpt-image-2.6-flare'))
  assert.ok(oaiVisible.includes('dall-e-3'))
})

test('Per-family comparison prevents cross-family false promotion on multi-family aggregators', () => {
  const newer = Array.from(vis.strictlyNewerGeneralModels(
    ['qwen3.8-flash', 'gemini-3.8-flash', 'gpt-4o', 'deepseek-v4-flash'],
    ['qwen3.8-flash', 'gemini-3.8-flash'],
    'language',
  ))
  assert.deepEqual(newer, [])
})
