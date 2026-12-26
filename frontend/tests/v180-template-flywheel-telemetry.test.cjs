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
  assert.match(creativeImport, /subscribeStyle/)
  assert.match(creativeImport, /studioApi\.recommendTemplate/)
  assert.match(creativeImport, /templateImportFields\(templatesOn, options\.html_template, portraitRecommendation\)/)
  assert.match(creativeImport, /templateImportFields\(templatesOn, landscapeTemplateValue, landscapeRecommendation\)/)
})

test('v1.8.1 P1: empty source never calls home:default recommend, dirty timeout never leaks as v2, remote selection highlights, and 4 telemetry props sync with event_catalog', () => {
  const creativeImport = fs.readFileSync(path.join(__dirname, '../src/features/studio/CreativeImport.tsx'), 'utf8')
  const homeWall = fs.readFileSync(path.join(__dirname, '../src/features/home/HomeStyleCurtainWall.tsx'), 'utf8')
  const stylesPage = fs.readFileSync(path.join(__dirname, '../src/pages/StylesLibraryPage.tsx'), 'utf8')
  const docsCatalogRaw = fs.readFileSync(path.join(__dirname, '../../docs/analytics/event_catalog.json'), 'utf8')
  const backendCatalogRaw = fs.readFileSync(path.join(__dirname, '../../backend/core/event_catalog.json'), 'utf8')

  // 1. No empty-source home:default recommendation call
  assert.doesNotMatch(creativeImport, /'home:default'/)
  assert.match(creativeImport, /if \(!key\) return/)
  // 2. Fixed cross-file ternary bug (must return undefined when snap key mismatches)
  assert.doesNotMatch(creativeImport, /portraitSnap\.result\?\.template\s*:\s*portraitSnap\.result\?\.template/)
  assert.match(creativeImport, /validPortraitSnap \? portraitSnap\.result\?\.template : undefined/)
  assert.match(creativeImport, /validLandscapeSnap \? landscapeSnap\.result\?\.template : undefined/)
  // 3. Auto-applies V2 recommendation via subscribeStyle while respecting explicit user choice
  assert.match(creativeImport, /hasExplicitTemplateChoiceRef/)
  assert.match(creativeImport, /subscribeStyle\(applyIfRecommended\)/)

  // 4. HomeStyleCurtainWall & StylesLibraryPage never fabricate 'v2' or leak timeout snapshots
  for (const [label, src] of [['HomeStyleCurtainWall', homeWall], ['StylesLibraryPage', stylesPage]]) {
    assert.doesNotMatch(src, /matcher_version\s*\|\|\s*'v2'/, `${label} must never fabricate v2`)
    assert.match(src, /reason_code === 'timeout'/, `${label} must filter timed-out snapshots`)
    assert.match(src, /template_source/, `${label} must emit template_source`)
    assert.match(src, /slot_index/, `${label} must emit slot_index`)
  }
  // 5. HomeStyleCurtainWall highlights V2-recommended remote templates as selected
  assert.match(homeWall, /const isSelected = !isDuplicate && isPrimaryOccurrence && item\.id === selected/)

  // 6. safeStudioProperties preserves template_source & slot_index
  const safe = workflow.safeStudioProperties({
    template: 'depth_zen',
    template_source: 'remote',
    matcher_version: 'v2',
    exploration_slot: true,
    slot_index: 3,
  })
  assert.equal(safe.template_source, 'remote')
  assert.equal(safe.matcher_version, 'v2')
  assert.equal(safe.exploration_slot, true)
  assert.equal(safe.slot_index, 3)

  // 7. Dual event_catalog.json files stay byte-identical and declare all 4 optional properties
  assert.equal(docsCatalogRaw, backendCatalogRaw, 'docs and backend event_catalog.json must stay byte-identical')
  const catalog = JSON.parse(docsCatalogRaw)
  assert.deepEqual(catalog.enums.template_source, ['builtin', 'installed', 'remote'])
  for (const ev of ['studio_import_requested', 'studio_template_picker_shown', 'studio_template_preview_failed']) {
    const opt = catalog.events[ev].optional_properties
    assert.ok(opt.template_source, `${ev} missing template_source`)
    assert.ok(opt.matcher_version, `${ev} missing matcher_version`)
    assert.ok(opt.exploration_slot, `${ev} missing exploration_slot`)
    assert.ok(opt.slot_index, `${ev} missing slot_index`)
  }
})
