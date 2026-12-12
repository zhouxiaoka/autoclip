const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { loadTs } = require('./load-ts.cjs')

test('autoBindReadyAnalysis skips image, ASR, and embedding models when selecting default analysis model', () => {
  const logic = loadTs('modelSettingsLogic.ts', { '../../i18n': { t: text => text } })

  const settings = {
    connections: [
      {
        id: 'conn-oa',
        provider: 'openai',
        name: 'OpenAI',
        api_key: 'sk-live-test',
        base_url: 'https://api.openai.com/v1',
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

  const lists = {
    'conn-oa': {
      source: 'live',
      models: [
        { id: 'gpt-image-1', image: true, analysis: false },
        { id: 'whisper-1', asr: true, analysis: false },
        { id: 'text-embedding-3-large', analysis: false },
        { id: 'gpt-4o-mini', analysis: true, capability: 'multimodal' },
      ],
    },
  }

  const bound = logic.autoBindReadyAnalysis(settings, lists)
  assert.equal(bound.analysis?.connection_id, 'conn-oa')
  assert.equal(bound.analysis?.model, 'gpt-4o-mini')
  assert.equal(logic.saveIssue(bound, false), null)
})

test('saveIssue rejects image, ASR, and embedding models on analysis and vision slots', () => {
  const logic = loadTs('modelSettingsLogic.ts', { '../../i18n': { t: text => text } })

  const base = {
    connections: [
      {
        id: 'conn-oa',
        provider: 'openai',
        name: 'OpenAI',
        api_key: 'sk-live-test',
        base_url: 'https://api.openai.com/v1',
        validation_status: 'ok',
      },
    ],
    analysis: { connection_id: 'conn-oa', model: 'gpt-4o-mini', capability: 'multimodal', model_source: 'user' },
    vision: { connection_id: 'conn-oa', model: 'whisper-1', capability: 'auto', model_source: 'user' },
    transcription: { provider: 'whisper_local', model: 'base' },
    cover_enabled: false,
    cover: null,
    analysis_mode: 'auto',
  }

  const visionAsrIssue = logic.saveIssue(base, false)
  assert.equal(visionAsrIssue?.role, 'vision')
  assert.equal(visionAsrIssue?.reason, 'model')

  const analysisEmbedIssue = logic.saveIssue(
    { ...base, analysis: { ...base.analysis, model: 'text-embedding-3-small' }, vision: null },
    false,
  )
  assert.equal(analysisEmbedIssue?.role, 'analysis')
  assert.equal(analysisEmbedIssue?.reason, 'model')
})

test('AIModelSettings hides global savebar in ProviderDetail/zero-config, prioritizes catalog, scrolls top, and FirstRunSetup exposes settings link on step 1', () => {
  const src = fs.readFileSync(
    path.join(__dirname, '../src/features/settings/AIModelSettings.tsx'),
    'utf8',
  )
  assert.match(src, /data-savebar-hint="no-analysis-provider"/)
  assert.match(src, /settings\.savebar\.no_analysis_provider/)
  assert.match(src, /const prioritizeCatalog = !hasConfiguredProvider/)
  assert.match(src, /const showSaveBar = \(!inProviderDetail \|\| inLocalAsrDetail\) && !noReadyAnalysisProvider/)
  assert.match(src, /\{showSaveBar && \(\s*<div className="ac-savebar">/)
  assert.match(src, /window\.scrollTo\(\{ top: 0 \}\)/)

  const firstRunSrc = fs.readFileSync(
    path.join(__dirname, '../src/features/settings/FirstRunSetup.tsx'),
    'utf8',
  )
  assert.doesNotMatch(firstRunSrc, /choice === 'other' && <p className="ac-note"><button[^>]*goSettings/)
  assert.match(firstRunSrc, /onClick=\{goSettings\}>\{t\('去设置选择其他服务商'\)\}/)

  const localesDir = path.join(__dirname, '../src/i18n/locales')
  const localeFiles = fs.readdirSync(localesDir).filter(f => f.endsWith('.json'))
  assert.equal(localeFiles.length, 21)
  for (const file of localeFiles) {
    const data = JSON.parse(fs.readFileSync(path.join(localesDir, file), 'utf8'))
    assert.equal(typeof data['settings.savebar.no_analysis_provider'], 'string', `Missing key in ${file}`)
    assert.ok(data['settings.savebar.no_analysis_provider'].trim().length > 0, `Empty key in ${file}`)
  }
})
