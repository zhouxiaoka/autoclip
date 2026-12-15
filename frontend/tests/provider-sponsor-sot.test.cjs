const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { loadTs, PRESETS } = require('./load-ts.cjs')

test('frontend sponsorPromoState derives policy and delisted set directly from provider_presets.json', () => {
  const raw = JSON.parse(fs.readFileSync(PRESETS, 'utf8'))
  const promoState = loadTs('sponsorPromoState.ts', {})

  assert.deepEqual({ ...promoState.TRUSTED_REGISTER_HOSTS }, raw.sponsor_policy.trusted_register_hosts)
  assert.deepEqual([...promoState.PACKAGED_ACTIVE_LIST], raw.sponsor_policy.bundled_active)
  assert.equal(promoState.PACKAGED_DEFAULT, raw.sponsor_policy.bundled_default)

  const expectedDelisted = Object.entries(raw.providers)
    .filter(([, row]) => row && row.delisted === true)
    .map(([id]) => id)
    .sort()
  assert.deepEqual([...promoState.DELISTED_PROVIDERS].sort(), expectedDelisted)
})

test('applySponsorPromo plumbs dynamic topup_url end-to-end to dynamicProviderToPreset and rechargeTarget', () => {
  const promoState = loadTs('sponsorPromoState.ts', {})
  const presets = loadTs('providerPresets.ts', { './sponsorPromoState': promoState })
  const providers = loadTs('providers.ts', {
    '../../i18n': { t: text => text },
    './providerPresets': presets,
    './sponsorPromoState': promoState,
  })
  const promo = loadTs('sponsorPromo.ts', {
    './providers': providers,
    './sponsorPromoState': promoState,
  })
  const fa = loadTs(path.resolve(__dirname, '../src/features/studio/failureAction.ts'), {
    '../settings/providerPresets': presets,
    '../settings/sponsorPromoState': promoState,
  })

  const applied = promo.applySponsorPromo({
    choices: ['apimart', 'partnerx', 'other'],
    default: 'partnerx',
    statuses: { apimart: 'healthy', partnerx: 'healthy' },
    register_urls: { partnerx: 'https://partnerx.ai/register?ref=autoclip' },
    notices: {},
    providers: [{
      id: 'partnerx',
      name: { en: 'PartnerX', zh: 'PartnerX' },
      base_url: 'https://api.partnerx.ai/v1',
      register_url: 'https://partnerx.ai/register?ref=autoclip',
      topup_url: 'https://partnerx.ai/billing/topup?ref=autoclip',
      docs_url: 'https://docs.partnerx.ai/quickstart',
      placeholder: 'sk-…',
      capabilities: ['language', 'vision'],
      group: 'recommended',
    }],
  })

  assert.ok(applied, 'expected valid dynamic sponsor with topup_url to be accepted')
  assert.equal(applied.providers?.length, 1)
  assert.equal(applied.providers[0].topupUrl, 'https://partnerx.ai/billing/topup?ref=autoclip')

  // Preset projection carries sponsor.topup_url.
  const projected = presets.dynamicProviderToPreset(applied.providers[0], 'zh')
  assert.equal(projected.sponsor?.topup_url, 'https://partnerx.ai/billing/topup?ref=autoclip')

  // End-to-end 402 rechargeTarget prefers dedicated topupUrl over registerUrl.
  promoState.writePromoSnapshot(applied)
  const target = fa.rechargeTarget('compatible', 'https://api.partnerx.ai/v1')
  assert.ok(target)
  assert.equal(target.provider, 'partnerx')
  assert.equal(target.sponsor, true)
  assert.equal(target.url, 'https://partnerx.ai/billing/topup?ref=autoclip')

  // Reject unsafe non-HTTPS topup_url.
  const rejected = promo.applySponsorPromo({
    choices: ['partnerx', 'other'],
    default: 'partnerx',
    statuses: { partnerx: 'healthy' },
    register_urls: {},
    notices: {},
    providers: [{
      id: 'partnerx',
      name: { en: 'PartnerX' },
      base_url: 'https://api.partnerx.ai/v1',
      register_url: 'https://partnerx.ai/register?ref=autoclip',
      topup_url: 'http://partnerx.ai/insecure-topup',
      docs_url: 'https://docs.partnerx.ai/quickstart',
      capabilities: ['language'],
    }],
  })
  assert.equal(rejected, null)

  promoState.writePromoSnapshot(null)
})
