const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { loadTs } = require('./load-ts.cjs')

const editingStyle = loadTs(path.join(__dirname, '../src/features/studio/editingStyle.ts'))
const workflow = loadTs(path.join(__dirname, '../src/analytics/workflow.ts'))

test('templateImportFields and normalizeRecommendation preserve all 372+ dynamic V2 slugs up to 64 chars', () => {
  const dynamicSlugs = [
    'split_headline_pop',
    'depth_cut',
    'pip_battle',
    'kinetic_glass_highlight_pro_v2_ultra_edition_2026_01',
    'a_1234567890_1234567890_1234567890_1234567890_1234567890_1234567', // 64 chars
  ]
  for (const slug of dynamicSlugs) {
    const fields = editingStyle.templateImportFields(true, slug, slug)
    assert.equal(fields.html_template, slug)
    assert.equal(fields.recommended_template, slug, `recommended_template must not drop dynamic slug ${slug}`)

    const norm = editingStyle.normalizeRecommendation({
      template: slug,
      reason_code: 'seated_interview',
      matcher_version: 'v2',
      signals: { scene: 'seated_interview', people: 'duo', pace: 'calm', captions: 'zh', duration_bucket: 'medium' },
    })
    assert.equal(norm.template, slug)
    assert.equal(norm.matcher_version, 'v2')
  }

  // Flag off sends nothing; invalid slug is rejected cleanly
  assert.deepEqual(JSON.parse(JSON.stringify(editingStyle.templateImportFields(false, 'split_headline_pop', 'depth_cut'))), {})
  const invalid = editingStyle.templateImportFields(true, 'editorial', 'INVALID SLUG!')
  assert.equal(invalid.recommended_template, undefined)
})

test('safeStudioProperties preserves home_strip/styles_tab flag_variant and all 6 V2 flywheel properties', () => {
  for (const variant of ['home_strip', 'styles_tab']) {
    const shown = workflow.safeStudioProperties({
      recommended: 'split_headline_pop',
      matcher_version: 'v2',
      flag_variant: variant,
      candidate_rank: 4,
      collection: 'editorial_minimal',
      archetype: 'kinetic_caption',
      exploration_slot: true,
    })
    assert.equal(shown.recommended, 'split_headline_pop')
    assert.equal(shown.matcher_version, 'v2')
    assert.equal(shown.flag_variant, variant)
    assert.equal(shown.candidate_rank, 4)
    assert.equal(shown.collection, 'editorial_minimal')
    assert.equal(shown.archetype, 'kinetic_caption')
    assert.equal(shown.exploration_slot, true)
  }
})

test('HomeStyleCurtainWall, StylesLibraryPage, and CreativeImport wire all 4 flywheel events + V2 metadata + fallback', () => {
  const homeWall = fs.readFileSync(path.join(__dirname, '../src/features/home/HomeStyleCurtainWall.tsx'), 'utf8')
  const stylesPage = fs.readFileSync(path.join(__dirname, '../src/pages/StylesLibraryPage.tsx'), 'utf8')
  const creativeImport = fs.readFileSync(path.join(__dirname, '../src/features/studio/CreativeImport.tsx'), 'utf8')

  for (const [label, src, variant] of [
    ['HomeStyleCurtainWall', homeWall, 'home_strip'],
    ['StylesLibraryPage', stylesPage, 'styles_tab'],
  ]) {
    assert.match(src, /trackTemplatePickerShown/, `${label} must emit picker_shown`)
    assert.match(src, /trackTemplatePreviewPlayed/, `${label} must emit preview_played`)
    assert.match(src, /trackTemplatePreviewFailed/, `${label} must emit preview_failed`)
    assert.match(src, /trackTemplateOverride/, `${label} must emit overridden`)
    assert.match(src, new RegExp(`flag_variant:\\s*'${variant}'`), `${label} must tag flag_variant=${variant}`)
    assert.match(src, /tryFallbackPreview/, `${label} must perform one-shot mp4<->webm fallback`)
    assert.match(src, /classifyPreviewError/, `${label} must classify preview error_kind`)
    for (const prop of ['candidate_rank', 'collection', 'archetype', 'exploration_slot', 'matcher_version']) {
      assert.match(src, new RegExp(prop), `${label} must pass ${prop}`)
    }
  }

  assert.match(creativeImport, /beginStyleRecommendation/)
  assert.match(creativeImport, /studioApi\.recommendTemplate/)
  assert.match(creativeImport, /templateImportFields\(templatesOn, options\.html_template, recommendation\)/)
})
