const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('path')
const React = require('react')
const { loadTs } = require('./load-ts.cjs')

function loadDetail(mocks) {
  return loadTs('ProviderDetail.tsx', {
    './CustomRequestOptions': { default: () => null },
    ...mocks,
    react: { ...React, useRef: current => ({ current }), ...(mocks.react || {}) },
  }).default
}

function flatten(node) {
  if (node == null || typeof node === 'boolean') return []
  if (Array.isArray(node)) return node.flatMap(flatten)
  if (!React.isValidElement(node)) return [node]
  const type = node.type
  if (typeof type === 'function') return [node, ...flatten(type(node.props))]
  return [node, ...flatten(node.props?.children)]
}

function textOf(node) {
  return flatten(node).filter(item => typeof item === 'string' || typeof item === 'number').join('')
}

const ui = {
  Btn: ({ children, ...props }) => React.createElement('button', props, children),
  StatusDot: ({ label }) => React.createElement('span', { 'data-status': true }, label),
  Icon: { Back: () => null, External: () => null },
  Row: ({ label, children }) => React.createElement('div', null, label, children),
}

const settings = {
  version: 1, saved: false, connections: [],
  analysis: null, vision: null, cover: null,
  transcription: { provider: 'whisper_local', model: 'base' },
  cover_enabled: false, allow_send_frame: true, analysis_mode: 'auto', allow_visual_screening: true,
  chunk_size: 5000, min_score_threshold: .7, max_clips_per_collection: 5,
}

const i18n = { t: (key, values) => (values && values.offer ? `${key}:${values.offer}` : key) }
const Catalog = loadTs('ProviderCatalog.tsx', {
  '../../i18n': i18n,
  '../../ui': ui,
}).default

test('catalog renders recommended / popular / local and keeps more collapsed', () => {
  const opened = []
  const tree = Catalog({
    settings, query: '', filter: 'all', moreOpen: false, selectedId: null, asrReady: { whisper: true },
    onQuery: () => {}, onFilter: () => {}, onToggleMore: () => {}, onOpen: id => opened.push(id),
  })
  const nodes = flatten(tree)
  const groups = nodes.filter(node => node.props && node.props['data-provider-group']).map(node => node.props['data-provider-group'])
  assert.deepEqual(groups, ['recommended', 'popular', 'local', 'more'])
  const cards = nodes.filter(node => node.props && node.props['data-provider-id'])
  const recommended = nodes.find(node => node.props && node.props['data-provider-group'] === 'recommended')
  const recommendedIds = flatten(recommended).filter(node => node.props && node.props['data-provider-id']).map(node => node.props['data-provider-id'])
  assert.deepEqual(recommendedIds, ['deepseek', 'dashscope', 'apimart'])
  assert.ok(cards.some(node => node.props['data-provider-id'] === 'api88'))
  assert.ok(cards.some(node => node.props['data-provider-id'] === 'deepseek'))
  assert.ok(cards.some(node => node.props['data-provider-id'] === 'whisper'))
  assert.equal(cards.some(node => node.props['data-provider-id'] === 'openrouter'), false)
  const moreBtn = nodes.find(node => node.props && node.props.className === 'ac-provider-more')
  assert.ok(moreBtn)
  assert.equal(moreBtn.props['aria-expanded'], false)
  assert.match(textOf(moreBtn), /settings\.providers\.group\.more|更多服务商/)

  const whisper = cards.find(node => node.props['data-provider-id'] === 'whisper')
  assert.match(textOf(whisper), /settings\.providers\.available/)
  const deepseek = cards.find(node => node.props['data-provider-id'] === 'deepseek')
  assert.match(textOf(deepseek), /settings\.providers\.configure/)
  const api88 = cards.find(node => node.props['data-provider-id'] === 'api88')
  assert.match(textOf(api88), /settings\.providers\.configure/)
  deepseek.props.onClick()
  assert.deepEqual(opened, ['deepseek'])
  const gemini = cards.find(node => node.props['data-provider-id'] === 'gemini')
  const openai = cards.find(node => node.props['data-provider-id'] === 'openai')
  const seed = cards.find(node => node.props['data-provider-id'] === 'seed')
  // Keep catalog cards concise and uniform: quality tiers & caveats live on ProviderDetail, not on grid cards.
  for (const card of [deepseek, gemini, openai, seed]) {
    assert.equal(flatten(card).some(node => node.props && node.props['data-success-tier']), false)
    assert.equal(flatten(card).some(node => node.props && node.props['data-latency-tier']), false)
    assert.equal(flatten(card).some(node => node.props && node.props['data-caveat-key']), false)
  }
  assert.equal(recommendedIds.includes('gemini'), false)
  assert.equal(recommendedIds.includes('openai'), false)
})

test('provider detail still displays quality tiers and caveats for deepseek, gemini, and openai', () => {
  const Detail = loadDetail({
    '../../i18n': i18n, '../../ui': ui,
    '../../utils/externalLinks': { openExternalLink: () => {} },
    '../../components/SpeechRecognitionConfig': { default: () => null },
    './ProviderFields': { default: () => null },
    './ModelPicker': { default: () => null },
    './EndpointProviderSetup': { default: () => null },
    './SenseVoiceConfig': { default: () => null },
    './TrialRunPanel': { default: () => null },
    './SubscriptionProviderDetail': { default: () => null },
  })
  const presets = loadTs('providerPresets.ts')
  const store = {
    settings,
    lists: {},
    busy: {},
    listErrors: {},
    update: () => {},
    editConnection: () => {},
    ensureCatalogProvider: () => 'c1',
  }
  const dsTree = Detail({ preset: presets.getProvider('deepseek'), m: store, onBack: () => {} })
  assert.ok(flatten(dsTree).some(node => node.props && node.props['data-success-tier'] === 'high'))
  assert.ok(flatten(dsTree).some(node => node.props && node.props['data-latency-tier'] === 'under_5m'))

  const geminiTree = Detail({ preset: presets.getProvider('gemini'), m: store, onBack: () => {} })
  assert.ok(flatten(geminiTree).some(node => node.props && node.props['data-caveat-key'] === 'settings.providers.caveat.gemini_free_rpm'))

  const openaiTree = Detail({ preset: presets.getProvider('openai'), m: store, onBack: () => {} })
  assert.ok(flatten(openaiTree).some(node => node.props && node.props['data-caveat-key'] === 'settings.providers.caveat.openai_network'))
})

