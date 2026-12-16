const test = require('node:test')
const assert = require('node:assert/strict')
const path = require('node:path')
const { loadTs } = require('./load-ts.cjs')

function makeStorage() {
  const map = new Map()
  return {
    getItem: (k) => (map.has(k) ? map.get(k) : null),
    setItem: (k, v) => { map.set(k, String(v)) },
    removeItem: (k) => { map.delete(k) },
  }
}

test('apiToken stores/reads sessionStorage token, supports hash import, and ignores query strings', () => {
  const storage = makeStorage()
  let replacedUrl = null
  const fakeWindow = {
    location: {
      pathname: '/settings',
      search: '?autoclip_api_token=should-never-read-from-query',
      hash: '#autoclip_api_token=tok-from-hash',
    },
    history: {
      replaceState: (_state, _title, url) => {
        replacedUrl = url
        fakeWindow.location.hash = ''
      },
    },
    prompt: () => 'tok-from-prompt',
  }

  const mod = loadTs(path.join(__dirname, '..', 'src', 'services', 'apiToken.ts'), {
    __globals: { window: fakeWindow, sessionStorage: storage },
  })
  assert.equal(mod.getApiToken(), 'tok-from-hash')
  assert.deepEqual({ ...mod.apiTokenHeaders() }, { 'X-AutoClip-Token': 'tok-from-hash' })
  assert.equal(replacedUrl, '/settings?autoclip_api_token=should-never-read-from-query')

  mod.clearApiToken()
  assert.equal(mod.getApiToken(), '')
  assert.deepEqual({ ...mod.apiTokenHeaders() }, {})

  // Browser 401 prompt stores entered token
  assert.equal(mod.promptForApiToken(), 'tok-from-prompt')
  assert.equal(mod.getApiToken(), 'tok-from-prompt')

  // Tauri runtime never prompts
  fakeWindow.__TAURI__ = {}
  assert.equal(mod.promptForApiToken(), null)

  // Auth error detector
  assert.equal(mod.isApiTokenAuthError({ response: { status: 401, headers: { 'www-authenticate': 'Bearer' } } }), true)
  assert.equal(mod.isApiTokenAuthError({ response: { status: 401, data: { detail: '需要 AUTOCLIP_API_TOKEN' } } }), true)
  assert.equal(mod.isApiTokenAuthError({ response: { status: 403, data: { detail: 'AUTOCLIP_API_TOKEN' } } }), false)
})

test('apiToken falls back to in-memory token when sessionStorage throws SecurityError', () => {
  const throwingStorage = {
    getItem: () => { throw new Error('SecurityError') },
    setItem: () => { throw new Error('SecurityError') },
    removeItem: () => { throw new Error('SecurityError') },
  }
  const mod = loadTs(path.join(__dirname, '..', 'src', 'services', 'apiToken.ts'), {
    __globals: { window: { location: { pathname: '/', search: '', hash: '' } }, sessionStorage: throwingStorage },
  })
  assert.equal(mod.getApiToken(), '')
  mod.setApiToken('tok-memory-only')
  assert.equal(mod.getApiToken(), 'tok-memory-only')
  mod.clearApiToken()
  assert.equal(mod.getApiToken(), '')
})
