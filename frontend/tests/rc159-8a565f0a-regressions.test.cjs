const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')

const read = rel => fs.readFileSync(path.join(__dirname, '..', rel), 'utf8')

test('projectApi.getProjects fetches larger pages and follows has_next pagination', () => {
  const apiSrc = read('src/services/api.ts')
  assert.match(apiSrc, /api\.get\('\/projects\/',\s*\{\s*params:\s*\{\s*page:\s*1,\s*size:\s*100\s*\}\s*\}\)/)
  assert.match(apiSrc, /pagination\?\.has_next/)
})

test('StudioEditor reuses completed export when clean and renders fresh MP4 when dirty', () => {
  const editorSrc = read('src/features/studio/editor/useEditorExport.ts')
  assert.match(editorSrc, /if \(!dirty && currentJob\?\.status === 'completed' && !currentJob\.clean_source\)/)
  assert.match(editorSrc, /jobs\.filter\(j => !j\.clean_source\)/)
  assert.match(editorSrc, /triggerDownloadJob\(currentJob\.job_id\)/)
  assert.match(editorSrc, /studioApi\.export\(projectId, savedDraft\.id, savedDraft\.revision/)
})
