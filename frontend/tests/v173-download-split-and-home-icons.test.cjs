const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')

const FRONTEND_DIR = path.resolve(__dirname, '..')
const STUDIO_CSS = path.join(FRONTEND_DIR, 'src', 'features', 'studio', 'studio.css')
const LAUNCHER_CSS = path.join(FRONTEND_DIR, 'src', 'features', 'studio', 'styles', 'quick-output-launcher.css')
const AC_CSS = path.join(FRONTEND_DIR, 'src', 'ui', 'ac.css')
const CREATIVE_IMPORT = path.join(FRONTEND_DIR, 'src', 'features', 'studio', 'CreativeImport.tsx')
const HOME_PAGE = path.join(FRONTEND_DIR, 'src', 'pages', 'HomePage.tsx')
const DOWNLOAD_LINK = path.join(FRONTEND_DIR, 'src', 'features', 'studio', 'StudioDownloadLink.tsx')

test('studio-download-split resets card-action outer chrome and fills width seamlessly', () => {
  const css = fs.readFileSync(STUDIO_CSS, 'utf8')

  const splitRule = css.match(/\.studio-output-card \.ac-card-actions > \.studio-download-split\s*\{([^}]+)\}/)
  assert.ok(splitRule, 'Expected .studio-output-card .ac-card-actions > .studio-download-split rule')
  const splitBody = splitRule[1]
  assert.match(splitBody, /border:\s*none/)
  assert.match(splitBody, /padding:\s*0/)
  assert.match(splitBody, /background:\s*transparent/)
  assert.match(splitBody, /box-shadow:\s*none/)
  assert.match(splitBody, /gap:\s*0/)
  assert.match(splitBody, /flex:\s*1/)
  assert.match(splitBody, /min-width:\s*0/)
  assert.match(splitBody, /overflow:\s*visible\s*!important/)

  const mainBtnRule = css.match(/\.studio-download-split\.has-menu > \.studio-output-download\s*\{([^}]+)\}/)
  assert.ok(mainBtnRule, 'Expected .studio-download-split.has-menu > .studio-output-download rule')
  const mainBtnBody = mainBtnRule[1]
  assert.match(mainBtnBody, /flex:\s*1/)
  assert.match(mainBtnBody, /min-width:\s*0/)
  assert.match(mainBtnBody, /justify-content:\s*center/)
  assert.match(mainBtnBody, /border-top-right-radius:\s*0/)
  assert.match(mainBtnBody, /border-bottom-right-radius:\s*0/)

  const caretRule = css.match(/\.studio-download-caret\s*\{([^}]+)\}/)
  assert.ok(caretRule, 'Expected .studio-download-caret rule')
  const caretBody = caretRule[1]
  assert.match(caretBody, /height:\s*100%/)
  assert.match(caretBody, /background:\s*var\(--ac-cta-bg/)
  assert.match(caretBody, /color:\s*var\(--ac-cta-fg/)
  assert.match(caretBody, /border-left:\s*1px solid/)

  const linkTsx = fs.readFileSync(DOWNLOAD_LINK, 'utf8')
  assert.match(linkTsx, /<Icon\.ChevronDown\s+size=\{13\}\s*\/>/)
})

test('Home launcher pills and project status filter use crisp 14px SVG icons', () => {
  const launcherCss = fs.readFileSync(LAUNCHER_CSS, 'utf8')
  const caretRule = launcherCss.match(/\.ac-launcher-caret,\s*\.ac-launcher-pill-icon\s*\{([^}]+)\}/)
  assert.ok(caretRule, 'Expected .ac-launcher-caret, .ac-launcher-pill-icon rule')
  assert.match(caretRule[1], /width:\s*14px/)
  assert.match(caretRule[1], /height:\s*14px/)
  assert.match(caretRule[1], /flex-shrink:\s*0/)
  assert.match(caretRule[1], /rgba\(24,\s*24,\s*27,\s*0\.55\)/)
  assert.match(launcherCss, /\[data-theme="dark"\]\s*\.ac-launcher-caret,[\s\S]*?rgba\(255,\s*255,\s*255,\s*0\.6\)/)

  const acCss = fs.readFileSync(AC_CSS, 'utf8')
  const statusRule = acCss.match(/\.ac-status-filter-caret\s*\{([^}]+)\}/)
  assert.ok(statusRule, 'Expected .ac-status-filter-caret rule')
  assert.match(statusRule[1], /width:\s*14px/)
  assert.match(statusRule[1], /height:\s*14px/)
  assert.match(statusRule[1], /flex-shrink:\s*0/)
  assert.match(statusRule[1], /rgba\(24,\s*24,\s*27,\s*0\.55\)/)
  assert.match(acCss, /\[data-theme="dark"\]\s*\.ac-status-filter-caret\s*\{[\s\S]*?rgba\(255,\s*255,\s*255,\s*0\.6\)/)

  const creativeImport = fs.readFileSync(CREATIVE_IMPORT, 'utf8')
  assert.match(creativeImport, /className="ac-launcher-caret"[^>]*><Icon\.ChevronDown\s+size=\{14\}\s*\/>/)
  assert.match(creativeImport, /className="ac-launcher-pill-icon"[^>]*><Icon\.Settings\s+size=\{14\}\s*\/>/)
  assert.doesNotMatch(creativeImport, /className="ac-launcher-caret"[^>]*>▾</)

  const homePage = fs.readFileSync(HOME_PAGE, 'utf8')
  assert.match(homePage, /className="ac-status-filter-select"/)
  assert.match(homePage, /className="ac-status-filter-caret"[^>]*>[\s\S]*?<Icon\.ChevronDown\s+size=\{14\}\s*\/>/)
  assert.doesNotMatch(homePage, /fontSize:\s*'10px'[^>]*>⌄</)
})
