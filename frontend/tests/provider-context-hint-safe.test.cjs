const { test } = require('node:test')
const assert = require('node:assert/strict')
const { loadTs } = require('./load-ts.cjs')

const providers = loadTs('providers.ts', { '../../i18n': { t: text => text } })

test('AUTOCLIP-FRONTEND-M: contextHintFor safely returns empty string for unknown or legacy provider keys', () => {
  assert.equal(providers.contextHintFor('unknown_legacy_provider'), '')
  assert.equal(providers.contextHintFor(undefined), '')
  assert.equal(typeof providers.contextHintFor('ollama'), 'string')
})
