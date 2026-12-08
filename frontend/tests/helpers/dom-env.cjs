const { Window } = require('happy-dom')

const DOM_KEYS = [
  'window',
  'document',
  'navigator',
  'HTMLElement',
  'sessionStorage',
  'IS_REACT_ACT_ENVIRONMENT',
]

async function withHappyDom(run, options = {}) {
  const url = options.url || 'http://localhost/'
  const window = new Window({ url })
  const previous = {}
  for (const key of DOM_KEYS) {
    previous[key] = globalThis[key]
  }
  globalThis.window = window
  globalThis.document = window.document
  globalThis.navigator = window.navigator
  globalThis.HTMLElement = window.HTMLElement
  if (options.sessionStorage) {
    globalThis.sessionStorage = window.sessionStorage
  }
  globalThis.IS_REACT_ACT_ENVIRONMENT = true
  try {
    return await run(window)
  } finally {
    window.happyDOM.abort?.()
    window.close()
    for (const key of DOM_KEYS) {
      if (previous[key] === undefined) delete globalThis[key]
      else globalThis[key] = previous[key]
    }
  }
}

function createDomLifecycle(options = {}) {
  let window
  let createRoot
  return {
    get window() {
      return window
    },
    get createRoot() {
      return createRoot
    },
    setup() {
      if (window) return
      window = new Window({ url: options.url || 'http://localhost/' })
      globalThis.window = window
      globalThis.document = window.document
      globalThis.navigator = window.navigator
      globalThis.HTMLElement = window.HTMLElement
      globalThis.IS_REACT_ACT_ENVIRONMENT = true
      ;({ createRoot } = require('react-dom/client'))
      if (options.onError) {
        window.addEventListener('error', options.onError)
      }
    },
    teardown() {
      if (!window) return
      window.happyDOM.abort?.()
      window.close()
      for (const key of ['window', 'document', 'navigator', 'HTMLElement', 'IS_REACT_ACT_ENVIRONMENT']) {
        delete globalThis[key]
      }
      window = undefined
    },
  }
}

module.exports = { withHappyDom, createDomLifecycle }
