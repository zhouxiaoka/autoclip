const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { loadTs } = require('./load-ts.cjs')

const settingsDir = path.join(__dirname, '../src/features/settings')
const providerUrl = loadTs(path.join(settingsDir, 'providerUrl.ts'))
const requestOptions = loadTs(path.join(settingsDir, 'requestOptions.ts'))
const logic = loadTs(path.join(settingsDir, 'modelSettingsLogic.ts'), {
  '../../i18n': { t: s => s },
})

function sampleSettings(overrides = {}) {
  return {
    version: 2,
    revision: 1,
    saved: true,
    connections: [
      {
        id: 'conn-1',
        name: 'Custom Relay',
        provider: 'compatible',
        base_url: 'https://api.alpha.example/v1',
        api_key: 'sk-alpha-secret-key',
        has_key: true,
        api_key_masked: 'sk-al***key',
        image_api: 'auto',
        image_base_url: '',
        http_headers: { 'X-Secret': 'alpha-token' },
        has_http_headers: true,
        validation_status: 'ok',
        ...overrides,
      },
    ],
    analysis: { connection_id: 'conn-1', model: 'gpt-4o', capability: 'auto' },
    vision: null,
    cover: null,
    cover_enabled: false,
    cover_follows_analysis: false,
    prefer_local_cover: false,
    transcription: { provider: 'whisper_local', model: 'base' },
    allow_send_frame: false,
    analysis_mode: 'auto',
    allow_visual_screening: false,
    chunk_size: 20,
    min_score_threshold: 0.7,
    max_clips_per_collection: 5,
  }
}

test('extractUrlHostname and isCrossHostUrlChange handle same-host paths, case, and incomplete typing', () => {
  assert.equal(providerUrl.extractUrlHostname('https://API.Example.com/v1'), 'api.example.com')
  assert.equal(providerUrl.extractUrlHostname('api.example.com/v1'), 'api.example.com')
  assert.equal(providerUrl.extractUrlHostname('http://localhost:11434/v1'), 'localhost')
  // Mid-typing / incomplete URLs return null so we do not clear keys prematurely
  assert.equal(providerUrl.extractUrlHostname(''), null)
  assert.equal(providerUrl.extractUrlHostname('https://'), null)
  assert.equal(providerUrl.extractUrlHostname('https://api'), null)

  // Same host, path or trailing slash edit -> NOT cross-host
  assert.equal(providerUrl.isCrossHostUrlChange('https://api.example.com', 'https://api.example.com/v1'), false)
  assert.equal(providerUrl.isCrossHostUrlChange('https://API.Example.com/v1', 'https://api.example.com/v1/'), false)
  assert.equal(providerUrl.isCrossHostUrlChange('https://api.example.com/v1', 'https://api'), false)

  // Different valid hosts -> cross-host
  assert.equal(providerUrl.isCrossHostUrlChange('https://api.a.com/v1', 'https://api.b.com/v1'), true)
  assert.equal(providerUrl.isCrossHostUrlChange('https://api.a.com/v1', 'api.b.com/v1'), true)
})

test('editConnection: same-host path edit preserves draft api_key without suppressing discover', () => {
  const initial = sampleSettings({ base_url: 'https://api.example.com', api_key: 'sk-keep-me' })
  const updated = logic.editConnection(initial, 'conn-1', { base_url: 'https://api.example.com/v1' })
  const conn = updated.connections[0]

  assert.equal(conn.base_url, 'https://api.example.com/v1')
  assert.equal(conn.api_key, 'sk-keep-me')
  assert.equal(conn.has_key, true)
  assert.notEqual(conn._host_changed_key_cleared, true)
})

test('editConnection: cross-host change clears draft/saved key, clears headers, and suppresses auto-discover until new key entered', () => {
  const initial = sampleSettings()
  const afterHostChange = logic.editConnection(initial, 'conn-1', { base_url: 'https://api.beta.example/v1' })
  const cleared = afterHostChange.connections[0]

  assert.equal(cleared.base_url, 'https://api.beta.example/v1')
  assert.equal(cleared.api_key, '')
  assert.equal(cleared.has_key, false)
  assert.equal(cleared.api_key_masked, '')
  assert.equal(cleared.has_http_headers, false)
  assert.deepEqual(JSON.parse(JSON.stringify(cleared.http_headers)), {})
  assert.equal(cleared._host_changed_key_cleared, true)

  // Transient guard flag is stripped before sending over the wire
  const wired = requestOptions.wireRequestOptions(cleared)
  assert.equal('_host_changed_key_cleared' in wired, false)

  // Re-entering a new key for the new host clears the guard and resumes auto-discover
  const afterNewKey = logic.editConnection(afterHostChange, 'conn-1', { api_key: 'sk-beta-new-key' })
  const resumed = afterNewKey.connections[0]
  assert.equal(resumed.api_key, 'sk-beta-new-key')
  assert.equal(resumed.has_key, true)
  assert.equal(resumed._host_changed_key_cleared, false)
})

test('wiring: useModelSettings suppresses edit discover while _host_changed_key_cleared is active and AddCustomProviderDialog guards cross-host edits', () => {
  const hook = fs.readFileSync(path.join(settingsDir, 'useModelSettings.ts'), 'utf8')
  const customDlg = fs.readFileSync(path.join(settingsDir, 'AddCustomProviderDialog.tsx'), 'utf8')

  assert.match(hook, /trigger === 'edit' && connection\._host_changed_key_cleared/)
  assert.match(hook, /if \(c\._host_changed_key_cleared\) versions\.current\[c\.id\]/)
  assert.match(customDlg, /isCrossHostUrlChange\(current\.base_url, patch\.base_url\)/)
})
