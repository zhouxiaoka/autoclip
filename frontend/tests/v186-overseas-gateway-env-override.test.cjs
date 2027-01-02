const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const React = require('react')
const { createRoot } = require('react-dom/client')
const { act } = require('react')
const { Window } = require('happy-dom')
const { loadTs } = require('./load-ts.cjs')

const srcRoot = path.resolve(__dirname, '../src')

async function withHappyDom(fn) {
  const win = new Window({ url: 'http://localhost/' })
  const prev = {
    window: globalThis.window,
    document: globalThis.document,
    HTMLElement: globalThis.HTMLElement,
    HTMLInputElement: globalThis.HTMLInputElement,
    Event: globalThis.Event,
    MouseEvent: globalThis.MouseEvent,
    IS_REACT_ACT_ENVIRONMENT: globalThis.IS_REACT_ACT_ENVIRONMENT,
  }
  const prevNavDesc = Object.getOwnPropertyDescriptor(globalThis, 'navigator')
  globalThis.window = win
  globalThis.document = win.document
  globalThis.HTMLElement = win.HTMLElement
  globalThis.HTMLInputElement = win.HTMLInputElement
  globalThis.Event = win.Event
  globalThis.MouseEvent = win.MouseEvent
  globalThis.IS_REACT_ACT_ENVIRONMENT = true
  Object.defineProperty(globalThis, 'navigator', { value: win.navigator, configurable: true, writable: true })
  try {
    return await fn(win)
  } finally {
    globalThis.window = prev.window
    globalThis.document = prev.document
    globalThis.HTMLElement = prev.HTMLElement
    globalThis.HTMLInputElement = prev.HTMLInputElement
    globalThis.Event = prev.Event
    globalThis.MouseEvent = prev.MouseEvent
    globalThis.IS_REACT_ACT_ENVIRONMENT = prev.IS_REACT_ACT_ENVIRONMENT
    if (prevNavDesc) {
      Object.defineProperty(globalThis, 'navigator', prevNavDesc)
    } else {
      delete globalThis.navigator
    }
    win.close()
  }
}

function setInputValue(_win, input, value) {
  const propsKey = Object.keys(input).find(k => k.startsWith('__reactProps$'))
  assert.ok(propsKey && typeof input[propsKey].onChange === 'function', 'input must have React onChange handler')
  input.value = value
  input[propsKey].onChange({ target: input, currentTarget: input })
}

