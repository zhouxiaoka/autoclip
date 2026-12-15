const { test } = require('node:test')
const assert = require('node:assert/strict')
const React = require('react')
const path = require('node:path')
const { loadTs } = require('./load-ts.cjs')

function flatten(node) {
  if (!React.isValidElement(node)) return [node]
  const props = node.props || {}
  const nested = [props.children, props.hint, props.label]
  return [node, ...nested.flatMap(item => React.Children.toArray(item).flatMap(flatten))]
}

test('rechargeTarget resolves attributed apimart topup_url and dynamic sponsors by id or base_url_host', () => {
  const promo = loadTs('sponsorPromoState.ts', {})
  const fa = loadTs(path.resolve(__dirname, '../src/features/studio/failureAction.ts'), {
    '../settings/sponsorPromoState': promo,
  })

  // Built-in apimart topup_url carries attribution link.
  promo.writePromoSnapshot(null)
  const apimart = fa.rechargeTarget('apimart')
  assert.ok(apimart)
  assert.equal(apimart.provider, 'apimart')
  assert.equal(apimart.sponsor, true)
  assert.equal(apimart.url, 'https://go.apimart.ai/tw-autoclip')
  assert.equal(apimart.displayName, 'APIMart')

  // Dynamic sponsor (e.g. modelgo) resolved via compatible + base_url / base_url_host or direct id.
  promo.writePromoSnapshot({
    choices: ['apimart', 'modelgo'],
    defaultChoice: 'apimart',
    statuses: { apimart: 'healthy', modelgo: 'healthy' },
    registerUrls: { modelgo: 'https://modelgo.ai/?utm_source=autoclip' },
    notices: {},
    providers: [{
      id: 'modelgo',
      name: { zh: 'ModelGo', en: 'ModelGo' },
      baseUrl: 'https://api.modelgo.ai/v1',
      registerUrl: 'https://modelgo.ai/?utm_source=autoclip',
      docsUrl: 'https://modelgo.ai/?utm_source=autoclip',
      placeholder: 'sk-...',
      capabilities: ['language', 'vision'],
      group: 'recommended',
    }],
  })

  const byUrl = fa.rechargeTarget('compatible', 'https://api.modelgo.ai/v1')
  assert.ok(byUrl)
  assert.equal(byUrl.provider, 'modelgo')
  assert.equal(byUrl.sponsor, true)
  assert.equal(byUrl.displayName, 'ModelGo')
  assert.equal(byUrl.url, 'https://modelgo.ai/?utm_source=autoclip')

  const byHost = fa.rechargeTarget('compatible', 'api.modelgo.ai')
  assert.equal(byHost?.provider, 'modelgo')

  const byId = fa.rechargeTarget('modelgo')
  assert.equal(byId?.provider, 'modelgo')

  // pageFailureAction plumbs base_url_host into dynamic sponsor recharge card.
  const action = fa.pageFailureAction({
    error_code: 'provider_error',
    upstream_error_type: 'insufficient_quota',
    failure_stage: 'analyze',
    provider: 'compatible',
    base_url_host: 'api.modelgo.ai',
  })
  assert.equal(action.kind, 'recharge')
  assert.equal(action.provider, 'modelgo')
  assert.equal(action.destination, 'https://modelgo.ai/?utm_source=autoclip')
  assert.equal(action.displayName, 'ModelGo')
  assert.equal(action.sponsor, true)

  promo.writePromoSnapshot(null)
})

test('ProviderFields shows amber 402 recharge warning instead of red error and tracks click attribution', () => {
  const links = []
  const tracked = []
  const promo = loadTs('sponsorPromoState.ts', {})
  promo.writePromoSnapshot(null)
  const providers = loadTs('providers.ts', { '../../i18n': { t: text => text }, './sponsorPromoState': promo })
  const access = loadTs('providerAccess.ts', { '../../i18n': { t: text => text }, './providers': providers })
  const fa = loadTs(path.resolve(__dirname, '../src/features/studio/failureAction.ts'), {
    '../settings/sponsorPromoState': promo,
  })
  const Fields = loadTs('ProviderFields.tsx', {
    react: { useState: () => [false, () => {}] },
    antd: { Input: Object.assign(() => null, { Password: 'password' }), Select: 'select' },
    '../../i18n': { t: (text, vars) => (vars?.name ? `${text}:${vars.name}` : text) },
    '../../ui': { Btn: 'button', Row: 'row' },
    '../../utils/externalLinks': { openExternalLink: url => links.push(url) },
    '../../analytics/events': { trackSponsorLinkOpened: ev => tracked.push(JSON.parse(JSON.stringify(ev))) },
    '../studio/failureAction': fa,
    './providers': providers,
    './modelSettingsLogic': { presetKey: c => c.provider },
    './providerAccess': access,
    './providerUrl': loadTs('providerUrl.ts', {}),
  }).default

  const nodes = flatten(Fields({
    connection: {
      provider: 'apimart',
      api_key: 'sk-valid',
      base_url: 'https://api.apimart.ai/v1',
      validation_status: 'failed',
      validation_error_type: 'insufficient_quota',
    },
    placement: 'home_setup',
    onChoose() {},
    onEdit() {},
  }))

  const warnP = nodes.find(n => n?.type === 'p' && String(n.props?.className || '').includes('ac-note--warn'))
  assert.ok(warnP, 'expected amber warning note for insufficient_quota')
  assert.equal(warnP.props.role, 'status')
  assert.equal(warnP.props.children, 'settings.quota_valid_key_recharge')
  assert.equal(nodes.some(n => n?.type === 'p' && String(n.props?.className || '').includes('ac-note--error')), false)

  const rechargeLink = nodes.find(n => n?.props?.['data-testid'] === 'provider-fields-quota-recharge')
  assert.ok(rechargeLink)
  rechargeLink.props.onClick({ preventDefault() {} })
  assert.equal(links.at(-1), 'https://go.apimart.ai/tw-autoclip')
  assert.deepEqual(tracked.at(-1), {
    sponsor: 'apimart',
    target: 'register',
    placement: 'home_setup',
    has_tracking_param: true,
  })
})
