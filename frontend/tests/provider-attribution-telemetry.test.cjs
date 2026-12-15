const { test } = require('node:test')
const assert = require('node:assert/strict')
const { loadTs } = require('./load-ts.cjs')

test('hasTrackingParam detects attribution parameters and redirect links safely', () => {
  const { hasTrackingParam } = loadTs('../../analytics/trackingUrl.ts', {})
  assert.equal(hasTrackingParam('https://modelgo.ai/?utm_source=autoclip'), true)
  assert.equal(hasTrackingParam('https://cogfoundry.ai/?from=autoclip'), true)
  assert.equal(hasTrackingParam('https://www.cometapi.com/?ref=kris'), true)
  assert.equal(hasTrackingParam('https://www.aliyun.com/benefit?userCode=qmyj6jch'), true)
  assert.equal(hasTrackingParam('https://go.apimart.ai/tw-autoclip'), true)
  assert.equal(hasTrackingParam('https://autoclip.tv/go/apimart'), true)
  assert.equal(hasTrackingParam('https://partner.example.com/signup?invite=123'), true)
  assert.equal(hasTrackingParam('https://partner.example.com/signup?code=AUTOCLIP'), true)

  assert.equal(hasTrackingParam('https://example.com/'), false)
  assert.equal(hasTrackingParam('https://example.com/register'), false)
  assert.equal(hasTrackingParam(''), false)
  assert.equal(hasTrackingParam(null), false)
  assert.equal(hasTrackingParam('not-a-url?from=autoclip'), false)
})

test('provider_connection_saved tracks session outlink attribution and strips sensitive fields', () => {
  const captured = []
  const trackingUrl = loadTs('../../analytics/trackingUrl.ts', {})
  const contract = loadTs('../../analytics/successRateContract.ts', {})
  const events = loadTs('../../analytics/events.ts', {
    './posthog': { captureBusinessEvent: (name, props) => captured.push({ name, props: JSON.parse(JSON.stringify(props)) }) },
    './successRateContract': contract,
    './trackingUrl': trackingUrl,
  })
  events.resetOpenedSponsorOutlinksForTests()

  // Before opening any outlink, came_from_outlink is false.
  events.trackProviderConnectionSaved({
    provider: 'deepseek',
    is_sponsor: false,
    placement: 'settings',
    api_key: 'sk-secret-must-not-leak',
    base_url: 'https://private.example.com/v1',
  })
  assert.equal(captured.length, 1)
  assert.equal(captured[0].name, 'provider_connection_saved')
  assert.deepEqual(captured[0].props, {
    provider: 'deepseek',
    is_sponsor: false,
    came_from_outlink: false,
    placement: 'settings',
  })

  // Opening a sponsor link records has_tracking_param and marks the sponsor in session state.
  events.trackSponsorLinkOpened({
    sponsor: 'apimart',
    target: 'register',
    placement: 'home_setup',
    has_tracking_param: trackingUrl.hasTrackingParam('https://go.apimart.ai/tw-autoclip'),
  })
  assert.equal(captured[1].name, 'sponsor_link_opened')
  assert.deepEqual(captured[1].props, {
    sponsor: 'apimart',
    target: 'register',
    placement: 'home_setup',
    has_tracking_param: true,
  })

  // Saving that provider in the same session automatically reports came_from_outlink=true,
  // and keeps safe base_url_host for dynamic/compatible sponsor attribution while dropping raw URLs.
  events.trackProviderConnectionSaved({
    provider: 'compatible',
    is_sponsor: true,
    came_from_outlink: true,
    placement: 'home_setup',
    base_url_host: 'api.aimlapi.com',
  })
  assert.equal(captured[2].name, 'provider_connection_saved')
  assert.deepEqual(captured[2].props, {
    provider: 'compatible',
    is_sponsor: true,
    came_from_outlink: true,
    placement: 'home_setup',
    base_url_host: 'api.aimlapi.com',
  })

  events.trackProviderConnectionSaved({
    provider: 'apimart',
    is_sponsor: true,
    placement: 'home_setup',
    base_url_host: 'https://go.apimart.ai/tw-autoclip?key=sk-secret',
  })
  assert.equal(captured[3].name, 'provider_connection_saved')
  assert.deepEqual(captured[3].props, {
    provider: 'apimart',
    is_sponsor: true,
    came_from_outlink: true,
    placement: 'home_setup',
  })

  const blob = JSON.stringify(captured)
  assert.equal(blob.includes('sk-secret'), false)
  assert.equal(blob.includes('private.example.com'), false)
  assert.equal(blob.includes('go.apimart.ai'), false)
})