test('custom gateways are editable without a repair warning', () => {
  const tree = Catalog({
    settings: {
      ...settings,
      connections: [{
        id: 'gw', name: 'Home gateway', provider: 'compatible',
        base_url: 'https://gw.home.example/v1', api_key: '', image_api: 'auto', image_base_url: '',
      }],
    },
    query: '', filter: 'all', moreOpen: false, selectedId: null,
    onQuery: () => {}, onFilter: () => {}, onToggleMore: () => {}, onOpen: () => {},
  })
  const nodes = flatten(tree)
  assert.ok(nodes.some(node => node.props && node.props['data-provider-group'] === 'custom'))
  const card = nodes.find(node => node.props && node.props['data-provider-id'] === 'custom:gw')
  assert.ok(card)
  assert.match(textOf(card), /编辑/)
})

test('whisper is not marked available until the local model is ready', () => {
  const tree = Catalog({
    settings, query: '', filter: 'all', moreOpen: false, selectedId: null,
    onQuery: () => {}, onFilter: () => {}, onToggleMore: () => {}, onOpen: () => {},
  })
  const whisper = flatten(tree).find(node => node.props && node.props['data-provider-id'] === 'whisper')
  assert.match(textOf(whisper), /settings\.providers\.configure/)
})

test('catalog distinguishes configured credentials from verified connections', () => {
  for (const validation_status of [undefined, 'unchecked', 'failed', 'ok']) {
    const tree = Catalog({
      settings: {
        ...settings,
        connections: [{ id: 'ds', name: 'DeepSeek', provider: 'deepseek', base_url: '', has_key: true, validation_status, image_api: 'auto', image_base_url: '' }],
      },
      query: '', filter: 'all', moreOpen: false,
      onQuery: () => {}, onFilter: () => {}, onToggleMore: () => {}, onOpen: () => {},
    })
    const card = flatten(tree).find(node => node.props?.['data-provider-id'] === 'deepseek')
    assert.equal(card.props.className.includes('is-connected'), validation_status === 'ok')
    assert.match(textOf(card), validation_status === 'ok' ? /settings\.providers\.connected/ : /已配置/)
    assert.equal(flatten(card).some(node => node.props?.['data-status']), validation_status === 'ok')
  }
})

test('catalog shows both ready local ASR engines while cloud transcription is selected', () => {
  const tree = Catalog({
    settings: { ...settings, transcription: { provider: 'cloud', model: 'test-asr', connection_id: 'asr' } },
    query: '', filter: 'asr', moreOpen: false, asrReady: { whisper: true, sensevoice: true },
    onQuery: () => {}, onFilter: () => {}, onToggleMore: () => {}, onOpen: () => {},
  })
  for (const id of ['whisper', 'sensevoice']) {
    const card = flatten(tree).find(node => node.props?.['data-provider-id'] === id)
    assert.match(textOf(card), /settings\.providers\.available/)
    assert.ok(card.props.className.includes('is-connected'))
  }
})

test('detail only shows a successful status for verified connections or ready local ASR', () => {
  const Detail = loadDetail({
    '../../i18n': i18n, '../../ui': ui,
    '../../utils/externalLinks': { openExternalLink: () => {} },
    '../../components/SpeechRecognitionConfig': { default: () => null },
    './ProviderFields': { default: () => null },
    './ModelPicker': { default: () => null },
    './EndpointProviderSetup': { default: () => null },
    './SenseVoiceConfig': { default: () => null },
    './TrialRunPanel': { default: () => null },
  })
  const view = loadTs('providerCatalogView.ts', { '../../i18n': i18n })
  for (const id of ['deepseek', 'ollama']) {
    for (const validation_status of ['unchecked', 'failed', 'ok']) {
      const tree = Detail({
        preset: view.catalogPreset(id),
        m: {
          settings: { ...settings, connections: [{ ...view.catalogDraftConnection(view.catalogPreset(id)), has_key: true, validation_status }] },
          lists: {}, busy: {}, listErrors: {}, lastTrialByConnection: {}, keyHints: {},
        },
        onBack: () => {},
      })
      const statuses = flatten(tree).filter(node => node.props?.['data-status'])
      assert.equal(statuses.length, validation_status === 'ok' ? 1 : 0)
      assert.match(textOf(tree), validation_status === 'ok' ? /settings\.providers\.connected|settings\.providers\.available/ : /已配置/)
    }
  }
  for (const id of ['whisper', 'sensevoice']) {
    const tree = Detail({
      preset: view.catalogPreset(id), m: { settings, lists: {}, busy: {}, listErrors: {}, lastTrialByConnection: {} },
      asrReady: { [id]: true }, onBack: () => {},
    })
    assert.match(textOf(tree), /settings\.providers\.available/)
  }
})

test('search and capability filter show unconnected more-group providers', () => {
  const tree = Catalog({
    settings, query: 'OpenRouter', filter: 'all', moreOpen: false, selectedId: null,
    onQuery: () => {}, onFilter: () => {}, onToggleMore: () => {}, onOpen: () => {},
  })
  const cards = flatten(tree).filter(node => node.props && node.props['data-provider-id'])
  assert.equal(cards.length, 1)
  assert.equal(cards[0].props['data-provider-id'], 'openrouter')
  assert.match(textOf(cards[0]), /settings\.providers\.configure/)
})

