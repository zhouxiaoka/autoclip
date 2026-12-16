const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const ts = require('typescript')

const FRONTEND_DIR = path.resolve(__dirname, '..')
const STUDIO_DIR = path.join(FRONTEND_DIR, 'src', 'features', 'studio')
const LOCALES_DIR = path.join(FRONTEND_DIR, 'src', 'i18n', 'locales')

function loadTsModule(filePath) {
  const src = fs.readFileSync(filePath, 'utf8')
  const { outputText } = ts.transpileModule(src, {
    compilerOptions: {
      module: ts.ModuleKind.CommonJS,
      target: ts.ScriptTarget.ES2020,
      esModuleInterop: true,
    },
  })
  const mod = { exports: {} }
  const fn = new Function('require', 'module', 'exports', outputText)
  fn(require, mod, mod.exports)
  return mod.exports
}

test('captionAppearance helper normalizes defaults and produces consistent preview CSS', () => {
  const mod = loadTsModule(path.join(STUDIO_DIR, 'captionAppearance.ts'))

  assert.equal(mod.isDefaultCaptionAppearance(null), true)
  assert.equal(mod.isDefaultCaptionAppearance(undefined), true)
  assert.equal(mod.isDefaultCaptionAppearance({ font_preset: 'default', size_preset: 'medium', color_preset: 'classic_white', position_preset: 'bottom' }), true)
  assert.equal(mod.isDefaultCaptionAppearance({ color_preset: 'cinema_yellow' }), false)

  assert.equal(mod.captionAppearanceEqual(null, mod.DEFAULT_CAPTION_APPEARANCE), true)
  assert.equal(mod.captionAppearanceEqual({ size_preset: 'large' }, { size_preset: 'small' }), false)

  const defaultStyle = mod.captionAppearancePreviewStyle(null)
  assert.equal(defaultStyle.bottom, '12%')
  assert.equal(defaultStyle.color, undefined)

  const customStyle = mod.captionAppearancePreviewStyle({
    font_preset: 'serif',
    size_preset: 'large',
    color_preset: 'high_contrast',
    position_preset: 'upper',
  })
  assert.equal(customStyle.bottom, '24%')
  assert.match(customStyle.fontSize, /clamp\(13\.9px/)
  assert.equal(customStyle.color, '#FFFFFF')
  assert.match(customStyle.background, /rgba\(12, 13, 16/)
  assert.match(customStyle.fontFamily, /Noto Serif/)

  assert.equal(mod.CAPTION_FONT_OPTIONS.length, 4)
  assert.equal(mod.CAPTION_SIZE_OPTIONS.length, 3)
  assert.equal(mod.CAPTION_COLOR_OPTIONS.length, 4)
  assert.equal(mod.CAPTION_POSITION_OPTIONS.length, 3)
})

test('StudioEditor inspector uses progressive disclosure, smart batch-sync, and top-right full transcript copy', () => {
  const inspector = fs.readFileSync(path.join(STUDIO_DIR, 'editor', 'EditorInspector.tsx'), 'utf8')
  assert.match(inspector, /useState\(false\)/)
  assert.match(inspector, /data-testid="caption-appearance-toggle"/)
  assert.match(inspector, /data-testid="caption-appearance-panel"/)
  assert.match(inspector, /captionStyleTouched && otherDraftCount > 0 && onApplyCaptionStyleToProject/)
  assert.match(inspector, /data-testid="caption-batch-sync-bar"/)
  assert.match(inspector, /data-testid="copy-full-transcript-btn"/)
})

test('EditorTopbar keeps primary CTA fixed on Export MP4 and puts clean-source export in dropdown menu', () => {
  const topbar = fs.readFileSync(path.join(STUDIO_DIR, 'editor', 'EditorTopbar.tsx'), 'utf8')
  assert.doesNotMatch(topbar, /if \(sourcePreviewMode && onExportCleanSource\)/)
  assert.match(topbar, /t\('导出 MP4'\)/)
  assert.match(topbar, /studio\.clean_export\.editor_cta/)
})

test('StudioDownloadLink upgrades Download into split menu with packaged, clean source, and SRT', () => {
  const link = fs.readFileSync(path.join(STUDIO_DIR, 'StudioDownloadLink.tsx'), 'utf8')
  assert.match(link, /data-testid="download-split-caret"/)
  assert.match(link, /data-testid="download-split-menu"/)
  assert.match(link, /data-testid="download-clean-source-item"/)
  assert.match(link, /data-testid="download-srt-item"/)
  assert.match(link, /studioApi\.cleanVideo\(projectId, draftId, true\)/)
  assert.match(link, /studioApi\.draftSrt\(projectId, draftId\)/)
})

test('all 20 UI locale files contain every new caption_appearance and clean_export key', () => {
  const requiredKeys = [
    'studio.workbench.transcript_copied',
    'studio.caption_appearance.summary_label',
    'studio.caption_appearance.font',
    'studio.caption_appearance.font_default',
    'studio.caption_appearance.font_sans',
    'studio.caption_appearance.font_serif',
    'studio.caption_appearance.font_rounded',
    'studio.caption_appearance.size',
    'studio.caption_appearance.size_small',
    'studio.caption_appearance.size_medium',
    'studio.caption_appearance.size_large',
    'studio.caption_appearance.color',
    'studio.caption_appearance.color_classic_white',
    'studio.caption_appearance.color_cinema_yellow',
    'studio.caption_appearance.color_high_contrast',
    'studio.caption_appearance.color_warm_gold',
    'studio.caption_appearance.position',
    'studio.caption_appearance.position_upper',
    'studio.caption_appearance.position_bottom',
    'studio.caption_appearance.position_lower',
    'studio.caption_appearance.modified_hint',
    'studio.caption_appearance.apply_to_others',
    'studio.caption_appearance.batch_syncing',
    'studio.caption_appearance.batch_sync_done',
    'studio.caption_appearance.batch_sync_noop',
    'studio.caption_appearance.batch_sync_failed',
    'studio.clean_export.editor_cta',
    'studio.clean_export.menu_desc',
    'studio.clean_export.more_downloads',
    'studio.clean_export.download_packaged',
    'studio.clean_export.download_clean_source',
    'studio.clean_export.download_srt',
  ]
  const files = fs.readdirSync(LOCALES_DIR).filter(f => f.endsWith('.json'))
  assert.equal(files.length, 21)
  for (const file of files) {
    const dict = JSON.parse(fs.readFileSync(path.join(LOCALES_DIR, file), 'utf8'))
    for (const key of requiredKeys) {
      assert.equal(typeof dict[key], 'string', `${file} missing ${key}`)
      assert.ok(dict[key].trim().length > 0, `${file} empty ${key}`)
    }
    assert.match(dict['studio.caption_appearance.apply_to_others'], /\{\{count\}\}/, `${file} missing {{count}}`)
    assert.match(dict['studio.caption_appearance.batch_sync_done'], /\{\{count\}\}/, `${file} missing {{count}}`)
  }
})
