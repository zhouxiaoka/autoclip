'use strict'

const test = require('node:test')
const assert = require('node:assert/strict')
const path = require('node:path')
const { loadTs } = require('./load-ts.cjs')

const src = path.resolve(__dirname, '..', 'src')

test('safeStudioProperties and importStartProperties preserve 32-64 char dynamic template slugs and flywheel fields', () => {
  const workflowMod = loadTs(path.join(src, 'analytics/workflow.ts'), {}, path.join(src, 'analytics'))
  const studioMod = loadTs(
    path.join(src, 'analytics/studio.ts'),
    {
      './flags': { flagAssigned: () => true },
      './posthog': { captureBusinessEvent: () => {} },
      './observer': { workflow: { active: () => true, generation: () => 1, context: () => ({}) } },
      './workflow': workflowMod,
    },
    path.join(src, 'analytics'),
  )

  const longSlug = 'cinematic_bilingual_interview_portrait_pro_v2'
  assert.ok(longSlug.length > 32 && longSlug.length <= 64)

  const safe = workflowMod.safeStudioProperties({
    template: longSlug,
    recommended_template: longSlug,
    accepted_recommendation: true,
    matcher_version: 'v2',
    candidate_rank: 1,
    collection: 'interview_pro',
    archetype: 'split_interview_card',
    reason_code: 'profile_match',
  })
  assert.equal(safe.template, longSlug)
  assert.equal(safe.recommended_template, longSlug)
  assert.equal(safe.accepted_recommendation, true)
  assert.equal(safe.matcher_version, 'v2')
  assert.equal(safe.candidate_rank, 1)
  assert.equal(safe.collection, 'interview_pro')
  assert.equal(safe.archetype, 'split_interview_card')
  assert.equal(safe.reason_code, 'profile_match')

  // Reject unsafe free-text in collection/archetype
  const unsafe = workflowMod.safeStudioProperties({
    collection: 'Has Spaces & Secrets!',
    archetype: '../traversal',
    matcher_version: 'v99',
  })
  assert.equal(unsafe.collection, undefined)
  assert.equal(unsafe.archetype, undefined)
  assert.equal(unsafe.matcher_version, undefined)

  // importStartProperties preserves dynamic recommended_template and computes accepted_recommendation
  const form = new Map([
    ['html_template', longSlug],
    ['recommended_template', longSlug],
    ['goal', 'content'],
    ['aspect', 'portrait'],
  ])
  const fakeBody = {
    get: key => form.get(key) ?? null,
    entries: () => form.entries(),
  }
  const importProps = studioMod.studioImportProperties(fakeBody)
  assert.equal(importProps.template, longSlug)
  assert.equal(importProps.recommended_template, longSlug)
  assert.equal(importProps.accepted_recommendation, true)
})
