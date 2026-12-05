const { test } = require('node:test')
const assert = require('node:assert/strict')
const path = require('node:path')
const { loadTs } = require('./load-ts.cjs')

const { shouldShowProjectListLoading } = loadTs(
  path.resolve(__dirname, '../src/pages/projectListLoading.ts'),
)

test('cached projects stay visible while the home list refreshes', () => {
  assert.equal(shouldShowProjectListLoading(true, 6), false)
})

test('the full loading state remains available before the first projects arrive', () => {
  assert.equal(shouldShowProjectListLoading(true, 0), true)
  assert.equal(shouldShowProjectListLoading(false, 0), false)
})
