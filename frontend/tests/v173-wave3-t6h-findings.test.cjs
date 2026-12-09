const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { loadTs } = require('./load-ts.cjs')

test('autoBindReadyAnalysis binds a ready connection when analysis is unbound before save', () => {
  const logic = loadTs('modelSettingsLogic.ts', { '../../i18n': { t: text => text } })

  const unboundSettings = {
    connections: [
      {
        id: 'conn-ds',
        provider: 'deepseek',
        name: 'DeepSeek',
        api_key: 'sk-live-123456',
        base_url: 'https://api.deepseek.com',
        validation_status: 'ok',
      },
    ],
    analysis: null,
    vision: null,
    transcription: { provider: 'whisper_local', model: 'base' },
    cover_enabled: false,
    cover: null,
    analysis_mode: 'auto',
  }

  // Before auto-bind, saveIssue blocks with provider missing (causing provider=other blocked)
  const beforeIssue = logic.saveIssue(unboundSettings, false)
  assert.equal(beforeIssue?.role, 'analysis')
  assert.equal(beforeIssue?.reason, 'provider')

  // After autoBindReadyAnalysis, the ready DeepSeek connection is bound cleanly and saveIssue passes
  const bound = logic.autoBindReadyAnalysis(unboundSettings, {})
  assert.equal(bound.analysis?.connection_id, 'conn-ds')
  assert.ok(bound.analysis?.model && bound.analysis.model.length > 0)
  assert.equal(logic.saveIssue(bound, false), null)

  // If no connection is ready (empty API key), autoBindReadyAnalysis does NOT fabricate a broken binding
  const unreadySettings = {
    ...unboundSettings,
    connections: [{ ...unboundSettings.connections[0], api_key: '', has_key: false, validation_status: 'unchecked' }],
  }
  const stillUnbound = logic.autoBindReadyAnalysis(unreadySettings, {})
  assert.equal(stillUnbound.analysis, null)
  const afterUnreadyIssue = logic.saveIssue(stillUnbound, false)
  assert.equal(afterUnreadyIssue?.role, 'analysis')
  assert.equal(afterUnreadyIssue?.reason, 'provider')
})

test('CreativeImport fires studio_one_click_started when 1-Click Launcher is active', () => {
  const src = fs.readFileSync(path.join(__dirname, '../src/features/studio/CreativeImport.tsx'), 'utf8')
  assert.match(src, /trackOneClickStarted\([\s\S]*?\|\|\s*flagEnabled\('studio_one_click_launcher_v1'\)\)/)
})
