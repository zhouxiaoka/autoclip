const { test } = require('node:test')
const assert = require('node:assert/strict')
const React = require('react')
const { loadTs } = require('./load-ts.cjs')

function flatten(node) {
  if (!React.isValidElement(node)) return [node]
  if (typeof node.type === 'function') return flatten(node.type(node.props))
  const props = node.props || {}
  const nested = [props.children, props.hint, props.label]
  return [node, ...nested.flatMap(item => React.Children.toArray(item).flatMap(flatten))]
}

function makeHarness(promoSnapshot) {
  const links = []
  const tracked = []
  const promoState = loadTs('sponsorPromoState.ts', {})
  promoState.writePromoSnapshot(promoSnapshot)
  const presetsMod = loadTs('providerPresets.ts', {
    './sponsorPromoState': promoState,
  })
  const providers = loadTs('providers.ts', {
    '../../i18n': { t: text => text },
    './providerPresets': presetsMod,
    './sponsorPromoState': promoState,
  })
  const baseMocks = {
    react: {
      ...React,
      useRef: init => ({ current: init }),
      useState: init => [init, () => {}],
    },
    antd: { Input: Object.assign(() => null, { Password: 'password' }), Select: 'select' },
    '../../i18n': { t: text => text },
    '../../ui': {
      Btn: 'button',
      Icon: { Back: () => null, External: () => null },
      Row: 'row',
      StatusDot: () => null,
    },
    '../../utils/externalLinks': { openExternalLink: url => links.push(url) },
    '../../analytics/events': { trackSponsorLinkOpened: event => tracked.push(JSON.parse(JSON.stringify(event))) },
    './CustomRequestOptions': { default: () => null },
    './providerPresets': presetsMod,
    './providers': providers,
    './sponsorPromoState': promoState,
  }
  const Fields = loadTs('ProviderFields.tsx', baseMocks).default
  const Detail = loadTs('ProviderDetail.tsx', {
    ...baseMocks,
    './ProviderFields': { default: Fields },
    './SubscriptionProviderDetail': { default: () => null },
    './ProviderQualityMarks': { default: () => null },
    './SenseVoiceConfig': { default: () => null },
    './TrialRunPanel': { default: () => null },
    '../../components/SpeechRecognitionConfig': { default: () => null },
  }).default
  return { Fields, Detail, presetsMod, promoState, links, tracked }
}

test('ordinary cloud popular dynamic provider shows Get API Key and docs links on ProviderDetail without sponsor upsell', () => {
  const regUrl = 'https://go.open-design.ai/?utm_source=affiliate&ref=aff042'
  const docsUrl = 'https://open-design.ai/help/cloud-api/'
  const { Detail, presetsMod, promoState, links, tracked } = makeHarness({
    source: 'remote',
    choices: ['apimart', 'other'],
    defaultChoice: 'apimart',
    statuses: { apimart: 'healthy' },
    notices: {},
    registerUrls: { apimart: 'https://go.apimart.ai/tw-autoclip' },
    providers: [
      {
        id: 'opendesign_go',
        name: { en: 'OpenDesign Go', zh: 'OpenDesign Go' },
        baseUrl: 'https://amr-link.open-design.ai/v1',
        registerUrl: regUrl,
        docsUrl,
        placeholder: 'sk-…',
        capabilities: ['language', 'vision', 'image', 'video'],
        group: 'popular',
        hint: { en: 'Unified API by OpenDesign.', zh: 'OpenDesign 聚合 API。' },
      },
    ],
  })
  try {
    const preset = presetsMod.getProvider('opendesign_go', 'zh')
    assert.ok(preset && preset.dynamic)
    const tree = Detail({
      preset,
      m: {
        settings: { connections: [] },
        lists: {},
        busy: {},
        listErrors: {},
        lastTrialByConnection: {},
        keyHints: {},
        ensureCatalogProvider: () => {},
        editConnection: () => {},
      },
      onBack: () => {},
    })
    const nodes = flatten(tree)
    const text = nodes.filter(n => typeof n === 'string').join(' ')
    assert.ok(text.includes('获取 API Key'), 'expected Get API Key link for popular dynamic provider')
    assert.ok(text.includes('settings.providers.docs'), 'expected docs link when docs_url differs from register_url')
    assert.equal(text.includes('自建服务可留空'), false, 'must not show self-hosted fallback copy')
    assert.equal(text.includes('settings.providers.one_click'), false, 'must not show sponsor one-click CTA for non-sponsor popular provider')

    const keyLink = nodes.find(n => n?.props?.['data-testid'] === 'dynamic-provider-key-link')
    assert.ok(keyLink)
    assert.equal(keyLink.props.href, regUrl)
    keyLink.props.onClick({ preventDefault() {} })
    assert.equal(links.at(-1), regUrl)
    assert.deepEqual(tracked.at(-1), {
      sponsor: 'opendesign_go',
      target: 'referral',
      placement: 'settings_model',
      has_tracking_param: true,
    })

    const docsLink = nodes.find(n => n?.props?.['data-testid'] === 'dynamic-provider-docs-link')
    assert.ok(docsLink)
    assert.equal(docsLink.props.href, docsUrl)
    docsLink.props.onClick({ preventDefault() {} })
    assert.equal(links.at(-1), docsUrl)

    const pwd = nodes.find(n => n?.type === 'password')
    assert.ok(pwd)
    assert.equal(pwd.props.placeholder, 'sk-…')
  } finally {
    promoState.writePromoSnapshot(null)
  }
})