test('detail shows a configure form for an unconnected preset without writing a connection', () => {
  const Detail = loadDetail({
    '../../i18n': i18n,
    '../../ui': ui,
    '../../utils/externalLinks': { openExternalLink: () => {} },
    '../../components/SpeechRecognitionConfig': { default: () => null },
    './ProviderFields': {
      default: ({ connection, onEdit }) => React.createElement('div', {
        'data-fields': connection?.provider || '',
        onClick: () => onEdit({ api_key: 'sk-test' }),
      }),
    },
    './ModelPicker': { default: () => null },
    './EndpointProviderSetup': { default: () => null },
    './SenseVoiceConfig': { default: () => null },
    './TrialRunPanel': { default: () => null },
  })
  const ensured = []
  const tree = Detail({
    preset: {
      id: 'siliconflow',
      display_name: '硅基流动',
      ui_name: '',
      short_name: '硅基流动',
      group: 'popular',
      protocol: 'openai-completions',
      base_url: 'https://api.siliconflow.cn/v1',
      capabilities: ['language', 'asr', 'image'],
      docs_url: 'https://cloud.siliconflow.cn/account/ak',
      hint: '硅基流动。国内直连，OpenAI 兼容。',
      auth: 'api_key',
    },
    m: {
      settings,
      lists: {},
      busy: {},
      listErrors: {},
      ensureCatalogProvider: (id, patch, assign) => { ensured.push({ id, patch, assign }) },
      assignAnalysisConnection: () => {},
      editConnection: () => {},
    },
    onBack: () => {},
  })
  const nodes = flatten(tree)
  assert.equal(nodes.find(node => node.props && node.props['data-provider-id'])?.props['data-connect-kind'], 'compatible')
  assert.match(textOf(tree), /测试连接|可用模型/)
  const fields = nodes.find(node => node.props && node.props['data-fields'] === 'compatible')
  assert.ok(fields)
  fields.props.onClick()
  assert.equal(ensured.length, 1)
  assert.equal(ensured[0].id, 'siliconflow')
  assert.equal(ensured[0].patch.api_key, 'sk-test')
  assert.equal(settings.connections.length, 0)
})

