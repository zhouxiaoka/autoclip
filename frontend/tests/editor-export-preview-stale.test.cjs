const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')

const read = rel => fs.readFileSync(path.join(__dirname, '..', rel), 'utf8')

test('StudioEditor flags stale export preview and offers one-click re-export when draft edits outpace previewJob', () => {
  const editor = read('src/features/studio/StudioEditor.tsx')
  const stage = read('src/features/studio/editor/EditorStage.tsx')

  assert.match(editor, /exportPreviewStale/)
  assert.match(editor, /onExportMp4=\{\(\) => void exportAndSaveMp4\(\)\}/)
  assert.match(stage, /exportPreviewStale\?: boolean/)
  assert.match(stage, /showingExport && exportPreviewStale/)
  assert.match(stage, /t\('已修改 · 需重新导出'\)/)
})
