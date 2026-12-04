const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { loadTs } = require('./load-ts.cjs')

test('#831: importUrlKind & extractImportUrl reject unsupported platforms while accepting Bilibili/YouTube share links', () => {
  const paste = loadTs(path.join(__dirname, '../src/features/studio/pasteStart.ts'))
  assert.equal(paste.importUrlKind('https://www.douyin.com/video/12345'), null)
  assert.equal(paste.importUrlKind('https://www.xiaohongshu.com/explore/abc'), null)
  assert.equal(paste.extractImportUrl('https://www.douyin.com/video/12345'), null)
  assert.equal(paste.extractImportUrl('【标题】 https://b23.tv/abc123'), 'https://b23.tv/abc123')
  assert.equal(paste.importUrlKind('https://youtu.be/dQw4w9WgXcQ'), 'youtube')
})

test('#831: CreativeImport submit surfaces visible error on unsupported URLs and sets busy during pre-submit inspect', () => {
  const src = fs.readFileSync(path.join(__dirname, '../src/features/studio/CreativeImport.tsx'), 'utf8')
  assert.match(
    src,
    /if\s*\(source === 'link' && normalizedUrl && !importUrlKind\(normalizedUrl\)\)\s*\{[\s\S]*?setError\(t\('请输入有效的B站或YouTube视频链接'\)\)[\s\S]*?return[\s\S]*?\}/,
  )
  assert.match(
    src,
    /inspectingSubmit\.current\s*=\s*true[\s\S]*?setBusy\(true\)[\s\S]*?await runInspect\(normalizedUrl, 'blur'\)/,
  )
})