test('promoted cloud dynamic sponsor shows one-click register CTA on ProviderDetail instead of self-hosted hint', () => {
  const regUrl = 'https://cogfoundry.ai/?from=autoclip'
  const { Detail, presetsMod, promoState, links, tracked } = makeHarness({
    source: 'remote',
    choices: ['cogfoundry', 'other'],
    defaultChoice: 'cogfoundry',
    statuses: { cogfoundry: 'healthy' },
    notices: {},
    registerUrls: { cogfoundry: regUrl },
    providers: [
      {
        id: 'cogfoundry',
        name: { en: 'CogFoundry', zh: 'CogFoundry' },
        baseUrl: 'https://router.cogfoundry.ai/api/v1',
        registerUrl: regUrl,
        docsUrl: 'https://docs.cogfoundry.ai/',
        placeholder: 'sk-…',
        capabilities: ['language', 'vision'],
        group: 'recommended',
      },
    ],
  })
  try {
    const preset = presetsMod.getProvider('cogfoundry', 'zh')
    const tree = Detail({
      preset,
      m: {
        settings: { connections: [] },
        lists: {},
        busy: {},
        listErrors: {},
        lastTrialByConnection: {},
        keyHints: {},
        ensureCatalogProvider: () => {},
        editConnection: () => {},
      },
      onBack: () => {},
    })
    const nodes = flatten(tree)
    const text = nodes.filter(n => typeof n === 'string').join(' ')
    assert.equal(text.includes('自建服务可留空'), false)
    assert.equal(nodes.some(n => n?.props?.['data-testid'] === 'dynamic-provider-key-link'), false)
    const sponsorWrap = nodes.find(n => n?.props?.['data-sponsor'] === 'cogfoundry')
    assert.ok(sponsorWrap, 'promoted dynamic sponsor should render inline one-click CTA')
    const btn = flatten(sponsorWrap).find(n => n?.type === 'button')
    assert.ok(btn)
    btn.props.onClick()
    assert.equal(links.at(-1), regUrl)
    assert.deepEqual(tracked.at(-1), {
      sponsor: 'cogfoundry',
      target: 'register',
      placement: 'settings_model',
      has_tracking_param: true,
    })
  } finally {
    promoState.writePromoSnapshot(null)
  }
})

test('plain custom compatible connection still keeps self-hosted empty-key copy with no dynamic key link', () => {
  const { Fields, promoState } = makeHarness(null)
  try {
    const nodes = flatten(Fields({
      connection: { provider: 'compatible', api_key: '', base_url: 'https://custom.local/v1' },
      placement: 'settings_model',
      onChoose() {},
      onEdit() {},
    }))
    const text = nodes.filter(n => typeof n === 'string').join(' ')
    assert.ok(text.includes('自建服务可留空'))
    assert.equal(nodes.some(n => n?.props?.['data-testid'] === 'dynamic-provider-key-link'), false)
    assert.equal(nodes.some(n => n?.props?.['data-testid'] === 'catalog-provider-key-link'), false)
    const pwd = nodes.find(n => n?.type === 'password')
    assert.ok(pwd)
    assert.equal(pwd.props.placeholder, 'sk-…（自建服务可留空）')
  } finally {
    promoState.writePromoSnapshot(null)
  }
})

test('bundled non-legacy compatible catalog presets show direct docs_url Get API Key link and preset placeholder without sponsor tracking', () => {
  const { Detail, presetsMod, promoState, links, tracked } = makeHarness(null)
  try {
    for (const [id, expectedUrl, expectedPlaceholder] of [
      ['siliconflow', 'https://cloud.siliconflow.cn/account/ak', 'sk-…'],
      ['openrouter', 'https://openrouter.ai/keys', 'sk-…'],
      ['xindu', 'https://xindu.xyz', 'sk-...'],
    ]) {
      const preset = presetsMod.getProvider(id)
      assert.ok(preset && !preset.dynamic, id)
      const beforeTracked = tracked.length
      const tree = Detail({
        preset,
        m: {
          settings: { connections: [] },
          lists: {},
          busy: {},
          listErrors: {},
          lastTrialByConnection: {},
          keyHints: {},
          ensureCatalogProvider: () => {},
          editConnection: () => {},
        },
        onBack: () => {},
      })
      const nodes = flatten(tree)
      const text = nodes.filter(n => typeof n === 'string').join(' ')
      assert.ok(text.includes('获取 API Key'), `${id}: expected Get API Key link`)
      assert.equal(text.includes('自建服务可留空'), false, `${id}: must not show self-hosted fallback copy`)

      const keyLink = nodes.find(n => n?.props?.['data-testid'] === 'catalog-provider-key-link')
      assert.ok(keyLink, `${id}: expected catalog-provider-key-link`)
      assert.equal(keyLink.props.href, expectedUrl)
      keyLink.props.onClick({ preventDefault() {} })
      assert.equal(links.at(-1), expectedUrl)
      assert.equal(tracked.length, beforeTracked, `${id}: bundled non-sponsor docs_url must not emit sponsor tracking`)

      const pwd = nodes.find(n => n?.type === 'password')
      assert.ok(pwd)
      assert.equal(pwd.props.placeholder, expectedPlaceholder)
    }
  } finally {
    promoState.writePromoSnapshot(null)
  }
})
