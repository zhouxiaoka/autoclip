const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { loadTs } = require('./load-ts.cjs')

const repoRoot = path.join(__dirname, '../..')
const srcRoot = path.join(__dirname, '../src')

function loadExternalLinks({
  tauri = true,
  shellOpen = async () => {},
  coreInvoke = async () => {},
  tauriWriteText = async () => {},
  navWriteText = null,
  windowOpen = () => null,
  toasts = [],
} = {}) {
  const mockWindow = {
    ...(tauri ? { __TAURI_INTERNALS__: {} } : {}),
    open: windowOpen,
  }
  const mockNavigator = navWriteText
    ? { clipboard: { writeText: navWriteText } }
    : {}
  const mockAlert = msg => toasts.push(['alert', msg])

  const mod = loadTs(path.join(srcRoot, 'utils/externalLinks.tsx'), {
    '../i18n': {
      t: (key, vars) => (vars && vars.value1 ? `${key}:${vars.value1}` : key),
    },
    'react-i18next': { useTranslation: () => ({ t: k => k }) },
    react: { createElement: () => null },
    '../ui/toast': {
      acToast: {
        info: msg => toasts.push(['info', msg]),
        warning: msg => toasts.push(['warning', msg]),
        success: msg => toasts.push(['success', msg]),
      },
    },
    '@tauri-apps/plugin-shell': { open: shellOpen },
    '@tauri-apps/api/core': { invoke: coreInvoke },
    '@tauri-apps/plugin-clipboard-manager': { writeText: tauriWriteText },
    __globals: {
      window: mockWindow,
      navigator: mockNavigator,
      alert: mockAlert,
    },
  })

  return { mod, cleanup: () => {} }
}

test('#1330 Tauri: plugin-shell failure falls back to Rust open_external_url and succeeds without window.open', async () => {
  const calls = []
  const toasts = []
  const { mod, cleanup } = loadExternalLinks({
    tauri: true,
    shellOpen: async () => {
      calls.push('shell:open')
      throw new Error('shell acl denied')
    },
    coreInvoke: async (cmd, payload) => {
      calls.push(`invoke:${cmd}:${payload.url}`)
    },
    windowOpen: () => {
      calls.push('window.open')
      return null
    },
    toasts,
  })
  try {
    const ok = await mod.openExternalLink('https://auth.openai.com/oauth/authorize?state=123#login')
    assert.equal(ok, true)
    assert.deepEqual(calls, [
      'shell:open',
      'invoke:open_external_url:https://auth.openai.com/oauth/authorize?state=123#login',
    ])
    assert.equal(toasts.length, 0)
  } finally {
    cleanup()
  }
})

test('#1330 Tauri: when both plugin-shell and open_external_url fail, never swallows via window.open and copies to clipboard with notice', async () => {
  const calls = []
  const toasts = []
  const url = 'https://chatgpt.com/#settings/ConnectedApps'
  const { mod, cleanup } = loadExternalLinks({
    tauri: true,
    shellOpen: async () => {
      calls.push('shell:open')
      throw new Error('shell open failed')
    },
    coreInvoke: async cmd => {
      calls.push(`invoke:${cmd}`)
      throw new Error('rundll32 failed')
    },
    tauriWriteText: async text => {
      calls.push(`tauri-clipboard:${text}`)
    },
    windowOpen: () => {
      calls.push('window.open')
      return null
    },
    toasts,
  })
  try {
    const ok = await mod.openExternalLink(url)
    assert.equal(ok, false)
    assert.deepEqual(calls, [
      'shell:open',
      'invoke:open_external_url',
      `tauri-clipboard:${url}`,
    ])
    assert.equal(calls.includes('window.open'), false, 'must not call window.open in Tauri fallback')
    assert.equal(toasts.length, 1)
    assert.equal(toasts[0][0], 'info')
    assert.match(toasts[0][1], /链接已复制到剪贴板/)
  } finally {
    cleanup()
  }
})

test('#1330 Web: window.open returning null triggers clipboard fallback and notice instead of silent failure', async () => {
  const copied = []
  const toasts = []
  const url = 'https://auth.openai.com/authorize?client_id=test'
  const { mod, cleanup } = loadExternalLinks({
    tauri: false,
    windowOpen: () => null,
    navWriteText: async text => { copied.push(text) },
    toasts,
  })
  try {
    const ok = await mod.openExternalLink(url)
    assert.equal(ok, false)
    assert.deepEqual(copied, [url])
    assert.equal(toasts.length, 1)
    assert.equal(toasts[0][0], 'info')
  } finally {
    cleanup()
  }
})

test('#1330 Web: window.open returning a window handle succeeds cleanly without clipboard fallback', async () => {
  const copied = []
  const toasts = []
  const { mod, cleanup } = loadExternalLinks({
    tauri: false,
    windowOpen: () => ({ closed: false }),
    navWriteText: async text => { copied.push(text) },
    toasts,
  })
  try {
    const ok = await mod.openExternalLink('https://example.com')
    assert.equal(ok, true)
    assert.equal(copied.length, 0)
    assert.equal(toasts.length, 0)
  } finally {
    cleanup()
  }
})

test('#1330 Tauri ACL, Rust command registration, copy-link CTA, and all 21 UI locales stay consistent', () => {
  const caps = JSON.parse(fs.readFileSync(path.join(repoRoot, 'src-tauri/capabilities/default.json'), 'utf8'))
  assert.ok(caps.permissions.includes('shell:default'), 'capabilities must include plain shell:default')
  assert.ok(caps.permissions.includes('shell:allow-open'), 'capabilities must include shell:allow-open')
  const badShellObj = caps.permissions.find(p => typeof p === 'object' && p && p.identifier === 'shell:default')
  assert.equal(badShellObj, undefined, 'shell:default must not wrap an invalid cmd scope object')

  const libRs = fs.readFileSync(path.join(repoRoot, 'src-tauri/src/lib.rs'), 'utf8')
  assert.match(libRs, /\bopen_external_url\b/)

  const detailTsx = fs.readFileSync(path.join(srcRoot, 'features/settings/SubscriptionProviderDetail.tsx'), 'utf8')
  assert.match(detailTsx, /chatgpt-copy-auth-link/)
  assert.match(detailTsx, /settings\.providers\.chatgpt_subscription\.copy_link/)
  assert.match(detailTsx, /settings\.providers\.chatgpt_subscription\.link_copied/)

  const localesDir = path.join(srcRoot, 'i18n/locales')
  const localeFiles = fs.readdirSync(localesDir).filter(f => f.endsWith('.json'))
  assert.equal(localeFiles.length, 21)
  for (const file of localeFiles) {
    const dict = JSON.parse(fs.readFileSync(path.join(localesDir, file), 'utf8'))
    assert.ok(
      typeof dict['settings.providers.chatgpt_subscription.copy_link'] === 'string'
      && dict['settings.providers.chatgpt_subscription.copy_link'].trim().length > 0,
      `${file} missing copy_link`,
    )
    assert.ok(
      typeof dict['settings.providers.chatgpt_subscription.link_copied'] === 'string'
      && dict['settings.providers.chatgpt_subscription.link_copied'].trim().length > 0,
      `${file} missing link_copied`,
    )
  }
})
