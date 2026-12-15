const { test } = require('node:test')
const assert = require('node:assert/strict')
const { loadTs } = require('./load-ts.cjs')

test('poyo is delisted from catalog, search, pickers and promotions while keeping legacy saved configs intact', () => {
  const promo = loadTs('sponsorPromoState.ts', {})
  const providers = loadTs('providers.ts', { '../../i18n': { t: text => text }, './sponsorPromoState': promo })
  const view = loadTs('providerCatalogView.ts', {
    '../../i18n': { t: text => text },
    './providers': providers,
    './sponsorPromoState': promo,
  })

  // Permanently delisted even without a remote snapshot.
  assert.equal(promo.promotionDelisted('poyo'), true)
  assert.equal(promo.isTrustedSponsorId('poyo'), false)
  assert.equal(promo.promotionCurrentlyPromoted('poyo'), false)
  assert.equal(promo.promotionEligible('poyo'), false)
  assert.equal(promo.promotionRegisterUrl('poyo', 'https://poyo.ai/'), null)

  // Hidden from new-user catalog & search.
  assert.equal(view.filterCatalog('', 'all').some(row => row.id === 'poyo'), false)
  assert.equal(view.filterCatalog('poyo', 'all').length, 0)
  assert.equal(view.filterCatalog('PoYo', 'all').length, 0)

  // Hidden from picker dropdowns and setup recommendations; no referral link.
  const pickerIds = providers.providerPickerOptions().flatMap(group => group.options.map(opt => opt.value))
  assert.equal(pickerIds.includes('poyo'), false)
  assert.equal(providers.recommendedSetupProviders().includes('poyo'), false)
  assert.equal(providers.PROVIDERS.poyo.referralUrl, '')

  // Existing users with a saved poyo connection keep it visible so settings load without crashing.
  const legacySettings = {
    version: 1,
    saved: true,
    connections: [{
      id: 'poyo',
      name: 'PoYo AI',
      provider: 'poyo',
      base_url: 'https://api.poyo.ai/v1',
      api_key: '',
      has_key: true,
      image_api: 'auto',
      image_base_url: '',
    }],
  }
  assert.equal(view.filterCatalog('', 'all', legacySettings).some(row => row.id === 'poyo'), true)
})