test('OverseasGatewayPanel shows env-override notice and keeps modal open with warning when saveZernio or saveUploadPost is overridden by env', async () => {
  await withHappyDom(async win => {
    const toasts = []
    let closeCount = 0
    let zernioResponse = {
      ok: true,
      configured: true,
      source: 'env',
      api_key_masked: 'sk_env***',
      accounts: [],
      connected_platforms: [],
      reconnect_platforms: [],
      note: '已保存到文件，但当前进程用的是环境变量 ZERNIO_API_KEY',
    }
    let upResponse = {
      ok: true,
      configured: true,
      source: 'env',
      api_key_masked: 'up_env***',
      user: 'demo',
      note: '已保存到文件，但当前进程用的是环境变量 UPLOAD_POST_API_KEY',
    }

    const { OverseasGatewayPanel } = loadTs(path.join(srcRoot, 'publish/OverseasGatewayPanel.tsx'), {
      __globals: { window: win, document: win.document },
      '../ui/toast': {
        acToast: {
          success: msg => toasts.push({ kind: 'success', msg }),
          warning: msg => toasts.push({ kind: 'warning', msg }),
          error: msg => toasts.push({ kind: 'error', msg }),
        },
      },
      '../i18n': { t: (k, vars) => (vars ? `${k}:${JSON.stringify(vars)}` : k) },
      '../ui': {
        Btn: ({ children, onClick, disabled, loading: _l, size: _s, variant: _v, ...rest }) =>
          React.createElement('button', { type: 'button', onClick, disabled, ...rest }, children),
        Icon: { Check: () => null },
        Segmented: ({ value, onChange, options }) =>
          React.createElement('div', null, options.map(opt =>
            React.createElement('button', {
              key: opt.value,
              type: 'button',
              'data-testid': `tab-${opt.value}`,
              'aria-pressed': value === opt.value,
              onClick: () => onChange(opt.value),
            }, opt.label),
          )),
        StatusDot: ({ label }) => React.createElement('span', null, label),
      },
      '../utils/externalLinks': { openExternalLink: async () => {} },
      './connectorMeta': {
        connectorName: p => p,
        UPLOAD_POST_KEY_URL: 'https://upload-post.com/keys',
        UPLOAD_POST_USERS_URL: 'https://upload-post.com/users',
        ZERNIO_KEYS_URL: 'https://getlate.dev/keys',
        ZERNIO_URL: 'https://getlate.dev',
      },
      './connectorsApi': {
        connectorsApi: {
          saveZernioConfig: async () => (typeof zernioResponse === 'function' ? zernioResponse() : zernioResponse),
          clearZernioConfig: async () => ({ ok: true, configured: false }),
        },
        notifyConnectorsChanged: () => {},
      },
      './uploadPost': { readApiDetail: (_e, fb) => fb },
      './uploadPostApi': {
        uploadPostApi: {
          saveConfig: async () => upResponse,
          clearConfig: async () => ({ ok: true }),
        },
      },
    })

    const overview = {
      channels: {
        zernio: { configured: true, source: 'env', api_key_masked: 'sk_env***', accounts: [], connected_platforms: [], reconnect_platforms: [] },
        upload_post: { configured: true, source: 'env', api_key_masked: 'up_env***', user: 'demo', profiles: [], connected_platforms: [], reconnect_platforms: [] },
      },
    }

    const container = win.document.createElement('div')
    win.document.body.appendChild(container)
    const root = createRoot(container)

    await act(async () => {
      root.render(React.createElement(OverseasGatewayPanel, {
        open: true,
        platform: 'youtube',
        overview,
        error: null,
        setError: () => {},
        savingZernio: false,
        setSavingZernio: () => {},
        savingUp: false,
        setSavingUp: () => {},
        refreshOverview: async () => overview,
        onClose: () => { closeCount += 1 },
      }))
    })

    // 1. Env override notice shown in Zernio panel when source === 'env'
    const envNotice = container.querySelector('[data-testid="gateway-env-override-notice"]')
    assert.ok(envNotice, 'must render env override notice when zernio.source === env')
    assert.ok(envNotice.textContent.includes('ZERNIO_API_KEY'))

    // 2. Save Zernio when overridden by env -> warning toast + inline warning + modal stays OPEN
    const keyInput = container.querySelector('#ac-zernio-key')
    await act(async () => {
      setInputValue(win, keyInput, 'sk_live_new_key')
    })
    const saveBtn = Array.from(container.querySelectorAll('button')).find(b => b.textContent === '保存并校验')
    await act(async () => {
      saveBtn.click()
      await new Promise(r => setTimeout(r, 10))
    })
    assert.equal(closeCount, 0, 'modal MUST stay open when saved.source === env')
    assert.equal(toasts.length, 1)
    assert.equal(toasts[0].kind, 'warning')
    assert.ok(toasts[0].msg.includes('ZERNIO_API_KEY'))
    assert.ok(container.querySelector('[data-testid="gateway-save-warning"]'))

    // 3. Normal file-backed Zernio save -> green success toast and closes modal
    zernioResponse = {
      ok: true,
      configured: true,
      source: 'file',
      api_key_masked: 'sk_file***',
      accounts: [],
      connected_platforms: ['youtube'],
      reconnect_platforms: [],
      note: null,
    }
    await act(async () => {
      setInputValue(win, keyInput, 'sk_live_file_key')
    })
    await act(async () => {
      saveBtn.click()
      await new Promise(r => setTimeout(r, 10))
    })
    assert.equal(closeCount, 1, 'normal file save must close modal')
    assert.equal(toasts[1].kind, 'success')

    // 4. Switch to Upload-Post tab -> env notice cites UPLOAD_POST_API_KEY, env-overridden save warns & stays open
    await act(async () => {
      container.querySelector('[data-testid="tab-upload_post"]').click()
    })
    const upNotice = container.querySelector('[data-testid="gateway-env-override-notice"]')
    assert.ok(upNotice && upNotice.textContent.includes('UPLOAD_POST_API_KEY'))

    const upKeyInput = container.querySelector('#ac-up-key')
    await act(async () => {
      setInputValue(win, upKeyInput, 'up_live_new')
    })
    const upSaveBtn = Array.from(container.querySelectorAll('button')).find(b => b.textContent === '保存并校验')
    await act(async () => {
      upSaveBtn.click()
      await new Promise(r => setTimeout(r, 10))
    })
    assert.equal(closeCount, 1, 'Upload-Post env-overridden save MUST NOT close modal')
    assert.equal(toasts[2].kind, 'warning')
    assert.ok(toasts[2].msg.includes('UPLOAD_POST_API_KEY'))

    // 5. Upload-Post profile-only save with env key note (no key submitted, user matches) -> succeeds & closes modal
    upResponse = {
      ok: true,
      configured: true,
      source: 'env',
      api_key_masked: 'up_env***',
      user: 'demo',
      note: '已保存到文件，但当前进程用的是环境变量 UPLOAD_POST_API_KEY',
    }
    await act(async () => {
      upSaveBtn.click()
      await new Promise(r => setTimeout(r, 10))
    })
    assert.equal(closeCount, 2, 'profile-only save with env key note must close modal')
    assert.equal(toasts[3].kind, 'success')
    assert.equal(container.querySelector('[data-testid="gateway-save-warning"]'), null)

    // 6. Upload-Post profile-only save overridden by UPLOAD_POST_USER -> warns with UPLOAD_POST_USER & stays open
    upResponse = {
      ok: true,
      configured: true,
      source: 'env',
      api_key_masked: 'up_env***',
      user: 'env-override-profile',
      note: '已保存到文件，但当前进程用的是环境变量 UPLOAD_POST_API_KEY',
    }
    await act(async () => {
      upSaveBtn.click()
      await new Promise(r => setTimeout(r, 10))
    })
    assert.equal(closeCount, 2, 'profile-only save overridden by UPLOAD_POST_USER must stay open')
    assert.equal(toasts[4].kind, 'warning')
    assert.ok(toasts[4].msg.includes('UPLOAD_POST_USER'))
    assert.ok(container.querySelector('[data-testid="gateway-save-warning"]')?.textContent.includes('UPLOAD_POST_USER'))

    // 7. Pending Zernio save must not restore a warning on Upload-Post after switching tabs
    await act(async () => {
      container.querySelector('[data-testid="tab-zernio"]').click()
    })
    let resolveDelayedZernio
    zernioResponse = () => new Promise((resolve) => {
      resolveDelayedZernio = resolve
    })
    const zernioInput2 = container.querySelector('#ac-zernio-key')
    await act(async () => {
      setInputValue(win, zernioInput2, 'sk_live_pending')
    })
    const zernioSaveBtn2 = Array.from(container.querySelectorAll('button')).find(b => b.textContent === '保存并校验')
    await act(async () => {
      zernioSaveBtn2.click()
    })
    await act(async () => {
      container.querySelector('[data-testid="tab-upload_post"]').click()
    })
    await act(async () => {
      resolveDelayedZernio({
        ok: true,
        configured: true,
        source: 'env',
        api_key_masked: 'sk_env***',
        accounts: [],
        connected_platforms: [],
        reconnect_platforms: [],
        note: '已保存到文件，但当前进程用的是环境变量 ZERNIO_API_KEY',
      })
      await new Promise(r => setTimeout(r, 10))
    })
    assert.equal(
      container.querySelector('[data-testid="gateway-save-warning"]'),
      null,
      'pending Zernio save must not display warning on Upload-Post after tab switch',
    )

    await act(async () => { root.unmount() })
  })
})

test('all 21 UI locales define non-empty env override keys with {{envVar}} placeholder', () => {
  const localesDir = path.join(srcRoot, 'i18n', 'locales')
  const files = fs.readdirSync(localesDir).filter(f => f.endsWith('.json')).sort()
  assert.equal(files.length, 21)
  const keys = [
    'publish.connectors.env_override_notice',
    'publish.connectors.saved_env_override_warning',
  ]
  for (const file of files) {
    const data = JSON.parse(fs.readFileSync(path.join(localesDir, file), 'utf8'))
    for (const k of keys) {
      assert.equal(typeof data[k], 'string', `${file} missing ${k}`)
      assert.ok(data[k].includes('{{envVar}}'), `${file} ${k} must preserve {{envVar}} placeholder`)
    }
  }
})