test('catalog source does not send search text, keys, or full URLs to telemetry', () => {
  const files = [
    'providerCatalogView.ts', 'ProviderCatalog.tsx', 'ProviderDetail.tsx',
  ].map(name => fs.readFileSync(path.join(__dirname, '../src/features/settings', name), 'utf8'))
  for (const source of files) {
    assert.equal(/track(Experience|Event|Sponsor|ApiKey)\([^)]*query/.test(source), false)
    assert.equal(/track(Experience|Event|Sponsor|ApiKey)\([^)]*api_key/.test(source), false)
    assert.equal(/track(Experience|Event|Sponsor|ApiKey)\([^)]*base_url/.test(source), false)
    assert.equal(source.includes('https://') && /track[A-Z]\w+\([^;]*https:\/\//.test(source), false)
  }
})

test('overview uses DefaultModels and drops legacy CurrentAnalysis / transcription / cover blocks', () => {
  const value = {
    ...settings,
    saved: true,
    connections: [{ id: 'ds', name: 'DeepSeek', provider: 'deepseek', base_url: '', has_key: true, validation_status: 'ok' }],
    analysis: { connection_id: 'ds', model: 'deepseek-chat', capability: 'auto', model_source: 'user' },
  }
  const m = { settings: value, lists: {}, busy: {}, listErrors: {}, lastTrialByConnection: {}, keyHints: {}, update: () => {}, save: async () => ({}), load: async () => {} }
  const Page = loadTs('AIModelSettings.tsx', {
    './ModelSettingsLeaveGuard': { default: () => null },
    './CustomRequestOptions': { default: props => React.createElement('request-options', props) },
    './AddCustomProviderDialog': { default: () => null },
    react: { ...React, useState: initial => [typeof initial === 'function' ? initial() : initial, () => {}], useEffect: () => {}, useRef: initial => ({ current: initial }) },
    'react-i18next': { useTranslation: () => {} },
    antd: { Select: () => null, Switch: () => null },
    '../../i18n': i18n,
    '../../analytics/flags': { useFlag: () => true },
    '../../ui': { ...ui, Section: () => null, Segmented: () => null },
    '../../utils/externalLinks': { openExternalLink: () => {} },
    '../../components/SpeechRecognitionConfig': { default: () => null },
    '../../services/api': { speechApi: { getRuntimeStatus: async () => ({}), getModels: async () => ([]) }, default: { get: async () => ({}) } },
    './useModelSettings': { useModelSettings: () => m },
    './ProviderFields': { default: () => null },
    './ModelPicker': { default: () => null },
    './EndpointProviderSetup': { default: () => null },
    './SenseVoiceConfig': { default: () => null },
    './TrialRunPanel': { default: () => null },
    './ProviderCatalog': { default: props => React.createElement('div', { 'data-catalog': true, 'data-has-add': !!props.onAdd }) },
    './DefaultModels': { default: () => React.createElement('div', { 'data-default-models': true }) },
  }).default
  const nodes = flatten(Page({ requestedSection: 'model', requestedProvider: '' }))
  assert.ok(nodes.some(node => String(node.props?.['data-layout'] || '').startsWith('v6')))
  assert.ok(nodes.some(node => node.props?.['data-default-models']))
  assert.ok(nodes.some(node => node.props?.['data-catalog'] && node.props?.['data-has-add']))
  assert.equal(nodes.some(node => node.props?.role === 'analysis'), false)
})

test('manual model choice via DefaultModels slots stays user-owned', () => {
  const slots = loadTs('defaultModelSlots.ts', {
    '../../i18n': i18n,
    './modelSettingsLogic': loadTs('modelSettingsLogic.ts', { '../../i18n': i18n }),
    './providerCatalogView': loadTs('providerCatalogView.ts', { '../../i18n': i18n }),
    './modelDefaults': loadTs('modelDefaults.ts', { '../../i18n': i18n }),
    './providerPresets': loadTs('providerPresets.ts', { '../../i18n': i18n }),
  })
  const value = {
    ...settings,
    saved: true,
    connections: [{ id: 'ds', name: 'DeepSeek', provider: 'deepseek', base_url: '', has_key: true, validation_status: 'ok', api_key: '', image_api: 'auto', image_base_url: '' }],
    analysis: { connection_id: 'ds', model: 'deepseek-flash', capability: 'auto', model_source: 'preset' },
  }
  const next = slots.applyFixedSelection(value, 'analysis', 'manually-selected-model', 'ds')
  const { forSave } = loadTs('modelSettingsLogic.ts', { '../../i18n': i18n })
  const saved = forSave(next)
  assert.equal(saved.analysis.model, 'manually-selected-model')
  assert.equal(saved.analysis.model_source, 'user', 'manual models must never opt into preset fallback')
})

for (const requestedProvider of ['deepseek', 'custom:ds']) {
  test(`provider detail opens for ${requestedProvider}`, () => {
    const value = {
      ...settings,
      saved: true,
      connections: [{
        id: 'ds', name: 'Gateway',
        provider: requestedProvider.startsWith('custom:') ? 'compatible' : 'deepseek',
        base_url: 'https://gateway.example/v1', has_key: true,
      }],
      analysis: { connection_id: 'ds', model: 'deepseek-flash', capability: 'auto', model_source: 'preset' },
    }
    const m = {
      settings: value, lists: {}, busy: {}, listErrors: {}, lastTrialByConnection: {}, keyHints: {},
      update: () => {}, save: async () => ({}),
    }
    const Page = loadTs('AIModelSettings.tsx', {
    './ModelSettingsLeaveGuard': { default: () => null },
    './CustomRequestOptions': { default: props => React.createElement('request-options', props) },
      './AddCustomProviderDialog': { default: () => null },
      react: {
        ...React,
        useState: initial => [typeof initial === 'function'
          ? (requestedProvider.startsWith('custom:') ? requestedProvider : (catalogId => catalogId)(requestedProvider === 'deepseek' ? 'deepseek' : initial()))
          : (requestedProvider === 'deepseek' ? 'deepseek' : initial), () => {}],
        useEffect: () => {},
        useRef: initial => ({ current: initial }),
      },
      'react-i18next': { useTranslation: () => {} },
      antd: { Select: () => null, Switch: () => null },
      '../../i18n': i18n,
      '../../analytics/flags': { useFlag: () => true },
      '../../ui': { ...ui, Section: () => null, Segmented: () => null },
      '../../utils/externalLinks': { openExternalLink: () => {} },
      '../../components/SpeechRecognitionConfig': { default: () => null },
      '../../services/api': { speechApi: { getRuntimeStatus: async () => ({}), getModels: async () => ([]) }, default: { get: async () => ({}) } },
      './useModelSettings': { useModelSettings: () => m },
      './ProviderFields': { default: () => null },
      './ModelPicker': { default: () => null },
      './EndpointProviderSetup': { default: () => null },
      './SenseVoiceConfig': { default: () => null },
    './TrialRunPanel': { default: () => null },
      './ProviderCatalog': { default: () => null },
      './DefaultModels': { default: () => React.createElement('div', { 'data-default-models': true }) },
      './ProviderDetail': { default: ({ preset }) => React.createElement('div', { 'data-detail': preset?.id, 'data-layout': 'v6' }) },
    }).default
    // Force selectedId via requestedProvider prop effect is mocked; seed useState with provider id.
    const nodes = flatten(Page({ requestedSection: 'model', requestedProvider }))
    if (requestedProvider.startsWith('custom:')) {
      assert.ok(nodes.some(node => node.props?.['data-connect-kind'] === 'compatible'))
      assert.equal(nodes.filter(node => node.type === 'request-options').length, 1)
      assert.equal(nodes.find(node => node.type === 'request-options').props.value.id, 'ds')
    } else {
      assert.ok(nodes.some(node => node.props?.['data-detail'] === 'deepseek' || node.props?.['data-provider-id'] === 'deepseek'))
    }
  })
}

test('provider detail uses two-column connect/models layout without analysis ModelPicker', () => {
  const Detail = loadDetail({
    react: { useState: initial => [initial, () => {}] },
    '../../i18n': i18n, '../../ui': ui,
    '../../utils/externalLinks': { openExternalLink: () => {} },
    '../../components/SpeechRecognitionConfig': { default: () => null },
    './ProviderFields': { default: () => React.createElement('div', { 'data-fields': true }) },
    './EndpointProviderSetup': { default: () => null },
    './SenseVoiceConfig': { default: () => null },
    './TrialRunPanel': { default: () => null },
  })
  const view = loadTs('providerCatalogView.ts', { '../../i18n': i18n })
  const tree = Detail({
    preset: view.catalogPreset('deepseek'),
    m: {
      settings: {
        ...settings,
        connections: [{ id: 'ds', name: 'DeepSeek', provider: 'deepseek', has_key: true, validation_status: 'ok', base_url: '', image_api: 'auto', image_base_url: '' }],
        analysis: { connection_id: 'ds', model: 'deepseek-chat', model_source: 'user' },
      },
      lists: {
        ds: {
          source: 'live', preview: false,
          models: [
            { id: 'deepseek-chat', analysis: true, capability: 'text' },
            { id: 'deepseek-vl', analysis: true, capability: 'multimodal' },
          ],
        },
      },
      busy: {}, listErrors: {}, lastTrialByConnection: {}, keyHints: {},
      ensureCatalogProvider: () => {}, editConnection: () => {},
    },
    onBack: () => {},
  })
  const root = flatten(tree).find(node => String(node.props?.['data-layout'] || '').startsWith('v6'))
  assert.ok(root)
  assert.ok(flatten(tree).some(node => node.props?.['data-panel'] === 'connect'))
  assert.ok(flatten(tree).some(node => node.props?.['data-panel'] === 'models'))
  assert.equal(flatten(tree).some(node => node.props?.role === 'analysis'), false)
  assert.match(textOf(tree), /可用模型|测通后/)
})

test('locked catalog detail shows editable 接口地址 and 测试连接', () => {
  const view = loadTs('providerCatalogView.ts', { '../../i18n': i18n })
  const openai = view.catalogProviders().find(row => row.id === 'openai')
  assert.ok(openai && openai.locked && openai.base_url)
  const edits = []
  const tests = []
  const Detail = loadDetail({
    '../../i18n': i18n, '../../ui': ui,
    '../../utils/externalLinks': { openExternalLink: () => {} },
    '../../components/SpeechRecognitionConfig': { default: () => null },
    './ProviderFields': { default: ({ connection, onEdit }) => React.createElement('div', { 'data-fields': true },
      React.createElement('input', { 'aria-label': '接口地址', value: connection.base_url, onChange: e => onEdit({ base_url: e.target.value }) }),
      React.createElement('input', { 'aria-label': 'API Key', value: connection.api_key || '', onChange: e => onEdit({ api_key: e.target.value }) }),
    ) },
    './ModelPicker': { default: () => null },
    './SenseVoiceConfig': { default: () => null },
    './TrialRunPanel': { default: () => null },
  })
  const detail = Detail({
    preset: openai,
    m: {
      settings, lists: {}, busy: {}, listErrors: {}, lastTrialByConnection: {}, testing: false, keyHints: {},
      ensureCatalogProvider: (id, patch) => edits.push({ id, patch }),
      editConnection: (c, patch) => edits.push({ id: c.id, patch }),
      testCatalogProvider: (id, draft) => tests.push({ id, draft }),
    },
    onBack: () => {},
  })
  const nodes = flatten(detail)
  const address = nodes.find(node => node.props?.['aria-label'] === '接口地址')
  assert.ok(address)
  assert.equal(address.props.value, openai.base_url)
  const testBtn = nodes.find(node => node.type === 'button' && textOf(node).includes('快速测试'))
  assert.ok(testBtn)
  testBtn.props.onClick()
  assert.equal(tests.length, 1)
  assert.equal(tests[0].id, 'openai')
  assert.equal(tests[0].draft.base_url, openai.base_url)
})

for (const [presetId, address, legacy] of [
  ['openai', 'https://api.openai.com/v', false],
  ['openai', 'https://api.openai.com/proxy/v1', true],
  ['openrouter', 'https://my-gateway.example/v1', false],
]) {
  test(`editing ${legacy ? 'a legacy' : 'a new'} ${presetId} connection retains its address across renders (#636)`, () => {
    const view = loadTs('providerCatalogView.ts', { '../../i18n': i18n })
    const logic = loadTs('modelSettingsLogic.ts', { '../../i18n': i18n })
    const preset = view.catalogPreset(presetId)
    const tracked = { current: undefined }
    const probes = []
    const configured = []
    const m = {
      settings: { ...settings, connections: legacy ? [{ ...logic.newConnection(presetId, 'legacy'), base_url: '', has_key: true }] : [] },
      lists: {}, busy: {}, listErrors: {}, lastTrialByConnection: {}, keyHints: {}, saving: false, testing: false,
      ensureCatalogProvider(id, patch) {
        const result = view.ensureCatalogConnection(this.settings, preset)
        this.settings = logic.editConnection(result.settings, result.connection.id, patch)
        return result.connection.id
      },
      editConnection(connection, patch) {
        this.settings = logic.editConnection(this.settings, connection.id, patch)
      },
      configureProvider(connection) { configured.push([connection.id, connection.base_url]) },
      testCatalogProvider(id, connection, kind) { probes.push([connection.id, connection.base_url, kind]) },
    }
    const Detail = loadTs('ProviderDetail.tsx', {
      './CustomRequestOptions': { default: () => null },
      react: { ...React, useRef: () => tracked },
      '../../i18n': i18n, '../../ui': ui,
      '../../utils/externalLinks': { openExternalLink: () => {} },
      '../../components/SpeechRecognitionConfig': { default: () => null },
      './ProviderFields': { default: ({ connection, onEdit }) => React.createElement('input', {
        value: connection.base_url, onChange: value => onEdit({ base_url: value }),
      }) },
      './SenseVoiceConfig': { default: () => null },
      './TrialRunPanel': { default: () => null },
    }).default
    const render = () => flatten(Detail({ preset, m, onBack: () => {} }))
    const field = () => render().find(node => node.type === 'input')
    assert.equal(field().props.value, preset.base_url)
    assert.equal(m.settings.connections.length, legacy ? 1 : 0)
    if (legacy) assert.equal(render().find(node => node.type === 'button' && textOf(node) === '快速测试').props.disabled, false)
    field().props.onChange(address)
    assert.equal(field().props.value, address)
    const connectionId = m.settings.connections[0].id
    field().props.onChange('')
    assert.equal(field().props.value, '')
    assert.equal(render().find(node => node.type === 'button' && textOf(node) === '快速测试').props.disabled, true)
    field().props.onChange('https://gateway.example/first/v1')
    field().props.onChange(address)
    m.editConnection(m.settings.connections[0], { api_key: 'test-only' })
    const enableBtn = render().find(node => node.type === 'button' && textOf(node) === '测试并启用')
    assert.equal(enableBtn.props.disabled, false)
    enableBtn.props.onClick()
    for (const label of ['快速测试', '试跑一段']) {
      const button = render().find(node => node.type === 'button' && textOf(node) === label)
      assert.equal(button.props.disabled, false)
      button.props.onClick()
    }
    assert.deepEqual(configured, [[connectionId, address]])
    assert.deepEqual(probes, [[connectionId, address, 'quick'], [connectionId, address, 'trial']])
    const saved = logic.forSave(m.settings)
    assert.equal(saved.connections.length, 1)
    assert.equal(saved.connections[0].id, connectionId)
    assert.equal(saved.connections[0].base_url, address)
    const custom = view.unmatchedCompatibleConnections(logic.prepareLoaded(saved))
    assert.equal(custom.length, 1)
    assert.equal(custom[0].id, connectionId)
  })
}


test('all endpoint-only catalog cards open an address entry flow without binding a default', () => {
  const view = loadTs('providerCatalogView.ts', { '../../i18n': i18n })
  const Detail = loadDetail({
    '../../i18n': i18n, '../../ui': ui,
    '../../utils/externalLinks': { openExternalLink: () => {} },
    '../../components/SpeechRecognitionConfig': { default: () => null },
    './ProviderFields': { default: ({ connection, onEdit }) => React.createElement('input', {
      'data-endpoint-setup': connection.catalog_provider_id || connection.provider,
      'aria-label': '接口地址',
      value: connection.base_url,
      onChange: event => onEdit({ base_url: event.target.value }),
    }) },
    './ModelPicker': { default: () => null },
    './SenseVoiceConfig': { default: () => null },
    './TrialRunPanel': { default: () => null },
  })
  for (const preset of view.catalogProviders().filter(row => !row.base_url && row.protocol !== 'local')) {
    const opened = []
    const tree = Catalog({ settings, query: preset.id, filter: 'all', moreOpen: true,
      onQuery: () => {}, onFilter: () => {}, onToggleMore: () => {}, onOpen: id => opened.push(id) })
    flatten(tree).find(node => node.props?.['data-provider-id'] === preset.id).props.onClick()
    assert.deepEqual(opened, [preset.id])
    const edits = []
    const tests = []
    const detail = Detail({ preset, m: { settings, lists: {}, busy: {}, listErrors: {}, lastTrialByConnection: {}, testing: false,
      ensureCatalogProvider: (id, patch) => edits.push({ id, patch }),
      testCatalogProvider: (id, draft) => tests.push({ id, draft }),
      editConnection: () => {} }, onBack: () => {} })
    const nodes = flatten(detail)
    const input = nodes.find(node => node.props?.['data-endpoint-setup'] === preset.id)
    assert.ok(input, preset.id)
    assert.match(textOf(detail), /请先填写接口地址/)
    input.props.onChange({ target: { value: 'https://endpoint.example.test/v1' } })
    assert.deepEqual(edits, [{ id: preset.id, patch: { base_url: 'https://endpoint.example.test/v1' } }])
    const testBtn = nodes.find(node => node.type === 'button' && textOf(node).includes('快速测试'))
    assert.ok(testBtn, '快速测试 for ' + preset.id)
    assert.equal(settings.analysis, null)
  }
})

test('endpoint setup requires an address and model before sending validation', () => {
  const calls = []
  const Setup = loadTs('EndpointProviderSetup.tsx', {
    react: { ...React, useState: () => ['test-model', () => {}] },
    antd: { Input: props => React.createElement('input', props) },
    '../../i18n': i18n, '../../ui': ui,
    './ProviderFields': { default: () => null },
  }).default
  for (const base_url of ['', 'https://endpoint.example.test/v1']) {
    const connection = { id: 'endpoint', provider: 'compatible', base_url }
    const tree = Setup({ connection, onEdit: () => {}, m: { testing: false,
      validateCatalogConnection: (...args) => calls.push(args) } })
    const button = flatten(tree).find(node => node.type === 'button')
    assert.equal(button.props.disabled, !base_url)
    if (base_url) button.props.onClick()
  }
  assert.equal(calls.length, 1)
  assert.equal(calls[0][1], 'test-model')
})

test('R6 transient validation shows an existing hint without marking credentials invalid', () => {
  const access = loadTs('providerAccess.ts', { '../../i18n': i18n })
  const Fields = loadTs('ProviderFields.tsx', {
    react: { ...React, useState: () => [false, () => {}] },
    antd: { Input: Object.assign(() => null, { Password: 'password' }), Select: 'select' },
    '../../i18n': i18n, '../../ui': ui,
    '../../utils/externalLinks': { openExternalLink() {} },
    '../../analytics/events': { trackSponsorLinkOpened() {} },
    './providerAccess': access,
  }).default
  const endpoint = loadTs('endpointProvider.ts')
  for (const validation_status of ['transient', 'failed']) {
    const connection = { id:'endpoint', name:'Endpoint', provider:'compatible', catalog_provider_id:'azure-openai',
      base_url:'https://endpoint.example.test/v1', validation_status,
      validation_error_type: validation_status === 'transient' ? 'timeout' : 'invalid_key' }
    const tree = Fields({connection, placement:'settings_model', onChoose() {}, onEdit() {}})
    assert.ok(textOf(tree).includes(access.validationCopy(connection.validation_error_type)))
    const nodes = flatten(tree)
    assert.equal(nodes.some(node => node.props?.className?.includes('ac-note--error')), validation_status === 'failed')
    assert.equal(nodes.some(node => node.props?.status === 'error'), validation_status === 'failed')
    assert.equal(endpoint.endpointProviderReady(connection), validation_status === 'transient')
  }
})


test('sponsor detail keeps only essentials: key, address, one-click, test, models', () => {
  const view = loadTs('providerCatalogView.ts', { '../../i18n': i18n })
  const Detail = loadDetail({
    '../../i18n': i18n, '../../ui': ui,
    '../../utils/externalLinks': { openExternalLink: () => {} },
    '../../components/SpeechRecognitionConfig': { default: () => null },
    './ProviderFields': { default: ({ connection }) => React.createElement('div', { 'data-fields': true },
      React.createElement('button', { type: 'button' }, 'settings.providers.one_click'),
      React.createElement('input', { 'aria-label': 'API 密钥', value: connection.api_key || '' }),
      React.createElement('input', { 'aria-label': '接口地址', value: connection.base_url }),
    ) },
    './ModelPicker': { default: () => null },
    './SenseVoiceConfig': { default: () => null },
    './TrialRunPanel': { default: () => null },
  })
  assert.equal(view.catalogPreset('api88').sponsor, undefined)
  for (const id of ['apimart']) {
    const preset = view.catalogPreset(id)
    assert.ok(preset?.sponsor)
    const tree = Detail({
      preset,
      m: { settings, lists: {}, busy: {}, listErrors: {}, lastTrialByConnection: {}, testing: false, keyHints: {},
        ensureCatalogProvider: () => {}, editConnection: () => {}, testCatalogProvider: () => {} },
      onBack: () => {},
    })
    const text = textOf(tree)
    assert.equal(/推广分成|项目维护|领取条件|注册并领取|接入说明|仅保存在本机|unconnected_guide|one_click_hint/.test(text), false)
    assert.match(text, /快速测试/)
    assert.match(text, /可用模型/)
    assert.ok(flatten(tree).some(n => n.props?.['aria-label'] === '接口地址'))
    assert.ok(flatten(tree).some(n => n.props?.['aria-label'] === 'API 密钥'))
    assert.ok(flatten(tree).some(n => n.type === 'button' && /one_click|一键获取/.test(textOf(n))))
  }
})

test('leaving the key field to save does not invalidate the model list or repeat a key edit', () => {
  const Fields = loadTs('ProviderFields.tsx', {
    react: { ...React, useState: () => [false, () => {}] },
    antd: { Input: Object.assign(() => null, { Password: 'password' }), Select: 'select' },
    '../../i18n': i18n, '../../ui': ui, '../../utils/externalLinks': {}, '../../analytics/events': {},
  }).default
  const connection = { id: 'account', provider: 'dashscope', base_url: '', has_key: true }
  const edits = []
  const field = () => flatten(Fields({
    connection, hideProvider: true, placement: 'settings_model',
    onEdit: patch => { edits.push(patch.api_key); Object.assign(connection, patch) },
  })).find(node => node.type === 'password').props
  const event = value => ({ target: { value } })
  field().onBlur(event(''))
  field().onChange(event(' example-key '))
  field().onBlur(event('example-key'))
  field().onBlur(event('autofilled-key'))
  field().onChange(event(''))
  assert.deepEqual(edits, ['example-key', 'autofilled-key', undefined])
})

test('pasting an OpenRouter key into its compatible connection stays in the field (#621)', () => {
  const watch = loadTs('keyGuideWatch.ts', {
    '../../utils/desktopMode': {}, './keyGuideBus': { publishOffer() {} },
  })
  watch.setKeyGuideTargets([{ id: 'openrouter', hosts: ['openrouter.ai'] }])
  const Fields = loadTs('ProviderFields.tsx', {
    react: { ...React, useState: () => [false, () => {}] },
    antd: { Input: Object.assign(() => null, { Password: 'password' }), Select: 'select' },
    '../../i18n': i18n, '../../ui': ui, '../../utils/externalLinks': {}, '../../analytics/events': {},
    './keyGuideWatch': watch,
  }).default
  for (const [base_url, intercept] of [['https://openrouter.ai/api/v1', false], ['https://other.example/v1', true]]) {
    const connection = { id: 'gateway', name: 'Gateway', provider: 'compatible', base_url }
    const tree = Fields({ connection, hideProvider: true, placement: 'settings_model', onEdit() {} })
    const input = flatten(tree).find(node => node.type === 'password')
    let prevented = false
    input.props.onPaste({ clipboardData: { getData: () => 'sk-or-v1-fixture-only-abcdefghijklmnopqrstuvwxyz' }, preventDefault() { prevented = true } })
    assert.equal(prevented, intercept)
  }
})

test('custom gateway cards show an unsaved badge while pending save and clear it once saved', () => {
  const view = loadTs('providerCatalogView.ts', { '../../i18n': i18n })
  const saved = {
    ...settings,
    saved: true,
    connections: [{
      id: 'gw-saved', name: 'Saved Gateway', provider: 'compatible',
      base_url: 'https://saved.example/v1', api_key: '', has_key: true,
      image_api: 'auto', image_base_url: '', base_url_source: 'user',
    }],
  }
  const current = {
    ...saved,
    connections: [
      saved.connections[0],
      {
        id: 'gw-draft', name: 'Pending Gateway', provider: 'compatible',
        base_url: 'https://pending.example/v1', api_key: '', has_key: false,
        image_api: 'auto', image_base_url: '', base_url_source: 'user',
      },
    ],
  }

  const unsavedTree = Catalog({
    settings: current, query: '', filter: 'all', moreOpen: false, selectedId: null,
    unsavedConnectionIds: view.unsavedConnectionIds(current, saved),
    onQuery: () => {}, onFilter: () => {}, onToggleMore: () => {}, onOpen: () => {},
  })
  const unsavedNodes = flatten(unsavedTree)
  const savedCard = unsavedNodes.find(node => node.props?.['data-provider-id'] === 'custom:gw-saved')
  const draftCard = unsavedNodes.find(node => node.props?.['data-provider-id'] === 'custom:gw-draft')
  assert.equal(savedCard.props['data-unsaved'], undefined)
  assert.doesNotMatch(textOf(savedCard), /有未保存的更改/)
  assert.equal(draftCard.props['data-unsaved'], '1')
  assert.match(textOf(draftCard), /有未保存的更改/)

  const afterSaveTree = Catalog({
    settings: current, query: '', filter: 'all', moreOpen: false, selectedId: null,
    unsavedConnectionIds: view.unsavedConnectionIds(current, current),
    onQuery: () => {}, onFilter: () => {}, onToggleMore: () => {}, onOpen: () => {},
  })
  const afterSaveCard = flatten(afterSaveTree).find(node => node.props?.['data-provider-id'] === 'custom:gw-draft')
  assert.equal(afterSaveCard.props['data-unsaved'], undefined)
  assert.doesNotMatch(textOf(afterSaveCard), /有未保存的更改/)
})

test('dynamic providers omit the generic sponsor badge and show only clean offer copy when provided', () => {
  const promoState = loadTs('sponsorPromoState.ts')
  const presetsMod = loadTs('providerPresets.ts', { './sponsorPromoState': promoState })
  const scopedView = loadTs('providerCatalogView.ts', {
    '../../i18n': i18n,
    './providerPresets': presetsMod,
    './sponsorPromoState': promoState,
  })
  const Catalog = loadTs('ProviderCatalog.tsx', {
    '../../i18n': i18n,
    '../../ui': ui,
    './sponsorPromoState': promoState,
    './providerCatalogView': scopedView,
  }).default
  const Detail = loadDetail({
    '../../i18n': i18n,
    '../../ui': ui,
    '../../utils/externalLinks': { openExternalLink: () => {} },
    '../../components/SpeechRecognitionConfig': { default: () => null },
    './ProviderFields': { default: () => React.createElement('div', { 'data-fields': true }) },
    './ModelPicker': { default: () => null },
    './SenseVoiceConfig': { default: () => null },
    './TrialRunPanel': { default: () => null },
    './sponsorPromoState': promoState,
    './providerPresets': presetsMod,
    './providerCatalogView': scopedView,
  })
  promoState.setPromoLocale('en')
  promoState.writePromoSnapshot({
    source: 'cache',
    choices: ['apimart', 'shengsuanyun', 'aimlapi', 'other'],
    defaultChoice: 'apimart',
    statuses: { apimart: 'healthy', shengsuanyun: 'healthy', aimlapi: 'healthy' },
    notices: {},
    registerUrls: {
      apimart: 'https://go.apimart.ai/tw-autoclip',
      shengsuanyun: 'https://www.shengsuanyun.com/?from=AutoClip',
      aimlapi: 'https://aimlapi.com/?ref=kris',
    },
    providers: [
      {
        id: 'shengsuanyun',
        name: { en: 'SSY Cloud', zh: '胜算云' },
        baseUrl: 'https://router.shengsuanyun.com/api/v1',
        registerUrl: 'https://www.shengsuanyun.com/?from=AutoClip',
        docsUrl: 'https://console.shengsuanyun.com/user/overview',
        placeholder: 'sk-…',
        capabilities: ['language', 'image'],
        group: 'recommended',
        offer: { en: '¥5 free credit', zh: '注册送 5 元额度' },
        hint: { en: 'Sign up via AutoClip link for ¥5 free credit.', zh: '通过 AutoClip 链接注册送 5 元额度。' },
      },
      {
        id: 'aimlapi',
        name: { en: 'AI/ML API', zh: 'AI/ML API' },
        baseUrl: 'https://api.aimlapi.com/v1',
        registerUrl: 'https://aimlapi.com/?ref=kris',
        docsUrl: 'https://docs.aimlapi.com/',
        placeholder: 'API key',
        capabilities: ['language', 'image'],
        group: 'recommended',
        hint: { en: '300+ models with one key.', zh: '聚合 300+ 模型。' },
      },
    ],
  })
  try {
    const tree = Catalog({
      settings, query: '', filter: 'all', moreOpen: false, selectedId: null,
      onQuery: () => {}, onFilter: () => {}, onToggleMore: () => {}, onOpen: () => {},
    })
    const nodes = flatten(tree)
    const ssyCard = nodes.find(node => node.props?.['data-provider-id'] === 'shengsuanyun')
    const aimlCard = nodes.find(node => node.props?.['data-provider-id'] === 'aimlapi')
    assert.ok(ssyCard && aimlCard)
    assert.match(textOf(ssyCard), /¥5 free credit/)
    assert.doesNotMatch(textOf(ssyCard), /settings\.providers\.badge\.sponsor/)
    assert.doesNotMatch(textOf(aimlCard), /settings\.providers\.badge\.sponsor/)

    const ssyDetail = Detail({
      preset: presetsMod.getProvider('shengsuanyun', 'en'),
      m: { settings, lists: {}, busy: {}, listErrors: {}, lastTrialByConnection: {}, keyHints: {}, ensureCatalogProvider: () => {}, editConnection: () => {} },
      onBack: () => {},
    })
    assert.match(textOf(ssyDetail), /¥5 free credit/)
    assert.match(textOf(ssyDetail), /Sign up via AutoClip link for ¥5 free credit/)
    assert.doesNotMatch(textOf(ssyDetail), /settings\.providers\.badge\.sponsor/)

    const aimlDetail = Detail({
      preset: presetsMod.getProvider('aimlapi', 'en'),
      m: { settings, lists: {}, busy: {}, listErrors: {}, lastTrialByConnection: {}, keyHints: {}, ensureCatalogProvider: () => {}, editConnection: () => {} },
      onBack: () => {},
    })
    assert.doesNotMatch(textOf(aimlDetail), /settings\.providers\.badge\.sponsor/)
    assert.match(textOf(aimlDetail), /300\+ models with one key/)

    // Cloud-configurable badges override default badges on both built-in and dynamic providers
    promoState.writePromoSnapshot({
      source: 'cache',
      choices: ['apimart', 'cometapi', 'shengsuanyun', 'aimlapi', 'other'],
      defaultChoice: 'apimart',
      statuses: { apimart: 'healthy', cometapi: 'healthy', shengsuanyun: 'healthy', aimlapi: 'healthy' },
      notices: {},
      badges: {
        apimart: '',
        cometapi: { en: 'Sponsor', zh: '赞助' },
        shengsuanyun: { en: 'Free ¥5 credit', zh: '注册送 5 元额度' },
        aimlapi: { en: 'Partner', zh: '合作通道' },
      },
      registerUrls: {
        apimart: 'https://go.apimart.ai/tw-autoclip',
        cometapi: 'https://www.cometapi.com/?ref=kris',
        shengsuanyun: 'https://www.shengsuanyun.com/?from=AutoClip',
        aimlapi: 'https://aimlapi.com/?ref=kris',
      },
      providers: [
        {
          id: 'shengsuanyun',
          name: { en: 'SSY Cloud', zh: '胜算云' },
          baseUrl: 'https://router.shengsuanyun.com/api/v1',
          registerUrl: 'https://www.shengsuanyun.com/?from=AutoClip',
          docsUrl: 'https://console.shengsuanyun.com/user/overview',
          placeholder: 'sk-…',
          capabilities: ['language', 'image'],
          group: 'recommended',
        },
        {
          id: 'aimlapi',
          name: { en: 'AI/ML API', zh: 'AI/ML API' },
          baseUrl: 'https://api.aimlapi.com/v1',
          registerUrl: 'https://aimlapi.com/?ref=kris',
          docsUrl: 'https://docs.aimlapi.com/',
          placeholder: 'API key',
          capabilities: ['language', 'image'],
          group: 'recommended',
        },
      ],
    })
    const overrideNodes = flatten(Catalog({
      settings, query: '', filter: 'all', moreOpen: false, selectedId: null,
      onQuery: () => {}, onFilter: () => {}, onToggleMore: () => {}, onOpen: () => {},
    }))
    const apimartHidden = overrideNodes.find(node => node.props?.['data-provider-id'] === 'apimart')
    const cometSponsor = overrideNodes.find(node => node.props?.['data-provider-id'] === 'cometapi')
    const ssyCustom = overrideNodes.find(node => node.props?.['data-provider-id'] === 'shengsuanyun')
    const aimlCustom = overrideNodes.find(node => node.props?.['data-provider-id'] === 'aimlapi')
    assert.doesNotMatch(textOf(apimartHidden), /推荐/)
    assert.match(textOf(cometSponsor), /Sponsor/)
    assert.match(textOf(ssyCustom), /Free ¥5 credit/)
    assert.match(textOf(aimlCustom), /Partner/)
  } finally {
    promoState.setPromoLocale(null)
    promoState.writePromoSnapshot(null)
  }
})
