'use strict'

const test = require('node:test')
const assert = require('node:assert/strict')
const path = require('node:path')
const { loadTs } = require('./load-ts.cjs')

const src = path.resolve(__dirname, '../src')

function loadShareApi(timeZone, answer) {
  const urls = []
  const api = loadTs(path.join(src, 'features/share/shareApi.ts'), {
    '../../utils/apiConfig': { apiConfigManager: { buildUrl: (route) => route } },
    '../../services/apiToken': { apiTokenHeaders: () => ({}) },
    __globals: {
      Intl: { DateTimeFormat: () => ({ resolvedOptions: () => ({ timeZone }) }) },
      navigator: { language: 'en' },
      TextEncoder,
      btoa,
      fetch: async (url) => {
        urls.push(url)
        return { ok: true, json: async () => answer }
      },
    },
  })
  return { api, urls }
}

const counts = { totalClips: 1, totalProjects: 1 }

test('Creator Wrapped asks for the numbers in the browser time zone', async () => {
  const { api, urls } = loadShareApi('Etc/GMT+7', { total_clips: 1, peak_hour: 21 })
  assert.equal((await api.fetchCreatorWrapped(counts)).peak_hour, '21:00')
  assert.deepEqual(urls, ['/studio/creator-wrapped?timezone=Etc%2FGMT%2B7'])
})

test('Creator Wrapped map is labelled with the days the server counted', () => {
  const { api } = loadShareApi('Asia/Saigon')
  const daily = [...Array(88).fill(0), 1, 2]
  const map = api.normalizeCreatorWrappedResponse(
    { total_clips: 3, daily_counts_90d: daily, last_day_90d: '2027-01-01' }, counts, 'en',
  ).heatmap_90d
  assert.equal(map.length, 90)
  assert.deepEqual([map[0].date, map[88].date, map[89].date], ['2026-10-04', '2026-12-31', '2027-01-01'])
  assert.deepEqual([map[88].count, map[89].count], [1, 2])
})

test('Creator Wrapped map keeps the UTC labels when the server sends no last day', () => {
  const { api } = loadShareApi('Asia/Saigon')
  const before = new Date().toISOString().slice(0, 10)
  const map = api.normalizeCreatorWrappedResponse({ total_clips: 1, daily_counts_90d: [1] }, counts, 'en').heatmap_90d
  const after = new Date().toISOString().slice(0, 10)
  assert.ok([before, after].includes(map[89].date))
})
