const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')

const src = path.join(__dirname, '..', 'src')

test('TemplateCloneModal offers one-click local video CTA on link download failure and shows fallback note', () => {
  const modalSrc = fs.readFileSync(path.join(src, 'features/studio/TemplateCloneModal.tsx'), 'utf8')
  assert.match(modalSrc, /isLinkDownloadFailure/)
  assert.match(modalSrc, /editing_style\.clone\.pick_local_fallback/)
  assert.match(modalSrc, /editing_style\.clone\.link_fallback_hint/)
  assert.match(modalSrc, /editing_style\.clone\.disk_full_hint/)
  assert.match(modalSrc, /editing_style\.clone\.visual_rule_fallback_note/)
  assert.match(modalSrc, /extraction_mode === 'visual_rule_fallback'/)
  assert.match(modalSrc, /handleRecoveryFilePicked/)
})

test('TemplateCloneModal recovery card CSS follows quiet-luxury monochrome aesthetic', () => {
  const css = fs.readFileSync(path.join(src, 'features/studio/TemplateCloneModal.css'), 'utf8')
  const recoveryBlock = css.slice(css.indexOf('.ac-clone-recovery-card'))
  assert.match(recoveryBlock, /#faf9f6/i)
  assert.match(recoveryBlock, /#141413/i)
  assert.doesNotMatch(recoveryBlock, /linear-gradient|conic-gradient|radial-gradient|text-transform:\s*uppercase/i)
})

test('All 21 UI locales define the 4 new Style Clone recovery & fallback keys', () => {
  const localesDir = path.join(src, 'i18n/locales')
  const files = fs.readdirSync(localesDir).filter(f => f.endsWith('.json'))
  assert.equal(files.length, 21)
  const requiredKeys = [
    'editing_style.clone.pick_local_fallback',
    'editing_style.clone.link_fallback_hint',
    'editing_style.clone.disk_full_hint',
    'editing_style.clone.visual_rule_fallback_note',
  ]
  for (const file of files) {
    const dict = JSON.parse(fs.readFileSync(path.join(localesDir, file), 'utf8'))
    for (const key of requiredKeys) {
      assert.ok(typeof dict[key] === 'string' && dict[key].trim().length > 0, `${file} missing ${key}`)
    }
  }
})
